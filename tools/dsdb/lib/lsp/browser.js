// SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
// SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
//
// `ds lsp` in a page: the language server (session.js) with a page's host.
// Nothing here, nor anything it imports, is from Node. The page gives what
// Node finds on disk:
//
// - THE COMPILER: ds_dsc, the wasm `dsc` (its module, or a URL to import),
//   run through `@ds-lang/ds/browser`'s `runDsc` and `compileWasm`, which the
//   page passes in as `binding`, so a compile has the command line every host
//   builds. Its `.wasm` may be given too, as bytes or compiled, and is then
//   compiled once rather than fetched for every run.
// - THE FILES: an in-memory file set, by absolute path: the libraries a
//   program imports, each at its path, and anything else a compile reads. The
//   page keeps the set and changes it as it likes, then says so with
//   `workspace/didChangeWatchedFiles`, as an editor says a file on disk
//   changed. A document's own text comes from the client, as under Node.
// - THE STANDARD LIBRARY: the one ds_dsc's module carries (`library`), at
//   `<the compiler's directory>/../share/ds/stdlib` ([LIMP.3.3.1], [RCLI.1.11]):
//   runDsc writes it there for each run, and the session reads it there.
//
// A document's URI names a path when it is a `file:` URI, as under Node; its
// directory is then the first search-path entry ([LIMP.3.1]), and its imports
// resolve through the file set. Paths are POSIX: `/` separated, and absolute.
//
// A page runs the session in a worker (`startLspWorker`), where a compile
// cannot stall the page, and speaks to it in the protocol's own messages as
// JSON text over `postMessage`, which an editor's LSP client takes as its
// transport. `lspSession` is exported as well, for a page that runs it itself.

import { lspSession } from "./session.js";

export { lspSession };

/** @import { LspHost, LspSession } from "./session.js" */
/** @import { ModuleSource } from "@ds-lang/ds/browser" */

/**
 * argv[0] for ds_dsc: an absolute path, whose directory's `../share/ds/stdlib`
 * holds the standard library the compiler carries ([RCLI.1.11]).
 */
export const PROGRAM = "/ds_dsc/bin/dsc";

/** Where that library is: `<PROGRAM's directory>/../share/ds/stdlib`. */
export const STDLIB = "/ds_dsc/share/ds/stdlib";

/**
 * The parts of `@ds-lang/ds/browser` the host runs the compiler through.
 * @typedef {object} BrowserBinding
 * @property {typeof import("@ds-lang/ds/browser").runDsc} runDsc
 * @property {typeof import("@ds-lang/ds/browser").compileWasm} compileWasm
 * @property {typeof import("@ds-lang/ds/browser").CompileRefused} CompileRefused
 */

/** @typedef {LspHost & { files: Map<string, string> }} BrowserHost  the host, and the file set it reads */

/**
 * A page's host for the session: ds_dsc and an in-memory file set.
 * @param {object} o
 * @param {BrowserBinding} o.binding  `@ds-lang/ds/browser`, as the page imported it
 * @param {ModuleSource} o.compiler  ds_dsc: ds_dsc.mjs's module, its URL, or its factory (which carries no
 *   standard library: the compiler then refuses every compile, [RCLI.1.11])
 * @param {Uint8Array | ArrayBuffer | WebAssembly.Module} [o.compilerWasm]  ds_dsc's `.wasm`, its bytes or
 *   compiled; with none, the module fetches it beside itself for every run
 * @param {Map<string, string>} [o.files]  the file set, by absolute path; kept, not copied
 * @returns {Promise<BrowserHost>}
 */
export async function browserHost({ binding, compiler, compilerWasm, files = new Map() }) {
    const module = typeof compiler === "string" || compiler instanceof URL ? await import(String(compiler)) : compiler;
    const library = libraryOf(module);
    // A Uint8Array over a SharedArrayBuffer is not a BufferSource to TypeScript, and is to the engine.
    const wasmModule = compilerWasm === undefined || compilerWasm instanceof WebAssembly.Module
        ? compilerWasm : await WebAssembly.compile(/** @type {BufferSource} */ (compilerWasm));
    const run = { wasmModule, program: PROGRAM };
    const below = `${STDLIB}/`;

    /**
     * A search-path entry the compiler can open: one the file set has a file
     * under. `dsc` refuses the whole compile over a directory that is not
     * there, as under Node (ports.js), and in the compiler's own file system
     * only what the set holds is there.
     * @param {string} dir
     */
    const there = (dir) => {
        const d = dir.endsWith("/") ? dir : `${dir}/`;
        for (const p of files.keys()) if (p.startsWith(d)) return true;
        return false;
    };

    return {
        files,
        async dumpAst(text, file) {
            const r = await binding.runDsc(module, ["dump-ast", "-", "--filename", file],
                                           { stdin: new TextEncoder().encode(text), ...run });
            if (r.status === 0) return { tree: JSON.parse(new TextDecoder().decode(r.stdout)) };
            if (r.status === 1) return { refused: r.stderr };
            throw new Error(`dsc dump-ast exited ${r.status}: ${r.stderr.trim()}`);
        },
        async compile(text, file, search) {
            try {
                await binding.compileWasm(module, text,
                                          { file, searchPath: search.filter(there), files: Object.fromEntries(files),
                                            ...run });
                return null;
            } catch (err) {
                if (err instanceof binding.CompileRefused) return err.diagnostics;
                throw err;
            }
        },
        read: (path) => files.get(path)
            ?? (path.startsWith(below) ? library.get(path.slice(below.length)) : undefined) ?? null,
        stdlib: () => (library.size ? STDLIB : null),
        uriPath: (uri) => (uri.startsWith("file:") ? decodeURIComponent(new URL(uri).pathname) : null),
        pathUri: (path) => `file://${path.split("/").map(encodeURIComponent).join("/")}`,
        dirname: dirOf,
        resolve: (base, path) => normal(path.startsWith("/") ? path : `${base}/${path}`),
    };
}

