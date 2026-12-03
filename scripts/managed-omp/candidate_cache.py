#!/usr/bin/env python3
"""Seal tested Centaur outputs and promote only the closure approved by the main release plan."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import urllib.error

from check_destination import fetch
from prepare_release import CACHE, KEY, SYSTEMS, file_sha, require, verify_signed_fields
from promote import check_caller, ensure_pins, pin_state

HERE = Path(__file__).resolve().parent
CACHE_NAME = 'mattatgit-centaur'
ALPHABET = '[0123456789abcdfghijklmnpqrsvwxyz]'
STORE_PATH = re.compile(r'/nix/store/' + ALPHABET + r'{32}-[a-zA-Z0-9+._?=-]+')
NAR_FILE = re.compile('nar/' + ALPHABET + r'{52}\.nar\.zst')
NX = ['nix', '--extra-experimental-features', 'nix-command flakes']
LOCKED = ['--option', 'substituters', '', '--option', 'max-jobs', '0', '--option', 'builders', '',
          '--option', 'fallback', 'false', '--option', 'require-sigs', 'true']


def command(*args):
    return subprocess.check_output([str(arg) for arg in args], text=True).strip()


def projected_inventory(root, store=None):
    args = ['--store', store] if store else []
    info = json.loads(command(*NX, *args, 'path-info', '--recursive', '--json', root))
    return {path: {'narHash': value['narHash'], 'narBytes': value['narSize'], 'refs': sorted(value['references'])}
            for path, value in info.items()}


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n').encode()


def plan_for(revision):
    plan = json.loads((HERE / 'release-plan.json').read_bytes())
    require(re.fullmatch('[a-f0-9]{40}', revision) and plan['candidateRevision'] == revision,
            'Requested candidate differs from the trusted release plan')
    require(set(plan['candidateRoots']) == set(SYSTEMS) and
            0 < plan['candidateBudgetBytes'] <= 400_000_000, 'Invalid candidate promotion plan')
    return plan


def narinfo_name(path):
    require(STORE_PATH.fullmatch(path), 'Malformed Nix store path')
    return Path(path).name[:32] + '.narinfo'


def free_space(folder, size):
    require(shutil.disk_usage(folder).free >= size + 256_000_000,
            f'Insufficient runner space for {size:,} bytes at {Path(folder).name}')


def seal(args, plan):
    root = plan['candidateRoots'][args.system]
    require(str(Path(args.root).resolve(strict=True)) == root, 'Tested output differs from the approved root')
    require(command(Path(root) / 'bin/centaur-gtk4', '--version') == 'Centaur GTK4 0.4.0-preview+' + args.revision[:7],
            'Running candidate version differs')
    inventory = projected_inventory(root)
    require(not any(os.path.lexists(Path(path) / 'bin/omp') for path in inventory), 'Candidate closure bundles OMP')
    args.directory.mkdir()
    cache = args.directory / 'cache'
    with tempfile.TemporaryDirectory() as temp:
        secret = Path(temp) / 'secret'; public = Path(temp) / 'public'
        subprocess.run(['nix-store', '--generate-binary-cache-key', 'centaur-ci-' + args.system, secret, public], check=True)
        destination = cache.resolve().as_uri() + '?compression=zstd&compression-level=2&secret-key=' + str(secret)
        subprocess.run([*NX, 'copy', '--to', destination, root], check=True)
        receipt = {'revision': args.revision, 'system': args.system, 'root': root, 'paths': inventory,
                   'publicKey': public.read_text().strip()}
    manifest = args.directory / 'receipt.json'
    manifest.write_bytes(canonical(receipt))
    with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
        print(args.system.split('-')[0] + '=' + file_sha(manifest), file=output)


def validated_receipt(folder, system, plan, digest):
    manifest = folder / 'receipt.json'
    require(re.fullmatch('[a-f0-9]{64}', digest) and file_sha(manifest) == digest, 'CI receipt digest differs: ' + system)
    receipt = json.loads(manifest.read_bytes())
    require(receipt['system'] == system and receipt['root'] == plan['candidateRoots'][system] and
            receipt['revision'] == plan['candidateRevision'] and
            re.fullmatch('centaur-ci-' + system + ':[A-Za-z0-9+/]{43}=', receipt['publicKey']), 'Wrong CI identity')
    inventory = receipt['paths']
    todo = [receipt['root']]; visited = set()
    while todo:
        path = todo.pop()
        if path in visited:
            continue
        narinfo_name(path)
        visited.add(path)
        todo.extend(inventory[path]['refs'])
    require(visited == set(inventory), 'CI receipt includes paths outside the candidate closure')
    return receipt


def check_local(folder, receipt, path):
    cache = folder / 'cache'
    raw = (cache / narinfo_name(path)).read_bytes()
    info = receipt['paths'][path]
    with tempfile.TemporaryDirectory() as temp:
        verify_signed_fields(raw, path, info, receipt['publicKey'], Path(temp))
    fields = {}
    for line in raw.decode().splitlines():
        key, value = line.split(': ', 1)
        if key != 'Sig':
            require(key not in fields, 'Duplicate transport field in CI metadata')
            fields[key] = value
    url = fields['URL']
    require(fields['Compression'] == 'zstd' and NAR_FILE.fullmatch(url), 'Unsafe NAR transport URL')
    nar = cache / url
    require(nar.is_file() and not nar.is_symlink() and nar.stat().st_size == int(fields['FileSize']), 'CI NAR missing or truncated')
    return nar.stat().st_size


def public_match(path, entry):
    try:
        raw = fetch(CACHE + '/' + narinfo_name(path))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return False
        raise
    with tempfile.TemporaryDirectory() as temp:
        verify_signed_fields(raw, path, entry, KEY, Path(temp))
    return True


def cache_identity():
    info = json.loads(fetch('https://app.cachix.org/api/v1/cache/' + CACHE_NAME))
    require(info['isPublic'] is True and info['uri'].rstrip('/') == CACHE and KEY in info['publicSigningKeys'],
            'Unexpected public cache key or URL')


def retention_pins(plan):
    return {'centaur-candidate-' + plan['candidateRevision'] + '-' + system: root
            for system, root in plan['candidateRoots'].items()}


def check_destination(inventory, sizes, plan):
    cache_identity()
    pin_state(retention_pins(plan))
    with ThreadPoolExecutor(max_workers=10) as pool:
        present = dict(zip(inventory, pool.map(lambda path: public_match(path, inventory[path]), inventory)))
    missing = [path for path in inventory if not present[path]]
    estimate = sum(sizes[path] for path in missing)
    # Compressed NAR sizes are an estimate. Use a conservative bound on compression
    # overhead as well, so the two jobs cannot spend the same remaining cache quota.
    ceiling = sum(inventory[p]['narBytes'] + inventory[p]['narBytes']//128 + 1024 for p in missing)
    print(f'{len(missing)} new candidate paths; {estimate:,} staged compressed bytes, {ceiling:,} conservative upper bound', flush=True)
    require(max(estimate, ceiling) <= plan['candidateBudgetBytes'], 'Candidate delta exceeds the approved combined cache budget')
    return set(missing)


def preflight(args, plan):
    inventory = {}; sizes = {}
    for system in SYSTEMS:
        folder = args.directory / system
        require(not any(item.is_symlink() for item in folder.rglob('*')), 'Symlinks are not permitted in a CI cache artifact')
        receipt = validated_receipt(folder, system, plan, getattr(args, system.split('-')[0]))
        def local(path):
            return path, check_local(folder, receipt, path)
        with ThreadPoolExecutor(max_workers=6) as pool:
            for path, size in pool.map(local, receipt['paths']):
                info = receipt['paths'][path]
                require(path not in inventory or inventory[path] == info, 'Architecture outputs disagree at ' + path)
                inventory[path] = info
                sizes[path] = max(sizes.get(path, 0), size)
    check_destination(inventory, sizes, plan)
    for system in SYSTEMS:
        receipt = validated_receipt(args.directory / system, system, plan, getattr(args, system.split('-')[0]))
        subprocess.run([*NX, *LOCKED, '--option', 'trusted-public-keys', receipt['publicKey'], 'copy',
                        '--from', (args.directory / system / 'cache').resolve().as_uri(), receipt['root']], check=True)
        require(projected_inventory(receipt['root']) == receipt['paths'], 'Imported CI closure differs before upload')
        subprocess.run([*NX, 'store', 'verify', '--recursive', '--no-trust', receipt['root']], check=True)
    (args.directory / 'compressed-sizes.json').write_bytes(canonical(sizes))


def push(args, plan):
    check_caller()
    inventory = {}
    packages = {}
    for system, root in plan['candidateRoots'].items():
        receipt = validated_receipt(args.directory / system, system, plan, getattr(args, system.split('-')[0]))
        require(projected_inventory(root) == receipt['paths'], 'Local output changed before promotion')
        packages[root] = set(receipt['paths'])
        inventory.update(receipt['paths'])
    sizes = json.loads((args.directory / 'compressed-sizes.json').read_bytes())
    require(set(sizes) == set(inventory), 'Incomplete transfer estimate')
    missing = check_destination(inventory, sizes, plan)
    with tempfile.TemporaryDirectory() as empty_config:
        env = dict(os.environ, XDG_CONFIG_HOME=empty_config)
        env.pop('CACHIX_SIGNING_KEY', None)
        def official(cmd):
            # The CLI can include signed transport URLs in diagnostic output.
            operation = subprocess.run(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            require(operation.returncode == 0, 'Cachix write failed; recheck the protected credential and retry.')
        for root, paths in packages.items():
            if missing.intersection(paths):
                official(['python3', HERE.parent/'push-full-cachix-closure.py', CACHE_NAME, root])
        ensure_pins(retention_pins(plan), official)


def cold(args, plan):
    cache_identity()
    pins = retention_pins(plan)
    require(set(pin_state(pins)) == set(pins), 'Acceptance retention pins are incomplete')
    for system in SYSTEMS:
        receipt = validated_receipt(args.directory / system, system, plan, getattr(args, system.split('-')[0]))
        inventory = receipt['paths']; root = receipt['root']
        with ThreadPoolExecutor(max_workers=10) as pool:
            require(all(pool.map(lambda path: public_match(path, inventory[path]), inventory)), 'Missing public candidate path')
        with tempfile.TemporaryDirectory(dir=os.environ.get('RUNNER_TEMP')) as temp:
            store = Path(temp) / 'empty-store'
            free_space(temp, sum(entry['narBytes'] for entry in inventory.values()))
            trust = [*LOCKED, '--option', 'trusted-public-keys', KEY]
            subprocess.run([*NX, *trust, 'copy', '--from', CACHE, '--to', store, root], check=True)
            subprocess.run([*NX, *trust, 'store', 'verify', '--store', store, '--all', '--sigs-needed', '1'], check=True)
            require(projected_inventory(root, store) == inventory, 'Cold public inventory differs: ' + system)
        print(f'{system}: {root}, {len(inventory)} publicly signed and cold verified paths', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['seal','preflight','push','cold'])
    parser.add_argument('revision')
    parser.add_argument('directory', type=Path)
    parser.add_argument('--system', choices=SYSTEMS)
    parser.add_argument('--root')
    parser.add_argument('--aarch64'); parser.add_argument('--x86_64')
    options = parser.parse_args()
    {'seal': seal, 'preflight': preflight, 'push': push, 'cold': cold}[options.action](options, plan_for(options.revision))
