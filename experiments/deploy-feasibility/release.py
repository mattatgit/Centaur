"""Phase A operations. The harness supplies trusted local paths and the authorised release offer."""
import base64
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import tempfile
import time
import uuid

ABI = "centaur-standalone-gtk4-1"
SYSTEMS = ["aarch64-linux", "x86_64-linux"]
MAX_PACKAGE = 2_000_000


def checked_bytes(path, limit):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Release input exceeds size limit")
    return data


def digest(data):
    return hashlib.sha256(data).hexdigest()


def identity(project):
    return "org.centaur.App" + uuid.UUID(project).hex


def package(project, sequence, revision, source, icon):
    """Called by the coordinator on bytes read from a named, accepted checkpoint."""
    if not re.fullmatch(r"[0-9a-f]{40}", revision) or type(sequence) is not int or sequence < 1:
        raise ValueError("Expected a revision and a positive release number")
    if len(source) > 256000 or len(icon) > 1024 * 1024:
        raise ValueError("Release input exceeds size limit")
    record = dict(format=1, applicationId=identity(project), version=sequence, revision=revision,
                  name="Inkpad", runtime=ABI, systems=SYSTEMS, sourceSHA256=digest(source), iconSHA256=digest(icon),
                  source=base64.b64encode(source).decode("ascii"), icon=base64.b64encode(icon).decode("ascii"))
    return json.dumps(record, sort_keys=True, separators=(",", ":")).encode("ascii")


def verify(offer, signature, publisher, expected):
    raw = checked_bytes(offer, MAX_PACKAGE)
    if digest(raw) != expected["digest"] or signature.stat().st_size > 8192:
        raise ValueError("Release differs from the authorised offer")
    subprocess.run(["/run/current-system/sw/bin/ssh-keygen", "-Y", "verify", "-f", str(publisher), "-I", expected["id"],
                    "-n", "centaur-app-release-v1", "-s", str(signature)], input=raw, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    record = json.loads(raw)
    if (type(record["format"]) is not int or record["format"] != 1 or record["applicationId"] != expected["id"] or
            not re.fullmatch(r"org\.centaur\.App[0-9a-f]{32}", record["applicationId"]) or
            not re.fullmatch(r"[0-9a-f]{40}", record["revision"]) or record["revision"] != expected["revision"] or
            type(record["version"]) is not int or record["version"] < 1 or record["version"] != expected["version"] or
            record["runtime"] != ABI or record["systems"] != SYSTEMS or platform.machine()+"-linux" not in SYSTEMS or
            record["name"] != "Inkpad"):
        raise ValueError("Incompatible release or unexpected identity, version or revision")
    source, icon = [base64.b64decode(record[k], validate=True) for k in ("source", "icon")]
    if (len(source) > 256000 or digest(source) != record["sourceSHA256"] or record["sourceSHA256"] != expected["sourceSHA256"] or digest(icon) != record["iconSHA256"]
            or digest(icon) != expected["placeholderSHA256"]):
        raise ValueError("Invalid release content")
    return record, source, icon


def validate(runtime, app_id, source, cancel=None):
    xvfb = shutil.which("xvfb-run")
    if not xvfb:
        raise RuntimeError("Private validation display unavailable")
    unit = "centaur-deploy-validation-" + uuid.uuid4().hex + ".scope"
    command = ["/run/current-system/sw/bin/systemd-run", "--user", "--scope", "--collect", "--quiet", "--unit", unit,
               "-p", "MemoryMax=768M", "-p", "TasksMax=96", "-p", "CPUQuota=100%", "-p", "RuntimeMaxSec=30s",
               xvfb, "-a", "-s", "-screen 0 800x600x24 -nolisten tcp", str(runtime / "bin/standalone-launch"),
               "validate", app_id, str(source)]
    with tempfile.TemporaryDirectory() as temporary:
        user_runtime = f"/run/user/{os.getuid()}"
        env = dict(HOME=temporary, TMPDIR=temporary, PATH="/run/current-system/sw/bin:/bin",
                   XDG_RUNTIME_DIR=user_runtime, DBUS_SESSION_BUS_ADDRESS="unix:path="+user_runtime+"/bus",
                   CENTAUR_PHASE_A_XVFB="1")
        with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, start_new_session=True, env=env) as child:
            try:
                deadline = time.monotonic() + 25
                while child.poll() is None:
                    if cancel is not None and cancel.is_set():
                        raise InterruptedError("Cancelled during validation")
                    if time.monotonic() >= deadline:
                        raise TimeoutError("Native validation timed out")
                    time.sleep(.05)
                if child.returncode:
                    categories = {21:"Python syntax", 22:"GTK markup", 23:"bundle contract", 24:"GTK stylesheet",
                                  25:"GTK builder", 26:"window construction"}
                    raise ValueError("Native validation failed: " + categories.get(child.returncode, "runtime or isolation"))
            finally:
                if child.poll() is None:
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(child.pid, signal.SIGKILL)
                    child.wait()
                    # Stop remaining members even if a worker created its own process group.
                    subprocess.run(["/run/current-system/sw/bin/systemctl", "--user", "stop", unit],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   env=env, timeout=8, check=False)


