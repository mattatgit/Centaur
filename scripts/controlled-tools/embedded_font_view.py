"""Run the checked-in font witness over Centaur's normal private Wayland connection."""

import sys
import tempfile
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

preview, fixture = map(Path, sys.argv[1:])
sys.path.insert(0, str(preview.resolve().parents[1] / "share/centaur-gtk4-test"))
from backend import AppSpec, CasildaBackend

Gtk.init()
loop = GLib.MainLoop()
backend = CasildaBackend()
window = Gtk.Window(default_width=712, default_height=652)
window.set_child(backend.widget)
window.present()
deadline = time.monotonic() + 12
status = 1

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)

    def advance():
        global status
        if time.monotonic() >= deadline:
            loop.quit()
            return False
        if backend.process is None:
            if backend.widget.get_mapped() and backend.widget.get_width() > 0:
                backend.start(AppSpec((str(preview), str(fixture)), 520, 460), root, root / "client.json")
        elif backend.process.poll() is not None:
            status = backend.process.returncode
            loop.quit()
            return False
        return True

    GLib.timeout_add(20, advance)
    try:
        loop.run()
    finally:
        backend.stop()
        window.destroy()
sys.exit(status)
