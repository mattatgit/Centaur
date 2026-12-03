#!/usr/bin/env python3
"""Back up the accepted pilot archives; restore and verify them without authentication."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import urllib.error
import urllib.request

from prepare_release import DIST, PILOT, SYSTEMS, file_sha, require, reviewed

REPO = 'mattatgit/Centaur'
API = 'https://api.github.com/repos/' + REPO
PUBLIC = 'https://github.com/' + REPO + '/releases/download/' + DIST + '/'
PLAN = Path(__file__).with_name('release-plan.json')


def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Centaur-release-check/1'}), timeout=90)


def fetch_public(name, digest, out):
    if out.exists():
        require(file_sha(out) == digest, 'Existing local backup differs: ' + name)
        return
    part = out.with_suffix(out.suffix + '.partial')
    with get(PUBLIC + name) as response, part.open('wb') as target:
        shutil.copyfileobj(response, target)
    require(file_sha(part) == digest, 'Public asset mismatch: ' + name)
    part.replace(out)


def gh(*args):
    return subprocess.check_output(['gh', *map(str, args)], text=True)


def metadata(path, missing_ok=False):
    # GitHub-hosted runners share an anonymous API quota. Request metadata from
    # the official API with the job token; public binary downloads never use it.
    if os.environ.get('GH_TOKEN'):
        result = subprocess.run(['gh', 'api', 'repos/' + REPO + path], text=True, capture_output=True)
        if result.returncode:
            if missing_ok and '(HTTP 404)' in result.stderr:
                return None
            raise RuntimeError('GitHub metadata read failed for ' + path)
        return json.loads(result.stdout)
    try:
        with get(API + path) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if missing_ok and error.code == 404:
            return None
        raise


def public_release():
    release = metadata('/releases/tags/' + DIST, missing_ok=True)
    if not release or release['draft']:
        return None
    plan = json.loads(PLAN.read_text())
    require(release['tag_name'] == DIST and release['immutable'] is True and
            release['id'] == plan.get('backupReleaseID', release['id']), 'Unexpected published OMP release')
    return release

def archives(directory):
    directory.mkdir(exist_ok=True)
    pins = json.loads(reviewed('pins.json'))
    release = public_release()
    for system, suffix in SYSTEMS.items():
        name = 'omp-pilot-' + suffix + '.zip'
        pin = pins[system]
        out = directory/name
        if release:
            fetch_public(name, pin['archiveSHA256'], out)
        else:
            with out.open('xb') as target:
                subprocess.run(['gh', 'api', 'repos/' + REPO + '/actions/artifacts/' + str(pin['artifactID']) + '/zip'],
                               stdout=target, check=True)
        require(file_sha(out) == pin['archiveSHA256'], 'Archive differs: ' + name)


def feed_fingerprints():
    values = {}
    for tag in ('gtk4-preview', 'gtk4-preview-x86_64-linux'):
        release = metadata('/releases/tags/' + tag)
        body = release['body']
        values[tag] = dict(id=release['id'], revision=json.loads(body)['sourceRevision'],
                           manifestSHA256=hashlib.sha256(body.encode()).hexdigest())
    return values


def check_feeds():
    require(feed_fingerprints() == json.loads(reviewed('evidence/application-feeds.json')),
            'The application feed differs from the recorded pre-promotion state')


def inventory(archive_dir, assets):
    records = sorted(assets.iterdir()) + sorted(archive_dir.glob('omp-pilot-*.zip'))
    require(all(path.is_file() and not path.is_symlink() for path in records), 'Unexpected backup input')
    return {p.name: (file_sha(p), p) for p in records}


def verify_public(archive_dir, assets, download_dir):
    release = None
    for attempt in range(10):
        release = public_release()
        if release:
            break
        time.sleep(3)
    require(release is not None, 'No public OMP release')
    # The target is the immutable accepted packaging pilot, not the current app branch.
    tag = metadata('/git/ref/tags/' + DIST)
    require(tag['object']['type'] == 'commit' and tag['object']['sha'] == PILOT, 'Incorrect immutable tag target')
    expected = inventory(archive_dir, assets)
    remote = {a['name']: a['digest'] for a in release['assets']}
    require(remote == {n: 'sha256:' + d for n, (d, _) in expected.items()}, 'Backup asset set differs')
    download_dir.mkdir()
    for name, (digest, _) in expected.items():
        fetch_public(name, digest, download_dir/name)
    print('Verified immutable public release', release['html_url'], 'and', len(remote), 'downloaded assets')


def backup(archive_dir, assets, download_dir):
    require(os.environ.get('GITHUB_REPOSITORY') == REPO and os.environ.get('GITHUB_REF') == 'refs/heads/main' and
            os.environ.get('GITHUB_SHA') == subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
            'Expected the trusted Main checkout')
    expected = inventory(archive_dir, assets)
    manifest = 'centaur-' + DIST + '.json'
    require(expected[manifest][0] == json.loads(PLAN.read_text())['manifestSHA256'], 'Unexpected release manifest')
    if public_release() is None:
        # Include drafts when authenticated, to resume a failed upload without replacing any asset.
        tag_target = json.loads(PLAN.read_text())['backupTagTarget']
        require(tag_target == PILOT, 'Unexpected archive tag target')
        endpoint = 'repos/' + REPO + '/releases'
        # Read a fresh view of draft releases when resuming. Use the id returned by
        # GitHub on creation; release-list caches can lag behind a successful POST.
        releases = json.loads(gh('api', '--paginate', '--slurp', endpoint + '?per_page=100&check=' + str(time.time_ns())))
        matching = [r for page in releases for r in page if r['tag_name'] == DIST]
        require(len(matching) <= 1, 'Multiple releases for the fixed tag')
        if matching:
            draft = matching[0]
        else:
            existing_tag = subprocess.check_output(['git', 'ls-remote', 'origin', 'refs/tags/' + DIST], text=True)
            require(not existing_tag or existing_tag.split()[0] == PILOT, 'OMP tag already points elsewhere')
            create = {'tag_name': DIST, 'target_commitish': tag_target, 'draft': True, 'prerelease': True,
                      'name': 'Centaur managed OMP 19.3.0 (r1)', 'make_latest': 'false',
                      'body': 'Exact ARM64 and x86-64 upstream OMP packages. Includes signed pilot archives, '
                              'full inventories, provenance, licences and the manifest pinned by the Host installer.'}
            raw = subprocess.check_output(['gh', 'api', '--method', 'POST', endpoint, '--input', '-'],
                                          input=json.dumps(create).encode())
            draft = json.loads(raw)
        require(draft['tag_name'] == DIST, 'GitHub returned an unexpected draft tag')
        require(draft['draft'] and draft['target_commitish'] == PILOT, 'Unexpected existing release')
        for asset in draft['assets']:
            name = asset['name']
            require(name in expected and asset['digest'] == 'sha256:' + expected[name][0], 'Conflicting draft asset: '+name)
        existing = {a['name'] for a in draft['assets']}
        for name, (_, path) in expected.items():
            if name not in existing:
                gh('release', 'upload', DIST, path, '--repo', REPO)
        draft_url = endpoint + '/' + str(draft['id'])
        wanted = {n:'sha256:'+d for n,(d,_) in expected.items()}
        for attempt in range(10):
            snapshot = json.loads(gh('api', draft_url + '?check=' + str(time.time_ns())))
            actual = {a['name']: a['digest'] for a in snapshot['assets']}
            if actual == wanted:
                break
            time.sleep(3)
        require(actual == wanted and snapshot['draft'] and snapshot['target_commitish'] == tag_target,
                'Refusing to lock an incomplete release')
        gh('api', '--method', 'PATCH', draft_url, '-F', 'draft=false', '-f', 'make_latest=false')
    verify_public(archive_dir, assets, download_dir)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['archives', 'backup', 'verify-public', 'check-feeds'])
    parser.add_argument('paths', nargs='*', type=Path)
    args = parser.parse_args()
    operations = {'archives': archives, 'backup': backup, 'verify-public': verify_public, 'check-feeds': check_feeds}
    operations[args.operation](*args.paths)
