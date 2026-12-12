// "Liquid glass" look of the dock, the answer card and the calibration, in a
// dark and a light variant. Pure JS (no gi imports) so it can be tested with
// plain gjs.
//
// The design draws glass as a translucent fill with a white sheen at the top,
// a 1px light border and a drop shadow, over a background blur. St draws a
// blurred box-shadow as a dark rectangle around a translucent rounded box,
// so there is no drop shadow: the light glass gets a thin dark outline
// instead, to stand out on white pages. Shell's
// BlurEffect cannot round its corners (a pill-shaped dock would show a
// blurred square behind it), so there is no blur: the fills are made more
// opaque than in the mockup to keep the text readable over anything.
//
// The opacity setting (30–100, default 90) scales every glass fill: 90 is
// the design, 100 a bit more opaque, 30 very see-through.

export const DEFAULT_OPACITY = 90;
export const DEFAULT_DOCK_OPACITY = 66;
export const DEFAULT_CARD_OPACITY = 82;
// Without blur, a fill keeps only this share of the mockup's transparency.
const NO_BLUR_TRANSPARENCY = 0.6;

const DARK = {
    name: 'dark',
    // glass fills: [base rgba, sheen alpha at the top]
    dock: [[20, 22, 28, 0.66], 0.11],
    open: [[22, 24, 31, 0.86], 0.10],
    card: [[15, 17, 23, 0.82], 0.07],
    border: 'rgba(255,255,255,0.16)',
    shadow: 'none',
    shadowSm: 'none',
    text: 'rgba(255,255,255,0.95)',
    text2: 'rgba(232,236,244,0.74)',
    text3: 'rgba(232,236,244,0.56)',
    btn: 'rgba(255,255,255,0.08)',
    btnHover: 'rgba(255,255,255,0.14)',
    btnBorder: 'rgba(255,255,255,0.10)',
    hair: 'rgba(255,255,255,0.10)',
    sel: 'rgba(138,184,255,0.16)',
    selBorder: 'rgba(138,184,255,0.30)',
    accent: '#8AB8FF',
    codeInline: ['#FFFFFF', 10],  // [colour, alpha %] behind inline code
    codeText: '#E6EAF2',
    status: {gray: '#A1A8B3', amber: '#FFB224', blue: '#5AA9FF', red: '#FF6259', green: '#3DD68C'},
    // calibration
    scrim: 'rgba(8,10,16,0.58)',
    ringTrack: 'rgba(255,255,255,0.14)',
    done: 'rgba(138,184,255,0.85)',
    onDone: '#0F1117',
    pending: 'rgba(255,255,255,0.42)',
    stepOff: 'rgba(255,255,255,0.16)',
};

const LIGHT = {
    name: 'light',
    dock: [[255, 255, 255, 0.32], 0.82],
    open: [[250, 251, 253, 0.86], 0.80],
    card: [[248, 249, 252, 0.84], 0.65],
    border: 'rgba(255,255,255,0.80)',
    shadow: '0 0 0 1px rgba(10,20,40,0.14)',
    shadowSm: '0 0 0 1px rgba(10,20,40,0.12)',
    text: '#0E1116',
    text2: 'rgba(14,17,22,0.70)',
    text3: 'rgba(14,17,22,0.55)',
    btn: 'rgba(14,17,22,0.05)',
    btnHover: 'rgba(14,17,22,0.10)',
    btnBorder: 'rgba(14,17,22,0.08)',
    hair: 'rgba(14,17,22,0.10)',
    sel: 'rgba(31,95,209,0.12)',
    selBorder: 'rgba(31,95,209,0.25)',
    accent: '#1F5FD1',
    codeInline: ['#0E1116', 7],
    codeText: '#1B1F27',
    status: {gray: '#6B7280', amber: '#B86E00', blue: '#1F6FEB', red: '#D92D20', green: '#0E8F63'},
    scrim: 'rgba(238,242,248,0.58)',
    ringTrack: 'rgba(14,17,22,0.12)',
    done: 'rgba(31,95,209,0.85)',
    onDone: '#FFFFFF',
    pending: 'rgba(14,17,22,0.38)',
    stepOff: 'rgba(14,17,22,0.14)',
};

export const THEMES = {dark: DARK, light: LIGHT};

// setting: 'auto' | 'dark' | 'light'; colorScheme: the desktop's
// org.gnome.desktop.interface color-scheme ('default', 'prefer-dark', 'prefer-light').
export function resolveTheme(setting, colorScheme) {
    if (setting === 'dark' || setting === 'light')
        return THEMES[setting];
    return colorScheme === 'prefer-light' || colorScheme === 'default' ? LIGHT : DARK;
}

const clamp01 = v => Math.min(Math.max(v, 0), 1);

