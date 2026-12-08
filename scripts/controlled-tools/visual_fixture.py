"""Disposable writing app and brief shared by both visual comparison arms."""

import copy

BRIEF = (
    "Refine the header and editor into a calm reading layout. Give the title stronger "
    "typographic hierarchy, align its left edge with the editor at a comfortable inset, "
    "and leave breathing room below the subtitle. Preserve the text, editing behaviour, "
    "window dimensions and other app metadata."
)


def notebook(editor):
    bundle = copy.deepcopy(editor)
    bundle["width"], bundle["height"] = 520, 460
    bundle["files"][
        "app.ui"
    ] = """<interface><object class="GtkWindow" id="window"><child>
<object class="GtkBox"><property name="orientation">vertical</property>
<child><object class="GtkLabel"><property name="label">Field notes</property>
<property name="xalign">0</property><style><class name="title"/></style></object></child>
<child><object class="GtkLabel"><property name="label">Wednesday · Working notebook</property>
<property name="xalign">0</property><style><class name="subtitle"/></style></object></child>
<child><object class="GtkTextView" id="editor"><property name="vexpand">true</property></object></child>
</object></child></object></interface>"""
    bundle["files"]["style.css"] = (
        ".title { margin-left: 4px; background-color: #dceaf2; font-family: 'Inter Tight'; font-weight: 400; font-size: 15px; }\n"
        ".subtitle { font-family: Inter; margin-left: 24px; margin-bottom: 2px; }\n"
        "textview { margin-left: 24px; font-family: Inter; font-size: 14px; }\n"
    )
    return bundle
