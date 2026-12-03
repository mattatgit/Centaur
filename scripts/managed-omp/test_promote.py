import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import promote


class PromotionTests(unittest.TestCase):
    def test_publishing_requires_main_workflow_and_its_exact_checkout(self):
        revision = '7' * 40
        env = {'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': 'mattatgit/Centaur',
               'GITHUB_REF': 'refs/heads/main', 'GITHUB_WORKFLOW_REF': promote.WORKFLOW,
               'GITHUB_SHA': revision, 'GITHUB_WORKFLOW_SHA': revision,
               'GITHUB_EVENT_NAME': 'workflow_dispatch', 'CACHIX_AUTH_TOKEN': 'test'}
        with patch.dict(promote.os.environ, env, clear=True), patch.object(
                promote.subprocess, 'check_output', return_value=revision):
            promote.check_caller()
            for key, value in [('GITHUB_REF', 'refs/heads/test'), ('GITHUB_EVENT_NAME', 'pull_request'),
                               ('GITHUB_REPOSITORY', 'other/Centaur'), ('GITHUB_WORKFLOW_REF', ''),
                               ('GITHUB_WORKFLOW_SHA', '6' * 40), ('CACHIX_AUTH_TOKEN', '')]:
                with self.subTest(key=key), patch.dict(promote.os.environ, {key: value}), self.assertRaises(ValueError):
                    promote.check_caller()
            with tempfile.TemporaryDirectory() as temp:
                event = Path(temp) / 'event'
                event.write_text(json.dumps({'before': '6' * 40, 'after': revision, 'ref': 'refs/heads/main'}))
                with patch.dict(promote.os.environ, GITHUB_EVENT_NAME='push', GITHUB_EVENT_PATH=str(event)), patch.object(
                        promote.subprocess, 'run', return_value=Mock(returncode=1)) as change:
                    promote.check_caller()
                    self.assertEqual(change.call_args.args[0][-1], promote.PLAN)
                    change.return_value.returncode = 0
                    with self.assertRaises(ValueError):
                        promote.check_caller()

    def test_incorrect_planned_manifest_cannot_start(self):
        with patch.object(promote, 'prepare') as prepare:
            with self.assertRaisesRegex(ValueError, 'reviewed release plan'):
                promote.promote(None, None, '0' * 64, preflight_only=True)
            prepare.assert_not_called()

    def test_mismatched_finite_or_orphaned_pin_prevents_any_pin_writes(self):
        expected = {'new-pin': '/a', 'existing-pin': '/b'}
        for path, policy, orphaned in [('/different', {'tag': 'Forever'}, False),
                                       ('/b', {'tag': 'Days', 'contents': 7}, False),
                                       ('/b', {'tag': 'Forever'}, True)]:
            record = {'name': 'existing-pin', 'lastRevision': {'storePath': path, 'revision': 1, 'orphaned': orphaned},
                      'keep': policy}
            with self.subTest(record=record), patch.object(promote, 'fetch', return_value=json.dumps([record])):
                cli = Mock()
                with self.assertRaisesRegex(ValueError, 'Existing pin differs'):
                    promote.ensure_pins(expected, cli)
                cli.assert_not_called()

    def test_only_missing_permanent_pin_is_created_and_confirmed(self):
        pins = {'one': '/first', 'two': '/second'}
        records = [{'name': 'one', 'lastRevision': {'storePath': '/first', 'revision': 2, 'orphaned': False},
                    'keep': {'tag': 'Forever'}}]

        def cli(args):
            self.assertEqual(args[-3:], ['two', '/second', '--keep-forever'])
            records.append({'name': 'two', 'lastRevision': {'storePath': '/second', 'revision': 1, 'orphaned': False},
                            'keep': {'tag': 'Forever'}})

        official = Mock(side_effect=cli)
        with patch.object(promote, 'fetch', side_effect=lambda url: json.dumps(records)):
            self.assertEqual(promote.ensure_pins(pins, official), {'one': 2, 'two': 1})
            promote.ensure_pins(pins, official)
        self.assertEqual(official.call_count, 1)

    def test_raw_store_mismatch_is_rejected_before_copy(self):
        with tempfile.TemporaryDirectory() as root, patch.object(promote, 'nix') as nix:
            p = str(Path(root) / 'item')
            expected = {p: {'narHash': 'sha256-expected', 'narBytes': 64, 'refs': []}}
            with self.assertRaisesRegex(ValueError, 'differ'):
                promote.check_records({p: {'narHash': 'sha256-other', 'narSize': 64, 'references': []}}, expected)
            Path(p).symlink_to('/missing')
            with self.assertRaisesRegex(ValueError, 'unregistered'):
                promote.check_records({p: None}, expected, allow_missing=True)
            nix.assert_not_called()

    def test_transfer_cap_deduplicates_and_includes_manifest_and_margin(self):
        systems = list(promote.SYSTEMS)
        response = {systems[0]: {'missing': {'a': 2, 'shared': 3}}, systems[1]: {'missing': {'b': 4, 'shared': 3}}}
        expected = {'manifest': {'narBytes': 1}}
        with patch.object(promote, 'check_public_paths', return_value=response), patch.object(
                promote, 'check_manifest', return_value=False):
            with self.assertRaisesRegex(ValueError, 'exceeds runtime budget'):
                promote.verify_public(None, expected, 'manifest', '', 11)
            self.assertEqual(promote.verify_public(None, expected, 'manifest', '', 12), {'a', 'b', 'shared', 'manifest'})


if __name__ == '__main__':
    unittest.main()
