# Native GTK4 bundle

The bundle has format `gtk4-v1`, integer logical `width` and `height`, a `designSystem` identifier and exactly three UTF-8 entries in `files`: `app.py`, `app.ui`, and `style.css`. A whole-app proposal carries the complete bundle in `gtk`.

Use Python's standard library and PyGObject's GTK4 stack (Gtk, Gdk, Gio and GLib). Call `gi.require_version('Gtk', '4.0')` before importing Gtk. The GtkBuilder XML declares a GtkWindow with id `window`. Define `create_window(builder)` in app.py, connect signals there and return the unpresented Gtk.Window. Centaur loads the builder and CSS, supplies the application, dimensions and presentation, and owns the main loop. Avoid work at import time. Do not create a Gtk.Application, present the window or run another main loop.

The generated app runs in its own process with the user's permissions. Use no external modules, file assets, web views or downloads.
