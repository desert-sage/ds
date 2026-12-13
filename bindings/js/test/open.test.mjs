// SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
// SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
//
// Which target open() loads under Node. With none named, the one installed:
// native where it is, else wasm with its compiler, else a refusal naming each
// path. A named target is loaded or refused, never swapped for the other.
//
// Each install is a separate Node process, since a realm loads one target,
// with DS_JS_NATIVE / DS_JS_WASM / DS_JS_DSC naming what it holds. A stub
// stands in for each target: a module where its build would be that throws
// its own name when loaded, so a case reads which loader open() ran, builds
// neither target, and runs the same on both lanes. The last test opens the
// lane's real install with no target named, which is the call the bindings
// book shows.
//
// The platform package (compile.js) is what npm installs from the package's
// `optionalDependencies`, under node_modules. Its cases run a copy of lib/ in
// a directory of their own, with no build/ beside it and no DS_JS_NATIVE, so
// the package is the only native there is, and a node_modules beside the copy
// holds it or not.

import { test, describe, before, after } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmodSync, cpSync, existsSync, mkdirSync, mkdtempSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { compile, installed, open } from "../lib/index.js";
import { platformDir, platformPackage } from "../lib/compile.js";

const INDEX = new URL("../lib/index.js", import.meta.url).href;

// The child: open() with the options it is handed, and what came of it.
const CHILD = `
const [index, options] = process.argv.slice(1);
const { open } = await import(index);
try {
    process.stdout.write(JSON.stringify({ target: (await open(JSON.parse(options))).target }));
} catch (err) {
    process.stdout.write(JSON.stringify({ refused: err.message }));
}
`;

/** The variables that name an install; each case sets its own. */
const INSTALL_ENV = ["DS_JS_NATIVE", "DS_JS_WASM", "DS_JS_DSC", "DS_JS_EMNAPI_RUNTIME"];

let dir;
let stub;
let absent;

before(() => {
    dir = mkdtempSync(join(process.env.DS_MERCURY_SCRATCH || tmpdir(), "ds-js-open-"));
    stub = {
        native: join(dir, "ds.cjs"),
        wasm: join(dir, "ds_wasm.mjs"),
        dsc: join(dir, "ds_dsc.mjs"),
        runtime: join(dir, "emnapi_runtime.cjs"),
    };
    writeFileSync(stub.native, "throw new Error(\"stub native target loaded\");\n");
    // The shape emcc writes: a default export that makes the module.
    writeFileSync(stub.wasm, `export default async function createDsWasm() {
    throw new Error("stub wasm target loaded");
}
`);
    // installed() asks only that ds_dsc is there; no case compiles.
    writeFileSync(stub.dsc, "");
    writeFileSync(stub.runtime, "exports.getDefaultContext = () => ({});\n");
    absent = { native: join(dir, "absent", "ds.node"), wasm: join(dir, "absent", "ds_wasm.mjs"),
               dsc: join(dir, "absent", "ds_dsc.mjs") };
});

after(() => { if (dir) rmSync(dir, { recursive: true, force: true }); });

/**
 * open(`options`) in a Node process whose install is `native`, `wasm` and
 * `dsc`, each a path: what it loaded, or the message it was refused with.
 */
function openIn({ native, wasm, dsc }, options = {}) {
    const env = { ...process.env };
    for (const name of [...INSTALL_ENV, "NODE_V8_COVERAGE"]) delete env[name];
    Object.assign(env, { DS_JS_NATIVE: native, DS_JS_WASM: wasm, DS_JS_DSC: dsc,
                         DS_JS_EMNAPI_RUNTIME: stub.runtime });
    const r = spawnSync(process.execPath, ["--input-type=module", "-e", CHILD, INDEX, JSON.stringify(options)],
                        { env, encoding: "utf8" });
    assert.equal(r.status, 0, `the child exited ${r.status}:\n${r.stderr}`);
    return JSON.parse(r.stdout);
}

