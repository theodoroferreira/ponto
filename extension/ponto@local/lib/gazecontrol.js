// Extension side of gaze tracking: what the user asked for (wanted), what
// the engine should be doing (gaze on/off with the monitor size), the gaze
// points that move the dock, and the calibration sequence.
//
// Calibration: 9 points, one at a time. Each point is shown, settleMs later
// the engine is asked to collect samples for it, and its point_done shows the
// next one. No keys: a click on the "cancel calibration" bar cancels.
//
// Pure JS (no gi imports): timers, options and the calibration view are
// injected, so it can be tested with plain gjs.

import {calibrationPoints} from './gaze.js';
import {t, tr, wire} from './i18n.js';

export const SETTLE_MS = 1000;
const DEFAULT_SAMPLES = 20;
const CAMERA_FPS = 15;

const defaultTimers = {
    set: (fn, ms) => setTimeout(fn, ms),
    clear: id => clearTimeout(id),
};

const defaultOptions = () => ({
    autostart: false,
    stopOnMove: true,
    pauseHidden: true,
    pointTime: null,
});

export function calibrationTiming(pointTimeSec) {
    const t = Math.min(4.0, Math.max(1.0, Number.isFinite(pointTimeSec) ? pointTimeSec : 2.0));
    const settleMs = Math.round(Math.min(SETTLE_MS, t * 500));
    const samples = t === 2.0
        ? DEFAULT_SAMPLES
        : Math.max(8, Math.round((t - settleMs / 1000) * CAMERA_FPS));
    return {settleMs, samples, totalMs: Math.round(t * 1000)};
}

export class GazeController {
    // createView(onCancel) -> {showPoint(point, index, total), destroy()}
    // getOptions() -> {autostart, stopOnMove, pauseHidden, pointTime}
    constructor(panel, send, createView = null, timers = defaultTimers, getOptions = defaultOptions) {
        this._panel = panel;
        this._send = send;
        this._createView = createView;
        this._timers = timers;
        this._getOptions = getOptions;
        this.wanted = false;
        this._connected = false;
        this._visible = true;
        this._status = 'off';
        this._detail = null;
        this._offRetried = false;
        this._justAsked = false;
        this._lastSent = null;
        this._cal = null;  // {points, index, view, timer, settleMs}
        this._refresh();
    }

    _opts() {
        return {...defaultOptions(), ...(this._getOptions ? this._getOptions() : {})};
    }

    get calibrating() {
        return this._cal !== null;
    }

    // ---- user -------------------------------------------------------------

    toggle() {
        if (this._cal) {
            this.cancelCalibration();
            return;
        }
        this._setWanted(!this.wanted);
    }

    manualMove() {
        if (this.wanted && !this._cal && this._opts().stopOnMove)
            this._setWanted(false);
    }

    _setWanted(on) {
        if (on && !this._connected) {
            this._panel.flash(t('toast.gaze_disconnected'), 3000, 'red');
            return;
        }
        this.wanted = on;
        this._offRetried = false;
        this._justAsked = on;
        if (!on)
            this._panel.stopFollowing();
        this._push(true);
        this._refresh();
    }

    // ---- engine -----------------------------------------------------------

    onState(status, detail) {
        this._status = status ?? 'off';
        this._detail = detail ?? null;
        if (this.wanted && !this._cal && this._status === 'off' && this._shouldBeOn()) {
            // The engine may not have seen our request yet (it was not ready,
            // or the state crossed it on the wire): ask once more, then give up.
            if (!this._offRetried) {
                this._offRetried = true;
                this._push(true);
            } else {
                this.wanted = false;
                this._justAsked = false;
                this._panel.stopFollowing();
            }
        } else if (this._justAsked && this._status !== 'off') {
            this._justAsked = false;
            if (this._status === 'uncalibrated' && !this._cal)
                this.calibrate();
        }
        this._refresh();
    }

    onPoint(x, y) {
        if (this.wanted && !this._cal && this._status === 'tracking' && this._shouldBeOn())
            this._panel.followGaze(x, y);
    }

    onConnected(connected) {
        this._connected = connected;
        if (this._cal)
            this._endCalibration();
        if (this.wanted) {
            this.wanted = false;
            this._panel.stopFollowing();
        }
        this._justAsked = false;
        this._offRetried = false;
        this._status = 'off';
        this._detail = null;
        this._lastSent = null;
        if (connected && this._opts().autostart) {
            // Autostart never opens the calibration UI on its own (_justAsked stays false).
            this.wanted = true;
            this._push(true);
        }
        this._refresh();
    }

