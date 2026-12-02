"""Recover technical metadata from recorded evidence without inventing media timing."""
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