describe("open() with no target, under Node", () => {
    test("loads native where native is installed, though wasm is too", () => {
        assert.deepEqual(openIn({ native: stub.native, wasm: stub.wasm, dsc: stub.dsc }),
                         { refused: "stub native target loaded" });
    });

    test("loads wasm where native is not installed and wasm and its compiler are", () => {
        assert.deepEqual(openIn({ native: absent.native, wasm: stub.wasm, dsc: stub.dsc }),
                         { refused: "stub wasm target loaded" });
    });

    test("is refused, naming each path, where neither target is installed", () => {
        const { refused } = openIn(absent);
        assert.match(refused, /^@ds-lang\/ds: no target is installed: /);
        for (const path of [absent.native, absent.wasm, absent.dsc])
            assert.ok(refused.includes(`(${path})`), `the refusal names ${path}: ${refused}`);
    });

    test("is refused where wasm is installed without its compiler", () => {
        const { refused } = openIn({ native: absent.native, wasm: stub.wasm, dsc: absent.dsc });
        assert.match(refused, /^@ds-lang\/ds: no target is installed: /);
        assert.ok(refused.includes(`(${absent.dsc})`), `the refusal names ${absent.dsc}: ${refused}`);
    });
});

describe("open() with a target named", () => {
    test("native, not installed, is refused though wasm is installed", () => {
        assert.deepEqual(openIn({ native: absent.native, wasm: stub.wasm, dsc: stub.dsc }, { target: "native" }),
                         { refused: `@ds-lang/ds: the native target is not installed (${absent.native})` });
    });

    test("wasm, not installed, is refused though native is installed", () => {
        assert.deepEqual(openIn({ native: stub.native, wasm: absent.wasm, dsc: stub.dsc }, { target: "wasm" }),
                         { refused: `@ds-lang/ds: the wasm target is not installed (${absent.wasm})` });
    });
});

// ── the platform package ────────────────────────────────────────────────────

const LIB = fileURLToPath(new URL("../lib/", import.meta.url));
const PLATFORM_PACKAGE = `@ds-lang/ds-${process.platform}-${process.arch}`;

// The child: what installed() finds, then open() with no target, or a
// compile with the native runner.
const PLATFORM_CHILD = `
const [index, what] = process.argv.slice(1);
const ds = await import(index);
const out = { native: ds.installed().native };
try {
    if (what === "compile") ds.compile("use default\\n");
    else out.target = (await ds.open()).target;
} catch (err) {
    out.refused = err.message;
}
process.stdout.write(JSON.stringify(out));
`;

/**
 * A copy of lib/ in a directory of its own, and beside it a node_modules
 * holding the packages named in `packages`, each `{ name, files }` with
 * `files` its paths to contents. Returns the copy's index.js.
 */
function packageInstall(packages) {
    const root = mkdtempSync(join(dir, "install-"));
    cpSync(LIB, join(root, "pkg", "lib"), { recursive: true });
    writeFileSync(join(root, "pkg", "package.json"), JSON.stringify({ type: "module" }));
    for (const { name, files } of packages) {
        const at = join(root, "node_modules", ...name.split("/"));
        mkdirSync(at, { recursive: true });
        writeFileSync(join(at, "package.json"), JSON.stringify({ name, version: "0.0.0" }));
        for (const [path, body] of Object.entries(files)) {
            mkdirSync(join(at, path, ".."), { recursive: true });
            writeFileSync(join(at, path), body);
        }
    }
    return { index: join(root, "pkg", "lib", "index.js"), modules: join(root, "node_modules") };
}

/** `what` ("open" or "compile") in a Node process over `index`, no target and no dsc named. */
function runIn(index, what) {
    const env = { ...process.env };
    for (const name of [...INSTALL_ENV, "NODE_V8_COVERAGE", "DS_MERCURY_DSC"]) delete env[name];
    Object.assign(env, { DS_JS_WASM: stub.wasm, DS_JS_DSC: stub.dsc, DS_JS_EMNAPI_RUNTIME: stub.runtime });
    const r = spawnSync(process.execPath, ["--input-type=module", "-e", PLATFORM_CHILD, index, what],
                        { env, encoding: "utf8" });
    assert.equal(r.status, 0, `the child exited ${r.status}:\n${r.stderr}`);
    return JSON.parse(r.stdout);
}

