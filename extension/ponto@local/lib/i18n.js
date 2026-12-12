// Interface texts in several languages: one flat JSON catalog per language
// (src/ponto/locales/ in the repository, locales/ here once installed), read
// by locales.js. The same rules as src/ponto/i18n.py, checked by the same
// table of cases (tests/data/locale_cases.json).
//
// The engine sends English text plus a code: wire() keeps both, tr()
// translates at drawing time, so a language change applies to what is shown.
//
// Pure JS (no gi imports), so it can be tested with plain gjs.

const FALLBACK = 'en';

let catalogs = {};
let language = FALLBACK;

export function setCatalogs(next) {
    catalogs = next;
    use(language);
}

export function use(code) {
    language = Object.hasOwn(catalogs, code) ? code : FALLBACK;
}

export function current() {
    return language;
}

// The chosen language, else the first system language there is a catalog for.
export function resolve(setting, preferred, codes) {
    if (codes.includes(setting))
        return setting;
    for (const name of preferred) {
        const code = name.split(/[.@]/)[0];
        if (codes.includes(code))
            return code;
        const base = code.split('_')[0];
        if (codes.includes(base))
            return base;
        const other = [...codes].sort().find(c => c.split('_')[0] === base);
        if (other)
            return other;
    }
    return FALLBACK;
}

const own = (obj, key) => obj && Object.hasOwn(obj, key) ? obj[key] : undefined;
const lookup = key => own(catalogs[language], key) || own(catalogs[FALLBACK], key);

// Text in the current language, else in English, else the key itself.
export function t(key, params = {}) {
    const map = params ?? {};
    return (lookup(key) ?? key).replace(/\{(\w+)\}/g,
        (all, name) => Object.hasOwn(map, name) ? String(map[name]) : all);
}

// A text field of an engine message: {text, code, params}, or null.
export function wire(msg, field) {
    const text = msg[field] ?? null;
    if (text === null)
        return null;
    return {text: String(text), code: msg[`${field}_code`] ?? null, params: msg[`${field}_params`] ?? {}};
}

// What to show for a wire() value or a plain string.
export function tr(value) {
    if (value === null || value === undefined)
        return null;
    if (typeof value === 'string')
        return value;
    return value.code && lookup(value.code) ? t(value.code, value.params ?? {}) : value.text;
}

export function decimal(value) {
    return value.toFixed(1).replace('.', t('format.decimal'));
}
