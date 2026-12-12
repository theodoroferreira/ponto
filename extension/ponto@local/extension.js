import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

import {EngineClient} from './lib/client.js';
import {CalibrationView} from './lib/calibration.js';
import {GazeController} from './lib/gazecontrol.js';
import {current, resolve, setCatalogs, t, use, wire} from './lib/i18n.js';
import {InvisibleLayer} from './lib/invisible.js';
import {registerKeys, unregisterKeys} from './lib/keys.js';
import {loadCatalogs} from './lib/locales.js';
import {PanelView} from './lib/panel.js';
import {capturePrimaryMonitor} from './lib/screenshot.js';
import {migrateOpacity} from './lib/theme.js';

export default class PontoExtension extends Extension {
    enable() {
        this._settings = this.getSettings();
        this._migrateLegacyOpacity();
        this._catalogs = loadCatalogs(GLib.build_filenamev([this.path, 'locales']));
        setCatalogs(this._catalogs);
        use(this._language());
        this._state = {listening: false, mic: true, busy: false, error: null, assistant: 'mixed'};
        this._userAssistant = null;

        this._layer = new InvisibleLayer();
        this._layer.enable();
        this._panel = new PanelView(this._layer, this._settings, {
            assistant: assistant => {
                this._userAssistant = assistant;
                this._state.assistant = assistant;
                this._client?.send({type: 'assistant', assistant});
            },
            gaze: action => this._onGazeAction(action),
            capture: () => this._toggleCapturable(),
            settings: () => this._openSettings(),
            action: name => {
                if (name === 'ask')
                    this._askWithScreenshot();
                else if (name === 'listen')
                    this._client?.send({type: 'listen', on: !this._state.listening});
            },
        });
        this._gaze = new GazeController(this._panel, obj => this._client?.send(obj),
            onCancel => new CalibrationView(this._layer, Main.layoutManager.primaryMonitor,
                this._panel.barRect(), onCancel, this._panel.theme, this._panel.dockOpacity,
                this._settings.get_double('gaze-point-time')),
            {
                set: (fn, ms) => GLib.timeout_add(GLib.PRIORITY_DEFAULT, ms, () => {
                    fn();
                    return GLib.SOURCE_REMOVE;
                }),
                clear: id => GLib.source_remove(id),
            },
            () => ({
                autostart: this._settings.get_boolean('gaze-autostart'),
                stopOnMove: this._settings.get_boolean('gaze-stop-on-move'),
                pauseHidden: this._settings.get_boolean('gaze-pause-hidden'),
                pointTime: this._settings.get_double('gaze-point-time'),
            }));
        this._monitorsId = Main.layoutManager.connect('monitors-changed',
            () => this._gaze?.onMonitorsChanged());
        this._pauseHiddenId = this._settings.connect('changed::gaze-pause-hidden',
            () => this._gaze?.onPanelVisible(this._panel.userVisible));
        this._languageId = this._settings.connect('changed::language', () => {
            const before = current();
            use(this._language());
            if (current() !== before)
                this._panel?.retranslate();
        });

        const socketPath = GLib.build_filenamev([GLib.get_user_runtime_dir(), 'ponto.sock']);
        this._client = new EngineClient(socketPath,
            msg => this._onEngineMessage(msg),
            connected => {
                this._panel?.setConnected(connected);
                this._gaze?.onConnected(connected);
                if (connected && this._userAssistant)
                    this._client?.send({type: 'assistant', assistant: this._userAssistant});
            });
        this._client.connect();

        const send = obj => this._client?.send(obj);
        registerKeys(this._settings, {
            'ask-screenshot': () => this._askWithScreenshot(),
            'ask-context': () => send({type: 'ask', screenshot_path: null}),
            'toggle-listen': () => send({type: 'listen', on: !this._state.listening}),
            'toggle-mic': () => send({type: 'mic', on: !this._state.mic}),
            'toggle-panel': () => {
                this._panel.toggleVisible();
                this._gaze.onPanelVisible(this._panel.userVisible);
            },
            'toggle-gaze': () => this._gaze.toggle(),
            'scroll-up': () => this._panel.scroll(-1),
            'scroll-down': () => this._panel.scroll(1),
            'answer-prev': () => this._panel.showPrevious(),
            'answer-next': () => this._panel.showNext(),
            'opacity-up': () => this._panel.adjustOpacity(1),
            'opacity-down': () => this._panel.adjustOpacity(-1),
            'move-up': () => this._panel.move(0, -1),
            'move-down': () => this._panel.move(0, 1),
            'move-left': () => this._panel.move(-1, 0),
            'move-right': () => this._panel.move(1, 0),
            'cancel-answer': () => send({type: 'cancel'}),
            'new-session': () => {
                send({type: 'reset'});
                this._panel.clear();
            },
            'next-assistant': () => this._panel.cycleAssistant(),
        });
    }

