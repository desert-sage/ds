// SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
// SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
//
// Completion: what may be written at a position, read from the line before
// the cursor and the program's tree. The lists are the spec's, generated into
// registries.js: the grammar's words by class ([LLEX.9.6]), the builtin
// functions ([LEXP.17.2]), the aggregations, the builtin types ([LGRA.22.8]).
//
// Positions are the tree's: lines 1-based, columns in code points. The tree
// may be the last good one while an edit does not parse; it answers for the
// program's names, and the line's own text says where the cursor is.
//
// The program, where the server gives it (references.js `program`), is the
// file and every library it imports, resolved as the compiler resolves them.
// It answers for what the imports bring: a library's schemas and constants
// after its qualifier and any it makes bare, the slots of a schema a library
// declares, and every service of the program after `call`, with its kwargs
// ([LGRA.10.1.6]). Without one, only the file's own declarations and the
// builtins are offered.

import { bindings, declAt, declName, kwargText, typeName } from "./analysis.js";
import { schemaOf, services } from "./references.js";
import { AGGREGATIONS, BUILTINS, GRAMMAR_WORDS, TYPES } from "./registries.js";

/** @import { Module, Rule, Schema, Service, decl_t } from "../ast/nodes.js" */
/** @import { Builtin } from "./registries.js" */
/** @import { Unit } from "./references.js" */

/** LSP's CompletionItemKind and InsertTextFormat numbers. */
const FUNCTION = 3, FIELD = 5, VARIABLE = 6, CLASS = 7, MODULE = 9, KEYWORD = 14, CONSTANT = 21, STRUCT = 22,
    OPERATOR = 24, SNIPPET = 2;

/** @typedef {{ label: string, kind: number, detail?: string, insertText?: string, insertTextFormat?: number }} Item */

/**
 * @param {string} label
 * @param {number} kind
 * @param {string} [detail]
 * @returns {Item}
 */
const item = (label, kind, detail) => (detail === undefined ? { label, kind } : { label, kind, detail });

/** What a call may name: every row of [LEXP.17.2]. */
const CALLABLE = BUILTINS;

/**
 * The items for a position.
 * @param {Module | null} mod  the last good tree, if the document ever parsed
 * @param {string[]} lines
 * @param {number} line
 * @param {number} col
 * @param {{ prog?: Unit | null }} [options]
 *     `prog`: the program rooted at `mod`'s file, its imports resolved; none offers the file's own names alone
 * @returns {Item[]}
 */
export function complete(mod, lines, line, col, { prog = null } = {}) {
    const before = [...(lines[line - 1] ?? "")].slice(0, col).join("");
    const call = /(?:^|\s)call\s+((?:[\p{L}_][\p{L}\p{N}_]*\.)*)[\p{L}\p{N}_]*$/u.exec(before);
    if (call) return serviceNames(mod, prog, call[1]);
    const args = callArgs(before);
    if (args !== null) return kwargs(mod, prog, args);
    const dot = /([\p{L}_][\p{L}\p{N}_]*)\.[\p{L}\p{N}_]*$/u.exec(before);
    if (dot) return afterDot(mod, prog, dot[1], line, col);
    if (/::\s*[\p{L}\p{N}_]*$/u.test(before)) return TYPES.map((t) => item(t.name, CLASS, `type (${t.clause})`));
    if (/(?:^|\s)(?:emit|publish)\s+[\p{L}\p{N}_]*$/u.test(before)) return schemas(mod, prog);
    // Nothing on the line yet but the word being typed.
    const fresh = /^\s*[\p{L}\p{N}_]*$/u.test(before);
    if (fresh && !/^\s/u.test(before)) return GRAMMAR_WORDS.declaration.map((w) => item(w, KEYWORD));
    const d = mod === null ? null : declAt(mod, line, col);
    if (d?._type !== "Rule") return expression(mod, prog, null);
    /** @type {Item[]} */
    const out = [];
    if (fresh) {
        if (inActions(lines, d.lineno, line)) out.push(...GRAMMAR_WORDS.action.map((w) => item(w, KEYWORD)), item("let", KEYWORD));
        else out.push(...schemas(mod, prog), ...["no", "then", "latest"].map((w) => item(w, KEYWORD)));
    }
    out.push(...expression(mod, prog, d));
    return out;
}

