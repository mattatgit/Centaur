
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
        window.add_css_class('centaur-framed')
        window.set_child(frame)
        if content is not None:
            height = close.measure(Gtk.Orientation.VERTICAL, -1).natural + 4
            heading = content.get_first_child()
            if (isinstance(content, Gtk.Box) and content.get_orientation() == Gtk.Orientation.VERTICAL
                    and isinstance(heading, Gtk.Label) and heading.get_visible()):
                # Share the existing heading row. Keep text and subsequent rows
                # clear of the control even if the heading wraps.
                width = close.measure(Gtk.Orientation.HORIZONTAL, -1).natural + 4
                heading.set_margin_end(max(heading.get_margin_end(), width))
                old_width, old_height = heading.get_size_request()
                heading.set_size_request(old_width, max(old_height, height - content.get_margin_top()))
            else:
                content.set_margin_top(max(content.get_margin_top(), height))
        return window
    return framed_window


create_window = _with_window_frame(create_window)
