// SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
// SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
//
// The compiler shim: DS source to .dsc bytes through the Mercury `dsc`.
// @ds-lang/ds does not compile anything itself; it builds the SAME command line
// pyds.compile builds (bindings/python/src/pyds/__init__.py) and hands
// it to a runner:
//
//     dsc compile - -o - --filename <file> [-L <dir>]*     compile, source as text
//     dsc compile <path> -o - [-L <dir>]*                   compileFile, a file by its path
//
// The NATIVE runner is the `dsc` binary: `DS_MERCURY_DSC` if set, else the
// platform package's `bin/dsc`, else `dsc` on PATH, source on stdin and the
// artefact on stdout. The wasm runner (dsc-wasm.js) takes the separately
// shipped ds_dsc module and runs the same argv; there is no fallback from one
// runner to the other.
//
// THE PLATFORM PACKAGE is this machine's native build, installed by npm from
// @ds-lang/ds's `optionalDependencies`: `@ds-lang/ds-<platform>-<arch>`, by
// `process.platform` and `process.arch`. Its package.json names the `os`,
// `cpu` and `libc` it is for, so npm installs the one that fits and no other.
// It holds `ds.node`, which index.js loads, and `bin/dsc` with the standard
// library beside it at `share/ds/stdlib` ([LIMP.3.3.1]).
//
// No version pre-check ([LDET.1.10]): the loader refuses an artefact from
// another series, and a second check here would be a second source for the
// same rule.

import { spawnSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join, resolve } from "node:path";

// The compiler refused the source (its exit status 1): pyds's CompileRefused;
// or stopped before it finished (3, [RCLI.3.1]): InternalCompilerError. Both
// live in bind.js, so every host throws the same classes.
import { CompileRefused, InternalCompilerError } from "./bind.js";

/** @import { CompileOptions } from "./types.js" */

export { CompileRefused, InternalCompilerError };

/**
 * The name of this machine's platform package: `@ds-lang/ds-<platform>-<arch>`.
 * @returns {string}
 */
export function platformPackage() {
    return `@ds-lang/ds-${process.platform}-${process.arch}`;
}

/**
 * The directory this machine's platform package is installed in, as Node
 * resolves a package from here, or null where it is not installed.
 * @returns {string | null}
 */
export function platformDir() {
    try {
        return dirname(createRequire(import.meta.url).resolve(`${platformPackage()}/package.json`));
    } catch {
        return null;
    }
}

/**
 * Compile DS source text to .dsc bytes (a Uint8Array) for Engine.loadDsc.
 *
 * `file` is what diagnostics and the artefact's DsSource atom call the source
 * ([RDSC.14.2.3]), recorded as given. `searchPath` directories resolve imports
 * (-L); source handed over as text has no directory of its own, so nothing
 * beside it is found unless searchPath says so — compileFile defaults it to
 * the file's directory.
 *
 * Throws CompileRefused on exit 1, InternalCompilerError on exit 3, and Error
 * when the invocation fails (any other status, or no binary).
 *
 * @param {string} source
 * @param {CompileOptions} [options]
 * @returns {Uint8Array}
 */
export function compile(source, { file = "<input>", searchPath = [] } = {}) {
    if (typeof source !== "string") throw new TypeError("compile: want DS source text");
    const argv = ["compile", "-", "-o", "-", "--filename", file];
    for (const p of searchPath) argv.push("-L", resolve(p));
    return run(argv, Buffer.from(source), file);
}

/**
 * Run the native `dsc` with `argv`, `input` on its stdin: the artefact, or
 * CompileRefused for `file` on exit 1, InternalCompilerError on exit 3.
 * @param {string[]} argv
 * @param {Buffer} input
 * @param {string} file
 * @returns {Uint8Array}
 */
function run(argv, input, file) {
    const dsc = process.env.DS_MERCURY_DSC || platformDsc() || "dsc";
    const proc = spawnSync(dsc, argv, { input, maxBuffer: 1 << 30 });
    if (proc.error) {
        if (/** @type {NodeJS.ErrnoException} */ (proc.error).code === "ENOENT")
            throw new Error(`no dsc binary: ${JSON.stringify(dsc)} is not there -- ` +
                            "set DS_MERCURY_DSC or put dsc on PATH", { cause: proc.error });
        throw proc.error;
    }
    const stderr = proc.stderr.toString().trim();
    if (proc.status === 1) throw new CompileRefused(file, stderr);
    if (proc.status === 3) throw new InternalCompilerError(file, stderr);
    if (proc.status !== 0)
        throw new Error(`dsc exited ${proc.status ?? proc.signal} on ${file}:\n${stderr}`);
    return new Uint8Array(proc.stdout);
}

/**
 * The platform package's `dsc`, or null where the package or its `dsc` is
 * not installed.
 * @returns {string | null}
 */
function platformDsc() {
    const dir = platformDir();
    const dsc = dir === null ? null : join(dir, "bin", "dsc");
    return dsc !== null && existsSync(dsc) ? dsc : null;
}

/**
 * Compile a .ds file: `dsc compile <path>`, so the compiler reads the file
 * itself, and with it the file's companion `.dstest` beside it ([LTSL.2.4]),
 * which source handed over as text has no place to be beside. Diagnostics and
 * the artefact name it as given ([RDSC.14.2.3]). `searchPath` defaults to the
 * file's own directory, so an import of a file sitting beside it resolves
 * (pyds's compile_file, IMPNOOP1). Pass [] to search nowhere.
 *
 * @param {string} path
 * @param {Omit<CompileOptions, "file">} [options]
 * @returns {Uint8Array}
 */
export function compileFile(path, { searchPath } = {}) {
    const file = String(path);
    // Read first, so a missing file is the same error it always was.
    readFileSync(file);
    const argv = ["compile", file, "-o", "-"];
    for (const p of searchPath ?? [dirname(file)]) argv.push("-L", resolve(p));
    return run(argv, Buffer.alloc(0), file);
}
