#!/usr/bin/env node
// SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
// SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
//
// gen -- write tools/textmate-ds/ds.tmLanguage.json, the TextMate grammar for
// DS, from the specification.
//
//     node scripts/release/textmate/gen.mjs            write it
//     node scripts/release/textmate/gen.mjs --check    exit 1 if the committed file is stale
//
// THE WORD LISTS ARE THE SPEC'S, NEVER TYPED HERE. [LLEX.9.6] is the one table
// of the words DS reserves: each row's word, what reserves it, and for a word the
// grammar reserves its LLEX.9.8 class. [LEXP.17.2] names every builtin
// function, `math.floor` and `distance.euclidean` among them. Both are read
// from the clauses' tables, and a value either table holds that this file has no set for is
// refused, so a new class fails here rather than going unhighlighted.
//
// THE PATTERNS ARE LLEX'S, each citing its clause, and they follow
// tools/ds_lexer's (the Pygments lexer the books use) wherever the two must
// agree: a slot read's name is never a keyword ([LLEX.9.5]), a regex literal
// follows `~` or `!~` only ([LREG.6.1]), and a unit literal is a number, an
// optional `_` and a suffix ([LLEX.12]).
//
// Everything in the output is this file's: the grammar is generated whole, not
// spliced, so the JSON never holds a hand edit. test/textmate.test.mjs in dsdb
// imports render() and stale(), and tokenizes the corpus with vscode-textmate.
// Node's standard library only.

import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

export const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
export const OUT = join(ROOT, "tools", "textmate-ds", "ds.tmLanguage.json");
export const RUN = "node scripts/release/textmate/gen.mjs";

const LLEX = ["specs/language/LEXER/LLEX.9.6.json", ["Word", "Reserved by", "Class"]];
const LEXP = ["specs/language/EXPRESSIONS/LEXP.17.2.json", ["Name"]];

/**
 * Each set's scope, stated once: what a theme colours it as. A word the
 * grammar reserves goes by its LLEX.9.8 class; any other by what reserves it.
 */
export const SCOPES = Object.freeze({
    declaration: "keyword.declaration.ds",
    action: "keyword.control.action.ds",
    operator: "keyword.operator.word.ds",
    constant: "constant.language.ds",
    clause: "keyword.other.clause.ds",
    type: "support.type.ds",
    builtin: "support.function.ds",
    kwarg: "keyword.other.kwarg.ds",
});

/** [LLEX.9.6]'s two columns, folded into the sets above; every value either holds has an entry. */
const SETS = Object.freeze({
    "grammar/declaration": "declaration",
    "grammar/action": "action",
    "grammar/operator": "operator",
    "grammar/constant": "constant",
    "grammar/clause": "clause",
    "type/": "type",
    "builtin/": "builtin",
    "aggregation/": "builtin",
    "alias/": "builtin",
    "kwarg/": "kwarg",
});

/** The order the sets are tried in, as ds_lexer tries its. */
const ORDER = ["type", "constant", "declaration", "operator", "action", "clause", "builtin", "kwarg"];

/**
 * The declarations whose next word is the name they declare, and what that
 * name is scoped as. Each must be a declaration word of [LLEX.9.6].
 */
const NAMED = Object.freeze({
    rule: "entity.name.function.rule.ds",
    schema: "entity.name.type.schema.ds",
    service: "entity.name.function.service.ds",
});

export class GrammarError extends Error {}

/**
 * A clause's table rows, by the columns asked for.
 * @param {string} root
 * @param {[string, string[]]} which
 * @returns {string[][]}
 */
function table(root, [path, columns]) {
    const data = JSON.parse(readFileSync(join(root, path), "utf8")).data ?? {};
    const have = Array.isArray(data.columns) ? data.columns : [];
    const missing = columns.filter((c) => !have.includes(c));
    if (missing.length) throw new GrammarError(`${path}: columns are ${JSON.stringify(have)}, missing ${JSON.stringify(missing)}`);
    if (!Array.isArray(data.rows) || !data.rows.length) throw new GrammarError(`${path}: the table has no rows`);
    const at = columns.map((c) => have.indexOf(c));
    return data.rows.map((row) => at.map((i) => row[i]));
}

/** @param {string[]} xs */
const sorted = (xs) => [...new Set(xs)].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));

/**
 * The words, by set, and the dotted builtins apart: a dotted name is matched
 * whole, before a `.` reads as a slot access.
 * @param {string} [root]
 * @returns {{ sets: Record<string, string[]>, dotted: string[] }}
 */