    // The language chosen in the settings app or, by default, the system's.
    _language() {
        return resolve(this._settings.get_string('language'), GLib.get_language_names(),
            Object.keys(this._catalogs));
    }

    _migrateLegacyOpacity() {
        const legacy = this._settings.get_user_value('opacity');
        if (legacy === null)
            return;
        const {dock, card} = migrateOpacity(legacy.get_int32());
        if (this._settings.get_user_value('dock-opacity') === null)
            this._settings.set_int('dock-opacity', dock);
        if (this._settings.get_user_value('card-opacity') === null)
            this._settings.set_int('card-opacity', card);
        this._settings.reset('opacity');
    }

    _openSettings() {
        try {
            const app = Gio.DesktopAppInfo.new('local.ponto.Settings.desktop');
            if (app) {
                app.launch([], null);
                return;
            }
            this._panel?.flash(t('toast.no_settings_app'), 4000, 'amber');
        } catch (e) {
            console.warn(`ponto: failed to open settings: ${e.message}`);
            this._panel?.flash(t('toast.settings_failed'), 4000, 'red');
        }
    }

    _onGazeAction(action) {
        const gaze = this._gaze;
        if (!gaze)
            return;
        if (action === 'toggle')
            gaze.toggle();
        else if (action === 'manual-move')
            gaze.manualMove();
        else if (action === 'calibrate')
            gaze.calibrate();
    }

    // Not saved: every session starts invisible to capture.
    _toggleCapturable() {
        const on = !this._layer.capturable;
        this._layer.setCapturable(on);
        this._panel.setCapturable(on);
        this._panel.flash(t(on ? 'toast.capture_on' : 'toast.capture_off'),
            3000, on ? 'red' : 'gray');
    }

    async _askWithScreenshot() {
        if (!this._client?.connected)
            return;
        let path = null;
        // The model must never get the panel in its own screenshot, even
        // while the panel is visible to capture.
        const layer = this._layer;
        const capturable = layer.capturable;
        if (capturable)
            layer.setCapturable(false);
        try {
            path = await capturePrimaryMonitor();
        } catch (e) {
            console.warn(`ponto: screenshot failed: ${e.message}`);
        } finally {
            if (capturable && this._layer === layer && this._panel)
                layer.setCapturable(true);
        }
        const sent = this._client?.send({type: 'ask', screenshot_path: path});
        if (!sent && path) {
            try {
                Gio.File.new_for_path(path).delete(null);
            } catch {}
        }
    }

    _onEngineMessage(msg) {
        const panel = this._panel;
        if (!panel)
            return;
        switch (msg.type) {
        case 'state':
            this._state = {
                listening: Boolean(msg.listening),
                mic: msg.mic !== false,
                busy: Boolean(msg.busy),
                error: wire(msg, 'error'),
                assistant: msg.assistant ?? this._state.assistant ?? 'mixed',
                assistants: Array.isArray(msg.assistants) ? msg.assistants : this._state.assistants,
            };
            panel.setState(this._state);
            this._gaze?.onState(msg.gaze ?? 'off', wire(msg, 'gaze_detail'));
            break;
        case 'ui':
            if (msg.action === 'gaze-toggle')
                this._gaze?.toggle();
            else if (msg.action === 'calibrate')
                this._gaze?.calibrate();
            break;
        case 'calibration':
            this._gaze?.onCalibration(msg);
            break;
        case 'gaze_point':
            if (Number.isFinite(msg.x) && Number.isFinite(msg.y))
                this._gaze?.onPoint(msg.x, msg.y);
            break;
        case 'answer_start':
            panel.startAnswer(msg.id, msg.kind);
            break;
        case 'answer_delta':
            panel.appendDelta(msg.id, String(msg.text ?? ''));
            break;
        case 'speech':
            panel.hearSpeech(String(msg.text ?? ''));
            break;
        case 'answer_end':
            panel.endAnswer(msg.id);
            break;
        }
    }

    disable() {
        unregisterKeys();
        if (this._monitorsId) {
            Main.layoutManager.disconnect(this._monitorsId);
            this._monitorsId = 0;
        }
        if (this._pauseHiddenId) {
            this._settings?.disconnect(this._pauseHiddenId);
            this._pauseHiddenId = 0;
        }
        if (this._languageId) {
            this._settings?.disconnect(this._languageId);
            this._languageId = 0;
        }
        this._gaze?.destroy();
        this._gaze = null;
        this._panel?.stopFollowing();
        this._client?.destroy();
        this._client = null;
        this._panel?.destroy();
        this._panel = null;
        this._layer?.disable();
        this._layer = null;
        this._settings = null;
        setCatalogs({});
        this._catalogs = null;
    }
}
