"""Only entry point inside the standalone runtime's isolated filesystem."""
import sys

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk
from bundle import BuilderError, StyleError, construct, load_bundle
from xml.etree.ElementTree import ParseError


def main():
    if sys.argv[1] == "validate":
        try:
            bundle = load_bundle("/app/App.gtk.json")
            Gtk.init()
            construct(bundle).destroy()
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
    bundle = load_bundle("/app/App.gtk.json")
    GLib.set_prgname(sys.argv[2])
    app = Gtk.Application(application_id=sys.argv[2], flags=Gio.ApplicationFlags.NON_UNIQUE)

    def show(application):
        window = construct(bundle)
        window.set_application(application)
        window.set_icon_name(application.get_application_id())
        window.present()

    app.connect("activate", show)
    return app.run([])


if __name__ == "__main__":
    raise SystemExit(main())
