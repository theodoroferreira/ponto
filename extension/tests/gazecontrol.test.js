// Run: gjs -m extension/tests/gazecontrol.test.js
import GLib from 'gi://GLib';
import System from 'system';
import {GazeController, SETTLE_MS, calibrationTiming} from '../ponto@local/lib/gazecontrol.js';
import {setCatalogs} from '../ponto@local/lib/i18n.js';
import {loadCatalogs} from '../ponto@local/lib/locales.js';

setCatalogs(loadCatalogs(GLib.build_filenamev([
    GLib.path_get_dirname(GLib.filename_from_uri(import.meta.url)[0]), '..', '..', 'src/ponto/locales'])));

let failures = 0;
function eq(name, got, want) {
    const g = JSON.stringify(got), w = JSON.stringify(want);
    if (g !== w) {
        failures++;
        print(`FAIL ${name}\n  got:  ${g}\n  want: ${w}`);
    }
}

class FakePanel {
    constructor() {
        this.calls = [];
        this.gaze = null;
        this.size = {width: 1920, height: 1080};
    }

    setGaze(status, detail, on) {
        this.gaze = {status, detail, on};
    }

    followGaze(x, y) {
        this.calls.push(['follow', x, y]);
    }

    stopFollowing() {
        this.calls.push(['stop']);
    }

    flash(text, ms) {
        this.calls.push(['flash', text, ms]);
    }

    monitorSize() {
        return this.size;
    }

    setCalibrating(on) {
        this.calls.push(['calibrating', on]);
    }
}

class FakeTimers {
    constructor() {
        this.pending = new Map();
        this.next = 1;
    }

    set(fn, ms) {
        const id = this.next++;
        this.pending.set(id, {fn, ms});
        return id;
    }

    clear(id) {
        this.pending.delete(id);
    }

    fire() {
        const all = [...this.pending.entries()];
        this.pending.clear();
        for (const [, t] of all)
            t.fn();
        return all.map(([, t]) => t.ms);
    }
}

function calSetup() {
    const panel = new FakePanel();
    const sent = [];
    const views = [];
    const timers = new FakeTimers();
    const c = new GazeController(panel, m => sent.push(m), onCancel => {
        const view = {shown: [], destroyed: false, onCancel};
        view.showPoint = (p, i, n) => view.shown.push([p.x, p.y, i, n]);
        view.destroy = () => {
            view.destroyed = true;
        };
        views.push(view);
        return view;
    }, timers);
    c.onConnected(true);
    return {c, panel, sent, views, timers};
}

const calMsgs = sent => sent.filter(m => m.type === 'calibrate');

function setup(connected = true) {
    const panel = new FakePanel();
    const sent = [];
    const c = new GazeController(panel, m => sent.push(m));
    if (connected)
        c.onConnected(true);
    return {c, panel, sent};
}

const ON = {type: 'gaze', on: true, width: 1920, height: 1080};
const OFF = {type: 'gaze', on: false};

