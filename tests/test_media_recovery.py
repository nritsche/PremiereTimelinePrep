import pytest

from app.core.media_recovery import recover_duration
from app.core.metadata_extractor import extract_video
from app.models.video_file import VideoFile


@pytest.mark.parametrize('metadata,expected,evidence', [
    ({'ffprobe.format': {'duration': '2.5'}}, 2.5, 'container'),
    ({'ffprobe.streams': [{'codec_type': 'video', 'duration': '3'}]}, 3, 'stream duration'),
    ({'ffprobe.streams': [{'codec_type': 'video', 'duration': 'N/A',
                          'duration_ts': '225000', 'time_base': '1/90000'}]}, 2.5, 'duration_ts'),
    ({'ffprobe.streams': [{'codec_type': 'video', 'tags': {'DURATION': '00:01:02.500'}}]}, 62.5, 'DURATION'),
    ({'ffprobe.streams': [{'codec_type': 'video', 'nb_frames': '75', 'avg_frame_rate': '25/1'}]}, 3, 'frame count'),
    ({'exiftool.QuickTime:Duration': '4.5'}, 4.5, 'exiftool'),
    ({'exiftool.QuickTime:Duration': '4.50 s'}, 4.5, 'exiftool'),
    ({'ffprobe.streams': [{'codec_type': 'video', 'disposition': {'attached_pic': 1}, 'duration': '99'},
                         {'codec_type': 'video', 'duration': '2'}]}, 2, 'stream duration'),
])
@pytest.mark.parametrize('invalid', [None, 0, -1, float('nan'), float('inf'), 'N/A'])
def test_duration_recovery_uses_evidence_without_changing_original(metadata, expected, evidence, invalid, tmp_path):
    video = VideoFile(str(tmp_path / 'clip.mp4'), 'clip.mp4', 1, duration_seconds=invalid, metadata=metadata)
    before = repr(video)
    actual, source = recover_duration(video)
    assert actual == expected and evidence in source
    assert repr(video) == before


@pytest.mark.parametrize('invalid', ['N/A', 'nan', 'inf', '-2', '00:99:00', 'garbage'])
def test_unknown_duration_is_not_replaced_with_an_invented_length(invalid, tmp_path):
    video = VideoFile(str(tmp_path / 'clip.mp4'), 'clip.mp4', 1, metadata={
        'ffprobe.streams': [{'codec_type': 'video', 'duration': invalid,
                             'duration_ts': invalid, 'time_base': '0/0',
                             'nb_frames': '12', 'avg_frame_rate': '0/0'}]})
    assert recover_duration(video) == (None, None)


def test_scan_recovers_duration_when_format_duration_is_unavailable(tmp_path, monkeypatch):
    import app.core.metadata_extractor as module
    media = tmp_path / 'clip.mp4'
    media.write_bytes(b'fixture')
    metadata = {'format': {'duration': 'N/A'}, 'streams': [
        {'codec_type': 'video', 'codec_name': 'h264', 'width': 1920, 'height': 1080,
         'avg_frame_rate': '25/1', 'duration_ts': '270000', 'time_base': '1/90000'}]}
    monkeypatch.setattr(module, '_run_json', lambda command, **kwargs:
                        metadata if '-show_streams' in command else [])
    video = extract_video(str(media), ffprobe='ffprobe', exiftool='exiftool')
    assert video.duration_seconds == 3
    assert any('Recovered duration' in warning for warning in video.warnings)
    from app.core.xml_exporter import timeline_export_notices
    assert any('recovered duration' in notice for notice in timeline_export_notices([video]))
