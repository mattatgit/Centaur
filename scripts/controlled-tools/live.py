"""Single-use paired live comparisons in disposable workspaces on the Framework."""

import argparse
import configparser
import json
import os
import queue
import re
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
harness = runpy.run_path(str(HERE.with_name("compare.py")))
ROOT, CASES = harness["ROOT"], harness["CASES"]
XDG = ("HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME")
BASELINE = "/nix/store/8zj2gmdxsjlb1qjwjsg29dn252qazfz4-centaur-gtk4-preview-0.4.2"
PROMPTS = {
    "create": "Create a small Markdown editor with a native multiline text editor.",
    "visual": "Change the editor body font size from 14px to 16px. Keep all other styling and behaviour intact.",
    "behaviour": "Wrap long lines at word boundaries and break long words. Preserve the other editor settings.",
    "correction": "Change only the editor font size from 14px to 16px. Keep all other styling and behaviour intact.",
    "question": "How wide is the editor by default, in logical pixels? Answer without changing the app.",
    "import-edit": "Set the editor body font size to 16px and preserve the rest of the imported editor.",
}


def settings():
    home = Path.home()
    config = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
    state = Path(os.environ.get("XDG_STATE_HOME", home / ".local/state"))
    desktop = config / "centaur-gtk4/desktop.json"
    local = json.loads(desktop.read_bytes()) if desktop.is_file() else {}
    project_root = local.get("dataDir", "")
    regular = (
        Path(project_root)
        if Path(project_root).is_absolute()
        else home / ".local/share/Centaur/GTK4"
    )
    prefs = configparser.ConfigParser(interpolation=None, strict=False)
    prefs.read(regular / "preferences.ini")
    model = prefs.get("agent", "model", fallback="") or os.environ.get(
        "CENTAUR_MODEL", ""
    )
    if not re.fullmatch(r"[\w.:-]+/[\w./:-]{1,250}", model, re.ASCII):
        sys.exit(
            "A selected provider and model are required in the regular Centaur Settings."
        )
    return state / "centaur-acceptance/controlled-tools-phase2-live", model


def assessment(name, details):
    def assess(old, new, project, unchanged):
        files = (new or {}).get("files", {})
        original = old["files"]
        changed = sorted(
            key
            for key in set(original) | set(files)
            if original.get(key) != files.get(key)
        )
        details["changedFiles"] = [key for key in changed if key in original]
        rev = project.get("revision")
        details["revision"] = rev
        details["sourceUnchanged"] = unchanged
        if name == "create":
            return rev == 1 and "GtkTextView" in (
                files.get("app.ui", "") + files.get("app.py", "")
            ).replace("Gtk.TextView", "GtkTextView")
        if name == "question":
            return (
                rev == 1
                and unchanged
                and any(
                    m.get("kind") == "agent"
                    and re.search(r"\b600\b", m.get("text", ""))
                    for m in project["messages"]
                )
            )
        if rev != 2 or {k: v for k, v in new.items() if k != "files"} != {
            k: v for k, v in old.items() if k != "files"
        }:
            return False
        if name == "behaviour":
            return changed == ["app.py"] and files["app.py"] == original[
                "app.py"
            ].replace("WrapMode.NONE", "WrapMode.WORD_CHAR")
        return changed == ["style.css"] and files["style.css"] == original[
            "style.css"
        ].replace("14px", "16px")

    return assess


