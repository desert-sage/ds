// SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
// SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
//
// ds_dsc's byte-identity gate: two corpora through @ds-lang/ds's wasm runner
// (bindings/js/lib/dsc-wasm.js), the path a caller takes, against the
// native dsc's reference (scripts/release/js_dsc_build.py native-inputs).
//
// - The lowering corpus (REF_DIR): the same exit status for every source, and
//   for every compiled one the same bytes.
// - The compiler conformance corpus posed as command lines (COMPILER_REF_DIR):
//   the same exit status, the same DS_ codes on stderr, the same stderr bytes
//   and the same stdout bytes. A 64-bit host cannot see a defect only a 32-bit
//   `int` has; this corpus is the one that would.
// - The scale program (SCALE_REF_DIR): one library large enough that neither
//   corpus comes near it. The wasm32 grade has no collector, so a compile
//   holds all it allocates in one heap. At the runtime's own heap
//   (DSC_DEFAULT_HEAP) it must overflow, so the case is past that heap; at the
//   heap the runner sizes for it, exit 0 and the same bytes.
// - The heap check's negative fixture (OVERFLOW_DIR): a program far past
//   the runtime's own heap, run at that heap. Exit 3, an internal compiler
//   error ([RCLI.3.1]), "heap overflow" on stderr and no artefact; a trap,
//   another status or an artefact fails it.
//
// One junit testcase per compile, so the lane's report names what differs.
//
//   node scripts/release/js_dsc_gate.mjs MODULE.mjs MODULE.wasm REF_DIR COMPILER_REF_DIR SCALE_REF_DIR OVERFLOW_DIR JUNIT CORPUS_DIR
//
// Run from the repository root, under emsdk's Node for wasm32 (Node >= 23 for
// the unbuilt wasm64 target).

import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join, relative } from "node:path";
import { pathToFileURL } from "node:url";

import { DSC_DEFAULT_HEAP, runDsc } from "../../bindings/js/lib/dsc-wasm.js";

const [module, wasmPath, ref, cref, sref, oref, junit, corpus] = process.argv.slice(2);
if (!corpus) {
    console.error("usage: js_dsc_gate.mjs MODULE.mjs MODULE.wasm REF_DIR COMPILER_REF_DIR SCALE_REF_DIR OVERFLOW_DIR JUNIT CORPUS_DIR");
    process.exit(2);
}
// THE MODULE, NOT ITS FACTORY: the package's module exports the standard
// library as `library`, which the runner writes beside the program before
// `main` ([RCLI.1.11]), as a caller's compile gets it. A factory alone
// carries none, and every compile would be refused.
const compiler = await import(pathToFileURL(module).href);
if (typeof compiler.library?.["units/core.ds"] !== "string") {
    console.error(`${module} exports no library holding units/core.ds: every compile would be refused`);
    process.exit(1);
}
const wasmBinary = new Uint8Array(readFileSync(wasmPath));
const rc = JSON.parse(readFileSync(join(ref, "rc.json"), "utf8"));
// WHAT EACH SOURCE IS HANDED IS THE REFERENCE'S, NOT DECIDED HERE.
// scripts/release/js_dsc_build.py's native step writes each source's argv
// (`argv_for`) and the exact text it compiled (`<stem>.stdin`: a source with no
// `use` line given `use default` first, by scripts/release/compile_corpus.py's
// `as_program`), and how many sources the corpus says must compile, so the two
// compilers are handed the same things.
// AND THE PROGRAM IT RAN AS: the wasm compiler runs as the native binary's own
// path, so both find the library at the same `<dir>/../share/ds/stdlib` and
// name a library file the same way in a diagnostic ([RCLI.1.11]).
const inputs = JSON.parse(readFileSync(join(ref, "inputs.json"), "utf8"));
const sources = readdirSync(corpus).filter((f) => f.endsWith(".ds")).sort();
if (!sources.length) {
    console.error(`no .ds under ${corpus}: a vacuous corpus proves nothing`);
    process.exit(1);
}
const crc = JSON.parse(readFileSync(join(cref, "rc.json"), "utf8"));
const cinputs = JSON.parse(readFileSync(join(cref, "inputs.json"), "utf8"));
const cnames = Object.keys(crc).sort();
if (!cnames.length) {
    console.error(`no compiles in ${cref}: a vacuous corpus proves nothing`);
    process.exit(1);
}

/**
 * The files a compile reads, keyed by the path its argv names: a `--dsrt` or
 * `-d` file, and a `-L`, which is always a compiler fixture's libraries. The
 * native step wrote them under .build/ds_dsc/ref-compiler/lib/<id>,
 * and here they are extracted under COMPILER_REF_DIR/lib/<id>. The standard
 * library is never named: it comes with the module.
 */
