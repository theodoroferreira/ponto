// Run: gjs -m extension/tests/markdown.test.js
import System from 'system';
import {isCodeAnswer, markdownToPango} from '../ponto@local/lib/markdown.js';

let failures = 0;
function check(name, got, want) {
    if (got !== want) {
        failures++;
        print(`FAIL ${name}\n  got:  ${JSON.stringify(got)}\n  want: ${JSON.stringify(want)}`);
    }
}

const cases = [
    ['escapes', 'a < b && c > d', 'a &lt; b &amp;&amp; c &gt; d'],
    ['bold', '**bold**', '<b>bold</b>'],
    ['inline code', 'use `x<y`', 'use <tt>x&lt;y</tt>'],
    ['bold not inside code', '`**x**`', '<tt>**x**</tt>'],
    ['code block', '```py\nif a<b:\n  pass\n```', '<tt>if a&lt;b:\n  pass</tt>'],
    ['open code block', '```py\nif a<b:', '<tt>if a&lt;b:</tt>'],
    ['open fence only', '```', '<tt></tt>'],
    ['unclosed bold', '**unclosed', '**unclosed'],
    ['unclosed backtick', 'a `b', 'a `b'],
    ['bullet', '- item', '• item'],
    ['star bullet', '* item', '• item'],
    ['heading', '## Title', '<b>Title</b>'],
    ['quote', '> quoted', '<i>quoted</i>'],
    ['quote with bold', '> **why** O(n)?', '<i><b>why</b> O(n)?</i>'],
    ['lines', 'a\nb', 'a\nb'],
    ['empty', '', ''],
    ['amp entity stays literal', '&amp;', '&amp;amp;'],
    // LaTeX math the model sometimes emits becomes readable Unicode text.
    ['latex inline', 'test in $O(n)$ time', 'test in O(n) time'],
    ['latex block compare', 'each $\\max(\\text{block}_i) \\le \\min(\\text{block}_{i+1})$',
        'each max(blockᵢ) ≤ min(blockᵢ₊₁)'],
    ['latex pmod', '$A[j] > A[(j+1) \\pmod k]$', 'A[j] &gt; A[(j+1) mod k]'],
    ['latex escape after convert', '$a \\lt b$ and $x<y$', 'a &lt; b and x&lt;y'],
    ['latex symbols', '$a \\ge b \\neq c \\times d \\to e$', 'a ≥ b ≠ c × d → e'],
    ['latex superscript', '$O(n^2)$ and $2^{10}$', 'O(n²) and 2¹⁰'],
    ['latex sub fallback', '$x_{best}$', 'x_(best)'],
    ['latex log frac', '$O(n \\log n)$, $\\frac{n}{2}$', 'O(n log n), n/2'],
    ['latex display', '$$\\sum_{i=1}^{n} i$$', 'Σᵢ₌₁ⁿ i'],
    ['latex paren delimiters', '\\(k \\le n\\)', 'k ≤ n'],
    ['latex in bold', '**$O(1)$ space**', '<b>O(1) space</b>'],
    ['dollar amounts untouched', 'costs $5 and $10', 'costs $5 and $10'],
    ['lone dollar while streaming', 'cost is $\\max(', 'cost is $\\max('],
    ['latex not in inline code', '`$x$`', '<tt>$x$</tt>'],
    ['latex not in code block', '```\nprint("$\\\\max$")\n```', '<tt>print("$\\\\max$")</tt>'],
];
for (const [name, input, want] of cases)
    check(name, markdownToPango(input), want);

// Every prefix of a streamed answer must be well-formed Pango markup.
const sample = '**Approach:** map `a<b`.\n\n```python\nif x < y and z > 0:\n    return **x**\n```\n- Time: O(n) & `fast`\n> **why?** because\n## Done';
const TAG = /<(\/?)(b|i|tt)>/g;
for (let n = 0; n <= sample.length; n++) {
    const out = markdownToPango(sample.slice(0, n));
    const stack = [];
    let ok = true;
    for (const m of out.matchAll(TAG)) {
        if (m[1] === '') {
            stack.push(m[2]);
        } else if (stack.pop() !== m[2]) {
            ok = false;
        }
    }
    const stray = out.replace(TAG, '').includes('<') || out.replace(TAG, '').includes('>');
    if (!ok || stack.length || stray) {
        failures++;
        print(`FAIL prefix ${n}: ${JSON.stringify(out)}`);
        break;
    }
}

// isCodeAnswer: true = coding answer (wide card), false = prose, null = not
// known yet (keep the current width).
const codeCases = [
    ['empty', '', null],
    ['whitespace', '  \n', null],
    ['heading line not finished', '# Language Det', null],
    ['language detected', '# Language Detected: Python\n', true],
    ['understand', '# Understand\nSo the problem is', true],
    ['follow-up opens with a spoken line', 'Good point, let me fix that.\n\n# Implement\n', true],
    ['unblock', '# Unblock\nLet me try a small example.', true],
    ['spoken answer', '# Answer\nA hash map stores key-value pairs.', false],
    ['plain prose', 'A hash map stores', false],
    ['prose with a code block', '# Answer\nLike this:\n```py\nd = {}\n', true],
    ['heading word inside text', '# Answer\nMy plan is to use a heap.', false],
    ['bold is not a heading', '**Understand** the input', false],
];
for (const [name, text, want] of codeCases)
    check(`isCodeAnswer ${name}`, isCodeAnswer(text), want);

if (failures) {
    print(`${failures} failure(s)`);
    System.exit(1);
}
print('markdown: all passed');
