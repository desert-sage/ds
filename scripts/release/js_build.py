# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Build and test @ds-lang/ds — the `js` gate lane's machinery.

THE BINDING'S OWN BUILD AND TEST ARE `scripts/js/check.py`, the public path,
and this module imports them. What is here is what only CI and the release
need:

- the VENDORED link set (`scripts/vendor/vendor.py`) in place of `pkg-config`'s;
- the `coverage.tsv` check, over `scripts/release/libds_functions.py`, which the Lua and
  C++ lanes share;
- dsdb's fixtures, type check and suite beside @ds-lang/ds's, and the protocol
  schemas its suite checks against: dsdb runs on @ds-lang/ds, so its suite runs
  in this lane, on both targets;
- the wasm target's two placed steps.

The NATIVE lane: the glue compiled against this branch's libds.a, the
fixtures compiled by this branch's Mercury dsc, and the one suite run under
Node. A lane that linked a released libds, or loaded committed .dsc files,
would report on code the change is not in.
"""
from __future__ import annotations

import gzip
import importlib.util
import os
import platform
import shutil
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_check():
    """scripts/js/check.py, loaded BY PATH under a name of its own:
    `check` is a common module name (bindings/mercury has a scripts/mercury/check.py too),
    and an import by that name would take whichever one sys.modules met first."""
    if "js_check" in sys.modules:
        return sys.modules["js_check"]
    path = ROOT / "scripts" / "js" / "check.py"
    spec = importlib.util.spec_from_file_location("js_check", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["js_check"] = module
    spec.loader.exec_module(module)
    return module


check = _load_check()

PKG = check.PKG
BINDINGS = check.BINDINGS
WORK = check.WORK
# dsdb, the debugger, runs on @ds-lang/ds; its suite runs in this lane.
DSDB = ROOT / "tools" / "dsdb"

_say = check.say
_run = check.run


def _load_dsdb_check():
    """scripts/dsdb/check.py, loaded by path as `check` is. It is the public
    statement of dsdb's pins and its type-check, and it loads the same
    `check` this module has."""
    if "dsdb_check" in sys.modules:
        return sys.modules["dsdb_check"]
    spec = importlib.util.spec_from_file_location(
        "dsdb_check", ROOT / "scripts" / "dsdb" / "check.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["dsdb_check"] = module
    spec.loader.exec_module(module)
    return module


dsdb_check = _load_dsdb_check()

PROTOCOL_ENV = dsdb_check.PROTOCOL_ENV
protocol_schemas = dsdb_check.protocol_schemas


def compile_fixtures() -> Path:
    """@ds-lang/ds's fixtures and dsdb's, by this branch's dsc
    (`DS_MERCURY_DSC`). dsdb's are prefixed `dsdb_`, so the one directory
    stays one name space."""
    dsc = os.environ.get("DS_MERCURY_DSC")
    if not dsc or not Path(dsc).is_file():
        raise SystemExit("js: DS_MERCURY_DSC does not name a dsc — mercury.build or "
                         "release.build builds it, and the step reads it")
    return check.compile_fixtures(dsc, sorted((DSDB / "test" / "fixtures").glob("*.ds")))


# The TextMate grammar's check (tools/textmate-ds): VS Code's own tokenizer
# and the Oniguruma it runs regular expressions with, built to wasm. Both are
# JavaScript and wasm, so they run wherever Node does, on either target's
# lane. Pinned and fetched as the type check's are; the suite finds them under
# the directory TEXTMATE_ENV names.
TEXTMATE = {
    "vscode-textmate": ("https://registry.npmjs.org/vscode-textmate/-/vscode-textmate-9.3.2.tgz",
                        "n2uGbUcrjhUEBH16uGA0TvUfhWwliFZ1e3+pTjrkim1Mt7ydB41lV08aUvsi70OlzDWp6X7Bx3w/x3fAXIsN0Q=="),
    "vscode-oniguruma": ("https://registry.npmjs.org/vscode-oniguruma/-/vscode-oniguruma-2.0.1.tgz",
                         "poJU8iHIWnC3vgphJnrLZyI3YdqRlR27xzqDmpPXYzA93R4Gk8z7T6oqDzDoHjoikA2aS82crdXFkjELCdJsjQ=="),
}
TEXTMATE_ENV = "DS_TEXTMATE_MODULES"

# The tree-sitter grammar's check (tools/tree-sitter-ds): the
# tree-sitter CLI, which generates the parser from grammar.js with Node and
# compiles and tests it with the C compiler the lane has. It is a native binary,
# so one per machine: tree-sitter's own release builds, pinned by the sha512 of
# the .gz asset. GitHub states each asset's sha256, and these were checked
# against it when pinned (v0.27.1: x64 d01042f9…c98b7d, arm64 404be5d5…139ec5).
# Not npm's `tree-sitter-cli`, whose install script downloads this same binary
# outside any pin. The suite finds it at the path TREE_SITTER_ENV names; on a
# machine with no pinned build that is unset, and the run says so.
TREE_SITTER_VERSION = "0.27.1"
_TREE_SITTER_URL = ("https://github.com/tree-sitter/tree-sitter/releases/download/"
                    f"v{TREE_SITTER_VERSION}/tree-sitter-linux-{{}}.gz")
TREE_SITTER = {
    "x86_64": (_TREE_SITTER_URL.format("x64"),
               "N81I7eck2YnAHCla5ygdUOMuXj6gRa+a9HToGriCl+433bCW3+BwhWo7MyAhDR3t1I1mKKq8GcRD8qJ755guoA=="),
    "aarch64": (_TREE_SITTER_URL.format("arm64"),
                "Y8MHPdX4H+GYoLlIfhuIqkrkMm03+G0t3gs5Nq3D6vuz7st+Erq7lhxlkxEY/XxWAPN6f3aje1z3TapqAZWi5w=="),
}
TREE_SITTER_ENV = "DS_TREE_SITTER"


def textmate_modules() -> Path:
    """The node_modules directory holding TEXTMATE's packages, each fetched
    and verified."""
    for name in TEXTMATE:
        check.npm_package(name, TEXTMATE)
    return WORK / "npm" / "node_modules"


def tree_sitter() -> Path | None:
    """The pinned tree-sitter CLI for this machine, fetched, verified, unpacked
    and run once (`--version`), so a binary this machine cannot execute fails
    here rather than in the grammar's check. None on a machine with no pinned
    build."""
    machine = platform.machine()
    if machine not in TREE_SITTER:
        print(f"js: no tree-sitter {TREE_SITTER_VERSION} build is pinned for "
              f"{machine}; {TREE_SITTER_ENV} is unset", flush=True)
        return None
    exe = WORK / f"tree-sitter-{TREE_SITTER_VERSION}" / "tree-sitter"
    if not exe.is_file():
        url, integrity = TREE_SITTER[machine]
        blob = check._fetch_pinned(f"tree-sitter {TREE_SITTER_VERSION}", url, integrity)
        exe.parent.mkdir(parents=True, exist_ok=True)
        part = exe.with_name(f".tree-sitter.{os.getpid()}")
        part.write_bytes(gzip.decompress(blob))
        part.chmod(0o755)
        part.replace(exe)
        print(f"js: tree-sitter {TREE_SITTER_VERSION} (sha512 verified) -> {exe}",
              flush=True)
    _run(exe, "--version")
    return exe


def run_suite(target: str, fixtures: Path, junit: str | None, *,
              node: str = "node", extra_env: dict | None = None,
              lcov: str | None = None) -> None:
    """The one suite, @ds-lang/ds's and dsdb's, on one target, with the junit
    report the lane's Report document reads. `lcov` is the `coverage` gate's
    ([ITST.10.9]): Node's line coverage of the suite, written there."""
    check.run_suite(target, fixtures, junit, node=node,
                    extra_tests=[*sorted((DSDB / "test").glob("*.test.mjs")),
                                 *sorted((ROOT / "scripts/private/tests/dsdb").glob("*.test.mjs"))],
                    extra_env={TEXTMATE_ENV: str(textmate_modules()),
                               **({TREE_SITTER_ENV: str(cli)} if (cli := tree_sitter()) else {}),
                               **(extra_env or {})},
                    lcov=lcov)


