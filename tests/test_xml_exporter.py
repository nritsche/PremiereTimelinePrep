from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from app.core.xml_exporter import write_timeline_xml
from app.models.video_file import TimestampCandidate, VideoFile


def clip(name, rate=25, duration=2, audio=True):
    return VideoFile(str(Path('media', name).resolve()), name, 100, duration_seconds=duration,
                     width=1920, height=1080, frame_rate=rate,
                     audio_codec='aac' if audio else None,
                     metadata={'ffprobe.audio_channels': 2, 'ffprobe.audio_sample_rate': 48000,
                               'ffprobe.streams': [{'codec_type': 'video'}]})


def test_linked_assembly_paths_order_exclusion_and_mixed_rates(tmp_path):
    first = clip('café & one.mov')
    first.selected_timestamp = TimestampCandidate('test', '', datetime(2026, 1, 1, tzinfo=timezone.utc), 1)
    second = clip('second.mov', 30000 / 1001, 1)
    excluded = clip('excluded.mov')
    path = tmp_path / 'timeline.xml'
    write_timeline_xml(path, [second, excluded, first], excluded_paths=[excluded.path])
    root = ET.parse(path).getroot()
    items = root.findall('./sequence/media/video/track/clipitem')
    assert [item.findtext('name') for item in items] == [first.filename, second.filename]
    assert items[0].findtext('file/pathurl') == Path(first.path).as_uri()
    assert items[0].findtext('file/pathurl').endswith('/caf%C3%A9%20%26%20one.mov')
    assert [(item.findtext('start'), item.findtext('end')) for item in items] == [('0', '50'), ('50', '75')]
    assert items[1].findtext('out') == '30'
    assert items[1].findtext('rate/ntsc') == 'TRUE'
    assert len(root.findall('./sequence/media/audio/track/clipitem')) == 4
    ids = {item.attrib['id'] for item in root.findall('.//clipitem')}
    assert all(link.text in ids for link in root.findall('.//linkclipref'))
    assert root.findtext('./sequence/duration') == '75'


def test_missing_duration_is_kept_with_temporary_length_and_explicit_exclusion_is_respected(tmp_path):
    path = tmp_path / 'timeline.xml'
    video = clip('unknown.mov')
    video.duration_seconds = None
    write_timeline_xml(path, [video])
    root = ET.parse(path).getroot()
    item = root.find('./sequence/media/video/track/clipitem')
    assert item.findtext('name') == '[CHECK METADATA] unknown.mov'
    assert item.findtext('file/pathurl') == Path(video.path).as_uri()
    assert item.findtext('out') == '125'
    assert 'temporary 5-second' in item.findtext('logginginfo/lognote')
    previous = path.read_bytes()
    with pytest.raises(ValueError, match='Include'):
        write_timeline_xml(path, [video], excluded_paths=[video.path])
    assert path.read_bytes() == previous


def test_unknown_audio_channels_keep_source_with_stereo_placeholder(tmp_path):
    video = clip('old-session.mov')
    video.metadata = {}
    path = tmp_path / 'timeline.xml'
    write_timeline_xml(path, [video])
    root = ET.parse(path).getroot()
    assert len(root.findall('./sequence/media/audio/track/clipitem')) == 2
    assert 'temporary stereo' in root.findtext('./sequence/logginginfo/lognote')
    assert root.findtext('./sequence/media/video/track/clipitem/file/pathurl') == Path(video.path).as_uri()


def test_video_only_and_fractional_timing(tmp_path):
    path = tmp_path / 'timeline.xml'
    videos = [clip(str(i)+'.mov', 24000/1001, 1, audio=False) for i in range(100)]
    write_timeline_xml(path, videos)
    root = ET.parse(path).getroot()
    assert root.findtext('./sequence/duration') == '2398'
    assert not root.findall('./sequence/media/audio/track')


def test_nonstandard_rates_are_disclosed_and_preserve_elapsed_time(tmp_path):
    from app.core.xml_exporter import timeline_rate, timeline_rate_notices
    odd = clip('variable.mov', 12.457627118644067, 11.8, audio=False)
    odd.selected_timestamp = TimestampCandidate('test', '', datetime(2026, 1, 1, tzinfo=timezone.utc), 1)
    odd.metadata['ffprobe.r_frame_rate'] = '100/1'
    rate, notice = timeline_rate(odd)
    assert float(rate[2]) == 12
    assert '12.457627' in notice
    assert not timeline_rate_notices([odd], [odd.path])
    phone = clip('phone.mov', 30.015175, 89.5547)
    phone.metadata['ffprobe.r_frame_rate'] = '30/1'
    assert float(timeline_rate(phone)[0][2]) == 30
    path = tmp_path / 'timeline.xml'
    write_timeline_xml(path, [odd, phone])
    root = ET.parse(path).getroot()
    assert int(root.findtext('./sequence/duration')) == round((11.8 + 89.5547) * 12)
    assert 'variable.mov' in root.findtext('./sequence/logginginfo/lognote')
    items = root.findall('./sequence/media/video/track/clipitem')
    assert items[0].findtext('end') == items[1].findtext('start')


