"""Recover technical metadata and keep uncertain sources as explicit XML placeholders."""
from dataclasses import replace
from fractions import Fraction
import math
import re


def positive_number(value):
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
        return number if math.isfinite(number) and number > 0 else None
    except (ValueError, TypeError, OverflowError):
        return None


def _duration_value(value):
    number = positive_number(value)
    if number is not None:
        return number
    # FFprobe stream DURATION tags commonly use HH:MM:SS.fraction.
    if isinstance(value, str):
        seconds_match = re.fullmatch(r'\s*([0-9]+(?:\.[0-9]+)?)\s+s(?:ec(?:onds?)?)?\s*', value)
        if seconds_match:
            return positive_number(seconds_match.group(1))
        parts = value.split(':')
        try:
            if len(parts) == 3:
                hours, minutes, seconds = map(float, parts)
                if hours >= 0 and 0 <= minutes < 60 and 0 <= seconds < 60:
                    return positive_number(hours * 3600 + minutes * 60 + seconds)
        except (ValueError, OverflowError):
            pass
    return None


def media_streams(video):
    streams = video.metadata.get('ffprobe.streams')
    if streams and isinstance(streams, list) and all(isinstance(s, dict) for s in streams):
        return streams
    # Older saved projects can retain the individual stream summaries.
    return [s for key in ('ffprobe.video_stream', 'ffprobe.audio_stream')
            if isinstance(s := video.metadata.get(key), dict)]


def primary_video_stream(video):
    return next((s for s in media_streams(video)
                 if s.get('codec_type') == 'video'
                 and not (s.get('disposition') if isinstance(s.get('disposition'), dict) else {}).get('attached_pic')), {})


def recover_duration(video):
    """Return (seconds, evidence), or (None, None) if no real duration is known."""
    known = positive_number(video.duration_seconds)
    if known is not None:
        return known, video.metadata.get('duration_recovery_source')
    format_data = video.metadata.get('ffprobe.format')
    if isinstance(format_data, dict):
        known = _duration_value(format_data.get('duration'))
        if known is not None:
            return known, 'container metadata'
    stream = primary_video_stream(video)
    known = _duration_value(stream.get('duration'))
    if known is not None:
        return known, 'video stream duration'
    try:
        ticks = positive_number(stream.get('duration_ts'))
        time_base = Fraction(stream.get('time_base', '0'))
        known = positive_number(float(ticks * time_base)) if ticks and time_base > 0 else None
        if known is not None:
            return known, 'video stream duration_ts × time_base'
    except (ValueError, TypeError, ZeroDivisionError, OverflowError):
        pass
    tags = stream.get('tags')
    if isinstance(tags, dict):
        for key, value in tags.items():
            if key.casefold() == 'duration':
                known = _duration_value(value)
                if known is not None:
                    return known, 'video stream DURATION tag'
    frames = positive_number(stream.get('nb_frames'))
    if frames:
        # Do not use an export fallback rate to derive a supposedly real duration.
        for rate in (stream.get('avg_frame_rate'), video.frame_rate):
            try:
                actual_rate = positive_number(float(Fraction(str(rate))))
                known = positive_number(frames / actual_rate) if actual_rate else None
                if known is not None:
                    return known, 'video frame count / reported rate (estimate)'
            except (ValueError, TypeError, ZeroDivisionError, OverflowError):
                pass
    for field in ('Duration', 'MediaDuration', 'TrackDuration'):
        for key, value in video.metadata.items():
            if key.startswith('exiftool.') and key.split(':')[-1].split('.')[-1] == field:
                known = _duration_value(value)
                if known is not None:
                    return known, key
    return None, None


def recover_export_metadata(video):
    """Use a separate model so export never changes saved scan evidence."""
    result = replace(video, metadata=dict(video.metadata))
    notices = []
    duration, evidence = recover_duration(video)
    result.duration_seconds = duration
    if evidence:
        notices.append(f'{video.filename}: recovered duration {duration:.6f}s from {evidence}; '
                       'verify clip boundaries and audio sync in Premiere.')
    streams = media_streams(video)
    if not streams and positive_number(video.width) and positive_number(video.height):
        streams = [{'codec_type': 'video', 'width': video.width, 'height': video.height}]
        notices.append(f'{video.filename}: detailed streams unavailable; XML uses the scanned video summary. '
                       'Verify source interpretation and audio tracks in Premiere.')
    if streams != video.metadata.get('ffprobe.streams'):
        result.metadata['ffprobe.streams'] = streams
        if streams and media_streams(video):
            notices.append(f'{video.filename}: recovered stream details from saved stream summaries.')
    primary = primary_video_stream(video)
    for key in ('width', 'height'):
        current = positive_number(getattr(video, key))
        alternate = positive_number(primary.get(key))
        if (current is None or not current.is_integer()) and alternate and alternate.is_integer():
            setattr(result, key, int(alternate))
            notices.append(f'{video.filename}: recovered {key} from video stream metadata.')
    return result, notices


