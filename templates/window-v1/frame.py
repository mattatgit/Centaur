
# Centaur window scaffold v1. This code and the companion CSS belong to the app.
def _with_window_frame(build_window):
    def framed_window(builder):
        from gi.repository import Gtk
        window = build_window(builder)
        content = window.get_child()
        frame = Gtk.Overlay()
        frame.add_css_class('centaur-window-frame')
        frame.set_overflow(Gtk.Overflow.HIDDEN)
        if content is not None:
            window.set_child(None)
            frame.set_child(content)
        close = Gtk.Button(icon_name='window-close-symbolic', tooltip_text='Close window')
        close.update_property([Gtk.AccessibleProperty.LABEL], ['Close window'])
        close.add_css_class('centaur-window-close')
        close.set_halign(Gtk.Align.END)
        close.set_valign(Gtk.Align.START)
        close.set_margin_top(4)
        close.set_margin_end(4)
        close.connect('clicked', lambda button: window.close())
        frame.add_overlay(close)
        if content is not None:
            height = close.measure(Gtk.Orientation.VERTICAL, -1).natural
            content.set_margin_top(max(content.get_margin_top(), 4 + height + 4))
        window.add_css_class('centaur-framed')
        window.set_child(frame)
        return window
    return framed_window


create_window = _with_window_frame(create_window)
