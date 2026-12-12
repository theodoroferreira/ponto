// Run: gjs -m extension/tests/theme.test.js
import System from 'system';
import Pango from 'gi://Pango';
import {
    DEFAULT_CARD_OPACITY, DEFAULT_DOCK_OPACITY, DEFAULT_OPACITY, THEMES,
    glassColors, glassStyle, migrateOpacity, parseColor, resolveTheme, toHex, withAlpha,
} from '../ponto@local/lib/theme.js';
import {markdownToPango} from '../ponto@local/lib/markdown.js';

let failures = 0;
function eq(name, got, want) {
    const g = JSON.stringify(got), w = JSON.stringify(want);
    if (g !== w) {
        failures++;
        print(`FAIL ${name}\n  got:  ${g}\n  want: ${w}`);
    }
}
const alpha = css => parseColor(css).a;

eq('hex6', parseColor('#8AB8FF'), {r: 138, g: 184, b: 255, a: 1});
eq('hex3', parseColor('#fff'), {r: 255, g: 255, b: 255, a: 1});
eq('rgba', parseColor('rgba(14,17,22,0.70)'), {r: 14, g: 17, b: 22, a: 0.7});
eq('toHex', toHex(parseColor('rgba(14,17,22,0.70)')), '#0e1116');
eq('withAlpha', withAlpha('#FF6259', 0.2), 'rgba(255,98,89,0.2)');

eq('auto dark', resolveTheme('auto', 'prefer-dark').name, 'dark');
eq('auto light', resolveTheme('auto', 'prefer-light').name, 'light');
eq('auto default', resolveTheme('auto', 'default').name, 'light');
eq('forced dark', resolveTheme('dark', 'prefer-light').name, 'dark');
eq('forced light', resolveTheme('light', 'prefer-dark').name, 'light');

for (const t of Object.values(THEMES)) {
    for (const kind of ['dock', 'open', 'card']) {
        const d = glassColors(t, kind, DEFAULT_OPACITY);
        const lo = glassColors(t, kind, 30), hi = glassColors(t, kind, 100);
        // Sheen: the top is lighter or as light as the bottom.
        const lum = c => { const p = parseColor(c); return p.r + p.g + p.b; };
        eq(`${t.name} ${kind} sheen`, lum(d.top) >= lum(d.bottom), true);
        // Opacity scales the fill, never past opaque.
        eq(`${t.name} ${kind} opacity order`,
            alpha(lo.bottom) < alpha(d.bottom) && alpha(d.bottom) <= alpha(hi.bottom), true);
        eq(`${t.name} ${kind} max 1`, alpha(hi.top) <= 1, true);
    }
    // The card is more opaque than the dock (teleprompter legibility).
    eq(`${t.name} card over dock`,
        alpha(glassColors(t, 'card').bottom) > alpha(glassColors(t, 'dock').bottom), true);
    eq(`${t.name} ring`, glassStyle(t, 'dock', 90, 22, '#FF6259').includes('0 0 0 2px'), true);

    // Styled Markdown is valid Pango markup.
    const style = {accent: t.accent, codeBg: t.codeInline, codeText: t.codeText};
    const md = '## Plan\n- `nums[i] > x` → **inc++**\n```\nint a = 1;\n```\nfim';
    let ok = true;
    try {
        Pango.parse_markup(`<span line_height="1.5">${markdownToPango(md, style)}</span>`, -1, '\0');
    } catch (e) {
        ok = e.message;
    }
    eq(`${t.name} styled markup parses`, ok, true);
}
eq('heading upper', markdownToPango('## Plan', {accent: '#000', codeBg: ['#fff', 10], codeText: '#000'})
    .includes('>PLAN</span>'), true);

// Split dock/card defaults and legacy opacity migration.
eq('default dock opacity', DEFAULT_DOCK_OPACITY, 66);
eq('default card opacity', DEFAULT_CARD_OPACITY, 82);
eq('migrate 90 -> defaults', migrateOpacity(90), {dock: 66, card: 82});
eq('migrate 100', migrateOpacity(100), {dock: 73, card: 91});
eq('migrate 30 clamped', migrateOpacity(30), {dock: 30, card: 40});
for (const t of Object.values(THEMES)) {
    eq(`${t.name} dock default == omitted`,
        glassColors(t, 'dock', DEFAULT_DOCK_OPACITY), glassColors(t, 'dock'));
    eq(`${t.name} card default == omitted`,
        glassColors(t, 'card', DEFAULT_CARD_OPACITY), glassColors(t, 'card'));
}

if (failures) {
    print(`theme: ${failures} failure(s)`);
    System.exit(1);
}
print('theme: all passed');
