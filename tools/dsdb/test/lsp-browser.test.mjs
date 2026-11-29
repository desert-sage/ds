// SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
// SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
//
// `ds lsp` in a page (lib/lsp/browser.js): the language server's features
// against the browser host, under Node with Node's own modules taken away.
// Before anything under lib/ or @ds-lang/ds's lib/ is imported, no-node.mjs
// is registered, so an import of a Node builtin made by any of them fails, at
// whatever depth and whenever it is made. Every test in this file runs the
// server so; one that reached Node would fail. A scan of what a page loads,
// lib/lsp/browser.js and every module it reaches, holds what a loader cannot
// see: `process`, `Buffer` and `require`. Both fences are fed a negative
// fixture on every run (fixtures/reaches-node.mjs), which each must refuse.
//
// The server runs as a page runs it: `startLspWorker` over a worker's
// `postMessage`, with `browserHost` over an in-memory file set holding a
// library, and the compiler run through @ds-lang/ds's browser entry (`runDsc`,
// `compileWasm`). The compiler is ds_dsc where the lane has it (DS_JS_DSC, as
// the js-wasm lane sets it). Where it has not, a stand-in module with ds_dsc's
// shape runs the native `dsc` (DS_MERCURY_DSC) for each run, on the files
// the run wrote, at the same paths below a scratch directory: the host, the
// browser entry's runner and its command line are the ones a page runs, and
// only the compiler binary differs, which the release's js_dsc_gate holds byte
// for byte to the native one. Either way the standard library the module
// carries is the repository's `stdlib/`, with one more library of the test's
// own (`almanac`), which a page reaches at the place the compiler looks.

import { describe, test, before } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { register } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

import { SCHEMAS, pinnedLspChecker } from "./lsp_schema.mjs";

const LIB = new URL("../lib/", import.meta.url).href;
const BINDING = new URL("../../../bindings/js/lib/", import.meta.url).href;
const NEGATIVE = new URL("./fixtures/reaches-node.mjs", import.meta.url).href;
register("./no-node.mjs", import.meta.url, { data: { fenced: [LIB, BINDING, NEGATIVE] } });

/** @type {typeof import("../lib/lsp/browser.js")} */
const browser = await import(new URL("lsp/browser.js", LIB).href);
/** @type {typeof import("../../../bindings/js/lib/browser.js")} */
const binding = await import(new URL("browser.js", BINDING).href);

const REAL = process.env.DS_JS_DSC;
const NATIVE = process.env.DS_MERCURY_DSC;
const NO_COMPILER = REAL || NATIVE ? false
    : "needs ds_dsc (DS_JS_DSC, as the js-wasm lane sets it) "
      + "or the native dsc (DS_MERCURY_DSC, as the js gate sets it)";

/** A module's code with its comments taken out, so prose can name Node. @param {string} text */
const code = (text) => text.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'`])\/\/.*$/gm, "$1");