PLACEHOLDER_SECONDS = 5.0
PLACEHOLDER_NOTICE = 'export.placeholder_notice'


def placeholder_clip(video, reason):
    """Keep the source in the assembly using explicit, temporary XML assumptions."""
    metadata = dict(video.metadata) if isinstance(video.metadata, dict) else {}
    assumptions = []
    try:
        duration, _ = recover_duration(video)
    except (ValueError, TypeError, AttributeError, OverflowError):
        duration = positive_number(video.duration_seconds)
    if duration is None:
        duration = PLACEHOLDER_SECONDS
        assumptions.append('temporary 5-second duration; adjust to the full source length in Premiere')
    dimensions = {}
    for key, default in (('width', 1920), ('height', 1080)):
        value = positive_number(getattr(video, key))
        if value is None or not value.is_integer():
            value = default
            assumptions.append(f'temporary {key} {default}')
        dimensions[key] = int(value)
    try:
        sources = media_streams(video)
    except (ValueError, TypeError, AttributeError, OverflowError):
        sources = []
    streams = []
    for source in sources:
        stream = dict(source)
        # Optional malformed dictionaries must not hide an otherwise valid source.
        stream['disposition'] = source.get('disposition') if isinstance(source.get('disposition'), dict) else {}
        stream['tags'] = source.get('tags') if isinstance(source.get('tags'), dict) else {}
        side_data = source.get('side_data_list')
        stream['side_data_list'] = [entry for entry in side_data if isinstance(entry, dict)] if isinstance(side_data, list) else []
        if stream.get('codec_type') == 'audio':
            channels = positive_number(stream.get('channels'))
            if channels is None or not channels.is_integer() or channels > 256:
                channels = 2
                assumptions.append('temporary stereo audio layout; restore the source channel layout in Premiere')
            sample_rate = positive_number(stream.get('sample_rate'))
            if sample_rate is None or not sample_rate.is_integer():
                sample_rate = 48000
                assumptions.append('temporary 48000 Hz audio description')
            stream.update(channels=int(channels), sample_rate=int(sample_rate))
        streams.append(stream)
    if not any(s.get('codec_type') == 'video' and not s['disposition'].get('attached_pic') for s in streams):
        streams.insert(0, {'codec_type': 'video', 'disposition': {}})
        assumptions.append('temporary video stream description')
    if not any(s.get('codec_type') == 'audio' for s in streams) and (video.audio_codec or not sources):
        channels = positive_number(metadata.get('ffprobe.audio_channels'))
        if channels is None or not channels.is_integer() or channels > 256:
            channels = 2
            assumptions.append('temporary stereo audio layout; verify whether the source has audio')
        sample_rate = positive_number(metadata.get('ffprobe.audio_sample_rate'))
        if sample_rate is None or not sample_rate.is_integer():
            sample_rate = 48000
            assumptions.append('temporary 48000 Hz audio description')
        streams.append({'codec_type': 'audio', 'channels': int(channels), 'sample_rate': int(sample_rate)})
    metadata['ffprobe.streams'] = streams
    metadata[PLACEHOLDER_NOTICE] = (
        f'{video.filename}: CHECK METADATA: included in XML with its original source path. '
        f'{reason}. ' + ('; '.join(dict.fromkeys(assumptions)) or 'temporary sanitized stream metadata') + '. '
        'This entry preserves the clip, but does not confirm its full duration, decoding or audio sync. '
        'Check the source in Premiere and extend, trim or relink it as needed. Original media is unchanged.')
    return replace(video, metadata=metadata, duration_seconds=duration, **dimensions,
                   error=None, warnings=list(video.warnings) + [metadata[PLACEHOLDER_NOTICE]])
