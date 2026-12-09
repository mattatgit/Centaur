"""Exercise first creation, local paints and final Host settlement without a live provider."""

import argparse
import copy
import hashlib
import itertools
import json
import os
import runpy
import shlex
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
sample = runpy.run_path(str(HERE / "check.py"))["sample"]
Observer = runpy.run_path(str(HERE / "inspection_live.py"))["ActivityObserver"]
notebook = runpy.run_path(str(HERE / "visual_fixture.py"))["notebook"]
surfaces = runpy.run_path(str(HERE / "surface_fixture.py"))
BRIEF = "Build the Field notes writing application for the local canvas experiment."
FINISHED = "Prepared Field notes."


def first_create_stream(delta):
    # Fixed, meaningless content, generated only on this loopback test connection.
    # Model-agnostic synthetic records. Repeating one literal exercises OMP's
    # thinking-loop recovery instead of sustaining the transport comparison.
    for index in range(384):
        payload = hashlib.sha384(f"fixture record {index}".encode()).hexdigest()
        yield {"reasoning_content": payload}, None
    call = delta["tool_calls"][0]
    yield {"tool_calls": [dict(call, function=dict(name="create_app", arguments=""))]}, None
    arguments = call["function"]["arguments"]
    for start in range(0, len(arguments), 48):
        yield {"tool_calls": [dict(index=0, function=dict(arguments=arguments[start:start+48]))]}, None


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers["Content-Length"])
        assert self.path == "/v1/chat/completions" and length <= 2 * 1024 * 1024
        body = json.loads(self.rfile.read(length))
        messages = body["messages"]
        finish, delta = "stop", {"content": "Available."}
        if BRIEF in str(messages):
            assert "data:image" not in str(messages) and "image_url" not in str(
                messages
            )
            assert "see_app" not in [
                t["function"]["name"] for t in body.get("tools", [])
            ]
            self.server.exchanges += 1
            n = sum(m["role"] == "tool" for m in messages)
            if n and self.server.lifecycle and n == 1:
                self.server.lifecycle()
            steps = self.server.steps
            if n < len(steps):
                name, arguments = steps[n]
                finish, delta = (
                    "tool_calls",
                    {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": f"canvas{n}",
                                "type": "function",
                                "function": {
                                    "name": name,
                                    "arguments": json.dumps(arguments),
                                },
                            }
                        ]
                    },
                )
            else:
                delta = {"content": '{"kind":"submitted"}'}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        streaming = self.server.budget_case and delta.get("tool_calls", [{}])[0].get("function", {}).get("name") == "create_app"
        pieces = first_create_stream(delta) if streaming else [(delta, None)]
        for part, reason in itertools.chain([({"role": "assistant"}, None)], pieces, [({}, finish)]):
            packet = {
                "id": "fixture",
                "model": "notebook",
                "choices": [{"index": 0, "delta": part, "finish_reason": reason}],
            }
            try:
                self.wfile.write(("data: " + json.dumps(packet) + "\n\n").encode())
            except (BrokenPipeError, ConnectionResetError):
                return  # The old Host is expected to stop OMP partway through this stream.
            if streaming:
                time.sleep(.003)
        self.wfile.write(b"data: [DONE]\n\n")


