"""Exercise the signed pilot using an isolated HOME and a read-only, local pilot cache.

Run on a disposable NixOS test system with the original pilot cache staged locally.
No account, system trust change or public release is needed.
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'gtk4/embedding'))
import agent_install as install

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cache', type=Path)
    args = parser.parse_args()
    cache = args.cache.resolve(strict=True)
    system = install.updater.update_system()
    package = install.PACKAGES[system]
    key = PILOT_KEYS[system]
    assert (cache / 'nix-cache-info').is_file()
    with tempfile.TemporaryDirectory(prefix='centaur-runtime-accept-') as temp:
        work = Path(temp)
        home = work / 'home'
        home.mkdir(mode=0o700)
        # No owner or service credentials enter the test process.
        path = os.environ['PATH']
        os.environ.clear()
        os.environ.update(HOME=str(home), PATH=path, XDG_STATE_HOME=str(home / 'state'),
                          NIX_CONFIG='extra-trusted-public-keys = ' + key)
        handler = functools.partial(Cache, directory=cache)
        with http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            dist = install.Distribution('http://127.0.0.1:' + str(server.server_port), key)
            assert not install.AgentInstall().start()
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
