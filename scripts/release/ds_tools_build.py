#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""ds-tools-<version>.tgz, the DS tools package, built and installed as a user would,
and ds-lang-ds-<version>.tgz, the JavaScript binding's package, the same way.

    python3 scripts/release/ds_tools_build.py pack <version> <ds_dsc.tgz> <out dir>
    python3 scripts/release/ds_tools_build.py install <version> <ds-tools.tgz> <stamp>
    python3 scripts/release/ds_tools_build.py pack-binding <version> <ds_dsc.tgz> <out dir>
    python3 scripts/release/ds_tools_build.py install-binding <version> <ds-lang-ds.tgz> <stamp>

THE TWO npm PACKAGES: `@ds-lang/tools`, which is the
tools package, and `@ds-lang/ds`, the binding on its wasm build alone. Both
are what npm publishes, so both are packed by the release and installed by it
before anything is signed. `pack-binding` is `pack` with the packer's
`--binding`. `install-binding` installs the binding alone in a fresh prefix,
as `install` does the tools package, on both Nodes, and from a program that
imports it: `installed()` names the wasm target and its compiler and no
native one; `open()`, with no target named, as the bindings book calls it,
takes the installed one, compiles a rule with the bundled compiler, loads it,
and the rule fires for the reading it matches and not for the one it does not.

ONE PORTABLE PACKAGE: dsdb on wasm @ds-lang/ds, with the
wasm32 compiler and the standard library, running wherever Node runs. `ds`,
`ds lsp`, `ds dap`, `ds test` and `ds mcp` reach a user through it.

`pack` runs tooling's packer, `scripts/dsdb/pack.mjs`, on the release's
own products: the wasm lane's glue (`bindings/js/build/ds_wasm.mjs` and
its `.wasm`, which `js-wasm` makes) and `ds_dsc-<version>.tgz`.
The packer bundles `@emnapi/runtime`, which @ds-lang/ds requires under Node, and
`tslib`, which that requires; both are npm registry tarballs, fetched and held
to npm's own integrity here (`BUNDLES`), as the wasm lane's are. Every entry's
time is SOURCE_DATE_EPOCH, which the graph gives every step.

`install` is the clean install test: what someone does with the asset. A
fresh prefix, `npm install --offline` of the tarball and nothing else, no `dsc`
on PATH and no DS_MERCURY_DSC or DS_JS_* variable, on Node 24 and again on Node
20, the floor the packages declare. On each:

* `ds --version` names the release, libds under wasm @ds-lang/ds, and the
  ds_dsc compiler;
* `ds test` runs a two-case program and reports the one that passes and the
  one that fails, so a runner that ran nothing cannot pass;
* `ds lsp` answers `initialize` with its name and the release's version, and
  shuts down when asked.

The stamp is written only when all three hold on both.

Before either install, each tarball must carry its package's npm README,
`<package>/npm/README.md`, byte for byte as `package/README.md` (`README`),
and a package.json with the links and licence its page shows
(scripts/release/package_metadata.py): npm builds a package's page
from those files, and a version once published cannot be given them.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402
sys.path.insert(0, str(ROOT / "scripts" / "js"))
import js_build  # noqa: E402
import js_dsc_build  # noqa: E402
import check  # noqa: E402  scripts/js/check.py: the pinned npm fetch

WORK = ROOT / ".build" / "ds-tools"
GLUE = ROOT / "bindings" / "js" / "build" / "ds_wasm.mjs"
PACKER = ROOT / "scripts" / "dsdb" / "pack.mjs"

# The packer's --bundle tarballs: the public statement's (scripts/dsdb/check.py).
# `pack` keeps its own call to the packer, since it reads the release's own
# ds_dsc-<version>.tgz and the public one packages a directory.
BUNDLES = js_build.dsdb_check.BUNDLES