/**
 * The services a `call` may name, after what of a dotted name is typed:
 * each one the program declares ([LGRA.10.1.6]), or the file's own with no
 * program. `call pager.` offers `page` and `notify`, each by what follows
 * the typed part.
 * @param {Module | null} mod
 * @param {Unit | null} prog
 * @param {string} typed  the dotted name's segments typed so far, each with its `.`
 * @returns {Item[]}
 */
function serviceNames(mod, prog, typed) {
    /** @type {Item[]} */
    const out = [];
    for (const [name, s] of declaredServices(mod, prog))
        if (name.startsWith(typed) && name.length > typed.length)
            out.push(item(name.slice(typed.length), FUNCTION, serviceDetail(s)));
    return out;
}

/**
 * The services a call may name, by dotted name.
 * @param {Module | null} mod
 * @param {Unit | null} prog
 * @returns {Map<string, Service>}
 */
function declaredServices(mod, prog) {
    /** @type {Map<string, Service>} */
    const out = new Map();
    if (prog !== null) {
        for (const [name, s] of services(prog)) out.set(name, s.decl);
        return out;
    }
    for (const d of mod?.body ?? []) {
        if (d._type !== "Service") continue;
        const name = d.name.join(".");
        if (!out.has(name)) out.set(name, d);
    }
    return out;
}

/**
 * A service's kwargs, as an item's detail.
 * @param {Service} s
 */
function serviceDetail(s) {
    return s.kwargs.length === 0 ? "service" : `service (${s.kwargs.map((k) => k.name).join(", ")})`;
}

/**
 * The call a position is a kwarg's name in, on the call's own line:
 * `call pager.page who: "x" su` is one, `call pager.page who: ` is not (a
 * value goes there). Its service, and the kwargs the line writes already.
 * @param {string} before  the line up to the cursor
 * @returns {{ service: string, written: Set<string> } | null}
 */