/** What a page cannot have, in a module's code. */
const NODE_ONLY = /** @type {const} */ ([
    [/(?:from|import)\s*\(?\s*["'](?:node:|fs["']|path["']|url["']|child_process["'])/, "a Node import"],
    [/\brequire\s*\(/, "require"], [/\bprocess\./, "process"], [/\bBuffer\b/, "Buffer"],
]);

/**
 * Every module `entry` reaches by relative import, itself included, by URL.
 * @param {string} entry
 * @returns {Map<string, string>} each module's code, comments taken out
 */
function reached(entry) {
    /** @type {Map<string, string>} */
    const seen = new Map();
    const todo = [entry];
    while (todo.length) {
        const url = /** @type {string} */ (todo.pop());
        if (seen.has(url)) continue;
        const src = code(readFileSync(new URL(url), "utf8"));
        seen.set(url, src);
        for (const m of src.matchAll(/(?:from|import)\s*\(?\s*["'](\.{1,2}\/[^"']+)["']/g))
            todo.push(new URL(m[1], url).href);
    }
    return seen;
}

/**
 * What each module of `mods` has that a page has not got.
 * @param {Map<string, string>} mods
 * @returns {string[]}
 */
function nodeOnly(mods) {
    /** @type {string[]} */
    const out = [];
    for (const [url, src] of mods)
        for (const [bad, why] of NODE_ONLY) if (bad.test(src)) out.push(`${url}: ${why}`);
    return out;
}

describe("what a page loads", () => {
    test("lib/lsp/browser.js and every module it reaches: nothing from Node", () => {
        const mods = reached(new URL("lsp/browser.js", LIB).href);
        for (const m of ["session.js", "references.js", "complete.js", "builtins.js", "analysis.js"])
            assert.ok(mods.has(new URL(`lsp/${m}`, LIB).href), `the scan reaches lsp/${m}`);
        assert.ok(mods.has(new URL("ast/read.js", LIB).href), "the scan reaches ast/read.js");
        for (const m of ["server.js", "ports.js", "framing.js"])
            assert.ok(!mods.has(new URL(`lsp/${m}`, LIB).href), `lsp/${m} is Node's front, not a page's`);
        assert.deepEqual(nodeOnly(mods), []);
    });

    test("both fences refuse the negative fixture", async () => {
        assert.deepEqual(nodeOnly(reached(NEGATIVE)).map((s) => s.slice(NEGATIVE.length + 2)),
                         ["a Node import", "Buffer"], "the scan");
        await assert.rejects(import(NEGATIVE), /no-node: .*reaches-node\.mjs reaches node:fs/, "the loader");
    });
});

const LIBS = "/libs";
const HOUSE_PATH = `${LIBS}/house.ds`;

const HOUSE = `schema Temp scope ttl 60_s:
    """What a room's thermometer reads."""
    room: String
    celsius: Float

service heat.off:
    """Turns a room's heating off."""
    kwarg room: String required
    no response
`;

/** House, with `celsius` gone: what the page changes the library to. */
const HOUSE_NO_CELSIUS = HOUSE.replace("    celsius: Float\n", "");

/** A library of the test's own in the module's standard library: none of the real one declares a schema. */
const ALMANAC = "schema Tick scope ttl 1_s:\n    n: Int\n";

const APP = `use default

import house

rule hot:
    house.Temp t where t.celsius > 30.0
->
    call heat.off room: t.room nocooldown
`;

const APP_URI = "file:///work/app.ds";
const SKY_URI = "file:///work/sky.ds";
const SKY = `use default

import almanac

schema Seen scope logical:
    n: Int key

rule tick:
    almanac.Tick k
->
    emit Seen logical n: k.n
`;
const RULE_PATTERN = 5;

/** Line and character of `needle` in `text`. @param {string} text @param {string} needle */
function at(text, needle) {
    const ls = text.split("\n");
    for (let line = 0; line < ls.length; line++) {
        const c = ls[line].indexOf(needle);
        if (c >= 0) return { line, character: c };
    }
    throw new Error(`no ${needle}`);
}

/** The repository's standard library, by its path below the library's root. */
function stdlib() {
    const root = fileURLToPath(new URL("../../../stdlib/", import.meta.url));
    /** @type {Record<string, string>} */
    const out = {};
    /** @param {string} rel */
    const walk = (rel) => {
        for (const e of readdirSync(join(root, rel), { withFileTypes: true })) {
            const r = rel === "" ? e.name : `${rel}/${e.name}`;
            if (e.isDirectory()) walk(r);
            else if (e.name.endsWith(".ds")) out[r] = readFileSync(join(root, r), "utf8");
        }
    };
    walk("");
    return out;
}

/**
 * ds_dsc's module, played by the native `dsc`: the shape @ds-lang/ds's runner
 * drives (a factory whose module has `FS` and `callMain`), and the standard
 * library a module carries. Each run writes its files below a scratch
 * directory of its own, and runs `dsc` with each `-L` there; what `dsc` says
 * is given back with that directory taken out of its paths.
 * @param {string} dsc
 * @param {Record<string, string>} library
 */
function nativeModule(dsc, library) {
    const scratch = process.env.DS_MERCURY_SCRATCH || tmpdir();
    /** @param {{ preRun?: Array<(m: object) => void> }} options */
    const factory = async (options) => {
        /** @type {Map<string, string | Uint8Array>} */
        const written = new Map();
        /** @type {() => number | null} */
        let stdin = () => null;
        /** @type {(c: number | null) => void} */
        let stdout = () => {};
        /** @type {(c: number | null) => void} */
        let stderr = () => {};
        const m = {
            FS: {
                init: (/** @type {any} */ i, /** @type {any} */ o, /** @type {any} */ e) => {
                    stdin = i;
                    stdout = o;
                    stderr = e;
                },
                mkdirTree: () => {},
                writeFile: (/** @type {string} */ p, /** @type {string | Uint8Array} */ data) => { written.set(p, data); },
            },
            callMain: (/** @type {string[]} */ argv) => {
                const dir = mkdtempSync(join(scratch, "dsdb-lsp-browser-"));
                try {
                    for (const [p, data] of written) {
                        mkdirSync(dirname(join(dir, p)), { recursive: true });
                        writeFileSync(join(dir, p), data);
                    }
                    /** @type {number[]} */
                    const input = [];
                    for (let c = stdin(); c !== null; c = stdin()) input.push(c);
                    const args = argv.map((a, i) => (argv[i - 1] === "-L" ? join(dir, a) : a));
                    const r = spawnSync(dsc, args, { input: Uint8Array.from(input), maxBuffer: 1 << 28 });
                    if (r.error) throw r.error;
                    for (const c of r.stdout) stdout(c);
                    for (const c of new TextEncoder().encode(r.stderr.toString("utf8").replaceAll(dir, ""))) stderr(c);
                    return r.status ?? 1;
                } finally {
                    rmSync(dir, { recursive: true, force: true });
                }
            },
        };
        for (const f of options.preRun ?? []) f(m);
        return m;
    };
    return { default: factory, library };
}

/**
 * The compiler module a page would give, with `almanac` in its library, and
 * its `.wasm` where it is ds_dsc's.
 * @returns {Promise<{ compiler: object, compilerWasm?: Uint8Array }>}
 */
async function compilerOf() {
    if (REAL) {
        const real = await import(pathToFileURL(REAL).href);
        return {
            compiler: { default: real.default, library: { ...real.library, "almanac.ds": ALMANAC } },
            compilerWasm: new Uint8Array(readFileSync(join(dirname(REAL), "dsc_cli.wasm"))),
        };
    }
    return { compiler: nativeModule(/** @type {string} */ (NATIVE), { ...stdlib(), "almanac.ds": ALMANAC }) };
}

const CHECK = pinnedLspChecker();
/** @type {string[]} */
const VIOLATIONS = [];

/**
 * A page's worker, its server started by `startLspWorker` over the host: what
 * the page posts, what comes back, and a way to wait for a reply.
 * @param {import("../lib/lsp/browser.js").BrowserHost} host
 */
function worker(host) {
    /** @type {((event: { data: unknown }) => void) | null} */
    let listener = null;
    /** @type {any[]} */
    const sent = [];
    /** @type {any[]} */
    const posted = [];
    /** @type {Map<number, (m: any) => void>} */
    const waiting = new Map();
    const scope = {
        postMessage: (/** @type {string} */ s) => {
            assert.equal(typeof s, "string", "the worker posts JSON text");
            const m = JSON.parse(s);
            sent.push(m);
            if (m.id !== undefined) waiting.get(m.id)?.(m);
        },
        addEventListener: (/** @type {string} */ type, /** @type {any} */ l) => {
            assert.equal(type, "message");
            listener = l;
        },
        removeEventListener: () => { listener = null; },
    };
    const { exited } = browser.startLspWorker({ host, scope: /** @type {any} */ (scope), libs: [LIBS],
                                                settleMs: 60_000, version: "0.0.0+test" });
    let next = 1;
    /** @param {Record<string, unknown>} m */
    const post = (m) => {
        const full = { jsonrpc: "2.0", ...m };
        posted.push(full);
        assert.ok(listener, "the worker listens");
        listener({ data: JSON.stringify(full) });
    };
    /**
     * A request, and its reply.
     * @param {string} method
     * @param {unknown} params
     * @returns {Promise<any>}
     */
    const ask = (method, params) => {
        const id = next++;
        const p = new Promise((resolve) => waiting.set(id, resolve));
        post({ id, method, params });
        return p;
    };
    return {
        sent, post, ask, exited,
        /** Shut down and exit, and hold what was said to the metaModel. */
        async end() {
            await ask("shutdown", null);
            post({ method: "exit" });
            assert.equal(await exited, 0);
            if (CHECK) VIOLATIONS.push(...CHECK(posted, sent));
        },
    };
}

/**
 * A worker initialized, with APP open (and SKY, if asked), and every
 * diagnostic the opens published.
 * @param {import("../lib/lsp/browser.js").BrowserHost} host
 * @param {{ sky?: boolean }} [o]
 */
async function opened(host, { sky = false } = {}) {
    const w = worker(host);
    const init = await w.ask("initialize", { capabilities: {}, rootUri: "file:///work", processId: null });
    assert.equal(init.result.serverInfo.version, "0.0.0+test");
    w.post({ method: "initialized", params: {} });
    /** @param {string} uri @param {string} text */
    const open = (uri, text) =>
        w.post({ method: "textDocument/didOpen", params: { textDocument: { uri, languageId: "ds", version: 1, text } } });
    open(APP_URI, APP);
    if (sky) open(SKY_URI, SKY);
    // A request is answered after every message before it: the opens' analyses are done.
    await w.ask("textDocument/documentSymbol", { textDocument: { uri: APP_URI } });
    return w;
}

/** @param {any[]} sent @param {string} uri  the diagnostics last published for `uri` */
const lastDiagnostics = (sent, uri) =>
    sent.filter((m) => m.method === "textDocument/publishDiagnostics" && m.params.uri === uri).at(-1)?.params.diagnostics;

/** @param {string} uri @param {{ line: number, character: number }} position */
const where = (uri, position) => ({ textDocument: { uri }, position });

/**
 * APP with RULE_PATTERN's line as typed, sent as the change typing makes.
 * @param {{ post: (m: Record<string, unknown>) => void }} w
 * @param {string} typed
 */
function type(w, typed) {
    const ls = APP.split("\n");
    ls[RULE_PATTERN] = typed;
    w.post({ method: "textDocument/didChange",
             params: { textDocument: { uri: APP_URI, version: 2 }, contentChanges: [{ text: ls.join("\n") }] } });
    return { line: RULE_PATTERN, character: typed.length };
}

describe("the language server in a page", { skip: NO_COMPILER }, () => {
    /** @type {{ compiler: object, compilerWasm?: Uint8Array }} */
    let c;
    before(async () => { c = await compilerOf(); });

    /** A host over a fresh file set holding `house` at /libs. */
    const host = () => browser.browserHost({ binding, ...c, files: new Map([[HOUSE_PATH, HOUSE]]) });

    test("diagnostics: the compile reads the library from the file set, and its change", async () => {
        const h = await host();
        const w = await opened(h);
        try {
            assert.deepEqual(lastDiagnostics(w.sent, APP_URI), [], "import house resolves through the file set");
            h.files.set(HOUSE_PATH, HOUSE_NO_CELSIUS);
            w.post({ method: "workspace/didChangeWatchedFiles",
                     params: { changes: [{ uri: "file:///libs/house.ds", type: 2 }] } });
            await w.ask("textDocument/documentSymbol", { textDocument: { uri: APP_URI } });
            const d = lastDiagnostics(w.sent, APP_URI);
            assert.ok(d.length > 0, "t.celsius names a slot the library no longer has");
            assert.match(d[0].code, /^DS_VALIDATE_/);
            assert.equal(d[0].range.start.line, RULE_PATTERN);
        } finally {
            await w.end();
        }
    });

    test("completion: a library's schemas after its qualifier; an imported schema's slots after its binding", async () => {
        const w = await opened(await host());
        try {
            /** @param {string} typed  RULE_PATTERN's line, as typed */
            const labels = async (typed) => {
                const r = await w.ask("textDocument/completion", where(APP_URI, type(w, typed)));
                return r.result.items.map((/** @type {{ label: string }} */ i) => i.label);
            };
            assert.deepEqual(await labels("    house."), ["Temp"]);
            assert.deepEqual(await labels("    house.Temp t where t."), ["room", "celsius"]);
        } finally {
            await w.end();
        }
    });

    test("hover: an imported schema, with its docstring", async () => {
        const w = await opened(await host());
        try {
            const r = await w.ask("textDocument/hover", where(APP_URI, at(APP, "Temp")));
            const shown = r.result.contents.value;
            assert.match(shown, /```ds\nschema Temp scope ttl 60_s:\n {4}room: String\n {4}celsius: Float\n```/);
            assert.match(shown, /What a room's thermometer reads\./);
        } finally {
            await w.end();
        }
    });

    test("signature help: a builtin's signatures where it is called", async () => {
        const w = await opened(await host());
        try {
            const r = await w.ask("textDocument/signatureHelp", where(APP_URI, type(w, "    house.Temp t where abs(")));
            assert.deepEqual(r.result.signatures.map((/** @type {{ label: string }} */ s) => s.label),
                             ["abs(x: Int) → Int", "abs(x: Float) → Float"]);
        } finally {
            await w.end();
        }
    });

    test("definition: a location in the file set, and in the library the compiler carries", async () => {
        const w = await opened(await host(), { sky: true });
        try {
            const temp = await w.ask("textDocument/definition", where(APP_URI, at(APP, "Temp")));
            assert.deepEqual(temp.result, { uri: "file:///libs/house.ds",
                                            range: { start: { line: 0, character: 7 }, end: { line: 0, character: 11 } } });
            const service = await w.ask("textDocument/definition", where(APP_URI, at(APP, "off room")));
            assert.deepEqual(service.result.uri, "file:///libs/house.ds");
            assert.equal(service.result.range.start.line, 5);
            const tick = await w.ask("textDocument/definition", where(SKY_URI, at(SKY, "Tick")));
            assert.deepEqual(tick.result, { uri: `file://${browser.STDLIB}/almanac.ds`,
                                            range: { start: { line: 0, character: 7 }, end: { line: 0, character: 11 } } });
        } finally {
            await w.end();
        }
    });

    test("a page's own path: `.` and `..` resolve, a URI's escapes are its path's", async () => {
        const h = await host();
        assert.equal(h.resolve("/work", "../libs/./x/.."), "/libs");
        assert.equal(h.resolve("/work", "/abs//p/"), "/abs/p");
        assert.equal(h.dirname("/a.ds"), "/");
        assert.equal(h.uriPath("file:///a%20b/c%23d.ds"), "/a b/c#d.ds");
        assert.equal(h.pathUri("/a b/c#d.ds"), "file:///a%20b/c%23d.ds");
        assert.equal(h.uriPath("untitled:1"), null, "an unsaved buffer has no path");
        assert.equal(h.read("/nowhere.ds"), null);
    });
});

test("every message the server sent in this file keeps LSP's metaModel",
     { skip: SCHEMAS ? false : "no DS_PROTOCOL_SCHEMAS" }, () => {
    assert.deepEqual([...new Set(VIOLATIONS)], []);
});