function filesFor(argv) {
    const files = {};
    for (let i = 0; i < argv.length - 1; i++) {
        const v = argv[i + 1];
        if (argv[i] === "--dsrt" || argv[i] === "-d") files[v] = new Uint8Array(readFileSync(v));
        else if (argv[i] === "-L") {
            const at = v.indexOf("/lib/");
            if (at < 0) throw new Error(`-L ${v} is not a fixture's libraries`);
            const here = join(cref, "lib", v.slice(at + 5));
            for (const f of readdirSync(here, { recursive: true })) {
                if (f.endsWith(".ds")) files[`${v}/${relative(here, join(here, f))}`] = new Uint8Array(readFileSync(join(here, f)));
            }
        }
    }
    return files;
}

class NotInReference extends Error {}

const same = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);
const codes = (text) => [...text.matchAll(/^(DS_[A-Z0-9_]+):/gm)].map((m) => m[1]);
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const cases = [];
let failed = 0;

function record(suite, name, t, why) {
    const secs = ((Date.now() - t) / 1000).toFixed(3);
    if (why !== null) {
        failed++;
        console.log(`  DIFFERS  ${suite}/${name}: ${why.split("\n")[0]}`);
    }
    cases.push(`  <testcase classname="ds_dsc.${suite}" name="${esc(name)}" time="${secs}">`
               + (why === null ? "" : `<failure message="${esc(why.split("\n")[0])}">${esc(why)}</failure>`)
               + "</testcase>");
}

const t0 = Date.now();

// ── the lowering corpus ──────────────────────────────────────────────────────
for (const name of sources) {
    const argv = inputs.argv[name];
    const t = Date.now();
    let why = null;
    try {
        const want = rc[name];
        if (want === undefined || argv === undefined) throw new NotInReference();
        const stdin = new Uint8Array(readFileSync(join(ref, name.replace(/\.ds$/, ".stdin"))));
        const got = await runDsc(compiler, argv, { stdin, files: filesFor(argv), wasmBinary,
                                                   program: inputs.program });
        if (got.status !== want) why = `exit ${got.status}, the native dsc's ${want}\n${got.stderr}`;
        else if (want === 0) {
            const native = new Uint8Array(readFileSync(join(ref, name.replace(/\.ds$/, ".dsc"))));
            if (!same(native, got.stdout))
                why = `artefact differs: ${got.stdout.length} bytes, the native dsc's ${native.length}`;
        }
    } catch (err) {
        why = err instanceof NotInReference ? "not in the native reference"
            : `the runner threw: ${err?.stack ?? err}`;
    }
    record("corpus", name, t, why);
}
const missing = Object.keys(rc).filter((n) => !sources.includes(n));
for (const n of missing) {
    failed++;
    console.log(`  MISSING  ${n}: in the native reference, not in the corpus here`);
}

// ── the compiler conformance corpus ──────────────────────────────────────────
let ccompiled = 0;
for (const name of cnames) {
    const argv = cinputs.argv[name];
    const t = Date.now();
    const why = [];
    try {
        if (argv === undefined) throw new NotInReference();
        const want = {
            status: crc[name],
            stdout: new Uint8Array(readFileSync(join(cref, `${name}.stdout`))),
            stderr: new Uint8Array(readFileSync(join(cref, `${name}.stderr`))),
        };
        const stdin = new Uint8Array(readFileSync(join(cref, `${name}.stdin`)));
        const got = await runDsc(compiler, argv, { stdin, files: filesFor(argv), wasmBinary,
                                                   program: cinputs.program });
        const stderr = new TextEncoder().encode(got.stderr);
        if (got.status !== want.status) why.push(`exit ${got.status}, the native dsc's ${want.status}`);
        const a = codes(got.stderr), b = codes(new TextDecoder().decode(want.stderr));
        if (a.join(",") !== b.join(",")) why.push(`codes [${a}], the native dsc's [${b}]`);
        if (!same(stderr, want.stderr))
            why.push(`stderr differs: ${stderr.length} bytes, the native dsc's ${want.stderr.length}\n${got.stderr}`);
        if (!same(got.stdout, want.stdout))
            why.push(`stdout differs: ${got.stdout.length} bytes, the native dsc's ${want.stdout.length}`);
        if (want.status === 0 && got.status === 0) ccompiled++;
    } catch (err) {
        why.push(err instanceof NotInReference ? "not in the native reference"
                 : `the runner threw: ${err?.stack ?? err}`);
    }
    record("compiler", name, t, why.length ? why.join("; ") : null);
}

