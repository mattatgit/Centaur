#!/usr/bin/env python3
"""Promote the reviewed OMP binaries from both pilot archives into the public cache.

Run from the trusted repository root with full history. --preflight-only permits
read-only public checks outside CI. Publication is restricted to the dedicated
Main workflow with a protected cache-scoped CACHIX_AUTH_TOKEN and a single writer.
Cachix signs uploads with the cache's managed key. The v1 GET pin API is public
for this cache. Each pin is checked by exact name, path, retention and live revision.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.error

from check_destination import check_public_paths, fetch
from prepare_release import CACHE, DIST, KEY, SYSTEMS, file_sha, nix, prepare, require, sha, verify_signed_fields

CACHE_NAME = 'mattatgit-centaur'
PINS_API = 'https://app.cachix.org/api/v1/cache/' + CACHE_NAME + '/pin'
PLAN = 'scripts/managed-omp/release-plan.json'
WORKFLOW = 'mattatgit/Centaur/.github/workflows/managed-runtime-promotion.yml@refs/heads/main'
PUSH_HELPER = Path(__file__).resolve().parents[1] / 'push-full-cachix-closure.py'


def check_caller():
    env = os.environ
    require(env.get('GITHUB_ACTIONS') == 'true' and env.get('GITHUB_REPOSITORY') == 'mattatgit/Centaur'
            and env.get('GITHUB_REF') == 'refs/heads/main' and env.get('GITHUB_WORKFLOW_REF') == WORKFLOW,
            'Use the protected managed-runtime-promotion workflow on Main.')
    revision = env.get('GITHUB_SHA', '')
    require(re.fullmatch(r'[0-9a-f]{40}', revision) and
            subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip() == revision and
            env.get('GITHUB_WORKFLOW_SHA') == revision, 'Workflow and checkout must both use the triggering revision.')
    if env.get('GITHUB_EVENT_NAME') == 'push':
        event = json.loads(Path(env['GITHUB_EVENT_PATH']).read_bytes())
        before = event.get('before', '')
        require(re.fullmatch(r'[0-9a-f]{40}', before) and event.get('after') == revision and
                event.get('ref') == 'refs/heads/main' and not event.get('deleted'), 'Invalid release-plan push.')
        result = subprocess.run(['git', 'diff', '--quiet', before, revision, '--', PLAN])
        require(result.returncode == 1, 'The Main push must change the managed runtime release plan.')
    else:
        require(env.get('GITHUB_EVENT_NAME') == 'workflow_dispatch', 'Unsupported publication event.')
    require(env.get('CACHIX_AUTH_TOKEN'), 'The protected job requires a managed-cache write token.')


def pin_state(expected):
    # Use anonymous GET on the fixed public endpoint. The write credential is
    # only used by the official CLI. A redirect cannot carry an Authorization header.
    records = json.loads(fetch(PINS_API))
    require(isinstance(records, list), 'Invalid Cachix pin inventory.')
    found = {}
    for item in records:
        name = item['name']
        if name not in expected:
            continue
        last = item['lastRevision']
        require(name not in found and last['storePath'] == expected[name] and last['orphaned'] is False and
                item['keep'] == {'tag': 'Forever'} and type(last['revision']) is int,
                'Existing pin differs or does not have permanent retention: ' + name)
        found[name] = last['revision']
    return found


def ensure_pins(pins, official):
    for name, root in pins.items():
        if name in pin_state(pins):
            continue
        official(['cachix', '--hostname', 'https://app.cachix.org', 'pin', CACHE_NAME, name, root, '--keep-forever'])
        deadline = time.monotonic() + 30
        while name not in pin_state(pins):
            require(time.monotonic() < deadline, 'Pin was not confirmed by the Cachix API: ' + name)
            time.sleep(2)
    found = pin_state(pins)
    require(set(found) == set(pins), 'The three immutable pins were not all confirmed.')
    return found


def check_records(actual, expected, *, allow_missing=False):
    require(set(actual) == set(expected), 'Local inventory returned a different path set.')
    present = []
    for path, info in actual.items():
        if info is None:
            require(allow_missing and not os.path.lexists(path), 'Missing or unregistered local path: ' + path)
            continue
        record = expected[path]
        require(info['narHash'] == record['narHash'] and info['narSize'] == record['narBytes'] and
                sorted(info['references']) == sorted(record['refs']), 'Existing local bytes differ: ' + path)
        present.append(path)
    if present:
        nix('store', 'verify', '--offline', '--no-trust', *present)


def install_local_inputs(work, release, manifest, manifest_path, expected):
    # cachix push reads the default store. A matching store path can contain
    # different bytes. Verify even dependencies which Nix copy would skip.
    found = subprocess.run(['nix', '--extra-experimental-features', 'nix-command', '--offline',
                            '--option', 'substituters', '', 'path-info', '--json', *expected],
                           capture_output=True)
    require(found.returncode in (0, 1), 'Could not check the default Nix store.')
    check_records(json.loads(found.stdout), expected, allow_missing=True)
    for system in SYSTEMS:
        package = release['packages'][system]
        nix('copy', '--from', work / system / 'isolated-store', '--option', 'require-sigs', 'true',
            '--option', 'trusted-public-keys', package['pilotPublicKey'], package['root'])
    require(nix('store', 'add-file', manifest).decode().strip() == manifest_path, 'Default manifest path differs.')
    check_records(json.loads(nix('path-info', '--offline', '--json', *expected)), expected)
    require(not Path(manifest_path).is_symlink() and file_sha(Path(manifest_path)) == file_sha(manifest),
            'Local upload manifest differs or is a symlink.')


def check_manifest(path, record, expected_sha):
    try:
        narinfo = fetch(CACHE + '/' + Path(path).name.split('-', 1)[0] + '.narinfo')
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return False
        raise
    with tempfile.TemporaryDirectory() as tmp:
        verify_signed_fields(narinfo, path, record, KEY, Path(tmp))
    data = nix('store', 'cat', '--store', CACHE, '--option', 'narinfo-cache-negative-ttl', '0', path)
    require(sha(data) == expected_sha, 'Public manifest file digest differs.')
    return True


def verify_public(work, expected, manifest_path, manifest_sha, budget):
    by_system = check_public_paths(work)
    sizes = {}
    for system in SYSTEMS:
        for path, size in by_system[system]['missing'].items():
            sizes[path] = max(sizes.get(path, 0), size)
    if not check_manifest(manifest_path, expected[manifest_path], manifest_sha):
        sizes[manifest_path] = expected[manifest_path]['narBytes']
    # Cachix recompresses the original NARs. Reserve 20% over the measured
    # pilot transport; actual public sizes are recorded by cold verification.
    transfer = sum(sizes.values())
    reserved = transfer + (transfer + 4) // 5
    require(reserved <= budget, f'Pilot transfer plus 20% margin ({reserved:,} bytes) exceeds runtime budget.')
    print(f'Missing runtime transfer estimate: {transfer:,} bytes, {reserved:,} with margin.', flush=True)
    return set(sizes)


def promote(archives, work, digest, preflight_only):
    require(re.fullmatch(r'[0-9a-f]{64}', digest), 'Supply the reviewed manifest SHA-256.')
    if not preflight_only:
        check_caller()
    plan = json.loads(Path(PLAN).read_bytes())
    require(plan['distribution'] == DIST and plan['manifestSHA256'] == digest,
            'Requested manifest differs from the reviewed release plan.')
    budget = plan['runtimeBudgetBytes']
    require(type(budget) is int and 0 < budget <= 450_000_000, 'Invalid managed runtime upload budget.')
    prepare(archives, work)
    manifest = work / 'assets' / ('centaur-' + DIST + '.json')
    require(not manifest.is_symlink() and manifest.is_file() and file_sha(manifest) == digest,
            'Prepared manifest differs from the protected expected digest.')
    release = json.loads(manifest.read_bytes())
    require(release['distribution'] == DIST and release['cache'] == {'url': CACHE, 'publicKey': KEY},
            'Prepared destination differs.')
    expected = {}
    pins = {}
    for system in SYSTEMS:
        package = release['packages'][system]
        pins[DIST + '-' + system] = package['root']
        for p, info in package['paths'].items():
            require(p not in expected or expected[p] == info, 'Conflicting cross-architecture inventory: ' + p)
            expected[p] = info
    manifest_store = work / 'manifest-store'
    manifest_path = nix('store', 'add-file', '--store', manifest_store, manifest).decode().strip()
    fixed = subprocess.check_output(['nix-store', '--print-fixed-path', 'sha256', digest, manifest.name], text=True).strip()
    require(manifest_path == fixed == plan['manifestPath'], 'Manifest is not the exact reviewed flat store object.')
    info = json.loads(nix('path-info', '--store', manifest_store, '--json', manifest_path))[manifest_path]
    require(info['references'] == [], 'Manifest must not acquire store dependencies.')
    expected[manifest_path] = {'narHash': info['narHash'], 'narBytes': info['narSize'], 'refs': []}
    pins[DIST + '-manifest'] = manifest_path

    # Check both architectures, the manifest and all pin names before writing.
    missing = verify_public(work, expected, manifest_path, digest, budget)
    existing = sorted(set(expected) - missing)
    if existing:
        nix('store', 'verify', '--store', CACHE, '--no-trust', '--option', 'narinfo-cache-negative-ttl', '0', *existing)
    found = pin_state(pins)
    print(f'{len(existing)} signed paths already public, {len(missing)} to upload, {len(found)} matching pins.', flush=True)
    if preflight_only:
        return

    # Do not mix the operator's default Cachix credentials with this managed
    # signing job, or log CLI error bodies / presigned transport URLs.
    install_local_inputs(work, release, manifest, manifest_path, expected)
    env = os.environ.copy()
    env.pop('CACHIX_SIGNING_KEY', None)
    config = work / 'cachix-config'
    config.mkdir(mode=0o700)
    env['XDG_CONFIG_HOME'] = str(config)

    def official(args):
        result = subprocess.run(args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        require(result.returncode == 0, 'Cachix operation failed. Recheck the protected token and rerun the preflight.')

    # Revalidate after local preparation; Cachix never receives a request to
    # clear, repair or replace any runtime or pin.
    missing = verify_public(work, expected, manifest_path, digest, budget)
    pin_state(pins)
    for system in SYSTEMS:
        package = release['packages'][system]
        if missing.intersection(package['paths']):
            official([sys.executable, str(PUSH_HELPER), CACHE_NAME, package['root']])
    if manifest_path in missing:
        official([sys.executable, str(PUSH_HELPER), CACHE_NAME, manifest_path])

    deadline = time.monotonic() + 120
    while verify_public(work, expected, manifest_path, digest, budget):
        require(time.monotonic() < deadline, 'The complete signed publication is not visible; pins have not been changed.')
        time.sleep(3)
    nix('store', 'verify', '--store', CACHE, '--no-trust', '--option', 'narinfo-cache-negative-ttl', '0', *sorted(expected))
    found = ensure_pins(pins, official)
    report = {'distribution': DIST, 'manifest': manifest_path, 'sha256': digest,
              'verifiedSignedPaths': len(expected),
              'pins': {name: {'path': path, 'revision': found[name], 'keep': 'Forever'} for name, path in pins.items()}}
    (work / 'promotion.json').write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archives', type=Path)
    parser.add_argument('new_work_directory', type=Path)
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--preflight-only', action='store_true')
    args = parser.parse_args()
    promote(args.archives.resolve(strict=True), args.new_work_directory.resolve(), args.manifest_sha256, args.preflight_only)
