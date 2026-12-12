// Dock + answer card ("liquid glass", dark or light: theme.js), drawn inside
// an InvisibleLayer on the primary monitor (top centre by default). No
// transitions (spec §7.4), except the glide of the voice scrolling.
//
// The dock (at least dock-min-width wide, wider if its contents need it) holds
// configurable items (default order: grip, assistant, status, gaze, capture,
// separator + ask, listen, gear). Warnings and short confirmations show in a
// pill under the dock. The card below has a title row (kind of answer,
// previous / next with a counter) and the text; when there is more text below,
// a fade and a "more below" button sit over its bottom. Everything else lets
// clicks through.
//
// A new answer rises to the top of the view as its text arrives, then the view
// stays put while the rest streams. Otherwise it only moves when the user
// scrolls/jumps, and just after that automatic answers leave it alone.
// Voice scrolling: hearSpeech() gets what the user is saying; follow.js finds
// it in the answer in view, and once that line passes the reading line the
// text glides to keep it there. Scrolling by hand always wins.
// Position and size: see geometry.js (arrow shortcuts move the panel and
// compress it against the screen edges).
//
// Gaze tracking (gazecontrol.js decides when): followGaze() moves the panel
// through an in-memory position, like a drag, without writing GSettings on
// every step; stopFollowing() saves where it ended up. Dragging or moving
// with the arrows while tracking turns tracking off (onGaze('manual-move')).

import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Pango from 'gi://Pango';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {
    CARD_BORDER, CARD_GAP, EDGE, TOAST_GAP, TOAST_HEIGHT,
    cardSpan, chromeHeight, clampGeometry, defaultGeometry, dockMetrics, stepGeometry,
} from './geometry.js';
import {clampToScreen, dockDelta, followGeometry, outsideMargin, smoothGaze, updateDwell} from './gaze.js';
import {Follower, TAU, glide, locate, scrollTarget, splitWords} from './follow.js';
import {t as _t, tr} from './i18n.js';
import {makeIcon, setIcon} from './icons.js';
import {isCodeAnswer, markdownToPango} from './markdown.js';
import {fadeStyle, glassStyle, onColors, resolveTheme, withAlpha} from './theme.js';

const FLUSH_MS = 100;
const SCROLL_STEP = 150;
const READING_MS = 15000;  // after a scroll or jump, automatic answers leave the view alone
const VOICE_MS = 3000;     // same, after reading aloud (partials come every ~0.5 s)
const END_WORDS = 3;       // read up to here from the end, the answer is finished
const GLIDE_MS = 16;       // step of the voice scrolling
const WHEEL_STEP = 60;     // px per wheel notch
const TOUCHPAD_STEP = 25;  // px per unit of touchpad scroll
const OPACITY_STEP = 10;
const CARD_OPACITY_MIN = 40;
const CARD_OPACITY_MAX = 100;
const MOVE_STEP = 40;
const GEOMETRY_KEYS = ['panel-x', 'panel-y', 'panel-width', 'panel-height'];
const DOCK_IDS = ['grip', 'assistant', 'status', 'gaze', 'capture', 'ask', 'listen', 'gear'];
const CARD_HEAD = 48;    // title row; the hairline below makes CARD_HEADER_HEIGHT
const FADE_MAX = 130;    // fade over the bottom of the text when there is more below
const FADE_TOP = 36;     // fade over the top when there is more above
const LINE_HEIGHT = 1.5;
// Card text padding: [top, sides, bottom].
const TEXT_PAD = {
    narrow: [16, 22, 20],
    wide: [18, 24, 20],
};
const LEVEL_BARS = [6, 12, 8];

const DEFAULT_ASSISTANTS = [
    {id: 'mixed', short: 'Mixed', label: 'Mixed', width: 'answer', menu: true,
        descCode: 'assistant.mixed.desc'},
    {id: 'tech-candidate', short: 'Tech', label: 'Tech Candidate', width: 'narrow', menu: true,
        descCode: 'assistant.tech_candidate.desc'},
    {id: 'leetcode', short: 'LeetCode', label: 'LeetCode Assistant', width: 'wide', menu: true,
        descCode: 'assistant.leetcode.desc'},
];

const KIND_LABEL = {ask: 'panel.answer_ask', auto: 'panel.answer_auto'};

// Pill under the dock while gaze tracking is wanted: [tone, text].
const GAZE_TOAST = {
    no_face: ['amber', () => _t('toast.no_face')],
    no_camera: ['red', detail => tr(detail) || _t('toast.no_camera')],
    uncalibrated: ['amber', () => _t('toast.uncalibrated')],
    calibrating: ['blue', () => _t('toast.calibrating')],
};
const GAZE_TONE = {no_face: 'amber', uncalibrated: 'amber', no_camera: 'red'};

const capitalize = s => s ? s[0].toUpperCase() + s.slice(1) : s;
const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);

function normalizeAssistants(list) {
    if (!Array.isArray(list) || !list.length)
        return DEFAULT_ASSISTANTS;
    const out = [];
    for (const a of list) {
        if (!a || typeof a.id !== 'string' || !a.id)
            continue;
        const label = String(a.name ?? a.label ?? a.id);
        out.push({
            id: a.id,
            label,
            short: String(a.short || label.slice(0, 12)),
            desc: String(a.desc ?? ''),
            descCode: a.desc_code ?? null,
            width: a.width === 'narrow' || a.width === 'wide' || a.width === 'answer'
                ? a.width : 'answer',
            menu: a.menu !== false,
        });
    }
    return out.length ? out : DEFAULT_ASSISTANTS;
}

function setMarkup(label, markup, plain) {
    try {
        Pango.parse_markup(markup, -1, '\0');
        label.clutter_text.set_markup(markup);
    } catch {
        label.clutter_text.set_text(plain);
    }
}

function wrapLabel(params = {}) {
    const label = new St.Label(params);
    label.clutter_text.line_wrap = true;
    label.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
    label.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
    return label;
}

function row(params = {}) {
    return new St.BoxLayout({y_align: Clutter.ActorAlign.CENTER, ...params});
}

