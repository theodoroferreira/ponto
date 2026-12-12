// Screenshot of the primary monitor. Shell.Screenshot paints the stage into an
// offscreen buffer, where the invisible layer never draws, so the panel is
// never in the image.

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

export function screenshotDir() {
    return GLib.build_filenamev([GLib.get_user_runtime_dir(), 'ponto']);
}

export function capturePrimaryMonitor() {
    return new Promise((resolve, reject) => {
        const m = Main.layoutManager.primaryMonitor;
        if (!m) {
            reject(new Error('no primary monitor'));
            return;
        }
        const dir = screenshotDir();
        GLib.mkdir_with_parents(dir, 0o700);
        const path = GLib.build_filenamev([dir, `shot-${GLib.get_monotonic_time()}.png`]);
        let stream;
        try {
            stream = Gio.File.new_for_path(path).replace(
                null, false, Gio.FileCreateFlags.PRIVATE | Gio.FileCreateFlags.REPLACE_DESTINATION, null);
        } catch (e) {
            reject(e);
            return;
        }
        const shooter = new Shell.Screenshot();
        shooter.screenshot_area(m.x, m.y, m.width, m.height, stream, (obj, res) => {
            try {
                obj.screenshot_area_finish(res);
                stream.close(null);
                resolve(path);
            } catch (e) {
                try {
                    stream.close(null);
                    Gio.File.new_for_path(path).delete(null);
                } catch {}
                reject(e);
            }
        });
    });
}
