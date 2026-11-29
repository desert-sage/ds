#!/usr/bin/env node
// SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
// SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
//
// gen -- write tools/tree-sitter-ds/queries/highlights.scm, the tree-sitter
// grammar's highlight queries, from the specification and grammar.js.
//
//     node scripts/release/tree-sitter/gen.mjs            write it
//     node scripts/release/tree-sitter/gen.mjs --check    exit 1 if the committed file is stale
//
// THE WORD LISTS ARE THE SPEC'S, NEVER TYPED HERE. A reserved word grammar.js
// spells is highlighted by its [LLEX.9.6] class, read through
// scripts/release/textmate/gen.mjs's words(), so the two grammars cannot disagree on a
// word; the types, builtins and aggregations are matched by name, and a dotted
// builtin (`math.floor`) by [LEXP.17.2]'s module and member. A word grammar.js
// spells that [LLEX.9.6] does not reserve is refused unless SOFT names the
// clause that leaves it unreserved, so a production cannot invent a keyword.
//
// grammar.js is read through a stand-in for tree-sitter's DSL, which records
// the terminals each rule spells and nothing else. The parser itself is
// `tree-sitter generate`'s. Node's standard library only.

import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { GrammarError, ROOT, words } from "../textmate/gen.mjs";

export { GrammarError, ROOT };
export const DIR = join(ROOT, "tools", "tree-sitter-ds");
export const GRAMMAR = join(DIR, "grammar.js");
export const OUT = join(DIR, "queries", "highlights.scm");
export const RUN = "node scripts/release/tree-sitter/gen.mjs";

/**
 * The words grammar.js spells that [LLEX.9.6] leaves unreserved, each with the
 * clause that says so.
 */
export const SOFT = Object.freeze({
    label: "[LUNI.4.3]: `label` is a keyword only before a string",
});

/** A reserved word's capture, by the set words() folds its [LLEX.9.6] class into. */
const CAPTURE = Object.freeze({
    declaration: "@keyword",
    action: "@keyword.function",
    operator: "@keyword.operator",
    constant: "@constant.builtin",
    clause: "@keyword",
    kwarg: "@keyword",
});

const BRACKETS = new Set(["(", ")", "[", "]", "{", "}"]);
const DELIMITERS = new Set([",", ".", ":"]);
const WORD = /^[A-Za-z_][A-Za-z0-9_]*$/;

/**
 * The terminals grammar.js spells, as anonymous nodes (`"schema"`, `"=="`), and
 * the rules that are a word alone (`null: $ => "null"`), which are named nodes.
 * @param {string} [path]
 * @returns {{ anonymous: string[], named: Record<string, string> }}
 */
export function terminals(path = GRAMMAR) {
    /** @typedef {{ k: string, m: unknown[] }} Node */
    /** @param {string} k @returns {(...m: unknown[]) => Node} */
    const node = (k) => (...m) => ({ k, m });
    const prec = Object.assign(node("prec"), { left: node("prec"), right: node("prec"), dynamic: node("prec") });
    const token = Object.assign(node("token"), { immediate: node("token") });
    const dsl = {
        grammar: (/** @type {unknown} */ def) => def,
        seq: node("seq"), choice: node("choice"), repeat: node("repeat"), repeat1: node("repeat1"),
        optional: node("optional"), field: node("field"), alias: node("alias"), blank: node("blank"),
        prec, token,
    };
    const $ = new Proxy({}, { get: (_, name) => ({ k: "symbol", m: [name] }) });
    /** @type {Set<string>} */
    const anonymous = new Set();
    /** @type {Record<string, string>} */
    const named = {};
    /** @param {unknown} x */
    const visit = (x) => {
        if (typeof x === "string") { anonymous.add(x); return; }
        if (x === null || typeof x !== "object" || x instanceof RegExp) return;
        const n = /** @type {Node} */ (x);
        // A token is one node: a string alone is that string's, anything else
        // is part of the named rule that holds it. An alias renames what it
        // holds, so its strings are not nodes of their own.
        if (n.k === "token") { if (typeof n.m[0] === "string") anonymous.add(n.m[0]); return; }
        if (n.k === "alias" || n.k === "symbol") return;
        // A field's or a precedence's first argument is its name or its level.
        for (const m of (n.k === "field" || n.k === "prec") ? n.m.slice(1) : n.m) visit(m);
    };
    // The DSL is global while grammar.js loads and while its rules run, which
    // is when they call it.
    const saved = Object.fromEntries(Object.keys(dsl).map((k) => [k, /** @type {any} */ (globalThis)[k]]));
    Object.assign(globalThis, dsl);
    try {
        const require = createRequire(import.meta.url);
        delete require.cache[require.resolve(path)];
        /** @type {{ rules: Record<string, (s: unknown) => unknown> }} */
        const def = require(path);
        for (const [name, rule] of Object.entries(def.rules)) {
            const body = rule($);
            if (typeof body === "string") named[name] = body;
            else visit(body);
        }
    } finally {
        for (const [k, v] of Object.entries(saved)) {
            if (v === undefined) delete /** @type {any} */ (globalThis)[k];
            else /** @type {any} */ (globalThis)[k] = v;
        }
    }
    const sorted = (/** @type {Iterable<string>} */ xs) => [...xs].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
    return { anonymous: sorted(anonymous), named };
}

/**
 * Each word grammar.js spells, with the set [LLEX.9.6] puts it in, or `soft`.
 * Refuses a word the table does not reserve and SOFT does not excuse, and a
 * SOFT word that is reserved or that the grammar does not spell.
 * @param {ReturnType<typeof words>} w
 * @param {ReturnType<typeof terminals>} t
 * @returns {Map<string, string>}
 */