{
    const {c, panel, sent} = setup();
    eq('starts off', [c.wanted, panel.gaze], [false, {status: 'off', detail: null, on: false}]);
    c.toggle();
    eq('toggle sends on with the monitor size', sent, [ON]);
    eq('panel shows wanted', panel.gaze.on, true);
    c.onState('tracking', null);
    c.onPoint(100, 200);
    eq('points move the panel while tracking', panel.calls, [['follow', 100, 200]]);
    c.toggle();
    eq('toggle again sends off and saves the position', [sent.at(-1), panel.calls.at(-1)], [OFF, ['stop']]);
}
{
    const {c, panel, sent} = setup();
    c.toggle();
    c.onState('no_face', null);
    c.onPoint(1, 2);
    eq('no follow without tracking', panel.calls, []);
    eq('status reaches the panel', panel.gaze, {status: 'no_face', detail: null, on: true});
}
{
    const {c, sent} = setup(false);
    c.toggle();
    eq('disconnected: nothing sent', sent, []);
    eq('disconnected: stays off', c.wanted, false);
}
{
    const {c, panel, sent} = setup();
    c.toggle();
    c.onPanelVisible(false);
    eq('hidden panel sends off but keeps wanted', [sent.at(-1), c.wanted], [OFF, true]);
    c.onState('off', null);
    eq('off while hidden is not a failure', c.wanted, true);
    c.onPanelVisible(true);
    eq('shown again sends on', sent.at(-1), ON);
    c.onPoint(5, 5);
    eq('no follow while engine still says off', panel.calls.filter(x => x[0] === 'follow'), []);
}
{
    const {c, panel, sent} = setup();
    c.toggle();
    c.onConnected(false);
    eq('connection lost: wanted off, position saved', [c.wanted, panel.calls.at(-1)], [false, ['stop']]);
    c.onConnected(true);
    eq('reconnect does not turn it back on', [c.wanted, sent.length], [false, 1]);
}
{
    const {c, sent} = setup();
    c.toggle();
    c.onState('off', null);
    eq('off while wanted: resend once', [sent.length, sent.at(-1), c.wanted], [2, ON, true]);
    c.onState('off', null);
    eq('off again: give up', [sent.length, c.wanted], [2, false]);
}
{
    const {c, panel, sent} = setup();
    c.toggle();
    c.onState('tracking', null);
    c.manualMove();
    eq('manual move turns off', [c.wanted, sent.at(-1), panel.calls.at(-1)], [false, OFF, ['stop']]);
    const n = sent.length;
    c.manualMove();
    eq('manual move while off does nothing', sent.length, n);
}
{
    const {c, panel, sent} = setup();
    c.toggle();
    panel.size = {width: 2560, height: 1440};
    c.onMonitorsChanged();
    eq('monitors changed resends the size', sent.at(-1), {type: 'gaze', on: true, width: 2560, height: 1440});
}
{
    const {c, panel, sent} = setup();
    panel.size = null;
    c.toggle();
    eq('no monitor: sends off', sent.at(-1), OFF);
}
{
    const {c, sent} = setup();
    c.toggle();
    c.destroy();
    eq('destroy turns it off', sent.at(-1), OFF);
}