describe("the platform package, under Node", () => {
    test("is native where npm installed it, and open() loads its ds.node", () => {
        // A ds.node that is no module: the loader's refusal names the file it read.
        const { index, modules } = packageInstall([{ name: PLATFORM_PACKAGE, files: { "ds.node": "no module" } }]);
        // Node resolves a package to its real path.
        const dsNode = join(realpathSync(modules), ...PLATFORM_PACKAGE.split("/"), "ds.node");
        const r = runIn(index, "open");
        assert.equal(r.native, dsNode);
        assert.equal(r.target, undefined, `open() loaded ${r.target}, not the package's ds.node`);
        assert.ok(r.refused.includes(dsNode), `the load names ${dsNode}: ${r.refused}`);
    });

    test("absent, open() loads wasm", () => {
        const { index } = packageInstall([]);
        assert.deepEqual(runIn(index, "open"), { native: null, refused: "stub wasm target loaded" });
    });

    test("for another machine, is not this one's, and open() loads wasm", () => {
        const other = `@ds-lang/ds-${process.platform}-${process.arch === "x64" ? "arm64" : "x64"}`;
        const { index } = packageInstall([{ name: other, files: { "ds.node": "no module" } }]);
        assert.deepEqual(runIn(index, "open"), { native: null, refused: "stub wasm target loaded" });
    });

    test("absent with no wasm, the refusal names the package", () => {
        const { index } = packageInstall([]);
        const env = { ...process.env };
        for (const name of [...INSTALL_ENV, "NODE_V8_COVERAGE"]) delete env[name];
        Object.assign(env, { DS_JS_WASM: absent.wasm, DS_JS_DSC: absent.dsc });
        const r = spawnSync(process.execPath, ["--input-type=module", "-e", PLATFORM_CHILD, index, "open"],
                            { env, encoding: "utf8" });
        assert.equal(r.status, 0, `the child exited ${r.status}:\n${r.stderr}`);
        const { refused } = JSON.parse(r.stdout);
        assert.ok(refused.includes(`or the package ${PLATFORM_PACKAGE}`), `the refusal names the package: ${refused}`);
    });

    test("compiles with its bin/dsc where no DS_MERCURY_DSC names one", () => {
        // A dsc that refuses every source, saying whose it is.
        const dsc = `#!${process.execPath}\nprocess.stderr.write("the platform package's dsc");\nprocess.exit(1);\n`;
        const { index, modules } = packageInstall([{ name: PLATFORM_PACKAGE, files: { "bin/dsc": dsc } }]);
        chmodSync(join(modules, ...PLATFORM_PACKAGE.split("/"), "bin", "dsc"), 0o755);
        const r = runIn(index, "compile");
        assert.match(r.refused ?? "", /refused by dsc\nthe platform package's dsc$/);
    });
});

// The same lookups in this process, over lib/ itself, where no platform
// package is installed beside it.

/** `body` with the variables in `vars` set (undefined unsets one), then restored. */
function withEnv(vars, body) {
    const saved = Object.fromEntries(Object.keys(vars).map((k) => [k, process.env[k]]));
    try {
        for (const [k, v] of Object.entries(vars)) {
            if (v === undefined) delete process.env[k];
            else process.env[k] = v;
        }
        return body();
    } finally {
        for (const [k, v] of Object.entries(saved)) {
            if (v === undefined) delete process.env[k];
            else process.env[k] = v;
        }
    }
}

describe("the platform package, in this process", () => {
    test("is named by this machine's platform and architecture", () => {
        assert.equal(platformPackage(), PLATFORM_PACKAGE);
    });

    test("is found only where its package.json is", () => {
        const at = platformDir();
        assert.ok(at === null || existsSync(join(at, "package.json")), `platformDir() gave ${at}`);
    });

    test("with no variable naming native, installed() looks in build/ and then for the package", () => {
        const native = withEnv({ DS_JS_NATIVE: undefined }, () => installed().native);
        const at = platformDir();
        const want = [join(LIB, "..", "build", "ds.node"), ...(at === null ? [] : [join(at, "ds.node")])];
        assert.ok(native === null || want.includes(native), `installed().native is ${native}`);
    });

    test("with no dsc named and none on PATH, compile() names the dsc it looked for", () => {
        const empty = mkdtempSync(join(dir, "path-"));
        assert.throws(() => withEnv({ DS_MERCURY_DSC: undefined, PATH: empty },
                                    () => compile("use default\n")),
                      platformDir() === null ? /^Error: no dsc binary: "dsc" is not there/ : /./);
    });
});

const HERE = installed();
const NOTHING_HERE = HERE.native === null && (HERE.wasm === null || HERE.wasmCompiler === null)
    ? "no target is installed here: the js lanes name one (DS_JS_NATIVE, or DS_JS_WASM and DS_JS_DSC)" : false;

test("open() with no target loads this install's target, and an engine runs on it", {
    skip: NOTHING_HERE,
}, async () => {
    const ds = await open();
    assert.equal(ds.target, HERE.native !== null ? "native" : "wasm");
    const e = new ds.Engine();
    e.close();
});
