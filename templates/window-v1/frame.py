
# Centaur window scaffold v1. This code and the companion CSS belong to the app.
def _with_window_frame(build_window):
    def framed_window(builder):
        from gi.repository import Gtk
        window = build_window(builder)
        if window.has_css_class('centaur-translucent'):
            display = window.get_display()
            settings = Gtk.Settings.get_for_display(display)
            has_contrast = settings.find_property('gtk-interface-contrast') is not None
            watches = []

            def update_fill(*unused):
                theme = (settings.get_property('gtk-theme-name') or '').lower().replace('-', '')
                high = has_contrast and settings.get_property('gtk-interface-contrast') == Gtk.InterfaceContrast.MORE
                if high or 'highcontrast' in theme or not (display.is_rgba() and display.is_composited()):
                    window.add_css_class('centaur-opaque-fallback')
                else:
                    window.remove_css_class('centaur-opaque-fallback')

            def watch_fill(*unused):
                for obj, key in ((display, 'rgba'), (display, 'composited'),
                                 (settings, 'gtk-theme-name'), (settings, 'gtk-interface-contrast')):
                    if obj.find_property(key):
                        watches.append((obj, obj.connect('notify::' + key, update_fill)))
                update_fill()

            def unwatch_fill(*unused):
                for obj, signal in watches:
                    obj.disconnect(signal)
                watches.clear()

            update_fill()
            window.connect('map', watch_fill)
            window.connect('unmap', unwatch_fill)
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
        close.set_margin_top(6)
        close.set_margin_end(6)
        close.connect('clicked', lambda button: window.close())
        frame.add_overlay(close)
        window.add_css_class('centaur-framed')
        window.set_child(frame)
        if content is not None:
            height = close.measure(Gtk.Orientation.VERTICAL, -1).natural + close.get_margin_top()
            heading = content.get_first_child()
            if (isinstance(content, Gtk.Box) and content.get_orientation() == Gtk.Orientation.VERTICAL
                    and isinstance(heading, Gtk.Label) and heading.get_visible()):
                # Share the existing heading row. Keep text and subsequent rows
                # clear of the control even if the heading wraps.
                width = close.measure(Gtk.Orientation.HORIZONTAL, -1).natural + close.get_margin_end()
                heading.set_margin_end(max(heading.get_margin_end(), width))
                old_width, old_height = heading.get_size_request()
                heading.set_size_request(old_width, max(old_height, height - content.get_margin_top()))
            else:
                content.set_margin_top(max(content.get_margin_top(), height))
        return window
    return framed_window


create_window = _with_window_frame(create_window)
