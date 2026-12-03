"""Check the public installer in a packaged candidate or retest the local signed pilot.

Use --public-package /nix/store/...-centaur-gtk4-preview-0.4.0-preview on each
disposable NixOS system with the documented public cache trust configured.
The positional pilot mode uses the original private cache and its separate key.
"""
import argparse
import base64
import functools
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

PILOT_KEYS = {
    'aarch64-linux': 'centaur-omp-pilot-aarch64-linux-46386775682-1-1:pjFTF5/6BaLiGJL6ZDxrq0ewIKr8hM6uPFj3mcnXTr8=',
    'x86_64-linux': 'centaur-omp-pilot-x86_64-linux-46386775682-1-1:34qpgBVVkV7LK69idkBbeZ8zSyGx5V+rRqSJqqu0NRM=',
}


class Cache(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def copyfile(self, source, target):
        try:
            super().copyfile(source, target)
        except (BrokenPipeError, ConnectionResetError):
            pass  # The cancellation trial closes the request in mid-transfer.


def run(job, *, cancel_on_bytes=False, expected_error=None):
    assert job.start()
    assert not job.start()
    states = set()
    maximum = 0
    stop_requested = False
    deadline = time.monotonic() + 900
    while True:
        state = job.snapshot()
        states.add(state['phase'])
        maximum = max(maximum, state['bytesDone'])
        if cancel_on_bytes and maximum and not stop_requested:
            assert job.cancel()
            stop_requested = True
        if not state['active']:
            break
        if time.monotonic() > deadline:
            raise RuntimeError('Test timed out')
        time.sleep(.02)
    print('phases:', sorted(states), 'received:', maximum, 'terminal:', state['phase'], state['error'], flush=True)
    if expected_error:
        assert state['phase'] == 'failed' and state['error'] == expected_error, state
    else:
        assert state['phase'] == ('cancelled' if cancel_on_bytes else 'installed'), state
    return maximum


def check_public(install, work):
    if os.geteuid() == 0:
        raise RuntimeError('Run the public check as an ordinary NixOS user.')
    distribution = install.public_distribution()
    assert distribution is not None
    assert distribution.cache == 'https://mattatgit-centaur.cachix.org'
    assert distribution.signer == install.updater.KEY
    profile = install.managed_profile()
    def public_job():
        job = install.AgentInstall()
        assert job.distribution == distribution and job.snapshot()['available']
        return job

    # Each logical store starts empty, even if the native OS already has OMP.
    # A real production job verifies the manifest and signatures before download.
    # A local alternate store has no daemon. Use its documented public config
    # there when the actual desktop daemon is configured via the systemd helper.
    keys = subprocess.check_output([*install.NIX, 'config', 'show', 'trusted-public-keys'], text=True).split()
    helper_config = Path('/etc/nix/centaur-cache.conf')
    if distribution.signer not in keys:
        assert helper_config.is_file() and helper_config.stat().st_uid == 0
        assert ('extra-trusted-public-keys = ' + distribution.signer) in helper_config.read_text().splitlines()
        os.environ['NIX_CONFIG'] = 'include ' + str(helper_config)
    os.environ['NIX_REMOTE'] = 'local?root=' + str(work / 'cancel-store')
    job = public_job()
    assert run(job, cancel_on_bytes=True) > 0
    assert not profile.is_symlink() and not profile.exists()

    os.environ['NIX_REMOTE'] = 'local?root=' + str(work / 'cold-store')
    job = public_job()
    package = job.package
    cache = ['--store', distribution.cache]
    remote = install.verified_inventory(job._run(
        [*install.NIX, 'path-info', *cache, '--recursive', '--json', package.root], 'cache'), package)
    local = install.path_info(json.loads(job._run(
        [*install.NIX, 'path-info', '--offline', '--json', *remote], 'local', codes=(0, 1))))
    assert set(remote) == set(local) and all(info is None for info in local.values())

    # Transfer and verify contents in the alternate store. Executing OMP and
    # activating its canonical /nix/store path are verified in the native store below.
    job._transfer(remote, local, list(remote))
    raw = job._run([*install.NIX, 'path-info', '--offline', '--recursive', '--json', package.root], 'verification')
    copied = install.verified_inventory(raw, package)
    job._run([*install.NIX, 'store', 'verify', '--offline', '--recursive', '--sigs-needed', '1',
              '--option', 'trusted-public-keys', distribution.signer, package.root], 'verification')
    received = job.snapshot()['bytesDone']
    assert received > 0 and len(copied) == len(remote)
    print('Anonymous cold transfer:', len(copied), 'verified paths;', received, 'compressed bytes;', package.root, flush=True)

    del os.environ['NIX_REMOTE']
    os.environ.pop('NIX_CONFIG', None)
    run(public_job())
    assert profile.resolve() == Path(package.root)
    previous = os.readlink(profile)
    result = subprocess.check_output([str(profile / 'bin/omp'), '--version']).strip()
    assert result == b'omp/19.3.0'
    run(public_job())
    assert profile.resolve() == Path(package.root) and os.readlink(profile) == previous
    print(install.updater.update_system(), result.decode(), 'activated; repeated installation preserved its generation', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('cache', type=Path, nargs='?', help='Directory containing the signed private pilot cache')
    mode.add_argument('--public-package', type=Path, help='Exact packaged Centaur candidate')
    args = parser.parse_args()
    modules = ((args.public_package.resolve(strict=True) / 'share/centaur-gtk4-test') if args.public_package
               else Path(__file__).resolve().parents[1] / 'gtk4/embedding')
    assert (modules / 'agent_install.py').is_file(), 'Candidate does not contain the managed installer'
    sys.path.insert(0, str(modules))
    sys.dont_write_bytecode = True
    import agent_install as install
    system = install.updater.update_system()
    package = install.PACKAGES[system]
    with tempfile.TemporaryDirectory(prefix='centaur-runtime-accept-') as temp:
        work = Path(temp)
        home = work / 'home'
        home.mkdir(mode=0o700)
        # No owner or service credentials enter the test process.
        path = os.environ['PATH']
        os.environ.clear()
        os.environ.update(HOME=str(home), PATH=path, XDG_STATE_HOME=str(home / 'state'))
        if args.public_package:
            candidate_paths = subprocess.check_output(
                [*install.NIX, 'path-info', '--offline', '--recursive', str(args.public_package.resolve())],
                text=True).splitlines()
            assert all(p.root not in candidate_paths for p in install.PACKAGES.values()), 'Centaur must not pull in OMP'
            check_public(install, work)
            return
        cache = args.cache.resolve(strict=True)
        key = PILOT_KEYS[system]
        assert (cache / 'nix-cache-info').is_file()
        os.environ['NIX_CONFIG'] = 'extra-trusted-public-keys = ' + key
        handler = functools.partial(Cache, directory=cache)
        with http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            dist = install.Distribution('http://127.0.0.1:' + str(server.server_port), key)
            assert not install.AgentInstall(None).start()
            profile = install.managed_profile()
            for trial in ('cancel', 'cold-copy'):
                # A fresh logical store forces a real, measured compressed download.
                os.environ['NIX_REMOTE'] = 'local?root=' + str(work / 'empty-store')
                job = install.AgentInstall(dist)
                if trial == 'cancel':
                    assert run(job, cancel_on_bytes=True) > 0
                    assert not profile.is_symlink()
                else:
                    # Activation must use the native NixOS store; this alternate
                    # store deliberately has a different physical location.
                    remote = install.verified_inventory(job._run([*install.NIX, 'path-info', '--store', dist.cache,
                                '--recursive', '--json', package.root], 'cache'), package)
                    local = json.loads(job._run([*install.NIX, 'path-info', '--offline', '--json', *remote],
                                                'local', codes=(0, 1)))
                    missing = [p for p in remote if local[p] is None]
                    assert missing
                    job._transfer(remote, local, missing)
                    checked = job._run([*install.NIX, 'path-info', '--offline', '--recursive', '--json', package.root], 'local')
                    install.verified_inventory(checked, package)
                    job._run([*install.NIX, 'store', 'verify', '--offline', '--no-trust', '--recursive', package.root], 'verification')
                    assert job.snapshot()['bytesDone'] > 0
                    print('verified copied closure:', len(remote), 'paths;', job.snapshot()['bytesDone'], 'compressed bytes', flush=True)
            del os.environ['NIX_REMOTE']
            run(install.AgentInstall(dist))
            assert str(profile.resolve()) == package.root
            generation = os.readlink(profile)
            assert subprocess.check_output([str(profile / 'bin/omp'), '--version']).strip() == b'omp/19.3.0'
            run(install.AgentInstall(dist))
            assert generation == os.readlink(profile)
            print(system, 'verified exact managed generation, version and repeat installation', flush=True)
            # The directory contains only one changed signature; the signed
            # inventory still matches. A local cache hit must not bypass this.
            bad = work / 'bad-cache'
            bad.mkdir()
            root_record = Path(package.root).name[:32] + '.narinfo'
            for record in [cache / 'nix-cache-info', *cache.glob('*.narinfo')]:
                if record.name != root_record:
                    (bad / record.name).symlink_to(record)
                    continue
                prefix = 'Sig: ' + key.split(':', 1)[0] + ':'
                lines = record.read_text().splitlines()
                assert any(line.startswith(prefix) for line in lines)
                invalid = prefix + base64.b64encode(bytes(64)).decode()
                (bad / root_record).write_text('\n'.join(invalid if line.startswith(prefix) else line
                                                       for line in lines) + '\n')
            run(install.AgentInstall(install.Distribution(bad.as_uri(), key)), expected_error='verification')
            assert generation == os.readlink(profile)
            run(install.AgentInstall(install.Distribution((work / 'absent-cache').as_uri(), key)),
                expected_error='cache')
            assert generation == os.readlink(profile)
            print('invalid cache signature and unavailable cache preserved the previous generation', flush=True)
            server.shutdown()


if __name__ == '__main__':
    main()
