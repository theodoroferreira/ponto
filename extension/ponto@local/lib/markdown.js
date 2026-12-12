// Minimal Markdown → Pango markup for the answer card. Pure JS (no gi imports)
// so it can be tested with plain gjs. Any prefix of a streamed answer must
// produce well-formed markup: unclosed markers stay literal, an unclosed code
// fence runs to the end of the text.

// ---- coding answers --------------------------------------------------------
// Coding answers (UMPIRE script) get a wider card. They are recognised by an
// UMPIRE heading on any line (a follow-up may open with one spoken line) or a
// code fence. Returns true/false, or null while it cannot tell yet: nothing
// written, or a first line that is a heading still being streamed.

const CODE_HEADING = /^#{1,3}[ \t]*(Language Detected|Understand|Match|Plan|Implement|Review|Evaluate|Unblock)\b/m;

export function isCodeAnswer(text) {
    const s = text.trimStart();
    if (!s)
        return null;
    if (s.includes('```') || CODE_HEADING.test(s))
        return true;
    if (s.startsWith('#') && !s.includes('\n'))
        return null;
    return false;
}

function escape(text) {
    return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

// ---- LaTeX math → plain Unicode text -------------------------------------
// The model sometimes writes math as LaTeX ($\max(a) \le b$). The panel cannot
// render it, so math spans become readable text. Code is never touched.

const SYMBOLS = {
    le: '≤', leq: '≤', ge: '≥', geq: '≥', ne: '≠', neq: '≠', lt: '<', gt: '>',
    times: '×', cdot: '·', div: '÷', pm: '±', approx: '≈', equiv: '≡', sim: '~',
    to: '→', rightarrow: '→', leftarrow: '←', Rightarrow: '⇒', Leftarrow: '⇐',
    leftrightarrow: '↔', iff: '⇔', implies: '⇒', mapsto: '↦',
    infty: '∞', in: '∈', notin: '∉', subset: '⊂', subseteq: '⊆', cup: '∪', cap: '∩',
    emptyset: '∅', forall: '∀', exists: '∃', neg: '¬', land: '∧', lor: '∨',
    oplus: '⊕', sum: 'Σ', prod: 'Π', lfloor: '⌊', rfloor: '⌋', lceil: '⌈', rceil: '⌉',
    ldots: '…', dots: '…', cdots: '…', langle: '⟨', rangle: '⟩', mid: '|',
    alpha: 'α', beta: 'β', gamma: 'γ', delta: 'δ', Delta: 'Δ', epsilon: 'ε',
    theta: 'θ', lambda: 'λ', mu: 'μ', pi: 'π', sigma: 'σ', phi: 'φ', omega: 'ω',
    Theta: 'Θ', Omega: 'Ω', bmod: 'mod', mod: 'mod',
    quad: ' ', qquad: ' ', left: '', right: '', displaystyle: '',
};
const SUPER = {
    0: '⁰', 1: '¹', 2: '²', 3: '³', 4: '⁴', 5: '⁵', 6: '⁶', 7: '⁷', 8: '⁸', 9: '⁹',
    '+': '⁺', '-': '⁻', '=': '⁼', '(': '⁽', ')': '⁾', n: 'ⁿ', i: 'ⁱ', k: 'ᵏ', m: 'ᵐ',
    x: 'ˣ', a: 'ᵃ', b: 'ᵇ', c: 'ᶜ', d: 'ᵈ', e: 'ᵉ', j: 'ʲ', t: 'ᵗ',
};
const SUB = {
    0: '₀', 1: '₁', 2: '₂', 3: '₃', 4: '₄', 5: '₅', 6: '₆', 7: '₇', 8: '₈', 9: '₉',
    '+': '₊', '-': '₋', '=': '₌', '(': '₍', ')': '₎', a: 'ₐ', e: 'ₑ', h: 'ₕ', i: 'ᵢ',
    j: 'ⱼ', k: 'ₖ', l: 'ₗ', m: 'ₘ', n: 'ₙ', o: 'ₒ', p: 'ₚ', r: 'ᵣ', s: 'ₛ', t: 'ₜ',
    u: 'ᵤ', v: 'ᵥ', x: 'ₓ',
};

function script(marker, body) {
    const table = marker === '^' ? SUPER : SUB;
    const chars = [...body.replace(/\s+/g, '')];
    if (chars.length && chars.every(c => c in table))
        return chars.map(c => table[c]).join('');
    return chars.length === 1 ? `${marker}${body}` : `${marker}(${body})`;
}

function wrap(part) {
    return /^[\w.]+$/.test(part) ? part : `(${part})`;
}

function mathToText(math) {
    let s = math;
    s = s.replace(/\\(?:text|textbf|textit|mathrm|mathbf|mathit|operatorname)\s*\{([^{}]*)\}/g, '$1');
    s = s.replace(/\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}/g, (_, a, b) => `${wrap(a)}/${wrap(b)}`);
    s = s.replace(/\\sqrt\s*\{([^{}]*)\}/g, (_, a) => `√${wrap(a)}`);
    s = s.replace(/\\pmod\s*\{([^{}]*)\}/g, ' mod $1');
    s = s.replace(/\\pmod\b/g, ' mod');
    s = s.replace(/\\([{}%_&#$])/g, '$1');
    s = s.replace(/\\[,;:! ]/g, ' ');
    s = s.replace(/\\([a-zA-Z]+)/g, (_, name) => name in SYMBOLS ? SYMBOLS[name] : name);
    s = s.replace(/([_^])\{([^{}]*)\}/g, (_, marker, body) => script(marker, body));
    s = s.replace(/([_^])([A-Za-z0-9+\-=])/g, (_, marker, body) => script(marker, body));
    s = s.replace(/[{}]/g, '');
    return s.replace(/[ \t]{2,}/g, ' ').trim();
}

// $$…$$, \(…\), \[…\] and $…$ (a "$" followed by non-space, closed by a "$"
// after non-space and not followed by a digit, so "$5 and $10" is left alone).
function latexToText(text) {
    return text
        .replace(/\$\$([^$]+?)\$\$/g, (_, m) => mathToText(m))
        .replace(/\\\((.+?)\\\)/g, (_, m) => mathToText(m))
        .replace(/\\\[(.+?)\\\]/g, (_, m) => mathToText(m))
        .replace(/\$(?=\S)([^$\n]*?\S)\$(?!\d)/g, (_, m) => mathToText(m));
}

// ---- Markdown -----------------------------------------------------------

// style (optional): {accent, codeBg: [colour, alpha %], codeText}. Without it
// the output is plain Pango (<b>, <tt>, <i>), as the tests expect.
function codeSpan(text, st) {
    if (!st)
        return `<tt>${escape(text)}</tt>`;
    const [bg, alpha] = st.codeBg;
    return `<span font_family="monospace" size="90%" background="${bg}" bgalpha="${alpha}%">` +
        `\u2009${escape(text)}\u2009</span>`;
}

function codeBlock(lines, st) {
    if (!st)
        return `<tt>${escape(lines.join('\n'))}</tt>`;
    return `<span font_family="monospace" size="88%" foreground="${st.codeText}">` +
        `${escape(lines.join('\n'))}</span>`;
}

function inline(raw, st = null) {
    let out = '';
    const parts = raw.split('`');
    // Odd number of parts = balanced backticks; a trailing unmatched backtick
    // leaves its tail as plain text.
    const closedPairs = parts.length % 2 === 1 ? parts.length : parts.length - 1;
    for (let i = 0; i < parts.length; i++) {
        if (i % 2 === 1 && i < closedPairs) {
            out += codeSpan(parts[i], st);
        } else {
            const text = latexToText(i % 2 === 1 ? `\`${parts[i]}` : parts[i]);
            out += escape(text).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');
        }
    }
    return out;
}

function line(raw, st) {
    let m;
    if ((m = raw.match(/^#{1,6}\s+(.*)$/))) {
        if (!st)
            return `<b>${inline(m[1])}</b>`;
        // Section label: small, bold, spaced capitals in the accent colour.
        return `<span size="72%" weight="bold" letter_spacing="1100" foreground="${st.accent}">` +
            `${inline(m[1].toUpperCase(), st)}</span>`;
    }
    if ((m = raw.match(/^\s*[-*]\s+(.*)$/)))
        return `• ${inline(m[1], st)}`;
    if ((m = raw.match(/^>\s?(.*)$/)))
        return `<i>${inline(m[1], st)}</i>`;
    return inline(raw, st);
}

// Styled output: a blank line or the gap before a heading is a short line,
// not a whole empty one.
const SPACER = '<span size="45%"> </span>';

export function markdownToPango(md, style = null) {
    const out = [];
    let code = null;
    const spacer = () => {
        if (out.length && out[out.length - 1] !== SPACER)
            out.push(SPACER);
    };
    for (const raw of md.split('\n')) {
        if (raw.trimStart().startsWith('```')) {
            if (code === null) {
                code = [];
            } else {
                out.push(codeBlock(code, style));
                code = null;
            }
            continue;
        }
        if (code !== null)
            code.push(raw);
        else if (style && !raw.trim())
            spacer();
        else if (style && /^#{1,6}\s/.test(raw)) {
            spacer();
            out.push(line(raw, style));
        } else {
            out.push(line(raw, style));
        }
    }
    if (code !== null)
        out.push(codeBlock(code, style));
    return out.join('\n');
}
