# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Package ds_dsc, the Mercury `dsc` for wasm32, and gate it.

`dsc.wasm` is wasm32, Mercury grade `hlc` (no collector), and must be
byte-identical to the native `dsc` over the corpora:

- the module is built for web, worker and Node (`-sENVIRONMENT=web,worker,node`),
  as an ES module factory (`createDsc`), not a Node program with NODEFS;
- it is run through @ds-lang/ds's own wasm runner (bindings/js/lib/
  dsc-wasm.js): the source on stdin, the `.dsc` on stdout, one instance per
  compile. The gate therefore tests the path a caller takes, not a CLI;
- it is held to the native `dsc` over TWO corpora: the lowering corpus, and
  the compiler conformance corpus posed as command lines. A 64-bit host
  cannot see a defect that only a 32-bit `int` has, and the second corpus is
  the check that would;
- and over one program of SCALE_BYTES or more, which neither corpus comes
  near: the wasm32 grade has no collector, so a compile holds all it allocates
  in one heap. The scale program is past the runtime's own heap, so it must
  fail with "heap overflow" at that heap and compile at the one the runner
  sizes for it. One of OVERFLOW_BYTES, past the runtime's own heap, must fail
  with "heap overflow".

THE wasm32 COMPILER IS mercury.build's: its
`mercury-wasm32-*` steps compile the foreign units and link `dsc_cli` on
ds-emsdk, with the cross Mercury, RE2 and Abseil that image carries, and
mercury.mk builds the same from the source bundle. This script builds none of
it for wasm32: it packages what the graph linked and gates it.

WASM64 STAYS BUILDABLE AND IS NEVER BUILT. `wasm --target wasm64` is the one
memory64 build: `-sMEMORY64=1` on every compile and link, and Node 24, which
Emscripten's memory64 output needs. ds-emsdk carries no wasm64 toolchain, so
this path cross-builds its Mercury, Abseil and RE2 itself, cached under
/ds-cache, with ds-emsdk's own Mercury patches
(scripts/vendor/mercury-wasm32.py). No release.build step or gate builds it,
so nothing verifies it. Its foreign units are `cc` compiles with
`-sMEMORY64=1` on each line.

Placed steps (runtime/docker/release.build, section js). The native
reference needs this branch's native `dsc`, which links a native RE2 that only
ds-build has, so it is a step of its own:

    native-inputs OUT.tar             (ds-build)  the reference
    wasm VERSION INPUTS.tar JUNIT DIST.tgz DSC_CLI
                                      (ds-emsdk)  package, gate

and, by hand, the wasm64 build:

    cc <emcc argv>                    (ds-emsdk)  one foreign unit
    wasm --target wasm64 VERSION INPUTS.tar JUNIT DIST.tgz MODULES INCLUDE
         FOREIGN <mmc flags>          (ds-emsdk)  link, package, gate
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / ".build" / "ds_dsc"
CORPUS = "runtime/mercury/test/fixtures"
# The compiler conformance corpus, and the dialects its harness registers.
COMPILER = "specs/conformance/compiler"
DIALECTS = "specs/conformance/harness/dialects"

# The targets, by the flag each adds to every compile and link. wasm32 is
# emcc's default; wasm64 is buildable and never built (the module docstring).
TARGETS = {"wasm32": [], "wasm64": ["-sMEMORY64=1"]}
DEFAULT_TARGET = "wasm32"

# emsdk's own Node, which the wasm32 module runs under: @ds-lang/ds's floor
# (bindings/js/JS_STYLE.md JS.1), and the wasm release rows' smoke Node.
EMSDK_NODE = "/emsdk/node/20.18.0_64bit/bin/node"

# Mercury's source distribution is scripts/js/fetch.lock's [mercury]: the
# version runtime/docker/ds-base.Dockerfile installs natively, since the cross
# build must be the SAME Mercury.
GRADE = "hlc"

# `hlc`'s fixed heap is checked, so a compile past it fails with "heap
# overflow" rather than writing past it (ds-emsdk.Dockerfile says why).
# The wasm64 cross Mercury's runtime and library are built with it here; its
# `dsc_cli` takes it from the caller's mmc flags, as mercury.build's wasm32
# link states them.
HEAP_CHECK = "-DMR_CHECK_FOR_OVERFLOW"

# --target wasm64 only: Emscripten's MEMORY64 output refuses to start on
# Node < 23, and emsdk ships 20. Node 24 is scripts/js/fetch.lock's [node],
# verified as ds-check verifies its Node.

# README.cross's configure answers, for wasm32- and wasm64-unknown-emscripten
# alike: emcc is clang; the LLDS-only answers are "no".
EMSCRIPTEN_CV = {
    "mercury_cv_cc_type": "clang",
    "mercury_cv_siginfo_t": "no",
    "mercury_cv_pc_access": "no",
    "mercury_cv_is_bigender": "no",
    "mercury_cv_is_littleender": "yes",
    "mercury_cv_normal_system_retval": "yes",
    "mercury_cv_can_do_pending_io": "no",
    "mercury_cv_gcc_labels": "no",
    "mercury_cv_asm_labels": "no",
    "mercury_cv_gcc_model_fast": "no",
    "mercury_cv_gcc_model_reg": "no",
    "mercury_cv_cannot_use_structure_assignment": "no",
}

