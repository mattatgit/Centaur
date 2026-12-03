"""Explicit, binary-cache-only installation into the dedicated Host runtime profile."""
import base64
from dataclasses import dataclass
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import threading
import time
from typing import Optional

from cache_transfer import measured_cache, RelayUnavailable
from download_progress import DownloadProgress, download_plan, path_info
import updater


@dataclass(frozen=True)
class RuntimePackage:
    root: str
    inventory_sha256: str
    nar_hash: str
    executable_sha256: str
    receipt_sha256: str
    archive_sha256: str


# Full closure digests from the two approved 19.3.0 receipts rendered by
# experiments/host-runtime-pilot/final-acceptance/render-installer.py at e1e28d1.
# These store paths are never evaluated as flakes or derivations.
PACKAGES = {
    'aarch64-linux': RuntimePackage('/nix/store/n6fh4fz76ifn9q421n893m075dmxhd4m-omp-19.3.0',
                                    '08d0cc5b029d5db28a0f798b17a64a4cebacc7bd02583fe84ffbe3d44147614f',
                                    'sha256-3T7RXxyLhEvu39716wk2ZFwr2bbbZWmJuoE5UnnIsPc=',
                                    '31f3fe2678e5f6e81d34ff54363de24b1a8965906c3a6980ed64f40780d67253',
                                    '6989eb62f01f6a5d7b5062c164e3ea5bde24c2c330c40478b69a1ba041764a31',
                                    'd726d8f82dd8c0e561cc2679a8564ad15e0e9d9ce4efdc2d8225b36cd7a31c3f'),
    'x86_64-linux': RuntimePackage('/nix/store/r42rqmkv0a5fkrpsb9wgj9wjdxv1hq04-omp-19.3.0',
                                   'b63e78ab8268158993aafce7e5e6a70c2b1effe4cdb4d33e2f696cb456ee9b80',
                                   'sha256-ThMU/MB90UYO60G+R2PUfalomMoj4f1EUG24yk5cikA=',
                                   'ff66b9bfaf91efedadf6ad8c51b2c429cbebbbbba3d857df7de9dd467c714713',
                                   '6c5fa3fa979bceed282779a9151ab614561a42a489a21dc6821abd0819bf16aa',
                                   '37d0993e94db6f5a46559375fcf698fb15cda76987678a4a5e10aba2c854d821'),
}
VERSION = '19.3.0'
RELEASE = 'omp-19.3.0-r1'
OPENSSL = 'openssl'


@dataclass(frozen=True)
class ManifestPin:
    store_path: str
    sha256: str


@dataclass(frozen=True)
class Distribution:
    cache: str
    signer: str
    manifest: Optional[ManifestPin] = None


# This candidate pins an immutable publication. There is no environment,
# project, RPC or Settings override for this trust decision.
PUBLIC_MANIFEST = ManifestPin('/nix/store/gibsvnzjyafpfns1in7nv7gpzlqfyz40-centaur-omp-19.3.0-r1.json',
                             '3158c19b1441d2db03308b0cc8effda1eeb2e2cc87911a6da1dfe95c85b2f3b6')


def public_distribution():
    if PUBLIC_MANIFEST is None:
        return None
    return Distribution(updater.CACHE, updater.KEY, PUBLIC_MANIFEST)


OPTIONS = ['--option', 'max-jobs', '0', '--option', 'builders', '',
           '--option', 'fallback', 'false', '--option', 'require-sigs', 'true',
           '--option', 'substituters', '']
