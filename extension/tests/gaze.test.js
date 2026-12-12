// Run: gjs -m extension/tests/gaze.test.js
import System from 'system';
import {
    DOCK_TAU_MS, GAZE_TAU_MS, MARGIN, MAX_DT_MS,
    calibrationPoints, clampToScreen, dockDelta, followGeometry, outsideMargin, smoothGaze, updateDwell,
} from '../ponto@local/lib/gaze.js';
import {EDGE, limits} from '../ponto@local/lib/geometry.js';

let failures = 0;
function eq(name, got, want) {
    const g = JSON.stringify(got), w = JSON.stringify(want);
    if (g !== w) {
        failures++;
        print(`FAIL ${name}\n  got:  ${g}\n  want: ${w}`);
    }
}
function ok(name, cond, detail = '') {
    if (!cond) {
        failures++;
        print(`FAIL ${name} ${detail}`);
    }
}

const MON = {width: 1920, height: 1080};
const RECT = {x: 780, y: 4, w: 360, h: 300};

eq('constants', [GAZE_TAU_MS, DOCK_TAU_MS, MARGIN, MAX_DT_MS], [200, 120, 60, 250]);

// ---- smoothGaze
eq('first sample', smoothGaze(null, {x: 10, y: 20}, 66), {x: 10, y: 20});
{
    const s = smoothGaze({x: 0, y: 0}, {x: 100, y: 0}, 66);
    ok('one step walks ~28%', s.x > 25 && s.x < 32 && s.y === 0, JSON.stringify(s));
}
{
    let s = {x: 0, y: 0};
    for (let t = 0; t < 3000; t += 66)
        s = smoothGaze(s, {x: 500, y: 300}, 66);
    ok('3 s converges', Math.abs(s.x - 500) < 1 && Math.abs(s.y - 300) < 1, JSON.stringify(s));
}
{
    const s = smoothGaze({x: 0, y: 0}, {x: 100, y: 100}, 10000);
    ok('long dt does not overshoot', s.x > 0 && s.x < 100 && s.y > 0 && s.y < 100, JSON.stringify(s));
    const capped = smoothGaze({x: 0, y: 0}, {x: 100, y: 0}, MAX_DT_MS);
    eq('long dt is capped', s.x, capped.x);
}
{
    const s = smoothGaze({x: 0, y: 0}, {x: 100, y: 0}, -5);
    ok('negative dt does not move backwards', s.x >= 0 && s.x <= 100, JSON.stringify(s));
}

// ---- dockDelta
eq('inside', dockDelta({x: 900, y: 100}, RECT, 66), {dx: 0, dy: 0});
eq('inside the margin', dockDelta({x: RECT.x - MARGIN + 1, y: 100}, RECT, 66), {dx: 0, dy: 0});
eq('below inside the margin', dockDelta({x: 900, y: RECT.y + RECT.h + MARGIN - 1}, RECT, 66), {dx: 0, dy: 0});
{
    const right = RECT.x + RECT.w + MARGIN + 200;
    const d = dockDelta({x: right, y: 100}, RECT, 66);
    ok('right: moves right, less than the gap', d.dx > 0 && d.dx < 200 && d.dy === 0, JSON.stringify(d));
}
{
    const d = dockDelta({x: 100, y: 0}, {...RECT, y: 400}, 66);
    ok('above and left', d.dx < 0 && d.dy < 0, JSON.stringify(d));
}
{
    // Reading: the gaze sweeps along a line inside the dock.
    let s = null, moved = 0;
    for (let i = 0; i < 200; i++) {
        const x = 790 + (1130 - 790) * (i % 50) / 49;
        s = smoothGaze(s, {x, y: 150}, 66);
        const d = dockDelta(s, RECT, 66);
        moved += Math.abs(d.dx) + Math.abs(d.dy);
    }
    eq('reading does not move the dock', moved, 0);
}
{
    // Convergence: the dock walks toward a fixed gaze until it is inside the zone.
    const gaze = {x: 1700, y: 900};
    let r = {...RECT};
    let crossed = false;
    for (let t = 0; t < 3000; t += 66) {
        const d = dockDelta(gaze, r, 66);
        r = {...r, x: r.x + d.dx, y: r.y + d.dy};
        if (gaze.x < r.x - MARGIN || gaze.y < r.y - MARGIN)
            crossed = true;
    }
    const gapX = gaze.x - (r.x + r.w + MARGIN);
    const gapY = gaze.y - (r.y + r.h + MARGIN);
    ok('converges to the zone edge', gapX >= 0 && gapX < 2 && gapY >= 0 && gapY < 2,
        JSON.stringify({gapX, gapY}));
    ok('never overshoots', !crossed);
}
eq('zero dt', dockDelta({x: 1800, y: 900}, RECT, 0), {dx: 0, dy: 0});