# The wasm64 module's link, as mercury.build's `mercury-wasm32-dsc_cli` states
# wasm32's: -lc++ -lc++abi, since ds_re2.o and RE2 are C++ and mmc links with
# $CC. The stack is raised because the hlc grade recurses on the C stack.
# EXIT_RUNTIME flushes Mercury's stdout at exit. --profiling-funcs keeps names
# in wasm stack traces. FS and callMain are what the runner drives, and ENV is
# where it sets MERCURY_OPTIONS, the heap a run is given.
LDFLAGS = " ".join([
    "-lc++", "-lc++abi", "-sALLOW_MEMORY_GROWTH=1", "-sMAXIMUM_MEMORY=4GB",
    "-sSTACK_SIZE=67108864", "-sINITIAL_MEMORY=134217728", "-sEXIT_RUNTIME=1",
    "-sMODULARIZE=1", "-sEXPORT_ES6=1", "-sEXPORT_NAME=createDsc", "-sINVOKE_RUN=0",
    "-sENVIRONMENT=web,worker,node", "-sEXPORTED_RUNTIME_METHODS=callMain,FS,ENV",
    "--profiling-funcs",
])


def mercury_patches():
    """scripts/vendor/mercury-wasm32.py, ds-emsdk's patches to Mercury's
    source: the Boehm rule made a no-op and the four boxing guards that admit
    clang. The ONE statement of them; wasm64 boxes neither type, so there the
    guards are inert, and each must still match once. Loaded by path, as the
    file's name is not a module name, and only by wasm64's cross build, so
    wasm32's step reads nothing of it."""
    import importlib.util
    path = ROOT / "scripts" / "vendor" / "mercury-wasm32.py"
    spec = importlib.util.spec_from_file_location("mercury_wasm32", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def say(msg: str) -> None:
    print(f"=== {msg} ===", flush=True)


def run(argv, **kw) -> None:
    print("+ " + " ".join(str(a) for a in argv), flush=True)
    subprocess.run([str(a) for a in argv], check=True, **kw)


def logged(argv, log: Path, **kw) -> None:
    """A long command's output to a file, shown only if it fails."""
    print("+ " + " ".join(str(a) for a in argv) + f"   > {log.name}", flush=True)
    with open(log, "w") as fh:
        p = subprocess.run([str(a) for a in argv], stdout=fh, stderr=subprocess.STDOUT, **kw)
    if p.returncode != 0:
        print(log.read_text()[-8000:])
        raise SystemExit(f"ds_dsc: FAILED (exit {p.returncode}): {log}")


def cache_root() -> Path:
    """/ds-cache when the step has it (release.build's rows mount it), else WORK."""
    base = Path("/ds-cache")
    root = base / "ds_dsc" if base.is_dir() else WORK / "cache"
    root.mkdir(parents=True, exist_ok=True)
    return root


def fetch(url: str, sha256: str, dest: Path) -> Path:
    if dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() == sha256:
        return dest
    with urllib.request.urlopen(url, timeout=300) as r:
        blob = r.read()
    got = hashlib.sha256(blob).hexdigest()
    if got != sha256:
        raise SystemExit(f"ds_dsc: {url}: sha256 {got} is not the pin {sha256}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(blob)
    return dest


def corpus() -> list[Path]:
    srcs = sorted((ROOT / CORPUS).glob("*.ds"))
    if not srcs:
        raise SystemExit(f"ds_dsc: no .ds under {CORPUS}; a vacuous corpus proves nothing")
    return srcs


def argv_for(src: Path) -> list[str]:
    """The runner's argv for a corpus source, relative to ROOT: stdin in,
    stdout out, labelled with its path, its sibling contract passed.

    NO `-L stdlib` ([RCLI.1.11]): each compiler finds the standard
    library beside itself, the native one at `../share/ds/stdlib` where the
    build lays it out, the wasm one where @ds-lang/ds's runner writes the
    package's `library`. A second copy by `-L` would be [LIMP.3.1.3]'s
    ambiguity. `native_inputs` writes this argv into the reference, and
    scripts/release/js_dsc_gate.mjs runs the wasm compiler with it, handing it the
    files the argv names."""
    rel = str(src.relative_to(ROOT))
    argv = ["compile", "-", "-o", "-", "--filename", rel]
    dsrt = src.with_suffix(".dsrt")
    if dsrt.is_file():
        argv += ["--dsrt", str(dsrt.relative_to(ROOT))]
    return argv


# ── step one, ds-build: the reference ────────────────────────────────────────

def _corpus_rules():
    """scripts/release/compile_corpus.py, whose `as_program` and
    `expected_refusal` are the corpus's rules: what text a source compiles as,
    and which sources must be refused. Imported here, in the reference step
    alone, so the wasm step reads the reference rather than the rules."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import compile_corpus
    return compile_corpus


def native_inputs(out_tar: Path) -> None:
    """The reference: the corpus through this branch's native dsc, a graph
    product named by DS_MERCURY_DSC. release.build names its static
    `mercury-release-amd64-dsc`, the compiler the amd64 row ships, so
    the wasm `dsc` is held to the native one a user downloads, and this step
    builds no compiler.

    EVERY SOURCE IS COMPILED AS THE CORPUS COMPILES IT. A source with no
    `use` line is a library, which `dsc` refuses ([LDIA.2.10.8]), and
    compile_corpus.py gives it `use default` first; otherwise both compilers
    would refuse it alike and its lowering would never be compared. So the
    text each source is handed is `as_program`'s, and this step writes the
    argv and that text into the reference: the gate hands the wasm runner
    exactly what the native `dsc` was handed.

    A SOURCE THE CORPUS SAYS MUST COMPILE AND DOES NOT FAILS THE STEP. Which
    those are is `expected_refusal`'s, the rule compile_corpus.py checks with,
    so the floor is derived from the corpus and never written down."""
    rules = _corpus_rules()
    dsc = Path(os.environ.get("DS_MERCURY_DSC", ""))
    if not dsc.is_file():
        raise SystemExit(f"ds_dsc: DS_MERCURY_DSC={str(dsc)!r} names no dsc; "
                         "release.build builds it, and the step reads it")
    say(f"the reference: every {CORPUS}/*.ds through the native dsc ({dsc}), as the runner will")
    ref = WORK / "ref"
    if ref.exists():
        shutil.rmtree(ref)
    ref.mkdir(parents=True)
    rcs, argvs, must, refused = {}, {}, 0, []
    for src in corpus():
        text = src.read_text(encoding="utf-8")
        stdin = rules.as_program(text).encode("utf-8")
        argvs[src.name] = argv_for(src)
        (ref / (src.stem + ".stdin")).write_bytes(stdin)
        p = subprocess.run([str(dsc.resolve()), *argvs[src.name]], cwd=ROOT, input=stdin,
                           capture_output=True, timeout=300)
        rcs[src.name] = p.returncode
        if p.returncode == 0:
            (ref / (src.stem + ".dsc")).write_bytes(p.stdout)
        else:
            (ref / (src.stem + ".stderr")).write_bytes(p.stderr)
        if rules.expected_refusal(src.name, text) is None:
            must += 1
            if p.returncode != 0:
                refused.append(src.name)
    (ref / "rc.json").write_text(json.dumps(rcs, indent=1, sort_keys=True))
    # `program`: the native binary's own path, which the gate runs the wasm
    # compiler as. Each finds its library at `<that directory>/../share/ds/
    # stdlib` ([RCLI.1.11]) and names a library file by that path in a
    # diagnostic, so the two print the same bytes.
    (ref / "inputs.json").write_text(json.dumps({"argv": argvs, "must_compile": must,
                                                 "program": str(dsc.resolve())},
                                                indent=1, sort_keys=True))
    ok = sum(1 for v in rcs.values() if v == 0)
    print(f"  {len(rcs)} sources: {ok} compiled, {len(rcs) - ok} refused; "
          f"the corpus says {must} must compile", flush=True)
    if refused:
        for name in refused:
            print(f"  REFUSED  {name}:\n{(ref / (Path(name).stem + '.stderr')).read_text()}",
                  flush=True)
        raise SystemExit(f"ds_dsc: {len(refused)} source(s) the corpus says must compile "
                         f"were refused by the native dsc: {' '.join(refused)}")
    compiler_reference(dsc)
    scale_reference(dsc)
    out_tar.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(out_tar, "w") as t:
        t.add(ref, arcname="ref")
        t.add(WORK / "ref-compiler", arcname="ref-compiler")
        t.add(SCALE, arcname="ref-scale")
    print(f"ds_dsc: {out_tar} ({out_tar.stat().st_size} bytes)", flush=True)


# The compiler conformance corpus as a command line.
#
# test_conformance.m compiles a compiler fixture in-process: every harness
# dialect registered, as though it began `use default` unless it says
# `compile_as_written` ([LDIA.2.10.1]), its `libraries` in memory, the standard
# library if it says `stdlib`, and nothing beside it for a `.dsrt` lookup to
# find. Here the same compile is posed to `dsc`: `-d` for each harness dialect,
# `use default` first by `as_program`'s rule, the libraries written under the
# directories `-L` names, and the standard library the one each compiler has
# beside it ([RCLI.1.11]). A `dsc_equivalent` fixture's second source
# is compiled too, as `<id>@equivalent`. Both compilers are handed the same argv
# and the same bytes, so whether this pose is exactly the harness's decides
# nothing the comparison claims: it compares the wasm32 `dsc` with the native
# one, exit status, codes, stderr and artefact. test_conformance.m judges the
# fixtures themselves.

LIBS = WORK / "ref-compiler" / "lib"


def compiler_reference(dsc: Path) -> None:
    """The second corpus's reference: every compiler fixture through the
    native `dsc`, its argv, stdin, exit status, stdout and stderr written
    under ref-compiler/. Refuses a pose under which the native `dsc` compiled
    nothing, since a comparison of refusals proves nothing."""
    rules = _corpus_rules()
    ref = WORK / "ref-compiler"
    if ref.exists():
        shutil.rmtree(ref)
    ref.mkdir(parents=True)
    fixtures = sorted((ROOT / COMPILER).glob("*.json"))
    dialects = sorted((ROOT / DIALECTS).glob("*.yaml"))
    if not fixtures or not dialects:
        raise SystemExit(f"ds_dsc: {COMPILER} or {DIALECTS} is empty; a vacuous corpus proves nothing")
    say(f"the reference, part two: every {COMPILER}/*.json through the native dsc")
    rcs, argvs, skipped = {}, {}, []
    for path in fixtures:
        fx = json.loads(path.read_text(encoding="utf-8"))
        fid = fx.get("id", path.stem)
        src = fx.get("rules_ds")
        if not isinstance(src, str):
            skipped.append(fid)
            continue
        expect = fx.get("expect") if isinstance(fx.get("expect"), dict) else {}
        argv = ["compile", "-", "-o", "-", "--filename", f"{fid}.ds"]
        for d in dialects:
            argv += ["-d", str(d.relative_to(ROOT))]
        libs = fx.get("libraries")
        if isinstance(libs, dict) and libs:
            # [RCTS.1.2.35]: a name mapped to an array has its n-th source in
            # the n-th directory of the search path.
            depth = max(len(t) if isinstance(t, list) else 1 for t in libs.values())
            dirs = [LIBS / (fid if n == 1 else f"{fid}@{n}") for n in range(1, depth + 1)]
            for name, texts in libs.items():
                for lib, text in zip(dirs, texts if isinstance(texts, list) else [texts]):
                    f = lib / (name.replace(".", "/") + ".ds")
                    f.parent.mkdir(parents=True, exist_ok=True)
                    f.write_text(text, encoding="utf-8")
            for lib in dirs:
                argv += ["-L", str(lib.relative_to(ROOT))]
        # No `-L stdlib` for a fixture's `stdlib` key: both compilers have the
        # library beside them on every compile ([RCLI.1.11]).
        sources = [(fid, src)]
        if isinstance(expect.get("equivalent_ds"), str):
            sources.append((f"{fid}@equivalent", expect["equivalent_ds"]))
        for name, text in sources:
            stdin = (text if fx.get("compile_as_written") is True else rules.as_program(text)).encode("utf-8")
            (ref / f"{name}.stdin").write_bytes(stdin)
            p = subprocess.run([str(dsc.resolve()), *argv], cwd=ROOT, input=stdin,
                               capture_output=True, timeout=300)
            rcs[name], argvs[name] = p.returncode, argv
            (ref / f"{name}.stdout").write_bytes(p.stdout)
            (ref / f"{name}.stderr").write_bytes(p.stderr)
    (ref / "rc.json").write_text(json.dumps(rcs, indent=1, sort_keys=True))
    (ref / "inputs.json").write_text(json.dumps({"argv": argvs, "program": str(dsc.resolve())},
                                                indent=1, sort_keys=True))
    by_rc = {}
    for v in rcs.values():
        by_rc[v] = by_rc.get(v, 0) + 1
    print(f"  {len(fixtures)} fixtures, {len(rcs)} compiles, exit statuses {by_rc}; "
          f"{len(skipped)} with no rules_ds", flush=True)
    if by_rc.get(0, 0) == 0:
        raise SystemExit("ds_dsc: the native dsc compiled none of the compiler corpus; "
                         "the pose is wrong, and a comparison of refusals proves nothing")


# A program of a size the wasm32 `dsc` must compile. Grade `hlc` has no
# collector: every allocation comes from one heap zone, the runtime's own 32 MB
# on wasm32 unless the runner gives a run more, and nothing is freed. The
# redzone's mprotect is a no-op on wasm, so without the heap check a compile
# past the zone would overwrite memory silently. Both corpora are small
# programs and cannot reach it. This one is large, past the runtime's own heap,
# so the gate holds it to failing there and compiling at the heap the runner
# sizes for it: in a demanding shape, logical schemas with a docstring and
# rules joining two of them, in a library the program imports.

SCALE = WORK / "ref-scale"
SCALE_BYTES = 400_000

_SCALE_DOC = ("A relation projected from the validated layer, keyed as the table is. "
              "Every slot is non-nullable: a fact nobody observed has no row, and a "
              "rule about it cannot fire.")


def scale_library(n: int) -> str:
    """The library `big`: `n` pairs of logical schemas S<i> and D<i>, and `n`
    rules, rule i joining S<i> to S<(i+1) mod n> and emitting D<i>."""
    out = []
    for i in range(n):
        out.append(f"schema S{i} scope logical:\n"
                   f"    \"\"\"{_SCALE_DOC}\"\"\"\n"
                   f"    board_uid: String key\n"
                   f"    observation_id: String key\n"
                   f"    field_name: String mutable\n"
                   f"    value_raw: String mutable\n"
                   f"    total: Int mutable\n"
                   f"    readable: Bool mutable\n")
        out.append(f"schema D{i} scope logical:\n"
                   f"    board_uid: String key\n"
                   f"    value_raw: String mutable\n"
                   f"    field_name: String mutable\n")
    for i in range(n):
        j = (i + 1) % n
        out.append(f"rule r{i}:\n"
                   f"    S{i} a where a.readable and a.total > 2\n"
                   f"    S{j} b where b.board_uid == a.board_uid\n"
                   f"->\n"
                   f"    emit D{i} logical\n"
                   f"        board_uid: a.board_uid\n"
                   f"        value_raw: b.value_raw\n"
                   f"        field_name: a.field_name\n")
    return "\n".join(out)


def scale_reference(dsc: Path) -> None:
    """The third reference: the smallest `scale_library` of at least
    SCALE_BYTES, as `big.ds`, and a `main.ds` that imports it, compiled by the
    native `dsc` from files under ref-scale/, `-L` naming the library's
    directory. Refuses a native refusal: the case compares two artefacts or
    nothing."""
    n = 1
    while len(scale_library(n).encode("utf-8")) < SCALE_BYTES:
        n += 1
    text = scale_library(n)
    if SCALE.exists():
        shutil.rmtree(SCALE)
    SCALE.mkdir(parents=True)
    (SCALE / "big.ds").write_text(text, encoding="utf-8")
    (SCALE / "main.ds").write_text("use default\n\nimport big\n", encoding="utf-8")
    rel = str(SCALE.relative_to(ROOT))
    argv = ["compile", f"{rel}/main.ds", "-o", "-", "-L", rel]
    size = len(text.encode("utf-8"))
    say(f"the reference, part three: a {size}-byte library through the native dsc")
    p = subprocess.run([str(dsc.resolve()), *argv], cwd=ROOT, capture_output=True, timeout=300)
    if p.returncode != 0 or not p.stdout:
        raise SystemExit(f"ds_dsc: the native dsc did not compile the scale program "
                         f"(exit {p.returncode}):\n{p.stderr.decode('utf-8', 'replace')}")
    (SCALE / "native.dsc").write_bytes(p.stdout)
    (SCALE / "inputs.json").write_text(json.dumps({
        "argv": argv, "files": ["big.ds", "main.ds"], "n": n, "source_bytes": size,
        "program": str(dsc.resolve())}, indent=1, sort_keys=True))
    print(f"  n={n}: {size} source bytes, {len(p.stdout)} .dsc bytes", flush=True)


# The negative fixture of the heap check: a program far past what the
# wasm32 `dsc`'s own heap holds, which the gate runs at that heap and which
# must END THE COMPILE WITH "heap overflow" -- a non-zero exit, that message,
# and no artefact. Without
# `MR_CHECK_FOR_OVERFLOW` in the cross Mercury and in `dsc_cli`'s own C, it
# writes past the heap instead and traps, hangs or answers. At least
# OVERFLOW_BYTES of source, some six times the limit when this was written;
# if the compiler ever fits it, the case fails and says to raise the number.
# Written in the wasm step, since nothing is compared with the native `dsc`.

OVERFLOW = WORK / "overflow"
OVERFLOW_BYTES = 2_000_000


def overflow_program(program: str) -> Path:
    """`scale_library` doubled until it holds at least OVERFLOW_BYTES, as
    `big.ds`, and the `main.ds` that imports it, under overflow/, with the
    argv the gate runs and `program`, the native binary's path, which the
    wasm compiler runs as (`native_inputs`)."""
    n = 1
    while len(scale_library(n).encode("utf-8")) < OVERFLOW_BYTES:
        n *= 2
    text = scale_library(n)
    if OVERFLOW.exists():
        shutil.rmtree(OVERFLOW)
    OVERFLOW.mkdir(parents=True)
    (OVERFLOW / "big.ds").write_text(text, encoding="utf-8")
    (OVERFLOW / "main.ds").write_text("use default\n\nimport big\n", encoding="utf-8")
    rel = str(OVERFLOW.relative_to(ROOT))
    (OVERFLOW / "inputs.json").write_text(json.dumps({
        "argv": ["compile", f"{rel}/main.ds", "-o", "-", "-L", rel],
        "files": ["big.ds", "main.ds"], "n": n,
        "source_bytes": len(text.encode("utf-8")), "program": program},
        indent=1, sort_keys=True))
    return OVERFLOW


# ── step two, ds-emsdk: build, package, gate ─────────────────────────────────

def emsdk_version() -> str:
    p = subprocess.run(["emcc", "--version"], capture_output=True, text=True, check=True)
    return p.stdout.splitlines()[0]


def node24(cache: Path) -> Path:
    """Node 24, verified: SHASUMS256.txt's signature against the committed
    keyring (the nine keys ds-check pins), then the tarball against the signed
    digest and the digest pinned in fetch.lock. Cached once verified."""
    pins = js_check().fetch_pins("node")
    ver = pins.version
    address, digest = pins.files["linux-x64"]
    base, tarball = address.rsplit("/", 1)
    home = cache / f"node-{ver}"
    node = home / "bin" / "node"
    stamp = home / ".verified"
    if stamp.exists() and stamp.read_text() == f"{ver} {digest}\n":
        return node
    work = WORK / "node24"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    gnupg = work / "gnupg"
    gnupg.mkdir(mode=0o700)
    genv = dict(os.environ, GNUPGHOME=str(gnupg))
    run(["gpg", "--batch", "--quiet", "--import", ROOT / "runtime/docker/node-release-keys.asc"], env=genv)
    listing = subprocess.run(["gpg", "--batch", "--with-colons", "--list-keys"], env=genv,
                             capture_output=True, text=True, check=True).stdout
    have = {ln.split(":")[9] for ln in listing.splitlines() if ln.startswith("fpr:")}
    text = (ROOT / "runtime/docker/ds-check.Dockerfile").read_text()
    start = text.index('ARG NODE_RELEASE_KEYS="')
    block = text[start:text.index('"', text.index('"', start) + 1)]
    pins = [w for w in block.replace("\\", " ").split() if len(w) == 40]
    if len(pins) != 9 or [k for k in pins if k not in have]:
        raise SystemExit("ds_dsc: node-release-keys.asc does not hold ds-check's nine pinned keys")
    for name in ("SHASUMS256.txt", "SHASUMS256.txt.sig"):
        with urllib.request.urlopen(f"{base}/{name}", timeout=120) as r:
            (work / name).write_bytes(r.read())
    run(["gpg", "--batch", "--verify", work / "SHASUMS256.txt.sig", work / "SHASUMS256.txt"], env=genv)
    signed = [ln.split()[0] for ln in (work / "SHASUMS256.txt").read_text().splitlines()
              if ln.endswith(f"  {tarball}")]
    if signed != [digest]:
        raise SystemExit(f"ds_dsc: {tarball}: signed digest {signed} is not the pin {digest}")
    blob = fetch(f"{base}/{tarball}", digest, work / tarball)
    if home.exists():
        shutil.rmtree(home)
    home.mkdir(parents=True)
    run(["tar", "-xJf", blob, "-C", home, "--strip-components=1"])
    run([node, "--version"])
    (home / ".verified").write_text(f"{ver} {digest}\n")
    return node


def emcc64(dirpath: Path) -> Path:
    """`emcc -sMEMORY64=1` as one executable, for --target wasm64: Mercury's
    configure records the C compiler as a path for every compile AND link
    (probe's emcc64)."""
    dirpath.mkdir(parents=True, exist_ok=True)
    f = dirpath / "emcc64"
    f.write_text('#!/usr/bin/env python3\nimport os, sys\nos.execvp("emcc", ["emcc", "-sMEMORY64=1", *sys.argv[1:]])\n')
    f.chmod(0o755)
    return f


def mercury_cross(cache: Path, target: str) -> Path:
    """Mercury's runtime and library cross-built for `target`, grade hlc, into
    a prefix that borrows the native executables (README.cross). wasm64's
    alone: wasm32's is ds-emsdk's /opt/mercury-wasm32. Cached by Mercury's
    pin, the grade, emsdk, the target and this recipe, patches included."""
    if target == "wasm32":
        raise SystemExit("ds_dsc: wasm32's cross Mercury is ds-emsdk's "
                         "(/opt/mercury-wasm32), not built here")
    patches = mercury_patches()
    cc = str(emcc64(WORK / "tools"))
    configure = ["sh", "configure", "--build=x86_64-pc-linux-gnu", f"--host={target}-unknown-emscripten",
                 f"--with-cc={cc}", f"--enable-libgrades={GRADE}", f"--with-default-grade={GRADE}",
                 "--disable-gc-mmap", "--disable-gc-munmap"]
    pins = js_check().fetch_pins("mercury")
    address, sha256 = pins.files["srcdist"]
    key = hashlib.sha256(json.dumps([pins.version, sha256, GRADE, emsdk_version(), target,
                                     configure[1:], EMSCRIPTEN_CV, patches.BOEHM_NOOP,
                                     patches.GUARDS, HEAP_CHECK]).encode()).hexdigest()[:16]
    prefix = cache / f"mercury-{pins.version}-{target}-{GRADE}-{key}"
    if (prefix / ".ok").exists():
        print(f"  cached  {prefix.name}", flush=True)
        return prefix
    say(f"cross-build Mercury {pins.version} for {target}, grade {GRADE} (once per key)")
    tgz = fetch(address, sha256, cache / address.rsplit("/", 1)[1])
    src = WORK / "mercury-src"
    if src.exists():
        shutil.rmtree(src)
    src.mkdir(parents=True)
    run(["tar", "-xzf", tgz, "-C", src, "--strip-components=1"])
    if prefix.exists():
        shutil.rmtree(prefix)
    env = dict(os.environ, CC=cc, AR="emar", RANLIB="emranlib", MMAKE_DIR=str(src / "scripts"), **EMSCRIPTEN_CV)
    logged([*configure, f"--prefix={prefix}"], WORK / "configure.log", cwd=src, env=env)
    # Between configure and mmake, as ds-emsdk.Dockerfile applies them.
    patches.patch(src)
    # The in-tree build uses the bootstrap grade whatever configure says, so
    # the grade is passed to every mmake. The runtime and library are built
    # with the heap check, as ds-emsdk.Dockerfile builds wasm32's.
    env = dict(env, EMCC_CFLAGS=HEAP_CHECK)
    g = f"GRADE={GRADE}"
    jobs = f"-j{os.cpu_count() or 2}"
    logged(["mmake", g, "dep_library"], WORK / "dep_library.log", cwd=src, env=env)
    logged(["mmake", jobs, g, "library"], WORK / "library.log", cwd=src, env=env)
    logged(["mmake", g, "install_scripts", "install_runtime", "install_library", "install_config"],
           WORK / "install.log", cwd=src, env=env)
    logged(["sh", src / "tools/copy_mercury_binaries", "/opt/mercury", prefix],
           WORK / "copy_binaries.log", cwd=src, env=env)
    (prefix / ".ok").write_text(f"{key}\n")
    shutil.rmtree(src)
    return prefix


def re2_cross(cache: Path, target: str) -> list[str]:
    """Abseil and RE2 for `target` from scripts/vendor/vendor.py's pinned, verified
    sources, with the target's flags: never through the vendor store, whose
    key cannot tell wasm64 from wasm32. wasm64's alone: wasm32's are
    ds-emsdk's /opt/ds-wasm32. Cached by the lock's pins, emsdk and the
    target."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import _release_paths  # noqa: E402
    import vendor                                     # scripts/vendor/vendor.py
    os.environ[vendor.CROSS_ENV] = "/emsdk/upstream/emscripten/cmake/Modules/Platform/Emscripten.cmake"
    cp = vendor.lock()
    flags = TARGETS[target]
    key = hashlib.sha256(json.dumps([cp["abseil"], cp["re2"], emsdk_version(), target, flags],
                                    sort_keys=True, default=str).encode()).hexdigest()[:16]
    prefixes = {}
    for name in ("abseil", "re2"):
        pfx = cache / f"{name}-{target}-{key}"
        if not (pfx / ".ok").exists():
            say(f"{name} {cp[name]['version']} for {target} (pinned source; once per key)")
            if pfx.exists():
                shutil.rmtree(pfx)
            blob = vendor.fetch(name, WORK / "vendor-src", cp)
            unpacked = vendor.extract(blob, WORK / "vendor-unpack" / name)
            steps = vendor.recipe(name, unpacked, pfx, [prefixes[d] for d in vendor.needs_for(name)])
            if flags:
                steps[0] += [f"-DCMAKE_C_FLAGS={' '.join(flags)}", f"-DCMAKE_CXX_FLAGS={' '.join(flags)}"]
            for i, argv in enumerate(steps):
                logged(argv, WORK / f"vendor-{name}-{i}.log")
            (pfx / ".ok").write_text(f"{key}\n")
        prefixes[name] = pfx
    obj = WORK / "ds_re2.o"
    run(["em++", *flags, "-std=c++17", "-O2", f"-I{prefixes['re2']}/include",
         f"-I{prefixes['abseil']}/include", "-c", ROOT / "runtime/src/libds/ds_re2.cc", "-o", obj])
    # Every Abseil archive in one group, so wasm-ld resolves their mutual
    # references without RE2's pkg-config order.
    libs = sorted(str(p) for p in (prefixes["abseil"] / "lib").glob("*.a"))
    return [str(obj), "-Wl,--start-group", str(prefixes["re2"] / "lib/libre2.a"), *libs, "-Wl,--end-group"]


def cc(command: list[str]) -> int:
    """`cc <compile argv>`: one wasm64 foreign unit's emcc compile, with the
    directory its `-o` names made first. mercury.build's `mercury-wasm32-*`
    steps are wasm32's units; wasm64's are these, by hand, each the
    corresponding wasm32 line with `-sMEMORY64=1`."""
    if "-o" not in command[:-1]:
        raise SystemExit(f"ds_dsc cc: no `-o` in {command}")
    Path(command[command.index("-o") + 1]).parent.mkdir(parents=True, exist_ok=True)
    run(command)
    return 0


def build_dsc(target: str, prefix: Path, re2: list[str], modules: Path, include: Path,
              foreign: Path, mmc_flags: list[str]) -> Path:
    """wasm64's dsc_cli with its cross mmc:

    - the modules: a flat copy of both trees and the one `ds.version.m`,
      as `mercury-release-stage` makes them, so the version written
      is the native release `dsc`'s;
    - the headers the generated C includes: mercury.build's
      `mercury-foreign-headers`;
    - the foreign objects: `cc`'s compiles, the native rows' units and flags
      through emcc with `-sMEMORY64=1`. RE2's shim is re2_cross's, because it
      compiles against the target's RE2;
    - the `mmc` flags: the caller's, as mercury.build's links state them
      (`--cflags -ffp-contract=off`, [LDET.3.6.1]). The link adds the
      target's own flags (TARGETS).
    """
    say(f"dsc_cli for {target} with the cross mmc")
    staged = sorted(modules.glob("*.m"))
    if not (modules / "ds.version.m").is_file() or len(staged) < 2:
        raise SystemExit(f"ds_dsc: {modules} holds no staged tree and ds.version.m; "
                         "release.build's mercury-release-stage makes them")
    objs = sorted(foreign.glob("*.o"))
    if not objs:
        raise SystemExit(f"ds_dsc: no foreign objects in {foreign}; "
                         "`cc` compiles them, one unit each")
    build = WORK / "dsc-build"
    if build.exists():
        shutil.rmtree(build)
    build.mkdir(parents=True)
    for m in staged:
        shutil.copy(m, build)
    obj, *ld = re2
    env = dict(os.environ, PATH=f"{prefix}/bin:{os.environ['PATH']}")
    # --no-strip: mmc strips executables, which drops the wasm name section.
    links = [arg for o in [obj, *map(str, objs)] for arg in ("--link-object", o)]
    logged([prefix / "bin/mmc", "--make", "--no-strip", *mmc_flags,
            "--c-include-directory", include.resolve(),
            *links, "--ld-flags", " ".join([LDFLAGS, *TARGETS[target], *ld]), "dsc_cli"],
           WORK / "dsc_build.log", cwd=build, env=env)
    return build


def js_check():
    """scripts/js/check.py, loaded by path under the name js_build.py
    gives it: `check` is a common module name. `package` and the wasm64
    build's pins load it, with its fetch.lock, so `native-inputs` reads
    neither."""
    import importlib.util
    if "js_check" in sys.modules:
        return sys.modules["js_check"]
    path = ROOT / "scripts" / "js" / "check.py"
    spec = importlib.util.spec_from_file_location("js_check", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["js_check"] = mod
    spec.loader.exec_module(mod)
    return mod


def package(js: Path, dist_tgz: Path) -> Path:
    """ds_dsc-<ver>.tgz: ds_dsc/ as the public check's
    `package_dsc` lays it out, the ES module `js` with the standard
    library appended as its `library` export and the `.wasm` beside it,
    nothing else (PLAN §10). One statement of the layout, so the package the
    release ships is the one a downstream build of the bundle makes."""
    pkg = WORK / "dist" / "ds_dsc"
    if pkg.parent.exists():
        shutil.rmtree(pkg.parent)
    js_check().package_dsc(js, pkg)
    dist_tgz.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(dist_tgz, "w:gz") as t:
        t.add(pkg, arcname="ds_dsc")
    return pkg


def wasm64(version: str, inputs_tar: Path, junit: Path, dist_tgz: Path,
           modules: Path, include: Path, foreign: Path, mmc_flags: list[str]) -> None:
    """wasm64's build, by hand: its cross toolchain, its link, then the
    package and gate wasm32's step runs."""
    cache = cache_root()
    prefix = mercury_cross(cache, "wasm64")
    re2 = re2_cross(cache, "wasm64")
    build = build_dsc("wasm64", prefix, re2, ROOT / modules, ROOT / include, ROOT / foreign,
                      mmc_flags)
    gate("wasm64", version, inputs_tar, junit, dist_tgz, build / "dsc_cli", node24(cache))


def gate(target: str, version: str, inputs_tar: Path, junit: Path, dist_tgz: Path,
         dsc_cli: Path, node: Path) -> None:
    """Package `dsc_cli` and its `.wasm`, then hold the package to the native
    reference in `inputs_tar` under `node`."""
    got = WORK / "inputs"
    if got.exists():
        shutil.rmtree(got)
    got.mkdir(parents=True)
    with tarfile.open(inputs_tar) as t:
        t.extractall(got, filter="data")
    pkg = package(dsc_cli, dist_tgz)
    program = json.loads((got / "ref-scale" / "inputs.json").read_text())["program"]
    over = overflow_program(program)
    say(f"the gate: {CORPUS}, {COMPILER} and the scale program through @ds-lang/ds's "
        f"wasm runner, byte for byte against the native dsc; and a program past "
        f"the heap, which must fail with \"heap overflow\"")
    run([node, "--version"])
    run([node, "--stack-trace-limit=200", ROOT / "scripts/release/js_dsc_gate.mjs",
         pkg / "ds_dsc.mjs", pkg / "dsc_cli.wasm", got / "ref", got / "ref-compiler",
         got / "ref-scale", over, junit, CORPUS], cwd=ROOT)
    print(f"ds_dsc {version} ({target}): {dist_tgz}", flush=True)


def main(argv: list[str]) -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    # Never /tmp: mmake and emcc make temporaries, and honour TMPDIR.
    tmp = WORK / "tmp"
    tmp.mkdir(exist_ok=True)
    os.environ["TMPDIR"] = str(tmp)
    if len(argv) == 3 and argv[1] == "native-inputs":
        native_inputs(Path(argv[2]))
        return 0
    if len(argv) >= 3 and argv[1] == "cc":
        return cc(argv[2:])
    if len(argv) >= 2 and argv[1] == "wasm":
        rest = argv[2:]
        if rest[:2] == ["--target", "wasm64"]:
            rest = rest[2:]
            if len(rest) >= 8 and not rest[0].startswith("--"):
                wasm64(rest[0], Path(rest[1]), Path(rest[2]), Path(rest[3]), Path(rest[4]),
                       Path(rest[5]), Path(rest[6]), rest[7:])
                return 0
        elif len(rest) == 5 and not rest[0].startswith("--"):
            gate(DEFAULT_TARGET, rest[0], Path(rest[1]), Path(rest[2]), Path(rest[3]),
                 ROOT / rest[4], Path(EMSDK_NODE))
            return 0
    print("usage: js_dsc_build.py native-inputs <out.tar>\n"
          "       js_dsc_build.py wasm <version> <native-inputs.tar> <junit.xml> "
          "<dist.tgz> <dsc_cli>\n"
          "       js_dsc_build.py cc <emcc compile argv>          (wasm64)\n"
          "       js_dsc_build.py wasm --target wasm64 <version> "
          "<native-inputs.tar> <junit.xml> <dist.tgz> <modules dir> <include dir> "
          "<foreign object dir> <mmc flags...>",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