NIX = ['nix', '--extra-experimental-features', 'nix-command', *OPTIONS]
MESSAGES = {
    'unsupported': 'Agent setup supports ARM64 and x86-64 NixOS.',
    'unavailable': 'The signed agent download is not available yet.',
    'cache': 'Could not read the signed agent download. Check your connection and retry.',
    'trust': 'Nix does not trust the agent download. Check the Centaur installation guide’s cache setup and retry.',
    'verification': 'The agent package could not be verified. Your previous installation is preserved.',
    'space': 'There is not enough space for the agent. Free some disk space and retry.',
    'busy': 'Another installation or update is in progress. Wait for it to finish and retry.',
    'profile': 'The managed agent profile changed or could not be activated. Check it and retry.',
    'local': 'Could not access the local Nix installation. Check the Centaur installation guide and retry.',
    'timeout': 'Agent setup timed out. Check your connection and retry.',
}


class InstallError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(MESSAGES[code])


class Cancelled(Exception):
    pass


def managed_profile():
    state = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state')
    return state / 'nix/profiles/centaur-omp'


DAEMON_CONFIG = Path('/etc/nix/centaur-cache.conf')
DAEMON_DROPINS = {Path('/etc/systemd') / directory / 'nix-daemon.service.d/90-centaur-cache.conf'
                  for directory in ('system.control', 'system')}


def official_daemon_key(signer):
    # The supported cache setup helper configures the daemon, not the desktop
    # process. Recognise only its fixed administrator-owned configuration.
    if signer != updater.KEY:
        return False
    try:
        attributes = DAEMON_CONFIG.lstat()
        if (not stat.S_ISREG(attributes.st_mode) or attributes.st_uid != 0
                or attributes.st_mode & 0o022 or attributes.st_size > 4096):
            return False
        fields = DAEMON_CONFIG.read_bytes().splitlines()
        return (b'# Managed by Centaur cache setup v1' in fields
                and b'require-sigs = true' in fields
                and ('extra-trusted-public-keys = ' + signer).encode() in fields)
    except OSError:
        return False


def inventory_digest(canonical):
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def verified_inventory(raw, package):
    try:
        paths = path_info(json.loads(raw))
        canonical = {p: [v['narHash'], v['narSize'], sorted(v['references'])] for p, v in paths.items()}
        if package.root not in paths or inventory_digest(canonical) != package.inventory_sha256:
            raise ValueError()
        return paths
    except (ValueError, KeyError, TypeError):
        raise InstallError('verification') from None


def verify_release_manifest(raw, distribution):
    if hashlib.sha256(raw).hexdigest() != distribution.manifest.sha256:
        raise InstallError('verification')
    try:
        value = json.loads(raw)
        if (value['schemaVersion'] != 1 or value['distribution'] != RELEASE or value['version'] != VERSION
                or value['cache']['url'] != distribution.cache or value['cache']['publicKey'] != distribution.signer
                or set(value['packages']) != set(PACKAGES)):
            raise ValueError()
        for system, expected in PACKAGES.items():
            package = value['packages'][system]
            exact = {'root': expected.root, 'narHash': expected.nar_hash,
                     'inventorySHA256': expected.inventory_sha256, 'executableSHA256': expected.executable_sha256,
                     'archiveSHA256': expected.archive_sha256, 'receiptSHA256': expected.receipt_sha256}
            if any(package[key] != val for key, val in exact.items()):
                raise ValueError()
            records = {p: [v['narHash'], v['narBytes'], sorted(v['refs'])] for p, v in package['paths'].items()}
            if inventory_digest(records) != expected.inventory_sha256:
                raise ValueError()
    except (ValueError, KeyError, TypeError, AttributeError):
        raise InstallError('verification') from None


def profile_generation(profile):
    if not profile.is_symlink():
        if profile.exists():
            raise InstallError('profile')
        return None
    link = Path(os.readlink(profile))
    # Only switch a profile managed by Nix, preserving every old generation.
    link = link if link.is_absolute() else profile.parent / link
    if (link.parent != profile.parent or not re.fullmatch(r'centaur-omp-\d+-link', link.name)
            or not link.is_symlink() or not (profile / 'bin/omp').is_file()):
        raise InstallError('profile')
    return str(link)