/**
 * The standard library a compiler module carries, by its path below the
 * library's root: its `library` export, which a bare factory has not got.
 * @param {unknown} module
 * @returns {Map<string, string>}
 */
function libraryOf(module) {
    const lib = typeof module === "function" || module === null || typeof module !== "object"
        ? undefined : Reflect.get(module, "library");
    /** @type {Map<string, string>} */
    const out = new Map();
    if (lib === undefined || lib === null) return out;
    if (typeof lib !== "object") throw new TypeError("ds lsp: ds_dsc's `library` is not its standard library");
    for (const [rel, text] of Object.entries(lib)) {
        if (typeof text !== "string") throw new TypeError(`ds lsp: ds_dsc's library entry ${rel} is not text`);
        out.set(rel, text);
    }
    return out;
}

/**
 * A POSIX path's directory: "/" for a file at the root.
 * @param {string} path
 */
function dirOf(path) {
    const at = path.lastIndexOf("/");
    return at <= 0 ? "/" : path.slice(0, at);
}

/**
 * An absolute POSIX path with `.`, `..` and repeated `/` taken out, as Node's
 * `path.resolve` gives it: no trailing `/`, and `..` at the root is the root.
 * @param {string} path
 */
function normal(path) {
    /** @type {string[]} */
    const out = [];
    for (const s of path.split("/")) {
        if (s === "" || s === ".") continue;
        if (s === "..") out.pop();
        else out.push(s);
    }
    return `/${out.join("/")}`;
}

/**
 * What a worker's global gives the protocol: messages out, and messages in
 * through a listener it can take back.
 * @typedef {{ postMessage: (message: string) => void,
 *     addEventListener: (type: "message", listener: (event: MessageEvent) => void) => void,
 *     removeEventListener?: (type: "message", listener: (event: MessageEvent) => void) => void }} Scope
 */

/**
 * Serve the page from inside a worker: each message it posts is one of the
 * protocol's messages, as JSON text (or the object itself), and each the
 * session sends is posted back as JSON text. What the session logs goes to
 * the console. After `exit` the worker answers nothing, and `exited` holds
 * the session's exit status.
 * @param {object} o
 * @param {LspHost} o.host  `browserHost`'s, or the page's own
 * @param {Scope} [o.scope]  the worker's global
 * @param {string[]} [o.libs]  library directories for every compile, after the document's own
 * @param {number} [o.settleMs]  how long a change waits, with no change after it, to be analysed
 * @param {string} [o.version]  the server's version, for `serverInfo`
 * @returns {{ session: LspSession, exited: Promise<number>, close: () => void }}
 */
export function startLspWorker({ host, scope = /** @type {Scope} */ (/** @type {unknown} */ (globalThis)), libs,
                                 settleMs, version }) {
    const session = lspSession({ host, send: (msg) => scope.postMessage(JSON.stringify(msg)),
                                 log: (line) => console.error(line), libs, settleMs, version });
    /** @type {(code: number) => void} */
    let exit = () => {};
    /** @type {Promise<number>} */
    const exited = new Promise((resolve) => { exit = resolve; });
    /** @param {MessageEvent} event */
    const listener = (event) => {
        /** @type {unknown} */
        let msg = event.data;
        if (typeof msg === "string") {
            try {
                msg = JSON.parse(msg);
            } catch {
                // Not a message at all: the protocol's own answer, and nothing for the session.
                scope.postMessage(JSON.stringify({ jsonrpc: "2.0", id: null,
                                                   error: { code: -32700, message: "not JSON" } }));
                return;
            }
        }
        session.receive(msg).then((code) => {
            if (code === null) return;
            close();
            exit(code);
        }, (err) => console.error(`ds lsp: ${err instanceof Error ? err.message : String(err)}`));
    };
    const close = () => scope.removeEventListener?.("message", listener);
    scope.addEventListener("message", listener);
    return { session, exited, close };
}
