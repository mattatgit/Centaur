"""Run the six Phase 1 workloads with a real Host and OMP, recording aggregate metrics only."""

import argparse
import json
import os
import re
import resource
import runpy
import shlex
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve()
ROOT = HERE.parents[2]
FIXTURES = ROOT / "tests/fixtures/prompts"
CASES = ("create", "visual", "behaviour", "correction", "question", "import-edit")
SAMPLE = runpy.run_path(str(ROOT / "scripts/benchmark-agent-response.py"))["sample"]


def activity_metrics(result):
    phase, elapsed = next(
        (
            (phase, ms)
            for phase, ms in result["phases"]
            if phase.startswith("reading_")
            or phase
            in {
                "processing",
                "responding",
                "receiving_edit",
                "editing_draft",
                "validating",
                "correcting",
            }
        ),
        (None, None),
    )
    stream = result["firstObservedMs"].get("firstProvider")
    return {
        "firstMeaningfulPhase": phase,
        "firstMeaningfulMs": elapsed,
        "firstTextOrThinkingMs": stream,
        "firstActivityMs": stream,  # Historical report field.
    }


def native_check():
    # Use the same contained GTK worker on both sides of this comparison.
    marker = os.environ.get("BENCH_REJECT_FIRST")
    if marker:
        try:
            Path(marker).touch(exist_ok=False)
        except FileExistsError:
            pass
        else:
            return 24
    checker = os.environ["BENCH_NATIVE_CHECKER"]
    trace_path = os.environ.get("BENCH_SYNTHETIC_CHECK_TRACE")
    if trace_path:
        # Only the loopback provider sets this. Exercise the exact packaged
        # checker and make a failed synthetic worker observable to engineering.
        from functools import partial
        from unittest.mock import patch

        sys.path.insert(0, str(ROOT / "gtk4/embedding"))
        import deploy_install

        with tempfile.TemporaryFile() as trace:
            traced = partial(deploy_install.validate, worker_stderr=trace)
            with patch.object(deploy_install, "validate", traced):
                sys.argv = [checker, sys.argv[-1]]
                try:
                    runpy.run_path(checker, run_name="__main__")
                except SystemExit as result:
                    if result.code:
                        trace.seek(0)
                        Path(trace_path).write_bytes(trace.read(4096))
                    return result.code
        return 0
    os.execv(checker, [checker, sys.argv[-1]])


def script(path, args):
    path.write_text("#!/bin/sh\nexec " + shlex.join(args) + ' "$@"\n')
    path.chmod(0o700)
    return path


def configure_validator(args, package_bin, work, mode, inject):
    # The desktop package wrapper sets its production GTK runner. Launch its
    # exact underlying service binaries so this disposable Host gets the checker.
    bridge = (package_bin / ".centaur-gtk4-bridge-wrapped").resolve(strict=True)
    host = (package_bin / ".centaur-host-wrapped").resolve(strict=True)
    if (
        host.parent != bridge.parent
        or bridge.name != "centaur-gtk4-bridge"
        or host.name != "centaur-host"
    ):
        raise RuntimeError("Could not identify the packaged Centaur services")
    args.bin_dir = bridge.parent
    args.runner = script(
        work / "native-check", [sys.executable, str(HERE), "--native-check"]
    )
    os.environ.update(
        BENCH_NATIVE_CHECKER=str(args.checker),
        CENTAUR_AGENT_TOOLS="draft" if mode == "candidate" else "",
        CENTAUR_AGENT_DRAFT_CHECKER=str(args.runner),
    )
    if mode == "candidate" and getattr(args, "refinement", None):
        os.environ["CENTAUR_AGENT_TOOLS"] = "hybrid"
    if inject:
        os.environ["BENCH_REJECT_FIRST"] = str(work / "rejected")
    else:
        os.environ.pop("BENCH_REJECT_FIRST", None)


def model_identity(records):
    states = [r["modelIdentity"] for r in records if r["modelIdentity"] != "no_assistant"]
    if not states:
        return "no_assistant"
    if "mismatch" in states:
        return "mismatch"
    return "unconfirmed" if "unconfirmed" in states else "matched"