class AgentInstall:
    """One job observed by Settings and Projects. No work starts in the constructor."""
    def __init__(self, distribution=...):
        if distribution is ...:
            distribution = public_distribution()
        self.distribution = distribution
        self.package = PACKAGES.get(updater.update_system()) if Path('/etc/NIXOS').is_file() else None
        self._lock = threading.RLock()
        self._stop = threading.Event()
        code = 'unsupported' if self.package is None else 'unavailable' if distribution is None else ''
        self._state = dict(phase='idle', active=False, cancellable=False, available=not code,
                           bytesDone=0, bytesTotal=None, message=MESSAGES.get(code, ''), error=code, version=VERSION)

    def snapshot(self):
        with self._lock:
            return self._state.copy()

    def _set(self, **updates):
        with self._lock:
            self._state.update(updates)

    def start(self):
        with self._lock:
            if self._state['active'] or not self._state['available']:
                return False
            self._stop.clear()
            self._set(phase='downloading', active=True, cancellable=True, bytesDone=0, bytesTotal=None,
                      error='', message='Checking the signed agent download…')
            threading.Thread(target=self._work, name='centaur-agent-install').start()
            return True

    def cancel(self):
        with self._lock:
            if not self._state['cancellable']:
                return False
            self._stop.set()
            self._set(cancellable=False, message='Cancelling…')
            return True

    def _check_cancel(self):
        if self._stop.is_set():
            raise Cancelled()

    def _work(self):
        phase, code, message = 'failed', 'local', MESSAGES['local']
        try:
            with updater.installation_lock():
                profile = managed_profile()
                profile.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with open(str(profile) + '.install-lock', 'a') as lock:
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        raise InstallError('busy') from None
                    self._install(profile)
            phase, code, message = 'installed', '', 'Centaur agent installed'
        except Cancelled:
            phase, code, message = 'cancelled', '', 'Installation cancelled.'
        except (InstallError, updater.UpdateError, OSError) as error:
            if isinstance(error, InstallError):
                code = error.code
            elif isinstance(error, updater.UpdateError):
                code = 'busy'
            else:
                code = 'space' if error.errno in (errno.ENOSPC, errno.EDQUOT) else 'local'
            phase, message = 'failed', MESSAGES[code]
        finally:
            self._set(phase=phase, error=code, message=message, cancellable=False, active=False)

    def _run(self, args, failure, *, tick=None, progress=None, timeout=300, codes=(0,), env=None,
             missing_public_path=False):
        self._check_cancel()
        with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
            # The daemon may deliver internal-json transfer events on stderr.
            # pread leaves the subprocess's append position untouched.
            position = 0
            def report_progress():
                nonlocal position
                if progress is None:
                    return
                while chunk := os.pread(errors.fileno(), 65536, position):
                    complete = chunk.rfind(b'\n') + 1
                    if not complete and len(chunk) < 65536:
                        break
                    consumed = complete or len(chunk)
                    for line in chunk[:consumed].splitlines():
                        progress.feed(line.decode('utf-8', 'replace'))
                    position += consumed
                progress.tick()

            with subprocess.Popen(args, stdout=output, stderr=errors, stdin=subprocess.DEVNULL, env=env) as child:
                deadline = time.monotonic() + timeout
                try:
                    while child.poll() is None:
                        self._check_cancel()
                        if tick:
                            tick()
                        report_progress()
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise InstallError('timeout')
                        try:
                            child.wait(timeout=min(.15, remaining))
                        except subprocess.TimeoutExpired:
                            continue
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait()
                self._check_cancel()
                report_progress()
                if child.returncode not in codes:
                    errors.seek(max(0, errors.tell() - 8192))
                    detail = errors.read().lower()
                    if b'no space left' in detail or b'disk quota' in detail:
                        raise InstallError('space')
                    if missing_public_path and (b'is not valid' in detail or re.search(rb'\b404\b', detail)):
                        raise InstallError('unavailable')
                    if failure == 'cache' and (b'lacks a signature' in detail or b'not trusted' in detail):
                        raise InstallError('trust')
                    raise InstallError(failure)
            output.seek(0)
            result = output.read(2_000_001)
            if len(result) > 2_000_000:
                raise InstallError('verification')
            return result

    def _install(self, profile):
        distribution, package = self.distribution, self.package
        root = package.root
        generation = profile_generation(profile)
        keys = self._run([*NIX, 'config', 'show', 'trusted-public-keys'], 'local').decode().split()
        if distribution.signer not in keys:
            if not official_daemon_key(distribution.signer):
                raise InstallError('trust')
            active = self._run(['systemctl', 'show', 'nix-daemon.service', '--property=DropInPaths', '--value'],
                               'trust', timeout=10).decode().split()
            if not DAEMON_DROPINS.intersection(map(Path, active)):
                raise InstallError('trust')
        if distribution.manifest is not None:
            self._verify_publication()
        elif distribution.cache == updater.CACHE:
            raise InstallError('verification')

        # Verify the cache, even when this machine already has the same store
        # paths. A rebuild of this upstream recipe can have different contents.
        remote_args = ['--store', distribution.cache, '--recursive']
        raw = self._run([*NIX, 'path-info', *remote_args, '--json', root], 'cache',
                        missing_public_path=distribution.manifest is not None)
        remote = verified_inventory(raw, package)
        signer_prefix = distribution.signer.split(':', 1)[0] + ':'
        if not all(any(signature.startswith(signer_prefix) for signature in v.get('signatures', []))
                   for v in remote.values()):
            raise InstallError('verification')
        for path, info in remote.items():
            if info.get('ca'):
                self._verify_attestation(path, info)
        self._run([*NIX, 'store', 'verify', *remote_args, '--no-contents', '--sigs-needed', '1',
                   '--option', 'trusted-public-keys', distribution.signer, root], 'verification')
        try:
            local = path_info(json.loads(self._run([*NIX, 'path-info', '--offline', '--json', *remote],
                                                  'local', codes=(0, 1))))
        except (ValueError, TypeError):
            raise InstallError('local') from None
        if set(remote) != set(local):
            raise InstallError('local')
        missing = [p for p in remote if local[p] is None]
        if missing:
            self._transfer(remote, local, missing)
        with self._lock:
            self._check_cancel()
            self._set(phase='verifying', cancellable=False, message='Verifying the agent…')

        with tempfile.TemporaryDirectory(prefix='centaur-agent-') as stage:
            # Retain the downloaded closure across verification and activation.
            self._run(['nix-store', *OPTIONS, '--option', 'substitute', 'false', '--add-root',
                       str(Path(stage) / 'candidate'), '--indirect', '--realise', root], 'verification')
            raw = self._run([*NIX, 'path-info', '--offline', '--recursive', '--json', root], 'verification')
            verified_inventory(raw, package)
            self._run([*NIX, 'store', 'verify', '--offline', '--no-trust', '--recursive', root], 'verification')
            env = {'HOME': stage, 'PATH': '/run/current-system/sw/bin', 'PI_OFFLINE': '1', 'DISABLE_AUTOUPDATER': '1'}
            version = self._run([root + '/bin/omp', '--version'], 'verification', env=env, timeout=20)
            if version.strip() != ('omp/' + VERSION).encode():
                raise InstallError('verification')
            if profile_generation(profile) != generation:
                raise InstallError('profile')
            self._set(phase='activating', message='Activating the agent…')
            if profile.resolve() != Path(root):
                self._run(['nix-env', *OPTIONS, '--option', 'substitute', 'false',
                           '--profile', str(profile), '--set', root], 'profile')
            if profile.resolve() != Path(root):
                raise InstallError('profile')

    def _verify_publication(self):
        pin = self.distribution.manifest
        root = pin.store_path
        if (not re.fullmatch(r'/nix/store/[0-9a-df-np-sv-z]{32}-centaur-omp-19\.3\.0-r1\.json', root)
                or not re.fullmatch(r'[0-9a-f]{64}', pin.sha256)):
            raise InstallError('verification')
        raw = self._run([*NIX, 'path-info', '--store', self.distribution.cache, '--json', root], 'cache',
                        missing_public_path=True)
        try:
            metadata = path_info(json.loads(raw))[root]
            if metadata['references'] != [] or not 0 < metadata['narSize'] <= 1_000_000:
                raise ValueError()
        except (ValueError, TypeError, KeyError):
            raise InstallError('verification') from None
        self._verify_attestation(root, metadata)
        self._run([*NIX, 'copy', '--from', self.distribution.cache, '--no-recursive', root], 'cache')
        verify_release_manifest(self._run([*NIX, 'store', 'cat', '--offline', root], 'verification'), self.distribution)

    def _verify_attestation(self, path, metadata):
        # Nix considers content-addressed paths trusted even with --sigs-needed.
        # Verify Cachix's Ed25519 signature over the standard Nix fingerprint.
        try:
            signer, encoded_key = self.distribution.signer.split(':', 1)
            key = base64.b64decode(encoded_key, validate=True)
            signatures = [base64.b64decode(sig[len(signer)+1:], validate=True)
                          for sig in metadata['signatures'] if sig.startswith(signer + ':')]
            if len(key) != 32 or len(signatures) != 1 or len(signatures[0]) != 64:
                raise ValueError()
            nar_hash = metadata['narHash']
            if not nar_hash.startswith('sha256-'):
                raise ValueError()
            nix32 = self._run([*NIX, 'hash', 'convert', '--to', 'nix32', nar_hash], 'verification').decode().strip()
            if not re.fullmatch(r'[0-9a-df-np-sv-z]{52}', nix32):
                raise ValueError()
            fingerprint = ';'.join(['1', path, 'sha256:' + nix32, str(metadata['narSize']),
                                    ','.join(sorted(metadata['references']))])
        except (ValueError, TypeError, KeyError, AttributeError):
            raise InstallError('verification') from None
        with tempfile.TemporaryDirectory(prefix='centaur-publisher-') as temporary:
            stage = Path(temporary)
            # RFC 8410 SubjectPublicKeyInfo for Ed25519, followed by the 32-byte key.
            (stage / 'key.der').write_bytes(bytes.fromhex('302a300506032b6570032100') + key)
            (stage / 'signature').write_bytes(signatures[0])
            (stage / 'message').write_bytes(fingerprint.encode())
            self._run([OPENSSL, 'pkeyutl', '-verify', '-pubin', '-keyform', 'DER', '-rawin',
                       '-inkey', str(stage / 'key.der'), '-sigfile', str(stage / 'signature'),
                       '-in', str(stage / 'message')], 'verification')

    def _transfer(self, remote, local, missing):
        cache = self.distribution.cache
        try:
            plan = download_plan(cache, remote, local)
        except (KeyError, ValueError, TypeError):
            plan = None
        tracker = DownloadProgress(cache, plan, lambda done, total: self._set(bytesDone=done, bytesTotal=total))
        self._set(message='Downloading the agent…')
        def copy(source, tick=None, progress=None):
            self._run([*NIX, '--log-format', 'internal-json', 'copy', '--from', source, '--no-recursive', *missing],
                      'cache', tick=tick, progress=progress, timeout=1200)
        try:
            if cache.startswith('https://') or cache.startswith('http://'):
                try:
                    with measured_cache(cache, tracker) as (source, poll):
                        try:
                            copy(source, poll)
                        except InstallError:
                            poll()
                            raise
                except RelayUnavailable:
                    self._set(message='Downloading directly from the signed cache…')
                    copy(cache, progress=tracker)
            else:
                copy(cache)
        except ValueError:
            raise InstallError('verification') from None
        finally:
            tracker.flush()
