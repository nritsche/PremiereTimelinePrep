"""Experimental Final Cut Pro 7 XML timeline interchange."""
from fractions import Fraction
import math
import os
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET

from app.core.chronological_sorter import chronological_sort
from app.core.output_safety import check_output_path


def _rate(value):
    if not value or not math.isfinite(value) or value <= 0:
        raise ValueError("A valid frame rate is required; rescan with FFprobe installed")
    for base in (24, 30, 60, 120):
        if abs(value - base * 1000 / 1001) < .002:
            return base, True, Fraction(base * 1000, 1001)
    if abs(value - round(value)) < .002:
        return round(value), False, Fraction(round(value))
    raise ValueError("Unsupported frame rate: {}".format(value))


def timeline_rate(video):
    """Return an XML-representable timebase plus an explicit approximation notice.

    r_frame_rate is a guess, so only prefer it when close to the average.
    Otherwise use the nearest standard rate within 1%, or nearest integer.
    This describes elapsed time; it does not convert VFR media to CFR.
    """
    average = video.frame_rate
    if (type(average) not in (int, float) or not math.isfinite(average)
            or average < 1 or average > 240):
        # XML boundaries are frame counts: always supply an explicit timebase.
        # Keep the original metadata intact so the assumption remains auditable.
        chosen = None
        source = "default"
        for field in ("ffprobe.r_frame_rate", "ffprobe.avg_frame_rate"):
            try:
                candidate = float(Fraction(video.metadata.get(field, "0/1")))
                if math.isfinite(candidate) and 1 <= candidate <= 240:
                    try:
                        chosen = _rate(candidate)
                    except ValueError:
                        chosen = _rate(round(candidate))
                    source = field
                    break
            except (ValueError, TypeError, ZeroDivisionError, OverflowError):
                continue
        chosen = chosen or _rate(30)
        notice = ("{}: missing or invalid reported frame rate ({!r}); XML assumes {:.6f} fps "
                  "using {}. Timing may be incorrect; verify clip duration, playback and audio sync "
                  "in Premiere. Original media is unchanged.").format(
                      video.filename, average, float(chosen[2]), source)
        return chosen, notice
    try:
        return _rate(average), None
    except ValueError:
        pass
    chosen = None
    try:
        nominal = float(Fraction(video.metadata.get("ffprobe.r_frame_rate", "0/1")))
        if abs(nominal - average) / average <= .02:
            chosen = _rate(nominal)
    except (ValueError, TypeError, ZeroDivisionError):
        pass
    if chosen is None:
        standards = [Fraction(rate) for rate in (12, 15, 24, 25, 30, 48, 50, 60, 100, 120, 240)]
        standards += [Fraction(base * 1000, 1001) for base in (24, 30, 60, 120)]
        nearest = min(standards, key=lambda value: abs(float(value) - average))
        chosen = _rate(float(nearest) if abs(float(nearest) - average) / average <= .01 else round(average))
    notice = "{}: reported {:.6f} fps; XML uses {:.6f} fps. Variable/nonstandard timing is approximate; verify playback and audio sync in Premiere.".format(video.filename, average, float(chosen[2]))
    return chosen, notice


def timeline_rate_notices(videos, excluded_paths=()):
    excluded = set(excluded_paths)
    return [notice for video in videos if video.path not in excluded
            for _, notice in [timeline_rate(video)] if notice]


def _rotation(video):
    streams = video.metadata.get("ffprobe.streams", [])
    stream = next((s for s in streams if s.get("codec_type") == "video"
                   and not s.get("disposition", {}).get("attached_pic")), {})
    rotation = stream.get("tags", {}).get("rotate", 0)
    for data in stream.get("side_data_list", []):
        if "rotation" in data:
            rotation = data["rotation"]
    try:
        angle = float(rotation)
        if not math.isfinite(angle):
            raise ValueError
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError("{}: invalid rotation metadata; rescan before XML export".format(video.filename)) from exc
    return angle % 360


def timeline_export_notices(videos, excluded_paths=()):
    clips = [v for v in videos if v.path not in set(excluded_paths)]
    _validate_clips(clips)
    notices = timeline_rate_notices(clips)
    for video in clips:
        notices.extend(_check_media_support(video))
        if _rotation(video):
            notices.append("{}: source contains rotation metadata. XML references the original media "
                           "without an added rotation effect; verify orientation and framing in Premiere.".format(video.filename))
    return notices


def assembly_frame_spans(clips, sequence_rate):
    """Shared preview/export timing: accumulate elapsed time before rounding."""
    elapsed = Fraction(0)
    previous_end = 0
    spans = []
    for video in clips:
        duration = video.duration_seconds
        if not duration or not math.isfinite(duration) or duration <= 0:
            raise ValueError('Valid clip durations are required for timeline timing')
        elapsed += Fraction(str(duration))
        end = max(previous_end + 1, round(elapsed * sequence_rate))
        spans.append((previous_end, end))
        previous_end = end
    return spans