@pytest.mark.parametrize('rate', [None, 0, float('nan'), float('inf'), -1, 300])
def test_invalid_rate_exports_with_disclosed_fallback(tmp_path, rate):
    video = clip('invalid.mov', rate)
    path = tmp_path / 'timeline.xml'
    write_timeline_xml(path, [video])
    root = ET.parse(path).getroot()
    assert root.findtext('./sequence/rate/timebase') == '30'
    assert root.findtext('./sequence/duration') == '60'
    assert 'XML assumes 30.000000 fps' in root.findtext('./sequence/logginginfo/lognote')
    assert video.frame_rate is rate


@pytest.mark.parametrize('nominal', ['25/1', '30000/1001'])
def test_missing_rate_uses_alternate_metadata_and_keeps_mixed_timing(tmp_path, nominal):
    from app.core.xml_exporter import timeline_rate
    first = clip('a.mov', None, 2)
    first.metadata['ffprobe.r_frame_rate'] = nominal
    second = clip('b.mov', 24, 3)
    rate, notice = timeline_rate(first)
    assert float(rate[2]) == float(Fraction(nominal))
    assert 'ffprobe.r_frame_rate' in notice
    path = tmp_path / 'timeline.xml'
    write_timeline_xml(path, [first, second])
    root = ET.parse(path).getroot()
    items = root.findall('./sequence/media/video/track/clipitem')
    assert items[0].findtext('end') == items[1].findtext('start')
    assert int(root.findtext('./sequence/duration')) == round(5 * rate[2])


@pytest.mark.parametrize('nominal', ['0/0', 'garbage', '300/1', None])
def test_unusable_alternate_rate_uses_default(nominal):
    from app.core.xml_exporter import timeline_rate
    video = clip('bad.mov', None)
    video.metadata['ffprobe.r_frame_rate'] = nominal
    assert timeline_rate(video)[0][0] == 30


def test_multiple_audio_streams_preserve_channels_formats_and_links(tmp_path):
    first = clip('a.mov')
    silent = clip('b.mov', audio=False)
    multi = clip('c.mov')
    # Stream indices include video/data; audio channels use consecutive 1-based indices.
    multi.metadata['ffprobe.streams'] = [
        {'codec_type': 'video', 'index': 0},
        {'codec_type': 'audio', 'index': 1, 'channels': 2, 'sample_rate': '48000'},
        {'codec_type': 'data', 'index': 2},
        {'codec_type': 'audio', 'index': 3, 'channels': 1, 'sample_rate': '44100'},
        {'codec_type': 'audio', 'index': 4, 'channels': 2, 'sample_rate': '48000'},
    ]
    path = tmp_path / 'timeline.xml'
    write_timeline_xml(path, [first, silent, multi])
    root = ET.parse(path).getroot()
    tracks = root.findall('./sequence/media/audio/track')
    assert len(tracks) == 5
    assert [len(track.findall('clipitem')) for track in tracks] == [2, 2, 1, 1, 1]
    video_item = root.findall('./sequence/media/video/track/clipitem')[2]
    formats = video_item.findall('file/media/audio')
    assert [(a.findtext('channelcount'), a.findtext('samplecharacteristics/samplerate'))
            for a in formats] == [('2', '48000'), ('1', '44100'), ('2', '48000')]
    items = [video_item] + [track.findall('clipitem')[-1] for track in tracks]
    for number, item in enumerate(items):
        assert (item.findtext('start'), item.findtext('end')) == ('100', '150')
        if number:
            assert item.findtext('sourcetrack/trackindex') == str(number)
        links = item.findall('link')
        assert [link.findtext('linkclipref') for link in links] == [i.attrib['id'] for i in items]
        for link in links:
            track_number = int(link.findtext('trackindex'))
            clip_number = int(link.findtext('clipindex'))
            target_tracks = (root.findall('./sequence/media/video/track')
                             if link.findtext('mediatype') == 'video' else tracks)
            target = target_tracks[track_number - 1].findall('clipitem')[clip_number - 1]
            assert target.attrib['id'] == link.findtext('linkclipref')