def atomic_write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        try:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
            os.replace(temp.name, path)
        finally:
            Path(temp.name).unlink(missing_ok=True)


def select(root, target):
    link = root / ".next"
    link.unlink(missing_ok=True)
    link.symlink_to(target)
    link.replace(root / "current")


def desktop_entry(root, app_id):
    executable = str(root / "current/runtime/bin/standalone-launch")
    if not re.fullmatch(r"[/a-zA-Z0-9_. +\-]+", executable):
        raise ValueError("Unsupported desktop installation path in the pilot")
    return (f'[Desktop Entry]\nType=Application\nName=Inkpad\n'
            f'Exec="{executable}" open {app_id}\nIcon={root}/current/icon.png\n'
            'Terminal=false\nCategories=Utility;TextEditor;\n').encode()


@contextlib.contextmanager
def locked(data, app_id):
    if not re.fullmatch(r"org\.centaur\.App[0-9a-f]{32}", app_id):
        raise ValueError("Invalid application identity")
    root = data / "centaur-apps" / app_id
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / "lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield root


def recover_activation(root, desktop):
    # Only the exclusive writer reaches here. A terminated worker may have left its private stage.
    for stage in root.glob(".stage-*"):
        if stage.is_symlink():
            stage.unlink()
        elif stage.is_dir():
            shutil.rmtree(stage)
    journal = root / "activating"
    if not journal.exists():
        return
    previous = journal.read_text()
    if previous:
        if not re.fullmatch(r"[0-9a-f]{64}", previous):
            raise ValueError("Invalid rollback generation")
        select(root, previous)
    else:
        (root / "current").unlink(missing_ok=True)
        desktop.unlink(missing_ok=True)
    journal.unlink()


def verify_installed(root, desktop, version_digest, source_digest):
    if (os.readlink(root / "current") != version_digest or
            digest(checked_bytes(root / "current/App.gtk.json", 256000)) != source_digest or
            not (root / "current/runtime/bin/standalone-launch").is_file() or not desktop.is_file()):
        raise ValueError("Activation verification failed")


def install(data, runtime, offer, signature, publisher, expected, cancel=None):
    record, source, icon = verify(offer, signature, publisher, expected)
    app_id = record["applicationId"]
    runtime = runtime.resolve(strict=True)
    if runtime.parent != Path("/nix/store") or not runtime.name.endswith("-"+ABI):
        raise ValueError("Expected the locally provisioned standalone runtime")
    with locked(data, app_id) as root:
        desktop = data / "applications" / (app_id + ".desktop")
        desktop.parent.mkdir(parents=True, exist_ok=True)
        recover_activation(root, desktop)
        contents = desktop_entry(root, app_id)
        slot = root / expected["digest"]
        current = root / "current"
        previous = os.readlink(current) if current.is_symlink() else None
        if previous == slot.name:
            verify_installed(root, desktop, slot.name, record["sourceSHA256"])
            return "already installed"
        if previous and int((current / "version").read_text()) >= record["version"]:
            raise ValueError("Stale or conflicting release")
        with tempfile.TemporaryDirectory(prefix=".stage-", dir=root) as temp:
            staged = Path(temp) / "release"
            staged.mkdir(mode=0o700)
            (staged / "App.gtk.json").write_bytes(source)
            (staged / "icon.png").write_bytes(icon)
            (staged / "version").write_text(str(record["version"]))
            (staged / "runtime").symlink_to(runtime)
            validate(runtime, app_id, staged / "App.gtk.json", cancel)
            if slot.exists():
                # An interrupted attempt, while under the same exclusive lock.
                shutil.rmtree(slot)
            staged.rename(slot)
        roots = root / "runtime-roots"
        roots.mkdir(exist_ok=True)
        pin = roots / runtime.name
        if not pin.exists():
            subprocess.run(["/run/current-system/sw/bin/nix-store", "--realise", str(runtime),
                            "--add-root", str(pin), "--indirect"], check=True, timeout=15, stdout=subprocess.DEVNULL)
        if cancel is not None and cancel.is_set():
            raise InterruptedError("Cancelled before activation")
        journal = root / "activating"
        atomic_write(journal, (previous or "").encode("ascii"))
        try:
            select(root, slot.name)
            atomic_write(desktop, contents)
            verify_installed(root, desktop, slot.name, record["sourceSHA256"])
            journal.unlink()
        except BaseException:
            recover_activation(root, desktop)
            raise
        return "installed"


def uninstall(data, app_id):
    with locked(data, app_id) as root:
        desktop = data / "applications" / (app_id+".desktop")
        recover_activation(root, desktop)
        desktop.unlink(missing_ok=True)
        (root / "current").unlink(missing_ok=True)
        for slot in root.iterdir():
            if re.fullmatch(r"[0-9a-f]{64}", slot.name) or slot.name == "runtime-roots":
                shutil.rmtree(slot)
