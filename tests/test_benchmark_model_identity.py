"""Offline regression for model identity in mixed OMP invocations."""

import runpy
import unittest
from pathlib import Path

module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/controlled-tools/compare.py"))
expected = "fixture/notebook"


def assistant(model):
    return {"type": "message_end", "message": {"role": "assistant", "provider": "fixture", "model": model}}


def record(*events):
    activity = module["InvocationActivity"](expected)
    for i, event in enumerate(events):
        activity.observe(event, i)
    return {"modelIdentity": activity.result()}


class IdentityTests(unittest.TestCase):
    def test_idle_invocation_in_either_order(self):
        matched = record(assistant("notebook"))
        idle = record({"type": "response", "command": "get_state", "success": True})
        for records in ([matched, idle], [idle, matched]):
            self.assertEqual(module["model_identity"](records), "matched")
        self.assertEqual(module["model_identity"]([idle]), "no_assistant")
        self.assertEqual(module["model_identity"]([]), "no_assistant")

    def test_missing_or_partial_assistant_identity(self):
        for observed in (record(assistant("")), record({"type": "message_update"}),
                         record(assistant("notebook"), {"type": "message_update"})):
            self.assertEqual(module["model_identity"]([observed, record(assistant("notebook"))]), "unconfirmed")

    def test_mismatch_survives_later_matches_or_missing_identity(self):
        mixed = record(assistant("other"), assistant("notebook"), assistant(""))
        self.assertEqual(module["model_identity"]([record(assistant("notebook")), mixed, record()]), "mismatch")