# A program with one case that passes and one that fails: `ds test` must run
# both and say so, and exit 1.
PROGRAM = """use default

schema TempReading scope logical:
    zone: String key
    celsius: Float mutable
schema HeaterOn scope logical:
    zone: String key

rule cold_detected:
    TempReading t where t.celsius < 5.0
->
    emit HeaterOn logical zone: "cellar"

test "cold path fires and emits":
    inputs:
        at 0_s:
            TempReading zone: "cellar" celsius: 2.0
    produces:
        activated cold_detected
        emitted HeaterOn zone: "cellar"

test "warm path does not fire":
    inputs:
        at 0_s:
            TempReading zone: "cellar" celsius: 20.0
    produces:
        activated cold_detected
"""

WANT_TEST = ('[PASS] cold.ds "cold path fires and emits"\n'
             '[FAIL] cold.ds "warm path does not fire"\n'
             "    activated cold_detected: want at least one, observed 0\n"
             "ds test: 1/2 cases passed\n")


def _node() -> Path:
    return js_dsc_build.node24(js_dsc_build.cache_root())


def _fresh(path: Path) -> Path:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    return path


def pack(version: str, compiler: Path, out: Path, *, binding: bool = False) -> Path:
    """The tools package, or with `binding` the binding's; its path."""
    node = _node()
    bundles = _fresh(WORK / ("bundles-binding" if binding else "bundles"))
    args = []
    for name, (url, integrity) in sorted(BUNDLES.items()):
        (bundles / name).write_bytes(check._fetch_pinned(name, url, integrity))
        args += ["--bundle", str(bundles / name)]
    for f in (GLUE, GLUE.with_suffix(".wasm"), compiler):
        if not f.is_file():
            raise SystemExit(f"ds_tools: {f} is not there; the graph makes it before this step")
    out.mkdir(parents=True, exist_ok=True)
    run = subprocess.run([str(node), str(PACKER), *(["--binding"] if binding else []),
                          "--version", version, "--glue", str(GLUE),
                          "--compiler", str(compiler), *args, "--out", str(out)],
                         capture_output=True, text=True)
    sys.stdout.write(run.stdout)
    sys.stderr.write(run.stderr)
    if run.returncode != 0:
        raise SystemExit(f"ds_tools: pack.mjs exited {run.returncode}")
    tgz = out / (f"ds-lang-ds-{version}.tgz" if binding else f"ds-tools-{version}.tgz")
    if not tgz.is_file():
        raise SystemExit(f"ds_tools: pack.mjs wrote no {tgz}")
    print(f"ds_tools: {tgz} ({tgz.stat().st_size} bytes)", flush=True)
    return tgz


def _clean_env(node: Path, bin_dir: Path, home: Path) -> dict[str, str]:
    """PATH with the install's .bin and the Node under test first, and no directory
    holding a dsc; nothing that names a DS binary or package elsewhere."""
    path = [str(bin_dir), str(node.parent)] + [
        d for d in os.environ.get("PATH", "").split(os.pathsep)
        if d and not (Path(d) / "dsc").exists()]
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("DS_MERCURY", "DS_JS", "DSDB_"))}
    env.update(PATH=os.pathsep.join(path), HOME=str(home),
               npm_config_cache=str(home / ".npm"), npm_config_update_notifier="false")
    return env


def _lsp_initialize(ds: Path, env: dict[str, str], cwd: Path) -> dict:
    """`ds lsp`'s answer to initialize, after shutdown and exit."""
    def frame(msg: dict) -> bytes:
        body = json.dumps(msg).encode()
        return f"Content-Length: {len(body)}\r\n\r\n".encode() + body

    stdin = b"".join(frame(m) for m in (
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"processId": None, "rootUri": None, "capabilities": {}}},
        {"jsonrpc": "2.0", "method": "initialized", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "shutdown"},
        {"jsonrpc": "2.0", "method": "exit"}))
    run = subprocess.run([str(ds), "lsp"], input=stdin, capture_output=True, env=env,
                         cwd=str(cwd), timeout=300)
    out, answers = run.stdout, {}
    while out:
        head, sep, rest = out.partition(b"\r\n\r\n")
        if not sep:
            break
        length = int(next(l.split(b":")[1] for l in head.split(b"\r\n")
                          if l.lower().startswith(b"content-length")))
        msg = json.loads(rest[:length])
        out = rest[length:]
        if "id" in msg:
            answers[msg["id"]] = msg
    if run.returncode != 0 or 1 not in answers or 2 not in answers:
        raise SystemExit(f"ds_tools: ds lsp exited {run.returncode} with answers to "
                         f"{sorted(answers)}: {run.stderr.decode(errors='replace')}")
    return answers[1]


