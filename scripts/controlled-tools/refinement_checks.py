"""Measure validation without a provider and probe containment with synthetic sentinels."""

import argparse
import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def check_cancel(args, config, root, bundle, identity, validate):
    # Record just the name of the real user scope created by this invocation.
    launcher = root / "record-unit"
    unit_file = root / "unit"
    launcher.write_text(
        f"#!{sys.executable} -I\nimport os, sys\nfrom pathlib import Path\n"
        f"Path({str(unit_file)!r}).write_text(sys.argv[sys.argv.index('--unit')+1])\n"
        f"os.execv({args.systemd!r}, [{args.systemd!r}, *sys.argv[1:]])\n"
    )
    launcher.chmod(0o700)
    env = dict(
        os.environ,
        XDG_RUNTIME_DIR=f"/run/user/{os.getuid()}",
        DBUS_SESSION_BUS_ADDRESS=f"unix:path=/run/user/{os.getuid()}/bus",
    )
    group = None
    pids = set()

    def ready():
        nonlocal group
        if not unit_file.is_file():
            return False
        if group is None:
            value = subprocess.run(
                [
                    args.systemctl,
                    "--user",
                    "show",
                    unit_file.read_text(),
                    "-p",
                    "ControlGroup",
                    "--value",
                ],
                check=False,
                env=env,
                capture_output=True,
                text=True,
            )
            path = value.stdout.strip()
            if not path.startswith("/") or ".." in Path(path).parts:
                return False
            group = Path("/sys/fs/cgroup") / path.lstrip("/")
        try:
            members = (group / "cgroup.procs").read_text().split()
            names = [(Path("/proc") / pid / "cmdline").read_bytes() for pid in members]
        except FileNotFoundError:
            return False
        if not any(b"/libexec/window.py" in name for name in names):
            return False
        assert (group / "memory.max").read_text().strip() == str(768 * 1024 * 1024)
        assert (group / "pids.max").read_text().strip() == "96"
        quota, period = (group / "cpu.max").read_text().split()
        assert quota == period
        pids.update(members)
        return True

    started = time.monotonic()
    try:
        validate(
            dict(config, systemdRun=str(launcher)), identity, bundle, cancelled=ready
        )
    except InterruptedError:
        elapsed = round(1000 * (time.monotonic() - started))
    else:
        raise AssertionError("The real worker never reached the cancellation point")
    deadline = time.monotonic() + 2
    while group.exists() and time.monotonic() < deadline:
        time.sleep(0.03)
    assert not group.exists() and pids
    return {
        "startToCleanupMs": elapsed,
        "scopeRemoved": True,
        "observedMembers": len(pids),
    }