class InvocationActivity:
    def __init__(self, expected):
        self.expected = expected
        self.identity = "no_assistant"
        self.pending = False
        self.timings = {}

    def observe(self, event, ms):
        kind = event.get("type")
        message = event.get("message") or {}
        if kind == "response" and event.get("success") is True:
            command = event.get("command")
            if command in ("negotiate_protocol", "set_event_filter", "set_host_tools", "get_state", "prompt"):
                self.timings.setdefault(command, ms)
        if kind in ("agent_start", "turn_start"):
            self.timings.setdefault(kind, ms)
        assistant_message = message.get("role") == "assistant"
        assistant_update = kind == "message_update" and (
            assistant_message or bool(event.get("assistantMessageEvent"))
        )
        provider, model = message.get("provider"), message.get("model")
        if (assistant_message and kind in ("message_start", "message_update", "message_end")
                and provider and model and self.expected and f"{provider}/{model}" != self.expected):
            self.identity = "mismatch"
        if assistant_update or (kind == "message_start" and assistant_message):
            self.pending = True
            self.timings.setdefault("firstAssistantEvent", ms)
        if kind != "message_end" or not assistant_message:
            return
        self.timings.setdefault("firstAssistantEvent", ms)
        self.pending = False
        if self.identity != "mismatch":
            if not (provider and model and self.expected):
                self.identity = "unconfirmed"
            elif self.identity == "no_assistant":
                self.identity = "matched"

    def result(self):
        return "unconfirmed" if self.pending and self.identity != "mismatch" else self.identity


