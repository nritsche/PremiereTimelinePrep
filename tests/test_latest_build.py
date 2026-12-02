"""Rolling public releases only publish tested artifacts for the current head."""
import hashlib
import importlib
import json
from pathlib import Path

import pytest


@pytest.fixture
def publisher(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'scripts'))
    module = importlib.import_module('publish_latest_build')
    monkeypatch.chdir(tmp_path)
    for key, value in {'GH_REPO': 'owner/repo', 'BUILD_SHA': 'a' * 40,
                       'BUILD_RUN_ID': '123', 'DEFAULT_BRANCH': 'master'}.items():
        monkeypatch.setenv(key, value)
    return module


def configure(publisher, monkeypatch, *, existing=False, valid=True, head='a' * 40):
    calls = []

    def gh_json(*args):
        if 'git/ref/heads/' in args[-1]:
            return {'object': {'sha': head}}
        return [[{'tag_name': 'latest-build', 'draft': False}]] if existing else [[]]

    def run(args, **kwargs):
        calls.append(args)
        if args[:3] == ['gh', 'run', 'download']:
            directory = Path(args[-1])
            (directory / 'PremiereTimelinePrep.exe').write_bytes(b'test executable')
            (directory / 'self-test.json').write_text(json.dumps({'success': valid}))
            (directory / 'build-manifest.json').write_text(json.dumps({
                'commit': 'a' * 40,
                'executable_sha256': hashlib.sha256(b'test executable').hexdigest(),
            }))

    monkeypatch.setattr(publisher, 'gh_json', gh_json)
    monkeypatch.setattr(publisher.subprocess, 'run', run)
    return calls


@pytest.mark.parametrize('existing', [False, True])
def test_publish_downloadable_zip_and_checksums(publisher, monkeypatch, existing):
    import zipfile
    calls = configure(publisher, monkeypatch, existing=existing)
    publisher.main()
    archive = Path('latest-build-staging/PremiereTimelinePrep-windows-x64.zip')
    with zipfile.ZipFile(archive) as bundle:
        assert 'PremiereTimelinePrep.exe' in bundle.namelist()
        assert 'self-test.json' in bundle.namelist()
    assert publisher.file_hash(archive) in Path('latest-build-staging/SHA256SUMS.txt').read_text()
    commands = [args[1:3] for args in calls]
    assert (['release', 'upload'] if existing else ['release', 'create']) in commands
    assert any('--prerelease' in args and '--latest=false' in args for args in calls)


def test_old_build_cannot_replace_download(publisher, monkeypatch):
    calls = configure(publisher, monkeypatch, head='b' * 40)
    publisher.main()
    assert not calls


def test_failed_packaged_test_cannot_publish(publisher, monkeypatch):
    calls = configure(publisher, monkeypatch, valid=False)
    with pytest.raises(ValueError, match='self-test'):
        publisher.main()
    assert not any(args[1] in ('release', 'api') for args in calls)
