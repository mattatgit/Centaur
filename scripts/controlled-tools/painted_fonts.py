"""Test-only inspection of the Pango fonts attached to GTK's painted glyphs."""

import ctypes as C
import json
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gsk", "4.0")
from gi.repository import Gsk, Gtk, Pango


def native(library, symbol, result, *arguments):
    func = getattr(library, symbol)
    func.argtypes, func.restype = arguments, result
    return func


# The pinned GTK exposes render nodes as native reference-counted objects.
# Keep their owning snapshot alive throughout traversal.
gtk = C.CDLL("libgtk-4.so.1")
pango = C.CDLL("libpango-1.0.so.0")
glib = C.CDLL("libglib-2.0.so.0")
fontconfig = C.CDLL("libfontconfig.so.1")
pango_fc = C.CDLL("libpangoft2-1.0.so.0")
ptr, size, out_size = C.c_void_p, C.c_size_t, C.POINTER(C.c_size_t)
capsule_pointer = native(C.pythonapi, "PyCapsule_GetPointer", ptr, C.py_object, C.c_char_p)
snapshot_node = native(gtk, "gtk_snapshot_to_node", ptr, ptr)
children = native(gtk, "gsk_render_node_get_children", C.POINTER(ptr), ptr, out_size)
node_type = native(gtk, "gsk_render_node_get_node_type", C.c_int, ptr)
text_font = native(gtk, "gsk_text_node_get_font", ptr, ptr)
font_pattern = native(pango_fc, "pango_fc_font_get_pattern", ptr, ptr)
pattern_string = native(fontconfig, "FcPatternGetString", C.c_int, ptr, C.c_char_p, C.c_int, C.POINTER(C.c_char_p))
unref_node = native(gtk, "gsk_render_node_unref", None, ptr)
serialize = native(pango, "pango_font_serialize", ptr, ptr)
bytes_data = native(glib, "g_bytes_get_data", ptr, ptr, out_size)
unref_bytes = native(glib, "g_bytes_unref", None, ptr)


def painted_fonts(widget):
    snapshot = Gtk.Snapshot.new()
    paintable = Gtk.WidgetPaintable.new(widget)
    paintable.snapshot(snapshot, widget.get_width(), widget.get_height())
    root = snapshot_node(capsule_pointer(snapshot.__gpointer__, None))
    faces = []

    def walk(node):
        if node_type(node) == int(Gsk.RenderNodeType.TEXT_NODE):
            font = text_font(node)
            blob = serialize(font)
            try:
                length = size()
                data = bytes_data(blob, C.byref(length))
                record = json.loads(C.string_at(data, length.value))
            finally:
                unref_bytes(blob)
            desc = Pango.FontDescription.from_string(record["description"])
            filename = C.c_char_p()
            pattern = font_pattern(font)
            if not pattern or pattern_string(pattern, b"file", 0, C.byref(filename)) != 0:
                raise ValueError("The painted font has no Fontconfig file")
            face = dict(family=desc.get_family(), weight=int(desc.get_weight()),
                        file=Path(filename.value.decode()).name, sha256=record["checksum"],
                        variations=record.get("variations", {}))
            if face not in faces:
                faces.append(face)
        count = size()
        items = children(node, C.byref(count))
        for i in range(count.value):
            walk(items[i])

    if root:
        try:
            walk(root)
        finally:
            unref_node(root)
    return faces