# ── the wasm lane: two placed steps ──
#
# The wasm target needs a native tool ds-emsdk does not have: the Mercury dsc
# (it links a native RE2) to compile the fixtures. So step one runs on
# ds-build, where it exists, and hands the fixtures to step two on ds-emsdk.
#
# THE LIBDS IS THE wasm32 ROW'S SHIPPED TARBALL, read as a product of
# release.build's `libds-wasm32-regex` step, which builds its archive from
# libds.build.

# emnapi — Node-API for Emscripten (MIT): the binding's own pins
# (`check.EMNAPI`), not a copy. This lane's glue, the public wasm target and
# the ds-tools package's bundled runtime are then one emnapi, and a bump moves
# all three.
EMNAPI = check.EMNAPI

# THE SUITE RUNS ON EMSDK'S NODE 20. Under Node the wasm target compiles with
# ds_dsc, which is wasm32 and so needs no memory64 floor;
# Node 20 is the floor both package.json files state (JS_STYLE.md JS.1). It is
# the one ds_dsc's own gate runs on, js_dsc_build.EMSDK_NODE, so
# the two lanes run one Node.
#
# THE COMPILER IS THE RELEASE'S OWN ds_dsc-<version>.tgz, read as a
# product and unpacked where the package looks for it (build/ds_dsc/,
# the tarball's own layout), and named by DS_JS_DSC as the gates name it.
# The lane builds no compiler.
DSC_DIR = PKG / "build" / "ds_dsc"


