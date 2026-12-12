// Calibration drawn on the invisible layer (never captured), in the panel's
// theme: a translucent veil over the screen (the windows below stay
// visible), the nine points (done ones ticked, pending ones as rings, the
// current one as a target with a progress ring), a "Cancelar calibração"
// button where the dock was, and a card with the instructions and the step.
// The layer actor sits at the primary monitor's origin while this view
// exists (see PanelView.setCalibrating), so positions are monitor coordinates.

import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Pango from 'gi://Pango';
import St from 'gi://St';

import {calibrationPoints} from './gaze.js';
import {SETTLE_MS} from './gazecontrol.js';
import {makeIcon} from './icons.js';
import {glassStyle, parseColor, withAlpha} from './theme.js';

const TARGET = 72;       // current point: ring diameter
const MARK = 16;         // done / pending points
const CARD_WIDTH = 400;
const CARD_OFFSET = 52;  // the card's top, below the screen's centre
const CANCEL_HEIGHT = 36;
// The ring fills over roughly the time a point takes (settle + samples); it
// stops short of full until the engine moves on.
const POINT_MS = SETTLE_MS + 1000;
const RING_MAX = 0.95;
const TICK_MS = 50;

function setSource(cr, css) {
    const c = parseColor(css);
    cr.setSourceRGBA(c.r / 255, c.g / 255, c.b / 255, c.a);
}

