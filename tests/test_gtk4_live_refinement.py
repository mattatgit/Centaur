import copy
import json
import runpy
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts/controlled-tools"
LIVE = runpy.run_path(str(SCRIPTS / "live.py"))
SMALL = json.loads((LIVE["ROOT"] / "tests/fixtures/prompts/editor.json").read_bytes())
LARGE = runpy.run_path(str(SCRIPTS / "editor_fixture.py"))["larger_editor"](SMALL)
ROW = next(
    row
    for row in json.loads((ROOT / "tests/fixtures/prompts/requests.json").read_bytes())
    if row["name"] == "correction"
)


class RefinementTests(unittest.TestCase):
    def test_live_recovery_scores_the_requested_font_edit_on_both_editors(self):
        for editor in (SMALL, LARGE):
            with self.subTest(width=editor["width"], css=editor["files"]["style.css"]):
                before = copy.deepcopy(editor)
                live = LIVE["live_fixture"]("correction", ROW, editor, {})
                wrapping, _, _ = LIVE["harness"]["scenario"](
                    "correction", ROW, editor, ""
                )
                correct = copy.deepcopy(before)
                correct["files"]["style.css"] = before["files"]["style.css"].replace(
                    "14px", "16px"
                )
                self.assertEqual(live["expected"], correct)
                self.assertEqual(editor, before)
                self.assertNotEqual(correct, before)
                self.assertNotEqual(wrapping["expected"], correct)
                for accepted, verdict in (
                    (before, False),
                    (correct, True),
                    (wrapping["expected"], False),
                ):
                    self.assertEqual(
                        live["assess"](
                            before, accepted, {"revision": 2}, accepted == before
                        ),
                        verdict,
                    )

    def test_missing_font_control_is_detected_before_inference(self):
        editor = copy.deepcopy(SMALL)
        editor["files"]["style.css"] = ""
        with self.assertRaises(ValueError):
            LIVE["live_fixture"]("correction", ROW, editor, {})

    def test_rpc_read_can_precede_first_text_activity(self):
        metrics = LIVE["harness"]["activity_metrics"](
            {
                "phases": [
                    ("starting", 0),
                    ("waiting", 20),
                    ("reading_style.css", 1800),
                    ("responding", 12000),
                ],
                "firstObservedMs": {"firstProvider": 11990},
            }
        )
        self.assertEqual(metrics["firstMeaningfulPhase"], "reading_style.css")
        self.assertEqual(metrics["firstMeaningfulMs"], 1800)
        self.assertEqual(metrics["firstTextOrThinkingMs"], 11990)
        self.assertEqual(metrics["firstActivityMs"], 11990)