def _text(parent, name, value):
    child = ET.SubElement(parent, name)
    child.text = str(value)
    return child


def _write_rate(parent, rate):
    node = ET.SubElement(parent, "rate")
    _text(node, "timebase", rate[0])
    _text(node, "ntsc", "TRUE" if rate[1] else "FALSE")


def _inspect_media_support(video):
    """Disclose source properties whose interpretation is delegated to Premiere."""
    if "ffprobe.streams" not in video.metadata:
        raise ValueError("{}: stream details are missing; rescan before XML export".format(video.filename))
    streams = video.metadata["ffprobe.streams"]
    if not isinstance(streams, list) or any(not isinstance(stream, dict) for stream in streams):
        raise ValueError("Invalid media stream metadata; rescan before export")
    video_streams = [s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")]
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
    issues = []
    if not video_streams:
        raise ValueError("Video stream details are missing; rescan before XML export")
    if len(video_streams) > 1:
        issues.append("multiple video streams")
    stream = video_streams[0] if video_streams else {}
    _rotation(video)
    if stream.get("sample_aspect_ratio") not in (None, "N/A", "0:1", "1:1"):
        issues.append("non-square pixels")
    if stream.get("field_order") not in (None, "unknown", "progressive"):
        issues.append("interlaced video")
    duration = stream.get("duration")
    if duration not in (None, "N/A") and abs(float(duration) - video.duration_seconds) > 1 / float(timeline_rate(video)[0][2]):
        issues.append("different video and container durations")
    for source in [stream] + audio_streams:
        offset = source.get("start_time", "0")
        if offset not in (None, "N/A") and abs(float(offset)) > 1 / float(timeline_rate(video)[0][2]):
            issues.append("nonzero stream start offset")
    if issues:
        return ["{}: {}. XML references the original media and uses the container duration, "
                "with source in-point zero; Premiere interprets embedded stream timing and display "
                "properties. No normalization or sync correction is applied. Verify the selected "
                "video stream, clip boundaries, framing, field order and audio sync after import. "
                "If incorrect, use a normalized copy or exclude this clip.".format(
                    video.filename, ", ".join(dict.fromkeys(issues)))]
    return []


def _check_media_support(video):
    try:
        return _inspect_media_support(video)
    except (TypeError, AttributeError, OverflowError) as exc:
        raise ValueError("{}: invalid stream metadata; rescan before XML export".format(video.filename)) from exc


def _audio_layout(video):
    """Return each source audio stream's channels and sample rate in file order.

    XMEML source track indices address channels consecutively across streams.
    Keep separate file/media/audio elements to describe each stream's format.
    """
    streams = [s for s in video.metadata["ffprobe.streams"]
               if s.get("codec_type") == "audio"]
    # Compatibility with older sessions that only stored aggregate audio data.
    if not streams and video.audio_codec:
        streams = [{"channels": video.metadata.get("ffprobe.audio_channels"),
                    "sample_rate": video.metadata.get("ffprobe.audio_sample_rate", 48000)}]
    layout = []
    for stream in streams:
        try:
            channels = int(stream.get("channels"))
            sample_rate = int(stream.get("sample_rate") or 48000)
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError("{}: audio channel details are missing or invalid; rescan before XML export".format(video.filename)) from exc
        if not 1 <= channels <= 32 or sample_rate <= 0:
            raise ValueError("{}: unsupported audio channel count or sample rate".format(video.filename))
        layout.append((channels, sample_rate))
    if sum(channels for channels, _ in layout) > 32:
        raise ValueError("{}: unsupported audio channel count (maximum 32)".format(video.filename))
    return layout


def _validate_clips(clips):
    """Report all blocking metadata problems together before opening export review."""
    errors = []
    for video in clips:
        try:
            if video.error or not video.duration_seconds or not math.isfinite(video.duration_seconds) or video.duration_seconds <= 0:
                raise ValueError("{}: valid media duration is required; rescan with FFprobe".format(video.filename))
            if not video.width or not video.height:
                raise ValueError("{}: video dimensions are missing; rescan with FFprobe".format(video.filename))
            if not Path(video.path).is_absolute():
                raise ValueError("Media paths must be absolute")
            _check_media_support(video)
            timeline_rate(video)
            _audio_layout(video)
        except (ValueError, TypeError, AttributeError, OverflowError) as exc:
            message = str(exc)
            errors.append(message if message.startswith(video.filename + ":")
                          else "{}: {}".format(video.filename, message))
    if errors:
        raise ValueError("Cannot export these clips; rescan or exclude them:\n\n" + "\n".join(errors))


def write_timeline_xml(path, videos, *, excluded_paths=(), name="Chronological footage"):
    """Write a contiguous assembly with linked video and per-channel audio.

    Sequence settings follow the first included clip. Source and sequence frame
    counts use their own rates; capture times determine ordering, not gaps.
    """
    videos = list(videos)
    check_output_path(path, videos)
    if Path(path).suffix.lower() != ".xml":
        raise ValueError("Choose a .xml filename")
    excluded = set(excluded_paths)
    clips = chronological_sort([v for v in videos if v.path not in excluded])
    if not clips:
        raise ValueError("Include at least one clip before exporting")
    _validate_clips(clips)
    rates = [timeline_rate(video)[0] for video in clips]
    audio_layouts = [_audio_layout(video) for video in clips]
    root = ET.Element("xmeml", version="5")
    sequence = ET.SubElement(root, "sequence", id="sequence-1")
    _text(sequence, "name", name)
    sequence_rate = rates[0]
    _write_rate(sequence, sequence_rate)
    media = ET.SubElement(sequence, "media")
    video_media = ET.SubElement(media, "video")
    sample = ET.SubElement(ET.SubElement(video_media, "format"), "samplecharacteristics")
    _write_rate(sample, sequence_rate)
    width, height = clips[0].width, clips[0].height
    if _rotation(clips[0]) in (90, 270):
        width, height = height, width
    for key, value in (("width", width), ("height", height),
                       ("anamorphic", "FALSE"), ("pixelaspectratio", "square"), ("fielddominance", "none")):
        _text(sample, key, value)
    video_track = ET.SubElement(video_media, "track")
    audio_media = ET.SubElement(media, "audio")
    audio_tracks = []
    audio_clip_counts = []
    spans = assembly_frame_spans(clips, sequence_rate[2])
    for index, (video, rate, layout, (start, end)) in enumerate(zip(clips, rates, audio_layouts, spans), 1):
        source_frames = max(1, round(Fraction(str(video.duration_seconds)) * rate[2]))
        channels = sum(count for count, _ in layout)
        while len(audio_tracks) < channels:
            audio_tracks.append(ET.SubElement(audio_media, "track"))
            audio_clip_counts.append(0)
        for channel in range(channels):
            audio_clip_counts[channel] += 1
        ids = ["video-{}".format(index)] + ["audio-{}-{}".format(index, ch + 1) for ch in range(channels)]
        for channel in range(channels + 1):
            item = ET.SubElement(video_track if channel == 0 else audio_tracks[channel - 1], "clipitem", id=ids[channel])
            _text(item, "name", video.filename)
            _write_rate(item, rate)
            for key, value in (("duration", source_frames), ("start", start), ("end", end), ("in", 0), ("out", source_frames)):
                _text(item, key, value)
            file = ET.SubElement(item, "file", id="file-{}".format(index))
            if channel == 0:
                _text(file, "name", video.filename)
                _text(file, "pathurl", Path(video.path).as_uri())
                _write_rate(file, rate)
                _text(file, "duration", source_frames)
                file_media = ET.SubElement(file, "media")
                characteristics = ET.SubElement(ET.SubElement(file_media, "video"), "samplecharacteristics")
                _write_rate(characteristics, rate)
                _text(characteristics, "width", video.width)
                _text(characteristics, "height", video.height)
                for stream_channels, sample_rate in layout:
                    audio = ET.SubElement(file_media, "audio")
                    _text(audio, "channelcount", stream_channels)
                    audio_sample = ET.SubElement(audio, "samplecharacteristics")
                    _text(audio_sample, "samplerate", sample_rate)
            if channel:
                source = ET.SubElement(item, "sourcetrack")
                _text(source, "mediatype", "audio")
                _text(source, "trackindex", channel)
            for linked_channel, linked_id in enumerate(ids):
                link = ET.SubElement(item, "link")
                _text(link, "linkclipref", linked_id)
                _text(link, "mediatype", "video" if linked_channel == 0 else "audio")
                _text(link, "trackindex", max(1, linked_channel))
                _text(link, "clipindex", index if linked_channel == 0 else audio_clip_counts[linked_channel - 1])
    _text(sequence, "duration", end)
    notices = timeline_export_notices(clips)
    if notices:
        _text(ET.SubElement(sequence, "logginginfo"), "lognote", "\n".join(notices))
    ET.indent(root)
    data = b'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE xmeml>\n' + ET.tostring(root, encoding="utf-8")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=Path(path).parent, delete=False) as stream:
            temporary = stream.name
            stream.write(data)
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)
