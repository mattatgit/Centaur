"""Read-only inventory of the preserved Phase 3B.1 Framework profile. No launch or stop."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import stat
import struct
import tempfile
import time

PROFILE = (Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
           / "centaur-acceptance/live-draft-canvas").resolve()
# Exact x86_64-linux outputs from nix eval of each immutable GitHub flake.
BUILDS = {
    "qn9z7v4iwjs4v1mx6qrhxml9d0vdcpdk": "7e9fcae",
    "xxv8bsyiqy9bhssm7jvhdds17cjnnl7l": "7e9fcae",
    "psjbpn8yy33grql6kr5rx154hp4r03lx": "d0e2c29",
    "nrzk4bganikkcza62kh3bp925ky36cik": "d0e2c29",
}
COMPONENTS = {"centaur-gtk4": "frontend", "centaur-gtk4-bridge": "bridge", "centaur-host": "host"}


def utc(stamp):
    return datetime.datetime.fromtimestamp(stamp, datetime.timezone.utc).isoformat(timespec="seconds")


def identify(path):
    parts = Path(path).parts
    return BUILDS.get(parts[3].split("-")[0], "unmapped package") if parts[:3] == ("/", "nix", "store") else "outside store"


def flags(proc):
    names = {b"CENTAUR_LIVE_DRAFT_CANVAS", b"CENTAUR_AGENT_TOOLS", b"CENTAUR_AGENT_DRAFT_CHECKER"}
    try:
        env = {}
        for item in (proc / "environ").read_bytes().split(b"\0"):
            key, _, value = item.partition(b"=")
            if key in names:
                env[key] = os.fsdecode(value)
    except OSError:
        return {"readable": False}
    mode = env.get(b"CENTAUR_AGENT_TOOLS", "")
    checker = env.get(b"CENTAUR_AGENT_DRAFT_CHECKER", "")
    return dict(liveCanvas=env.get(b"CENTAUR_LIVE_DRAFT_CANVAS") == "1",
                toolMode=mode if mode in ("", "draft", "hybrid", "iterative", "read-only") else "other",
                checker=checker if checker.startswith("/nix/store/") else ("outside store" if checker else "unset"),
                checkerExecutable=bool(checker and os.path.isfile(checker) and os.access(checker, os.X_OK)))


def processes():
    boot = int(next(s.split()[1] for s in Path("/proc/stat").read_text().splitlines() if s.startswith("btime ")))
    rows = []
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            args = [os.fsdecode(a) for a in (proc / "cmdline").read_bytes().split(b"\0") if a]
            if "--data-dir" not in args:
                continue
            index = args.index("--data-dir")
            if Path(args[index + 1]).resolve() != PROFILE:
                continue
            exe = os.readlink(proc / "exe")
            entry = next((p for p in [exe, *args[:index]] if Path(p).is_absolute() and
                          Path(p).name.lstrip(".").removesuffix("-wrapped") in COMPONENTS), None)
            if not entry:
                continue
            role = COMPONENTS[Path(entry).name.lstrip(".").removesuffix("-wrapped")]
            fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
            row = dict(role=role, pid=int(proc.name), exe=exe, entry=entry, build=identify(entry),
                       startedUTC=utc(boot + int(fields[19]) / os.sysconf("SC_CLK_TCK")), profile=str(PROFILE))
            if role == "host":
                row["flags"] = flags(proc)
            rows.append(row)
        except (OSError, IndexError, ValueError):
            continue
    return rows


def host_runtime(pid):
    # Existing Host sends its snapshot on connection. Send no commands, start
    # no Host, and return only the allowlisted runtime fields of its response.
    name = "centaur-" + hashlib.sha256(os.fsencode(PROFILE)).hexdigest()[:24]
    # Qt can bind a temporary socket then rename it to the public name. Linux
    # continues to show the original bind pathname in /proc/net/unix.
    directories = [Path("/tmp"), Path(tempfile.gettempdir())]
    try:
        for pair in (Path("/proc") / str(pid) / "environ").read_bytes().split(b"\0"):
            key, _, value = pair.partition(b"=")
            if key == b"TMPDIR" and value.startswith(b"/"):
                directories.append(Path(os.fsdecode(value)))
    except OSError:
        pass
    candidates = [str(directory / name) for directory in directories]
    try:
        candidates.extend(l.split()[-1] for l in Path("/proc/net/unix").read_text().splitlines()
                          if l.split() and Path(l.split()[-1]).name == name)
    except OSError:
        pass
    for candidate in dict.fromkeys(candidates):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
                peer.settimeout(2)
                peer.connect("\0" + candidate[1:] if candidate.startswith("@") else candidate)
                remote_pid, uid, _ = struct.unpack("3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                if (remote_pid, uid) != (pid, os.getuid()):
                    continue
                data = bytearray()
                deadline = time.monotonic() + 4
                while len(data) < 8 * 1024 * 1024 and time.monotonic() < deadline:
                    chunk = peer.recv(65536)
                    if not chunk:
                        break
                    data.extend(chunk)
                    if b"\n" in chunk:
                        document = json.loads(data.partition(b"\n")[0])
                        runtime = document.get("localAgentRuntime") or {}
                        if document.get("type") == "snapshot" and isinstance(runtime, dict):
                            return {k:runtime.get(k) for k in ("status", "source", "version", "executable")}
                        break
        except (OSError, ValueError):
            continue
    return "Host discovery unavailable"


def report():
    rows = processes()
    for row in rows:
        if row["role"] == "host":
            row["omp"] = host_runtime(row["pid"])
    journal = PROFILE / "diagnostics/creations"
    journal_info = dict(path=str(journal), exists=journal.is_dir())
    if journal.is_dir():
        journal_info.update(mode=oct(stat.S_IMODE(journal.stat().st_mode)), owner=journal.stat().st_uid,
                            writable=os.access(journal, os.W_OK | os.X_OK), journalCount=sum(1 for _ in journal.glob("*.jsonl")))
    apps = []
    for path in sorted((PROFILE / "projects").glob("*/App.gtk.json")):
        if path.is_symlink() or not path.resolve().is_relative_to(PROFILE / "projects") or path.stat().st_size > 4*1024*1024:
            continue
        try:
            app = json.loads(path.read_bytes())
            files = app["files"]
            design = app.get("designSystem", "")
            apps.append(dict(project=path.parent.name if re.fullmatch(r"[0-9a-f-]{36}", path.parent.name) else "other",
                             modifiedUTC=utc(path.stat().st_mtime),
                             designSystem=design if isinstance(design,str) and re.fullmatch(r"[\w.-]{1,80}",design) else "unknown",
                             framePython="# Centaur window scaffold v1" in files.get("app.py",""),
                             frameCSS="/* Centaur window scaffold v1 */" in files.get("style.css","")))
        except (OSError, ValueError, TypeError, KeyError):
            apps.append({"source": "unreadable"})
    return dict(observedUTC=utc(time.time()), profile=str(PROFILE), processes=rows, timingDirectory=journal_info, apps=apps)


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
