// Reads the language files for i18n.js.

import Gio from 'gi://Gio';

// {code: catalog} of every usable file in the folder; a broken one is skipped.
export function loadCatalogs(path) {
    const out = {};
    const dir = Gio.File.new_for_path(path);
    let files;
    try {
        files = [...dir.enumerate_children('standard::name', Gio.FileQueryInfoFlags.NONE, null)];
    } catch (e) {
        console.warn(`ponto: no language files: ${e.message}`);
        return out;
    }
    for (const name of files.map(f => f.get_name()).sort()) {
        if (!name.endsWith('.json'))
            continue;
        try {
            const [, bytes] = dir.get_child(name).load_contents(null);
            const data = JSON.parse(new TextDecoder().decode(bytes));
            if (!data?._name || !Object.values(data).every(v => typeof v === 'string'))
                throw new Error('not a flat JSON object with _name');
            out[name.slice(0, -'.json'.length)] = data;
        } catch (e) {
            console.warn(`ponto: ignored language file ${name}: ${e.message}`);
        }
    }
    return out;
}