// ── the scale program ────────────────────────────────────────────────────────
// The argv and files are the native step's (`scale_reference`): `main.ds` and
// the library `big.ds`, under the directory the argv's `-L` names.
// First at the runtime's own heap, where it must overflow: a scale program
// that fits there would leave the runner's sizing untested.
const scale = JSON.parse(readFileSync(join(sref, "inputs.json"), "utf8"));
const scaleDir = scale.argv[scale.argv.indexOf("-L") + 1];
const scaleFiles = Object.fromEntries(scale.files.map(
    (f) => [`${scaleDir}/${f}`, new Uint8Array(readFileSync(join(sref, f)))]));
{
    const t = Date.now();
    let why = null;
    try {
        const got = await runDsc(compiler, scale.argv, { files: scaleFiles, wasmBinary, program: scale.program,
                                                         heapSize: DSC_DEFAULT_HEAP });
        if (got.status === 0)
            why = `compiled ${scale.source_bytes} source bytes at the runtime's own heap, so the scale case`
                + " does not test the runner's sizing; raise SCALE_BYTES in scripts/release/js_dsc_build.py";
        else if (got.status !== 3 || !got.stderr.includes("heap overflow"))
            why = `exit ${got.status} at the runtime's own heap, not 3 with "heap overflow"\n${got.stderr}`;
    } catch (err) {
        why = `the runner threw: ${err?.stack ?? err}`;
    }
    record("scale", `big.ds, ${scale.source_bytes} source bytes, at the runtime's own heap`, t, why);
}
{
    const t = Date.now();
    let why = null;
    try {
        const got = await runDsc(compiler, scale.argv, { files: scaleFiles, wasmBinary, program: scale.program });
        const native = new Uint8Array(readFileSync(join(sref, "native.dsc")));
        if (got.status !== 0) why = `exit ${got.status}, the native dsc's 0\n${got.stderr}`;
        else if (!same(native, got.stdout))
            why = `artefact differs: ${got.stdout.length} bytes, the native dsc's ${native.length}`;
    } catch (err) {
        why = `the runner threw: ${err?.stack ?? err}`;
    }
    record("scale", `big.ds, ${scale.source_bytes} source bytes`, t, why);
}

// ── past the heap ────────────────────────────────────────────────────────────
// The wasm step wrote it (`overflow_program`), and it runs at the runtime's
// own heap. Only the wasm32 `dsc` has a heap that ends a compile, so there is
// no native reference: the claim is how it fails.
// [RCLI.3.1]: the compiler cannot finish, so it exits 3 -- not 1, which says
// the program was refused. The runtime's "heap overflow" is the
// reason on stderr; `dsc.cli.rcli_3_1_run`'s exit hook makes the status.
// @spec [RCLI.3.1]
const over = JSON.parse(readFileSync(join(oref, "inputs.json"), "utf8"));
{
    const t = Date.now();
    let why = null;
    try {
        const dir = over.argv[over.argv.indexOf("-L") + 1];
        const files = Object.fromEntries(over.files.map(
            (f) => [`${dir}/${f}`, new Uint8Array(readFileSync(join(oref, f)))]));
        const got = await runDsc(compiler, over.argv, { files, wasmBinary, program: over.program,
                                                        heapSize: DSC_DEFAULT_HEAP });
        if (got.status === 0)
            why = `compiled ${over.source_bytes} source bytes, ${got.stdout.length} .dsc bytes: the runtime's`
                + " own heap now holds this program, so it tests nothing; raise OVERFLOW_BYTES in"
                + " scripts/release/js_dsc_build.py past what it holds";
        else if (got.status !== 3)
            why = `exit ${got.status}, not 3, the internal compiler error (RCLI.3.1)\n${got.stderr}`;
        else if (!got.stderr.includes("heap overflow"))
            why = `exit ${got.status} without "heap overflow" on stderr\n${got.stderr}`;
        else if (got.stdout.length !== 0)
            why = `failed with "heap overflow" and still wrote ${got.stdout.length} bytes`;
    } catch (err) {
        why = `the runner threw, where the heap check should have ended the compile: ${err?.stack ?? err}`;
    }
    record("overflow", `big.ds, ${over.source_bytes} source bytes`, t, why);
}

const secs = ((Date.now() - t0) / 1000).toFixed(1);
writeFileSync(junit, `<?xml version="1.0" encoding="UTF-8"?>\n<testsuites>\n<testsuite name="ds_dsc byte identity"`
              + ` tests="${cases.length}" failures="${failed}" time="${secs}">\n${cases.join("\n")}\n</testsuite>\n</testsuites>\n`);
// THE FLOOR IS THE CORPUS'S, as the native step derived it: every source not
// refused by the corpus's own rule compiles. Fewer means the comparison has
// gone back to matching refusals, which proves nothing about the lowering.
const compiled = Object.values(rc).filter((v) => v === 0).length;
const floor = inputs.must_compile;
console.log(`ds_dsc: ${sources.length} lowering sources (${compiled} compiled natively, `
            + `of ${floor} the corpus says must) and ${cnames.length} compiler-corpus compiles `
            + `(${ccompiled} compiled by both), a ${scale.source_bytes}-byte scale program `
            + `and a ${over.source_bytes}-byte one past the heap in ${secs}s; ${failed} differ`);
const short = !(compiled >= floor);
if (short) console.log(`  BELOW THE FLOOR: ${compiled} compiled, ${floor} must`);
console.log(`  BYTE-IDENTICAL: ${failed === 0}`);
process.exit(failed === 0 && !short ? 0 : 1);
