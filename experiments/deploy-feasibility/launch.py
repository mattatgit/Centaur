#!@python@ -I
"""Trusted desktop entry point for the Phase A release format."""
import fcntl
import os
from pathlib import Path
import re
import subprocess
import sys

ID = re.compile(r"org\.centaur\.App[0-9a-f]{32}")


def isolated(mode, identity, source, home):
    args = ["@bwrap@", "--die-with-parent", "--new-session", "--unshare-all", "--cap-drop", "ALL",
            "--clearenv", "--ro-bind", "/nix/store", "/nix/store", "--proc", "/proc", "--dev", "/dev",
            "--size", "67108864", "--tmpfs", "/tmp", "--dir", "/run/user", "--chmod", "0700", "/run/user",
            "--ro-bind", str(source), "/app/App.gtk.json",
            *(["--size", "33554432", "--tmpfs", "/home/app"] if mode == "validate" else ["--bind", str(home), "/home/app"]),
            "--chdir", "/home/app", "--setenv", "HOME", "/home/app", "--setenv", "XDG_RUNTIME_DIR", "/run/user",
            "--setenv", "LANG", "C.UTF-8", "--setenv", "GTK_A11Y", "none", "--setenv", "GSK_RENDERER", "cairo",
            "--setenv", "GSETTINGS_BACKEND", "keyfile"]
    display = os.environ.get("WAYLAND_DISPLAY", "")
    if re.fullmatch(r"wayland-[0-9]+", display):
        socket = Path(os.environ["XDG_RUNTIME_DIR"]) / display
        args += ["--ro-bind", str(socket), "/run/user/" + display, "--setenv", "WAYLAND_DISPLAY", display,
                 "--setenv", "GDK_BACKEND", "wayland"]
    elif os.environ.get("CENTAUR_PHASE_A_XVFB") == "1":
        # Engineering only. The caller owns an isolated display with no other user apps.
        display = os.environ["DISPLAY"]
        if not re.fullmatch(r":[0-9]+", display):
            raise ValueError("Expected a private local Xvfb display")
        socket = "/tmp/.X11-unix/X" + display[1:]
        args += ["--ro-bind", socket, socket, "--ro-bind", os.environ["XAUTHORITY"], "/tmp/test-xauth",
                 "--setenv", "XAUTHORITY", "/tmp/test-xauth", "--setenv", "DISPLAY", display,
                 "--setenv", "GDK_BACKEND", "x11"]
    else:
        raise ValueError("A local Wayland display is required")
    args += ["--", "@worker@", mode, identity]
    # A caller cancelling validation kills the group, including bubblewrap's PID namespace.
    return subprocess.call(args, close_fds=True)


def main():
    os.umask(0o077)
    mode, identity = sys.argv[1:3]
    if not ID.fullmatch(identity):
        raise ValueError("Invalid desktop identity")
    if mode == "validate" and len(sys.argv) == 4:
        return isolated(mode, identity, Path(sys.argv[3]).resolve(strict=True), None)
    if mode != "open" or len(sys.argv) != 3:
        raise ValueError("Unknown operation")
    data = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    install = data / "centaur-apps" / identity
    with (install / "lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        generation = "current"
        journal = install / "activating"
        if journal.exists():
            # Broker exited after switching the symlink but before confirming activation.
            generation = journal.read_text()
            if not re.fullmatch(r"[0-9a-f]{64}", generation):
                raise ValueError("First installation has not completed")
        source = (install / generation / "App.gtk.json").resolve(strict=True)
        home = data / "centaur-app-data" / identity
        home.mkdir(parents=True, exist_ok=True, mode=0o700)
        (home / "Documents").mkdir(exist_ok=True, mode=0o700)
        return isolated(mode, identity, source, home)


if __name__ == "__main__":
    raise SystemExit(main())
