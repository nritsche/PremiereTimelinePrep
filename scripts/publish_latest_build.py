"""Publish the tested default-branch artifact as a rolling experimental release."""
import json
import os
from pathlib import Path
import shutil
import subprocess

from create_draft_release import file_hash


def gh_json(*args):
    return json.loads(subprocess.check_output(['gh', *args], text=True))


def main():
    repo = os.environ['GH_REPO']
    commit = os.environ['BUILD_SHA']
    run_id = os.environ['BUILD_RUN_ID']
    branch = os.environ['DEFAULT_BRANCH']
    # A slow older build must not replace the current branch's download.
    head = gh_json('api', f'repos/{repo}/git/ref/heads/{branch}')
    if head['object']['sha'] != commit:
        print('Default branch has advanced; skipping this older build.')
        return

    staging = Path('latest-build-staging')
    artifact = staging / 'windows'
    artifact.mkdir(parents=True, exist_ok=False)
    subprocess.run(['gh', 'run', 'download', run_id, '--name',
                    'PremiereTimelinePrep-windows-x64', '--dir', str(artifact)], check=True)
    manifest = json.loads((artifact / 'build-manifest.json').read_text(encoding='utf-8'))
    test = json.loads((artifact / 'self-test.json').read_text(encoding='utf-8'))
    if (manifest.get('commit') != commit or test.get('success') is not True
            or file_hash(artifact / 'PremiereTimelinePrep.exe') != manifest.get('executable_sha256')):
        raise ValueError('Artifact commit, packaged self-test or executable checksum failed')

    archive = Path(shutil.make_archive(str(staging / 'PremiereTimelinePrep-windows-x64'),
                                       'zip', artifact))
    sums = staging / 'SHA256SUMS.txt'
    sums.write_text(f'{file_hash(archive)}  {archive.name}\n', encoding='utf-8')
    notes = staging / 'notes.md'
    notes.write_text(
        f'Experimental Windows build from `{commit}`.\n\n'
        f'[Build and test results](https://github.com/{repo}/actions/runs/{run_id}).\n\n'
        'Download **PremiereTimelinePrep-windows-x64.zip**, extract the entire ZIP, '
        'and run **PremiereTimelinePrep.exe** with its **_internal** folder beside it. '
        'No Python installation is needed. The ZIP includes bundled tools and notices.\n\n'
        'This rolling prerelease updates after successful default-branch builds. '
        'It is unsigned and has not completed the versioned-release distribution review '
        'or manual Premiere import validation. Check playback and audio sync in Premiere.\n',
        encoding='utf-8')

    # Query the release list rather than treating network/auth failures as absence.
    releases = gh_json('api', '--paginate', '--slurp', f'repos/{repo}/releases?per_page=100')
    existing = next((r for page in releases for r in page if r['tag_name'] == 'latest-build'), None)
    if existing is None:
        subprocess.run(['gh', 'release', 'create', 'latest-build', '--target', commit,
                        '--prerelease', '--latest=false', '--title', 'Latest build (experimental)',
                        '--notes-file', str(notes), str(archive), str(sums)], check=True)
    else:
        if existing['draft']:
            raise ValueError('latest-build is a draft; refusing to publish an existing draft')
        subprocess.run(['gh', 'api', '--method', 'PATCH', f'repos/{repo}/git/refs/tags/latest-build',
                        '-f', f'sha={commit}', '-F', 'force=true'], check=True)
        subprocess.run(['gh', 'release', 'upload', 'latest-build', str(archive), str(sums),
                        '--clobber'], check=True)
        subprocess.run(['gh', 'release', 'edit', 'latest-build', '--prerelease', '--latest=false',
                        '--title', 'Latest build (experimental)', '--notes-file', str(notes)], check=True)


if __name__ == '__main__':
    main()
