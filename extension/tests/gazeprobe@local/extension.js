// Test-only extension used by scripts/headless-gaze-smoke.sh: drives Ponto's
// gaze controller (against scripts/fake_engine.py) and logs what happened.
// Never installed by install.sh.
import GLib from 'gi://GLib';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const log = msg => console.log(`GAZEPROBE ${msg}`);

export default class Probe extends Extension {
    enable() {
        this._steps = [
            [3000, () => {
                const ext = Main.extensionManager.lookup('ponto@local')?.stateObj;
                this._ext = ext;
                log(`ponto found=${Boolean(ext)} connected=${ext?._panel?._connected}`);
                this._start = ext._panel._geometry();
                log(`geom start ${JSON.stringify(this._start)}`);
                ext._gaze.toggle();
            }],
            [1500, () => {
                const g = this._ext._gaze;
                log(`after toggle: wanted=${g.wanted} calibrating=${g.calibrating} rootVisible=${this._ext._panel._root.visible} children=${this._ext._layer.actor.get_n_children()} status=${this._ext._panel._status.text}`);
                const kids = this._ext._layer.actor.get_children().map(c => `${c.constructor.name}@${c.x},${c.y}:${c.text ?? ''}`);
                log(`layer kids ${JSON.stringify(kids)}`);
            }],
            [14000, () => {
                const g = this._ext._gaze;
                log(`after calibration: wanted=${g.wanted} calibrating=${g.calibrating} toast=${this._ext._panel._toastLabel.text} rootVisible=${this._ext._panel._root.visible} children=${this._ext._layer.actor.get_n_children()}`);
            }],
            [4000, () => {
                log(`following: geom ${JSON.stringify(this._ext._panel._geometry())} follow=${Boolean(this._ext._panel._follow)} status=${this._ext._panel._status.text} gaze=${this._ext._panel._view.gazeTone}`);
            }],
            [4000, () => {
                log(`following2: geom ${JSON.stringify(this._ext._panel._geometry())}`);
                this._ext._panel.move(1, 0);
                log(`after manual move: wanted=${this._ext._gaze.wanted} saved-x=${this._ext._settings.get_int('panel-x')} geom ${JSON.stringify(this._ext._panel._geometry())}`);
            }],
            [1000, () => {
                this._ext._gaze.calibrate();
                log(`menu calibrate: calibrating=${this._ext._gaze.calibrating}`);
            }],
            [1500, () => {
                this._ext._gaze.cancelCalibration();
                log(`cancelled: calibrating=${this._ext._gaze.calibrating} wanted=${this._ext._gaze.wanted} rootVisible=${this._ext._panel._root.visible} children=${this._ext._layer.actor.get_n_children()}`);
                log('DONE');
            }],
        ];
        this._next();
    }

    _next() {
        const step = this._steps?.shift();
        if (!step)
            return;
        this._id = GLib.timeout_add(GLib.PRIORITY_DEFAULT, step[0], () => {
            this._id = 0;
            try {
                step[1]();
            } catch (e) {
                log(`ERROR ${e.message}\n${e.stack}`);
            }
            this._next();
            return GLib.SOURCE_REMOVE;
        });
    }

    disable() {
        if (this._id)
            GLib.source_remove(this._id);
        this._steps = null;
    }
}
