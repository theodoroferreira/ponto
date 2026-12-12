// Run: gjs -m extension/tests/i18n.test.js
import GLib from 'gi://GLib';
import System from 'system';
import {current, decimal, resolve, setCatalogs, t, tr, use, wire} from '../ponto@local/lib/i18n.js';
import {loadCatalogs} from '../ponto@local/lib/locales.js';

let failures = 0;
function eq(name, got, want) {
    const g = JSON.stringify(got), w = JSON.stringify(want);
    if (g !== w) {
        failures++;
        print(`FAIL ${name}\n  got:  ${g}\n  want: ${w}`);
    }
}

const here = GLib.path_get_dirname(GLib.filename_from_uri(import.meta.url)[0]);
const repo = GLib.build_filenamev([here, '..', '..']);
const read = path => new TextDecoder().decode(GLib.file_get_contents(path)[1]);

// Same table as tests/test_i18n.py: both sides must pick the same language.
for (const c of JSON.parse(read(`${repo}/tests/data/locale_cases.json`)))
    eq(`resolve ${c.setting}: ${c.preferred}`, resolve(c.setting, c.preferred, c.codes), c.want);

const catalogs = loadCatalogs(`${repo}/src/ponto/locales`);
eq('names', [catalogs.en._name, catalogs.pt_BR._name], ['English', 'Português (Brasil)']);

// Broken files are skipped, a missing folder is not an error.
const dir = GLib.dir_make_tmp('ponto-i18n-XXXXXX');
GLib.file_set_contents(`${dir}/en.json`, '{"_name": "English", "a.x": "hi"}');
GLib.file_set_contents(`${dir}/bad.json`, '{');
GLib.file_set_contents(`${dir}/noname.json`, '{"a.x": "hi"}');
GLib.file_set_contents(`${dir}/nested.json`, '{"_name": "N", "a": {"x": "hi"}}');
GLib.file_set_contents(`${dir}/null.json`, 'null');
GLib.file_set_contents(`${dir}/notes.txt`, 'x');
eq('broken files', Object.keys(loadCatalogs(dir)), ['en']);
for (const f of ['en.json', 'bad.json', 'noname.json', 'nested.json', 'null.json', 'notes.txt'])
    GLib.unlink(`${dir}/${f}`);
GLib.rmdir(dir);
eq('missing folder', loadCatalogs(dir), {});

setCatalogs({en: {_name: 'English', 'a.x': 'hello {name} {other}', 'a.y': 'only english'},
    xx: {_name: 'X', 'a.x': 'oi {name}'}});
use('xx');
eq('translated', t('a.x', {name: '$& {name}'}), 'oi $& {name}');
eq('english when missing', t('a.y'), 'only english');
eq('key when unknown', t('a.z'), 'a.z');
use('nope');
eq('unknown language', [current(), t('a.x', {name: 'Ana'})], ['en', 'hello Ana {other}']);

setCatalogs(catalogs);
use('pt_BR');
const state = {error: 'no API key for Claude', error_code: 'error.missing_key', error_params: {provider: 'Claude'}};
eq('engine error', tr(wire(state, 'error')), 'sem chave de API do Claude');
eq('no error', wire({error: null, error_code: null, error_params: null}, 'error'), null);
eq('field absent', wire({}, 'error'), null);
eq('raw error', tr(wire({error: 'HTTP 500', error_code: null}, 'error')), 'HTTP 500');
eq('older engine', tr(wire({error: 'sem rosto'}, 'error')), 'sem rosto');
eq('newer engine', tr(wire({error: 'new thing', error_code: 'error.not_here_yet'}, 'error')), 'new thing');
eq('odd params', tr(wire({error: 'x', error_code: 'error.no_key', error_params: null}, 'error')), 'sem chave de API');
eq('null params direct', tr({text: 'x', code: 'error.missing_key', params: null}), 'sem chave de API do {provider}');
eq('prototype key ignored', [t('toString'), tr({text: 'fallback', code: 'toString'})], ['toString', 'fallback']);
eq('tr plain', [tr('text'), tr(null), tr(undefined)], ['text', null, null]);
eq('decimal', decimal(1.5), '1,5');
use('en');
eq('decimal en', decimal(1.5), '1.5');

if (failures) {
    print(`i18n: ${failures} failed`);
    System.exit(1);
}
print('i18n: all passed');