export class CalibrationView {
    // cancelRect: {x, y, w, h} of the dock, in monitor coordinates.
    // theme, opacity: the panel's (theme.js).
    constructor(layer, monitor, cancelRect, onCancel, theme, opacity, pointTimeSec = 2.0) {
        this._layer = layer;
        this._monitor = monitor;
        this._theme = theme;
        this._pointMs = Math.round(Math.min(4.0, Math.max(1.0, pointTimeSec)) * 1000);
        this._points = calibrationPoints(monitor);
        this._index = -1;
        this._progress = 0;
        this._started = 0;
        this._tickId = 0;
        const t = theme;

        this._actors = [];
        const add = actor => {
            layer.actor.add_child(actor);
            this._actors.push(actor);
            return actor;
        };

        add(new St.Widget({
            reactive: false,
            width: monitor.width,
            height: monitor.height,
            style: `background-color: ${t.scrim};`,
        }));

        // Done and pending marks, one per point; the current one is hidden
        // under the target.
        this._marks = this._points.map(p => {
            const done = new St.Bin({
                width: MARK,
                height: MARK,
                visible: false,
                child: makeIcon('check', t.onDone, 10),
                style: `border-radius: ${MARK / 2}px; background-color: ${t.done};`,
            });
            const pending = new St.Widget({
                width: MARK,
                height: MARK,
                style: `border-radius: ${MARK / 2}px; border: 2px solid ${t.pending};`,
            });
            for (const a of [done, pending]) {
                a.set_position(Math.round(p.x - MARK / 2), Math.round(p.y - MARK / 2));
                add(a);
            }
            return {done, pending};
        });

        // Current point: glass disc, progress ring, accent dot.
        this._target = add(new St.Widget({width: TARGET, height: TARGET, reactive: false}));
        const disc = new St.Widget({
            width: TARGET - 24,
            height: TARGET - 24,
            style: glassStyle(t, 'dock', opacity, (TARGET - 24) / 2),
        });
        disc.set_position(12, 12);
        this._ring = new St.DrawingArea({width: TARGET, height: TARGET});
        this._ring.connect('repaint', area => this._paintRing(area));
        const dot = new St.Widget({
            width: 12,
            height: 12,
            style: `border-radius: 6px; background-color: ${t.accent}; ` +
                `box-shadow: 0 0 0 4px ${withAlpha(t.accent, 0.2)};`,
        });
        dot.set_position(TARGET / 2 - 6, TARGET / 2 - 6);
        for (const a of [disc, this._ring, dot])
            this._target.add_child(a);

        // Cancel, where the dock was.
        const cancelBox = new St.BoxLayout({style: 'spacing: 8px;', y_align: Clutter.ActorAlign.CENTER});
        cancelBox.add_child(makeIcon('close', t.text, 14));
        cancelBox.add_child(new St.Label({text: 'Cancelar calibração', y_align: Clutter.ActorAlign.CENTER}));
        this._cancel = add(new St.Button({
            child: cancelBox,
            reactive: true,
            can_focus: false,
            accessible_name: 'Cancelar calibração',
            style: `${glassStyle(t, 'dock', opacity, CANCEL_HEIGHT / 2)} height: ${CANCEL_HEIGHT}px; ` +
                `padding: 0 16px 0 12px; color: ${t.text}; font-size: 13px; font-weight: 600;`,
        }));
        this._cancel.connect('clicked', () => onCancel());
        const [, cancelW] = this._cancel.get_preferred_width(-1);
        this._cancel.set_position(
            Math.round(cancelRect.x + (cancelRect.w - cancelW) / 2),
            Math.round(cancelRect.y + (cancelRect.h - CANCEL_HEIGHT) / 2));

        // Instructions and step.
        const title = new St.Label({
            text: 'Olhe para o ponto azul',
            style: `font-size: 17px; font-weight: 700; color: ${t.text};`,
        });
        const secLabel = Number.isInteger(pointTimeSec)
            ? String(pointTimeSec) : pointTimeSec.toFixed(1).replace('.', ',');
        const body = new St.Label({
            text: `Mexa a cabeça como faria numa conversa. Ele passa sozinho em ~${secLabel} s; ` +
                'não precisa apertar nada.',
            style: `font-size: 14px; color: ${t.text2};`,
        });
        body.clutter_text.line_wrap = true;
        body.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        this._step = new St.Label({
            y_align: Clutter.ActorAlign.CENTER,
            style: `font-size: 12px; font-weight: 600; color: ${t.text2}; font-feature-settings: "tnum";`,
        });
        const bars = new St.BoxLayout({x_expand: true, y_align: Clutter.ActorAlign.CENTER, style: 'spacing: 4px;'});
        this._stepBars = this._points.map(() => {
            const bar = new St.Widget({x_expand: true, height: 4});
            bars.add_child(bar);
            return bar;
        });
        const footer = new St.BoxLayout({style: 'spacing: 12px;'});
        footer.add_child(this._step);
        footer.add_child(bars);
        const text = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, style: 'spacing: 4px;'});
        text.add_child(title);
        text.add_child(body);
        this._card = add(new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            reactive: false,
            width: Math.min(CARD_WIDTH, monitor.width - 32),
            style: `${glassStyle(t, 'card', opacity, 24)} padding: 18px 22px; spacing: 12px;`,
        }));
        this._card.add_child(text);
        this._card.add_child(footer);
        this._card.set_position(Math.round((monitor.width - this._card.width) / 2),
            Math.round(monitor.height / 2) + CARD_OFFSET);
    }

    _paintRing(area) {
        const cr = area.get_context();
        const [w, h] = area.get_surface_size();
        const r = Math.min(w, h) / 2 - 3;
        cr.setLineWidth(3);
        cr.setLineCap(1);  // round
        setSource(cr, this._theme.ringTrack);
        cr.arc(w / 2, h / 2, r, 0, 2 * Math.PI);
        cr.stroke();
        if (this._progress > 0) {
            setSource(cr, this._theme.accent);
            const start = -Math.PI / 2;
            cr.arc(w / 2, h / 2, r, start, start + 2 * Math.PI * this._progress);
            cr.stroke();
        }
        cr.$dispose();
    }

    _tick() {
        const elapsed = GLib.get_monotonic_time() / 1000 - this._started;
        this._progress = Math.min(RING_MAX, elapsed / (this._pointMs || POINT_MS));
        this._ring.queue_repaint();
        return this._progress < RING_MAX;
    }

    showPoint(point, index, total) {
        this._index = index;
        this._target.set_position(Math.round(point.x - TARGET / 2), Math.round(point.y - TARGET / 2));
        this._marks.forEach((m, i) => {
            m.done.visible = i < index;
            m.pending.visible = i > index;
        });
        const t = this._theme;
        this._stepBars.forEach((bar, i) => bar.set_style(
            `border-radius: 2px; background-color: ${i <= index ? t.accent : t.stepOff};`));
        this._step.text = `Ponto ${index + 1} de ${total}`;

        this._started = GLib.get_monotonic_time() / 1000;
        this._progress = 0;
        this._ring.queue_repaint();
        if (!this._tickId) {
            this._tickId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, TICK_MS, () => {
                if (this._tick())
                    return GLib.SOURCE_CONTINUE;
                this._tickId = 0;
                return GLib.SOURCE_REMOVE;
            });
        }
    }

    destroy() {
        if (this._tickId) {
            GLib.source_remove(this._tickId);
            this._tickId = 0;
        }
        for (const actor of this._actors)
            actor.destroy();
        this._actors = [];
        this._ring = this._target = this._cancel = this._card = null;
    }
}
