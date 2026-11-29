// SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
// SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
//
// A file's names and where they are, read from its syntax tree (lib/ast/):
// the declaration a position is in, a rule's pattern bindings, the name under
// a column; and what hover shows for a declaration, a binding or a slot.
// What a name refers to, across the files of a program, is references.js's
// `refAt`.
//
// Positions are the tree's: lines 1-based, columns 0-based in code points.
// The server converts to and from the client's.
//
// The tree records where each statement starts and ends, not where each name
// in it does (ds.asdl gives `type_ref` and identifiers no location). So the
// name under the cursor is read from the line's text, and the tree says what
// the enclosing statement makes of it.

/**
 * @import { Module, PatternBody, Rule, Schema, Service, ServiceKwarg, Slot, decl_t, expr_t, kwarg_modifier_t, scope_t,
 *     type_ref_t, lhs_t } from "../ast/nodes.js"
 */

/**
 * What a name refers to.
 * @typedef {{ kind: "decl", decl: decl_t, name: string }
 *     | { kind: "binding", name: string, body: PatternBody, schema: Schema | null }
 *     | { kind: "slot", schema: Schema, slot: Slot }} Target
 */

/** @typedef {{ line: number, start: number, end: number }} NameRange  one line, a code-point range */

/** A name's characters: DS names are UAX #31 identifiers ([LNAM.2]), close enough for finding one. */
const NAME_CHAR = /[\p{L}\p{N}_]/u;

/**
 * The name a declaration is referred to by, or null for one that has none
 * (an import, a test, the `initial:` block).
 * @param {decl_t} d
 * @returns {string | null}
 */
export function declName(d) {
    switch (d._type) {
    case "Schema": case "Rule": case "Const": case "Opaque": case "UnitDimension": case "UnitScalar":
    case "UnitFormula": case "UnitFxPair":
        return d.name;
    case "UnitSymbol":
        return d.symbol;
    case "Service":
        return d.name.join(".");
    default:
        return null;
    }
}

/**
 * The schema a pattern or a verb names: its last name, which is the schema's
 * own whether or not a library qualifies it.
 * @param {type_ref_t} ref
 */
export function typeName(ref) {
    return ref.name;
}

/**
 * `node` spans the position. A node with no recorded end spans its first line
 * from its start.
 * @param {{ lineno: number, col_offset: number, end_lineno: number | null, end_col_offset: number | null }} node
 * @param {number} line
 * @param {number} col
 */
export function spans(node, line, col) {
    if (line < node.lineno || (line === node.lineno && col < node.col_offset)) return false;
    if (node.end_lineno === null || node.end_col_offset === null) return line === node.lineno;
    return line < node.end_lineno || (line === node.end_lineno && col <= node.end_col_offset);
}

/**
 * The declaration the position is in. One whose end the tree does not record
 * runs to the next declaration's start, or to the end of the file: a
 * position between two declarations is the earlier one's (its trailing
 * comments and blank lines).
 * @param {Module} mod
 * @param {number} line
 * @param {number} col
 * @returns {decl_t | null}
 */
export function declAt(mod, line, col) {
    const body = mod.body;
    for (let i = 0; i < body.length; i++) {
        const d = body[i];
        if (line < d.lineno || (line === d.lineno && col < d.col_offset)) return null;
        if (d.end_lineno !== null && d.end_col_offset !== null) {
            if (spans(d, line, col)) return d;
            continue;
        }
        const next = body[i + 1];
        if (next === undefined || line < next.lineno || (line === next.lineno && col < next.col_offset)) return d;
    }
    return null;
}

/**
 * Every pattern body on a rule's left-hand side, in source order.
 * @param {lhs_t[]} lhs
 * @returns {PatternBody[]}
 */
export function patternBodies(lhs) {
    /** @type {PatternBody[]} */
    const out = [];
    for (const clause of lhs) {
        if (clause._type === "ThenClause") {
            out.push(clause.step.body);
            continue;
        }
        const p = clause.pattern;
        if (p._type === "Sequence") out.push(p.head, ...p.steps.map((s) => s.body));
        else out.push(p.body);
    }
    return out;
}