    // ---- calibration ------------------------------------------------------

    calibrate() {
        if (this._cal || !this._createView)
            return;
        if (!this._connected) {
            this._panel.flash(t('toast.gaze_disconnected'), 3000, 'red');
            return;
        }
        const size = this._panel.monitorSize();
        if (!size || !this._visible)
            return;
        const pointTime = this._opts().pointTime;
        const timing = pointTime !== null && pointTime !== undefined
            ? calibrationTiming(pointTime)
            : {settleMs: SETTLE_MS, samples: null};
        this.wanted = true;
        this._justAsked = false;
        this._panel.stopFollowing();
        this._panel.setCalibrating(true);
        const view = this._createView(() => this.cancelCalibration());
        this._cal = {points: calibrationPoints(size), index: 0, view, timer: 0, settleMs: timing.settleMs};
        const startMsg = {type: 'calibrate', action: 'start', width: size.width, height: size.height};
        if (timing.samples !== null)
            startMsg.samples = timing.samples;
        this._send(startMsg);
        this._showPoint();
        this._refresh();
    }

    onCalibration(msg) {
        const cal = this._cal;
        if (!cal)
            return;
        switch (msg.event) {
        case 'point_done':
            if (msg.index !== cal.index || cal.timer)
                return;
            if (cal.index + 1 < cal.points.length) {
                cal.index++;
                this._showPoint();
            }
            break;
        case 'done': {
            this._endCalibration();
            const err = Number.isFinite(msg.error_px) ? Math.round(msg.error_px) : '?';
            this._panel.flash(t('calibration.done', {px: err}), 5000, 'green');
            this.wanted = true;
            this._offRetried = false;
            this._push(true);
            this._refresh();
            break;
        }
        case 'failed':
            this._endCalibration();
            this._panel.flash(t('calibration.failed', {
                reason: tr(wire(msg, 'reason')) ?? t('calibration.unknown'),
            }), 5000, 'red');
            this.wanted = false;
            this._push(true);
            this._refresh();
            break;
        }
    }

    cancelCalibration() {
        if (!this._cal)
            return;
        this._send({type: 'calibrate', action: 'cancel'});
        this._endCalibration();
        this.wanted = false;
        this._push(true);
        this._refresh();
    }

    _showPoint() {
        const cal = this._cal;
        const point = cal.points[cal.index];
        cal.view.showPoint(point, cal.index, cal.points.length);
        cal.timer = this._timers.set(() => {
            if (this._cal !== cal)
                return;
            cal.timer = 0;
            this._send({type: 'calibrate', action: 'point', index: cal.index, x: point.x, y: point.y});
        }, cal.settleMs);
    }

    _endCalibration() {
        const cal = this._cal;
        if (!cal)
            return;
        this._cal = null;
        if (cal.timer)
            this._timers.clear(cal.timer);
        cal.view.destroy();
        this._panel.setCalibrating(false);
    }

    // ---- panel / monitors -------------------------------------------------

    onPanelVisible(visible) {
        this._visible = visible;
        if (!visible) {
            this.cancelCalibration();
            if (this.wanted && this._opts().pauseHidden)
                this._panel.stopFollowing();
        }
        this._push(false);
    }

    onMonitorsChanged() {
        if (this._cal) {
            this.cancelCalibration();
            return;
        }
        if (this.wanted)
            this._push(true);
    }

    // ---- helpers ----------------------------------------------------------

    _shouldBeOn() {
        return this.wanted && (this._visible || !this._opts().pauseHidden) && this._connected;
    }

    _push(force) {
        if (!this._connected)
            return;
        const size = this._panel.monitorSize();
        const on = this._shouldBeOn() && Boolean(size);
        const msg = on
            ? {type: 'gaze', on: true, width: size.width, height: size.height}
            : {type: 'gaze', on: false};
        const key = JSON.stringify(msg);
        if (!force && key === this._lastSent)
            return;
        this._lastSent = key;
        this._send(msg);
    }

    _refresh() {
        this._panel.setGaze(this._cal ? 'calibrating' : this._status, this._detail, this.wanted);
    }

    destroy() {
        this.cancelCalibration();
        if (this.wanted && this._connected)
            this._send({type: 'gaze', on: false});
        this.wanted = false;
        this._panel = null;
    }
}
