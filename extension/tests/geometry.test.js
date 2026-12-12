// Run: gjs -m extension/tests/geometry.test.js
import System from 'system';
import {
    CHROME_HEIGHT, CODE_WIDTH, DOCK_HEIGHTS, EDGE, MIN_CARD_HEIGHT, PANEL_WIDTH,
    cardSpan, chromeHeight, clampGeometry, defaultGeometry, dockMetrics, limits, stepGeometry,
} from '../ponto@local/lib/geometry.js';

let failures = 0;
function eq(name, got, want) {
    const g = JSON.stringify(got), w = JSON.stringify(want);
    if (g !== w) {
        failures++;
        print(`FAIL ${name}\n  got:  ${g}\n  want: ${w}`);
    }
}

const MON = {width: 1920, height: 1080};
const STEP = 40;
const L = limits(MON);
const D = defaultGeometry(MON);

// Defaults: as wide as the bar (fixed), centred, at the top; card up to 55% of the height.
eq('default width', D.w, PANEL_WIDTH);
eq('default x centred', D.x, Math.round((1920 - D.w) / 2));
eq('default y', D.y, EDGE);
eq('default height', D.h, CHROME_HEIGHT + Math.round(1080 * 0.55));
eq('limits', [L.minW, L.maxW, L.minH, L.maxH],
    [PANEL_WIDTH, PANEL_WIDTH, CHROME_HEIGHT + MIN_CARD_HEIGHT, D.h]);

// Plain moves inside the screen.
eq('move right', stepGeometry(D, 1, 0, MON, STEP), {...D, x: D.x + STEP});
eq('move down', stepGeometry(D, 0, 1, MON, STEP), {...D, y: D.y + STEP});

// A move that would cross an edge stops exactly at the edge.
const nearLeft = {...D, x: EDGE + 10};
eq('stop at left edge', stepGeometry(nearLeft, -1, 0, MON, STEP), {...D, x: EDGE});

// The width is fixed: pressing toward a side edge it touches does nothing.
const left = {...D, x: EDGE};
eq('no compress at left', stepGeometry(left, -1, 0, MON, STEP), left);
const right = {...D, x: 1920 - EDGE - D.w};
eq('no compress at right', stepGeometry(right, 1, 0, MON, STEP), right);

// Pinned left + right: moves away right away.
eq('leave left edge', stepGeometry(left, 1, 0, MON, STEP), {...left, x: EDGE + STEP});

// Pinned top + up: height shrinks, top stays.
const top = {...D, y: EDGE};
eq('compress at top', stepGeometry(top, 0, -1, MON, STEP), {...top, h: D.h - STEP});

// Pinned bottom + down: height shrinks, bottom stays.
const bottom = {...D, y: 1080 - EDGE - D.h};
eq('compress at bottom', stepGeometry(bottom, 0, 1, MON, STEP),
    {...bottom, y: bottom.y + STEP, h: D.h - STEP});

// Compression stops at the minimum height.
let v = top;
for (let i = 0; i < 100; i++)
    v = stepGeometry(v, 0, -1, MON, STEP);
eq('min height', [v.y, v.h], [EDGE, L.minH]);

// Compressed at the top, pressing down grows back downwards.
const short = {...top, h: D.h - 100};
eq('grow back down', stepGeometry(short, 0, 1, MON, STEP), {...short, h: D.h - 60});

// Clamp: stale/odd saved values (including an old wider width) come back on
// screen and at the fixed width.
eq('clamp old wide width', clampGeometry({...D, w: 883}, MON), D);
eq('clamp oversize', clampGeometry({x: -50, y: 5000, w: 99999, h: 99999}, MON),
    {x: EDGE, y: 1080 - EDGE - D.h, w: PANEL_WIDTH, h: D.h});
eq('clamp undersize', clampGeometry({x: 3000, y: -10, w: 10, h: 10}, MON),
    {x: 1920 - EDGE - PANEL_WIDTH, y: EDGE, w: PANEL_WIDTH, h: L.minH});
eq('clamp keeps valid', clampGeometry(D, MON), D);

// A small monitor still yields an on-screen geometry.
const small = {width: 800, height: 600};
const s = clampGeometry(defaultGeometry(small), small);
eq('small fits', s.x >= EDGE && s.x + s.w <= 800 - EDGE && s.y + s.h <= 600 - EDGE, true);
const tiny = {width: 300, height: 600};
const t = clampGeometry(defaultGeometry(tiny), tiny);
eq('tiny fits', [t.x, t.w], [EDGE, 300 - 2 * EDGE]);

// Card span: narrow = the panel itself; wide (code) grows evenly to both sides
// so the bar stays put, and is pushed back on screen near an edge.
eq('span narrow', cardSpan(D, MON, false), {x: D.x, w: PANEL_WIDTH});
eq('span wide centred', cardSpan(D, MON, true),
    {x: D.x - (CODE_WIDTH - PANEL_WIDTH) / 2, w: CODE_WIDTH});
eq('span wide at left edge', cardSpan(left, MON, true), {x: EDGE, w: CODE_WIDTH});
eq('span wide at right edge', cardSpan(right, MON, true),
    {x: 1920 - EDGE - CODE_WIDTH, w: CODE_WIDTH});
const mid = {width: 600, height: 600};
const midG = clampGeometry(defaultGeometry(mid), mid);
eq('span wide limited by screen', cardSpan(midG, mid, true), {x: EDGE, w: 600 - 2 * EDGE});
const tinyG = clampGeometry(defaultGeometry(tiny), tiny);
eq('span never narrower than the bar', cardSpan(tinyG, tiny, true), {x: tinyG.x, w: tinyG.w});

// Custom dock heights (compact 36 / standard 44 / large 52) and min widths.
for (const [key, h] of [['compact', 36], ['standard', 44], ['large', 52]]) {
    eq(`dockHeight ${key}`, DOCK_HEIGHTS[key], h);
    const m = dockMetrics(key);
    eq(`metrics height ${key}`, m.dockHeight, h);
    const dims = {dockHeight: h, panelWidth: 420};
    const dg = defaultGeometry(MON, dims);
    eq(`default w ${key}`, dg.w, 420);
    eq(`default h ${key}`, dg.h, chromeHeight(h) + Math.round(1080 * 0.55));
    const lim = limits(MON, dims);
    eq(`limits minH ${key}`, lim.minH, chromeHeight(h) + MIN_CARD_HEIGHT);
}
eq('metrics scale monotonically',
    dockMetrics('compact').btnSize < dockMetrics('standard').btnSize &&
    dockMetrics('standard').btnSize < dockMetrics('large').btnSize, true);

if (failures) {
    print(`${failures} failure(s)`);
    System.exit(1);
}
print('geometry: all passed');