def observe(argv):
    omp = os.environ["BENCH_OMP"]
    # Only the runtime gets its ordinary profile back during a live trial.
    for name in (
        "HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "XDG_STATE_HOME",
    ):
        if "--config" in argv and (
            name == "XDG_STATE_HOME"
            or (
                name == "HOME"
                and os.environ.get("PI_CODING_AGENT_DIR")
                and os.environ.get(
                    "OMP_PROFILE", os.environ.get("PI_PROFILE", "")
                ).strip()
                in ("", "default")
            )
        ):
            continue
        if "BENCH_OWNER_" + name in os.environ:
            value = os.environ["BENCH_OWNER_" + name]
            if value:
                os.environ[name] = value
            else:
                os.environ.pop(name, None)
    if argv == ["--version"]:
        os.execv(omp, [omp, *argv])
    prompt_bytes = sum(
        Path(arg[1:]).stat().st_size
        for arg in argv
        if arg.startswith("@") and Path(arg[1:]).suffix == ".txt"
    )
    started = time.monotonic()
    tokens = []
    assistant_turns = 0
    activity = InvocationActivity(os.environ.get("CENTAUR_MODEL"))
    folder = Path(os.environ["BENCH_PRIVATE"]).parent
    with subprocess.Popen([omp, *argv], stdout=subprocess.PIPE) as child:
        with (folder / "invocations").open("a") as out:
            print(child.pid, file=out)
        for line in child.stdout:
            sys.stdout.buffer.write(line)
            sys.stdout.buffer.flush()
            event = json.loads(line)
            activity.observe(event, round(1000 * (time.monotonic() - started)))
            message = event.get("message", {})
            if (
                event.get("type") == "message_end"
                and message.get("role") == "assistant"
            ):
                assistant_turns += 1
                usage = message.get("usage")
                if not usage:
                    continue
                tokens.append(
                    {
                        key: usage[key]
                        for key in ("input", "output", "cacheRead", "cacheWrite")
                        if type(usage.get(key)) is int
                    }
                )
        status = child.wait()
    row = {
        "exit": status,
        "ompMs": round(1000 * (time.monotonic() - started)),
        "peakOmpKiB": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
        "providerTokens": tokens or None,
        "assistantTurns": assistant_turns,
        "modelIdentity": activity.result(),
        "timingsMs": activity.timings,
        "rpc": "rpc" in argv,
        "filePromptBytes": prompt_bytes,
    }
    with (Path(os.environ["BENCH_PRIVATE"]).parent / "runtime.jsonl").open("a") as out:
        print(json.dumps(row), file=out)
    return status


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        size = int(self.headers["Content-Length"])
        if self.path != "/v1/chat/completions" or size > 2 * 1024 * 1024:
            self.send_error(400)
            return
        body = json.loads(self.rfile.read(size))
        messages = body["messages"]
        content = json.dumps(messages, ensure_ascii=False)
        names = [t["function"]["name"] for t in body.get("tools", [])]
        state = self.server
        reason = "stop"
        delta = {"content": "Available."}
        if state.marker in content:
            state.requests += 1
            state.http_bytes += size
            state.schema_bytes += (
                len(json.dumps(body.get("tools", []), separators=(",", ":")).encode())
                if names
                else 0
            )
            direct = state.refinement == "small" and state.case in (
                "visual",
                "question",
            )
            if names and not direct:
                assert set(names) == {
                    "read_app_files",
                    "app_history",
                    "edit_app",
                    "check_app",
                    "submit_change",
                }
                done = [m for m in messages if m["role"] == "tool"]
                if state.refinement and done:
                    state.verdicts = []
                    for (name, _), message in zip(state.plan, done):
                        content = message["content"]
                        if isinstance(content, list):
                            content = next(
                                part["text"]
                                for part in content
                                if part["type"] == "text"
                            )
                        payload = json.loads(content)
                        state.verdicts.append(
                            {
                                "tool": name,
                                **{
                                    key: payload[key]
                                    for key in ("valid", "error", "draft", "status")
                                    if key in payload
                                },
                            }
                        )
                if (
                    not state.refinement
                    and done
                    and state.case == "correction"
                    and len(done) == 3
                ):
                    category = (
                        "gtk_css" if state.verify_live_validator else "xml_syntax"
                    )
                    assert category in str(done[-1]["content"])
                plan = state.plan
                if len(done) < len(plan):
                    name, args = plan[len(done)]
                    delta = {
                        "tool_calls": [
                            {
                                "index": 0,
                                "type": "function",
                                "id": "call" + str(len(done)),
                                "function": {
                                    "name": name,
                                    "arguments": json.dumps(args),
                                },
                            }
                        ]
                    }
                    if state.batched_reads and not done:
                        second, arguments = plan[1]
                        delta["tool_calls"].append(
                            {
                                "index": 1,
                                "type": "function",
                                "id": "call1",
                                "function": {
                                    "name": second,
                                    "arguments": json.dumps(arguments),
                                },
                            }
                        )
                    reason = "tool_calls"
                elif state.case == "question":
                    if state.refinement == "large":
                        assert (
                            len(done) == 2
                            and "font-size" in str(done)
                            and "create_window" in str(done)
                        )
                    delta = {"content": json.dumps(state.row["reply"])}
                else:
                    delta = {"content": '{"kind":"submitted"}'}
            else:
                reply = dict(state.row["reply"])
                if reply["kind"] == "patch":
                    sections = [
                        m.get("content", "") for m in messages if m["role"] == "user"
                    ]
                    flat = "\n".join(str(item) for item in sections)
                    match = re.search(r"baseSha256[^a-f0-9]{1,12}([a-f0-9]{64})", flat)
                    assert match, "Missing legacy base identity"
                    reply["baseSha256"] = match[1]
                    if (
                        not state.refinement
                        and state.case == "correction"
                        and "editCorrection" not in flat
                    ):
                        reply["edits"] = [state.broken]
                delta = {"content": json.dumps(reply)}
        elif names:
            self.send_error(400)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for fragment, finish in [
            ({"role": "assistant"}, None),
            (delta, None),
            ({}, reason),
        ]:
            record = {
                "id": "fixture",
                "model": "inkpad",
                "choices": [{"index": 0, "delta": fragment, "finish_reason": finish}],
            }
            self.wfile.write(("data: " + json.dumps(record) + "\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n")


def scenario(name, row, editor, marker):
    expected = json.loads(json.dumps(editor))
    state = {}
    text = row["state"]["requestText"] + " " + marker
    revision = 2
    answer = "Updated the app."
    plan = []
    ui = editor["files"]["app.ui"].strip()
    broken = {"file": "app.ui", "find": ui, "replace": ui[:-1]}
    if name == "create":
        state = {"creationPending": True, "revision": 0}
        expected = row["reply"]["gtk"]
        revision = 1
    elif name == "question":
        revision = 1
        answer = row["reply"]["message"]
        plan = [("read_app_files", {"file": "app.ui"}), ("app_history", {})]
    else:
        edit = row["reply"]["edits"][0]
        fn = edit["file"]
        expected["files"][fn] = expected["files"][fn].replace(
            edit["find"], edit["replace"]
        )
        plan = [("read_app_files", {"file": fn})]
        draft = 0
        if name == "correction":
            plan += [
                ("edit_app", {"draft": 0, "edits": [broken]}),
                ("check_app", {"draft": 1}),
            ]
            draft = 1
            edits = [{"file": "app.ui", "find": ui[:-1], "replace": ui}, edit]
        else:
            edits = [edit]
        plan += [
            ("edit_app", {"draft": draft, "edits": edits}),
            ("check_app", {"draft": draft + 1}),
            (
                "submit_change",
                {"draft": draft + 1, "message": answer, "conflict": None},
            ),
        ]
    if name == "import-edit":
        state = {
            "import": {"previewReady": True, "status": "ready", "branch": "linux"},
            "importLocal": {
                "sourceAvailable": True,
                "context": {
                    "paths": ["editor.py", "mark.png"],
                    "files": {"editor.py": "# acquisition excerpt"},
                },
            },
        }
    return (
        {
            "expected": expected,
            "revision": revision,
            "message": answer,
            "state": state,
            "text": text,
            "image": name == "import-edit",
        },
        plan,
        broken,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--checker", type=Path, required=True)
    parser.add_argument("--omp", required=True)
    parser.add_argument("--trials", type=int, choices=range(1, 4), default=3)
    parser.add_argument("--refinement", choices=("small", "large"))
    parser.add_argument("--verify-live-validator", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.omp = str(Path(args.omp).resolve())
    args.model = "fixture/inkpad"
    args.editor = FIXTURES / "editor.json"
    editor = json.loads(args.editor.read_bytes())
    rows = {r["name"]: r for r in json.loads((FIXTURES / "requests.json").read_bytes())}
    # This preflight uses only the synthetic provider. It exercises precisely
    # the same validator selection and single rejection as the live comparison.
    cases = ("correction",) if args.verify_live_validator else CASES
    with (
        tempfile.TemporaryDirectory() as temp,
        ThreadingHTTPServer(("127.0.0.1", 0), Model) as server,
    ):
        root = Path(temp)
        if args.refinement:
            cases = ("visual", "correction", "question")
            if args.refinement == "large":
                editor = runpy.run_path(str(HERE.with_name("editor_fixture.py")))[
                    "larger_editor"
                ](editor)
                args.editor = root / "larger-editor.json"
                args.editor.write_text(json.dumps(editor))
                assert args.editor.stat().st_size > 8192
        server.refinement = args.refinement
        private = root / "agent"
        private.mkdir(mode=0o700)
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
                            "input": ["text", "image"],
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
            QT_QPA_PLATFORM="offscreen",
            GTK_A11Y="none",
            GSK_RENDERER="cairo",
            CENTAUR_AGENT_DRAFT_CHECKER=str(args.checker.resolve()),
        )
        threading.Thread(target=server.serve_forever, daemon=True).start()
        server.verify_live_validator = args.verify_live_validator
        try:
            with args.out.open("w") as output:
                for trial in range(1 if args.verify_live_validator else args.trials):
                    for name in cases:
                        for mode in (
                            ("baseline", "candidate")
                            if trial % 2 == 0
                            else ("candidate", "baseline")
                        ):
                            args.bin_dir = getattr(args, mode).resolve()
                            args.runner = args.bin_dir / "centaur-gtk4-preview"
                            os.environ["CENTAUR_AGENT_TOOLS"] = (
                                "draft" if mode == "candidate" else ""
                            )
                            work = root / f"{trial}-{name}-{mode}"
                            work.mkdir()
                            trace = work / "synthetic-check-failure"
                            os.environ["BENCH_SYNTHETIC_CHECK_TRACE"] = str(trace)
                            if args.verify_live_validator or args.refinement:
                                configure_validator(
                                    args, args.bin_dir, work, mode, name == "correction"
                                )
                            observer = work / "observer"
                            observer.write_text(
                                "#!/bin/sh\nexec "
                                + shlex.join([sys.executable, str(HERE), "--observe"])
                                + ' "$@"\n'
                            )
                            observer.chmod(0o700)
                            server.case = name
                            server.row = rows[name]
                            server.marker = "Centaur comparative trial 42b6"
                            server.requests = 0
                            server.verdicts = []
                            server.http_bytes = server.schema_bytes = 0
                            fixture, server.plan, server.broken = scenario(
                                name, rows[name], editor, server.marker
                            )
                            if mode == "candidate" and name == "create":
                                # The direct path materialises the same editable frame as create_app.
                                # Keep the original provider reply and the V0.4.2 control intact.
                                framed = json.loads(json.dumps(fixture["expected"]))
                                templates = HERE.parents[2] / "templates/window-v1"
                                framed["files"]["app.py"] += (
                                    "\n" + (templates / "frame.py").read_text()
                                )
                                framed["files"]["style.css"] = (
                                    (templates / "frame.css").read_text()
                                    + "\n"
                                    + framed["files"]["style.css"]
                                )
                                framed["designSystem"] = "centaur-window-v1"
                                fixture["expected"] = framed
                            server.batched_reads = (
                                args.refinement == "large"
                                and name == "question"
                                and trial > 0
                            )
                            if args.refinement == "large" and name == "question":
                                fixture["text"] = (
                                    "Which body font size and window factory are defined? "
                                    + server.marker
                                )
                                fixture["message"] = (
                                    "The body is 14px and create_window builds the window."
                                )
                                server.row = {
                                    "reply": {
                                        "kind": "question",
                                        "message": fixture["message"],
                                    }
                                }
                                server.plan = [
                                    (
                                        "read_app_files",
                                        {
                                            "file": "style.css",
                                            "startLine": 1,
                                            "endLine": 3,
                                        },
                                    ),
                                    (
                                        "read_app_files",
                                        {
                                            "file": "app.py",
                                            "startLine": 1,
                                            "endLine": 15,
                                        },
                                    ),
                                ]
                            elif args.refinement and name != "question":
                                patch = rows[name]["reply"]["edits"]
                                server.plan = (
                                    []
                                    if args.refinement == "small"
                                    else [("read_app_files", {"file": "style.css"})]
                                )
                                server.plan.append(
                                    ("edit_app", {"draft": 0, "edits": patch})
                                )
                                if name == "correction":
                                    server.plan.append(("check_app", {"draft": 1}))
                                server.plan.append(
                                    (
                                        "submit_change",
                                        {
                                            "draft": 1,
                                            "message": fixture["message"],
                                            "conflict": None,
                                        },
                                    )
                                )
                            result = SAMPLE(
                                args, work, name, fixture, replay_direct=False
                            )
                            runtime = [
                                json.loads(line)
                                for line in (work / name / "runtime.jsonl")
                                .read_text()
                                .splitlines()
                            ]
                            rpc = any(r["rpc"] for r in runtime)
                            if args.verify_live_validator or (
                                args.refinement and name == "correction"
                            ):
                                assert (work / "rejected").is_file(), (
                                    "The Host did not run the injected validator"
                                )
                                assert len(runtime) == (1 if rpc else 2), (
                                    "The expected recovery path did not run"
                                )
                            report = {
                                "system": os.uname().machine,
                                "case": name,
                                "mode": mode,
                                "trial": trial + 1,
                                "verified": result["verified"],
                                "rpc": rpc,
                                "processes": len(runtime),
                                "providerExchanges": server.requests,
                                "providerRequestBytes": server.http_bytes,
                                "toolSchemaBytesCompact": server.schema_bytes,
                                "fixture": args.refinement or "original",
                                "batchedReads": bool(server.batched_reads and rpc),
                                "bundleBytes": args.editor.stat().st_size,
                                **activity_metrics(result),
                                "initialRequestBytes": result["requestBytes"]
                                if rpc
                                else [r["filePromptBytes"] for r in runtime],
                                "toolResultBytes": result["controlledTools"].get(
                                    "resultBytes", 0
                                ),
                                "toolArgumentBytes": result["controlledTools"].get(
                                    "argumentBytes", 0
                                ),
                                "draftChecks": result["controlledTools"].get(
                                    "checks", 0
                                ),
                                "completionMs": result["coordinatorMs"],
                                "peakOmpKiB": max(r["peakOmpKiB"] for r in runtime),
                                "providerTokens": None,
                                "stagesMs": result["spansMs"],
                            }
                            if server.verdicts:
                                report["toolOutcomes"] = server.verdicts
                            if not result["verified"]:
                                report["termination"] = result["termination"]
                                report["phases"] = [
                                    phase for phase, _ in result["phases"]
                                ]
                                if trace.exists():
                                    print(
                                        "Synthetic GTK checker:",
                                        trace.read_text(errors="replace"),
                                        flush=True,
                                    )
                            print(json.dumps(report), file=output, flush=True)
                            print(
                                name,
                                mode,
                                report["verified"],
                                "RPC" if rpc else "legacy",
                                flush=True,
                            )
                            assert result["verified"] and rpc == (
                                mode == "candidate"
                                and name not in ("create", "import-edit")
                            ), report
        finally:
            server.shutdown()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--native-check"]:
        sys.exit(native_check())
    if sys.argv[1:2] == ["--observe"]:
        sys.exit(observe(sys.argv[2:]))
    main()
