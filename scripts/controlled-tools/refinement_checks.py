"""Measure validation without a provider and probe containment with synthetic sentinels."""

import argparse
import json
import os
import socket
import sys
import tempfile
import time
from pathlib import Path


def run(args, root):
    sys.path.insert(0, str(args.source / "gtk4/embedding"))
    from deploy_install import validate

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
            validate(config, identity, bundle)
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
        validate(config, identity, bundle)
        validate(config, identity, bundle)
    return {
        "validationMs": timings,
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
    for key in ("xvfb", "systemctl", "systemd", "runtime", "old-display"):
        p.add_argument("--" + key, required=True)
    for key in ("source", "sentinel", "out"):
        p.add_argument("--" + key, type=Path, required=True)
    args = p.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        result = run(args, Path(directory))
        args.out.write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result), flush=True)
