// SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
// SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
//
// The compiler's wasm runner: ds_dsc, the Mercury `dsc` built for
// wasm32, run with the SAME argv the native runner gives the binary
// (compile.js), so the two are one command line with two runners. Nothing from Node: it runs in a page and under Node
// alike.
//
// ONE INSTANCE PER COMPILE: Mercury's runtime keeps global state and
// `main` exits, so each compile instantiates the module afresh. Standard input
// and output are bytes, through Emscripten's `FS.init`: the source goes in on
// stdin, the `.dsc` comes back on stdout, exactly as the binary's pipes carry
// them. Files the compile reads (`-L` directories) are
// written into the instance's in-memory file system at the paths the argv
// names. The module's own exit is caught, never allowed to end the process
// (`quit`), nor to set its exit code.
//
// THE PROGRAM'S NAME IS GIVEN, NOT TAKEN: argv[0] is where the compiler finds
// the standard library it ships with, `<its directory>/../share/ds/stdlib`
// ([LIMP.3.3.1], [RCLI.1.11]), and under Node Emscripten would otherwise take
// it from the host's own script (process.argv[1]). It is `program`, else
// DEFAULT_PROGRAM.
//
// THE LIBRARY COMES WITH THE COMPILER: the
// ds_dsc package's module exports `library`, every `.ds` file of the
// standard library by its path below the library's root, generated from the
// committed `stdlib/` when the package is made. Before `main`, this writes each
// at `<program's directory>/../share/ds/stdlib/<path>`, so a page or Node
// caller sets up nothing; a `dsc` that finds no library there refuses every
// compile, exit 2. A caller's own `files` are written after, and win.
//
// THE HEAP IS SIZED PER RUN: ds_dsc's Mercury grade has no collector, so a
// compile keeps everything it allocates in one heap, and running past it ends
// the compile with "heap overflow", exit 3. A run whose input would outgrow
// the runtime's own heap is given one in proportion to its input, through
// `MERCURY_OPTIONS`, which the module exports `ENV` to take.

import { CompileRefused, InternalCompilerError } from "./bind.js";

/** @import { ModuleSource, WasmCompileOptions } from "./types.js" */

/**
 * The parts of an Emscripten module the runner uses.
 * @typedef {object} DscModule
 * @property {{
 *     init: (stdin: () => number | null, stdout: (c: number | null) => void, stderr: (c: number | null) => void)
 *         => void,
 *     mkdirTree: (path: string) => void,
 *     writeFile: (path: string, data: string | Uint8Array) => void,
 * }} FS
 * @property {(argv: string[]) => number | undefined} callMain
 * @property {Record<string, string>} [ENV]  the environment `main` reads; absent from a module linked
 *   without it, which then runs at the runtime's own heap
 */

/** @typedef {(options: object) => Promise<DscModule>} DscFactory */

/**
 * The directory part of a path, "." for none.
 * @param {string} p
 */
const dirOf = (p) => (p.includes("/") ? p.slice(0, p.lastIndexOf("/")) || "/" : ".");

/**
 * The directory a file's path needs made. Without `.` and `..`, which the file
 * system's mkdir refuses, and which it resolves when the file is written: a
 * caller's relative path, `cold.ds` or `../a.ds`, is a path like any other.
 * @param {string} p
 */
const dirToMake = (p) => dirOf(p).split("/").filter((s) => s !== "." && s !== "..").join("/") || "/";

/** argv[0] when the caller names none: an absolute path, so `../share` is too. */
export const DEFAULT_PROGRAM = "/ds_dsc/bin/dsc";

/**
 * The heap ds_dsc's runtime gives a run that sets none, in bytes: Mercury's
 * 8192 words of 4 bytes, in kilobytes.
 */
export const DSC_DEFAULT_HEAP = 32 * 1024 * 1024;

/**
 * The largest heap a run is given, in bytes: what wasm32's 4 GiB of memory
 * holds beside the 128 MiB the module starts with.
 */
export const DSC_MAX_HEAP = 2 * 1024 * 1024 * 1024;

/**
 * Heap per byte of a run's input. `dump-ast`, which takes the most, takes
 * about a third of it.
 */
const HEAP_PER_INPUT_BYTE = 1024;

const MIB = 1024 * 1024;

/**
 * The heap a run is given, in bytes, or null for the runtime's own: an input
 * of `bytes` that would outgrow that heap gets HEAP_PER_INPUT_BYTE for each of
 * them, in whole MiB, at most DSC_MAX_HEAP.
 * @param {number} bytes
 * @returns {number | null}
 */
function heapFor(bytes) {
    const want = Math.ceil((bytes * HEAP_PER_INPUT_BYTE) / MIB) * MIB;
    return want <= DSC_DEFAULT_HEAP ? null : Math.min(want, DSC_MAX_HEAP);
}