function callArgs(before) {
    const m = /(?:^|\s)call\s+([\p{L}_][\p{L}\p{N}_]*(?:\.[\p{L}_][\p{L}\p{N}_]*)+)\s+(.*)$/u.exec(before);
    if (m === null) return null;
    // A string's text is no kwarg: drop each string, and stop inside an open one.
    const tail = m[2].replace(/"(?:[^"\\]|\\.)*"/gu, '""');
    if ((tail.match(/"/gu) ?? []).length % 2 === 1) return null;
    const rest = tail.replace(/[\p{L}\p{N}_]*$/u, "");
    if (rest !== "" && !/\s$/u.test(rest)) return null;
    if (/:\s*$/u.test(rest)) return null;
    const written = new Set([...tail.matchAll(/([\p{L}_][\p{L}\p{N}_]*)\s*:/gu)].map((k) => k[1]));
    return { service: m[1], written };
}

/**
 * A call's kwargs that the line does not write yet, each to fill in.
 * @param {Module | null} mod
 * @param {Unit | null} prog
 * @param {{ service: string, written: Set<string> }} args
 * @returns {Item[]}
 */
function kwargs(mod, prog, args) {
    const s = declaredServices(mod, prog).get(args.service);
    if (s === undefined) return [];
    return s.kwargs.filter((k) => !args.written.has(k.name))
        .map((k) => ({ label: k.name, kind: FIELD, detail: kwargText(k), insertText: `${k.name}: ` }));
}

/**
 * What the program's imports reach ([LIMP.3.3.4]): each `import m` (or
 * `import m as q`) by the name it is qualified with, and each name a
 * `from m import x` (or `x as y`) makes bare, to the member it names.
 * @param {Module | null} mod
 */
export function imported(mod) {
    /** @type {Map<string, string>} the qualifier, to the module it names */
    const modules = new Map();
    /** @type {Map<string, string>} the bare name, to `module.member` */
    const bare = new Map();
    for (const d of mod?.body ?? []) {
        if (d._type === "Import") {
            const m = d.path.join(".");
            modules.set(d.asname ?? m, m);
        } else if (d._type === "ImportFrom") {
            const m = d.path.join(".");
            for (const a of d.names) bare.set(a.asname ?? a.name, `${m}.${a.name}`);
        }
    }
    return { modules, bare };
}

/**
 * `q.` and what follows it: a slot of the schema binding `q` names, wherever
 * it is declared; or a member of the module `q` names, if the program
 * imports it: a library's schemas and constants, a builtin module's
 * functions. A module's members are reached only through an import
 * ([LIMP.3.3.4]).
 * @param {Module | null} mod
 * @param {Unit | null} prog
 * @param {string} q
 * @param {number} line
 * @param {number} col
 * @returns {Item[]}
 */
function afterDot(mod, prog, q, line, col) {
    const d = mod === null ? null : declAt(mod, line, col);
    if (mod !== null && d?._type === "Rule") {
        const body = bindings(d).get(q);
        const schema = body === undefined ? null
            : prog === null ? schemaNamed(mod, typeName(body.type)) : schemaOf(prog, body.type)?.schema ?? null;
        if (schema !== null) return schema.slots.map((s) => item(s.name, FIELD, s.nullable ? `${s.type}?` : s.type));
    }
    /** @type {Item[]} */
    const out = [];
    const lib = prog?.modules.get(q);
    if (lib !== undefined) out.push(...members(lib));
    const m = imported(mod).modules.get(q);
    if (m === undefined) return out;
    const prefix = m + ".";
    out.push(...CALLABLE.filter((b) => b.name.startsWith(prefix)).map((b) => builtin(b, b.name.slice(prefix.length))));
    return out;
}

/**
 * What a library gives through its qualifier: its schemas and constants.
 * @param {Unit} lib
 * @returns {Item[]}
 */
function members(lib) {
    /** @type {Item[]} */
    const out = [];
    for (const d of lib.tree.body) {
        if (d._type === "Schema") out.push(schemaItem(d.name, d));
        else if (d._type === "Const") out.push(item(d.name, CONSTANT, "const"));
    }
    return out;
}

/**
 * @param {string} label
 * @param {Schema} s
 * @returns {Item}
 */
const schemaItem = (label, s) => item(label, STRUCT, `schema, ${s.slots.length} slots`);

/**
 * Each library the file imports whole that `pick` finds a member of, by its
 * qualifier ([LIMP.3.3.4]).
 * @param {Unit | null} prog
 * @param {(d: decl_t) => boolean} pick
 * @returns {Item[]}
 */
function libraries(prog, pick) {
    /** @type {Item[]} */
    const out = [];
    for (const [q, lib] of prog?.modules ?? []) if (lib.tree.body.some(pick)) out.push(item(q, MODULE, "library"));
    return out;
}

/**
 * What a from-import makes bare, where it is a declaration `pick` finds.
 * @param {Unit | null} prog
 * @param {(d: decl_t) => boolean} pick
 * @returns {Array<{ name: string, decl: decl_t }>}
 */
function bareImports(prog, pick) {
    /** @type {Array<{ name: string, decl: decl_t }>} */
    const out = [];
    for (const [name, b] of prog?.bare ?? []) {
        const decl = b.unit.tree.body.find((d) => declName(d) === b.name);
        if (decl !== undefined && pick(decl)) out.push({ name, decl });
    }
    return out;
}

/**
 * What an expression in a rule (or anywhere, with no rule) can name: the
 * rule's bindings, the program's constants (its own, and a from-import's
 * bare), the builtins it reaches (the unqualified ones, an imported module's
 * under its qualifier, a from-import's bare), the libraries it imports whole,
 * the aggregations, the grammar's constants and operators.
 * @param {Module | null} mod
 * @param {Unit | null} prog
 * @param {Rule | null} rule
 * @returns {Item[]}
 */
function expression(mod, prog, rule) {
    /** @type {Item[]} */
    const out = [];
    if (rule !== null && mod !== null)
        for (const [name, body] of bindings(rule)) out.push(item(name, VARIABLE, typeName(body.type)));
    for (const d of mod?.body ?? []) if (d._type === "Const") out.push(item(d.name, CONSTANT, "const"));
    for (const { name } of bareImports(prog, (d) => d._type === "Const")) out.push(item(name, CONSTANT, "const"));
    for (const b of CALLABLE) if (!b.name.includes(".")) out.push(builtin(b, b.name));
    const { modules, bare } = imported(mod);
    for (const [q, m] of modules)
        if (CALLABLE.some((b) => b.name.startsWith(m + "."))) out.push(item(q, MODULE, `builtin module ${m}`));
    const builtinModules = new Set(out.filter((i) => i.kind === MODULE).map((i) => i.label));
    for (const l of libraries(prog, (d) => d._type === "Schema" || d._type === "Const"))
        if (!builtinModules.has(l.label)) out.push(l);
    for (const [name, full] of bare) {
        const b = CALLABLE.find((x) => x.name === full);
        if (b !== undefined) out.push(builtin(b, name));
    }
    const named = new Set(CALLABLE.map((b) => b.name));
    for (const a of AGGREGATIONS) if (!named.has(a)) out.push(item(a, FUNCTION, "aggregation"));
    out.push(...GRAMMAR_WORDS.constant.map((w) => item(w, CONSTANT)), ...GRAMMAR_WORDS.operator.map((w) => item(w, OPERATOR)));
    return out;
}

/**
 * A builtin as an item: its arities, its tier, and a call to fill in.
 * @param {Builtin} b
 * @param {string} label
 * @returns {Item}
 */
function builtin(b, label) {
    const arity = `${b.arities.length > 1 ? "arities" : "arity"} ${b.arities.join(", ")}`;
    const tier = b.tier === "sync-impure" ? ", bound once per firing" : "";
    const takes = Math.max(...b.arities) > 0;
    return { label, kind: FUNCTION, detail: `${arity}${tier}`,
             insertText: takes ? `${label}($1)` : `${label}()`, insertTextFormat: SNIPPET };
}

/**
 * The schemas a pattern or an emit may name: the file's own, each a
 * from-import makes bare, and the qualifier of each library imported whole
 * that declares one, which `.` then completes.
 * @param {Module | null} mod
 * @param {Unit | null} prog
 * @returns {Item[]}
 */
function schemas(mod, prog) {
    /** @type {Item[]} */
    const out = [];
    for (const d of mod?.body ?? []) if (d._type === "Schema") out.push(schemaItem(d.name, d));
    for (const { name, decl } of bareImports(prog, (d) => d._type === "Schema"))
        if (decl._type === "Schema") out.push(schemaItem(name, decl));
    out.push(...libraries(prog, (d) => d._type === "Schema"));
    return out;
}

/**
 * The schema `name` declares.
 * @param {Module} mod
 * @param {string} name
 * @returns {Schema | null}
 */
function schemaNamed(mod, name) {
    for (const d of mod.body) if (d._type === "Schema" && d.name === name) return d;
    return null;
}

/**
 * The rule's `->` comes before `line`: the line is one of its actions.
 * @param {string[]} lines
 * @param {number} start  the rule's first line
 * @param {number} line
 */
function inActions(lines, start, line) {
    for (let l = start; l < line; l++) if ((lines[l - 1] ?? "").trim().startsWith("->")) return true;
    return false;
}