# The Nodes the install is tested on: the one the release runs, and the floor
# tools/dsdb/package.json and bindings/js/package.json declare (`engines`,
# `>=20`), emsdk's, which this step's image carries. A floor nothing runs is a
# promise nobody has checked.
FLOOR = "20"


def _nodes() -> list[tuple[str, Path]]:
    return [("24", _node()), (FLOOR, Path(js_dsc_build.EMSDK_NODE))]


# Each package's README, as pack.mjs packs it: what npm shows as its page.
README = {"tools": ROOT / "tools" / "dsdb" / "npm" / "README.md",
          "binding": ROOT / "bindings" / "js" / "npm" / "README.md"}


def _owes_readme(tgz: Path, readme: Path) -> None:
    """`tgz` carries `readme` as package/README.md, byte for byte."""
    try:
        with tarfile.open(tgz, "r:gz") as t:
            f = t.extractfile("package/README.md")
            got = f.read() if f is not None else None
    except KeyError:
        got = None
    if got is None:
        raise SystemExit(f"ds_tools: {tgz.name} holds no package/README.md, so its npm page "
                         "would say it has no README")
    if got != readme.read_bytes():
        raise SystemExit(f"ds_tools: {tgz.name}'s package/README.md is not {readme}")
    print(f"ds_tools: {tgz.name} carries {readme.name} from {readme.parent}", flush=True)


def _owes_metadata(tgz: Path) -> None:
    """`tgz`'s package.json carries the links and licence its npm page shows
    (scripts/release/package_metadata.py)."""
    import package_metadata
    problems = package_metadata.npm_problems(tgz)
    for line in problems:
        print(f"ds_tools: {line}", file=sys.stderr, flush=True)
    if problems:
        raise SystemExit(f"ds_tools: {tgz.name} would publish without what its npm page shows")
    print(f"ds_tools: {tgz.name} carries its links, licence and description", flush=True)


def install(version: str, tgz: Path, stamp: Path) -> None:
    _owes_readme(tgz, README["tools"])
    _owes_metadata(tgz)
    nodes = _nodes()
    for major, node in nodes:
        got = subprocess.run([str(node), "--version"], capture_output=True, text=True)
        if got.returncode != 0 or not got.stdout.startswith(f"v{major}."):
            raise SystemExit(f"ds_tools: {node} is not Node {major}: {got.stdout!r}")
        print(f"ds_tools: === the install on Node {got.stdout.strip()} ===", flush=True)
        _install_on(version, tgz, node, WORK / "install" / f"node{major}")
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(f"{tgz.name}\n", encoding="utf-8")
    print(f"ds_tools: {tgz.name} installs and runs with Node alone, on Node "
          f"{' and '.join(m for m, _ in nodes)}", flush=True)


