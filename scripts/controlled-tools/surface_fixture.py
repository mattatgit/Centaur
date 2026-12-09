"""The same disposable reading surface on the three native rendering paths."""

import copy

CASES = ("opaque", "85", "90", "95", "fallback")
FILL = (246, 245, 244)
INK = (36, 52, 72)
HIGH_CONTRAST = (
    "from gi.repository import Gtk\n"
    "_settings = Gtk.Settings.get_default()\n"
    "if _settings.find_property('gtk-interface-contrast'):\n"
    "    _settings.set_property('gtk-interface-contrast', Gtk.InterfaceContrast.MORE)\n"
    "else:\n"
    "    _settings.set_property('gtk-theme-name', 'HighContrast')\n"
)


def reading_surface(bundle, case):
    assert case in CASES
    bundle = copy.deepcopy(bundle)
    files = bundle["files"]
    xml = files["app.ui"]
    start = '<object class="GtkWindow" id="window">'
    assert xml.count(start) == 1
    # The opaque control deliberately has no translucency class.
    opt_in = (
        "" if case == "opaque" else '<style><class name="centaur-translucent"/></style>'
    )
    xml = xml.replace(start, start + opt_in)
    xml = xml.replace("Wednesday · Working notebook", "Wednesday · Personal notebook")
    buffer = (
        '<object class="GtkTextBuffer" id="writing"><property name="text">'
        "Rain on the windows this morning.\nI wrote down the first line before it passed."
        "</property></object>"
    )
    xml = xml.replace("<interface>", "<interface>" + buffer).replace(
        '<object class="GtkTextView" id="editor">',
        '<object class="GtkTextView" id="editor"><property name="buffer">writing</property>',
    )
    files["app.ui"] = xml
    pct = 90 if case == "fallback" else 100 if case == "opaque" else int(case)
    files["style.css"] += f"""
window {{ --centaur-window-fill: rgba(246,245,244,{pct / 100:.2f}); }}
window.centaur-framed:not(.centaur-translucent) {{ background-color: #f6f5f4; }}
.title {{ margin: 26px 36px 0 24px; background: transparent; color: #243448; font-size: 28px; font-weight: 600; }}
.subtitle {{ color: #243448; margin: 4px 24px 28px 24px; }}
textview, textview text {{ color: #243448; background: transparent; }}
"""
    if case == "fallback":
        # Select GTK's high-contrast theme in this fixture only.
        files["app.py"] = HIGH_CONTRAST + files["app.py"]
    return bundle
