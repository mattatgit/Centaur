"""Run six synthetic requests through a disposable Host and the real GTK checker."""

import argparse
import json
import os
import re
import runpy
import shlex
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
BENCHMARK = HERE.with_name("benchmark-agent-response.py")
FIXTURES = HERE.parents[1] / "tests/fixtures/prompts"
CASES = ("create", "visual", "behaviour", "correction", "question", "import-edit")


def load_case(name):
    rows = json.loads((FIXTURES / "requests.json").read_bytes())
    return next(row for row in rows if row["name"] == name)


def replay(argv):
    if argv == ["--version"]:
        print("omp/19.3.0")
        return
    path = next(Path(v[1:]) for v in argv if v.startswith("@") and v.endswith(".txt"))
    request = path.read_text()
    context = json.loads(
        request.split("PROJECT AND CONVERSATION:\n", 1)[1].split("\n\nCURRENT ", 1)[0]
    )
    row = load_case(os.environ["CENTAUR_FIXTURE_CASE"])
    reply = row["reply"]
    if row["name"] == "import-edit":
        assert "mark.png" in context["sourceInspection"]["paths"]
        assert "files" not in context["sourceInspection"]
        assert (
            context["import"]["previewReady"]
            and context["visualReferences"][0]["imageNumber"] == 1
        )
        assert any(
            v.startswith("@") and Path(v[1:]).is_file() and not v.endswith(".txt")
            for v in argv
        )
    if reply["kind"] == "patch":
        reply["baseSha256"] = re.search(r'"baseSha256":"([0-9a-f]{64})"', request)[1]
        if row["name"] == "correction" and "editCorrection" not in context:
            reply["edits"][0]["find"] = "This anchor does not exist."
    message = {
        "role": "assistant",
        "provider": "fixture",
        "model": "replay",
        "content": [{"type": "text", "text": json.dumps(reply)}],
    }
    for event in (
        {"type": "message_update", "assistantMessageEvent": {"type": "text_start"}},
        {"type": "message_end", "message": message},
        {"type": "agent_end", "messages": [message]},
    ):
        print(json.dumps(event), flush=True)


def wrapper(path, script, mode):
    path.write_text(
        "#!/bin/sh\nexec " + shlex.join([sys.executable, str(script), mode]) + ' "$@"\n'
    )
    path.chmod(0o700)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-dir", required=True, type=Path)
    parser.add_argument("--runner", required=True, type=Path)
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    args.bin_dir = args.bin_dir.resolve()
    args.runner = args.runner.resolve()
    args.editor = FIXTURES / "editor.json"
    args.model = "fixture/replay"
    sample = runpy.run_path(str(BENCHMARK))["sample"]
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="centaur-prompts-") as directory:
        base = Path(directory)
        os.chdir(
            base
        )  # Exercise the packaged coordinator away from the source checkout.
        replay_path = base / "replay"
        wrapper(replay_path, HERE, "--replay")
        args.omp = str(replay_path)
        for trial in range(args.trials):
            root = base / str(trial)
            root.mkdir()
            wrapper(root / "observer", BENCHMARK, "--observe")
            for name in CASES:
                row = load_case(name)
                expected = json.loads(args.editor.read_bytes())
                state = {}
                revision = 2
                message = "Updated the app."
                text = row["state"]["requestText"]
                if name == "create":
                    state = {"creationPending": True, "revision": 0}
                    revision = 1
                elif name == "question":
                    revision = 1
                    message = row["reply"]["message"]
                else:
                    edit = row["reply"]["edits"][0]
                    original = expected["files"][edit["file"]]
                    expected["files"][edit["file"]] = original.replace(
                        edit["find"], edit["replace"]
                    )
                if name == "import-edit":
                    state["import"] = {
                        "previewReady": True,
                        "status": "ready",
                        "branch": "linux",
                    }
                    state["importLocal"] = {
                        "sourceAvailable": True,
                        "context": {
                            "paths": ["editor.py", "mark.png"],
                            "files": {"editor.py": "# acquisition excerpt"},
                        },
                    }
                    text += " Keep the attached artwork as a reference."
                os.environ["CENTAUR_FIXTURE_CASE"] = name
                fixture = {
                    "text": text,
                    "state": state,
                    "expected": expected,
                    "revision": revision,
                    "message": message,
                    "image": name == "import-edit",
                }
                result = sample(args, root, name, fixture)
                attempts = [attempt["integrated"] for attempt in result["attempts"]]
                if not result["verified"] or len(attempts) != (
                    2 if name == "correction" else 1
                ):
                    raise RuntimeError(
                        f"{name} failed its source, revision, message or correction check: {result}"
                    )
                print(
                    json.dumps(
                        {
                            "case": name,
                            "trial": trial + 1,
                            "revision": revision,
                            "corrections": len(attempts) - 1,
                            "provider": "deterministic fixture",
                            "promptBytes": [a["promptBytes"] for a in attempts],
                            "firstActivityMs": result["firstObservedMs"][
                                "firstProvider"
                            ],
                            "hostPromptReadyMs": result["firstObservedMs"][
                                "promptReady"
                            ],
                            "firstResponseActivityMs": attempts[0]["firstActivityMs"],
                            "completionMs": result["coordinatorMs"],
                            "stages": result["spansMs"],
                        }
                    ),
                    flush=True,
                )


if __name__ == "__main__":
    if sys.argv[1:2] == ["--replay"]:
        replay(sys.argv[2:])
    else:
        main()
