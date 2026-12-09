"""Open the exact accepted synthetic release in a private GNOME session."""

import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import threading
import re
from collections import deque

runtime, source, evidence = map(Path, sys.argv[1:])
runtime = runtime.resolve(strict=True)
helpers = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "check-gtk4-gnome-launcher.py")
)
evaluate, wait = helpers["shell_eval"], helpers["wait"]
identity = "org.centaur.App" + "1" * 32
actors = (
    "global.get_window_actors().filter(a => "
    f"a.meta_window.get_wm_class() === '{identity}' || "
    f"a.meta_window.get_gtk_application_id() === '{identity}')"
)
actor = actors + ".find(a => a.meta_window.get_frame_rect().width > 0)"
bundle = json.loads(source.read_bytes())
assert bundle["designSystem"] == "centaur-window-v1"
digest = hashlib.sha256(source.read_bytes()).hexdigest()
evidence.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    socket_dir = root / "session"
    socket_dir.mkdir(mode=0o700)
    app = root / "data/centaur-apps" / identity
    app.mkdir(parents=True)

    def stage(source_bytes, version):
        release = hashlib.sha256(source_bytes).hexdigest()
        slot = app / release
        slot.mkdir()
        (slot / "App.gtk.json").write_bytes(source_bytes)
        (slot / "offer.json").write_text(
            json.dumps(dict(name="Field notes", version=version, revision=release))
        )
        (slot / "application.desktop").write_text("[Desktop Entry]\nName=Field notes\n")
        (slot / "runtime").symlink_to(runtime)
        link = app / "activating-test"
        link.symlink_to(slot)
        link.replace(app / "current")

    stage(source.read_bytes(), 1)
    (app / "lock").touch()
    env = dict(
        os.environ,
        HOME=tmp,
        XDG_DATA_HOME=str(root / "data"),
        XDG_RUNTIME_DIR=str(socket_dir),
        GSETTINGS_BACKEND="memory",
        GTK_A11Y="none",
        GSK_RENDERER="cairo",
        LIBGL_ALWAYS_SOFTWARE="1",
        XDG_SESSION_TYPE="wayland",
    )
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    with (evidence / "compositor.log").open("w") as log:
        shell = subprocess.Popen(
            [
                "gnome-shell",
                "--headless",
                "--wayland",
                "--no-x11",
                "--unsafe-mode",
                "--wayland-display=wayland-4",
                "--virtual-monitor=1000x800",
            ],
            env=dict(env, WAYLAND_DEBUG="server"),
            stdout=log,
            stderr=subprocess.PIPE,
            text=True,
        )
        # Keep only seat and pointer protocol events from this synthetic desktop.
        # This lets a pointer test distinguish a device moving in Shell from
        # GTK actually receiving events on its Wayland surface.
        events = deque(maxlen=64)

        def read_shell():
            for row in shell.stderr:
                if row.lstrip().startswith("["):
                    match = re.search(
                        r"\b(wl_seat|wl_pointer)[@#]\d+\.(capabilities|get_pointer|enter|leave|motion|button)\(([^)]*)",
                        row,
                    )
                    if match:
                        events.append((match[2], match[3]))
                else:
                    log.write(row)

        reader = threading.Thread(target=read_shell, daemon=True)
        reader.start()
        client = None
        try:
            wait(lambda: evaluate("global.stage.width") == 1000, "GNOME did not start")
            wait(
                lambda: evaluate("!Main.layoutManager._startingUp"),
                "GNOME is still starting",
            )
            evaluate("Main.overview.hide(); true")
            evaluate(
                "new Gio.Settings({schema_id:'org.gnome.desktop.interface'})"
                ".set_boolean('enable-animations',false)"
            )
            evaluate(
                "global.centaurSeat=imports.gi.Clutter.get_default_backend().get_default_seat(); "
                "global.centaurTestPointer=global.centaurSeat.create_virtual_device("
                "imports.gi.Clutter.InputDeviceType.POINTER_DEVICE); "
                "global.centaurTestKeyboard=global.centaurSeat.create_virtual_device("
                "imports.gi.Clutter.InputDeviceType.KEYBOARD_DEVICE); true"
            )
            evaluate("global.centaurTestPointer.notify_absolute_motion(0,30,60); true")
            wait(
                lambda: evaluate("global.get_pointer().slice(0,2)") == [30, 60],
                "Pointer unavailable",
            )
            client = subprocess.Popen(
                [runtime / "bin/standalone-launch", "open", identity],
                env=dict(env, WAYLAND_DISPLAY="wayland-4"),
            )

            def geometry():
                if client.poll() is not None:
                    raise AssertionError(
                        f"Standalone launcher exited with {client.returncode}"
                    )
                bounds = evaluate(
                    f"(() => {{let a={actor}; if (!a) return null; "
                    "let w=a.meta_window; "
                    "let r=w.get_frame_rect(); return [r.x,r.y,r.width,r.height]})()"
                )
                return bounds if bounds and min(bounds[2:]) > 0 else None

            def capture_mapped(filename):
                x, y, width, height = wait(geometry, "Standalone window unavailable")
                evaluate(f"Main.activateWindow({actor}.meta_window); true")
                wait(
                    lambda: evaluate("!Main.overview.visible"),
                    "Desktop overview remained open",
                )
                assert [width, height] == [bundle["width"], bundle["height"]], (
                    width,
                    height,
                )
                # Keep the compositor's entire shadow inside the private monitor.
                target = [(1000 - width) // 2, (800 - height) // 2]
                evaluate(
                    f"{actor}.meta_window.move_frame(false,{target[0]},{target[1]})"
                )
                wait(
                    lambda: (geometry() or [])[:2] == target,
                    "Window did not reach the review position",
                )
                x, y = target
                screenshot = (evidence / filename).resolve()
                subprocess.run(
                    [
                        "gdbus",
                        "call",
                        "--session",
                        "--dest",
                        "org.gnome.Shell.Screenshot",
                        "--object-path",
                        "/org/gnome/Shell/Screenshot",
                        "--method",
                        "org.gnome.Shell.Screenshot.ScreenshotArea",
                        "--",
                        str(x - 20),
                        str(y - 20),
                        str(width + 40),
                        str(height + 40),
                        "false",
                        str(screenshot),
                    ],
                    check=True,
                    timeout=10,
                )
                assert screenshot.read_bytes()[:8] == bytes.fromhex("89504e470d0a1a0a")
                return x, y, width, height

            x, y, width, height = capture_mapped("standalone.png")
            evaluate(
                "global.centaurTestPointer.notify_absolute_motion(imports.gi.GLib.get_monotonic_time(),"
                f"{x + width - 18},{y + 18}); true"
            )
            hotspot = [x + width - 18, y + 18]

            def pointer_position():
                return evaluate("global.get_pointer().slice(0,2)")

            wait(
                lambda: pointer_position() == hotspot,
                "Pointer has not reached the window",
                4,
            )
            wait(
                lambda: any(name == "enter" for name, _ in list(events)),
                "Private client has not received pointer focus",
                4,
            )
            for state in ("PRESSED", "RELEASED"):
                evaluate(
                    "global.centaurTestPointer.notify_button(imports.gi.GLib.get_monotonic_time(),"
                    "1,imports.gi.Clutter.ButtonState." + state + "); true"
                )
            assert client.wait(timeout=4) == 0
            wait(
                lambda: not evaluate(f"Boolean({actor})"),
                "Closed window remained visible",
            )
            # Instrument a separate fixture generation after capturing the original.
            scripts = Path(__file__).resolve().parent
            bundle["files"]["app.py"] += (
                "\n_test_standalone_close = True\n"
                + (scripts / "painted_fonts.py").read_text()
                + "\n"
                + (scripts / "window_probe.py").read_text()
            )
            stage(json.dumps(bundle).encode(), 2)
            output = subprocess.check_output(
                [runtime / "bin/standalone-launch", "open", identity],
                env=dict(env, WAYLAND_DISPLAY="wayland-4"),
                timeout=20,
            )
            native = json.loads(output)
            assert native["closeRequest"]
            assert native["size"] == [width, height] and native["contentClear"]
            assert (
                native["top"] == native["right"] == 6
                and native["closeRole"] == "button"
            )
            assert "Wayland" in native["display"]
            variants = runpy.run_path(str(scripts / "surface_fixture.py"))
            variant_digests = {}
            for index, case in enumerate(variants["CASES"], start=3):
                variant = variants["reading_surface"](
                    json.loads(source.read_bytes()), case
                )
                encoded = json.dumps(
                    variant, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                ).encode()
                variant_digests[case] = hashlib.sha256(encoded).hexdigest()
                stage(encoded, index)
                client = subprocess.Popen(
                    [runtime / "bin/standalone-launch", "open", identity],
                    env=dict(env, WAYLAND_DISPLAY="wayland-4"),
                )
                capture_mapped("surface-" + case + ".png")
                evaluate(f"{actor}.meta_window.delete(global.get_current_time())")
                assert client.wait(timeout=8) == 0
                wait(
                    lambda: not evaluate(f"Boolean({actor})"),
                    "Test variant did not close",
                )
            (evidence / "result.json").write_text(
                json.dumps(
                    dict(
                        sourceSha256=digest,
                        surfaceVariants=variant_digests,
                        standaloneProbe=native,
                        logicalWindow=[width, height],
                        closeButton="GTK activation and normal process exit",
                        desktopClose="pointer",
                        compositor="GNOME Wayland",
                    ),
                    indent=2,
                )
            )
        except Exception:
            # Only the disposable compositor and the synthetic local fixture run here.
            state = evaluate("""({
                overview: Main.overview.visible,
                pointer: global.get_pointer(),
                windows: global.get_window_actors().map(a => {
                    let w=a.meta_window, r=w.get_frame_rect();
                    return [w.get_wm_class(), w.get_gtk_application_id(), w.get_title(),
                            a.is_mapped(), w.get_window_type(), r.x, r.y, r.width, r.height];
                })
            })""")
            print("Private desktop at failure:", state, list(events), flush=True)
            subprocess.run(
                [
                    "gdbus",
                    "call",
                    "--session",
                    "--dest",
                    "org.gnome.Shell.Screenshot",
                    "--object-path",
                    "/org/gnome/Shell/Screenshot",
                    "--method",
                    "org.gnome.Shell.Screenshot.Screenshot",
                    "false",
                    "false",
                    str((evidence / "desktop-at-failure.png").resolve()),
                ],
                timeout=8,
                check=False,
            )
            raise
        finally:
            if client and client.poll() is None:
                client.terminate()
                client.wait(timeout=4)
            shell.terminate()
            shell.wait(timeout=10)
            reader.join(timeout=2)