/**
 * A run's input in bytes: its standard input and the caller's files, but not
 * the standard library, which a compile reads only as far as it imports it.
 * @param {Uint8Array} stdin
 * @param {Record<string, string | Uint8Array>} files
 * @param {string} root  the standard library's directory
 * @returns {number}
 */
function inputBytes(stdin, files, root) {
    let n = stdin.length;
    for (const [path, data] of Object.entries(files)) {
        if (path.startsWith(`${root}/`)) continue;
        n += typeof data === "string" ? new TextEncoder().encode(data).length : data.length;
    }
    return n;
}

/**
 * The module factory and the library the package carries: given as the
 * module, a URL to import, or the bare factory. A bare factory carries no
 * library; the caller then writes one among `files`, or the compile is
 * refused ([RCLI.1.11]).
 * @param {ModuleSource | undefined | null} compiler
 * @returns {Promise<{ factory: DscFactory, library: Record<string, string> }>}
 */
async function compilerOf(compiler) {
    if (compiler === undefined || compiler === null)
        throw new Error("@ds-lang/ds: compiling under wasm needs ds_dsc, passed in as `compiler`");
    const m = typeof compiler === "string" || compiler instanceof URL ? await import(String(compiler)) : compiler;
    const f = typeof m === "function" ? m : Reflect.get(m, "default");
    if (typeof f !== "function") throw new TypeError("@ds-lang/ds: `compiler` is not ds_dsc");
    const lib = typeof m === "function" ? undefined : Reflect.get(m, "library");
    /** @type {Record<string, string>} */
    const library = {};
    if (lib !== undefined && lib !== null && typeof lib === "object") {
        for (const [rel, text] of Object.entries(lib)) {
            if (typeof text !== "string") throw new TypeError(`@ds-lang/ds: ds_dsc's library entry ${rel} is not text`);
            library[rel] = text;
        }
    }
    return { factory: f, library };
}

/**
 * Emscripten's own ExitStatus, which callMain throws when `main` exits.
 * @param {unknown} e
 * @returns {e is { name: "ExitStatus", status: number }}
 */
function isExitStatus(e) {
    return e !== null && typeof e === "object" && Reflect.get(e, "name") === "ExitStatus"
        && typeof Reflect.get(e, "status") === "number";
}

/**
 * Run the compiler once: `{ status, stdout, stderr }`.
 * @param {ModuleSource} compiler  ds_dsc: its factory, module, or URL
 * @param {string[]} argv  as the binary takes it, without argv[0]
 * @param {object} [io]
 * @param {Uint8Array} [io.stdin]
 * @param {Record<string, string | Uint8Array>} [io.files]  path -> contents, written before main
 * @param {Uint8Array | ArrayBuffer} [io.wasmBinary]  the `.wasm`, rather than the module fetching it
 * @param {WebAssembly.Module} [io.wasmModule]  the `.wasm` already compiled, so this run only instantiates
 *   it: a caller that compiles often keeps one
 * @param {string} [io.program]  argv[0], an absolute path, DEFAULT_PROGRAM if none: the compiler finds
 *   the standard library at `<its directory>/../share/ds/stdlib` ([LIMP.3.3.1]), where the package's
 *   own `library` is written
 * @param {number} [io.heapSize]  the compiler's heap, in bytes, a whole number of KiB up to DSC_MAX_HEAP. Not
 *   given, a run whose `stdin` and `files` would outgrow DSC_DEFAULT_HEAP gets a heap in proportion to them,
 *   and any other runs at DSC_DEFAULT_HEAP
 * @returns {Promise<{ status: number, stdout: Uint8Array, stderr: string }>}
 */
