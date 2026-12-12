// Voice scrolling: where in the answer the user is reading, from what was just
// heard. Pure JS (no gi imports) so it can be tested with plain gjs.
//
// The engine sends the last words of the speech in progress about twice a
// second. locate() looks for them just ahead of the current word; the farther
// the jump, the more words in a row it takes, so improvising with words that
// also appear in the text hardly moves it. The same text is often heard twice
// (a partial that did not change, then the final text), so words the current
// place already explains do not count for a later, similar phrase. The
// position only goes forward.

export const RELEASE_MS = 2000;  // the voice lets go of the text for this long
export const TAU = {fast: 150, normal: 350, smooth: 700};  // glide time constant, ms

const TAIL = 6;      // last words heard
const NEAR = 4;      // words ahead that two matches in a row can reach
const SHORT = 5;     // two words shorter than this ("e com") are not enough
const MID = 10;      // three in a row; farther needs four
const SNAP_PX = 0.5;

// Words without accents, case or punctuation, each with the index of its
// first character (Unicode characters, as Clutter.Text counts them).
export function splitWords(text) {
    const out = [];
    let raw = '', start = 0, i = 0;
    const push = () => {
        const word = raw.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()
            .replace(/[^\p{L}\p{N}]/gu, '');
        if (word)
            out.push({word, start});
        raw = '';
    };
    for (const ch of text) {
        if (/\s/u.test(ch)) {
            push();
        } else {
            if (!raw)
                start = i;
            raw += ch;
        }
        i++;
    }
    push();
    return out;
}

function editDistance(a, b) {
    let prev = Array.from({length: b.length + 1}, (_, j) => j);
    for (let i = 1; i <= a.length; i++) {
        const cur = [i];
        for (let j = 1; j <= b.length; j++) {
            cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1,
                prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
        }
        prev = cur;
    }
    return prev[b.length];
}

// Equal, or a small transcription slip in a word that is not short.
export function sameWord(a, b) {
    if (a === b)
        return true;
    const shorter = Math.min(a.length, b.length);
    const slips = shorter >= 8 ? 2 : 1;
    return shorter >= 4 && Math.abs(a.length - b.length) <= slips && editDistance(a, b) <= slips;
}

// How many words in a row match, ending at words[end] and at the tail's end.
function matchRun(words, end, tail) {
    let run = 0;
    while (run < tail.length && end - run >= 0 &&
        sameWord(words[end - run].word, tail[tail.length - 1 - run]))
        run++;
    return run;
}

// Index of the last word heard, or null. Looks after `pos`, or anywhere in
// `range` ({first, last}) when given.
export function locate(words, pos, heard, range = null) {
    const tail = splitWords(heard).slice(-TAIL).map(w => w.word);
    const base = range ? range.first - 1 : pos;
    const last = range ? range.last : words.length - 1;
    const near = tail.slice(-2).every(w => w.length < SHORT) ? 3 : 2;
    let best = null, bestValue = -Infinity;
    // What was heard may be what was just read: a later place must match more.
    for (let end = Math.max(0, pos - TAIL); !range && end <= pos; end++) {
        const run = matchRun(words, end, tail);
        if (run >= 2)
            bestValue = Math.max(bestValue, run);
    }
    for (let end = base + 1; end <= last; end++) {
        const run = matchRun(words, end, tail);
        const ahead = end - base;
        const need = range || (ahead > NEAR && ahead <= MID) ? 3 : ahead <= NEAR ? near : 4;
        const value = run - 0.05 * ahead;  // among equals, the nearest
        if (run >= need && value > bestValue) {
            best = end;
            bestValue = value;
        }
    }
    return best;
}

export class Follower {
    constructor() {
        this.reset();
    }

    // A new answer: read from its start.
    reset() {
        this.pos = -1;  // last word read
        this._paused = false;
        this._seeking = false;  // find the place again among the words in view
        this._until = -Infinity;
    }

    // The user chose another place: let go, then pick up the reading there.
    release(now) {
        this._paused = false;
        this._seeking = true;
        this._until = now + RELEASE_MS;
    }

    // Ignore the voice until reset() or release().
    pause() {
        this._paused = true;
    }

    get paused() {
        return this._paused;
    }

    // Whether what was heard is somewhere in view, without following it.
    isReading(words, heard, visible) {
        const range = visible();
        return range !== null && locate(words, this.pos, heard, range) !== null;
    }

    // visible() -> {first, last} (word indices) or null. Returns the new
    // position, or null when it did not move.
    hear(words, heard, now, visible) {
        if (this._paused || now < this._until)
            return null;
        const range = this._seeking ? visible() : null;
        if (this._seeking && !range)
            return null;
        const found = locate(words, this.pos, heard, range);
        if (found !== null) {
            this.pos = found;
            this._seeking = false;
        }
        return found;
    }
}

// Scroll value that puts the centre of a line (y, height, in content px) at
// percent% of the view. Never before the current value nor past the end.
export function scrollTarget({y, height, value, page, upper, percent}) {
    const wanted = y + height / 2 - page * percent / 100;
    return Math.max(value, Math.min(wanted, upper - page));
}

// One step of a smooth approach to target.
export function glide(value, target, dt, tau) {
    const next = target + (value - target) * Math.exp(-dt / tau);
    return Math.abs(target - next) < SNAP_PX ? target : next;
}
