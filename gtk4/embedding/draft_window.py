"""Show only the disposable draft inside its restricted runtime."""

import os
import sys
from pathlib import Path

os.environ["GDK_SCALE"] = "1"

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

sys.path.insert(0, str(Path(__file__).parent))
from bundle import construct, load_bundle

Gtk.init()
settings = Gtk.Settings.get_default()
settings.set_property("gtk-enable-animations", False)
settings.set_property("gtk-cursor-blink", False)
window = construct(load_bundle("/app/App.gtk.json"))
window.present()
GLib.MainLoop().run()