def run(args, root):
    sys.path.insert(0, str(args.source / "gtk4/embedding"))
    from deploy_install import validate
    from private_display import private_display

    editor = json.loads(
        (args.source / "tests/fixtures/prompts/editor.json").read_text()
    )
    bundle = root / "fixture.json"
    bundle.write_text(json.dumps(editor))
    config = {
        "systemdRun": args.systemd,
        "systemctl": args.systemctl,
        "runtime": args.runtime,
        "xvfb": args.old_display,
        "validationPath": os.environ["PATH"],
    }
    identity = "org.centaur.App" + "0" * 32

    # The fixture is fixed, public and contains no project or provider data.
    # On a failure retain the exact launch stage in the engineering log.
    def check_fixture(config, identity, bundle, **kwargs):
        with tempfile.TemporaryFile() as trace:
            try:
                return validate(config, identity, bundle, worker_stderr=trace, **kwargs)
            except InterruptedError:
                raise
            except Exception:
                trace.seek(0)
                print(
                    "Synthetic GTK checker:",
                    trace.read(4096).decode(errors="replace"),
                    flush=True,
                )
                raise

    timings = {"fixed": [], "ready": []}
    for order in [("fixed", "ready"), ("ready", "fixed"), ("fixed", "ready")]:
        for mode in order:
            if mode == "ready":
                config["privateDisplay"] = [
                    sys.executable,
                    "-I",
                    str(args.source / "gtk4/embedding/private_display.py"),
                    args.xvfb,
                ]
            else:
                config.pop("privateDisplay", None)
            start = time.monotonic()
            check_fixture(config, identity, bundle)
            timings[mode].append(round(1000 * (time.monotonic() - start)))
    # Each assertion uses only synthetic state created by this test.
    marker = root / "owner-only-marker"
    marker.write_text("disposable test value")
    os.environ["CENTAUR_FIXTURE_CREDENTIAL"] = "synthetic-only"
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        namespaces = {
            key: os.stat("/proc/self/ns/" + key).st_ino
            for key in ("pid", "net", "mnt", "ipc", "user")
        }
        checks = f"""
    import os, socket
    from pathlib import Path
    for name, parent in {namespaces!r}.items():
        assert os.stat('/proc/self/ns/' + name).st_ino != parent
    assert not Path({str(marker)!r}).exists()
    assert not Path({str(args.sentinel)!r}).exists()
    assert not Path('/run/user/{os.getuid()}/bus').exists()
    assert not any(k in os.environ for k in ('SSH_AUTH_SOCK','DBUS_SESSION_BUS_ADDRESS','CENTAUR_FIXTURE_CREDENTIAL'))
    assert not Path('/run/user/bus').exists()
    with socket.socket() as client:
        client.settimeout(.3)
        assert client.connect_ex(('127.0.0.1', {listener.getsockname()[1]})) != 0
    assert not os.access('/app/App.gtk.json', os.W_OK)
    assert not os.access('/nix/store', os.W_OK)
    assert len([p for p in Path('/proc').iterdir() if p.name.isdigit()]) < 12
    assert not Path('/home/app/previous-draft').exists()
    Path('/home/app/previous-draft').write_text('temporary')
"""
        editor["files"]["app.py"] = editor["files"]["app.py"].replace(
            "    editor =", checks + "\n    editor ="
        )
        bundle.write_text(json.dumps(editor))
        assert args.sentinel.is_file()
        for _ in range(32):
            check_fixture(config, identity, bundle)
        # Run the same canaries during presentation, through the actual capture worker.
        # The observer is outside the draft namespace and reports only its PNG.
        capture_config = dict(
            config, privateDisplay=[], runtime=args.capture_runtime, stopScope=True
        )
        before = hashlib.sha256(bundle.read_bytes()).hexdigest()
        with tempfile.TemporaryFile() as frame:
            check_fixture(capture_config, identity, bundle, worker_stdout=frame)
            byte_count = frame.tell()
            frame.seek(0)
            assert (
                frame.read(8) == b"\x89PNG\r\n\x1a\n" and 0 < byte_count <= 192 * 1024
            )
        assert before == hashlib.sha256(bundle.read_bytes()).hexdigest()

    with private_display(args.xvfb) as first, private_display(args.xvfb) as second:
        assert first["DISPLAY"] != second["DISPLAY"]
        for env, allowed in (
            (first, True),
            (second, True),
            (dict(first, XAUTHORITY=second["XAUTHORITY"]), False),
        ):
            access = subprocess.run(
                [args.xdotool, "getdisplaygeometry"],
                check=False,
                env=env,
                timeout=3,
                capture_output=True,
            )
            assert (access.returncode == 0) == allowed, (
                "Private display authentication mismatch"
            )
    editor["files"]["app.py"] = editor["files"]["app.py"].replace(
        "    editor =", "    import time\n    time.sleep(8)\n    editor ="
    )
    bundle.write_text(json.dumps(editor))
    cancellation = check_cancel(args, config, root, bundle, identity, check_fixture)
    with tempfile.TemporaryDirectory(dir=root) as separate:
        capture_cleanup = check_cancel(
            args, capture_config, Path(separate), bundle, identity, check_fixture
        )
    return {
        "captureContainment": {
            "encodedBytes": byte_count,
            "sourcePreserved": True,
            "cancellation": capture_cleanup,
        },
        "validationMs": timings,
        "consecutiveIsolatedChecks": 32,
        "separateAuthenticatedDisplays": True,
        "cancellation": cancellation,
        "containment": [
            "host-file",
            "unrelated-store-object",
            "read-only-source",
            "read-only-store",
            "session-bus",
            "credential-environment",
            "host-loopback",
            "process-namespace",
            "user-namespace",
            "mount-namespace",
            "ipc-namespace",
            "fresh-home",
        ],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for key in (
        "xvfb",
        "systemctl",
        "systemd",
        "runtime",
        "capture-runtime",
        "old-display",
        "xdotool",
    ):
        p.add_argument("--" + key, required=True)
    for key in ("source", "sentinel", "out"):
        p.add_argument("--" + key, type=Path, required=True)
    args = p.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        result = run(args, Path(directory))
        args.out.write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result), flush=True)
