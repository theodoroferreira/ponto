// How the dock follows the gaze. Pure JS (no gi imports) so it can be tested
// with plain gjs.

import {DEFAULT_DIMS, EDGE, clampGeometry, limits} from './geometry.js';
//
// The engine sends gaze points in pixels of the primary monitor. The
// extension smooths them (exponential, by time, so the frame rate does not
// matter) and moves the dock only when the smoothed gaze leaves the dock's
// rectangle grown by margin on every side (and stays outside for dwellMs):
// reading inside the dock never moves it. Outside, the dock walks a fraction
// of the way toward the gaze each step, until the gaze is back on the edge of
// the zone.

export const GAZE_TAU_MS = 200;  // gaze smoothing (≈ 0.15 per frame at 30 fps)
export const DOCK_TAU_MS = 120;  // dock pursuit (≈ 0.24 per frame at 30 fps)
export const MARGIN = 60;        // default dead zone around the dock, px
export const MAX_DT_MS = 250;    // a long pause does not jump the dock
export const GLIDE_TAU = {soft: 320, normal: DOCK_TAU_MS, jump: 0};

function factor(dtMs, tau) {
    const dt = Math.min(Math.max(Number.isFinite(dtMs) ? dtMs : 0, 0), MAX_DT_MS);
    if (tau <= 0)
        return dt > 0 ? 1 : 0;
    return 1 - Math.exp(-dt / tau);
}

export function smoothGaze(prev, sample, dtMs) {
    if (!prev)
        return {x: sample.x, y: sample.y};
    const k = factor(dtMs, GAZE_TAU_MS);
    return {x: prev.x + (sample.x - prev.x) * k, y: prev.y + (sample.y - prev.y) * k};
}

export function outsideMargin(gaze, rect, margin = MARGIN) {
    return gaze.x < rect.x - margin || gaze.x > rect.x + rect.w + margin ||
        gaze.y < rect.y - margin || gaze.y > rect.y + rect.h + margin;
}

// Tracks how long the gaze has remained outside the dock's margin.
// state: {since: number | null} | null (ms). Returns {since, ready}.
export function updateDwell(state, outside, nowMs, dwellMs) {
    if (!outside)
        return {since: null, ready: false};
    if (dwellMs <= 0)
        return {since: state?.since ?? nowMs, ready: true};
    const since = state?.since ?? nowMs;
    return {since, ready: nowMs - since >= dwellMs};
}

// rect = {x, y, w, h} of the whole dock (bar + card). Returns how far to move it.
export function dockDelta(gaze, rect, dtMs, margin = MARGIN, glide = 'normal') {
    const m = Math.max(0, Number.isFinite(margin) ? margin : MARGIN);
    const x0 = rect.x - m, x1 = rect.x + rect.w + m;
    const y0 = rect.y - m, y1 = rect.y + rect.h + m;
    const nx = Math.min(Math.max(gaze.x, x0), x1);
    const ny = Math.min(Math.max(gaze.y, y0), y1);
    const vx = gaze.x - nx, vy = gaze.y - ny;
    if (vx === 0 && vy === 0)
        return {dx: 0, dy: 0};
    const tau = glide in GLIDE_TAU ? GLIDE_TAU[glide] : DOCK_TAU_MS;
    const k = factor(dtMs, tau);
    return {dx: vx * k, dy: vy * k};
}

export function clampToScreen(point, mon) {
    if (!Number.isFinite(point.x) || !Number.isFinite(point.y))
        return {x: Math.floor(mon.width / 2), y: Math.floor(mon.height / 2)};
    return {
        x: Math.min(Math.max(point.x, 0), mon.width - 1),
        y: Math.min(Math.max(point.y, 0), mon.height - 1),
    };
}

// 9 points at 8%, 50% and 92% of each axis: centre, corners, then edge middles.
export function calibrationPoints(mon) {
    const xs = [0.08, 0.5, 0.92].map(f => Math.floor(mon.width * f));
    const ys = [0.08, 0.5, 0.92].map(f => Math.floor(mon.height * f));
    const [l, c, r] = xs, [t, m, b] = ys;
    return [
        [c, m], [l, t], [r, t], [r, b], [l, b],
        [c, t], [r, m], [c, b], [l, m],
    ].map(([x, y]) => ({x, y}));
}

// Next in-memory geometry while following: prev is the last one returned (or
// null to start from g). x/y keep their fractions so small steps add up.
// Near the bottom the reserved height is compressed (as the arrow keys do)
// so the bar can reach the lower part of the screen; h0 remembers the height
// to grow back to on the way up.
export function followGeometry(prev, g, dx, dy, mon, dims = DEFAULT_DIMS) {
    const from = prev ?? {...g, h0: g.h};
    const x = from.x + dx, y = from.y + dy;
    const {minH} = limits(mon, dims);
    const h = Math.max(minH, Math.min(from.h0, mon.height - EDGE - Math.round(y)));
    const c = clampGeometry({x, y, w: from.w, h}, mon, dims);
    return {
        x: Math.abs(c.x - x) <= 0.5 ? x : c.x,
        y: Math.abs(c.y - y) <= 0.5 ? y : c.y,
        w: c.w,
        h: c.h,
        h0: from.h0,
    };
}