def native_inputs(out_tar: Path) -> None:
    """STEP ONE, on ds-build: the fixtures compiled by this branch's dsc, in one
    tarball for the wasm step. The dsc is a graph product, named by
    DS_MERCURY_DSC as the native lane names its own: release.build's static
    `mercury-release-amd64-dsc`, so this step builds no compiler."""
    _say("js wasm lane, native half: this branch's dsc, from the graph")
    fixtures = compile_fixtures()

    out_tar.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(out_tar, "w") as t:
        for f in sorted(fixtures.glob("*.dsc")):
            t.add(f, arcname=f"fixtures/{f.name}")
    print(f"js: {out_tar} ({out_tar.stat().st_size} bytes)", flush=True)


def _link_line(provenance: Path) -> list[str]:
    """`[link]` from a libds tarball's PROVENANCE.txt: exactly one line,
    `c++ <your objects> -I include lib/libds.a lib/libprotobuf-c.a <flags>`
    (scripts/release/provenance.py). Any other shape stops rather than guessing."""
    lines = provenance.read_text().splitlines()
    body = [ln for ln in lines[lines.index("[link]") + 1:]
            if ln.strip() and not ln.startswith("#")]
    prefix = "c++ <your objects> -I include lib/libds.a lib/libprotobuf-c.a"
    if not body or not body[0].startswith(prefix):
        raise SystemExit(f"js: unexpected [link] line in {provenance}: {body[:1]}")
    return body[0][len(prefix):].split()


def unpack_dsc(dsc_tgz: Path) -> Path:
    """ds_dsc-<version>.tgz into build/ds_dsc/, replacing what
    an earlier run left; its module, which DS_JS_DSC names. The tarball is
    ds_dsc/ holding the module and its .wasm (js_dsc_build.py's
    `package`), and anything else in it is refused."""
    _say(f"js wasm lane: the compiler, {dsc_tgz.name}")
    if DSC_DIR.exists():
        shutil.rmtree(DSC_DIR)
    DSC_DIR.parent.mkdir(parents=True, exist_ok=True)
    want = {"ds_dsc", "ds_dsc/ds_dsc.mjs", "ds_dsc/dsc_cli.wasm"}
    with tarfile.open(dsc_tgz) as t:
        names = {m.name.rstrip("/") for m in t.getmembers()}
        if names != want:
            raise SystemExit(f"js: {dsc_tgz} holds {sorted(names)}, not {sorted(want)}")
        t.extractall(DSC_DIR.parent, filter="data")
    module = DSC_DIR / "ds_dsc.mjs"
    for f in (module, DSC_DIR / "dsc_cli.wasm"):
        print(f"  {f.relative_to(ROOT)}  {f.stat().st_size} bytes", flush=True)
    return module