/**
 * A rule's pattern bindings, each to the pattern that makes it.
 * @param {Rule} rule
 * @returns {Map<string, PatternBody>}
 */
export function bindings(rule) {
    /** @type {Map<string, PatternBody>} */
    const out = new Map();
    for (const body of patternBodies(rule.lhs)) if (body.binding !== null && !out.has(body.binding)) out.set(body.binding, body);
    return out;
}

/**
 * The name under (or just before) a code-point column, and the name before a
 * `.` in front of it, if any: `r.value` at `value` gives `value` and `r`.
 * @param {string} text  the line
 * @param {number} col
 * @returns {{ word: string, start: number, end: number, qualifier: string | null } | null}
 */
export function wordAt(text, col) {
    const cps = [...text];
    const is = (/** @type {number} */ i) => i >= 0 && i < cps.length && NAME_CHAR.test(cps[i]);
    let at = col;
    if (!is(at) && is(at - 1)) at--;
    if (!is(at)) return null;
    let start = at, end = at;
    while (is(start - 1)) start--;
    while (is(end)) end++;
    /** @type {string | null} */
    let qualifier = null;
    if (cps[start - 1] === "." && is(start - 2)) {
        let q = start - 1;
        while (is(q - 1)) q--;
        qualifier = cps.slice(q, start - 1).join("");
    }
    return { word: cps.slice(start, end).join(""), start, end, qualifier };
}

/**
 * Where a name is written in the statement that starts on `node`'s line:
 * the first whole-word occurrence at or after its start column.
 * @param {string[]} lines  the document's
 * @param {{ lineno: number, col_offset: number }} node
 * @param {string} name
 * @returns {NameRange}
 */
export function nameRange(lines, node, name) {
    const cps = [...(lines[node.lineno - 1] ?? "")];
    const want = [...name];
    for (let i = node.col_offset; i + want.length <= cps.length; i++) {
        if (want.every((c, k) => cps[i + k] === c)
            && !NAME_CHAR.test(cps[i - 1] ?? "") && !NAME_CHAR.test(cps[i + want.length] ?? ""))
            return { line: node.lineno, start: i, end: i + want.length };
    }
    return { line: node.lineno, start: node.col_offset, end: node.col_offset };
}

/**
 * Where a target is declared.
 * @param {string[]} lines
 * @param {Target} t
 * @returns {NameRange}
 */
export function definition(lines, t) {
    switch (t.kind) {
    case "decl": return nameRange(lines, t.decl, t.name);
    case "binding": return nameRange(lines, t.body, t.name);
    case "slot": return nameRange(lines, t.slot, t.slot.name);
    }
}

/**
 * A schema's lifecycle as declared: the keyword, and a ttl scope's duration
 * as written. No `scope` clause is `explicit` ([LSCP.6.2]);
 * `Unprefixed` is the same scope with the keyword left out.
 * @param {scope_t | null} scope
 * @returns {string}
 */
function scopeName(scope) {
    if (scope === null) return "explicit";
    switch (scope._type) {
    case "Unprefixed": return scopeName(scope.scope);
    case "Explicit": return "explicit";
    case "Activation": return "activation";
    case "BareAmbient": return "ambient";
    case "Logical": return scope.ambient ? "logical ambient" : "logical";
    case "Ttl": return `ttl ${exprText(scope.duration)}` + (scope.ambient ? " ambient" : "");
    }
}

/**
 * A literal as written: what a declaration holds where it takes a value (a
 * ttl, a tolerance, a capacity). Anything else is not a literal there, and
 * the compiler refuses it; `…` stands for it.
 * @param {expr_t} e
 * @returns {string}
 */
function exprText(e) {
    switch (e._type) {
    case "Quantity": return e.raw ?? `${e.magnitude}_${e.unit}`;
    case "Constant": return e.raw ?? String(e.value);
    case "Name": return e.id;
    case "UnaryOp": return e.op._type === "USub" ? `-${exprText(e.operand)}` : "…";
    default: return "…";
    }
}

