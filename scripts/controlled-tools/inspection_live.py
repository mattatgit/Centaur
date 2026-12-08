"""One authorised pair on the same model, fixture, contract and checker."""

import argparse
import hashlib
import json
import os
import runpy
import signal
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
live = runpy.run_path(str(HERE / "live.py"))
harness = live["harness"]
visual = runpy.run_path(str(HERE / "visual_fixture.py"))


class ActivityObserver:
    def __init__(self, command, directory):
        self.command = command
        self.directory = directory
        self.process = None

    def open(self, data, project, environment):
        self.process = subprocess.Popen(
            [*self.command, data, project, self.directory],
            env=environment,
            start_new_session=True,
        )
        until = time.monotonic() + 25
        while not (self.directory / "ready").exists():
            if self.process.poll() is not None or time.monotonic() > until:
                raise RuntimeError("GTK activity view did not open")
            time.sleep(0.05)

    def close(self):
        if self.process and self.process.poll() is None:
            os.killpg(self.process.pid, signal.SIGTERM)
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(self.process.pid, signal.SIGKILL)
                self.process.wait()


def render(probe, directory, bundle):
    directory.mkdir(mode=0o700, exist_ok=False)
    source = directory / "bundle.json"
    source.write_text(json.dumps(bundle))
    subprocess.run(
        [probe, "--source", source, "--out", directory], check=True, timeout=25
    )
    from PIL import Image, ImageChops

    with (
        Image.open(directory / "initial.png") as initial,
        Image.open(directory / "typed.png") as typed,
    ):
        return bool(
            ImageChops.difference(
                initial.convert("RGB"), typed.convert("RGB")
            ).getbbox()
        )


