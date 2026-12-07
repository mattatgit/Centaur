"""Fixture-only GTK worker inside the same containment boundary as validation."""

import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

sys.path.insert(0, str(Path(__file__).parent))
from bundle import construct, load_bundle

Gtk.init()
Gtk.Settings.get_default().set_property("gtk-enable-animations", False)
Gtk.Settings.get_default().set_property("gtk-cursor-blink", False)
window = construct(load_bundle("/app/App.gtk.json"))


def editors(widget):
    if isinstance(widget, Gtk.TextView):
        yield widget
    child = widget.get_first_child()
    while child:
        yield from editors(child)
        child = child.get_next_sibling()


view = next(editors(window))
view.set_cursor_visible(False)
view.get_buffer().set_text("Markdown acceptance\nInkpad body size and wrapping.")
window.present()
view.grab_focus()
GLib.MainLoop().run()