export function words(root = ROOT) {
    /** @type {Record<string, string[]>} */
    const sets = Object.fromEntries(ORDER.map((s) => [s, []]));
    /** @type {Set<string>} */
    const reserved = new Set();
    for (const [word, by, cls] of table(root, LLEX)) {
        const set = SETS[/** @type {keyof typeof SETS} */ (`${by}/${cls ?? ""}`)];
        if (set === undefined)
            throw new GrammarError(`${LLEX[0]}: \`${word}\` is reserved by \`${by}\` with class \`${cls}\`, which has no set here`);
        sets[set].push(word);
        reserved.add(word);
    }
    /** @type {string[]} */
    const dotted = [];
    for (const [name] of table(root, LEXP)) {
        if (!/^[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)?$/.test(name))
            throw new GrammarError(`${LEXP[0]}: \`${name}\` is not a builtin's name`);
        if (name.includes(".")) dotted.push(name);
        // A name the grammar also reserves (`count`, `cached`) is that word.
        else if (!reserved.has(name)) sets.builtin.push(name);
    }
    for (const word of Object.keys(NAMED))
        if (!sets.declaration.includes(word))
            throw new GrammarError(`${LLEX[0]}: \`${word}\` is not a declaration word, and this grammar names what it declares`);
    for (const s of ORDER) sets[s] = sorted(sets[s]);
    return { sets, dotted: sorted(dotted) };
}

/** @param {string} s */
const escape = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
/** @param {string[]} ws */
const alternation = (ws) => `\\b(?:${[...ws].sort((a, b) => b.length - a.length || (a < b ? -1 : 1)).map(escape).join("|")})\\b`;

// ── the patterns, each from the clause that defines it ──────────────────────

/** [LLEX.10.1]: NAME, over XID; Oniguruma's \w is Unicode's. */
const NAME = "[^\\W\\d]\\w*";
/** [LLEX.11.1]: DEC_LIT, one `_` between two digits. */
const DEC = "[0-9](?:_?[0-9])*";
/** [LLEX.11.2]: the exponent. */
const EXP = "[eE][+-]?[0-9](?:_?[0-9])*";
/** [LLEX.12.2] and [LLEX.12.2.1]: the unit glyphs and the look-alikes the compiler folds to them. */
const GLYPHS = "°′″ΩµÅμΩʹʺ";
const CONT = `A-Za-z0-9_${GLYPHS}ₙ`;
/**
 * [LLEX.12]: UNIT_LIT ::= DEC_PREFIX '_'? UNIT_SUFFIX. [LLEX.11.3.1] withholds a
 * bare `i`/`j` and an `e`/`E` followed by an exponent from the suffix, which
 * leaves `1e6` to FLOAT_LIT; a suffix continues with `_` but never opens with
 * one. As ds_lexer's `_UNIT`.
 */
const UNIT = `${DEC}(?:\\.${DEC})?(?:${EXP})?_?(?:[eE](?![+\\-0-9])[${CONT}]*|[ij][${CONT}]+|[A-DF-Za-df-hk-z${GLYPHS}][${CONT}]*)`;

/**
 * The grammar, as an object in the key order it is written in.
 * @param {ReturnType<typeof words>} w
 */