export function classes(w, t) {
    /** @type {Map<string, string>} */
    const classOf = new Map(Object.entries(w.sets).flatMap(([s, ws]) => ws.map((x) => [x, s])));
    const spelled = [...t.anonymous, ...Object.values(t.named)].filter((x) => WORD.test(x));
    /** @type {Map<string, string>} */
    const out = new Map();
    for (const word of spelled) {
        const cls = classOf.get(word);
        if (cls !== undefined) out.set(word, cls);
        else if (Object.hasOwn(SOFT, word)) out.set(word, "soft");
        else throw new GrammarError(`grammar.js spells \`${word}\`, which [LLEX.9.6] does not reserve and SOFT does not name`);
    }
    for (const word of Object.keys(SOFT)) {
        if (classOf.has(word)) throw new GrammarError(`SOFT names \`${word}\`, which [LLEX.9.6] reserves: drop it from SOFT`);
        if (!out.has(word)) throw new GrammarError(`SOFT names \`${word}\`, which grammar.js does not spell`);
    }
    return out;
}

/** @param {string} s */
const q = (s) => JSON.stringify(s);
/** @param {string[]} xs */
const list = (xs) => xs.map(q).join(" ");

/**
 * The generated file's text.
 * @param {ReturnType<typeof words>} w
 * @param {ReturnType<typeof terminals>} t
 */
export function render(w, t) {
    const cls = classes(w, t);
    const anonymousWords = t.anonymous.filter((x) => WORD.test(x));
    /** @type {Map<string, string[]>} */
    const byCapture = new Map();
    for (const word of anonymousWords) {
        const set = /** @type {string} */ (cls.get(word));
        const capture = set === "soft" ? "@keyword" : CAPTURE[/** @type {keyof typeof CAPTURE} */ (set)];
        if (capture === undefined) throw new GrammarError(`grammar.js spells \`${word}\`, of [LLEX.9.6]'s ${set} set, as a keyword`);
        byCapture.set(capture, [...(byCapture.get(capture) ?? []), word]);
    }
    const punctuation = t.anonymous.filter((x) => !WORD.test(x) && x !== '"');
    /** @type {Map<string, string[]>} */
    const dotted = new Map();
    for (const name of w.dotted) {
        const [module, member] = name.split(".");
        dotted.set(module, [...(dotted.get(module) ?? []), member]);
    }
    const lines = [
        "; SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors",
        "; SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later",
        ";",
        "; GENERATED from [LLEX.9.6], [LEXP.17.2] and grammar.js. Do not edit: regenerate it.",
        "",
        "(comment) @comment",
        "(string) @string",
        "[(escape_sequence) (brace_escape)] @string.escape",
        "(interpolation (identifier) @variable)",
        "(format_spec) @string.special",
        "(regex) @string.regexp",
        "[(integer) (float) (unit_literal)] @number",
        "",
        "; declarations and the names they declare",
        "(schema_declaration name: (identifier) @type.definition)",
        "(rule_declaration name: (identifier) @function)",
        "(service_declaration name: (dotted_name) @function)",
        "(const_declaration name: (identifier) @constant)",
        "(field_declaration name: (identifier) @variable.member)",
        "(type_ref) @type",
        "(type) @type",
        "(attribute attribute: (identifier) @variable.member)",
        "(kwarg name: (identifier) @variable.parameter)",
        "(flag) @attribute",
        "",
        "; [LLEX.9.6]'s types, builtins and aggregations, and [LEXP.17.2]'s dotted builtins",
        `((identifier) @type.builtin (#any-of? @type.builtin ${list(w.sets.type)}))`,
        `(call function: (identifier) @function.builtin (#any-of? @function.builtin ${list(w.sets.builtin)}))`,
        `(series_line aggregation: (identifier) @function.builtin)`,
        ...[...dotted].map(([module, members]) => "(call function: (attribute object: (identifier) @module"
            + ` attribute: (identifier) @function.builtin) (#eq? @module ${q(module)})`
            + ` (#any-of? @function.builtin ${list(members)}))`),
        "",
        "; the words grammar.js spells, by [LLEX.9.6]'s class",
        ...Object.entries(t.named).filter(([, v]) => WORD.test(v))
            .map(([rule, word]) => `(${rule}) ${CAPTURE[/** @type {keyof typeof CAPTURE} */ (cls.get(word))] ?? "@keyword"}`),
        ...[...byCapture].map(([capture, ws]) => `[${list(ws)}] ${capture}`),
        "",
        `[${list(punctuation.filter((p) => BRACKETS.has(p)))}] @punctuation.bracket`,
        `[${list(punctuation.filter((p) => DELIMITERS.has(p)))}] @punctuation.delimiter`,
        `[${list(punctuation.filter((p) => !BRACKETS.has(p) && !DELIMITERS.has(p)))}] @operator`,
    ];
    return `${lines.join("\n")}\n`;
}

/**
 * The committed file is missing or differs from what the tables and grammar.js
 * generate.
 * @param {string} [root]
 */
export function stale(root = ROOT) {
    const want = render(words(root), terminals(join(root, relative(ROOT, GRAMMAR))));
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
                process.stderr.write(`gen: ${rel} is stale against its clauses and grammar.js; run \`${RUN}\`\n`);
                return 1;
            }
            process.stdout.write(`gen: ${rel} is current\n`);
            return 0;
        }
        writeFileSync(OUT, render(words(), terminals()));
        process.stdout.write(`gen: wrote ${rel}\n`);
        return 0;
    } catch (err) {
        if (!(err instanceof GrammarError)) throw err;
        process.stderr.write(`gen: ${err.message}\n`);
        return 1;
    }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === resolve(process.argv[1])) process.exitCode = main();