export async function runDsc(compiler, argv,
                             { stdin = new Uint8Array(0), files = {}, wasmBinary, wasmModule,
                               program = DEFAULT_PROGRAM, heapSize } = {}) {
    if (!program.startsWith("/")) throw new TypeError(`@ds-lang/ds: \`program\` is ${program}, not an absolute path`);
    if (heapSize !== undefined) {
        if (typeof heapSize !== "number") throw new TypeError("@ds-lang/ds: `heapSize` is not a number");
        if (!Number.isInteger(heapSize) || heapSize <= 0 || heapSize % 1024 !== 0 || heapSize > DSC_MAX_HEAP)
            throw new RangeError(`@ds-lang/ds: \`heapSize\` ${heapSize} is not a whole number of KiB to ${DSC_MAX_HEAP}`);
    }
    const { factory, library } = await compilerOf(compiler);
    const root = `${dirOf(dirOf(program))}/share/ds/stdlib`.replace(/^\/\//, "/");
    const heap = heapSize ?? heapFor(inputBytes(stdin, files, root));
    /** @type {number[]} */
    const out = [];
    /** @type {number[]} */
    const err = [];
    let at = 0;
    class Quit extends Error {
        /** @param {number} status */
        constructor(status) {
            super(`exit ${status}`);
            this.status = status;
        }
    }
    const M = await factory({
        ...(wasmBinary === undefined ? {} : { wasmBinary }),
        // Emscripten's own hook for a module compiled already: instantiate it
        // with the imports the factory gives, and hand the instance back.
        ...(wasmModule === undefined ? {} : {
            instantiateWasm: (/** @type {WebAssembly.Imports} */ imports,
                              /** @type {(i: WebAssembly.Instance, m: WebAssembly.Module) => void} */ receive) => {
                WebAssembly.instantiate(wasmModule, imports).then((inst) => receive(inst, wasmModule));
                return {};
            },
        }),
        noInitialRun: true,
        thisProgram: program,
        print: () => {},
        printErr: () => {},
        // Emscripten's default quit ends a Node process. Rethrowing its own
        // ExitStatus lets callMain return the status, as it does in a page.
        quit: (/** @type {number} */ status, /** @type {unknown} */ toThrow) => { throw toThrow ?? new Quit(status); },
        preRun: [(/** @type {DscModule} */ m) => {
            if (heap !== null) {
                if (m.ENV === undefined) {
                    // A module linked without `ENV` takes no heap: an explicit one
                    // is refused, and a sized one leaves the runtime's own.
                    if (heapSize !== undefined)
                        throw new Error("@ds-lang/ds: this ds_dsc exports no `ENV`, so `heapSize` cannot be set");
                } else {
                    m.ENV.MERCURY_OPTIONS = `--heap-size ${heap / 1024}`;
                }
            }
            m.FS.init(() => (at < stdin.length ? stdin[at++] : null),
                      (c) => { if (c !== null) out.push(c & 0xff); },
                      (c) => { if (c !== null) err.push(c & 0xff); });
            // The program is there, as a binary's would be: the compiler
            // follows its own path through any link before it looks beside it
            // ([RCLI.1.11]), and a path that names nothing ends nowhere. Then
            // `<dir>/../share/ds/stdlib` resolves, and holds the package's
            // library.
            m.FS.mkdirTree(dirOf(program));
            m.FS.writeFile(program, new Uint8Array(0));
            for (const [rel, text] of Object.entries(library)) {
                const path = `${root}/${rel}`;
                m.FS.mkdirTree(dirOf(path));
                m.FS.writeFile(path, text);
            }
            for (const [path, data] of Object.entries(files)) {
                m.FS.mkdirTree(dirToMake(path));
                m.FS.writeFile(path, data);
            }
        }],
    });
    // Emscripten's quit for Node sets process.exitCode before it throws, and
    // a build that does not take the `quit` above runs it: the
    // compiler's status would become the process's. It is the run's, so the
    // process's own is put back. Only under Node is there one to keep.
    const proc = /** @type {{ exitCode?: number | string | null } | undefined} */ (Reflect.get(globalThis, "process"));
    const exitCode = proc?.exitCode;
    /** @type {number | undefined} */
    let status;
    try {
        // A copy: Emscripten's callMain puts argv[0] at the head of the array it is given.
        status = M.callMain([...argv]);
    } catch (e) {
        if (e instanceof Quit) status = e.status;
        else if (isExitStatus(e)) status = e.status;
        else throw e;
    } finally {
        if (proc !== undefined) proc.exitCode = exitCode;
    }
    return {
        status: status ?? 0,
        stdout: Uint8Array.from(out),
        stderr: new TextDecoder().decode(Uint8Array.from(err)),
    };
}

/**
 * Compile DS source text to `.dsc` bytes with ds_dsc: compile.js's
 * `compile` under wasm, the same argv and the same errors, and async.
 *
 * `files` holds what the compile reads by path: each `searchPath` directory's
 * files, at those paths, and with a `program`, the standard library beside it.
 *
 * @param {ModuleSource} compiler
 * @param {string} source
 * @param {WasmCompileOptions} [options]
 * @returns {Promise<Uint8Array>}
 */
export async function compileWasm(compiler, source, { file = "<input>", searchPath = [], files = {}, wasmBinary,
                                                      wasmModule, program, heapSize } = {}) {
    if (typeof source !== "string") throw new TypeError("compile: want DS source text");
    const argv = ["compile", "-", "-o", "-", "--filename", file];
    for (const p of searchPath) argv.push("-L", p);
    const r = await runDsc(compiler, argv, {
        stdin: new TextEncoder().encode(source), files, wasmBinary, wasmModule, program, heapSize,
    });
    const stderr = r.stderr.trim();
    if (r.status === 1) throw new CompileRefused(file, stderr);
    if (r.status === 3) throw new InternalCompilerError(file, stderr);
    if (r.status !== 0) throw new Error(`dsc exited ${r.status} on ${file}:\n${stderr}`);
    return r.stdout;
}