@pytest.mark.parametrize('channels', [None, 0, -1, 257, 'invalid'])
def test_invalid_secondary_audio_channels_keep_clip_and_known_streams(tmp_path, channels):
    video = clip('multi.mov')
    video.metadata['ffprobe.streams'] += [
        {'codec_type': 'audio', 'channels': 2, 'sample_rate': '44100'},
        {'codec_type': 'audio', 'channels': channels},
    ]
    before = repr(video)
    path = tmp_path / 'timeline.xml'
    write_timeline_xml(path, [video])
    root = ET.parse(path).getroot()
    assert len(root.findall('./sequence/media/audio/track/clipitem')) == 4
    assert root.findtext('./sequence/media/video/track/clipitem/name') == '[CHECK METADATA] multi.mov'
    assert root.findtext('./sequence/media/video/track/clipitem/file/media/audio/samplecharacteristics/samplerate') == '44100'
    assert 'temporary stereo' in root.findtext('./sequence/logginginfo/lognote')
    assert repr(video) == before


def test_secondary_audio_offset_exports_with_notice(tmp_path):
    video = clip('offset.mov')
    video.metadata['ffprobe.streams'] += [
        {'codec_type': 'audio', 'channels': 2},
        {'codec_type': 'audio', 'channels': 1, 'start_time': '1.0'},
    ]
    path = tmp_path / 'timeline.xml'
    write_timeline_xml(path, [video])
    root = ET.parse(path).getroot()
    assert 'nonzero stream start offset' in root.findtext('./sequence/logginginfo/lognote')
    assert len(root.findall('./sequence/media/audio/track/clipitem')) == 3


def test_stream_metadata_overrides_legacy_first_stream_summary(tmp_path):
    video = clip('streams.mov', audio=False)
    video.metadata['ffprobe.streams'] += [
        {'codec_type': 'audio', 'channels': 1, 'sample_rate': '44100'},
        {'codec_type': 'audio', 'channels': 1, 'sample_rate': '48000'},
    ]
    path = tmp_path / 'timeline.xml'
    write_timeline_xml(path, [video])
    root = ET.parse(path).getroot()
    assert len(root.findall('./sequence/media/audio/track/clipitem')) == 2
    assert [a.findtext('samplecharacteristics/samplerate') for a in
            root.findall('./sequence/media/video/track/clipitem/file/media/audio')] == ['44100', '48000']


def test_audio_above_old_32_channel_limit_is_preserved(tmp_path):
    video = clip('many-channels.mov')
    video.metadata['ffprobe.streams'] += [
        {'codec_type': 'audio', 'channels': 32},
        {'codec_type': 'audio', 'channels': 1},
    ]
    path = tmp_path / 'timeline.xml'
    write_timeline_xml(path, [video])
    root = ET.parse(path).getroot()
    assert len(root.findall('./sequence/media/audio/track/clipitem')) == 33
    assert root.findtext('./sequence/media/video/track/clipitem/name') == 'many-channels.mov'


@pytest.mark.parametrize('angle', [90, -90, 180, 270, 360])
@pytest.mark.parametrize('side_data', [False, True])
def test_rotation_preserves_source_and_uses_display_sequence_dimensions(tmp_path, angle, side_data):
    video = clip('phone.mov')
    stream = video.metadata['ffprobe.streams'][0]
    stream['tags'] = {'rotate': str(angle)}
    if side_data:
        stream['tags']['rotate'] = '0'
        stream['side_data_list'] = [{'rotation': angle}]
    path = tmp_path / 'timeline.xml'
    write_timeline_xml(path, [video])
    root = ET.parse(path).getroot()
    sequence = root.find('./sequence/media/video/format/samplecharacteristics')
    assert (sequence.findtext('width'), sequence.findtext('height')) == (
        ('1080', '1920') if angle % 180 else ('1920', '1080'))
    item = root.find('./sequence/media/video/track/clipitem')
    assert item.findtext('file/pathurl') == Path(video.path).as_uri()
    assert item.findtext('file/media/video/samplecharacteristics/width') == '1920'
    assert item.find('filter') is None
    assert video.width == 1920 and video.height == 1080
    notice = root.findtext('./sequence/logginginfo/lognote')
    assert bool(notice) == bool(angle % 360)
    if notice:
        assert 'verify orientation' in notice


