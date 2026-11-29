// SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
// SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
//
// `ds lsp`'s completion, hover and definition reach what a program imports:
// a library on the search path (`-L`) declaring a schema with slots and a
// service with kwargs, and one in the bundled standard library. An import
// resolves as the compiler resolves it ([LIMP.3.1.4], [LIMP.3.3.1]): a name
// two search-path entries hold is ambiguous ([LIMP.3.1.3]) and reaches
// nothing, and one directory listed twice is one entry. The path: server.js
// `programOf` -> references.js `program`, then complete.js over the program,
// and `refAt` / `calledAt` for hover and definition. The files are served
// from memory through the server's `read` port and the bundle's directory
// through its `stdlib` port; each is dumped by the lane's compiler for its
// target (compiler.mjs).

import { test } from "node:test";
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";

import { bodies, frame } from "../lib/lsp/framing.js";
import { runLsp } from "../lib/lsp/server.js";
import { NO_COMPILER as NO_DSC, dumpAst } from "./compiler.mjs";

const APP = `use default

import house
import almanac
import twice
import nowhere

rule hot:
    house.Temp t where t.celsius > 30.0
->
    call heat.off room: t.room nocooldown
`;

const HOUSE = `schema Temp scope ttl 60_s:
    """What a room's thermometer reads."""
    room: String
    celsius: Float

service heat.off:
    """Turns a room's heating off."""
    kwarg room: String required
    kwarg delay: Int default 0
    no response
`;

/** Every file the server may read, by path. `twice` is on `-L` and in the bundle. */
const FILES = new Map([
    ["/libs/house.ds", HOUSE],
    ["/libs/twice.ds", "schema Once scope logical:\n    k: Int key\n"],
    ["/bundle/almanac.ds", "schema Tick scope ttl 1_s:\n    n: Int\n"],
    ["/bundle/twice.ds", "schema Again scope logical:\n    k: Int key\n"],
]);

const APP_URI = pathToFileURL("/work/app.ds").href;
const HOUSE_URI = pathToFileURL("/libs/house.ds").href;

/** The ports: the real dump, no diagnostics, the files from memory, the bundle at /bundle. */
const ports = {
    dumpAst,
    compile: () => null,
    /** @param {string} path */
    read: (path) => FILES.get(path) ?? null,
    stdlib: () => "/bundle",
};

const RULE_PATTERN = 8, RULE_CALL = 10;

/** Where `needle` starts in `text`, APP unless named. @param {string} needle @param {string} [text] */
function at(needle, text = APP) {
    const ls = text.split("\n");
    for (let line = 0; line < ls.length; line++) {
        const c = ls[line].indexOf(needle);
        if (c >= 0) return { line, character: c };
    }
    throw new Error(`no ${needle}`);
}

/** @param {string} text */
const opened = (text) => ({
    method: "textDocument/didOpen",
    params: { textDocument: { uri: APP_URI, languageId: "ds", version: 1, text } },
});

/** @param {string} text */
const changed = (text) => ({
    method: "textDocument/didChange",
    params: { textDocument: { uri: APP_URI, version: 2 }, contentChanges: [{ text }] },
});

/**
 * Open `text`, APP unless named, with `/libs` on the search path twice over
 * (one entry), and send `asks`; the answers by id. Nothing is logged: nothing
 * raised.
 * @param {object[]} asks
 * @param {string} [text]
 */
async function session(asks, text = APP) {
    const init = {
        id: 1, method: "initialize",
        params: {
            capabilities: {},
            rootUri: pathToFileURL("/work").href,
            initializationOptions: { libs: ["/libs", "/libs/"] },
        },
    };
    const msgs = [init, opened(text), ...asks, { id: 99, method: "shutdown" }, { method: "exit" }];
    async function* input() {
        for (const m of msgs) yield Buffer.from(frame({ jsonrpc: "2.0", ...m }));
    }
    let out = "";
    /** @type {string[]} */
    const logged = [];
    const write = (/** @type {string} */ s) => { out += s; };
    const log = (/** @type {string} */ s) => { logged.push(s); };
    const code = await runLsp({ input: input(), write, log, ports, settleMs: 60_000 });
    assert.equal(code, 0);
    assert.deepEqual(logged, [], "the server logged nothing");
    /** @type {Map<number, any>} */
    const byId = new Map();
    async function* one() { yield Buffer.from(out); }
    for await (const b of bodies(one())) {
        const m = JSON.parse(b);
        if (m.id !== undefined) byId.set(m.id, m);
    }
    return byId;
}

/** @param {number} id @param {string} method @param {{ line: number, character: number }} position */
const ask = (id, method, position) => ({ id, method, params: { textDocument: { uri: APP_URI }, position } });

/**
 * The labels completion offers once `typed` replaces line `line` of `text`
 * (APP unless named), the cursor at its end: the edit is typed, and completion
 * answers from the tree the open left, as it does while typing goes on.
 * @param {number} line
 * @param {string} typed
 * @param {string} [text]
 * @returns {Promise<string[]>}
 */
async function labels(line, typed, text = APP) {
    const ls = text.split("\n");
    ls[line] = typed;
    const r = await session([
        changed(ls.join("\n")),
        ask(2, "textDocument/completion", { line, character: typed.length }),
    ], text);
    const res = r.get(2);
    assert.ok(res && !res.error, `completion answered: ${JSON.stringify(res)}`);
    return res.result.items.map((/** @type {{ label: string }} */ i) => i.label);
}

