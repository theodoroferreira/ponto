// Run: gjs -m extension/tests/follow.test.js
import Gio from 'gi://Gio';
import System from 'system';
import {
    Follower, RELEASE_MS, TAU, glide, locate, sameWord, scrollTarget, splitWords,
} from '../ponto@local/lib/follow.js';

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

// Partials gemini-3.5-transcribe-live sent for a synthetic voice reading `text`.
const file = Gio.File.new_for_uri(import.meta.url).get_parent().get_child('data/leitura.json');
const {text: TEXT, partials: PARTIALS} = JSON.parse(new TextDecoder().decode(file.load_contents(null)[1]));
const W = splitWords(TEXT);
const say = (from, to) => W.slice(from, to + 1).map(w => w.word).join(' ');
const ALL = () => ({first: 0, last: W.length - 1});
const at = (pos, words = W) => {
    const f = new Follower();
    f.pos = pos;
    return {f, hear: heard => f.hear(words, heard, 0, ALL)};
};

eq('constants', [RELEASE_MS, TAU], [2000, {fast: 150, normal: 350, smooth: 700}]);

// ---- splitWords, sameWord
eq('offsets count characters, not UTF-16 units', splitWords('🙂 Olá, **mundo** — 40%'),
    [{word: 'ola', start: 2}, {word: 'mundo', start: 7}, {word: '40', start: 19}]);
eq('no words', splitWords(' — … '), []);
ok('small slip in a long word', sameWord('orcamento', 'orcamentos'));
ok('short words must be equal', !sameWord('os', 'as'));
ok('different words', !sameWord('agua', 'nada'));

// ---- reading
{
    const {f, hear} = at(-1);
    let back = false;
    for (const p of PARTIALS) {
        const before = f.pos;
        hear(p);
        back ||= f.pos < before;
    }
    eq('real reading is followed to the end', [f.pos, W.length], [88, 89]);
    ok('never goes back', !back);
}
{
    // From anywhere in the text: its common words ("e com", "o que") do not
    // move it; only whole phrases just ahead do ("o problema", "foi resolvido").
    const improvised = ('na verdade o que eu acho que mais importa aqui é que a gente precisa falar com ' +
        'os moradores e com a prefeitura de novo porque o problema não foi resolvido e isso é uma ' +
        'coisa que me preocupa muito').split(' ');
    const drift = W.map((_, start) => {
        const {f, hear} = at(start);
        for (let i = 1; i <= improvised.length; i++)
            hear(improvised.slice(0, i).join(' '));
        return f.pos - start;
    });
    ok('improvising barely moves the text', Math.max(...drift) <= 10 && drift.filter(d => d).length <= 14,
        JSON.stringify(drift));
}

// ---- phrases that repeat in the text
// Reads perfectly, one utterance per sentence, two words per partial; every
// partial arrives twice, as does the final text. The position must never be
// ahead of the voice, and must get to the end.
function readTwice(name, text) {
    const words = splitWords(text);
    const f = new Follower();
    let spoken = 0, ahead = 0;
    for (const sentence of text.match(/[^.!?]+[.!?]/g)) {
        const raw = sentence.trim().split(/\s+/);
        for (let n = 2; ; n += 2) {
            const heard = raw.slice(0, n).join(' ');
            const upTo = spoken + splitWords(heard).length - 1;
            for (let twice = 0; twice < 2; twice++) {
                f.hear(words, heard, 0, () => null);
                ahead = Math.max(ahead, f.pos - upTo);
            }
            if (n >= raw.length)
                break;
        }
        spoken += splitWords(sentence).length;
    }
    eq(`${name}: never ahead of the voice, reaches the end`, [ahead, f.pos], [0, words.length - 1]);
}
readTwice('Redis', 'Eu usaria o Redis para cache de sessão. Eu usaria o Redis para filas de tarefas. ' +
    'Eu usaria o Redis para contadores.');
readTwice('times', 'Eu trabalhei com o time de dados e com o time de produto. O time de dados cuidava da ' +
    'ingestão. O time de produto definia as métricas. Quando o time de dados atrasava, o time de ' +
    'produto avisava os clientes.');
readTwice('database', 'I would put a cache in front of the database. The cache in front of the database ' +
    'absorbs most reads. If the cache in front of the database fails, the database still works.');
{
    const f = new Follower();
    const words = splitWords('O banco de dados guarda os pedidos. O banco de dados guarda os clientes.');
    f.hear(words, 'O banco de dados guarda', 0, ALL);
    f.hear(words, 'O banco de dados', 0, ALL);
    eq('a partial that loses its last word does not move', f.pos, 4);
}

eq('a long skip takes four words', locate(W, 5, 'Depois disso, conversei com moradores'), 42);
eq('three words are not enough for it', locate(W, 5, 'depois disso conversei'), null);
{
    const {f, hear} = at(30);
    hear(say(31, 31));
    eq('one word after a pause does not move', f.pos, 30);
    hear(say(31, 32));
    eq('the next two words do', f.pos, 32);
}
{
    const {f, hear} = at(-1, W.slice(0, 12));
    hear(say(0, 8));
    eq('reading while the answer arrives', f.pos, 8);
    f.hear(W, say(5, 14), 0, ALL);
    eq('goes on when the text grows', f.pos, 14);
}

// ---- release, pause
{
    const {f} = at(60);
    f.release(0);
    eq('released', f.hear(W, say(20, 23), 1999, ALL), null);
    eq('then found in view, even behind', f.hear(W, say(20, 23), 2000, ALL), 23);
    eq('and followed from there', f.hear(W, say(20, 25), 2100, ALL), 25);
}
{
    const {f} = at(60);
    f.release(0);
    eq('not looked for outside the view',
        f.hear(W, say(20, 23), 2000, () => ({first: 40, last: 80})), null);
    eq('nothing in view', f.hear(W, say(20, 23), 2000, () => null), null);
}
{
    const {f} = at(5);
    f.pause();
    eq('paused', f.hear(W, say(6, 8), 1e9, ALL), null);
    ok('but still known to be reading', f.isReading(W, say(20, 23), ALL));
    ok('not when saying something else', !f.isReading(W, 'vamos falar de futebol agora', ALL));
    ok('nor when reading out of view', !f.isReading(W, say(20, 23), () => ({first: 40, last: 80})));
    f.reset();
    eq('reset starts over', [f.pos, f.hear(W, say(0, 2), 1e9, ALL)], [-1, 2]);
}

// ---- scrollTarget
const line = {y: 400, height: 26, value: 0, page: 400, upper: 2000, percent: 35};
eq('line centre at 35%', scrollTarget(line), 273);
eq('never back', scrollTarget({...line, value: 300}), 300);
eq('clamped to the end', scrollTarget({...line, y: 1990}), 1600);
eq('text shorter than the view', scrollTarget({...line, upper: 300}), 0);

// ---- glide
{
    let v = 0, t = 0, steady = true;
    while (v !== 100 && t < 5000) {
        const next = glide(v, 100, 16, TAU.normal);
        steady &&= next > v && next <= 100;
        v = next;
        t += 16;
    }
    ok('glides steadily and arrives', steady && v === 100 && t < 3000, `v=${v} t=${t}`);
}

if (failures) {
    print(`follow: ${failures} failed`);
    System.exit(1);
}
print('follow: all passed');
