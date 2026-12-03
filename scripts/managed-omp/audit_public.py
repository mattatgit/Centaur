#!/usr/bin/env python3
"""Restore and verify a release from both independent public copies on a disposable runner."""
import argparse
import json
import tempfile
from pathlib import Path

from check_destination import check_public_paths, fetch
from prepare_release import CACHE, DIST, KEY, SYSTEMS, file_sha, nix, require, verify_signed_fields
from promote import pin_state
from release_assets import PLAN, verify_public


def audit(archives, work):
    plan = json.loads(PLAN.read_text())
    manifest = work/'assets'/('centaur-' + DIST + '.json')
    require(file_sha(manifest) == plan['manifestSHA256'], 'Restored manifest differs')
    verify_public(archives, work/'assets', work/'backup-restore')
    systems = json.loads(manifest.read_text())['packages']
    require(all(not v['missing'] for v in check_public_paths(work).values()), 'Public OMP package is incomplete')
    pins = {DIST+'-'+s: systems[s]['root'] for s in SYSTEMS}
    pins[DIST+'-manifest'] = plan['manifestPath']
    require(set(pin_state(pins)) == set(pins), 'A permanent OMP pin is missing')
    # All downloads use an empty logical store, a single explicit source, no fallback and no builds.
    store = work/'public-cold-store'
    require(not store.exists(), 'Verification store must be new')
    nix('copy', '--from', CACHE, '--to', store, '--option', 'trusted-public-keys', KEY,
        '--option', 'require-sigs', 'true', *pins.values())
    nix('store', 'verify', '--store', store, '--all', '--sigs-needed', '1', '--option', 'trusted-public-keys', KEY)
    require(file_sha(store / plan['manifestPath'].lstrip('/')) == plan['manifestSHA256'], 'Cold manifest differs')
    meta = json.loads(nix('path-info', '--store', store, '--json', plan['manifestPath']))[plan['manifestPath']]
    require(not meta['references'], 'Unexpected manifest references')
    info = dict(narBytes=meta['narSize'], narHash=meta['narHash'], refs=[])
    narinfo = fetch(CACHE + '/' + Path(plan['manifestPath']).name[:32] + '.narinfo')
    with tempfile.TemporaryDirectory() as temp:
        verify_signed_fields(narinfo, plan['manifestPath'], info, KEY, Path(temp))
    for system, package in systems.items():
        raw = json.loads(nix('path-info', '--store', store, '--json', '--recursive', package['root']))
        actual = {p:[v['narHash'],v['narSize'],sorted(v['references'])] for p,v in raw.items()}
        expected = {p:[v['narHash'],v['narBytes'],sorted(v['refs'])] for p,v in package['paths'].items()}
        require(actual == expected, 'Cold closure differs: ' + system)
        executable = store / package['root'].lstrip('/') / 'bin' / '.omp-wrapped'
        require(file_sha(executable) == package['executableSHA256'], 'Executable mismatch: ' + system)
        print(system, len(raw), 'verified signed paths from the public cache')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archives', type=Path)
    parser.add_argument('verified_work_directory', type=Path)
    args = parser.parse_args()
    audit(args.archives, args.verified_work_directory)
