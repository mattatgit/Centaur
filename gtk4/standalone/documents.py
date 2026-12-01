"""Discover a Markdown handler from the generated window's real Open action."""
from gi.repository import Gdk, Gtk


def request_open(window):
    if window.activate_action('win.open', None) or window.activate_action('app.open', None):
        return True
    # Existing gtk4-v1 editors register Ctrl+O directly on the window.
    # Deliver it only to that window's own controllers, without desktop input.
    for controller in window.observe_controllers():
        if isinstance(controller, Gtk.EventControllerKey):
            if controller.emit('key-pressed', Gdk.KEY_o, 0, Gdk.ModifierType.CONTROL_MASK):
                return True
    return False


def accepts_markdown(window):
    from unittest.mock import patch
    filters = []
    def inspect(dialog):
        if dialog.get_action() == Gtk.FileChooserAction.OPEN:
            filters.extend(f.to_gvariant().unpack()[1] for f in dialog.get_filters())
    # During isolated validation observe the picker the app requests without opening it.
    try:
        with patch.object(Gtk.FileChooserNative, 'show', inspect):
            request_open(window)
    except Exception:
        # An optional desktop association must not invalidate a usable app.
        return False
    return any((kind == 0 and value.lower() in ('*.md', '*.markdown')) or
               (kind == 1 and value == 'text/markdown') for rules in filters for kind, value in rules)
