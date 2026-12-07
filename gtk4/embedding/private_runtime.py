"""Entry point for an immutable checker and its reviewed runtime dependencies."""

import os
import re
import sys
from pathlib import Path


def run(bwrap, worker, manifest, arguments):
    if (
        len(arguments) != 3
        or arguments[0] != "validate"
        or not re.fullmatch(r"org\.centaur\.App[0-9a-f]{32}", arguments[1])
    ):
        raise ValueError("Invalid private check request")
    source = Path(arguments[2]).resolve(strict=True)
    if not source.is_file() or source.stat().st_size > 256000:
        raise ValueError("Invalid GTK bundle")
    display = os.environ["DISPLAY"]
    if not re.fullmatch(r":[0-9]{1,6}", display):
        raise ValueError("A private local display is required")
    socket = "/tmp/.X11-unix/X" + display[1:]
    mounts = []
    for path in Path(manifest).read_text().splitlines():
        if Path(path).parent != Path("/nix/store"):
            raise ValueError("Invalid runtime closure")
        mounts.extend(("--ro-bind", path, path))
    args = [
        bwrap,
        "--die-with-parent",
        "--new-session",
        "--unshare-all",
        "--cap-drop",
        "ALL",
        "--clearenv",
        "--size",
        "4194304",
        "--tmpfs",
        "/nix/store",
        *mounts,
        "--remount-ro",
        "/nix/store",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--size",
        "67108864",
        "--tmpfs",
        "/tmp",
        "--dir",
        "/run/user",
        "--chmod",
        "0700",
        "/run/user",
        "--size",
        "33554432",
        "--tmpfs",
        "/home/app",
        "--chdir",
        "/home/app",
        "--ro-bind",
        str(source),
        "/app/App.gtk.json",
        "--ro-bind",
        socket,
        socket,
        "--ro-bind",
        os.environ["XAUTHORITY"],
        "/tmp/test-xauth",
    ]
    environment = {
        "HOME": "/home/app",
        "XDG_RUNTIME_DIR": "/run/user",
        "LANG": "C.UTF-8",
        "GTK_A11Y": "none",
        "GSK_RENDERER": "cairo",
        "GSETTINGS_BACKEND": "keyfile",
        "XAUTHORITY": "/tmp/test-xauth",
        "DISPLAY": display,
        "GDK_BACKEND": "x11",
    }
    for key, value in environment.items():
        args.extend(("--setenv", key, value))
    os.execv(bwrap, [*args, "--", worker, *arguments[:2]])


if __name__ == "__main__":
    run(*sys.argv[1:4], sys.argv[4:])