def main():
    p = argparse.ArgumentParser()
    for key in ("candidate", "checker", "probe", "view", "systemd-run"):
        p.add_argument("--" + key, required=True, type=Path)
    p.add_argument(
        "--authorise-pair",
        action="store_true",
        help="Use the configured model for two requests, allowing up to two private notebook frames in the second.",
    )
    args = p.parse_args()
    if (
        not args.authorise_pair
        or os.uname().machine != "x86_64"
        or not Path("/etc/NIXOS").exists()
    ):
        sys.exit("The authorised pair runs on the physical NixOS Framework.")
    os.umask(0o077)
    limits = subprocess.run(
        [
            args.systemd_run,
            "--user",
            "--scope",
            "--collect",
            "--quiet",
            "-p",
            "MemoryMax=768M",
            "-p",
            "TasksMax=96",
            "-p",
            "CPUQuota=100%",
            sys.executable,
            "-I",
            HERE.parents[1] / "gtk4/embedding/private_runtime.py",
            "--check-limits",
        ],
        timeout=15,
        check=False,
    )
    if limits.returncode:
        sys.exit(
            "Private rendering is unavailable in this user session. The model comparison has not started."
        )
    receipt, args.model = live["settings"]()
    receipt = receipt.with_name("private-inspection-phase3a")
    receipt.mkdir(mode=0o700, parents=True, exist_ok=True)
    sys.path.insert(0, str(HERE.parents[1] / "gtk4/embedding"))
    from agent_install import PACKAGES
    from updater import KEY

    package = PACKAGES["x86_64-linux"]
    nx = [
        "nix",
        "--extra-experimental-features",
        "nix-command",
        "--option",
        "builders",
        "",
        "--max-jobs",
        "0",
        "--option",
        "fallback",
        "false",
    ]
    subprocess.run(
        [*nx, "copy", "--from", "https://mattatgit-centaur.cachix.org", package.root],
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
            package.root,
        ],
        check=True,
    )
    with open(Path(package.root) / "bin/.omp-wrapped", "rb") as f:
        assert hashlib.file_digest(f, "sha256").hexdigest() == package.executable_sha256
    args.omp = package.root + "/bin/omp"
    version = subprocess.check_output(
        [args.candidate / "bin/centaur-gtk4", "--version"], text=True
    ).strip()
    # The signed runtime alone receives the ordinary provider configuration.
    for key in live["XDG"]:
        os.environ["BENCH_OWNER_" + key] = os.environ.get(key, "")
    os.environ.update(
        QT_QPA_PLATFORM="offscreen", CENTAUR_PORT="0", DISABLE_AUTOUPDATER="1"
    )
    editor = json.loads(
        (HERE.parents[1] / "tests/fixtures/prompts/editor.json").read_bytes()
    )
    before = visual["notebook"](editor)
    with tempfile.TemporaryDirectory(prefix="centaur-inspection-pair-") as tmp:
        root = Path(tmp)
        for key in live["XDG"]:
            directory = root / key
            directory.mkdir()
            os.environ[key] = str(directory)
        args.editor = root / "notebook.json"
        args.editor.write_text(json.dumps(before))
        if not (receipt / "before").exists():
            assert render(args.probe, receipt / "before", before)
        for name, authorise in [
            ("without-inspection", False),
            ("with-inspection", True),
        ]:
            # Never replay a model submission, including after an interruption.
            if (receipt / (name + ".started")).exists():
                print("Already reserved:", name, flush=True)
                continue
            work = root / name
            work.mkdir()
            harness["script"](
                work / "observer",
                [sys.executable, str(HERE / "compare.py"), "--observe"],
            )
            harness["configure_validator"](
                args, args.candidate / "bin", work, "candidate", False
            )
            os.environ.update(
                CENTAUR_AGENT_TOOLS="iterative",
                CENTAUR_AGENT_DRAFT_CHECKER=str(args.checker),
            )
            observer = ActivityObserver([args.view, args.candidate], work)
            started = []

            def submit(at, marker=receipt / (name + ".started"), times=started):
                marker.touch(exist_ok=False)
                times.append(at)

            spec = {
                "state": {},
                "text": visual["BRIEF"],
                "inspectDraft": authorise,
                "assess": lambda old, new, state, unchanged: (
                    state.get("revision") == 2 and not unchanged
                ),
                "on_open": observer.open,
                "on_submit": submit,
                "on_finish": observer.close,
            }
            print("Running", name, flush=True)
            row = {
                "arm": name,
                "model": args.model,
                "candidate": version,
                "brief": visual["BRIEF"],
            }
            try:
                result = harness["SAMPLE"](
                    args, work, "design", spec, replay_direct=False, timeout_seconds=400
                )
                accepted_paths = list(
                    (work / "design/data/projects").glob("*/App.gtk.json")
                )
                if len(accepted_paths) != 1:
                    raise ValueError("Missing disposable project")
                after = json.loads(accepted_paths[0].read_bytes())
                activity = work / "painted.jsonl"
                records = [
                    json.loads(l)
                    for l in (work / "design/runtime.jsonl").read_text().splitlines()
                ]
                row.update(
                    committed=result["verified"],
                    termination=result["termination"],
                    changedFiles=[
                        k
                        for k in before["files"]
                        if before["files"][k] != after["files"][k]
                    ],
                    metadataPreserved={k: v for k, v in before.items() if k != "files"}
                    == {k: v for k, v in after.items() if k != "files"},
                    typingChangesCanvas=render(args.probe, receipt / name, after),
                    controls=result["controlledTools"],
                    coordinatorMs=result["coordinatorMs"],
                    hostPhases=result["phases"],
                    localSpansMs=result["spansMs"],
                    agentTimingsMs=result["observedMs"],
                    paintedCaptions=[
                        {
                            "caption": item["caption"],
                            "ms": round(1000 * (item["monotonic"] - started[0])),
                        }
                        for item in (
                            json.loads(l) for l in activity.read_text().splitlines()
                        )
                    ]
                    if activity.exists()
                    else [],
                    providerExchanges=sum(r["assistantTurns"] for r in records),
                    providerUsage=[r["providerTokens"] for r in records],
                    invocations=[
                        {k: r[k] for k in ("modelIdentity", "assistantTurns", "timingsMs", "ompMs", "exit")}
                        for r in records
                    ],
                    modelIdentity=harness["model_identity"](records),
                    selectedModelObserved=harness["model_identity"](records) == "matched",
                )
            except Exception as error:
                row["failure"] = type(error).__name__
                raise
            finally:
                observer.close()
                (receipt / (name + ".json")).write_text(json.dumps(row, indent=2))
    results = [
        json.loads((receipt / (arm + ".json")).read_bytes())
        for arm in ("without-inspection", "with-inspection")
    ]
    (receipt / "report.json").write_text(json.dumps(results, indent=2))
    archive = receipt / "phase3a-design-review.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as review:
        review.write(receipt / "report.json", "report.json")
        for arm in ("before", "without-inspection", "with-inspection"):
            for filename in ("bundle.json", "initial.png", "typed.png"):
                path = Path(arm, filename)
                review.write(receipt / path, str(path))
    print("Review report, disposable app sources and renderings:", archive)


if __name__ == "__main__":
    main()
