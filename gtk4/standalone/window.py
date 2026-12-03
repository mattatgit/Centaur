"""Only entry point inside the standalone runtime's isolated filesystem."""
import os
import sys

import gi
gi.require_version("Gtk", "4.0")
gi.require_version('Gdk', '4.0')
from gi.repository import Gdk, Gio, GLib, Gtk
from documents import accepts_markdown, request_open
from bundle import BuilderError, StyleError, construct, load_bundle
from xml.etree.ElementTree import ParseError


def main():
    if sys.argv[1] in ("validate", "inspect"):
        try:
            bundle = load_bundle("/app/App.gtk.json")
            Gtk.init()
            window = construct(bundle)
            try:
                if sys.argv[1] == "inspect" and accepts_markdown(window):
                    return 10
            finally:
                window.destroy()
        except SyntaxError:
            return 21
        except ParseError:
            return 22
        except StyleError:
            return 24
        except BuilderError:
            return 25
        except ValueError:
            return 23
        except Exception:
            return 26
        return 0
    GLib.set_prgname(sys.argv[2])
    app = Gtk.Application(application_id=sys.argv[2], flags=Gio.ApplicationFlags.NON_UNIQUE)

    def about(*unused):
        dialog = Gtk.AboutDialog(program_name=os.environ['CENTAUR_APP_NAME'],
                                 version=os.environ['CENTAUR_APP_VERSION'], modal=True)
        dialog.set_system_information('Source revision\n' + os.environ['CENTAUR_APP_REVISION'])
        parent = app.get_active_window()
        dialog.set_application(app)
        if parent and parent != dialog:
            dialog.set_transient_for(parent)
        dialog.present()

    action = Gio.SimpleAction.new("about", None)
    action.connect("activate", about)
    app.add_action(action)
    app.set_accels_for_action("app.about", ["F1"])

    def show(application):
        if sys.argv[1] == "about":
            about()
            return
        window = construct(load_bundle("/app/App.gtk.json"))
        # Standalone windows use GTK's native client-side frame and shadow.
        # A hidden titlebar preserves the saved canvas and its logical dimensions.
        window.set_decorated(True)
        if window.get_titlebar() is None:
            window.set_titlebar(Gtk.Box(visible=False))
        window.set_application(application)
        if os.environ.get('CENTAUR_HAS_DOCUMENTS'):
            shortcuts = Gtk.ShortcutController()
            shortcuts.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            def open_document(*unused):
                return request_open(window)
            for modifier in (Gdk.ModifierType.SUPER_MASK, Gdk.ModifierType.META_MASK):
                shortcuts.add_shortcut(Gtk.Shortcut.new(Gtk.KeyvalTrigger.new(Gdk.KEY_o, modifier),
                                                         Gtk.CallbackAction.new(open_document)))
            window.add_controller(shortcuts)
        window.set_icon_name(application.get_application_id())
        window.present()
        if sys.argv[1] == "open-chooser" or os.environ.get("CENTAUR_OPEN_DOCUMENT"):
            def open_after_map():
                if not request_open(window):
                    message = Gtk.AlertDialog(message="This application could not open the selected document.")
                    message.show(window)
                return False
            GLib.idle_add(open_after_map)

    app.connect("activate", show)
    return app.run([])


if __name__ == "__main__":
    raise SystemExit(main())
