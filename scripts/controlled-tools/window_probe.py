# Appended only to the reviewed, disposable Field notes fixture.
_source_window = create_window


def create_window(builder):
    import json
    import os
    from gi.repository import Gtk

    window = _source_window(builder)
    frame = window.get_child()
    content = frame.get_child()
    close = frame.get_last_child()
    title = content.get_first_child()
    subtitle = title.get_next_sibling()
    editor = builder.get_object("editor")
    editor.get_buffer().set_text("A line of writing")

    def measure(clock):
        faces = {
            key: painted_fonts(widget)
            for key, widget in (
                ("title", title),
                ("subtitle", subtitle),
                ("editor", editor),
            )
        }
        if not all(faces.values()):
            return
        ok, bounds = close.compute_bounds(frame)
        assert ok
        ok, body = content.compute_bounds(frame)
        assert ok
        w, h = frame.get_width(), frame.get_height()
        print(
            json.dumps(
                dict(
                    faces=faces,
                    display=window.get_display().__gtype__.name,
                    size=[w, h],
                    right=w - bounds.get_x() - bounds.get_width(),
                    top=bounds.get_y(),
                    contentBelowControl=body.get_y()
                    >= bounds.get_y() + bounds.get_height(),
                    closeRole=close.get_accessible_role().value_nick,
                )
            ),
            flush=True,
        )
        os._exit(0)

    window.connect(
        "map", lambda *unused: window.get_frame_clock().connect("after-paint", measure)
    )
    return window
