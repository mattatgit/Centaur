#!/usr/bin/env python3
"""Verify the two accepted pilot archives and prepare the public release assets."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

PILOT = '7a7ace318e9ba3a1ed2c5ddbc96edb93e09be037'
PROPOSAL = 'e1e28d1103d3f9a7df3f7893a132ff97c247d8c3'
FOLDER = 'experiments/host-runtime-pilot'
DIST = 'omp-19.3.0-r1'
CACHE = 'https://mattatgit-centaur.cachix.org'
KEY = 'mattatgit-centaur.cachix.org-1:ouvsfGud6lFrvNNxpE1S5yGkNFm9J2WKtnIm38OSQ58='
SYSTEMS = {'aarch64-linux': 'ARM64', 'x86_64-linux': 'X64'}


def reviewed(name, revision=PILOT):
    return subprocess.check_output(['git', 'show', revision + ':' + FOLDER + '/' + name])


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_sha(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def nix(*args):
    return subprocess.check_output(['nix', '--extra-experimental-features', 'nix-command',
                                   '--option', 'substituters', '', '--option', 'max-jobs', '0',
                                   '--option', 'builders', '', '--option', 'fallback', 'false', *map(str,args)])


def verify_signed_fields(raw, path, info, key, temp):
    """Bind the actual Ed25519 signature to the reviewed Nix v1 fingerprint, including CA paths."""
    fields = {}
    for line in raw.decode().splitlines():
        k, v = line.split(': ', 1)
        fields.setdefault(k, []).append(v)
    refs = sorted('/nix/store/' + ref for ref in fields.get('References', [''])[0].split())
    require(fields['StorePath'] == [path] and fields['NarSize'] == [str(info['narBytes'])]
            and refs == sorted(info['refs']), 'NAR properties differ: ' + path)
    # Nix signs its base32 representation of SHA-256. Compare this representation
    # with the receipt's SRI value before accepting a matching key signature.
    expected = base64.b64decode(info['narHash'].split('-', 1)[1], validate=True)
    value = int.from_bytes(expected, 'little')
    alphabet = '0123456789abcdfghijklmnpqrsvwxyz'
    base32 = ''.join(alphabet[(value >> shift) & 31] for shift in range(255, -1, -5))
    require(fields['NarHash'] == ['sha256:' + base32], 'NAR hash differs: ' + path)
    fingerprint = ';'.join(('1', path, fields['NarHash'][0], fields['NarSize'][0], ','.join(refs)))
    (temp / 'fingerprint').write_bytes(fingerprint.encode())
    name, encoded = key.split(':', 1)
    (temp / 'key.der').write_bytes(bytes.fromhex('302a300506032b6570032100') + base64.b64decode(encoded, validate=True))
    for sig in fields.get('Sig', []):
        if sig.startswith(name + ':'):
            (temp / 'signature').write_bytes(base64.b64decode(sig.split(':', 1)[1], validate=True))
            cmd = ['openssl', 'pkeyutl', '-verify', '-pubin', '-keyform', 'DER', '-inkey', temp/'key.der',
                   '-rawin', '-in', temp/'fingerprint', '-sigfile', temp/'signature']
            if subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                return
    raise ValueError('Missing or invalid expected publisher signature: ' + path)


def prepare(archives, directory):
    directory.mkdir()
    assets = directory / 'assets'
    assets.mkdir()
    pins = json.loads(reviewed('pins.json'))
    locks = reviewed('evidence/upstream-source.json')
    notices = {}
    packages = {}
    for system, suffix in SYSTEMS.items():
        pin = pins[system]
        archive = archives / ('omp-pilot-' + suffix + '.zip')
        require(archive.stat().st_size == pin['archiveBytes'] and file_sha(archive) == pin['archiveSHA256'],
                'Archive differs from accepted build: ' + system)
        receipt_name = system + '-receipt.json'
        receipt = reviewed('evidence/' + receipt_name)
        require(sha(receipt) == pin['receiptSHA256'], 'Receipt hash differs: ' + system)
        r = json.loads(receipt)
        require(r['root'] == pin['root'] and r['publicKey'] == pin['publicKey'] and r['system'] == system
                and r['paths'][r['root']]['narHash'] == pin['narHash'], 'Receipt identity differs: ' + system)
        export = directory / system
        with zipfile.ZipFile(archive) as z:
            require(z.read('receipt.json') == receipt and z.read('source.json') == locks and
                    z.read('public-key.txt').decode().strip() == pin['publicKey'], 'Archive provenance differs')
            z.extractall(export)  # Full archive hash was checked against the immutable pilot.
        (assets / receipt_name).write_bytes(receipt)
        for name, digest in r['notices'].items():
            src = export/'notices'/name
            require(file_sha(src) == digest and notices.get(name,digest) == digest, 'Licence mismatch: ' + name)
            shutil.copyfile(src, assets/name)
            notices[name] = digest
        with tempfile.TemporaryDirectory() as tmp:
            for path, record in r['paths'].items():
                info = export / 'cache' / (Path(path).name.split('-')[0] + '.narinfo')
                verify_signed_fields(info.read_bytes(), path, record, pin['publicKey'], Path(tmp))
        # Direct import into a new logical /nix/store, physically under directory.
        store = export / 'isolated-store'
        nix('copy', '--from', (export/'cache').resolve().as_uri(), '--to', store, '--option', 'require-sigs', 'true',
            '--option', 'trusted-public-keys', pin['publicKey'], pin['root'])
        nix('store', 'verify', '--store', store, '--all', '--sigs-needed', '1', '--option', 'trusted-public-keys', pin['publicKey'])
        actual = json.loads(nix('path-info', '--store', store, '--recursive', '--json', pin['root']))
        inventory = {p:[v['narHash'],v['narBytes'],sorted(v['refs'])] for p,v in r['paths'].items()}
        require({p:[v['narHash'],v['narSize'],sorted(v['references'])] for p,v in actual.items()} == inventory,
                'Copied closure differs: ' + system)
        binary = store / pin['root'].lstrip('/') / 'bin'
        require(file_sha(binary/'.omp-wrapped') == pin['executableSHA256'] and
                file_sha(binary/'omp') == r['launcherSHA256'], 'Executable mismatch: ' + system)
        packages[system] = {k:pin[k] for k in ('root','narHash','executableSHA256','archiveSHA256','receiptSHA256')}
        packages[system].update(paths=r['paths'], pilotPublicKey=pin['publicKey'], launcherSHA256=r['launcherSHA256'],
                                inventorySHA256=sha(json.dumps(inventory, sort_keys=True, separators=(',', ':')).encode()))
        print(system, len(inventory), 'paths verified', flush=True)
    (assets/'upstream-source.json').write_bytes(locks)
    index = reviewed('evidence/closure-license-index.json')
    (assets/'closure-license-index.json').write_bytes(index)
    manifest = dict(schemaVersion=1, distribution=DIST, version='19.3.0', cache=dict(url=CACHE, publicKey=KEY),
                    packages=packages, provenance=dict(pilotRevision=PILOT, upstream=json.loads(locks)['locked'],
                    sourceAndLocksSHA256=sha(locks)), notices=notices, dependencyLicensesSHA256=sha(index),
                    previousManifest=None)
    inputs = directory/'pilot'
    (inputs/'evidence').mkdir(parents=True)
    (inputs/'final-acceptance').mkdir()
    (inputs/'pins.json').write_bytes(reviewed('pins.json'))
    for system in SYSTEMS:
        name=system+'-receipt.json'
        shutil.copyfile(assets/name,inputs/'evidence'/name)
    for file in ('render-installer.py','installer-body.sh'):
        (inputs/'final-acceptance'/file).write_bytes(reviewed('final-acceptance/'+file, PROPOSAL))
    installer = assets/'install-centaur-omp-19.3.0.sh'
    installer.write_bytes(subprocess.check_output(['python3',inputs/'final-acceptance/render-installer.py']))
    manifest['installerSHA256'] = file_sha(installer)
    path = assets/('centaur-' + DIST + '.json')
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    print('Manifest SHA-256', file_sha(path))
    print('Manifest store path', subprocess.check_output(['nix-store','--print-fixed-path','sha256',
                                                         file_sha(path),path.name], text=True).strip())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archives', type=Path)
    parser.add_argument('new_work_directory', type=Path)
    args=parser.parse_args()
    prepare(args.archives, args.new_work_directory.resolve())
