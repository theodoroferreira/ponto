// Position and size of the panel on the primary monitor. Pure JS (no gi
// imports) so it can be tested with plain gjs.
//
// A geometry is {x, y, w, h} in pixels relative to the monitor's top-left:
// w is the panel width, h the height reserved for header + card (the card
// shows its text up to that height and scrolls beyond it).
//
// Moving with the arrow shortcuts: the panel moves until it touches a screen
// edge. Vertically, pressing further toward that edge compresses it (the side
// touching the edge stays put) down to a minimum height; pressing away from
// an edge it is pinned to first grows it back to its default height, then
// moves it. Horizontally it only moves.

export const EDGE = 4;
export const DOCK_HEIGHT = 44;   // default dock (status bar), border included
export const DOCK_HEIGHTS = {compact: 36, standard: 44, large: 52};
export const TOAST_HEIGHT = 26;  // warning pill under the dock, when shown
export const TOAST_GAP = 6;
export const CARD_GAP = 8;
export const CARD_HEADER_HEIGHT = 49;  // title + navigation row, and its hairline
export const CARD_BORDER = 1;
export const PANEL_WIDTH = 360;  // default dock min width, and narrow answer card
export const CODE_WIDTH = 720;   // answer card for coding answers (~80 columns)
export const MIN_CARD_HEIGHT = 100;
const CARD_HEIGHT_FRACTION = 0.55;

export function chromeHeight(dockHeight = DOCK_HEIGHT) {
    return dockHeight + CARD_GAP + CARD_HEADER_HEIGHT + 2 * CARD_BORDER;
}

// Everything that is not the scrolling text: dock, gap, card header and border.
export const CHROME_HEIGHT = chromeHeight(DOCK_HEIGHT);
export const DEFAULT_DIMS = {dockHeight: DOCK_HEIGHT, panelWidth: PANEL_WIDTH};

export function dockMetrics(heightKey = 'standard') {
    const dockHeight = DOCK_HEIGHTS[heightKey] ?? DOCK_HEIGHT;
    if (heightKey === 'compact') {
        return {
            dockHeight,
            btnSize: 24,
            asstHeight: 26,
            iconSize: 13,
            smallIcon: 11,
            fontSize: 11,
            statusSize: 12,
            gripHeight: 26,
            sepHeight: 14,
        };
    }
    if (heightKey === 'large') {
        return {
            dockHeight,
            btnSize: 34,
            asstHeight: 36,
            iconSize: 18,
            smallIcon: 15,
            fontSize: 13,
            statusSize: 14,
            gripHeight: 38,
            sepHeight: 22,
        };
    }
    return {
        dockHeight,
        btnSize: 28,
        asstHeight: 30,
        iconSize: 15,
        smallIcon: 13,
        fontSize: 12,
        statusSize: 13,
        gripHeight: 32,
        sepHeight: 18,
    };
}

const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);

function resolveDims(dims) {
    const dockHeight = dims?.dockHeight ?? DOCK_HEIGHT;
    const panelWidth = dims?.panelWidth ?? PANEL_WIDTH;
    return {dockHeight, panelWidth, chromeH: chromeHeight(dockHeight)};
}

export function limits(mon, dims = DEFAULT_DIMS) {
    const {panelWidth, chromeH} = resolveDims(dims);
    const width = Math.min(panelWidth, mon.width - 2 * EDGE);
    const maxH = Math.min(chromeH + Math.round(mon.height * CARD_HEIGHT_FRACTION),
        mon.height - 2 * EDGE);
    return {
        minW: width,
        maxW: width,
        minH: Math.min(chromeH + MIN_CARD_HEIGHT, maxH),
        maxH,
    };
}

export function defaultGeometry(mon, dims = DEFAULT_DIMS) {
    const {maxW, maxH} = limits(mon, dims);
    return {x: Math.round((mon.width - maxW) / 2), y: EDGE, w: maxW, h: maxH};
}

export function clampGeometry(g, mon, dims = DEFAULT_DIMS) {
    const {minW, maxW, minH, maxH} = limits(mon, dims);
    const w = clamp(Math.round(g.w), minW, maxW);
    const h = clamp(Math.round(g.h), minH, maxH);
    return {
        x: clamp(Math.round(g.x), EDGE, mon.width - EDGE - w),
        y: clamp(Math.round(g.y), EDGE, mon.height - EDGE - h),
        w,
        h,
    };
}

// Horizontal span {x, w} of the answer card for geometry g. Narrow: the panel
// itself. Wide (coding answers): CODE_WIDTH, grown evenly to both sides so the
// bar above stays where it is, pushed back on screen near an edge, and never
// narrower than the panel.
export function cardSpan(g, mon, wide) {
    if (!wide)
        return {x: g.x, w: g.w};
    const w = Math.max(g.w, Math.min(CODE_WIDTH, mon.width - 2 * EDGE));
    if (w === g.w)
        return {x: g.x, w};
    return {x: clamp(Math.round(g.x - (w - g.w) / 2), EDGE, mon.width - EDGE - w), w};
}

// One axis. pos/size: current values; dir: -1 or 1; span: monitor size on
// this axis; min/max: size limits.
function stepAxis(pos, size, dir, span, step, min, max) {
    const far = span - EDGE;  // last pixel the panel may cover
    if (dir < 0) {
        const pinnedFar = pos + size >= far;
        if (pinnedFar && size < max) {  // grow back toward the near side
            const grow = Math.min(step, max - size);
            return [pos - grow, size + grow];
        }
        if (pos > EDGE)
            return [Math.max(EDGE, pos - step), size];
        return [pos, size - Math.min(step, size - min)];  // compress, near side stays
    }
    const pinnedNear = pos <= EDGE;
    if (pinnedNear && size < max)  // grow back toward the far side
        return [pos, size + Math.min(step, max - size)];
    if (pos + size < far)
        return [Math.min(far - size, pos + step), size];
    const shrink = Math.min(step, size - min);  // compress, far side stays
    return [pos + shrink, size - shrink];
}

export function stepGeometry(g, dx, dy, mon, step, dims = DEFAULT_DIMS) {
    const {minW, maxW, minH, maxH} = limits(mon, dims);
    let {x, y, w, h} = clampGeometry(g, mon, dims);
    if (dx)
        [x, w] = stepAxis(x, w, Math.sign(dx), mon.width, step, minW, maxW);
    if (dy)
        [y, h] = stepAxis(y, h, Math.sign(dy), mon.height, step, minH, maxH);
    return {x, y, w, h};
}