// '#RGB', '#RRGGBB' or 'rgba(r,g,b,a)' / 'rgb(r,g,b)' → {r, g, b, a}.
export function parseColor(css) {
    const s = css.trim();
    let m;
    if ((m = s.match(/^#([0-9a-f]{3})$/i)))
        return {r: parseInt(m[1][0] + m[1][0], 16), g: parseInt(m[1][1] + m[1][1], 16),
            b: parseInt(m[1][2] + m[1][2], 16), a: 1};
    if ((m = s.match(/^#([0-9a-f]{6})$/i)))
        return {r: parseInt(m[1].slice(0, 2), 16), g: parseInt(m[1].slice(2, 4), 16),
            b: parseInt(m[1].slice(4, 6), 16), a: 1};
    if ((m = s.match(/^rgba?\(([^)]*)\)$/i))) {
        const [r, g, b, a = 1] = m[1].split(',').map(Number);
        return {r, g, b, a};
    }
    throw new Error(`ponto: bad colour ${css}`);
}

const hex2 = v => Math.round(v).toString(16).padStart(2, '0');

export function toHex({r, g, b}) {
    return `#${hex2(r)}${hex2(g)}${hex2(b)}`;
}

export function rgba({r, g, b, a}) {
    return `rgba(${Math.round(r)},${Math.round(g)},${Math.round(b)},${+a.toFixed(3)})`;
}

// Same colour with alpha a (0–1).
export function withAlpha(css, a) {
    return rgba({...parseColor(css), a});
}

// Source-over of a white sheen (alpha s) on a base colour [r, g, b, a].
function sheen([r, g, b, a], s) {
    const out = s + a * (1 - s);
    if (out === 0)
        return {r, g, b, a: 0};
    const mix = c => (255 * s + c * a * (1 - s)) / out;
    return {r: mix(r), g: mix(g), b: mix(b), a: out};
}

function defaultOpacityFor(kind) {
    return kind === 'card' ? DEFAULT_CARD_OPACITY : DEFAULT_DOCK_OPACITY;
}

function glassAlpha(a, opacity, ref) {
    const solid = 1 - (1 - a) * NO_BLUR_TRANSPARENCY;
    return clamp01(solid * opacity / ref);
}

// Convert legacy single opacity (30–100, default 90) to dock (30–95, default 66)
// and card (40–100, default 82).
export function migrateOpacity(oldOpacity) {
    const ratio = oldOpacity / DEFAULT_OPACITY;
    return {
        dock: Math.min(95, Math.max(30, Math.round(DEFAULT_DOCK_OPACITY * ratio))),
        card: Math.min(100, Math.max(40, Math.round(DEFAULT_CARD_OPACITY * ratio))),
    };
}

// The two ends of a glass fill: {top, bottom} as rgba strings. kind: 'dock'
// (also the toast and the calibration buttons), 'open' (dock with the
// assistant menu open) or 'card'.
export function glassColors(theme, kind, opacity) {
    const ref = defaultOpacityFor(kind);
    const eff = opacity ?? ref;
    const [base, s] = theme[kind];
    const top = sheen(base, s);
    const bottom = sheen(base, s * 0.25);
    return {
        top: rgba({...top, a: glassAlpha(top.a, eff, ref)}),
        bottom: rgba({...bottom, a: glassAlpha(bottom.a, eff, ref)}),
    };
}

// St style for a glass surface: vertical sheen, border, drop shadow. ring:
// a colour for a 2px outline drawn instead of the drop shadow (the panel is
// visible to capture).
export function glassStyle(theme, kind, opacity, radius, ring = null) {
    const {top, bottom} = glassColors(theme, kind, opacity);
    const shadow = ring ? `0 0 0 2px ${withAlpha(ring, 0.67)}` : theme.shadow;
    return `background-gradient-direction: vertical; background-color: ${top}; ` +
        `background-gradient-end: ${bottom}; border: 1px solid ${theme.border}; ` +
        `border-radius: ${radius}px; box-shadow: ${shadow};`;
}

// Fade over the bottom (or top) of the card's text, toward the card's colour.
export function fadeStyle(theme, opacity, toBottom = true) {
    const {bottom} = glassColors(theme, 'card', opacity);
    const solid = withAlpha(bottom, Math.max(parseColor(bottom).a, 0.94));
    const clear = withAlpha(bottom, 0);
    const [start, end] = toBottom ? [clear, solid] : [solid, clear];
    return `background-gradient-direction: vertical; background-color: ${start}; ` +
        `background-gradient-end: ${end};`;
}

// Toggle buttons "on": tinted fill and border in the status colour.
export function onColors(color) {
    return {bg: withAlpha(color, 0.15), border: withAlpha(color, 0.4), fg: color};
}