@pytest.mark.parametrize('angle', ['invalid', 'nan', 'inf', None])
def test_invalid_optional_rotation_exports_with_notice(tmp_path, angle):
    video = clip('bad.mov')
    video.metadata['ffprobe.streams'][0]['tags'] = {'rotate': angle}
    path = tmp_path / 'timeline.xml'
    write_timeline_xml(path, [video])
    root = ET.parse(path).getroot()
    assert 'invalid rotation metadata' in root.findtext('./sequence/logginginfo/lognote')
    assert root.findtext('./sequence/media/video/format/samplecharacteristics/width') == '1920'
    assert video.metadata['ffprobe.streams'][0]['tags']['rotate'] is angle



@pytest.mark.parametrize('properties,extra,notice', [
    ({'duration': '1.8', 'start_time': '0.2'}, [], 'different video and container durations'),
    ({'sample_aspect_ratio': '4:3'}, [], 'non-square pixels'),
    ({'field_order': 'tt'}, [], 'interlaced video'),
    ({}, [{'codec_type': 'video'}], 'multiple video streams'),
    ({'start_time': '-0.25'}, [], 'nonzero stream start offset'),
])
def test_media_variations_export_original_with_review_notices(tmp_path, properties, extra, notice):
    from app.core.xml_exporter import timeline_export_notices
    video = clip('phone.mp4')
    video.selected_timestamp = TimestampCandidate('test', '', datetime(2026, 1, 1, tzinfo=timezone.utc), 1)
    video.metadata['ffprobe.streams'][0].update(properties)
    video.metadata['ffprobe.streams'].extend(extra)
    before = repr(video)
    notices = timeline_export_notices([video])
    assert notice in '\n'.join(notices)
    assert timeline_export_notices([video], [video.path]) == []
    path = tmp_path / 'timeline.xml'
    write_timeline_xml(path, [video, clip('next.mov')])
    root = ET.parse(path).getroot()
    items = root.findall('./sequence/media/video/track/clipitem')
    assert items[0].findtext('file/pathurl') == Path(video.path).as_uri()
    assert items[0].findtext('out') == '50'
    assert items[0].findtext('end') == items[1].findtext('start')
    assert root.findtext('./sequence/duration') == '100'
    assert root.findtext('./sequence/logginginfo/lognote') == '\n'.join(notices)
    assert repr(video) == before


def test_all_uncertain_clips_are_retained_and_listed_for_review(tmp_path):
    from app.core.xml_exporter import timeline_export_notices
    first, second = clip('missing-duration.mov'), clip('missing-channels.mov')
    first.duration_seconds = None
    second.metadata.pop('ffprobe.audio_channels')
    path = tmp_path / 'timeline.xml'
    notices = '\n'.join(timeline_export_notices([first, second]))
    assert first.filename in notices and second.filename in notices
    assert notices.count('CHECK METADATA:') == 2
    assert 'OMITTED' not in notices
    write_timeline_xml(path, [first, second])
    items = ET.parse(path).findall('./sequence/media/video/track/clipitem')
    assert len(items) == 2
    assert {i.findtext('file/pathurl') for i in items} == {Path(v.path).as_uri() for v in [first, second]}


@pytest.mark.parametrize('broken', [
    {'duration_seconds': None},
    {'duration_seconds': float('nan')},
    {'duration_seconds': float('inf')},
    {'duration_seconds': -1},
    {'width': None},
    {'height': -1},
    {'width': float('nan')},
    {'error': 'tool failed'},
    {'metadata': {}},
    {'metadata': {'ffprobe.streams': 'broken'}},
])
def test_every_clip_is_kept_despite_missing_or_invalid_metadata(tmp_path, broken):
    from app.core.xml_exporter import prepare_timeline
    good, bad = clip('good.mov'), clip('broken.mov')
    for key, value in broken.items():
        setattr(bad, key, value)
    before = repr(bad)
    clips, notices = prepare_timeline([bad, good])
    assert {v.path for v in clips} == {bad.path, good.path}
    assert 'broken.mov: CHECK METADATA:' in '\n'.join(notices)
    path = tmp_path / 'timeline.xml'
    write_timeline_xml(path, [bad, good])
    root = ET.parse(path).getroot()
    items = root.findall('./sequence/media/video/track/clipitem')
    assert [item.findtext('name') for item in items] == ['[CHECK METADATA] broken.mov', 'good.mov']
    assert {item.findtext('file/pathurl') for item in items} == {Path(v.path).as_uri() for v in [bad, good]}
    assert items[0].findtext('end') == items[1].findtext('start')
    assert '\n'.join(notices) == root.findtext('./sequence/logginginfo/lognote')
    assert repr(bad) == before