def run(args, root, server, initial, case):
    out = args.out / case
    out.mkdir()
    obs = Observer(
        [args.view, "--private-display", "--canvas", args.bin_dir.resolve().parent], out
    )
    new = case != "existing"
    server.budget_case = case == "stream-delta"
    if server.budget_case:
        initial = copy.deepcopy(initial)
        records = [hashlib.sha256(f"style record {i}".encode()).hexdigest() for i in range(336)]
        initial["files"]["style.css"] += "\n/*" + "\n".join(records) + "*/\n"
    if case.startswith("surface-"):
        initial = surfaces["reading_surface"](initial, case.removeprefix("surface-"))
    if case == "existing":
        initial = dict(initial, width=1160)
    args.editor.write_text(json.dumps(initial))
    steps = []
    expected = copy.deepcopy(initial)
    if new:
        steps.append(
            (
                "create_app",
                dict(draft=0, **{k: initial[k] for k in ("width", "height", "files")}),
            )
        )

    if case == "simple" or case.startswith("surface-"):
        args0 = steps[0][1]
        minimal = (
            "def create_window(builder):\n    return builder.get_object('window')\n"
        )
        if case == "surface-fallback":
            args0["files"]["app.py"] = surfaces["HIGH_CONTRAST"] + minimal
            expected["files"]["app.py"] = args0["files"]["app.py"]
        else:
            args0["files"] = {
                k: v for k, v in initial["files"].items() if k != "app.py"
            }
            expected["files"]["app.py"] = minimal

    def change(operations):
        edits = []
        for file, old, replacement in operations:
            assert expected["files"][file].count(old) == 1
            edits.append({"file": file, "find": old, "replace": replacement})
            expected["files"][file] = expected["files"][file].replace(old, replacement)
        steps.append(("edit_app", {"draft": len(steps), "edits": edits}))

    if case == "invalid-first":
        invalid = copy.deepcopy(steps[0][1]["files"])
        invalid["style.css"] += "\n.title { invalid-style-property: 2px; }"
        steps[0][1]["files"] = invalid
        steps.append(
            (
                "edit_app",
                {
                    "draft": 1,
                    "edits": [
                        {
                            "file": "style.css",
                            "find": "\n.title { invalid-style-property: 2px; }",
                            "replace": "",
                        }
                    ],
                },
            )
        )
    if case in ("notebook", "existing"):
        change(
            [
                ("style.css", "15px", "24px"),
                ("style.css", "4px; background", "24px; background"),
            ]
        )
        if case == "notebook":
            change(
                [
                    (
                        "app.ui",
                        "</object></child></object></interface>",
                        (
                            '<child><object class="GtkLabel" id="words"><property name="label">0 words</property>'
                            '<property name="halign">end</property></object></child></object></child></object></interface>'
                        ),
                    ),
                    (
                        "app.py",
                        "    return builder.get_object('window')",
                        (
                            "    words = builder.get_object('words')\n"
                            "    def update(buffer):\n"
                            "        text = buffer.get_text(*buffer.get_bounds(), True)\n"
                            "        words.set_text(f'{len(text.split())} words')\n"
                            "    editor.get_buffer().connect('changed', update)\n    return builder.get_object('window')"
                        ),
                    ),
                ]
            )
    steps.append(
        ("submit_change", {"draft": len(steps), "message": FINISHED, "conflict": None})
    )
    server.steps, server.exchanges = steps, 0
    start = []
    viewer_args = []

    def open_view(data, project, environment):
        viewer_args.extend((data, project, environment))
        obs.open(data, project, environment)

    def wait_for(name):
        end = time.monotonic() + 15
        while not (out / name).exists():
            if time.monotonic() > end:
                raise AssertionError("Missing lifecycle witness " + name)
            time.sleep(0.04)

    def lifecycle():
        if case == "final-failure":
            # Inject rejection after a real paint; the negative case does not measure speed.
            wait_for("paints.jsonl")
        elif case == "switch":
            wait_for("switched")
        elif case == "reconnect":
            wait_for("disconnected")
            obs.close()
            (out / "ready").unlink()
            obs.open(*viewer_args)
            wait_for("fresh")

    server.lifecycle = (
        lifecycle if case in ("switch", "reconnect", "final-failure") else None
    )
    success = case not in ("stop-before", "stop-after", "final-failure")

    if new:
        frame_dir = HERE.parents[1] / "templates/window-v1"
        files = expected["files"]
        files["app.py"] += "\n" + (frame_dir / "frame.py").read_text()
        files["style.css"] = (
            (frame_dir / "frame.css").read_text() + "\n" + files["style.css"]
        )
        expected["designSystem"] = "centaur-window-v1"

    def assessed(old, actual, state, unchanged):
        if success:
            return actual == expected and state["revision"] == 2
        marker = "native check" if case == "final-failure" else "stopped"
        return (
            unchanged
            and state["revision"] == 1
            and any(marker in m["text"].lower() for m in state["messages"])
        )

    def finish():
        try:
            if case != "stop-before" and (out / "paints.jsonl").is_file():
                end = time.monotonic() + 8
                while not (out / "settled").exists() and time.monotonic() < end:
                    time.sleep(0.05)
        finally:
            obs.close()

    fixture = {
        "text": BRIEF,
        "state": {"creationPending": True} if new else {},
        "noSavedSource": new,
        "on_submit": start.append,
        "on_open": open_view,
        "on_finish": finish,
        "assess": assessed,
    }
    if case == "stop-before":
        fixture["stopAt"] = "validating"
    os.environ["CENTAUR_AGENT_TOOLS"] = "" if new else "iterative"
    os.environ["CENTAUR_AGENT_DRAFT_CHECKER"] = str(args.checker.resolve())
    if case == "final-failure":
        wrapper = root / "reject-final"
        wrapper.write_text(
            '#!/bin/sh\ncase "$1" in */.centaur/candidate.gtk.json) exit 24;; esac\nexec '
            + shlex.quote(str(args.checker.resolve()))
            + ' "$@"\n'
        )
        wrapper.chmod(0o700)
        os.environ["CENTAUR_AGENT_DRAFT_CHECKER"] = str(wrapper)
    old_result = None
    if server.budget_case:
        old_args = copy.copy(args)
        old_args.bin_dir = args.full_host
        def budget_stop(original, actual, state, unchanged):
            return unchanged and state["revision"] == 1 and any(
                m.get("agentDiagnostics", {}).get("code") == "tool_output_limit" for m in state["messages"]
            )
        old_fixture = dict(text=BRIEF, state={"creationPending": True}, noSavedSource=True, assess=budget_stop)
        old = sample(old_args, root, "stream-full", old_fixture, replay_direct=False, timeout_seconds=75)
        assert old["verified"] and server.exchanges == 1, old
        old_root = root / "stream-full/data"
        project, = (old_root / "projects").iterdir()
        state = json.loads((project / ".centaur/state.json").read_bytes())
        failure, = (m["agentDiagnostics"] for m in state["messages"] if m.get("agentDiagnostics", {}).get("code") == "tool_output_limit")
        trace, = (old_root / "diagnostics/creations").glob("*.jsonl")
        stages = [json.loads(line)["stage"] for line in trace.read_bytes().splitlines()]
        assert "controlled_selected" in stages and "create_app_received" not in stages
        assert failure["stdoutBytes"] > 32 * 1024 * 1024 and failure["thinkingUpdates"] > 0
        old_result = dict(source="332b6f0430c15f978bc516a64c695de39cc5b102", code=failure["code"],
                          stdoutBytes=failure["stdoutBytes"], revision=state["revision"], model=failure["model"],
                          events=failure["events"], thinkingUpdates=failure["thinkingUpdates"])
        server.exchanges = 0
    result = sample(args, root, case, fixture, replay_direct=False, timeout_seconds=75)
    print(case, result, flush=True)
    assert result["verified"], result
    log = out / "paints.jsonl"
    paints = (
        [json.loads(line) for line in log.read_text().splitlines()]
        if log.exists()
        else []
    )
    expected_drafts = list(range(1, len(steps)))
    if case == "invalid-first":
        expected_drafts = [2]
    elif case == "stop-before":
        expected_drafts = []
    assert [row["draft"] for row in paints] == expected_drafts, paints
    assert not paints or (out / "settled").exists(), (
        "Canvas did not restore or hand off"
    )
    evidence = [out / f"canvas-{row['draft']}.png" for row in paints]
    if success:
        evidence.append(out / "accepted.png")
    for path in evidence if not case.startswith("surface-") else ():
        with Image.open(path) as screenshot:
            # The fixture's title background must be present on the actual canvas.
            assert (
                sum(
                    count
                    for count, color in screenshot.convert("RGB").getcolors(
                        screenshot.width * screenshot.height
                    )
                    if color == (220, 234, 242)
                )
                > 50
            ), f"Fixture content was not painted in {path.name}"
    project = next((root / case / "data/projects").iterdir())
    if case.startswith("surface-"):
        (out / "accepted-bundle.json").write_bytes(
            (project / "App.gtk.json").read_bytes()
        )
    if case == "simple":
        assert (out / "reopened").exists(), "Native embedded close and reopen"
        with Image.open(out / "private-window.png") as capture:
            w, h = capture.size
            assert [w, h] == [expected["width"], expected["height"]]
            alpha = capture.convert("RGBA").getchannel("A")
            corners = [
                alpha.getpixel(point)
                for point in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))
            ]
            assert max(corners) <= 24 and alpha.getpixel((w // 2, h // 2)) == 255, (
                capture.mode,
                corners,
            )
        geometry = paints[0]["geometry"]
        left, top = geometry["app_x"], geometry["app_y"]
        height = geometry["app_height"] * geometry["scale"]
        with (
            Image.open(out / "canvas-1.png") as draft,
            Image.open(out / "accepted.png") as final,
        ):
            differences = []
            for offset in (2, 4, 6):
                for fraction in (0.25, 0.5, 0.75):
                    xy = (round(left - offset), round(top + height * fraction))
                    a, b = (
                        draft.convert("RGB").getpixel(xy),
                        final.convert("RGB").getpixel(xy),
                    )
                    differences.append(max(abs(x - y) for x, y in zip(a, b)))
            (out / "edges.json").write_text(
                json.dumps(dict(cornerAlpha=corners, shadowChannelDeltas=differences))
            )
            assert max(differences) <= 8, differences
        (out / "accepted-bundle.json").write_bytes(
            (project / "App.gtk.json").read_bytes()
        )
    count = int(
        subprocess.check_output(["git", "-C", project, "rev-list", "--count", "HEAD"])
    )
    assert count == (2 if success else 1)
    state = (project / ".centaur/state.json").read_text()
    assert '"localDraftFrame"' not in state and '"png"' not in state
    journal = None
    if new:
        files = list((root / case / "data/diagnostics/creations").glob("*.jsonl"))
        assert len(files) == 1 and files[0].stat().st_size < 16500
        journal = [json.loads(line) for line in files[0].read_text().splitlines()]
        for row in journal:
            allowed = {"stage", "ms", "draft"}
            if row["stage"] in ("rpc_finished", "request_cancelled"):
                allowed.add("rpcTransport")
            assert set(row) <= allowed and {"stage", "ms", "draft"} <= set(row)
        stages = [row["stage"] for row in journal]
        assert stages.index("controlled_selected") < stages.index("create_app_received")
        if case in ("simple", "notebook", "stream-delta"):
            for number in expected_drafts:
                milestones = [row["stage"] for row in journal if row["draft"] == number]
                sequence = (
                    "validation_started",
                    "validation_passed",
                    "capture_started",
                    "capture_ready",
                    "frame_sent",
                    "gtk_received",
                    "gtk_draft_painted",
                )
                indexes = [milestones.index(stage) for stage in sequence]
                assert indexes == sorted(indexes), milestones
            assert "gtk_interactive_painted" in stages, stages
    if server.budget_case:
        transport, = (row["rpcTransport"] for row in journal if row["stage"] == "rpc_finished")
        subs = transport["messageUpdateSubtypes"]
        assert transport["messageUpdates"] == "delta" and transport["unclassifiedBytes"] == 0
        assert sum(row["bytes"] for row in transport["events"].values()) == transport["stdoutBytes"]
        assert sum(row["count"] for row in subs.values()) == transport["events"]["message_update"]["count"]
        assert subs["thinking_delta"]["count"] >= 384 and subs["toolcall_delta"]["count"] > 400
        assert transport["toolArgumentDeltaBytes"] >= 21000 and transport["stdoutBytes"] < old_result["stdoutBytes"]
        assert transport["events"]["host_tool_call"]["count"] == 2 and transport["events"]["prompt_result"]["count"] == 1
        actual_model = json.loads(state)["agentModel"]
        assert actual_model == old_result["model"] == args.model
        (out / "transport.json").write_text(json.dumps(dict(ompVersion="19.3.0", model=actual_model,
            old=old_result, corrected=transport, acceptedRevision=2, paintedDrafts=len(paints),
            acceptedInteractive=(out/"settled").exists()), indent=2) + "\n")
    times = [round((p["monotonic"] - start[0]) * 1000) for p in paints]
    return {
        "case": case,
        "creationEvents": journal,
        "firstUsefulMs": times[0] if times else None,
        "paintedMs": times,
        "intervalsMs": [b - a for a, b in itertools.pairwise(times)],
        "completionMs": result["coordinatorMs"],
        "acceptedPreviewMs": (
            round(1000 * (float((out / "settled").read_text()) - start[0]))
            if success
            else None
        ),
        "providerExchanges": server.exchanges,
        "gtkMaxRssKiB": max((p["gtkMaxRssKiB"] for p in paints), default=None),
        "commits": count,
    }


def main():
    parser = argparse.ArgumentParser()
    for key in ("bin-dir", "omp", "checker", "view", "out", "full-host"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    args.model, args.omp = "fixture/notebook", str(args.omp.resolve())
    args.runner = args.bin_dir / "centaur-gtk4-preview"
    initial = notebook(
        json.loads(
            (HERE.parents[1] / "tests/fixtures/prompts/editor.json").read_bytes()
        )
    )
    with (
        tempfile.TemporaryDirectory() as temp,
        ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server,
    ):
        root = Path(temp)
        args.editor = root / "editor.json"
        args.editor.write_text(json.dumps(initial))
        (root / "observer").symlink_to(args.omp)
        private = root / "agent"
        private.mkdir()
        (private / "models.yml").write_text(
            json.dumps(
                {
                    "providers": {
                        "fixture": {
                            "baseUrl": f"http://127.0.0.1:{server.server_port}/v1",
                            "api": "openai-completions",
                            "apiKey": "synthetic",
                            "models": [
                                {
                                    "id": "notebook",
                                    "name": "Notebook",
                                    "input": ["text"],
                                    "contextWindow": 65536,
                                    "maxTokens": 8192,
                                }
                            ],
                        }
                    }
                }
            )
        )
        os.environ.update(
            HOME=temp,
            XDG_CONFIG_HOME=str(root / "config"),
            XDG_STATE_HOME=str(root / "state"),
            XDG_CACHE_HOME=str(root / "cache"),
            XDG_DATA_HOME=str(root / "data"),
            PI_CODING_AGENT_DIR=str(private),
            PI_OFFLINE="1",
            DISABLE_AUTOUPDATER="1",
            CENTAUR_LIVE_DRAFT_CANVAS="1",
            QT_QPA_PLATFORM="offscreen",
        )
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            rows = []
            for case in (
                "stream-delta",
                "simple",
                "notebook",
                "existing",
                "switch",
                "reconnect",
                "stop-before",
                "stop-after",
                "invalid-first",
                "final-failure",
                *("surface-" + name for name in surfaces["CASES"]),
            ):
                rows.append(run(args, root, server, initial, case))
                (args.out / "measurements.json").write_text(json.dumps(rows, indent=2))
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