/** A location in HOUSE, one line. @param {number} line @param {number} start @param {number} end */
const inHouse = (line, start, end) => ({
    uri: HOUSE_URI,
    range: { start: { line, character: start }, end: { line, character: end } },
});

test("completion: a library's schemas after its qualifier; an imported schema's slots after its binding",
     { skip: NO_DSC }, async () => {
    assert.deepEqual(await labels(RULE_PATTERN, "    house."), ["Temp"]);
    assert.deepEqual(await labels(RULE_PATTERN, "    house.Temp t where t."), ["room", "celsius"]);
    const emit = await labels(RULE_CALL, "    emit ");
    assert.ok(emit.includes("house") && emit.includes("almanac"), `each library imported whole: ${emit.join(" ")}`);
});

test("completion: the program's services after `call`; a service's kwargs the line does not write yet",
     { skip: NO_DSC }, async () => {
    assert.ok((await labels(RULE_CALL, "    call ")).includes("heat.off"));
    assert.deepEqual(await labels(RULE_CALL, "    call heat."), ["off"], "by what follows the typed part");
    assert.deepEqual((await labels(RULE_CALL, "    call heat.off ")).sort(), ["delay", "room"]);
    assert.deepEqual(await labels(RULE_CALL, "    call heat.off room: t.room "), ["delay"]);
    assert.ok(!(await labels(RULE_CALL, "    call heat.off room: ")).includes("delay"), "a value goes after `room:`");
});

test("completion: the bundled standard library is the search path's last entry ([LIMP.3.3.1])",
     { skip: NO_DSC }, async () => {
    assert.deepEqual(await labels(RULE_PATTERN, "    almanac."), ["Tick"]);
});

test("completion: a name no library resolves to, or two do, completes nothing, and nothing raises",
     { skip: NO_DSC }, async () => {
    assert.deepEqual(await labels(RULE_PATTERN, "    nowhere."), [], "no file on the search path");
    assert.deepEqual(await labels(RULE_PATTERN, "    twice."), [], "on -L and in the bundle: ambiguous ([LIMP.3.1.3])");
});

test("hover: an imported schema, its slot, and a service, each with its docstring", { skip: NO_DSC }, async () => {
    const r = await session([
        ask(2, "textDocument/hover", at("Temp")),
        ask(3, "textDocument/hover", at("celsius")),
        ask(4, "textDocument/hover", at("heat.off")),
        ask(5, "textDocument/hover", at("t where")),
    ]);
    const shown = (/** @type {number} */ id) => /** @type {string} */ (r.get(id)?.result?.contents?.value ?? "");
    assert.match(shown(2), /```ds\nschema Temp scope ttl 60_s:\n {4}room: String\n {4}celsius: Float\n```/);
    assert.match(shown(2), /What a room's thermometer reads\./);
    assert.match(shown(3), /celsius: Float {2}# in Temp/);
    const service = "```ds\nservice heat.off:\n    kwarg room: String required\n    kwarg delay: Int default 0\n"
        + "    no response\n```";
    assert.ok(shown(4).includes(service), shown(4));
    assert.match(shown(4), /Turns a room's heating off\./);
    assert.match(shown(5), /schema Temp scope ttl 60_s:/, "a binding of an imported schema");
});

test("definition: in the library file that declares it", { skip: NO_DSC }, async () => {
    const r = await session([
        ask(2, "textDocument/definition", at("Temp")),
        ask(3, "textDocument/definition", at("celsius")),
        ask(4, "textDocument/definition", at("off room")),
        ask(5, "textDocument/definition", at("nowhere")),
    ]);
    assert.deepEqual(r.get(2).result, inHouse(0, 7, 11), "the schema");
    assert.deepEqual(r.get(3).result, inHouse(3, 4, 11), "its slot");
    assert.deepEqual(r.get(4).result, inHouse(5, 8, 16), "the service");
    assert.equal(r.get(5).result, null, "an import that resolves to no library");
});

// A schema a from-import names bare, and a binding of it: the form most rules
// on a host library take (`from homeassistant import Light`).
const FROM = `use default

from house import Temp

rule hot:
    Temp t where t.celsius > 30.0
->
    log info "hot {t.room}"
`;
const FROM_PATTERN = 5, FROM_EMIT = 7;

test("a from-import's schema: its slots after a binding, the name in an emit, hover and definition",
     { skip: NO_DSC }, async () => {
    assert.deepEqual(await labels(FROM_PATTERN, "    Temp t where t.", FROM), ["room", "celsius"]);
    assert.ok((await labels(FROM_EMIT, "    emit ", FROM)).includes("Temp"), "the name the import binds");
    const r = await session([
        ask(2, "textDocument/hover", at("Temp t", FROM)),
        ask(3, "textDocument/definition", at("Temp t", FROM)),
        ask(4, "textDocument/definition", at("celsius > ", FROM)),
    ], FROM);
    assert.match(/** @type {string} */ (r.get(2)?.result?.contents?.value ?? ""),
                 /```ds\nschema Temp scope ttl 60_s:\n {4}room: String\n {4}celsius: Float\n```/);
    assert.deepEqual(r.get(3).result, inHouse(0, 7, 11), "the schema, in the library");
    assert.deepEqual(r.get(4).result, inHouse(3, 4, 11), "its slot, in the library");
});
