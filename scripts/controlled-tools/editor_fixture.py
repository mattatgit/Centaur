"""Build a reproducible, larger Markdown editor without using owner project data."""

import copy
import xml.etree.ElementTree as ET

ACTIONS = {
    "heading1": ("Heading 1", "# ", ""),
    "heading2": ("Heading 2", "## ", ""),
    "heading3": ("Heading 3", "### ", ""),
    "bold": ("Bold", "**", "**"),
    "italic": ("Italic", "_", "_"),
    "code": ("Code", "\x60", "\x60"),
    "bullet": ("Bullet", "- ", ""),
    "task": ("Task", "- [ ] ", ""),
    "quote": ("Quote", "> ", ""),
    "ordered": ("Numbered list", "1. ", ""),
    "strike": ("Strike", "~~", "~~"),
    "link": ("Link", "[", "](url)"),
}
LOGIC = """
from gi.repository import Gtk

def create_window(builder):
    view = builder.get_object('editor')
    view.set_wrap_mode(Gtk.WrapMode.NONE)
    buffer = view.get_buffer()
    status = builder.get_object('status')
    def update(*args):
        start, end = buffer.get_bounds()
        words = buffer.get_text(start, end, True).split()
        status.set_label(f'{len(words)} words · {buffer.get_line_count()} lines')
    def surround(_button, left, right):
        selection = buffer.get_selection_bounds()
        if selection:
            start, end = selection
            text = buffer.get_text(start, end, True)
            buffer.delete(start, end)
            buffer.insert(start, left + text + right)
        else:
            buffer.insert_at_cursor(left + right)
        view.grab_focus()
    for button, delimiters in FORMATS.items():
        builder.get_object(button).connect('clicked', surround, *delimiters)
    search = builder.get_object('search')
    def find_next(*args):
        term = search.get_text()
        if not term:
            return
        cursor = buffer.get_iter_at_mark(buffer.get_insert())
        match = cursor.forward_search(term, Gtk.TextSearchFlags.CASE_INSENSITIVE, None)
        if not match:
            match = buffer.get_start_iter().forward_search(term, Gtk.TextSearchFlags.CASE_INSENSITIVE, None)
        if match:
            buffer.select_range(match[1], match[0])
            view.scroll_to_iter(match[0], 0.1, False, 0, 0)
    search.connect('activate', find_next)
    buffer.connect('changed', update)
    update()
    return builder.get_object('window')
"""


def larger_editor(original):
    def widget(parent, kind, name, **properties):
        obj = ET.SubElement(
            ET.SubElement(parent, "child"), "object", {"class": kind, "id": name}
        )
        for key, val in properties.items():
            ET.SubElement(obj, "property", name=key.replace("_", "-")).text = str(val)
        return obj

    interface = ET.Element("interface")
    window = ET.SubElement(interface, "object", {"class": "GtkWindow", "id": "window"})
    page = widget(window, "GtkBox", "page", orientation="vertical", spacing=6)
    widget(page, "GtkLabel", "title", label="Markdown notebook", xalign=0)
    widget(
        page,
        "GtkEntry",
        "search",
        placeholder_text="Find in document",
        tooltip_text="Search from the insertion point",
    )
    for index, (name, (label, prefix, suffix)) in enumerate(ACTIONS.items()):
        if index % 4 == 0:
            bar = widget(page, "GtkBox", "toolbar" + str(index), spacing=4)
        widget(
            bar,
            "GtkButton",
            name,
            label=label,
            tooltip_text="Format the selection as " + label.lower(),
            focus_on_click="false",
            hexpand="true",
        )
    scroll = widget(page, "GtkScrolledWindow", "scroll", vexpand="true", hexpand="true")
    widget(
        scroll,
        "GtkTextView",
        "editor",
        left_margin=12,
        right_margin=12,
        top_margin=8,
        bottom_margin=8,
    )
    widget(page, "GtkLabel", "status", xalign=0)
    ET.indent(interface, space="  ")
    result = copy.deepcopy(original)
    result["files"]["app.ui"] = ET.tostring(interface, encoding="unicode") + "\n"
    result["files"]["app.py"] = (
        'import gi\ngi.require_version("Gtk", "4.0")\nFORMATS = '
        + repr({k: v[1:] for k, v in ACTIONS.items()})
        + "\n"
        + LOGIC
    )
    result["files"]["style.css"] += (
        "button { padding: 3px 6px; border-radius: 6px; }\n"
        "entry { margin: 2px 4px; }\nlabel { padding: 4px; }\n"
    )
    return result
