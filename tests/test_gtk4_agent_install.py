"""Runtime setup is explicit and pinned to reviewed publisher and package bytes."""
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
import shutil
import stat
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'gtk4/embedding'))
import agent_install as install


class AgentInstallTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, {'HOME': str(self.home), 'XDG_STATE_HOME': str(self.home / 'state')}).start()
        patch.object(install.updater, 'update_system', return_value='aarch64-linux').start()
        original = Path.is_file
        patch.object(Path, 'is_file', lambda p: p == Path('/etc/NIXOS') or original(p)).start()
        self.job = install.AgentInstall(install.Distribution('file:///unused', 'fixture:public'))

    def complete(self):
        deadline = time.monotonic() + 3
        while self.job.snapshot()['active'] and time.monotonic() < deadline:
            time.sleep(.01)
        state = self.job.snapshot()
        self.assertFalse(state['active'])
        return state

    def test_production_gate_has_no_filesystem_or_network_side_effects(self):
        with patch.object(install, 'PUBLIC_MANIFEST', None), patch.object(install.subprocess, 'Popen') as command:
            job = install.AgentInstall()
            self.assertEqual(job.snapshot()['error'], 'unavailable')
            self.assertFalse(job.start())
            self.assertEqual(list(self.home.iterdir()), [])
            command.assert_not_called()

    def test_public_offer_uses_only_reviewed_cache_and_only_starts_after_click(self):
        pin = install.ManifestPin('/nix/store/fixture', '0' * 64)
        with patch.object(install, 'PUBLIC_MANIFEST', pin), patch.object(install.subprocess, 'Popen') as command:
            job = install.AgentInstall()
            self.assertEqual(job.distribution, install.Distribution(install.updater.CACHE, install.updater.KEY, pin))
            self.assertTrue(job.snapshot()['available'])
            self.assertFalse(job.snapshot()['active'])
            command.assert_not_called()

    def test_wrong_or_unbound_manifest_cannot_authorise_either_architecture(self):
        package = self.job.package
        inventory = {package.root: {'narHash': package.nar_hash, 'narBytes': 10, 'refs': []}}
        digest = install.inventory_digest({package.root: [package.nar_hash, 10, []]})
        fixture = install.RuntimePackage(package.root, digest, package.nar_hash, package.executable_sha256,
                                         package.receipt_sha256, package.archive_sha256)
        metadata = {'root': package.root, 'inventorySHA256': digest, 'narHash': package.nar_hash,
                    'executableSHA256': package.executable_sha256, 'archiveSHA256': package.archive_sha256,
                    'receiptSHA256': package.receipt_sha256, 'paths': inventory}
        value = {'schemaVersion': 1, 'distribution': install.RELEASE, 'version': install.VERSION,
                 'cache': {'url': install.updater.CACHE, 'publicKey': install.updater.KEY},
                 'packages': {'aarch64-linux': metadata, 'x86_64-linux': dict(metadata)}}
        def distribution(raw):
            pin = install.ManifestPin('/nix/store/fixture', hashlib.sha256(raw).hexdigest())
            return install.Distribution(install.updater.CACHE, install.updater.KEY, pin)
        with patch.dict(install.PACKAGES, {system: fixture for system in value['packages']}, clear=True):
            raw = json.dumps(value).encode()
            release = distribution(raw)
            install.verify_release_manifest(raw, release)
            value['packages']['x86_64-linux']['paths'] = {}
            changed = json.dumps(value).encode()
            with self.assertRaises(install.InstallError):
                install.verify_release_manifest(changed, release)
            # Even a separately pinned manifest must match the reviewed
            # inventory on the other architecture before this device installs.
            with self.assertRaises(install.InstallError):
                install.verify_release_manifest(changed, distribution(changed))
            del value['packages']['x86_64-linux']
            incomplete = json.dumps(value).encode()
            with self.assertRaises(install.InstallError):
                install.verify_release_manifest(incomplete, distribution(incomplete))

    @unittest.skipUnless(shutil.which(install.OPENSSL), 'OpenSSL is supplied in the packaged application')
    def test_content_addressed_attestation_rejects_invalid_signature_with_correct_publisher_name(self):
        # A real Nix narinfo fingerprint and signature from the accepted pilot.
        signer = 'centaur-omp-pilot-aarch64-linux-46386775682-1-1'
        key = signer + ':pjFTF5/6BaLiGJL6ZDxrq0ewIKr8hM6uPFj3mcnXTr8='
        job = install.AgentInstall(install.Distribution('file:///fixture', key))
        refs = ['0hhgbij2wvdb35m9awyd6n90jd1rxx82-gcc-16.2.0-libgcc',
                '1q857rs68rs3gijls9wdnsjqnwnv5zd8-glibc-2.44-57', 'hs142rv75ssn0g6di4ivp94ii7kgywdp-alsa-lib-1.2.16.1',
                Path(job.package.root).name, 's917qb2kqp51yynvmz1s0jvwv9ksr5h6-omp-native-19.3.0',
                'w79cl5jdx1hggkmy4miwhb1j9w1pb7qg-gcc-16.2.0-lib', 'wracfw0cwjhsqw4flihn2mjww2h17jdy-libpulseaudio-17.0']
        info = {'narHash': job.package.nar_hash, 'narSize': 268273384,
                'signatures': [signer + ':IjpeY5+EoQDxtm/5z1YU5tt4Ikg1rj0v0LK7RdZuywYXE3VVh8bwLWoiYeTFIKEtWe2TzZoH6CaP5LHw+PnBBg=='],
                'references': ['/nix/store/' + ref for ref in refs]}
        real_run = job._run
        def run(args, *rest):
            if args[0] == 'nix':
                return b'1xxhr1wm4fc1pa4njrfvnvcjnp346q4ypxfyvzp4p14b3igx2gnx'
            return real_run(args, *rest)
        with patch.object(job, '_run', side_effect=run):
            job._verify_attestation(job.package.root, info)
            info['signatures'] = [signer + ':' + base64.b64encode(bytes(64)).decode()]
            with self.assertRaises(install.InstallError):
                job._verify_attestation(job.package.root, info)

    def test_another_installation_across_process_lock_can_retry(self):
        with install.updater.installation_lock():
            self.assertTrue(self.job.start())
            self.assertEqual(self.complete()['error'], 'busy')
            self.assertFalse(install.managed_profile().exists())
        with patch.object(self.job, '_install', return_value=None):
            self.assertTrue(self.job.start())
            self.assertEqual(self.complete()['phase'], 'installed')

    def test_duplicate_start_cancels_one_transfer_then_allows_retry(self):
        started = threading.Event()
        def transfer(_):
            started.set()
            self.job._run([sys.executable, '-c', 'import time; time.sleep(15)'], 'cache')
        with patch.object(self.job, '_install', side_effect=transfer) as work:
            self.assertTrue(self.job.start())
            self.assertTrue(started.wait(timeout=2))
            self.assertTrue(self.job.snapshot()['cancellable'])
            self.assertFalse(self.job.start())
            self.assertTrue(self.job.cancel())
            self.assertFalse(self.job.cancel())
            self.assertEqual(self.complete()['phase'], 'cancelled')
            self.assertEqual(work.call_count, 1)
        self.assertFalse(install.managed_profile().is_symlink())
        with patch.object(self.job, '_install', side_effect=install.InstallError('space')):
            self.assertTrue(self.job.start())
            self.assertEqual(self.complete()['error'], 'space')

    def test_trust_required_without_activating_or_changing_config(self):
        with patch.object(self.job, '_run', return_value=b'unrelated-key:public') as commands:
            self.job.start()
            self.assertEqual(self.complete()['error'], 'trust')
            self.assertEqual(commands.call_count, 1)
            self.assertFalse(install.managed_profile().exists())

    def test_documented_daemon_only_trust_requires_loaded_administrator_configuration(self):
        config = self.home / 'centaur-cache.conf'
        config.write_text('# Managed by Centaur cache setup v1\nrequire-sigs = true\n'
                          'extra-trusted-public-keys = ' + install.updater.KEY + '\n')
        protected = SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_uid=0, st_size=config.stat().st_size)
        with patch.object(install, 'DAEMON_CONFIG', config), patch.object(Path, 'lstat', return_value=protected):
            self.assertTrue(install.official_daemon_key(install.updater.KEY))
            protected.st_mode |= 0o020
            self.assertFalse(install.official_daemon_key(install.updater.KEY))
        self.job = install.AgentInstall()
        self.assertEqual(self.job.distribution.signer, install.updater.KEY)
        with patch.object(install, 'official_daemon_key', return_value=True):
            with patch.object(self.job, '_run', side_effect=[b'unrelated:key', b'/unrelated/dropin.conf']):
                self.job.start()
                self.assertEqual(self.complete()['error'], 'trust')
            loaded = str(next(iter(install.DAEMON_DROPINS))).encode()
            with patch.object(self.job, '_run', side_effect=[b'unrelated:key', loaded]) as commands, \
                 patch.object(self.job, '_verify_publication', side_effect=install.InstallError('unavailable')) as publication:
                self.job.start()
                self.assertEqual(self.complete()['error'], 'unavailable')
                publication.assert_called_once()
                self.assertEqual(commands.call_args_list[-1].args[0][:2], ['systemctl', 'show'])
        self.assertFalse(install.managed_profile().exists())

    def test_unpublished_path_is_distinguished_from_network_failure(self):
        command = [sys.executable, '-c', 'import sys; sys.exit(sys.argv[1])']
        for detail, code in [('HTTP 404 Not Found', 'unavailable'), ('could not connect', 'cache')]:
            with self.subTest(code=code), self.assertRaises(install.InstallError) as error:
                self.job._run([*command, detail], 'cache', missing_public_path=True)
            self.assertEqual(error.exception.code, code)

    def test_inventory_change_at_same_path_is_detected(self):
        package = self.job.package
        metadata = {package.root: dict(narHash='changed', narSize=12, references=[])}
        with self.assertRaises(install.InstallError) as error:
            install.verified_inventory(json.dumps(metadata), package)
        self.assertEqual(error.exception.code, 'verification')

    def test_generation_protects_existing_directory_and_unrelated_symlink(self):
        profile = install.managed_profile()
        profile.parent.mkdir(parents=True)
        profile.mkdir()
        with self.assertRaises(install.InstallError):
            install.profile_generation(profile)
        profile.rmdir()
        profile.symlink_to(self.home / 'some-other-profile')
        with self.assertRaises(install.InstallError):
            install.profile_generation(profile)

    def test_disk_full_during_transfer_classified_without_path_disclosure(self):
        with self.assertRaises(install.InstallError) as error:
            self.job._run([sys.executable, '-c', 'import sys; sys.exit("no space left: private-path")'], 'cache')
        self.assertEqual(error.exception.code, 'space')
        self.assertNotIn('private-path', str(error.exception))

    def test_direct_cache_fallback_consumes_observed_compressed_byte_events(self):
        cache = 'https://signed.fixture'
        url = cache + '/nar/object.nar.xz'
        values = []
        tracker = install.DownloadProgress(cache, {url: 256}, lambda done, total: values.append((done, total)))
        events = [{'action': 'start', 'id': 2, 'type': 101, 'fields': [url]},
                  {'action': 'result', 'id': 2, 'type': 105, 'fields': [160]}]
        lines = ''.join('@nix ' + json.dumps(event) + '\n' for event in events)
        self.job._run([sys.executable, '-c', 'import sys; sys.stderr.write(sys.argv[1])', lines],
                      'cache', progress=tracker)
        tracker.flush()
        self.assertEqual(values[-1], (160, 256))
