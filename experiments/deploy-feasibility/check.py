"""Native desktop acceptance on each disposable NixOS guest. Uses the real Inkpad keyboard shortcuts."""
import fcntl
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import threading
from unittest import mock

import capture
import release


def until(check, description, limit=20):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(.12)
    raise RuntimeError("Timed out waiting for " + description)


def run(work):
    profile = Path(tempfile.mkdtemp(prefix="user-", dir=work))
    os.environ.update(HOME=str(profile), XDG_DATA_HOME=str(profile / "data"), XDG_CONFIG_HOME=str(profile / "config"))
    runtime = (work / "runtime").resolve(strict=True)
    offers = json.loads((work / "offers.json").read_bytes())
    app_id = offers["1"]["id"]
    data = Path(os.environ["XDG_DATA_HOME"])
    base = data / "centaur-apps" / app_id
    desktop = data / "applications" / (app_id + ".desktop")
    apphome = data / "centaur-app-data" / app_id
    doc = apphome / "Documents" / "Phase-A.md"
    prefs = apphome / ".config/phase-a-preferences"
    state = apphome / ".local/state/phase-a-marker"
    test_text = "Phase A saved this document in standalone Inkpad."
    launcher = Path(shutil.which("gtk4-launch") or "missing-gtk4-launch")
    xdotool = shutil.which("xdotool")
    xclip = shutil.which("xclip")
    if not launcher.is_file() or not xdotool or not xclip:
        raise RuntimeError("The native test needs gtk4-launch, xdotool and xclip")
    result = {"system":platform.machine(), "runtime":str(runtime), "checks":[]}

    def passed(name):
        result["checks"].append(name)
        print("PASS", name, flush=True)

    def install(n):
        args = [data, runtime, work / f"offers/v{n}.release", work / f"offers/v{n}.release.sig",
                work / "publisher", offers[str(n)]]
        return release.install(*args)

    def x(*args):
        return subprocess.run([xdotool, *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=5)

    def win(title):
        out = x("search", "--onlyvisible", "--name", title)
        return out.stdout.splitlines()[-1] if out.returncode == 0 and out.stdout.strip() else None

    def key(*args):
        x("key", "--clearmodifiers", *args).check_returncode()

    def launch(width):
        with (profile / "desktop.log").open("ab") as log:
            subprocess.run([launcher, app_id], check=True, stdout=log, stderr=log, timeout=10)
        wid = until(lambda: win("Untitled.*Inkpad"), "Inkpad desktop window")
        geometry = x("getwindowgeometry", "--shell", wid).stdout
        assert f"WIDTH={width}\n" in geometry and "HEIGHT=842\n" in geometry, geometry
        x("windowfocus", wid).check_returncode()
        return wid

    def close():
        main = until(lambda: win(".* — Inkpad$"), "active editor")
        x("windowfocus", main).check_returncode()
        key("ctrl+w")
        until(lambda: not win("Inkpad"), "Inkpad to close")
        def released():
            try:
                with (base / "lock").open("rb") as f:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
            except BlockingIOError:
                return False
        until(released, "running application lock to release")

    def file_dialog(action, title):
        key(action)
        dialog = until(lambda: win(title), title + " dialog")
        x("windowfocus", dialog).check_returncode()
        key("ctrl+l")
        time.sleep(.3)
        key("ctrl+a")
        subprocess.run([xclip, "-selection", "clipboard", "-in"], input=b"/home/app/Documents/Phase-A.md",
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=5)
        key("ctrl+v")
        time.sleep(.4)
        key("Return")
        if title == "Open Markdown":
            # GTK completes the typed filename before activating Open on some backends.
            time.sleep(1)
            if win(title) == dialog:
                geometry = dict(row.split("=", 1) for row in x("getwindowgeometry", "--shell", dialog).stdout.splitlines())
                x("mousemove", "--window", dialog, str(int(geometry["WIDTH"])-40), str(int(geometry["HEIGHT"])-22),
                  "click", "1").check_returncode()
        try:
            until(lambda: not win(title), "file selected", 12)
        except RuntimeError:
            capture.save(work / "file-dialog.png")
            raise

    def rejects(call, error):
        try:
            call()
        except error:
            return
        raise AssertionError("Expected " + error.__name__)

    assert not desktop.exists()
    passed("offer received without installation")
    assert install(1) == "installed" and install(1) == "already installed"
    installed_source = base / "current/App.gtk.json"
    assert release.digest(installed_source.read_bytes()) == offers["1"]["sourceSHA256"]
    assert release.digest((base / "current/icon.png").read_bytes()) == offers["1"]["placeholderSHA256"]
    passed("verified signed release, packaged icon and idempotent install")
    launch(600)
    passed("GNOME desktop ID launched native 600 by 842 Inkpad")
    rejects(lambda: install(2), BlockingIOError)
    rejects(lambda: release.uninstall(data, app_id), BlockingIOError)
    passed("running app protected from update and uninstall")
    x("type", test_text).check_returncode()
    file_dialog("ctrl+s", "Save Markdown")
    until(lambda: doc.is_file() and test_text in doc.read_text(), "Inkpad saved document")
    prefs.parent.mkdir(parents=True, exist_ok=True)
    state.parent.mkdir(parents=True, exist_ok=True)
    prefs.write_text("persistent preference marker")
    state.write_text("persistent state marker")
    close()
    passed("typed and saved a Markdown document using Inkpad")
    bad = work / "offers/v2.release"
    changed = profile / "damaged.release"
    raw = bad.read_bytes()
    changed.write_bytes(raw[:-1])
    rejects(lambda: release.verify(changed, work / "offers/v2.release.sig", work / "publisher", offers["2"]), ValueError)
    rejects(lambda: release.verify(bad, work / "offers/v1.release.sig", work / "publisher", offers["2"]), subprocess.CalledProcessError)
    with mock.patch.object(platform, "machine", return_value="unsupported"):
        rejects(lambda: install(2), ValueError)
    passed("damaged content, mismatched signature and incompatible target rejected")
    invalid = profile / "invalid.json"
    invalid.write_text('{"format":"unsupported"}')
    rejects(lambda: release.validate(runtime, app_id, invalid), ValueError)
    sentinel = profile / "outside-validator"
    sentinel.touch()
    probe = json.loads(installed_source.read_bytes())
    probe["files"]["app.py"] = ("import os, socket\nfrom gi.repository import Gtk\n"
        "def create_window(builder):\n"
        f"    assert not os.path.exists({str(sentinel)!r})\n"
        "    assert 'CENTAUR_TEST_SENTINEL' not in os.environ\n"
        "    assert all(name == 'lo' for _, name in socket.if_nameindex())\n"
        "    return builder.get_object('window')\n")
    scratch = profile / "probe.json"
    scratch.write_text(json.dumps(probe))
    with mock.patch.dict(os.environ, {"CENTAUR_TEST_SENTINEL":"test-only"}):
        release.validate(runtime, app_id, scratch)
    probe["files"]["app.py"] = probe["files"]["app.py"].replace("    return builder", "    import time; time.sleep(15)\n    return builder")
    scratch.write_text(json.dumps(probe))
    stopped = threading.Event()
    timer = threading.Timer(2, stopped.set)
    timer.start()
    try:
        rejects(lambda: release.validate(runtime, app_id, scratch, stopped), InterruptedError)
    finally:
        timer.cancel()
    abandoned = base / ".stage-interrupted-test"
    abandoned.mkdir()
    (abandoned / "incomplete").touch()
    assert install(1) == "already installed" and not abandoned.exists()
    passed("private validation filesystem, network, environment, active cancellation and abandoned-stage cleanup")
    assert release.digest(installed_source.read_bytes()) == offers["1"]["sourceSHA256"]
    cancel = threading.Event()
    cancel.set()
    rejects(lambda: release.install(data, runtime, bad, work / "offers/v2.release.sig", work / "publisher",
                                   offers["2"], cancel), InterruptedError)
    assert not list(base.glob(".stage-*")) and os.readlink(base / "current") == offers["1"]["digest"]
    passed("cancelled preparation cleared staging and retained the active release")
    with mock.patch.object(release, "verify_installed", side_effect=ValueError("injected post-activation fault")):
        rejects(lambda: install(2), ValueError)
    assert os.readlink(base / "current") == offers["1"]["digest"]
    launch(600)
    close()
    passed("failed validation and injected activation failure retained a launchable release 1")
    child_pid = os.fork()
    if child_pid == 0:
        with mock.patch.object(release, "verify_installed", side_effect=lambda *args: os._exit(17)):
            install(2)
        os._exit(1)
    assert os.waitpid(child_pid, 0)[1] == (17 << 8)
    assert (base / "activating").read_text() == offers["1"]["digest"]
    launch(600)
    close()
    passed("interrupted activation reopened the last verified Inkpad before any broker recovery")
    assert install(2) == "installed" and install(2) == "already installed"
    assert not (base / "activating").exists()
    assert (base / "runtime-roots" / runtime.name).resolve(strict=True) == runtime
    launch(620)
    file_dialog("ctrl+o", "Open Markdown")
    wid = until(lambda: win("Phase-A.md.*Inkpad"), "existing document reopened")
    x("windowfocus", wid).check_returncode()
    key("ctrl+End")
    x("type", " After updating.").check_returncode()
    key("ctrl+s")
    until(lambda: doc.read_text() == test_text + " After updating.", "updated Inkpad saved the same document")
    time.sleep(.35)
    capture.save(work / "standalone.png", wid)
    close()
    assert prefs.read_text() == "persistent preference marker" and state.read_text() == "persistent state marker"
    passed("release 2 launched at 620 by 842 and edited release 1 document with preferences and state retained")
    release.uninstall(data, app_id)
    assert not desktop.exists() and not installed_source.exists() and not (base/offers["2"]["digest"]).exists()
    p = subprocess.run([launcher, app_id], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    assert p.returncode != 0
    assert doc.read_text() == test_text + " After updating."
    assert install(2) == "installed"
    launch(620)
    close()
    assert prefs.exists() and state.exists()
    passed("uninstall removed desktop entry and payloads; reinstall restored application with data")
    result.update(releases={n:{k:v[k] for k in ("revision","digest","sourceSHA256")} for n,v in offers.items()},
                  dataPreserved=True, nativeLauncher=launcher.name)
    (work / "result.json").write_text(json.dumps(result, indent=2)+"\n")


if __name__ == "__main__":
    run(Path(sys.argv[1]))