@pytest.mark.parametrize('field,value', [
    ('duration', 'invalid'), ('duration', 'nan'), ('duration', float('inf')),
    ('start_time', 'invalid'), ('start_time', 'nan'), ('start_time', float('inf')),
])
def test_bad_optional_stream_timing_does_not_block_export(tmp_path, field, value):
    video = clip('optional.mov')
    video.metadata['ffprobe.streams'][0][field] = value
    path = tmp_path / 'timeline.xml'
    write_timeline_xml(path, [video])
    root = ET.parse(path).getroot()
    assert root.findtext('./sequence/duration') == '50'
    assert 'invalid optional stream' in root.findtext('./sequence/logginginfo/lognote')


def test_recovered_durations_dimensions_and_legacy_streams_export_without_mutating_scan(tmp_path):
    video = clip('recovered.mov')
    video.duration_seconds = video.width = video.height = None
    stream = video.metadata.pop('ffprobe.streams')[0]
    stream.update(duration_ts='180000', time_base='1/90000', width=1920, height=1080)
    video.metadata['ffprobe.video_stream'] = stream
    before = repr(video)
    path = tmp_path / 'timeline.xml'
    write_timeline_xml(path, [video])
    root = ET.parse(path).getroot()
    assert root.findtext('./sequence/duration') == '50'
    assert root.findtext('./sequence/media/video/format/samplecharacteristics/width') == '1920'
    assert 'recovered duration' in root.findtext('./sequence/logginginfo/lognote')
    assert repr(video) == before


def test_all_unknown_sources_remain_in_xml_with_original_paths_and_linked_audio(tmp_path):
    videos = [VideoFile(str(tmp_path / name), name, 1, error='scan unavailable')
              for name in ['café & one.mp4', 'second.mp4', 'third.mp4']]
    before = repr(videos)
    path = tmp_path / 'timeline.xml'
    write_timeline_xml(path, videos)
    root = ET.parse(path).getroot()
    items = root.findall('./sequence/media/video/track/clipitem')
    assert len(items) == len(videos)
    assert {i.findtext('file/pathurl') for i in items} == {Path(v.path).as_uri() for v in videos}
    assert all(i.findtext('name').startswith('[CHECK METADATA] ') for i in items)
    assert root.findtext('./sequence/duration') == '450'
    assert len(root.findall('./sequence/media/audio/track/clipitem')) == 6
    ids = {i.attrib['id'] for i in root.findall('.//clipitem')}
    assert all(link.text in ids for link in root.findall('.//linkclipref'))
    assert repr(videos) == before
    # The user's explicit exclusion is still honored, without auto-excluding others.
    write_timeline_xml(path, videos, excluded_paths=[videos[1].path])
    items = ET.parse(path).findall('./sequence/media/video/track/clipitem')
    assert {i.findtext('file/pathurl') for i in items} == {Path(v.path).as_uri() for v in [videos[0], videos[2]]}


@pytest.mark.parametrize('metadata', [None, [], {'ffprobe.streams': [None]},
    {'ffprobe.streams': [{'codec_type': 'video', 'disposition': 'bad'}]},
    {'ffprobe.streams': [{'codec_type': 'video', 'tags': 'bad'}]},
    {'ffprobe.streams': [{'codec_type': 'video', 'side_data_list': [None]}]},
    {'ffprobe.streams': [{'codec_type': 'video'}, {'codec_type': 'audio', 'channels': 1.5}]},
])
def test_malformed_metadata_never_drops_a_source(tmp_path, metadata):
    video = clip('malformed.mov')
    video.metadata = metadata
    path = tmp_path / 'timeline.xml'
    before = repr(video)
    write_timeline_xml(path, [video])
    root = ET.parse(path).getroot()
    assert root.findtext('./sequence/media/video/track/clipitem/file/pathurl') == Path(video.path).as_uri()
    assert root.findtext('./sequence/duration') == '50'  # Known duration is retained.
    assert repr(video) == before


def test_preparing_placeholders_again_keeps_same_timing_and_notices(tmp_path):
    from app.core.xml_exporter import prepare_timeline
    from app.core.media_recovery import PLACEHOLDER_NOTICE
    videos = [VideoFile(str(tmp_path / 'unknown.mp4'), 'unknown.mp4', 1)]
    first, first_notices = prepare_timeline(videos)
    second, second_notices = prepare_timeline(first)
    assert first_notices == second_notices
    assert first[0].duration_seconds == second[0].duration_seconds == 5
    assert first[0].metadata[PLACEHOLDER_NOTICE] == second[0].metadata[PLACEHOLDER_NOTICE]
    assert videos[0].duration_seconds is None