export class PanelView {
    // handlers: {assistant(id), gaze(action), capture(), action(name), settings()}
    // where action is 'ask' or 'listen' (the dock's buttons).
    constructor(layer, settings, handlers = {}) {
        this._layer = layer;
        this._settings = settings;
        this._handlers = handlers;
        this._capturable = false;
        this._gaze = {status: 'off', detail: null, on: false};
        this._follow = null;  // in-memory {x, y, w, h} (x/y fractional) while following the gaze
        this._gazePoint = null;  // smoothed gaze
        this._gazeTime = 0;
        this._gazeDwell = null;  // {since, ready} while outside margin
        this._flashText = null;
        this._flashTone = 'gray';
        this._flashId = 0;
        this._calibrating = false;
        this._state = {listening: false, mic: true, busy: false, error: null, assistant: 'mixed'};
        this._assistants = DEFAULT_ASSISTANTS;
        this._assistantsKey = JSON.stringify(DEFAULT_ASSISTANTS);
        this._connected = false;
        this._answers = [];  // {id, kind, text, label}
        this._current = null;
        this._flushId = 0;
        this._pendingTop = null;  // answer to bring to the top of the view, until it gets there
        this._deferredAuto = null;  // latest automatic answer waiting for reading aloud to finish
        this._deferredAutoId = 0;
        this._lastScroll = -Infinity;  // when the user last scrolled or jumped (ms)
        this._lastVoice = -Infinity;  // when the user was last heard reading _current (ms)
        this._follower = new Follower();  // where the user is reading aloud in _current
        this._glideId = 0;  // timer, only while the text is gliding
        this._glideValue = 0;  // fractional scroll position
        this._glideTarget = 0;
        this._glideTime = 0;
        this._userVisible = true;
        this._drag = null;  // {start, geom} while the grip is being dragged
        this._grab = null;
        this._wide = false;  // card at CODE_WIDTH (coding answer) instead of the dock's width
        this._menuOpen = false;
        this._view = null;  // what the dock shows, from _refreshDock()
        this._dockRect = null;  // where the dock is, in monitor coordinates
        this._extent = null;  // {x, w}: horizontal span of dock and card together
        this._texts = [];  // [actor, property, key] of the fixed texts, see retranslate()
        this._buttons = [];  // [button, () => style] restyled on hover and theme changes
        this._menuButtons = [];  // assistant rows, rebuilt when assistants change

        this._interface = new Gio.Settings({schema_id: 'org.gnome.desktop.interface'});
        this._theme = this._resolveTheme();

        this._root = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            reactive: false,
        });
        // Dock and the warning pill: centred over the panel's position; only
        // the card below widens for coding answers (see _place).
        this._header = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            reactive: false,
            x_align: Clutter.ActorAlign.START,
        });
        this._buildDock();
        this._buildToast();
        this._buildCard();

        this._header.add_child(this._dock);
        this._header.add_child(this._toast);
        this._root.add_child(this._header);
        this._root.add_child(this._card);
        layer.actor.add_child(this._root);

        this._vadj = this._scroll.vadjustment;
        this._adjIds = [
            this._vadj.connect('notify::upper', () => {
                this._showPendingTop();
                this._refreshOverflow();
            }),
            this._vadj.connect('notify::value', () => this._refreshOverflow()),
            this._vadj.connect('notify::page-size', () => this._refreshOverflow()),
        ];
        // A width change rewraps the text without necessarily changing its
        // height; the content's allocation still changes, so a pending top
        // is applied once the new layout is in place.
        this._contentAllocId = this._content.connect('notify::allocation',
            () => this._showPendingTop());
        this._settingsIds = [
            settings.connect('changed::dock-opacity', () => this._restyle()),
            settings.connect('changed::card-opacity', () => this._restyle()),
            settings.connect('changed::theme', () => this._onThemeChanged()),
            settings.connect('changed::dock-order', () => this._onDockLayoutChanged()),
            settings.connect('changed::dock-hidden', () => this._onDockLayoutChanged()),
            settings.connect('changed::dock-height', () => this._onDockDimsChanged()),
            settings.connect('changed::dock-min-width', () => this._onDockDimsChanged()),
            settings.connect('changed::dock-full-hints', () => this._onHintsChanged()),
            settings.connect('changed::scroll-pointer', () => this._syncScrollPointer()),
            settings.connect('changed::follow-speech', () => this._onFollowChanged()),
            settings.connect('changed::follow-pause', () => this._onFollowChanged()),
            settings.connect('changed::card-more', () => this._refreshOverflow()),
            settings.connect('changed::card-fade', () => this._refreshOverflow()),
            settings.connect('changed::card-width', () => this._refreshWidth()),
            settings.connect('changed::card-font', () => {
                this._restyle();
                this._resizeCard();
            }),
            settings.connect('changed::gaze-warnings', () => this._refreshDock()),
            ...GEOMETRY_KEYS.map(k => settings.connect(`changed::${k}`, () => this._reposition())),
        ];
        this._interfaceId = this._interface.connect('changed::color-scheme',
            () => this._onThemeChanged());
        this._monitorsId = Main.layoutManager.connect('monitors-changed',
            () => this._reposition());

        this._syncScrollPointer();
        this._refreshDock();
    }

    // ---- metrics & dims ---------------------------------------------------

    _metrics() {
        return dockMetrics(this._settings.get_string('dock-height'));
    }

    _dims() {
        const m = this._metrics();
        return {
            dockHeight: m.dockHeight,
            panelWidth: this._settings.get_int('dock-min-width'),
        };
    }

    // ---- building ---------------------------------------------------------

    // Sets a fixed text and remembers it for a language change.
    _tr(actor, property, key) {
        this._texts.push([actor, property, key]);
        actor[property] = _t(key);
        return actor;
    }

    // The interface language changed: same panel, new texts.
    retranslate() {
        for (const [actor, property, key] of this._texts)
            actor[property] = _t(key);
        this._rebuildMenuItems();
        this._refreshDock();
    }

    // A button restyled by style() on every theme change and hover change.
    _button(child, style, onClick, accessibleName = '', bucket = this._buttons) {
        const button = new St.Button({
            child,
            reactive: true,
            can_focus: false,
            track_hover: true,
            y_align: Clutter.ActorAlign.CENTER,
            accessible_name: accessibleName,
        });
        button.connect('clicked', () => onClick());
        button.connect('notify::hover', () => button.set_style(style(button.hover)));
        bucket.push([button, style]);
        return button;
    }

    _buildDock() {
        const m = this._metrics();
        this._dock = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            reactive: false,
            x_align: Clutter.ActorAlign.CENTER,
        });
        this._row = row({height: m.dockHeight - 2 * CARD_BORDER, reactive: false});

        this._gripIcon = makeIcon('grip', this._theme.text3, m.iconSize);
        this._grip = new St.Bin({
            reactive: true,
            track_hover: true,
            width: 18,
            height: m.gripHeight,
            y_align: Clutter.ActorAlign.CENTER,
            child: this._gripIcon,
        });
        this._tr(this._grip, 'accessible_name', 'panel.move');
        this._pan = new Clutter.PanGesture();
        this._pan.set_begin_threshold(0);
        this._pan.connect('recognize', () => this._onDragBegin());
        this._pan.connect('pan-update', () => this._onDragUpdate());
        this._pan.connect('end', () => this._onDragEnd(true));
        this._pan.connect('cancel', () => this._onDragEnd(false));
        this._grip.add_action(this._pan);

        // Assistant: sparkle, short name, chevron.
        this._assistantIcon = makeIcon('sparkle', this._theme.accent, m.smallIcon);
        this._assistantLabel = new St.Label({y_align: Clutter.ActorAlign.CENTER});
        this._assistantChevron = makeIcon('chevron-down', this._theme.text, 10);
        const assistantBox = row({style: 'spacing: 4px;'});
        assistantBox.add_child(this._assistantIcon);
        assistantBox.add_child(this._assistantLabel);
        assistantBox.add_child(this._assistantChevron);
        this._assistantButton = this._button(assistantBox, hover => this._assistantStyle(hover),
            () => this.toggleMenu());

        // Status: dot, text, level bars or a muted mic.
        this._dot = new St.Widget({width: 8, height: 8, y_align: Clutter.ActorAlign.CENTER});
        this._status = new St.Label({y_align: Clutter.ActorAlign.CENTER});
        this._bars = row({style: 'spacing: 2px;'});
        this._barWidgets = LEVEL_BARS.map(h => {
            const bar = new St.Widget({width: 3, height: h, y_align: Clutter.ActorAlign.CENTER});
            this._bars.add_child(bar);
            return bar;
        });
        this._micOff = makeIcon('mic-off', this._theme.text2, 14);
        this._statusBox = row({x_expand: true});
        for (const a of [this._dot, this._status, this._bars, this._micOff])
            this._statusBox.add_child(a);

        this._gazeIcon = makeIcon('target', this._theme.text2, m.iconSize);
        this._gazeButton = this._button(this._gazeIcon, hover => this._toggleStyle('gaze', hover),
            () => this._handlers.gaze?.('toggle'));
        this._tr(this._gazeButton, 'accessible_name', 'panel.gaze');
        this._captureIcon = makeIcon('eye-off', this._theme.text2, m.iconSize);
        this._captureButton = this._button(this._captureIcon,
            hover => this._toggleStyle('capture', hover),
            () => this._handlers.capture?.());
        this._separator = new St.Widget({width: 1, height: m.sepHeight, y_align: Clutter.ActorAlign.CENTER});

        this._askIcon = makeIcon('chat', this._theme.text2, m.smallIcon);
        this._askLabel = new St.Label({y_align: Clutter.ActorAlign.CENTER});
        const askBox = row({style: 'spacing: 4px;'});
        askBox.add_child(this._askIcon);
        askBox.add_child(this._askLabel);
        this._askButton = this._button(askBox, hover => this._pillStyle(hover),
            () => this._handlers.action?.('ask'));
        this._tr(this._askButton, 'accessible_name', 'panel.ask');

        this._listenIcon = makeIcon('mic', this._theme.text2, m.smallIcon);
        this._listenLabel = new St.Label({y_align: Clutter.ActorAlign.CENTER});
        const listenBox = row({style: 'spacing: 4px;'});
        listenBox.add_child(this._listenIcon);
        listenBox.add_child(this._listenLabel);
        this._listenButton = this._button(listenBox,
            hover => this._pillStyle(hover),
            () => this._handlers.action?.('listen'));
        this._tr(this._listenButton, 'accessible_name', 'panel.listen');

        this._gearIcon = makeIcon('gear', this._theme.text2, m.iconSize);
        this._gearButton = this._button(this._gearIcon, hover => this._gearStyle(hover),
            () => this._handlers.settings?.());
        this._tr(this._gearButton, 'accessible_name', 'panel.settings');

        this._dockItems = {
            grip: this._grip,
            assistant: this._assistantButton,
            status: this._statusBox,
            gaze: this._gazeButton,
            capture: this._captureButton,
            ask: this._askButton,
            listen: this._listenButton,
            gear: this._gearButton,
        };
        this._syncHints();
        this._applyDockLayout();

        this._dock.add_child(this._row);
        this._buildMenu();
        this._dock.add_child(this._menu);
    }

    _applyDockLayout() {
        this._row.remove_all_children();
        const saved = this._settings.get_strv('dock-order');
        const order = [];
        for (const id of saved) {
            if (id in this._dockItems && !order.includes(id))
                order.push(id);
        }
        for (const id of DOCK_IDS) {
            if (!order.includes(id))
                order.push(id);
        }
        const hidden = new Set(this._settings.get_strv('dock-hidden'));
        let added = 0;
        for (const id of order) {
            if (hidden.has(id))
                continue;
            if (id === 'ask' && added > 0)
                this._row.add_child(this._separator);
            this._row.add_child(this._dockItems[id]);
            added++;
        }
    }

    _syncHints() {
        const full = this._settings.get_boolean('dock-full-hints');
        this._askLabel.text = full ? '⌃❖↵' : '↵';
        this._listenLabel.text = full ? '⌃❖L' : 'L';
    }

    _onDockLayoutChanged() {
        this._applyDockLayout();
        this._restyle();
        this._place();
        this._resizeCard();
    }

    _onDockDimsChanged() {
        this._restyle();
        this._reposition();
    }

    _onHintsChanged() {
        this._syncHints();
        this._place();
    }

    _syncScrollPointer() {
        this._card.reactive = this._settings.get_boolean('scroll-pointer');
    }

    // The assistant list, inside the dock under its row.
    _buildMenu() {
        this._menu = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            reactive: false,
            visible: false,
        });
        this._menuHairs = [new St.Widget({height: 1}), new St.Widget({height: 1})];
        this._menu.add_child(this._menuHairs[0]);
        this._menuList = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            reactive: false,
            style: 'spacing: 2px;',
        });
        this._menu.add_child(this._menuList);
        this._menuRows = [];
        this._rebuildMenuItems();
        this._menu.add_child(this._menuHairs[1]);

        this._calibrateIcon = makeIcon('target', this._theme.text2, 15);
        this._calibrateLabel = this._tr(new St.Label({y_align: Clutter.ActorAlign.CENTER}),
            'text', 'panel.calibrate');
        const calibrateBox = row({x_expand: true, style: 'spacing: 10px;'});
        calibrateBox.add_child(new St.Bin({width: 16, child: this._calibrateIcon}));
        calibrateBox.add_child(this._calibrateLabel);
        this._calibrateButton = this._button(calibrateBox, hover => this._menuItemStyle(null, hover),
            () => {
                this._setMenuOpen(false);
                this._handlers.gaze?.('calibrate');
            });
        this._tr(this._calibrateButton, 'accessible_name', 'panel.calibrate');
        this._calibrateButton.x_expand = true;
        this._menu.add_child(this._calibrateButton);

        this._menuFooter = row();
        this._menuFooter.add_child(this._tr(new St.Label({x_expand: true}), 'text', 'panel.cycle_assistant'));
        this._menuFooter.add_child(new St.Label({text: '⌃❖A'}));
        this._menu.add_child(this._menuFooter);
    }

    _visibleAssistants() {
        const shown = this._assistants.filter(a => a.menu !== false);
        return shown.length ? shown : this._assistants;
    }

    _rebuildMenuItems() {
        this._menuList.destroy_all_children();
        this._menuRows = [];
        this._menuButtons = [];
        for (const item of this._visibleAssistants()) {
            const check = makeIcon('check', this._theme.accent, 14);
            const checkSlot = new St.Bin({width: 16, height: 20, child: check,
                y_align: Clutter.ActorAlign.START});
            const title = new St.Label({text: item.label});
            const descText = tr({text: item.desc ?? '', code: item.descCode});
            const desc = wrapLabel({text: descText});
            const text = new St.BoxLayout({
                orientation: Clutter.Orientation.VERTICAL,
                x_expand: true,
                style: 'spacing: 2px;',
            });
            text.add_child(title);
            if (descText)
                text.add_child(desc);
            const box = new St.BoxLayout({x_expand: true, style: 'spacing: 10px;'});
            box.add_child(checkSlot);
            box.add_child(text);
            const entry = {id: item.id, check, title, desc};
            entry.button = this._button(box, hover => this._menuItemStyle(entry, hover),
                () => this.selectAssistant(item.id), item.label, this._menuButtons);
            entry.button.x_expand = true;
            this._menuList.add_child(entry.button);
            this._menuRows.push(entry);
        }
    }

    _buildToast() {
        this._toastDot = new St.Widget({width: 6, height: 6, y_align: Clutter.ActorAlign.CENTER});
        this._toastLabel = new St.Label({y_align: Clutter.ActorAlign.CENTER});
        this._toastLabel.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        this._toast = row({
            visible: false,
            reactive: false,
            height: TOAST_HEIGHT,
            x_align: Clutter.ActorAlign.CENTER,
        });
        this._toast.add_child(this._toastDot);
        this._toast.add_child(this._toastLabel);
    }

    _buildCard() {
        this._cardTitle = new St.Label({x_expand: true, y_align: Clutter.ActorAlign.CENTER});
        this._cardTitle.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        this._prevIcon = makeIcon('chevron-left', this._theme.text2, 14);
        this._prevButton = this._button(this._prevIcon, hover => this._navStyle(hover),
            () => this.showPrevious());
        this._tr(this._prevButton, 'accessible_name', 'panel.previous');
        this._counter = new St.Label({y_align: Clutter.ActorAlign.CENTER});
        this._nextIcon = makeIcon('chevron-right', this._theme.text2, 14);
        this._nextButton = this._button(this._nextIcon, hover => this._navStyle(hover),
            () => this.showNext());
        this._tr(this._nextButton, 'accessible_name', 'panel.next');
        this._cardHead = row({height: CARD_HEAD, reactive: false});
        for (const a of [this._cardTitle, this._prevButton, this._counter, this._nextButton])
            this._cardHead.add_child(a);
        this._cardHair = new St.Widget({height: 1});

        this._content = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL});
        this._scroll = new St.ScrollView({
            hscrollbar_policy: St.PolicyType.NEVER,
            vscrollbar_policy: St.PolicyType.NEVER,
            reactive: false,
        });
        this._scroll.set_child(this._content);
        // Overflow cues drawn over the text, so showing them never moves it.
        this._fadeTop = new St.Widget({
            visible: false,
            height: FADE_TOP,
            x_expand: true,
            y_expand: true,
            y_align: Clutter.ActorAlign.START,
        });
        this._fadeBottom = new St.Widget({
            visible: false,
            x_expand: true,
            y_expand: true,
            y_align: Clutter.ActorAlign.END,
        });
        this._moreIcon = makeIcon('arrow-down', this._theme.text, 12);
        this._moreShortcut = new St.Label({text: '⌃❖↓', y_align: Clutter.ActorAlign.CENTER});
        const moreBox = row({style: 'spacing: 8px;'});
        moreBox.add_child(this._moreIcon);
        moreBox.add_child(this._tr(new St.Label({y_align: Clutter.ActorAlign.CENTER}), 'text', 'panel.more'));
        moreBox.add_child(this._moreShortcut);
        this._moreButton = this._button(moreBox, () => this._moreStyle(),
            () => this.scroll(1));
        this._tr(this._moreButton, 'accessible_name', 'panel.more_tip');
        this._moreButton.set({
            visible: false,
            x_expand: true,
            y_expand: true,
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.END,
        });
        this._body = new St.Widget({layout_manager: new Clutter.BinLayout(), reactive: false});
        for (const a of [this._scroll, this._fadeTop, this._fadeBottom, this._moreButton])
            this._body.add_child(a);

        // Reactive when scroll-pointer is on so the mouse wheel reaches it.
        this._card = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            reactive: true,
            visible: false,
            x_align: Clutter.ActorAlign.START,
        });
        this._card.connect('scroll-event', (_card, event) => this._onWheel(event));
        this._card.add_child(this._cardHead);
        this._card.add_child(this._cardHair);
        this._card.add_child(this._body);
    }

    // ---- engine state -----------------------------------------------------

    setState(state) {
        if (state.assistants) {
            const next = normalizeAssistants(state.assistants);
            const key = JSON.stringify(next);
            if (key !== this._assistantsKey) {
                this._assistants = next;
                this._assistantsKey = key;
                this._rebuildMenuItems();
            }
        }
        this._state = {...this._state, ...state};
        this._refreshDock();
        this._refreshWidth();
    }

    setConnected(connected) {
        this._connected = connected;
        this._refreshDock();
    }

    selectAssistant(id) {
        if (!this._assistants.some(a => a.id === id))
            return;
        this._state = {...this._state, assistant: id};
        this._menuOpen = false;
        this._menu.visible = false;
        this._refreshDock();
        this._refreshWidth();
        this._handlers.assistant?.(id);
    }

    cycleAssistant() {
        const list = this._visibleAssistants();
        const idx = list.findIndex(a => a.id === this._state.assistant);
        const next = list[(idx + 1) % list.length];
        if (next)
            this.selectAssistant(next.id);
    }

    toggleMenu() {
        this._setMenuOpen(!this._menuOpen);
    }

    _setMenuOpen(open) {
        if (open === this._menuOpen)
            return;
        this._menuOpen = open;
        this._menu.visible = open;
        this._restyle();
        this._place();
        this._resizeCard();
    }

    // What the dock and the pill under it show; then restyles and relayouts.
    _refreshDock() {
        const st = this._state;
        const assistant = this._assistants.find(a => a.id === st.assistant) ?? this._assistants[0];
        const gaze = this._gaze;
        const connected = this._connected;

        let tone, text;
        if (!connected || st.error)
            [tone, text] = ['red', _t('panel.status_error')];
        else if (st.busy)
            [tone, text] = ['blue', _t('panel.status_busy')];
        else if (st.listening)
            [tone, text] = ['amber', _t(st.mic ? 'panel.status_listening' : 'panel.status_muted')];
        else
            [tone, text] = ['gray', _t('panel.status_idle')];

        let toast = null;
        const showGazeWarnings = this._settings.get_boolean('gaze-warnings');
        const gazeToast = gaze.on && connected && showGazeWarnings ? GAZE_TOAST[gaze.status] : null;
        if (this._flashText)
            toast = [this._flashTone, this._flashText];
        else if (!connected)
            toast = ['red', _t('toast.disconnected')];
        else if (gazeToast)
            toast = [gazeToast[0], gazeToast[1](gaze.detail)];
        else if (st.error)
            toast = ['red', tr(st.error)];

        this._view = {
            assistant,
            tone,
            text,
            bars: connected && !st.error && !st.busy && st.listening && st.mic,
            micOff: connected && !st.mic,
            gazeTone: gaze.on ? GAZE_TONE[gaze.status] ?? 'green' : null,
            toast: toast ? {tone: toast[0], text: capitalize(toast[1])} : null,
        };

        this._assistantLabel.text = assistant.short;
        this._assistantButton.accessible_name =
            _t('panel.current_assistant', {name: assistant.label});
        this._status.text = text;
        this._bars.visible = this._view.bars;
        this._micOff.visible = this._view.micOff;
        this._captureButton.accessible_name =
            _t(this._capturable ? 'panel.capture_on' : 'panel.capture_off');
        this._toast.visible = Boolean(this._view.toast) && !this._calibrating;
        this._toastLabel.text = this._view.toast?.text ?? '';
        this._refreshCardHead();
        this._restyle();
        this._place();
        this._resizeCard();
    }

    // ---- capture ----------------------------------------------------------

    // Only the button and the dock's outline; the extension switches the layer itself.
    setCapturable(on) {
        this._capturable = Boolean(on);
        this._refreshDock();
    }

    // ---- gaze -------------------------------------------------------------

    setGaze(status, detail, on) {
        this._gaze = {status, detail, on: Boolean(on)};
        this._refreshDock();
    }

    // tone: gray, amber, blue, red or green (the pill's dot).
    flash(text, ms, tone = 'gray') {
        if (this._flashId)
            GLib.source_remove(this._flashId);
        this._flashText = text;
        this._flashTone = tone;
        this._flashId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, ms, () => {
            this._flashId = 0;
            this._flashText = null;
            this._refreshDock();
            return GLib.SOURCE_REMOVE;
        });
        this._refreshDock();
    }

    monitorSize() {
        const m = this._monitor();
        return m ? {width: m.width, height: m.height} : null;
    }

    get userVisible() {
        return this._userVisible;
    }

    get theme() {
        return this._theme;
    }

    get dockOpacity() {
        return this._settings.get_int('dock-opacity');
    }

    get cardOpacity() {
        return this._settings.get_int('card-opacity');
    }

    get opacity() {
        return this.dockOpacity;
    }

    // The dock's rectangle in monitor coordinates (where the calibration's
    // cancel button goes).
    barRect() {
        if (!this._dockRect)
            this._place();
        const g = this._geometry();
        return this._dockRect ?? {x: g.x, y: g.y, w: g.w, h: this._dims().dockHeight};
    }

    get layer() {
        return this._layer;
    }

    // While calibrating, the panel is hidden and the layer covers the whole
    // primary monitor from its origin, for the calibration view to draw on.
    setCalibrating(on) {
        if (on === this._calibrating)
            return;
        this._calibrating = on;
        this._menuOpen = false;
        this._menu.visible = false;
        this._root.visible = !on;
        this._refreshDock();
        this._reposition();
    }

    // One gaze point from the engine, in px of the primary monitor.
    followGaze(x, y) {
        const m = this._monitor();
        if (!m || this._drag || !this._userVisible || this._calibrating)
            return;
        const dims = this._dims();
        const now = GLib.get_monotonic_time() / 1000;
        const dt = this._gazeTime ? now - this._gazeTime : 0;
        this._gazeTime = now;
        this._gazePoint = smoothGaze(this._gazePoint, clampToScreen({x, y}, m), dt);

        const g = this._geometry();
        const extent = this._extent ?? cardSpan(g, m, this._wide);
        const rect = {x: extent.x, y: g.y, w: extent.w, h: Math.max(this._root.height, dims.dockHeight)};
        const margin = this._settings.get_int('gaze-margin');
        const dwellMs = Math.round(this._settings.get_double('gaze-dwell') * 1000);
        const glide = this._settings.get_string('gaze-glide');
        const outside = outsideMargin(this._gazePoint, rect, margin);
        this._gazeDwell = updateDwell(this._gazeDwell, outside, now, dwellMs);
        if (!this._gazeDwell.ready)
            return;
        const {dx, dy} = dockDelta(this._gazePoint, rect, dt, margin, glide);
        if (dx === 0 && dy === 0)
            return;
        this._follow = followGeometry(this._follow, g, dx, dy, m, dims);
        const next = this._geometry();
        if (next.x === g.x && next.y === g.y && next.h === g.h)
            return;
        this._place();
        this._resizeCard();
    }

    // Saves the position reached while following, and forgets the smoothing.
    stopFollowing() {
        this._gazePoint = null;
        this._gazeTime = 0;
        this._gazeDwell = null;
        if (!this._follow)
            return;
        const g = this._geometry();
        this._follow = null;
        this._saveGeometry(g);
    }

    // ---- answers ----------------------------------------------------------

    startAnswer(id, kind) {
        const label = wrapLabel({x_expand: true});
        this._content.add_child(label);
        const answer = {id, kind, text: '', label};
        const wasLatest = this._current !== null &&
            this._current === this._answers[this._answers.length - 1];
        this._answers.push(answer);
        this._styleAnswer(answer);
        this._card.visible = true;
        // A new answer is brought into view, except an automatic one while the
        // user is reading (scrolled/jumped or reading aloud): then the counter
        // and the "more below" cue show it. When blocked only by reading aloud
        // on the latest answer, advance automatically once reading finishes or
        // pauses.
        if (kind === 'ask' || this._answers.length === 1 || !this._isReading()) {
            this._activateAnswer(answer, false);
        } else if (kind === 'auto' && (wasLatest || this._deferredAuto !== null) &&
                !this._isManualScroll()) {
            this._deferredAuto = answer;
            this._scheduleDeferredAuto();
        }
        this._refreshCardHead();
        this._restyleNav();
        this._flush();
    }

    _activateAnswer(answer, apply = true) {
        this._clearDeferredAuto();
        this._current = answer;
        this._pendingTop = answer;
        this._stopGlide();
        this._follower.reset();
        this._lastVoice = -Infinity;
        if (!apply)
            return;
        this._refreshCardHead();
        this._restyleNav();
        this._refreshWidth();
        this._showPendingTop();
    }

    _clearDeferredAuto() {
        this._deferredAuto = null;
        if (this._deferredAutoId) {
            GLib.source_remove(this._deferredAutoId);
            this._deferredAutoId = 0;
        }
    }

    _scheduleDeferredAuto() {
        if (this._deferredAutoId) {
            GLib.source_remove(this._deferredAutoId);
            this._deferredAutoId = 0;
        }
        if (!this._deferredAuto)
            return;
        const now = GLib.get_monotonic_time() / 1000;
        const wait = Math.max(50, Math.ceil(VOICE_MS - (now - this._lastVoice)));
        this._deferredAutoId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, wait, () => {
            this._deferredAutoId = 0;
            const next = this._deferredAuto;
            if (!next || this._isReading()) {
                if (next && !this._isManualScroll())
                    this._scheduleDeferredAuto();
                return GLib.SOURCE_REMOVE;
            }
            this._activateAnswer(next);
            return GLib.SOURCE_REMOVE;
        });
    }

    appendDelta(id, text) {
        const answer = this._answers.find(a => a.id === id);
        if (!answer)
            return;
        answer.text += text;
        if (!this._flushId) {
            this._flushId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, FLUSH_MS, () => {
                this._flushId = 0;
                this._flush();
                return GLib.SOURCE_REMOVE;
            });
        }
    }

    endAnswer(id) {
        if (this._answers.some(a => a.id === id))
            this._flush();
    }

    _markdownStyle() {
        const t = this._theme;
        return {accent: t.accent, codeBg: t.codeInline, codeText: t.codeText};
    }

    _render(answer) {
        const body = answer.text || (answer.kind === 'ask' ? '…' : '');
        const markup = markdownToPango(body, this._markdownStyle());
        setMarkup(answer.label, `<span line_height="${LINE_HEIGHT}">${markup}</span>`, body);
        answer.rendered = answer.text;
    }

    _flush() {
        for (const a of this._answers) {
            if (a.rendered !== a.text)
                this._render(a);
        }
        this._resizeCard();
        this._refreshWidth();
    }

    _styleAnswer(answer) {
        answer.label.set_style(this._answers.indexOf(answer) > 0
            ? `padding-top: 14px; margin-top: 14px; border-top: 1px solid ${this._theme.hair};`
            : '');
    }

    _refreshCardHead() {
        const n = this._answers.length;
        const index = Math.max(0, this._answers.indexOf(this._current));
        const answer = this._current ?? this._answers[n - 1];
        let title = _t(KIND_LABEL[answer?.kind] ?? 'panel.answer');
        if (this._wide)
            title += ` · ${this._view?.assistant.label ?? ''}`;
        this._cardTitle.text = title;
        this._counter.text = n ? `${index + 1} / ${n}` : '';
        this._canPrev = n > 0 && index > 0;
        this._canNext = n > 0 && index < n - 1;
    }

    // ---- card width -------------------------------------------------------

    _wantWide() {
        const pref = this._settings.get_string('card-width');
        if (pref === 'narrow')
            return false;
        if (pref === 'wide')
            return true;
        const asst = this._assistants.find(a => a.id === this._state.assistant);
        if (asst?.width === 'narrow')
            return false;
        if (asst?.width === 'wide')
            return true;
        if (!this._current)
            return false;
        return isCodeAnswer(this._current.text) ?? this._wide;
    }

    _refreshWidth() {
        const wide = this._wantWide();
        if (wide === this._wide)
            return;
        this._wide = wide;
        // Rewrapping moves every answer's position: keep the answer in view
        // anchored at its top once the new layout is in place.
        if (this._current)
            this._pendingTop = this._current;
        this._refreshCardHead();
        this._restyle();
        this._reposition();
    }

    // ---- navigation -------------------------------------------------------

    scroll(direction) {
        this._scrollBy(direction * SCROLL_STEP);
    }

    _isManualScroll(now = GLib.get_monotonic_time() / 1000) {
        return now - this._lastScroll < READING_MS;
    }

    _isReading() {
        if (!this._current)
            return false;
        const now = GLib.get_monotonic_time() / 1000;
        if (this._isManualScroll(now))
            return true;
        return now - this._lastVoice < VOICE_MS &&
            this._follower.pos < this._words().length - END_WORDS;
    }

    _scrollBy(px) {
        this._pendingTop = null;
        this._clearDeferredAuto();
        this._stopGlide();
        this._lastScroll = GLib.get_monotonic_time() / 1000;
        if (this._settings.get_boolean('follow-pause'))
            this._follower.pause();
        else
            this._follower.release(this._lastScroll);
        const adj = this._vadj;
        adj.value = Math.max(adj.lower, Math.min(adj.value + px, adj.upper - adj.page_size));
    }

    // Mouse wheel or touchpad over the card.
    _onWheel(event) {
        if (!this._settings.get_boolean('scroll-pointer'))
            return Clutter.EVENT_PROPAGATE;
        // Each movement may come twice, as a smooth event and as an emulated
        // wheel notch: only the original counts.
        if (event.get_flags() & Clutter.EventFlags.FLAG_POINTER_EMULATED)
            return Clutter.EVENT_STOP;
        switch (event.get_scroll_direction()) {
        case Clutter.ScrollDirection.UP:
            this._scrollBy(-WHEEL_STEP);
            break;
        case Clutter.ScrollDirection.DOWN:
            this._scrollBy(WHEEL_STEP);
            break;
        case Clutter.ScrollDirection.SMOOTH: {
            const [, dy] = event.get_scroll_delta();
            const wheel = event.get_scroll_source() === Clutter.ScrollSource.WHEEL;
            if (dy)
                this._scrollBy(dy * (wheel ? WHEEL_STEP : TOUCHPAD_STEP));
            break;
        }
        }
        return Clutter.EVENT_STOP;
    }

    showPrevious() {
        this._jump(-1);
    }

    showNext() {
        this._jump(1);
    }

    _jump(step) {
        if (!this._answers.length)
            return;
        const index = Math.max(0, Math.min(this._answers.indexOf(this._current) + step,
            this._answers.length - 1));
        this._current = this._answers[index];
        this._pendingTop = null;
        this._clearDeferredAuto();
        this._lastScroll = GLib.get_monotonic_time() / 1000;
        this._follower.release(this._lastScroll);
        this._refreshCardHead();
        this._restyleNav();
        this._refreshWidth();  // on a width change, the top is shown after relayout
        if (!this._pendingTop)
            this._showTop(this._current);
    }

    // Scrolls to the answer's top, or as near as the text below it allows.
    // Returns whether the top was reached.
    _showTop(answer) {
        this._stopGlide();
        const adj = this._vadj;
        const top = answer === this._answers[0] ? adj.lower : answer.label.y;
        const max = Math.max(adj.lower, adj.upper - adj.page_size);
        adj.value = Math.min(top, max);
        return top <= max;
    }

    // Runs when the content height changes (after layout, so label.y is
    // valid). A new answer starts too short to reach the top of the view: it
    // rises as its text arrives, then the view stays put.
    _showPendingTop() {
        const answer = this._pendingTop;
        if (!answer || !answer.label.has_allocation())
            return;
        if (this._showTop(answer))
            this._pendingTop = null;
    }

    // ---- voice scrolling --------------------------------------------------

    // The last words of what the user is saying, about twice a second.
    hearSpeech(text) {
        if (!this._current || !this._settings.get_boolean('follow-speech'))
            return;
        const now = GLib.get_monotonic_time() / 1000;
        const visible = () => this._visibleWords();
        const words = this._words();
        if (this._follower.paused) {
            if (this._follower.isReading(words, text, visible)) {
                this._lastVoice = now;
                if (this._deferredAuto)
                    this._scheduleDeferredAuto();
                return;
            }
            this._tryJumpToDeferred(text, now);
            return;
        }
        if (this._follower.hear(words, text, now, visible) === null) {
            this._tryJumpToDeferred(text, now);
            return;
        }
        this._lastVoice = now;
        if (this._follower.pos >= words.length - END_WORDS) {
            this._lastScroll = -Infinity;
            if (this._deferredAuto) {
                this._activateAnswer(this._deferredAuto);
                return;
            }
        } else if (this._deferredAuto) {
            this._scheduleDeferredAuto();
        }
        if (!this._pendingTop)
            this._glideToWord(this._follower.pos);
    }

    _tryJumpToDeferred(text, now) {
        const next = this._deferredAuto;
        if (!next)
            return;
        const nextWords = this._words(next);
        if (nextWords.length < 3)
            return;
        const found = locate(nextWords, -1, text, {first: 0, last: Math.min(nextWords.length - 1, 24)});
        if (found === null)
            return;
        this._activateAnswer(next);
        this._follower.pos = found;
        this._lastVoice = now;
        if (!this._pendingTop)
            this._glideToWord(found);
    }

    // Words of an answer (the one in view by default), as rendered.
    _words(answer = this._current) {
        if (!answer)
            return [];
        const text = answer.label.clutter_text.get_text();
        if (answer.wordsText !== text) {
            answer.wordsText = text;
            answer.words = splitWords(text);
        }
        return answer.words;
    }

    // Line holding a word, in the coordinates of the scrolled content.
    _wordLine(index) {
        const {label} = this._current;
        const text = label.clutter_text;
        const [, , y, height] = text.position_to_coords(this._words()[index].start);
        return {y: label.y + text.y + y, height};
    }

    // First and last word whose line is entirely in view, or null.
    _visibleWords() {
        const top = this._vadj.value;
        const bottom = top + this._vadj.page_size;
        let first = -1, last = -1;
        for (let i = 0; i < this._words().length; i++) {
            const {y, height} = this._wordLine(i);
            if (y + height > bottom)
                break;
            if (y >= top) {
                first = first < 0 ? i : first;
                last = i;
            }
        }
        return first < 0 ? null : {first, last};
    }

    _glideToWord(index) {
        const adj = this._vadj;
        const target = scrollTarget({
            ...this._wordLine(index),
            value: this._glideId ? this._glideTarget : adj.value,
            page: adj.page_size,
            upper: adj.upper,
            percent: this._settings.get_int('reading-line'),
        });
        this._glideTarget = target;
        if (this._glideId || target === adj.value)
            return;
        this._glideValue = adj.value;
        this._glideTime = GLib.get_monotonic_time() / 1000;
        this._glideId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, GLIDE_MS, () => this._glideStep());
    }

    _glideStep() {
        const now = GLib.get_monotonic_time() / 1000;
        const tau = TAU[this._settings.get_string('follow-smoothness')] ?? TAU.normal;
        this._glideValue = glide(this._glideValue, this._glideTarget, now - this._glideTime, tau);
        this._glideTime = now;
        this._vadj.value = this._glideValue;
        if (this._glideValue !== this._glideTarget)
            return GLib.SOURCE_CONTINUE;
        this._glideId = 0;
        return GLib.SOURCE_REMOVE;
    }

    _stopGlide() {
        if (this._glideId)
            GLib.source_remove(this._glideId);
        this._glideId = 0;
    }

    // Either way, a voice paused by an earlier scroll may follow again at once.
    _onFollowChanged() {
        this._stopGlide();
        if (!this._settings.get_boolean('follow-speech'))
            this._clearDeferredAuto();
        this._follower.release(-Infinity);
    }

    _refreshOverflow() {
        const adj = this._vadj;
        const above = adj.value > adj.lower + 1;
        const below = adj.value + adj.page_size < adj.upper - 1;
        const showFade = this._settings.get_boolean('card-fade');
        const showMore = this._settings.get_boolean('card-more');
        this._fadeTop.visible = above && showFade;
        this._fadeBottom.visible = below && showFade;
        this._moreButton.visible = below && showMore;
    }

    clear() {
        if (this._flushId) {
            GLib.source_remove(this._flushId);
            this._flushId = 0;
        }
        this._stopGlide();
        this._clearDeferredAuto();
        this._follower.reset();
        this._lastVoice = -Infinity;
        this._content.destroy_all_children();
        this._answers = [];
        this._current = null;
        this._pendingTop = null;
        this._card.visible = false;
        this._refreshCardHead();
        this._refreshWidth();
    }

    // ---- panel controls ---------------------------------------------------

    toggleVisible() {
        this._userVisible = !this._userVisible;
        this._layer.setVisible(this._userVisible && Boolean(this._monitor()));
    }

    adjustOpacity(delta) {
        const value = clamp(this._settings.get_int('card-opacity') + delta * OPACITY_STEP,
            CARD_OPACITY_MIN, CARD_OPACITY_MAX);
        this._settings.set_int('card-opacity', value);
    }

    // dx, dy: -1, 0 or 1. Moves; against a screen edge, compresses instead.
    move(dx, dy) {
        const m = this._monitor();
        if (!m || this._drag || this._calibrating)
            return;
        this._handlers.gaze?.('manual-move');
        this._saveGeometry(stepGeometry(this._geometry(), dx, dy, m, MOVE_STEP, this._dims()));
    }

    // ---- drag (grip) ------------------------------------------------------

    _onDragBegin() {
        if (!this._monitor() || this._calibrating)
            return;
        this._handlers.gaze?.('manual-move');
        const start = this._geometry();
        this._drag = {start, geom: start};
        this._grab = global.stage.grab(this._grip);
    }

    _onDragUpdate() {
        if (!this._drag)
            return;
        const begin = this._pan.get_begin_centroid_abs();
        const now = this._pan.get_centroid_abs();
        const {start} = this._drag;
        // Dragging only moves; the size stays.
        this._drag.geom = clampGeometry(
            {...start, x: start.x + now.x - begin.x, y: start.y + now.y - begin.y},
            this._monitor(), this._dims());
        this._place();
    }

    _onDragEnd(commit) {
        if (this._grab) {
            this._grab.dismiss();
            this._grab = null;
        }
        const drag = this._drag;
        this._drag = null;
        if (drag && commit)
            this._saveGeometry(drag.geom);  // once on release, not on every motion
        else
            this._reposition();
    }

    // ---- theme and styles -------------------------------------------------

    _resolveTheme() {
        return resolveTheme(this._settings.get_string('theme'),
            this._interface.get_string('color-scheme'));
    }

    _onThemeChanged() {
        this._theme = this._resolveTheme();
        for (const a of this._answers) {
            this._styleAnswer(a);
            this._render(a);
        }
        this._restyle();
    }

    _assistantStyle(hover) {
        const t = this._theme;
        const m = this._metrics();
        const [bg, border] = this._menuOpen ? [t.sel, t.selBorder] : [hover ? t.btnHover : t.btn, t.btnBorder];
        const r = Math.round(m.asstHeight / 2);
        return `height: ${m.asstHeight}px; padding: 0 7px 0 8px; border-radius: ${r}px; ` +
            `background-color: ${bg}; border: 1px solid ${border}; color: ${t.text}; ` +
            `font-size: ${m.fontSize}px; font-weight: 600;`;
    }

    // Round toggles; "on" takes the colour of what it reports.
    _toggleStyle(which, hover) {
        const t = this._theme;
        const m = this._metrics();
        const tone = which === 'gaze' ? this._view?.gazeTone : this._capturable ? 'red' : null;
        const c = tone ? onColors(t.status[tone]) : {bg: hover ? t.btnHover : t.btn, border: t.btnBorder};
        const bg = tone && hover ? withAlpha(t.status[tone], 0.25) : c.bg;
        const r = Math.round(m.btnSize / 2);
        return `width: ${m.btnSize}px; height: ${m.btnSize}px; border-radius: ${r}px; padding: 0; ` +
            `background-color: ${bg}; border: 1px solid ${c.border};`;
    }

    _gearStyle(hover) {
        const t = this._theme;
        const m = this._metrics();
        const r = Math.round(m.btnSize / 2);
        const bg = hover ? t.btnHover : 'transparent';
        const border = hover ? t.btnBorder : 'transparent';
        return `width: ${m.btnSize}px; height: ${m.btnSize}px; border-radius: ${r}px; padding: 0; ` +
            `background-color: ${bg}; border: 1px solid ${border};`;
    }

    _pillStyle(hover) {
        const t = this._theme;
        const m = this._metrics();
        const r = Math.round(m.btnSize / 2);
        return `height: ${m.btnSize}px; padding: 0 8px; border-radius: ${r}px; ` +
            `background-color: ${hover ? t.btnHover : t.btn}; border: 1px solid ${t.btnBorder}; ` +
            `color: ${t.text2}; font-size: ${m.fontSize}px; font-weight: 600;`;
    }

    _menuItemStyle(entry, hover) {
        const t = this._theme;
        const checked = entry && entry.id === this._state.assistant;
        const bg = checked ? t.sel : hover ? t.btn : 'transparent';
        const pad = entry ? 'padding: 8px 12px 8px 10px;' : 'height: 40px; padding: 0 12px 0 10px;';
        return `${pad} border-radius: 16px; background-color: ${bg}; color: ${t.text};`;
    }

    _navStyle(hover) {
        const t = this._theme;
        return `width: 28px; height: 28px; border-radius: 14px; padding: 0; ` +
            `background-color: ${hover ? t.btn : 'transparent'};`;
    }

    _moreStyle() {
        const t = this._theme;
        return `${glassStyle(t, 'dock', this.dockOpacity, 15)} box-shadow: ${t.shadowSm}; ` +
            `height: 30px; padding: 0 12px 0 10px; margin-bottom: 14px; ` +
            `color: ${t.text}; font-size: 12px; font-weight: 600;`;
    }

    _restyleNav() {
        const t = this._theme;
        setIcon(this._prevIcon, 'chevron-left', this._canPrev ? t.text2 : t.text3);
        setIcon(this._nextIcon, 'chevron-right', this._canNext ? t.text2 : t.text3);
    }

    _restyle() {
        const t = this._theme;
        const view = this._view;
        if (!view)
            return;
        const m = this._metrics();
        const dockOpacity = this.dockOpacity;
        const cardOpacity = this.cardOpacity;
        const s = t.status;
        const dockRadius = Math.round(m.dockHeight / 2);

        this._row.height = m.dockHeight - 2 * CARD_BORDER;
        this._grip.height = m.gripHeight;
        this._separator.height = m.sepHeight;
        this._gripIcon.icon_size = m.iconSize;
        this._assistantIcon.icon_size = m.smallIcon;
        this._gazeIcon.icon_size = m.iconSize;
        this._captureIcon.icon_size = m.iconSize;
        this._askIcon.icon_size = m.smallIcon;
        this._listenIcon.icon_size = m.smallIcon;
        this._gearIcon.icon_size = m.iconSize;

        // Dock: glass (a little more opaque with the list open); a red outline
        // while it is visible to capture.
        this._dock.set_style(glassStyle(t, this._menuOpen ? 'open' : 'dock', dockOpacity, dockRadius,
            this._capturable ? s.red : null));
        this._row.set_style('spacing: 3px; padding: 0 5px 0 4px;');
        this._grip.set_style(`border-radius: 9px; background-color: ${this._grip.hover ? t.btn : 'transparent'};`);
        setIcon(this._gripIcon, 'grip', t.text3);
        setIcon(this._assistantIcon, 'sparkle', t.accent);
        setIcon(this._assistantChevron, this._menuOpen ? 'chevron-up' : 'chevron-down',
            withAlpha(t.text, 0.7));

        const dot = s[view.tone];
        this._statusBox.set_style('spacing: 7px; padding: 0 8px 0 4px;');
        this._dot.set_style(`border-radius: 4px; background-color: ${dot}; ` +
            `box-shadow: 0 0 0 3px ${withAlpha(dot, 0.2)};`);
        this._status.set_style(`color: ${t.text}; font-size: ${m.statusSize}px; font-weight: 600;`);
        for (const bar of this._barWidgets)
            bar.set_style(`border-radius: 1.5px; background-color: ${s.amber};`);
        setIcon(this._micOff, 'mic-off', view.micOff && this._state.listening ? s.amber : t.text2);

        setIcon(this._gazeIcon, 'target', view.gazeTone ? s[view.gazeTone] : t.text2);
        setIcon(this._captureIcon, this._capturable ? 'eye' : 'eye-off',
            this._capturable ? s.red : t.text2);
        this._separator.set_style(`background-color: ${t.hair}; margin: 0 1px;`);
        setIcon(this._askIcon, 'chat', t.text2);
        setIcon(this._listenIcon, 'mic', t.text2);
        setIcon(this._gearIcon, 'gear', t.text2);

        // Assistant list.
        this._menu.set_style('padding: 2px 6px 8px; spacing: 2px;');
        this._menuHairs[0].set_style(`background-color: ${t.hair}; margin: 0 10px 6px;`);
        this._menuHairs[1].set_style(`background-color: ${t.hair}; margin: 4px 10px;`);
        for (const r of this._menuRows) {
            const checked = r.id === this._state.assistant;
            r.check.visible = checked;
            setIcon(r.check, 'check', t.accent);
            r.title.set_style(`font-size: 14px; font-weight: 600; color: ${t.text};`);
            r.desc.set_style(`font-size: 12px; color: ${t.text2};`);
        }
        setIcon(this._calibrateIcon, 'target', t.text2);
        this._calibrateLabel.set_style(`font-size: 14px; font-weight: 600; color: ${t.text};`);
        this._menuFooter.set_style(`padding: 4px 12px 2px 36px; font-size: 12px; color: ${t.text2};`);
        this._menuFooter.get_last_child().set_style('font-weight: 600;');

        // Pill under the dock.
        const toastTone = view.toast ? s[view.toast.tone] ?? s.gray : s.gray;
        this._toast.set_style(`${glassStyle(t, 'dock', dockOpacity, 13)} box-shadow: ${t.shadowSm}; ` +
            `padding: 0 11px 0 9px; spacing: 7px; margin-top: ${TOAST_GAP}px;`);
        this._toastDot.set_style(`border-radius: 3px; background-color: ${toastTone};`);
        this._toastLabel.set_style(`color: ${t.text}; font-size: 12px; font-weight: 600;`);

        // Card.
        const [pt, px, pb] = this._wide ? TEXT_PAD.wide : TEXT_PAD.narrow;
        const baseFont = this._settings.get_int('card-font');
        const fontSize = this._wide ? baseFont : baseFont + 2;
        this._card.set_style(`${glassStyle(t, 'card', cardOpacity, 24)} margin-top: ${CARD_GAP}px;`);
        this._cardHead.set_style('padding: 0 8px 0 18px; spacing: 8px;');
        this._cardTitle.set_style(`color: ${t.text2}; font-size: 12px; font-weight: 600;`);
        this._counter.set_style(`color: ${t.text2}; font-size: 12px; font-weight: 600; ` +
            'font-feature-settings: "tnum";');
        this._restyleNav();
        this._cardHair.set_style(`background-color: ${t.hair};`);
        this._content.set_style(`color: ${t.text}; font-size: ${fontSize}px; ` +
            `padding: ${pt}px ${px}px ${pb}px;`);
        this._fadeTop.set_style(fadeStyle(t, cardOpacity, false));
        this._fadeBottom.set_style(`${fadeStyle(t, cardOpacity, true)} border-radius: 0 0 23px 23px;`);
        setIcon(this._moreIcon, 'arrow-down', t.text);
        this._moreShortcut.set_style(`font-size: 11px; color: ${t.text2};`);

        for (const [button, style] of this._buttons)
            button.set_style(style(button.hover));
        for (const [button, style] of this._menuButtons)
            button.set_style(style(button.hover));
    }

    // ---- layout -----------------------------------------------------------

    _monitor() {
        return Main.layoutManager.primaryMonitor;
    }

    // Saved geometry, or the default for any unset (-1) value, clamped to the
    // current monitor.
    _geometry() {
        if (this._drag)
            return this._drag.geom;
        const m = this._monitor();
        const dims = this._dims();
        if (this._follow)
            return clampGeometry(this._follow, m, dims);
        const d = defaultGeometry(m, dims);
        const [x, y, w, h] = GEOMETRY_KEYS.map(k => this._settings.get_int(k));
        return clampGeometry({
            x: x < 0 ? d.x : x,
            y: y < 0 ? d.y : y,
            w: w <= 0 ? d.w : w,
            h: h <= 0 ? d.h : h,
        }, m, dims);
    }

    _saveGeometry(g) {
        // Delay/apply: one write, so 'changed' handlers see a consistent geometry.
        this._settings.delay();
        this._settings.set_int('panel-x', g.x);
        this._settings.set_int('panel-y', g.y);
        this._settings.set_int('panel-width', g.w);
        this._settings.set_int('panel-height', g.h);
        this._settings.apply();
        this._reposition();
    }

    _resizeCard() {
        const m = this._monitor();
        if (!m)
            return;
        const dims = this._dims();
        const chromeH = chromeHeight(dims.dockHeight);
        const g = this._geometry();
        // The text spans the card's inside; its padding is part of the content.
        const width = cardSpan(g, m, this._wide).w - 2 * CARD_BORDER;
        const [, natural] = this._content.get_preferred_height(width);
        // The open list and the warning pill push the card down; keep it on screen.
        let extra = 0;
        if (this._menuOpen)
            extra += this._menu.get_preferred_height(this._dock.width - 2 * CARD_BORDER)[1];
        if (this._toast.visible)
            extra += TOAST_HEIGHT + TOAST_GAP;
        const room = m.height - EDGE - (g.y + chromeH + extra);
        const maxHeight = Math.max(40, Math.min(g.h - chromeH, room));
        const height = Math.min(natural, maxHeight);
        this._scroll.set_size(width, height);
        this._fadeBottom.height = Math.min(FADE_MAX, Math.round(height * 0.45));
    }

    _place() {
        const m = this._monitor();
        if (!m)
            return;
        if (this._calibrating) {
            this._layer.actor.set_position(m.x, m.y);
            return;
        }
        const dims = this._dims();
        const g = this._geometry();
        const span = cardSpan(g, m, this._wide);
        const maxW = m.width - 2 * EDGE;
        // The dock is at least the panel's width, wider when its contents need
        // it; the pill under it may be wider still. Both centred on the panel.
        const [, rowWidth] = this._row.get_preferred_width(-1);
        const dockW = Math.min(Math.max(g.w, Math.ceil(rowWidth) + 2 * CARD_BORDER), maxW);
        const toastW = this._toast.visible ? Math.ceil(this._toast.get_preferred_width(-1)[1]) : 0;
        const headW = Math.min(Math.max(dockW, toastW), maxW);
        const headX = clamp(Math.round(g.x + (g.w - headW) / 2), EDGE, m.width - EDGE - headW);
        const left = this._card.visible ? Math.min(headX, span.x) : headX;
        const right = this._card.visible ? Math.max(headX + headW, span.x + span.w) : headX + headW;

        this._dock.width = dockW;
        this._menu.width = dockW - 2 * CARD_BORDER;
        this._header.width = headW;
        this._header.margin_left = headX - left;
        this._card.width = span.w;
        this._card.margin_left = span.x - left;
        this._root.width = right - left;
        this._dockRect = {x: headX + Math.round((headW - dockW) / 2), y: g.y, w: dockW, h: dims.dockHeight};
        this._extent = {x: left, w: right - left};
        this._layer.actor.set_position(m.x + left, m.y + g.y);
    }

    _reposition() {
        const m = this._monitor();
        this._layer.setVisible(this._userVisible && Boolean(m));
        if (!m)
            return;
        this._place();
        this._resizeCard();
    }

    destroy() {
        if (this._grab) {
            this._grab.dismiss();
            this._grab = null;
        }
        this._drag = null;
        this._stopGlide();
        this._clearDeferredAuto();
        if (this._flushId) {
            GLib.source_remove(this._flushId);
            this._flushId = 0;
        }
        if (this._flashId) {
            GLib.source_remove(this._flashId);
            this._flashId = 0;
        }
        if (this._monitorsId) {
            Main.layoutManager.disconnect(this._monitorsId);
            this._monitorsId = 0;
        }
        for (const id of this._settingsIds)
            this._settings.disconnect(id);
        this._settingsIds = [];
        if (this._interfaceId) {
            this._interface.disconnect(this._interfaceId);
            this._interfaceId = 0;
        }
        this._interface = null;
        for (const id of this._adjIds)
            this._vadj.disconnect(id);
        this._adjIds = [];
        if (this._contentAllocId) {
            this._content.disconnect(this._contentAllocId);
            this._contentAllocId = 0;
        }
        this._buttons = [];
        this._menuButtons = [];
        this._root.destroy();
        this._answers = [];
    }
}
