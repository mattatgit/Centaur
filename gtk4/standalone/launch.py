#!@python@ -I
"""Trusted desktop entry point for installed native GTK applications."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ID = re.compile(r"org\.centaur\.App[0-9a-f]{32}")


def isolated(mode, identity, source, home, portals=(), release=None):
    testing = mode in ("validate", "inspect")
    args = ["@bwrap@", "--die-with-parent", "--new-session", "--unshare-all", "--cap-drop", "ALL",
            "--clearenv", "--ro-bind", "/nix/store", "/nix/store", "--proc", "/proc", "--dev", "/dev",
            "--size", "67108864", "--tmpfs", "/tmp", "--dir", "/run/user", "--chmod", "0700", "/run/user",
            "--ro-bind", str(source), "/app/App.gtk.json",
            *(["--size", "33554432", "--tmpfs", "/home/app"] if testing else ["--bind", str(home), "/home/app"]),
            "--chdir", "/home/app", "--setenv", "HOME", "/home/app", "--setenv", "XDG_RUNTIME_DIR", "/run/user",
            "--setenv", "LANG", "C.UTF-8", "--setenv", "GTK_A11Y", "none", "--setenv", "GSK_RENDERER", "cairo",
            "--setenv", "GSETTINGS_BACKEND", "keyfile"]
    display = os.environ.get("WAYLAND_DISPLAY", "")
    if not testing and re.fullmatch(r"wayland-[0-9]+", display):
        socket = Path(os.environ["XDG_RUNTIME_DIR"]) / display
        args += ["--ro-bind", str(socket), "/run/user/" + display, "--setenv", "WAYLAND_DISPLAY", display,
                 "--setenv", "GDK_BACKEND", "wayland"]
    elif testing:
        # Validation receives a fresh private display for this invocation.
        display = os.environ["DISPLAY"]
        if not re.fullmatch(r":[0-9]+", display):
            raise ValueError("Expected a private local Xvfb display")
        socket = "/tmp/.X11-unix/X" + display[1:]
        args += ["--ro-bind", socket, socket, "--ro-bind", os.environ["XAUTHORITY"], "/tmp/test-xauth",
                 "--setenv", "XAUTHORITY", "/tmp/test-xauth", "--setenv", "DISPLAY", display,
                 "--setenv", "GDK_BACKEND", "x11"]
    else:
        raise ValueError("A local Wayland display is required")
    if release:
        args += ["--setenv", "CENTAUR_APP_NAME", release['name'], "--setenv", "CENTAUR_APP_VERSION",
                 f"V{release['version']} {release['revision'][:7]}", "--setenv", "CENTAUR_APP_REVISION", release['revision']]
    args += [*portals, "--", "@worker@", mode, identity]
    # A caller cancelling validation kills the group, including bubblewrap's PID namespace.
    if not testing:
        args = ["/run/current-system/sw/bin/systemd-run", "--user", "--scope", "--collect", "--quiet",
                "-p", "MemoryMax=768M", "-p", "TasksMax=96", "-p", "CPUQuota=100%", *args]
        run = f"/run/user/{os.getuid()}"
        env = dict(os.environ, XDG_RUNTIME_DIR=run, DBUS_SESSION_BUS_ADDRESS="unix:path="+run+"/bus")
        return subprocess.call(args, close_fds=True, env=env)
    return subprocess.call(args, close_fds=True)


def main():
    os.umask(0o077)
    mode, identity = sys.argv[1:3]
    if not ID.fullmatch(identity):
        raise ValueError("Invalid desktop identity")
    if mode in ("validate", "inspect") and len(sys.argv) == 4:
        return isolated(mode, identity, Path(sys.argv[3]).resolve(strict=True), None)
    if not (mode == "open" and len(sys.argv) in (3,4) or mode in ("about","open-chooser") and len(sys.argv) == 3):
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
        slot = (install / generation).resolve(strict=True)
        # The active generation owns its ABI, including during interrupted updates.
        launcher = (slot / "runtime/bin/standalone-launch").resolve(strict=True)
        if slot.joinpath("runtime").resolve() != Path("@libexec@").parent:
            os.execv(launcher, [str(launcher), *sys.argv[1:]])
        source = slot / "App.gtk.json"
        home = data / "centaur-app-data" / identity
        home.mkdir(parents=True, exist_ok=True, mode=0o700)
        (home / "Documents").mkdir(exist_ok=True, mode=0o700)
        sys.path.insert(0, "@libexec@")
        from file_portal import document_access
        from gi.repository import GLib
        release = json.loads((slot / "offer.json").read_bytes())
        selected = Path(sys.argv[3]).absolute() if len(sys.argv) == 4 else None
        if selected is not None and selected.suffix.lower() not in ('.md','.markdown'):
            raise ValueError("Choose a Markdown document.")
        with contextlib.ExitStack() as stack:
            portals = ()
            if mode != 'about':
                try:
                    portals = stack.enter_context(document_access(identity, release['name'], selected))
                except (OSError, RuntimeError, GLib.Error):
                    if selected is not None:
                        raise ValueError("The desktop could not grant access to the selected file.")
            if 'MimeType=text/markdown;' in (slot/'application.desktop').read_text().splitlines():
                portals = [*portals, '--setenv', 'CENTAUR_HAS_DOCUMENTS', '1']
            return isolated(mode, identity, source, home, portals, release)


if __name__ == "__main__":
    raise SystemExit(main())