def _install_on(version: str, tgz: Path, node: Path, work: Path) -> None:
    npm = node.parent.parent / "lib" / "node_modules" / "npm" / "bin" / "npm-cli.js"
    if not npm.is_file():
        raise SystemExit(f"ds_tools: no npm beside {node} at {npm}")
    work = _fresh(work)
    prefix, home, cases = work / "prefix", _fresh(work / "home"), _fresh(work / "cases")
    env = _clean_env(node, prefix / "node_modules" / ".bin", home)
    run = subprocess.run([str(node), str(npm), "install", "--offline", "--no-audit", "--no-fund",
                          "--prefix", str(prefix), str(tgz.resolve())], env=env, cwd=str(work))
    if run.returncode != 0:
        raise SystemExit(f"ds_tools: npm install --offline of {tgz.name} exited {run.returncode}")
    ds = prefix / "node_modules" / ".bin" / "ds"
    if not ds.exists():
        raise SystemExit(f"ds_tools: the install put no `ds` at {ds}")
    # npm installs the tools package under its name, @ds-lang/tools.
    _owes_notices(prefix / "node_modules" / "@ds-lang" / "tools")
    if shutil.which("dsc", path=env["PATH"]) is not None:
        raise SystemExit("ds_tools: a dsc is on the install test's PATH")

    got = subprocess.run([str(ds), "--version"], capture_output=True, text=True, env=env,
                         cwd=str(cases))
    lines = got.stdout.splitlines()
    print(f"ds_tools: ds --version:\n{got.stdout}", flush=True)
    if (got.returncode != 0 or len(lines) != 3 or lines[0] != f"ds {version}"
            or not (lines[1].startswith("libds ") and lines[1].endswith("(@ds-lang/ds, wasm)"))
            or not (lines[2].startswith("dsc ") and lines[2].endswith("(ds_dsc)"))):
        raise SystemExit(f"ds_tools: ds --version is not ds {version} on wasm libds and "
                         f"ds_dsc: {got.stdout!r} {got.stderr!r}")

    (cases / "cold.ds").write_text(PROGRAM, encoding="utf-8")
    got = subprocess.run([str(ds), "test", "cold.ds"], capture_output=True, text=True,
                         env=env, cwd=str(cases))
    print(f"ds_tools: ds test cold.ds -> {got.returncode}\n{got.stdout}{got.stderr}", flush=True)
    if got.returncode != 1 or got.stdout != WANT_TEST:
        raise SystemExit("ds_tools: ds test did not run both cases and report one pass and one fail")

    answer = _lsp_initialize(ds, env, cases)
    info = answer.get("result", {}).get("serverInfo", {})
    print(f"ds_tools: ds lsp initialize -> serverInfo {info}", flush=True)
    if info != {"name": "ds lsp", "version": version}:
        raise SystemExit(f"ds_tools: ds lsp answered initialize with {answer}")


def _owes_notices(package: Path) -> None:
    """An installed package gives notice for libds's RE2 and Abseil, the
    compiler's three Mercury components, and the wasm tools' two."""
    import notices_check
    notices = package / notices_check.NOTICES
    have = notices_check.sections(notices.read_text(encoding="utf-8")) if notices.is_file() else set()
    owed = {*notices_check.MARKERS, *notices_check.DSC_COMPONENTS,
            *notices_check.WASM_TOOLS_COMPONENTS}
    if not owed <= have:
        raise SystemExit(f"ds_tools: {notices} does not give notice for {sorted(owed - have)}")


# The binding's install test: a rule that fires for one of two readings, so a
# load that ran nothing, or a rule that fired for both, cannot pass.
BINDING_SOURCE = """use default

schema TempReading scope logical:
    zone: String key
    celsius: Float mutable
schema HeaterOn scope logical:
    zone: String key

rule cold_detected:
    TempReading t where t.celsius < 5.0
->
    emit HeaterOn logical zone: t.zone
"""

BINDING_PROGRAM = """import { installed, open } from "@ds-lang/ds";
const have = installed();
if (have.native !== null || have.wasm === null || have.wasmCompiler === null)
    throw new Error(`installed() is ${JSON.stringify(have)}: the wasm target and its compiler, and no native one`);
const ds = await open();
const e = new ds.Engine();
e.clock.mode = "mock";
e.clock.set(0n);
e.loadDsc(await ds.compile(%s, { file: "cold.ds" }));
e.assert("TempReading", { zone: "cellar", celsius: 2.0 });
e.assert("TempReading", { zone: "attic", celsius: 20.0 });
e.pump();
console.log(JSON.stringify(e.facts({ schema: "HeaterOn" }).map((f) => f.read().slots)));
""" % json.dumps(BINDING_SOURCE)

