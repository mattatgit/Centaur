"""Run the real Centaur Host and exact OMP against a deterministic loopback provider."""

import argparse
import json
import os
import runpy
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sample = runpy.run_path(str(ROOT / "scripts/benchmark-agent-response.py"))["sample"]
MARKER = "Phase 2 read-only review 8b24"
ANSWER = "The stylesheet was read."


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        state = self.server
        length = int(self.headers["Content-Length"])
        if self.path != "/v1/chat/completions" or length > 1024 * 1024:
            self.send_error(400)
            return
        request = json.loads(self.rfile.read(length))
        names = [t["function"]["name"] for t in request.get("tools", [])]
        messages = request["messages"]
        primary = MARKER in str(messages)
        state.rosters.append((primary, names))
        delta = {"content": "Available."}
        finish = "stop"
        if primary and state.editing:
            if sorted(names) != [
                "app_history",
                "check_app",
                "edit_app",
                "read_app_files",
                "submit_change",
            ]:
                self.send_error(400)
                return
            results = [m for m in messages if m["role"] == "tool"]
            count = len(results)
            if count:
                value = str(results[-1].get("content"))
                expected = [
                    "textview",
                    "checkpoint",
                    "draft",
                    "xml_syntax",
                    "draft",
                    "python_syntax",
                    "draft",
                    "valid",
                    "prepared",
                ][count - 1]
                if expected not in value:
                    print(
                        "Unexpected synthetic tool reply",
                        count,
                        expected,
                        value[:350],
                        flush=True,
                    )
                    self.send_error(400)
                    return
            old = state.ui
            steps = [
                ("read_app_files", {"file": "style.css"}),
                ("app_history", {}),
                (
                    "edit_app",
                    {
                        "draft": 0,
                        "edits": [{"file": "app.ui", "find": old, "replace": old[:-1]}],
                    },
                ),
                ("check_app", {"draft": 1}),
                (
                    "edit_app",
                    {
                        "draft": 1,
                        "edits": [
                            {"file": "app.ui", "find": old[:-1], "replace": old},
                            {
                                "file": "app.py",
                                "find": "Gtk.WrapMode.NONE",
                                "replace": "Gtk.WrapMode.",
                            },
                        ],
                        "windowSize": {"width": 612},
                    },
                ),
                ("check_app", {"draft": 2}),
                (
                    "edit_app",
                    {
                        "draft": 2,
                        "edits": [
                            {
                                "file": "app.py",
                                "find": "Gtk.WrapMode.)",
                                "replace": "Gtk.WrapMode.NONE)",
                            }
                        ],
                    },
                ),
                ("check_app", {"draft": 3}),
                (
                    "submit_change",
                    {
                        "draft": 3,
                        "message": "Updated the window width.",
                        "conflict": None,
                    },
                ),
            ]
            if count < len(steps):
                name, args = steps[count]
                delta = {
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": "step" + str(count),
                            "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)},
                        }
                    ]
                }
                finish = "tool_calls"
            else:
                state.completed = True
                delta = {"content": json.dumps({"kind": "submitted"})}
        elif primary:
            if names != ["read_app_files"]:
                self.send_error(400)
                return
            results = [m for m in messages if m["role"] == "tool"]
            if not results and state.css.strip() in str(messages):
                self.send_error(400)
                return
            if state.stopping and results:
                # Give the real desktop Stop operation an in-flight provider exchange.
                time.sleep(2)
                return
            if len(results) < 2:
                index = len(results) + 1
                if results:
                    assert state.css.splitlines()[0] in str(results[0]["content"])
                delta = {
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": "css" + str(index),
                            "type": "function",
                            "function": {
                                "name": "read_app_files",
                                "arguments": json.dumps(
                                    {"file": "style.css", "startLine": 1, "endLine": 1}
                                    if index == 1
                                    else {"file": "app.ui"}
                                ),
                            },
                        }
                    ]
                }
                finish = "tool_calls"
            else:
                assert len(results) == 2 and "GtkWindow" in str(results[-1]["content"])
                state.completed = True
                delta = {"content": json.dumps({"kind": "question", "message": ANSWER})}
        elif names:
            self.send_error(400)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for fragment, reason in [
            ({"role": "assistant"}, None),
            (delta, None),
            ({}, finish),
        ]:
            data = {
                "id": "fixture",
                "model": "inkpad",
                "choices": [{"index": 0, "delta": fragment, "finish_reason": reason}],
            }
            self.wfile.write(("data: " + json.dumps(data) + "\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--omp", required=True)
    parser.add_argument("--bin-dir", required=True, type=Path)
    parser.add_argument("--checker", type=Path)
    args = parser.parse_args()
    args.editor = ROOT / "tests/fixtures/prompts/editor.json"
    args.model = "fixture/inkpad"
    args.runner = None
    editor = json.loads(args.editor.read_bytes())
    with (
        tempfile.TemporaryDirectory() as temp,
        ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server,
    ):
        root = Path(temp)
        private = root / "agent"
        private.mkdir(mode=0o700)
        (root / "observer").symlink_to(Path(args.omp).resolve())
        config = {
            "providers": {
                "fixture": {
                    "baseUrl": f"http://127.0.0.1:{server.server_port}/v1",
                    "api": "openai-completions",
                    "apiKey": "synthetic",
                    "models": [
                        {
                            "id": "inkpad",
                            "name": "Inkpad",
                            "input": ["text"],
                            "contextWindow": 65536,
                            "maxTokens": 2048,
                        }
                    ],
                }
            }
        }
        (private / "models.yml").write_text(json.dumps(config))
        os.environ.update(
            HOME=temp,
            XDG_CONFIG_HOME=str(root / "config"),
            XDG_STATE_HOME=str(root / "state"),
            XDG_CACHE_HOME=str(root / "cache"),
            XDG_DATA_HOME=str(root / "share"),
            PI_CODING_AGENT_DIR=str(private),
            PI_OFFLINE="1",
            DISABLE_AUTOUPDATER="1",
            CENTAUR_AGENT_TOOLS="read-only",
            QT_QPA_PLATFORM="offscreen",
        )
        server.css = editor["files"]["style.css"]
        server.rosters = []
        server.completed = False
        server.stopping = False
        server.editing = False
        server.ui = editor["files"]["app.ui"].strip()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        fixture = {
            "expected": editor,
            "text": MARKER,
            "revision": 1,
            "state": {},
            "message": ANSWER,
        }
        try:
            result = sample(args, root, "question", fixture)
            print(
                json.dumps(
                    {
                        "verified": result["verified"],
                        "providerCompleted": server.completed,
                        "rosters": server.rosters,
                        "activity": result["phases"],
                    }
                ),
                flush=True,
            )
            assert result["verified"] and server.completed
            assert [r for primary, r in server.rosters if primary] == [
                ["read_app_files"]
            ] * 3
            assert not any(r for primary, r in server.rosters if not primary)
            server.stopping = True
            stopped = sample(
                args, root, "cancel", dict(fixture, stopAt="reading_style.css")
            )
            print(
                json.dumps(
                    {
                        "cancelledWithRevisionIntact": stopped["verified"],
                        "activity": stopped["phases"],
                    }
                )
            )
            assert stopped["verified"]
            if args.checker:
                server.stopping = False
                server.editing = True
                server.completed = False
                server.rosters.clear()
                os.environ.update(
                    CENTAUR_AGENT_TOOLS="draft",
                    CENTAUR_AGENT_DRAFT_CHECKER=str(args.checker.resolve()),
                )
                args.runner = args.bin_dir / "centaur-gtk4-preview"
                edit = dict(
                    fixture,
                    expected=dict(editor, width=612),
                    revision=2,
                    message="Updated the app.",
                )
                edited = sample(args, root, "native-edit", edit)
                print(
                    json.dumps(
                        {
                            "nativeEditVerified": edited["verified"],
                            "activity": edited["phases"],
                            "metrics": edited["controlledTools"],
                            "rosters": server.rosters,
                        }
                    ),
                    flush=True,
                )
                assert edited["verified"] and server.completed
                assert (
                    edited["controlledTools"]["checks"] == 3
                    and edited["controlledTools"]["draft"] == 3
                )
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