// ---- followGeometry
{
    const g = {x: 780, y: 4, w: 360, h: 688};
    const f = followGeometry(null, g, 10.4, 20.25, MON);
    eq('moves keeping fractions', [f.x, f.y, f.w, f.h], [790.4, 24.25, 360, 688]);
    let cur = null, base = g;
    for (let i = 0; i < 100; i++) {
        cur = followGeometry(cur, base, 0, 40, MON);
        base = cur;
    }
    const {minH} = limits(MON);
    eq('going down compresses to reach the bottom', [cur.y, cur.h], [MON.height - EDGE - minH, minH]);
    for (let i = 0; i < 100; i++)
        cur = followGeometry(cur, cur, 0, -40, MON);
    eq('going back up restores the height', [cur.y, cur.h], [EDGE, 688]);
    const left = followGeometry(null, g, -5000, 0, MON);
    eq('stops at the left edge', left.x, EDGE);
}

// ---- clampToScreen
eq('clamp', clampToScreen({x: -50, y: 5000}, MON), {x: 0, y: 1079});
eq('nan', clampToScreen({x: NaN, y: Infinity}, MON), {x: 960, y: 540});
eq('inside stays', clampToScreen({x: 12.5, y: 30}, MON), {x: 12.5, y: 30});

// ---- calibrationPoints
eq('count', calibrationPoints(MON).length, 9);
eq('first is the centre', calibrationPoints(MON)[0], {x: 960, y: 540});
eq('order', calibrationPoints(MON).map(p => `${p.x},${p.y}`).join(' '),
    '960,540 153,86 1766,86 1766,993 153,993 960,86 1766,540 960,993 153,540');

// ---- configurable margin, glide, and dwell
{
    const g = {x: RECT.x + RECT.w + 150, y: 100};
    eq('larger margin keeps dock still', dockDelta(g, RECT, 66, 200, 'normal'), {dx: 0, dy: 0});
    const dSoft = dockDelta(g, RECT, 66, 60, 'soft');
    const dNorm = dockDelta(g, RECT, 66, 60, 'normal');
    const dJump = dockDelta(g, RECT, 66, 60, 'jump');
    ok('glide ordering soft < normal < jump', dSoft.dx > 0 && dSoft.dx < dNorm.dx && dNorm.dx < dJump.dx,
        JSON.stringify({dSoft, dNorm, dJump}));
    eq('jump closes full gap', dJump, {dx: 90, dy: 0});
    eq('outsideMargin true/false', [outsideMargin(g, RECT, 60), outsideMargin(g, RECT, 200)], [true, false]);
}
{
    let d = updateDwell(null, false, 1000, 500);
    eq('dwell inside', d, {since: null, ready: false});
    d = updateDwell(d, true, 1000, 500);
    eq('dwell just left', d, {since: 1000, ready: false});
    d = updateDwell(d, true, 1499, 500);
    eq('dwell before threshold', d, {since: 1000, ready: false});
    d = updateDwell(d, true, 1500, 500);
    eq('dwell at threshold', d, {since: 1000, ready: true});
    d = updateDwell(d, false, 1600, 500);
    eq('dwell resets when returning inside', d, {since: null, ready: false});
    d = updateDwell(null, true, 2000, 0);
    eq('zero dwell ready immediately', d.ready, true);
}

if (failures) {
    print(`gaze: ${failures} failed`);
    System.exit(1);
}
print('gaze: all passed');