export function grammar(w) {
    /** @type {Record<string, unknown>} */
    const repository = {
        comment: {
            comment: "[LLEX.4.1]: `#` to the end of the line, outside a string.",
            name: "comment.line.number-sign.ds",
            match: "#.*$",
        },
        "string-triple": {
            comment: "[LLEX.13]: TRIPLE_STR, which may span lines ([LLEX.13.1.2]).",
            name: "string.quoted.triple.ds",
            begin: '"""',
            end: '"""',
            patterns: [{ include: "#string-content" }],
        },
        string: {
            comment: "[LLEX.13]: SINGLE_STR, which no raw newline may enter ([LLEX.13.1.1]): an unclosed one ends with its line.",
            name: "string.quoted.double.ds",
            begin: '"',
            end: '"|$',
            patterns: [{ include: "#string-content" }],
        },
        "string-content": {
            patterns: [
                {
                    comment: "[LGRA.2.9.1]: ESCAPE_SEQ.",
                    name: "constant.character.escape.ds",
                    match: "\\\\(?:[\"'\\\\ntr]|x[0-9A-Fa-f]{2}|u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8})",
                },
                {
                    comment: "[LLEX.13.1.3]: an unknown escape is an error.",
                    name: "invalid.illegal.escape.ds",
                    match: "\\\\.",
                },
                {
                    comment: "[LGRA.2.9.6.7]: `{{` and `}}` are literal braces.",
                    name: "constant.character.escape.brace.ds",
                    match: "\\{\\{|\\}\\}",
                },
                {
                    comment: "[LGRA.2.9.6.1]: an interpolation site, a path and an optional format, with no whitespace ([LGRA.2.9.6.6]).",
                    name: "meta.interpolation.ds",
                    match: `(\\{)(${NAME}(?:\\.${NAME}|\\[[0-9]+\\])*)(?:(:)([^{}"\\s]*))?(\\})`,
                    captures: {
                        1: { name: "punctuation.section.interpolation.begin.ds" },
                        2: { name: "variable.other.interpolated.ds" },
                        3: { name: "punctuation.separator.format.ds" },
                        4: { name: "constant.other.format.ds" },
                        5: { name: "punctuation.section.interpolation.end.ds" },
                    },
                },
            ],
        },
        "declaration-name": {
            comment: "A declaration and the name it declares.",
            patterns: Object.entries(NAMED).map(([word, scope]) => ({
                match: `\\b(${word})\\s+(${NAME}(?:\\.${NAME})*)`,
                captures: { 1: { name: SCOPES.declaration }, 2: { name: scope } },
            })),
        },
        regex: {
            comment: "[LREG.6.1]: a regex literal follows `~` or `!~` only ([LREG.5.1]).",
            match: "(!?~)\\s*(/(?:[^/\\\\\\n]|\\\\.)+/[A-Za-z]*)",
            captures: { 1: { name: "keyword.operator.ds" }, 2: { name: "string.regexp.ds" } },
        },
        "dotted-builtin": {
            comment: "[LEXP.17.2]: a dotted builtin, whole, before its `.` reads as a slot access.",
            name: SCOPES.builtin,
            match: alternation(w.dotted),
        },
        "slot-read": {
            comment: "[LLEX.9.5]: the name after `.` is a slot, whatever it spells.",
            match: `(\\.)(${NAME})`,
            captures: { 1: { name: "punctuation.accessor.ds" }, 2: { name: "variable.other.property.ds" } },
        },
        ...Object.fromEntries(ORDER.map((s) => [`words-${s}`, {
            comment: s === "builtin" ? "[LLEX.9.6] and [LEXP.17.2]: the builtins and the aggregations."
                : `[LLEX.9.6]: the ${s} words.`,
            name: SCOPES[/** @type {keyof typeof SCOPES} */ (s)],
            match: alternation(w.sets[s]),
        }])),
        number: {
            patterns: [
                { comment: "[LLEX.11.1]: HEX_LIT.", name: "constant.numeric.integer.hexadecimal.ds", match: "\\b0x[0-9A-Fa-f](?:_?[0-9A-Fa-f])*\\b" },
                { comment: "[LLEX.11.1]: BIN_LIT.", name: "constant.numeric.integer.binary.ds", match: "\\b0b[01](?:_?[01])*\\b" },
                { comment: "[LLEX.11.1]: OCT_LIT.", name: "constant.numeric.integer.octal.ds", match: "\\b0o[0-7](?:_?[0-7])*\\b" },
                { comment: "[LLEX.12]: UNIT_LIT.", name: "constant.numeric.unit.ds", match: `\\b${UNIT}` },
                { comment: "[LLEX.11.2]: FLOAT_LIT, both sides of the point ([LLEX.11.2.1]).", name: "constant.numeric.float.ds", match: `\\b(?:${DEC}\\.${DEC}(?:${EXP})?|${DEC}${EXP})\\b` },
                { comment: "[LLEX.11.1]: DEC_LIT.", name: "constant.numeric.integer.decimal.ds", match: `\\b${DEC}\\b` },
            ],
        },
        operator: {
            comment: "[LLEX.8.1.1] longest match: [LLEX.8.3.2]'s tokens, with `..`, `::` and `??` ([LLEX.10.8.5]), then the single characters.",
            name: "keyword.operator.ds",
            match: "->|\\.\\.|::|\\?\\?|==|!=|<=|>=|<<|>>|\\*\\*|//|[+\\-*/%<>|&^=:!?@~]",
        },
        punctuation: {
            name: "punctuation.ds",
            match: "[()\\[\\]{},.]",
        },
    };
    return {
        name: "DS",
        scopeName: "source.ds",
        fileTypes: ["ds"],
        comment: "GENERATED from [LLEX.9.6] and [LEXP.17.2]. Do not edit: regenerate it.",
        patterns: [
            { include: "#comment" },
            { include: "#string-triple" },
            { include: "#string" },
            { include: "#declaration-name" },
            { include: "#regex" },
            { include: "#dotted-builtin" },
            { include: "#slot-read" },
            ...ORDER.map((s) => ({ include: `#words-${s}` })),
            { include: "#number" },
            { include: "#operator" },
            { include: "#punctuation" },
        ],
        repository,
    };
}

/**
 * The generated file's text.
 * @param {ReturnType<typeof words>} w
 */
export function render(w) {
    return `${JSON.stringify(grammar(w), null, 2)}\n`;
}

/**
 * The committed file is missing or differs from what the tables generate.
 * @param {string} [root]
 */
export function stale(root = ROOT) {
    const want = render(words(root));
    try {
        return readFileSync(join(root, relative(ROOT, OUT)), "utf8") !== want;
    } catch {
        return true;
    }
}

function main() {
    const check = process.argv.includes("--check");
    const rel = relative(ROOT, OUT);
    try {
        if (check) {
            if (stale()) {
                process.stderr.write(`gen: ${rel} is stale against its clauses; run \`${RUN}\`\n`);
                return 1;
            }
            process.stdout.write(`gen: ${rel} is current\n`);
            return 0;
        }
        writeFileSync(OUT, render(words()));
        process.stdout.write(`gen: wrote ${rel}\n`);
        return 0;
    } catch (err) {
        if (!(err instanceof GrammarError)) throw err;
        process.stderr.write(`gen: ${err.message}\n`);
        return 1;
    }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === resolve(process.argv[1])) process.exitCode = main();
