// Line icons of the design, as SVG drawn in a given colour. St only recolours
// "-symbolic" icons by turning every shape into a fill, which breaks stroked
// icons, so the colour is written into the SVG instead (icons are cached by
// their bytes, so the same name and colour is loaded once).

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';

import {parseColor, toHex} from './theme.js';

const S = 'fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"';

// 16×16 view box; body of the <svg>.
const SHAPES = {
    grip: '<g fill="currentColor"><circle cx="5.5" cy="3" r="1.4"/><circle cx="10.5" cy="3" r="1.4"/>' +
        '<circle cx="5.5" cy="8" r="1.4"/><circle cx="10.5" cy="8" r="1.4"/>' +
        '<circle cx="5.5" cy="13" r="1.4"/><circle cx="10.5" cy="13" r="1.4"/></g>',
    sparkle: `<path ${S} stroke-width="1.6" d="M8 1.5l1.5 4.6 4.6 1.5-4.6 1.5L8 13.7 6.5 9.1 1.9 7.6l4.6-1.5z"/>`,
    'chevron-down': `<path ${S} stroke-width="2" d="M4 6l4 4 4-4"/>`,
    'chevron-up': `<path ${S} stroke-width="2" d="M4 10l4-4 4 4"/>`,
    'chevron-left': `<path ${S} stroke-width="1.8" d="M10 3.5L5.5 8l4.5 4.5"/>`,
    'chevron-right': `<path ${S} stroke-width="1.8" d="M6 3.5L10.5 8 6 12.5"/>`,
    target: `<g ${S} stroke-width="1.5"><circle cx="8" cy="8" r="5.5"/>` +
        '<path d="M8 .8v2.4M8 12.8v2.4M.8 8h2.4M12.8 8h2.4"/></g>' +
        '<circle cx="8" cy="8" r="1.8" fill="currentColor"/>',
    eye: `<g ${S} stroke-width="1.5"><path d="M1.5 8s2.5-4.5 6.5-4.5S14.5 8 14.5 8s-2.5 4.5-6.5 4.5S1.5 8 1.5 8z"/>` +
        '<circle cx="8" cy="8" r="2"/></g>',
    'eye-off': `<g ${S} stroke-width="1.5"><path d="M1.5 8s2.5-4.5 6.5-4.5S14.5 8 14.5 8s-2.5 4.5-6.5 4.5S1.5 8 1.5 8z"/>` +
        '<circle cx="8" cy="8" r="2"/><path d="M2.5 2.5l11 11"/></g>',
    chat: `<path ${S} stroke-width="1.5" d="M3 2.5h10a1.5 1.5 0 0 1 1.5 1.5v6A1.5 1.5 0 0 1 13 11.5H7.5L4 14v-2.5H3A1.5 1.5 0 0 1 1.5 10V4A1.5 1.5 0 0 1 3 2.5z"/>`,
    mic: `<g ${S} stroke-width="1.5"><rect x="5.75" y="1.5" width="4.5" height="8" rx="2.25"/>` +
        '<path d="M3.25 7.5a4.75 4.75 0 0 0 9.5 0M8 12.25v2.25"/></g>',
    'mic-off': `<g ${S} stroke-width="1.5"><rect x="5.75" y="1.5" width="4.5" height="8" rx="2.25"/>` +
        '<path d="M3.25 7.5a4.75 4.75 0 0 0 9.5 0M8 12.25v2.25M2 2l12 12"/></g>',
    check: `<path ${S} stroke-width="2" d="M3 8.5l3.2 3.2L13 4.8"/>`,
    close: `<path ${S} stroke-width="1.8" d="M4 4l8 8M12 4l-8 8"/>`,
    'arrow-down': `<path ${S} stroke-width="1.8" d="M8 2.5v11M3.5 9L8 13.5 12.5 9"/>`,
    gear: `<g ${S} stroke-width="1.5"><circle cx="8" cy="8" r="2.2"/><circle cx="8" cy="8" r="4.7"/>` +
        '<path d="M8 1.2v2.1M8 12.7v2.1M1.2 8h2.1M12.7 8h2.1M3.2 3.2l1.5 1.5M11.3 11.3l1.5 1.5' +
        'M3.2 12.8l1.5-1.5M11.3 4.7l1.5-1.5"/></g>',
};

const cache = new Map();

export function iconGicon(name, color) {
    const key = `${name} ${color}`;
    let gicon = cache.get(key);
    if (!gicon) {
        const c = parseColor(color);
        const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16" ' +
            `color="${toHex(c)}" opacity="${+c.a.toFixed(3)}">${SHAPES[name]}</svg>`;
        gicon = Gio.BytesIcon.new(new GLib.Bytes(new TextEncoder().encode(svg)));
        cache.set(key, gicon);
    }
    return gicon;
}

export function makeIcon(name, color, size) {
    return new St.Icon({gicon: iconGicon(name, color), icon_size: size});
}

export function setIcon(icon, name, color) {
    icon.gicon = iconGicon(name, color);
}

export function clearIconCache() {
    cache.clear();
}