/**
 * A kwarg modifier as written ([LGRA.23.1]).
 * @param {kwarg_modifier_t} m
 */
function modifierText(m) {
    switch (m._type) {
    case "Required": return "required";
    case "Literal": return "literal";
    case "Default": return `default ${exprText(m.value)}`;
    }
}

/**
 * A kwarg as declared, after `kwarg`: its name, type and modifiers.
 * @param {ServiceKwarg} k
 */
export function kwargText(k) {
    return [`${k.name}: ${k.type}`, ...k.modifiers.map(modifierText)].join(" ");
}

/**
 * A service as declared: its header, its kwargs, and what it answers with.
 * @param {string} name  its dotted name
 * @param {Service} s
 */
function serviceText(name, s) {
    const out = [`service ${name}:`, ...s.kwargs.map((k) => `    kwarg ${kwargText(k)}`)];
    if (s.response !== null)
        out.push(s.response._type === "ResponseSchema" ? `    response ${s.response.name}` : "    no response");
    return out.join("\n");
}

/** @param {Slot} s */
const slotType = (s) => (s.nullable ? `${s.type}?` : s.type);

/** Each marker's keyword ([LGRA]'s slot line). */
const MARKER = /** @type {const} */ ({ Key: "key", Mutable: "mutable", Sampled: "sampled", Retained: "retained" });

/**
 * A slot's line as declared, after its name: its type and nullability, its
 * capacity, its markers in the order written, and its tolerance.
 * @param {Slot} s
 */
function slotDecl(s) {
    const parts = [slotType(s)];
    if (s.capacity !== null) parts[0] += ` capacity ${exprText(s.capacity)}`;
    for (const m of s.markers) parts.push(MARKER[m._type]);
    if (s.tolerance !== null) parts.push(`tolerance ${exprText(s.tolerance)}`);
    return parts.join(" ");
}

/**
 * The hover text for a target: its declaration, in DS, then its docstring.
 * @param {Target} t
 * @returns {string}
 */
export function hoverText(t) {
    switch (t.kind) {
    case "slot":
        return block(`${t.slot.name}: ${slotDecl(t.slot)}  # in ${t.schema.name}`, t.slot.docstring);
    case "binding":
        return block(`${t.name}: ${t.schema?.name ?? typeName(t.body.type)}  # a pattern binding`,
                     null, t.schema === null ? "" : schemaText(t.schema));
    case "decl": {
        const d = t.decl;
        if (d._type === "Schema") return block(schemaText(d), d.docstring);
        if (d._type === "Rule") {
            const pats = patternBodies(d.lhs).map((b) => `    ${typeName(b.type)}${b.binding === null ? "" : " " + b.binding}`);
            return block([`rule ${d.name}:`, ...pats].join("\n"), d.docstring);
        }
        if (d._type === "Const") {
            const v = d.value;
            const raw = v._type === "Constant" || v._type === "Quantity" ? v.raw : null;
            return block(`const ${d.name}${raw === null ? "" : " = " + raw}`, null);
        }
        if (d._type === "Service") return block(serviceText(t.name, d), d.docstring);
        return block(`${t.name}  # ${d._type}`, null);
    }
    }
}

/**
 * A schema as declared: its header and its slots.
 * @param {Schema} s
 */
function schemaText(s) {
    return [`schema ${s.name} scope ${scopeName(s.scope)}:`, ...s.slots.map((x) => `    ${x.name}: ${slotDecl(x)}`)].join("\n");
}

/**
 * Markdown: a `ds` code block, then any prose.
 * @param {string} code
 * @param {string | null} doc
 * @param {string} [more]  a second code block
 */
function block(code, doc, more = "") {
    const parts = ["```ds\n" + code + "\n```"];
    if (more) parts.push("```ds\n" + more + "\n```");
    if (doc) parts.push(doc);
    return parts.join("\n\n");
}