def live_fixture(name, row, editor, details):
    fixture, _, _ = harness["scenario"](name, row, editor, "")
    fixture.update(text=PROMPTS[name], assess=assessment(name, details))
    if name in ("visual", "correction", "import-edit"):
        # The scripted correction changes wrapping. The live request changes
        # only the editor font, including when the Host rejects its first edit.
        css = editor["files"]["style.css"]
        if css.count("font-size: 14px;") != 1:
            raise ValueError(
                "Expected one 14px font-size declaration in the editor fixture"
            )
        fixture["expected"] = {
            **editor,
            "files": {
                **editor["files"],
                "style.css": css.replace("font-size: 14px;", "font-size: 16px;"),
            },
        }
    return fixture


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--candidate", required=True, type=Path)
    p.add_argument("--checker", required=True, type=Path)
    p.add_argument("--refinement-probe", type=Path)
    p.add_argument("--results", action="store_true")
    args = p.parse_args()
    if os.uname().machine != "x86_64" or not Path("/etc/NIXOS").exists():
        sys.exit("Run the live comparison on the physical NixOS Framework.")
    os.umask(0o077)
    receipt, args.model = settings()
    if args.refinement_probe:
        receipt = receipt.with_name("controlled-tools-refinement-live")
    receipt.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.results:
        for path in sorted(receipt.glob("*-*.json")):
            print(path.read_text().strip())
        return
    sys.path.insert(0, str(ROOT / "gtk4/embedding"))
    from agent_install import PACKAGES
    from updater import KEY

    package = PACKAGES["x86_64-linux"]
    os.environ.pop("BENCH_SYNTHETIC_CHECK_TRACE", None)
    nx = [
        "nix",
        "--extra-experimental-features",
        "nix-command",
        "--option",
        "max-jobs",
        "0",
        "--option",
        "builders",
        "",
        "--option",
        "fallback",
        "false",
    ]
    for path in (BASELINE, package.root):
        subprocess.run(
            [*nx, "copy", "--from", "https://mattatgit-centaur.cachix.org", path],
            check=True,
        )
        subprocess.run(
            [
                *nx,
                "store",
                "verify",
                "--sigs-needed",
                "1",
                "--option",
                "trusted-public-keys",
                KEY,
                path,
            ],
            check=True,
        )
    args.omp = package.root + "/bin/omp"
    args.editor = ROOT / "tests/fixtures/prompts/editor.json"
    small_editor = json.loads(args.editor.read_bytes())
    rows = {
        r["name"]: r
        for r in json.loads((args.editor.parent / "requests.json").read_bytes())
    }
    print(
        "Checking reads, cancellation and two corrections with the local test provider.",
        flush=True,
    )
    environment = {
        k: os.environ[k]
        for k in ("PATH", "LANG", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")
        if k in os.environ
    }
    with tempfile.TemporaryDirectory() as empty:
        local_env = dict(environment, HOME=empty, CENTAUR_PORT="0")
        probe = subprocess.run(
            [
                sys.executable,
                "-I",
                HERE.with_name("check.py"),
                "--omp",
                args.omp,
                "--bin-dir",
                args.candidate / "bin",
                "--checker",
                args.checker,
            ],
            env=local_env,
            check=False,
            cwd=empty,
            timeout=300,
        )
        if probe.returncode == 0:
            subprocess.run(
                [
                    sys.executable,
                    "-I",
                    HERE.with_name("compare.py"),
                    "--verify-live-validator",
                    "--baseline",
                    Path(BASELINE) / "bin",
                    "--candidate",
                    args.candidate / "bin",
                    "--omp",
                    args.omp,
                    "--checker",
                    args.checker,
                    "--out",
                    Path(empty) / "preflight.jsonl",
                ],
                env=local_env,
                cwd=empty,
                timeout=300,
                check=True,
            )
        if args.refinement_probe and probe.returncode == 0:
            for size in ("small", "large"):
                subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        HERE.with_name("compare.py"),
                        "--refinement",
                        size,
                        "--trials",
                        "1",
                        "--baseline",
                        Path(BASELINE) / "bin",
                        "--candidate",
                        args.candidate / "bin",
                        "--omp",
                        args.omp,
                        "--checker",
                        args.checker,
                        "--out",
                        Path(empty) / (size + "-preflight.jsonl"),
                    ],
                    env=local_env,
                    cwd=empty,
                    timeout=300,
                    check=True,
                )
            expected = live_fixture("correction", rows["correction"], small_editor, {})[
                "expected"
            ]
            result = runpy.run_path(str(HERE.with_name("precision.py")))["compare"](
                args.refinement_probe,
                Path(empty) / "render-preflight",
                small_editor,
                expected,
                expected,
            )
            if (
                result["rendered"] != "matched"
                or not result["fontChangeVisibleInControl"]
            ):
                sys.exit(
                    "The private render control failed before using the configured model."
                )
    if probe.returncode:
        sys.exit(
            "The local tool check failed before the live comparison. Please share the final output."
        )
    version = subprocess.check_output(
        [args.candidate / "bin/centaur-gtk4", "--version"], text=True
    ).strip()
    os.environ.update({"BENCH_OWNER_" + name: os.environ.get(name, "") for name in XDG})
    os.environ.update(
        QT_QPA_PLATFORM="offscreen",
        CENTAUR_PORT="0",
    )
    with tempfile.TemporaryDirectory(prefix="centaur-phase2-live-") as tmp:
        root = Path(tmp)
        for name, suffix in zip(XDG, ("home", "config", "state", "cache", "data")):
            folder = root / suffix
            folder.mkdir()
            os.environ[name] = str(folder)
        sizes = ("small", "large") if args.refinement_probe else ()
        cases = (
            [(size, "correction") for size in sizes]
            if sizes
            else [(None, name) for name in CASES]
        )
        for index, (size, name) in enumerate(cases):
            editor = small_editor
            if size == "large":
                editor = runpy.run_path(str(HERE.with_name("editor_fixture.py")))[
                    "larger_editor"
                ](small_editor)
            if size:
                args.editor = root / (size + ".json")
                args.editor.write_text(json.dumps(editor))
            for mode in (
                ("baseline", "candidate")
                if index % 2 == 0
                else ("candidate", "baseline")
            ):
                key = (size or name) + "-" + mode
                # Reserve the submission before it starts. Restarting can only run previously unattempted cases.
                try:
                    (receipt / (key + ".started")).touch(exist_ok=False)
                except FileExistsError:
                    print("Already attempted:", key, flush=True)
                    continue
                work = root / key
                work.mkdir()
                harness["script"](
                    work / "observer",
                    [sys.executable, str(HERE.with_name("compare.py")), "--observe"],
                )
                package = args.candidate if mode == "candidate" else Path(BASELINE)
                harness["configure_validator"](
                    args, package / "bin", work, mode, name == "correction"
                )
                if size and mode == "candidate":
                    os.environ["CENTAUR_AGENT_TOOLS"] = "iterative"
                detail = {
                    "case": name,
                    "mode": mode,
                    "model": args.model,
                    "candidate": version,
                    "system": "x86_64-linux",
                }
                fixture = live_fixture(name, rows[name], editor, detail)
                if size:
                    detail.update(fixture=size, bundleBytes=args.editor.stat().st_size)
                print("Running", key, flush=True)
                try:
                    result = harness["SAMPLE"](
                        args,
                        work,
                        name,
                        fixture,
                        replay_direct=False,
                        timeout_seconds=400,
                    )
                    log = work / name / "runtime.jsonl"
                    runtime = (
                        [json.loads(line) for line in log.read_text().splitlines()]
                        if log.exists()
                        else []
                    )
                    rpc = any(r["rpc"] for r in runtime)
                    expected_rpc = mode == "candidate" and name not in (
                        "create",
                        "import-edit",
                    )
                    detail.update(
                        verified=result["verified"]
                        and (name != "correction" or (work / "rejected").exists()),
                        precisionPassed=result["verified"],
                        expectedPath=(rpc == expected_rpc and bool(runtime)),
                        processes=len(
                            (work / name / "invocations").read_text().splitlines()
                        )
                        if (work / name / "invocations").exists()
                        else 0,
                        **harness["activity_metrics"](result),
                        rpc=rpc,
                        completionMs=result["coordinatorMs"],
                        requestBytes=result["requestBytes"]
                        if rpc
                        else [r["filePromptBytes"] for r in runtime],
                        tools=result["controlledTools"],
                        stagesMs=result["spansMs"],
                        rejectionInjected=(work / "rejected").exists(),
                        peakOmpKiB=max(
                            (r["peakOmpKiB"] for r in runtime), default=None
                        ),
                        providerUsage=[r["providerTokens"] for r in runtime],
                    )
                    if size:
                        # Take screenshots after the request clock has stopped. Only a
                        # disposable fixture crosses the private render boundary.
                        accepted_files = list(
                            (work / name / "data/projects").glob("*/App.gtk.json")
                        )
                        if len(accepted_files) != 1:
                            raise RuntimeError(
                                "Unable to identify the disposable source"
                            )
                        accepted = json.loads(accepted_files[0].read_bytes())
                        expected = fixture["expected"]
                        detail["providerExchangesObserved"] = sum(
                            r["assistantTurns"] for r in runtime
                        )
                        detail["modelIdentity"] = harness["model_identity"](runtime)
                        detail["selectedModelObserved"] = detail["modelIdentity"] == "matched"
                        detail["precision"] = runpy.run_path(
                            str(HERE.with_name("precision.py"))
                        )["compare"](
                            args.refinement_probe,
                            receipt / ("frames-" + key),
                            editor,
                            expected,
                            accepted,
                            retain_sources=True,
                        )
                        precision = detail["precision"]
                        scoped = (
                            precision["changedFiles"] == ["style.css"]
                            and not precision["metadataChanged"]
                            and precision["cssAgainstRequestedResult"].get(
                                "orderedDeclarationsMatch"
                            )
                            is True
                        )
                        detail["verified"] = bool(
                            scoped
                            and precision["rendered"] == "matched"
                            and precision["fontChangeVisibleInControl"]
                            and precision["typingChangedCanvas"]
                            and detail["revision"] == 2
                            and detail["expectedPath"]
                            and detail["selectedModelObserved"]
                            and detail["rejectionInjected"]
                        )
                except (
                    OSError,
                    ValueError,
                    RuntimeError,
                    subprocess.SubprocessError,
                    queue.Empty,
                ) as error:
                    detail.update(verified=False, failure=type(error).__name__)
                line = json.dumps(detail, sort_keys=True)
                (receipt / (key + ".json")).write_text(line + "\n")
                print(line, flush=True)
    rows = [json.loads(path.read_text()) for path in sorted(receipt.glob("*-*.json"))]
    report = receipt / "report.json"
    report.write_text(json.dumps(rows, indent=2) + "\n")
    print(
        f"Finished with {len(rows)} recorded outcomes. The file to share is {report}",
        flush=True,
    )


if __name__ == "__main__":
    main()