// ---- calibration
{
    const {c, panel, sent, views, timers} = calSetup();
    c.calibrate();
    eq('start message', sent, [{type: 'calibrate', action: 'start', width: 1920, height: 1080}]);
    eq('panel hidden for calibration', panel.calls.at(-1), ['calibrating', true]);
    eq('bar says calibrating', panel.gaze, {status: 'calibrating', detail: null, on: true});
    eq('first point is the centre', views[0].shown, [[960, 540, 0, 9]]);
    eq('settle time', timers.fire(), [SETTLE_MS]);
    eq('point request', sent.at(-1), {type: 'calibrate', action: 'point', index: 0, x: 960, y: 540});
    c.onCalibration({type: 'calibration', event: 'point_done', index: 5});
    eq('other index ignored', views[0].shown.length, 1);
    for (let i = 0; i < 9; i++) {
        if (i > 0)
            timers.fire();
        c.onCalibration({type: 'calibration', event: 'point_done', index: i});
    }
    eq('nine points shown', views[0].shown.length, 9);
    eq('nine point requests', calMsgs(sent).filter(m => m.action === 'point').map(m => m.index),
        [0, 1, 2, 3, 4, 5, 6, 7, 8]);
    c.calibrate();
    eq('calibrate during calibration is ignored', views.length, 1);
    c.onCalibration({type: 'calibration', event: 'done', error_px: 87.4});
    eq('done: view gone, panel back', [views[0].destroyed, panel.calls.filter(x => x[0] === 'calibrating').at(-1)],
        [true, ['calibrating', false]]);
    eq('done: flash', panel.calls.find(x => x[0] === 'flash'), ['flash', 'calibrated · error ~87 px', 5000]);
    eq('done: gaze on', [sent.at(-1), c.wanted], [ON, true]);
    eq('done: not calibrating', c.calibrating, false);
}
{
    const {c, panel, sent, views} = calSetup();
    c.calibrate();
    c.onCalibration({type: 'calibration', event: 'failed', reason: 'face not found',
        reason_code: 'calibration.no_face', reason_params: {}});
    eq('failed: flash', panel.calls.find(x => x[0] === 'flash'),
        ['flash', 'calibration failed: face not found', 5000]);
    eq('failed: off', [c.wanted, views[0].destroyed, sent.at(-1)], [false, true, OFF]);
}
{
    const {c, sent, views, timers} = calSetup();
    c.calibrate();
    views[0].onCancel();
    eq('cancel click', calMsgs(sent).at(-1), {type: 'calibrate', action: 'cancel'});
    eq('cancel: off, view gone', [c.wanted, views[0].destroyed, sent.at(-1)], [false, true, OFF]);
    eq('cancel: no pending timer', timers.pending.size, 0);
    c.onCalibration({type: 'calibration', event: 'point_done', index: 0});
    eq('messages after cancel ignored', views[0].shown.length, 1);
}
{
    const {c, sent, views} = calSetup();
    c.calibrate();
    c.onConnected(false);
    eq('connection lost ends calibration', [c.calibrating, views[0].destroyed, c.wanted], [false, true, false]);
}
for (const [name, act] of [
    ['panel hidden', c => c.onPanelVisible(false)],
    ['monitors changed', c => c.onMonitorsChanged()],
    ['destroy', c => c.destroy()],
    ['toggle', c => c.toggle()],
]) {
    const {c, sent, views} = calSetup();
    c.calibrate();
    act(c);
    eq(`${name} cancels calibration`, [views[0].destroyed, calMsgs(sent).at(-1)],
        [true, {type: 'calibrate', action: 'cancel'}]);
}
{
    const {c, views} = calSetup();
    c.toggle();
    c.onState('uncalibrated', null);
    eq('uncalibrated right after asking opens calibration', [c.calibrating, views.length], [true, 1]);
}
{
    const {c, views} = calSetup();
    c.toggle();
    c.onState('tracking', null);
    c.onState('uncalibrated', null);
    eq('uncalibrated later does not open calibration', views.length, 0);
}
{
    const {c, views} = calSetup();
    c.toggle();
    c.calibrate();
    c.onState('off', null);
    c.onState('off', null);
    eq('off during calibration does not give up', [c.wanted, c.calibrating], [true, true]);
}
{
    const {c, panel} = calSetup();
    c.toggle();
    c.onState('tracking', null);
    c.calibrate();
    c.onPoint(10, 10);
    c.manualMove();
    eq('no follow / no manual-off while calibrating',
        [panel.calls.filter(x => x[0] === 'follow').length, c.wanted], [0, true]);
}

// ---- autostart, stopOnMove, pauseHidden, pointTime
{
    const panel = new FakePanel();
    const sent = [];
    const views = [];
    const opts = {autostart: true, stopOnMove: false, pauseHidden: false, pointTime: 3.0};
    const c = new GazeController(panel, m => sent.push(m), onCancel => {
        const view = {shown: [], destroyed: false, onCancel, showPoint() {}, destroy() { this.destroyed = true; }};
        views.push(view);
        return view;
    }, new FakeTimers(), () => opts);
    c.onConnected(true);
    eq('autostart sends gaze on', [c.wanted, sent.at(-1)], [true, ON]);
    c.onState('uncalibrated', null);
    eq('autostart never opens calibration alone', [c.calibrating, views.length], [false, 0]);
    c.onState('tracking', null);
    c.manualMove();
    eq('stopOnMove=false keeps tracking', c.wanted, true);
    c.onPanelVisible(false);
    eq('pauseHidden=false keeps gaze on', sent.at(-1), ON);
    c.onPanelVisible(true);
    c.calibrate();
    const startMsg = calMsgs(sent).at(-1);
    eq('custom pointTime sends samples', startMsg.samples, calibrationTiming(3.0).samples);
    c.cancelCalibration();
}

if (failures) {
    print(`gazecontrol: ${failures} failed`);
    System.exit(1);
}
print('gazecontrol: all passed');
