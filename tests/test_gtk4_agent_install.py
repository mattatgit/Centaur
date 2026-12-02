"""Runtime setup is a shared explicit job, with no production distribution yet."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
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
        with patch.object(install, 'PUBLIC_DISTRIBUTION', None), patch.object(install.subprocess, 'Popen') as command:
            job = install.AgentInstall(distribution=None)
            self.assertEqual(job.snapshot()['error'], 'unavailable')
            self.assertFalse(job.start())
            self.assertEqual(list(self.home.iterdir()), [])
            command.assert_not_called()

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