WANT_BINDING = '[{"zone":"cellar"}]\n'


def install_binding(version: str, tgz: Path, stamp: Path) -> None:
    _owes_readme(tgz, README["binding"])
    _owes_metadata(tgz)
    nodes = _nodes()
    for major, node in nodes:
        got = subprocess.run([str(node), "--version"], capture_output=True, text=True)
        if got.returncode != 0 or not got.stdout.startswith(f"v{major}."):
            raise SystemExit(f"ds_tools: {node} is not Node {major}: {got.stdout!r}")
        print(f"ds_tools: === @ds-lang/ds alone, on Node {got.stdout.strip()} ===", flush=True)
        _install_binding_on(version, tgz, node, WORK / "install-binding" / f"node{major}")
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(f"{tgz.name}\n", encoding="utf-8")
    print(f"ds_tools: {tgz.name} installs alone and runs a rule on wasm, on Node "
          f"{' and '.join(m for m, _ in nodes)}", flush=True)


def _install_binding_on(version: str, tgz: Path, node: Path, work: Path) -> None:
    npm = node.parent.parent / "lib" / "node_modules" / "npm" / "bin" / "npm-cli.js"
    if not npm.is_file():
        raise SystemExit(f"ds_tools: no npm beside {node} at {npm}")
    work = _fresh(work)
    prefix, home = work / "prefix", _fresh(work / "home")
    env = _clean_env(node, prefix / "node_modules" / ".bin", home)
    run = subprocess.run([str(node), str(npm), "install", "--offline", "--no-audit", "--no-fund",
                          "--prefix", str(prefix), str(tgz.resolve())], env=env, cwd=str(work))
    if run.returncode != 0:
        raise SystemExit(f"ds_tools: npm install --offline of {tgz.name} exited {run.returncode}")
    package = prefix / "node_modules" / "@ds-lang" / "ds"
    got = json.loads((package / "package.json").read_text(encoding="utf-8"))
    if got.get("version") != version or "private" in got:
        raise SystemExit(f"ds_tools: the installed @ds-lang/ds is {got.get('version')!r}, "
                         f"private={got.get('private')!r}; want {version}, publishable")
    _owes_notices(package)
    # In the prefix, so `@ds-lang/ds` resolves to what npm installed and nothing else.
    program = prefix / "smoke.mjs"
    program.write_text(BINDING_PROGRAM, encoding="utf-8")
    got = subprocess.run([str(node), str(program)], capture_output=True, text=True, env=env,
                         cwd=str(prefix))
    print(f"ds_tools: smoke.mjs -> {got.returncode}\n{got.stdout}{got.stderr}", flush=True)
    if got.returncode != 0 or got.stdout != WANT_BINDING:
        raise SystemExit("ds_tools: @ds-lang/ds did not compile and fire the rule for the one "
                         f"reading it matches: {got.stdout!r}")


def main(argv: list[str]) -> int:
    if len(argv) == 5 and argv[1] in ("pack", "pack-binding"):
        pack(argv[2], Path(argv[3]), Path(argv[4]), binding=argv[1] == "pack-binding")
        return 0
    if len(argv) == 5 and argv[1] == "install":
        install(argv[2], Path(argv[3]), Path(argv[4]))
        return 0
    if len(argv) == 5 and argv[1] == "install-binding":
        install_binding(argv[2], Path(argv[3]), Path(argv[4]))
        return 0
    print("usage: ds_tools_build.py pack|pack-binding <version> <ds_dsc.tgz> <out dir> | "
          "install|install-binding <version> <tgz> <stamp>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
