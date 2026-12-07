"""Six paired, single-use live requests in disposable workspaces on the Framework."""

import argparse
import configparser
import json
import os
import queue
import re
import runpy
import shlex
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
    os.execv(checker, [checker, sys.argv[-1]])


def script(path, args):
    path.write_text("#!/bin/sh\nexec " + shlex.join(args) + ' "$@"\n')
    path.chmod(0o700)
    return path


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


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--candidate", required=True, type=Path)
    p.add_argument("--checker", required=True, type=Path)
    p.add_argument("--results", action="store_true")
    args = p.parse_args()
    if os.uname().machine != "x86_64" or not Path("/etc/NIXOS").exists():
        sys.exit("Run the live comparison on the physical NixOS Framework.")
    os.umask(0o077)
    receipt, args.model = settings()
    receipt.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.results:
        for path in sorted(receipt.glob("*-*.json")):
            print(path.read_text().strip())
        return
    sys.path.insert(0, str(ROOT / "gtk4/embedding"))
    from agent_install import PACKAGES
    from updater import KEY

    package = PACKAGES["x86_64-linux"]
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
            env=dict(environment, HOME=empty, CENTAUR_PORT="0"),
            check=False,
            cwd=empty,
            timeout=300,
        )
    if probe.returncode:
        sys.exit(
            "The local tool check failed before the live comparison. Please share the final output."
        )
    editor = json.loads(args.editor.read_bytes())
    rows = {
        r["name"]: r
        for r in json.loads((args.editor.parent / "requests.json").read_bytes())
    }
    version = subprocess.check_output(
        [args.candidate / "bin/centaur-gtk4", "--version"], text=True
    ).strip()
    os.environ.update({"BENCH_OWNER_" + name: os.environ.get(name, "") for name in XDG})
    os.environ.update(
        BENCH_NATIVE_CHECKER=str(args.checker),
        QT_QPA_PLATFORM="offscreen",
        CENTAUR_PORT="0",
    )
    with tempfile.TemporaryDirectory(prefix="centaur-phase2-live-") as tmp:
        root = Path(tmp)
        for name, suffix in zip(XDG, ("home", "config", "state", "cache", "data")):
            folder = root / suffix
            folder.mkdir()
            os.environ[name] = str(folder)
        for index, name in enumerate(CASES):
            for mode in (
                ("baseline", "candidate")
                if index % 2 == 0
                else ("candidate", "baseline")
            ):
                key = name + "-" + mode
                # Reserve the submission before it starts. Restarting can only run previously unattempted cases.
                try:
                    (receipt / (key + ".started")).touch(exist_ok=False)
                except FileExistsError:
                    print("Already attempted:", key, flush=True)
                    continue
                work = root / key
                work.mkdir()
                script(
                    work / "observer",
                    [sys.executable, str(HERE.with_name("compare.py")), "--observe"],
                )
                args.runner = script(
                    work / "native-check", [sys.executable, str(HERE), "--native-check"]
                )
                os.environ.update(
                    CENTAUR_AGENT_TOOLS="draft" if mode == "candidate" else "",
                    CENTAUR_AGENT_DRAFT_CHECKER=str(args.runner),
                )
                if name == "correction":
                    os.environ["BENCH_REJECT_FIRST"] = str(work / "rejected")
                else:
                    os.environ.pop("BENCH_REJECT_FIRST", None)
                args.bin_dir = (
                    args.candidate if mode == "candidate" else Path(BASELINE)
                ) / "bin"
                fixture, _, _ = harness["scenario"](name, rows[name], editor, "")
                detail = {
                    "case": name,
                    "mode": mode,
                    "model": args.model,
                    "candidate": version,
                    "system": "x86_64-linux",
                }
                fixture.update(text=PROMPTS[name], assess=assessment(name, detail))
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
                        verified=result["verified"],
                        expectedPath=(rpc == expected_rpc and bool(runtime)),
                        processes=len(
                            (work / name / "invocations").read_text().splitlines()
                        )
                        if (work / name / "invocations").exists()
                        else 0,
                        firstMeaningfulMs=harness["first_meaningful"](result["phases"]),
                        rpc=rpc,
                        completionMs=result["coordinatorMs"],
                        requestBytes=result["requestBytes"]
                        if rpc
                        else [r["filePromptBytes"] for r in runtime],
                        firstActivityMs=result["firstObservedMs"].get("firstProvider"),
                        tools=result["controlledTools"],
                        stagesMs=result["spansMs"],
                        rejectionInjected=(work / "rejected").exists(),
                        peakOmpKiB=max(
                            (r["peakOmpKiB"] for r in runtime), default=None
                        ),
                        providerUsage=[r["providerTokens"] for r in runtime],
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
    if sys.argv[1:2] == ["--native-check"]:
        sys.exit(native_check())
    main()
