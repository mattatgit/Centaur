import GLib from 'gi://GLib';
import Shell from 'gi://Shell';
import Meta from 'gi://Meta';
import * as Scripting from 'resource:///org/gnome/shell/ui/scripting.js';

export async function run() {
    const appId = GLib.getenv('INKPAD_TEST_ID');
    const system = Shell.AppSystem.get_default();
    const desktopId = appId + '.desktop';
    const app = system.lookup_app(desktopId);
    if (!app || app.get_name() !== 'Inkpad' ||
        !system.get_installed().some(info => info.get_id() === desktopId))
        throw Error('Inkpad is missing from the GNOME Shell application list');
    console.log("Phase-A registered", desktopId, app.get_app_info().get_filename());
    app.activate();
    for (let attempt = 0; attempt < 100; attempt++) {
        await Scripting.sleep(250);
        const window = app.get_windows().find(w => w.get_title()?.includes('Inkpad'));
        if (!window)
            continue;
        const rect = window.get_frame_rect();
        if (rect.width !== 620 || rect.height !== 842)
            continue;
        const result = {desktopId, name: app.get_name(), title: window.get_title(),
            width: rect.width, height: rect.height, wayland: window.get_client_type() === Meta.WindowClientType.WAYLAND,
            windowClass: window.get_wm_class(), trackedApp: Shell.WindowTracker.get_default().get_window_app(window)?.get_id(),
            icon: app.get_app_info().get_icon().to_string()};
        GLib.file_set_contents(GLib.getenv('INKPAD_TEST_RESULT'), JSON.stringify(result));
        window.delete(global.get_current_time());
        return;
    }
    const windows = global.get_window_actors().map(actor => {
        const win = actor.meta_window;
        return [win.get_title(), win.get_wm_class(), win.get_gtk_application_id(), win.get_frame_rect().width,
            Shell.WindowTracker.get_default().get_window_app(win)?.get_id()];
    });
    console.log("Phase-A windows", JSON.stringify(windows));
    throw Error('Inkpad did not present its release 2 window');
}