def wasm(inputs_tar: Path, libds_tgz: Path, junit: Path, dsc_tgz: Path) -> None:
    """STEP TWO, on ds-emsdk: the wasm32 row's shipped libds tarball, the SAME
    glue compiled by emcc against emnapi, and the SAME suite under
    DS_JS_TARGET=wasm, on emsdk's Node, compiling with the release's
    ds_dsc."""
    _say("js wasm lane, wasm half: unpack the native step's products")
    got = WORK / "native-inputs"
    if got.exists():
        shutil.rmtree(got)
    got.mkdir(parents=True)
    with tarfile.open(inputs_tar) as t:
        t.extractall(got, filter="data")
    fixtures = got / "fixtures"

    _say(f"js wasm lane: libds, the wasm32 row's {libds_tgz.name}")
    if not libds_tgz.is_file():
        raise SystemExit(f"js: {libds_tgz} is not there. It is the "
                         f"libds-wasm32-regex step's product, which this step reads.")
    lib = WORK / "libds-wasm"
    if lib.exists():
        shutil.rmtree(lib)
    lib.mkdir(parents=True)
    with tarfile.open(libds_tgz) as t:
        for m in t.getmembers():
            parts = Path(m.name).parts[1:]           # ds-libds-<ver>-<row>/
            if parts:
                m.name = str(Path(*parts))
                t.extract(m, lib, filter="data")

    _say("js wasm lane: the glue, by emcc against emnapi (the same ds.c)")
    emnapi = check.npm_package("emnapi", EMNAPI)
    runtime = check.npm_package("emnapi-runtime", EMNAPI)
    # An ES module (-sEXPORT_ES6), because @ds-lang/ds is one: a MODULARIZE'd CommonJS
    # glue inside a `"type": "module"` package is read as ESM and `require()`
    # refuses it (found by running). `import()` is also the browser's form.
    out = PKG / "build" / "ds_wasm.mjs"
    out.parent.mkdir(parents=True, exist_ok=True)
    obj = WORK / "ds_wasm.o"
    _run("emcc", "-c", "-O2", "-std=c11", "-Wall", "-Wextra",
         f"-I{emnapi}/include/node", f"-I{lib}/include", f"-I{BINDINGS}",
         # rfcs/rfcs.h: the tarball ships it as include/internal/rfcs/rfcs.h.
         f"-I{lib}/include/internal",
         PKG / "src" / "ds.c", "-o", obj)
    exported = ("['_malloc','_free','_napi_register_wasm_v1',"
                "'_node_api_module_get_api_version_v1']")
    _run("em++", "-O2", obj, lib / "lib" / "libds.a", lib / "lib" / "libprotobuf-c.a",
         *_link_line(lib / "PROVENANCE.txt"),
         f"-L{emnapi}/lib/wasm32-emscripten", "-lemnapi",
         f"--js-library={emnapi}/dist/library_napi.js",
         "-sWASM_BIGINT=1",                 # int64 across the boundary, exactly
         "-sMODULARIZE=1", "-sEXPORT_ES6=1", "-sEXPORT_NAME=createDsWasm",
         "-sALLOW_MEMORY_GROWTH=1",
         f"-sEXPORTED_FUNCTIONS={exported}",
         "-sEXPORTED_RUNTIME_METHODS=['emnapiInit']",
         "-o", out)

    module = unpack_dsc(dsc_tgz)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import _release_paths  # noqa: E402
    import js_dsc_build                        # scripts/release/js_dsc_build.py
    node = js_dsc_build.EMSDK_NODE
    # The protocols' schemas, as the native lane hands them: dsdb's
    # suite checks every message ds dap and ds lsp send on this target too.
    schemas = protocol_schemas()
    run_suite("wasm", fixtures, str(junit), node=str(node),
              extra_env={"DS_JS_WASM": str(out), "DS_JS_EMNAPI_RUNTIME": str(runtime),
                         "DS_JS_DSC": str(module), PROTOCOL_ENV: str(schemas)})


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] == "native-inputs":
        native_inputs(Path(argv[2]))
        return 0
    if len(argv) == 6 and argv[1] == "wasm":
        wasm(Path(argv[2]), Path(argv[3]), Path(argv[4]), Path(argv[5]))
        return 0
    print("usage: js_build.py native-inputs <out.tar> | "
          "wasm <native-inputs.tar> <libds-wasm32-regex.tar.gz> <junit.xml> "
          "<ds_dsc.tgz>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
