#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Build the source bundle with make and each language's own build, and record
whether it worked. It never fails.

    scripts/release/make_only.py bundle <version>
    scripts/release/make_only.py <part> <version> <bundle.tar.gz> [<libds tarball>]

Someone without build-unit must be able to build the whole system from the source
bundle. This does that inside every release build, beside the release and never
part of it: it exits 0 whatever happens, and writes `.build/make-only/<part>.result`,
whose first line is `passed` or `failed: <why>`. No step reads a result, so no
failure here can stop a release; the release's status lists them.

It builds from the unpacked bundle, never from this checkout: the checkout is the
private tree with our tools in it, and the bundle is what a user has.

IN THE BUILD IMAGES THE BUNDLE SHIPS, NOT AN IMAGE OF ITS OWN. The public tree
holds ds-build's and ds-emsdk's Dockerfiles and what they copy in, so a user
builds those images from the bundle and builds DS in them. Each part runs in one
of them, with what that image provides and nothing a release step sets: the
environment is cleared to PATH and HOME, with a git ceiling standing in for not
being inside a repository, and every other setting a part needs is passed below,
as a user would pass it. These argument lists are the recipe, and README's
"Building" states them.

`bundle` makes the bundle as `src-bundle` does; if it cannot, it leaves an empty
file, so the parts fail for that reason and say so. The parts, each unpacked into
`.build/make-only/<part>/`:

  libds  ds-build. `make -C runtime/src/libds`, its PROTOC, PROTOC_GEN_C and
         CFLAGS_EXTRA naming ds-build's protobuf and protobuf-c, the vendored
         ones: their prefixes are their rows of
         /opt/ds-deps/vendor/manifest.tsv. Then the link an
         integrator makes, engine_smoke_link.c against libds.a and protobuf-c
         and RE2 as pkg-config names them, and the program run.
  libds-u128
         ds-build. libds with CORE-MATH's wide functions from the portable
         128-bit layer, as a target with no 128-bit integer builds it
         (32-bit ARM's U128=none): `make -C runtime/src/libds` with U128,
         U128_SRC and U128_LANG set and clang as CC and CXX. This compiler
         has a 128-bit integer, so U128=none is refused first, by
         u128_statement.o, and the archive is built at U128=forced, then
         linked and run as `libds`'s is.
  root   ds-build. `make` at the bundle's root, its Makefile's default goal,
         with the generator and CFLAGS_EXTRA `libds` passes: libds.a and the
         compiler with the standard library beside it, each by the Makefile
         beside it. Then that compiler reports the bundle's VERSION.
  dsc    ds-build. `make -f mercury.mk all test_dsc test_ds`: the compiler, the
         standard library beside it, and both Mercury suites' programs. Then
         that compiler reports the bundle's VERSION and compiles the C
         binding's example program.
  c      ds-build. The C binding's example, built and run by
         bindings/c/Makefile (`check`) against the shipped linux-glibc-amd64
         tarball, the fourth argument, as a binding builds against the
         release's libds.
  pyds   ds-build. libds as `libds` builds it and `dsc` as `dsc` does, then
         `pip install --no-build-isolation --target <dir> bindings/python`
         with protobuf-c's pkg-config directory on PKG_CONFIG_PATH, and the
         binding's harness (bindings/python/examples/harness.py) run on it
         with DS_MERCURY_DSC naming that dsc.
  mercury
         ds-build. `make -f mercury.mk all mercury`, which installs
         the runtime and the binding as Mercury libraries under .build/, then
         the binding's harness (bindings/mercury/examples/harness.m) built
         against them by the `mmc --make` line its README gives, and run over
         its program.
  js     ds-emsdk. `scripts/dsdb/check.py --target wasm --pack`: the wasm32
         libds, @ds-lang/ds's glue, the wasm32 dsc (`mercury.mk`'s
         `dsc_cli_wasm32`), both suites, and ds-tools-<version>.tgz. EMSDK and
         EM_CACHE stay, as emsdk's activation sets them; the native protoc-c is
         ds-emsdk's vendored one, and the cross mmc is where ds-emsdk puts it.

A part's unpacked tree is removed when it passes and kept when it fails. The
result records the bundle, and what the part built, by digest.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WORK = REPO / ".build" / "make-only"
SMOKE = "runtime/tests/registry_smoke/engine_smoke_link.c"
VENDOR_MANIFEST = Path("/opt/ds-deps/vendor/manifest.tsv")
MMC_WASM32 = "/opt/mercury-wasm32/bin/mmc"
# ds-base's clang, the one compiler that builds the portable 128-bit layer
# (vendor/core-math-u128/README.md); on PATH only as `clang-22`.
CLANG = Path("/opt/llvm/bin")
U128_LAYER = "vendor/core-math-u128"
# The layer's compile flags, as libds.build's `u128` param states them.
U128_LANG = ("-x c++ -std=gnu++20 -fno-exceptions -fno-rtti -fno-threadsafe-statics "
             "-Wno-error=reserved-user-defined-literal -I../../../vendor/core-math-u128 "
             "-include ../../../vendor/core-math-u128/cr_u128_prelude.h")
EMSDK_ENV = ("EMSDK", "EM_CACHE")
PARTS = ("libds", "libds-u128", "root", "dsc", "c", "pyds", "mercury", "js")
BUNDLE = "bundle"
HARNESS_OK = "harness: OK"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run(argv: list[str], cwd: Path, env: dict[str, str]) -> None:
    print("+ " + " ".join(argv), flush=True)
    subprocess.run(argv, cwd=cwd, env=env, check=True)


def _out(argv: list[str], cwd: Path, env: dict[str, str]) -> str:
    print("+ " + " ".join(argv), flush=True)
    return subprocess.run(argv, cwd=cwd, env=env, check=True,
                          capture_output=True, text=True).stdout


def _unpack(archive: Path, into: Path) -> Path:
    """`archive` unpacked into `into`, and the one directory it holds."""
    into.mkdir(parents=True)
    with tarfile.open(archive) as tar:
        tar.extractall(into, filter="data")
    tops = [p for p in into.iterdir() if p.is_dir()]
    if len(tops) != 1:
        raise SystemExit(f"{archive.name} unpacks to {len(tops)} directories, not one")
    return tops[0]


def _need(*paths: Path) -> None:
    for p in paths:
        if not p.is_file():
            raise SystemExit(f"the build succeeded and left no {p}")


def _vendored(name: str) -> Path:
    """The prefix of `name` in the image's vendored set, by its manifest row."""
    for line in VENDOR_MANIFEST.read_text(encoding="utf-8").splitlines()[1:]:
        cols = line.split("\t")
        if cols[0] == name:
            return Path(cols[4])
    raise SystemExit(f"{VENDOR_MANIFEST} has no {name} row")


def _harness_ok(argv: list[str], cwd: Path, env: dict[str, str]) -> None:
    """A binding's harness, run: it exits 0 and its last line says it ended."""
    print("+ " + " ".join(argv), flush=True)
    out = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True)
    sys.stdout.write(out.stdout)
    sys.stdout.write(out.stderr)
    lines = out.stdout.strip().splitlines()
    if out.returncode != 0 or not lines or lines[-1] != HARNESS_OK:
        raise SystemExit(f"{argv[-1]} did not end {HARNESS_OK!r} (rc {out.returncode})")


def _generator(protobuf_c: Path) -> list[str]:
    """The Makefile's generator: protobuf's `protoc`, running protobuf-c's
    `protoc-gen-c` plugin by absolute path, both vendored."""
    return [f"PROTOC={_vendored('protobuf') / 'bin' / 'protoc'}",
            f"PROTOC_GEN_C={protobuf_c / 'bin' / 'protoc-gen-c'}"]


def _make_libds(src: Path, env: dict[str, str], jobs: str) -> tuple[Path, Path]:
    """libds.a by its projected Makefile, and the protobuf-c prefix it took."""
    protobuf_c = _vendored("protobuf-c")
    _run(["make", "-j", jobs, "-C", "runtime/src/libds", *_generator(protobuf_c),
          f"CFLAGS_EXTRA=-I{protobuf_c / 'include'}"], src, env)
    archive = src / "runtime" / "src" / "libds" / "libds.a"
    _need(archive)
    return archive, protobuf_c


def _make_dsc(src: Path, env: dict[str, str], jobs: str, *more: str) -> Path:
    """dsc by mercury.mk's default goal, `all`, with any further targets; the
    compiler's path. `all` and not `dsc_cli`: the standard library it lays
    out at `.build/share/ds/stdlib` is what `dsc` reads beside itself
    ([RCLI.1.11]), and `dsc_cli` alone builds a compiler that refuses every
    program."""
    _run(["make", "-j", jobs, "-f", "mercury.mk", "all", *more], src, env)
    dsc = src / ".build" / "mdsc" / "dsc_cli"
    _need(dsc)
    return dsc


def _libds_knows_its_release(src: Path, archive: Path, env: dict[str, str], jobs: str) -> None:
    """The archive a source-bundle build makes says which release it is
    ([LDET.1.10]): the bundle's VERSION is compiled in and the `0.0.0+dev`
    fallback is not, `version.stamp` holds it, and a second make finds nothing to
    rebuild.

    A SECOND make, and not `make -q`: version.stamp depends on FORCE, so that it
    runs every time and rewrites itself only when the version moved, and `-q`
    reads any target with a FORCE prerequisite as out of date, whatever the
    recipe would do. What says nothing was rebuilt is the archive's time."""
    want = (src / "VERSION").read_text(encoding="utf-8").strip()
    data = archive.read_bytes()
    if want.encode() not in data or b"0.0.0+dev" in data:
        raise SystemExit(f"{archive} does not carry the bundle's VERSION {want}; it "
                         f"would refuse every artefact this release's dsc writes")
    stamp = archive.parent / "version.stamp"
    if not stamp.is_file() or stamp.read_text(encoding="utf-8") != want + "\n":
        raise SystemExit(f"{stamp} does not hold the bundle's VERSION {want}")
    built = archive.stat().st_mtime_ns
    _make_libds(src, env, jobs)
    if archive.stat().st_mtime_ns != built:
        raise SystemExit(f"a second make over runtime/src/libds rebuilt {archive}, so "
                         f"the version stamp is not holding its targets steady")


def _smoke(src: Path, env: dict[str, str], archive: Path, protobuf_c: Path) -> None:
    """The link an integrator makes, engine_smoke_link.c against `archive` and
    protobuf-c and RE2 as pkg-config names them, and the program run."""
    pc = {**env, "PKG_CONFIG_PATH": str(protobuf_c / "lib" / "pkgconfig")}
    libs = _out(["pkg-config", "--libs", "libprotobuf-c", "re2"], src, pc).split()
    obj, exe = src / ".make_only_smoke.o", src / ".make_only_smoke"
    _run(["cc", "-c", "-O0", "-Wall", "-Iruntime/include",
          f"-I{protobuf_c / 'include'}", "-o", str(obj), SMOKE], src, env)
    _run(["c++", "-o", str(exe), str(obj), str(archive), *libs], src, env)
    _run([str(exe)], src, env)


def part_libds(src: Path, env: dict[str, str], jobs: str) -> list[Path]:
    archive, protobuf_c = _make_libds(src, env, jobs)
    _libds_knows_its_release(src, archive, env, jobs)
    _smoke(src, env, archive, protobuf_c)
    return [archive]


def part_libds_u128(src: Path, env: dict[str, str], jobs: str) -> list[Path]:
    """libds with CORE-MATH's seven wide functions built from the portable
    128-bit layer, as a target with no 128-bit integer builds it (32-bit ARM,
    U128=none). This compiler has one, so the statement here is `forced`, the
    layer on a host that could build native: `none` is refused by
    u128_statement.o, and that refusal is made first, as the negative
    fixture. The rest of the build is the same Makefile's, at the same
    settings."""
    protobuf_c = _vendored("protobuf-c")
    common = [*_generator(protobuf_c),
              f"CFLAGS_EXTRA=-I{protobuf_c / 'include'}",
              f"CC={CLANG / 'clang'}", f"CXX={CLANG / 'clang++'}",
              f"U128_SRC={U128_LAYER}/binary64", f"U128_LANG={U128_LANG}"]
    refused = subprocess.run(["make", "-C", "runtime/src/libds", *common, "U128=none",
                              "u128_statement.o"], cwd=src, env=env,
                             capture_output=True, text=True)
    if refused.returncode == 0 or "states none" not in refused.stdout + refused.stderr:
        raise SystemExit("U128=none on a compiler with a 128-bit integer was not refused "
                         "by u128_statement.o, so the projection does not state u128")
    print("    U128=none refused here, as it must be: this compiler has a 128-bit integer",
          flush=True)
    _run(["make", "-C", "runtime/src/libds", "clean"], src, env)
    _run(["make", "-j", jobs, "-C", "runtime/src/libds", *common, "U128=forced"], src, env)
    archive = src / "runtime" / "src" / "libds" / "libds.a"
    _need(archive)
    _smoke(src, env, archive, protobuf_c)
    return [archive]


def _dsc_says_the_bundles_version(src: Path, dsc: Path, env: dict[str, str]) -> None:
    want = (src / "VERSION").read_text(encoding="utf-8").strip()
    said = _out([str(dsc), "--version"], src, env)
    if not any(tok.split("+")[0] == want for tok in said.split()):
        raise SystemExit(f"dsc --version says {said.strip()!r}, not the bundle's "
                         f"VERSION {want}")


def part_root(src: Path, env: dict[str, str], jobs: str) -> list[Path]:
    """`make` at the root, naming no target."""
    protobuf_c = _vendored("protobuf-c")
    _run(["make", "-j", jobs, *_generator(protobuf_c),
          f"CFLAGS_EXTRA=-I{protobuf_c / 'include'}"], src, env)
    archive = src / "runtime" / "src" / "libds" / "libds.a"
    dsc = src / ".build" / "mdsc" / "dsc_cli"
    _need(archive, dsc, src / ".build" / "share" / "ds" / "stdlib" / "units" / "si.ds")
    _dsc_says_the_bundles_version(src, dsc, env)
    return [archive, dsc]


def part_dsc(src: Path, env: dict[str, str], jobs: str) -> list[Path]:
    _run(["make", "-j", jobs, "-f", "mercury.mk", "all", "test_dsc", "test_ds"],
         src, env)
    dsc = src / ".build" / "mdsc" / "dsc_cli"
    built = [dsc, src / ".build" / "mdsc" / "test_dsc",
             src / ".build" / "mercury" / "runtime" / "test_ds"]
    _need(*built, src / ".build" / "share" / "ds" / "stdlib" / "units" / "si.ds")
    _dsc_says_the_bundles_version(src, dsc, env)
    program = src / ".make_only_harness.dsc"
    _run([str(dsc), "compile", "bindings/c/examples/harness.ds", "-o", str(program)],
         src, env)
    _need(program)
    return [*built, program]


def part_c(src: Path, env: dict[str, str], jobs: str, tarball: Path) -> list[Path]:
    ds = _unpack(tarball, src.parent / "tarball")
    _run(["make", "-j", jobs, "-C", "bindings/c", f"DS={ds}", "check"], src, env)
    harness = src / "bindings" / "c" / "build" / "harness"
    _need(harness)
    return [harness]


def part_pyds(src: Path, env: dict[str, str], jobs: str) -> list[Path]:
    archive, protobuf_c = _make_libds(src, env, jobs)
    dsc = _make_dsc(src, env, jobs)
    site = src.parent / "site"
    pc = {**env, "PKG_CONFIG_PATH": str(protobuf_c / "lib" / "pkgconfig")}
    _run([sys.executable, "-m", "pip", "install", "--no-build-isolation", "--no-deps",
          "--target", str(site), "bindings/python"], src, pc)
    _harness_ok([sys.executable, "bindings/python/examples/harness.py"], src,
                {**env, "PYTHONPATH": str(site), "DS_MERCURY_DSC": str(dsc)})
    return [archive, dsc]


def part_mercury(src: Path, env: dict[str, str], jobs: str) -> list[Path]:
    dsc = _make_dsc(src, env, jobs, "mercury")
    binding = src / ".build" / "mercury_ds" / "prefix" / "lib" / "mercury"
    runtime = src / ".build" / "mercury" / "prefix" / "lib" / "mercury"
    _need(binding / "lib" / "hlc.gc" / "libmercury_ds.a",
          runtime / "lib" / "hlc.gc" / "libmercury_ds_runtime.a")
    host = src.parent / "host"
    host.mkdir()
    shutil.copy2(src / "bindings" / "mercury" / "examples" / "harness.m", host)
    program = host / "harness.dsc"
    _run([str(dsc), "compile", "bindings/mercury/examples/harness.ds", "-o", str(program)],
         src, env)
    _run(["mmc", "--make", "--grade", "hlc.gc", "--mld", str(binding), "--mld", str(runtime),
          "--ml", "mercury_ds", "--ml", "mercury_ds_runtime", "harness"], host, env)
    harness = host / "harness"
    _need(harness)
    _harness_ok([str(harness), str(program)], host, env)
    return [binding / "lib" / "hlc.gc" / "libmercury_ds.a", harness]


def part_js(src: Path, env: dict[str, str], jobs: str) -> list[Path]:
    env = {**env, **{k: os.environ[k] for k in EMSDK_ENV if k in os.environ}}
    pack = src.parent / "pack"
    _run([sys.executable, "scripts/dsdb/check.py", "--target", "wasm",
          "--protoc", str(_vendored("protobuf") / "bin" / "protoc"),
          "--protoc-gen-c", str(_vendored("protobuf-c") / "bin" / "protoc-gen-c"),
          "--mmc-wasm32", MMC_WASM32, "--pack", str(pack)], src, env)
    want = (src / "VERSION").read_text(encoding="utf-8").strip()
    tools = pack / f"ds-tools-{want}.tgz"
    _need(tools)
    return [tools]


def _record(part: str, first: str, rest: str = "") -> int:
    """Write the part's result, say it, and return the 0 this always exits."""
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / f"{part}.result").write_text(f"{first}\n{rest}", encoding="utf-8")
    print(f"==> make-only {part}: {first}", flush=True)
    return 0


def _why(exc: BaseException) -> str:
    text = str(exc.code if isinstance(exc, SystemExit) else exc)
    return " ".join(text.split()) or type(exc).__name__


def _bundle(version: str) -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    out = WORK / f"ds-src-{version}.tar.gz"
    os.environ["DIST_DIR"] = str(WORK)
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import _release_paths  # noqa: F401
        import src_bundle
        rc = src_bundle.main(["src_bundle.py", version])
        why = f"src_bundle.py exited {rc}"
    except (Exception, SystemExit) as exc:
        rc, why = 1, _why(exc)
    if rc != 0 or not out.is_file():
        out.write_bytes(b"")
        return _record(BUNDLE, f"failed: {why}")
    return _record(BUNDLE, "passed", f"{_digest(out)}  {out.name}\n")


def _part(part: str, version: str, bundle: Path, tarball: Path | None) -> list[Path]:
    work = WORK / part
    if work.exists():
        shutil.rmtree(work)
    src = _unpack(bundle, work / "src")
    if src.name != f"ds-{version}" or not (src / "VERSION").is_file():
        raise SystemExit(f"{bundle.name} unpacks to {src.name}/, not ds-{version}/ with "
                         f"a VERSION file; it is not the source bundle")

    # No git ceiling: WORK is inside this checkout, as a user's unpacked bundle
    # may be inside a repository of their own, and the build must state the
    # bundle's VERSION there too. ds-version.py asks only the tree's own `.git`,
    # so a part that stamps another commit shows here as a user would meet it.
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
           "HOME": str(work)}
    jobs = str(os.cpu_count() or 1)
    print(f"=== make-only {part}: {bundle.name}, {_digest(bundle)[:16]} ===", flush=True)
    if part == "c":
        return part_c(src, env, jobs, tarball)
    return {"libds": part_libds, "libds-u128": part_libds_u128, "root": part_root,
            "dsc": part_dsc,
            "pyds": part_pyds, "mercury": part_mercury, "js": part_js}[part](src, env, jobs)


def main(argv: list[str]) -> int:
    part = argv[1] if len(argv) > 1 else ""
    if part == BUNDLE and len(argv) == 3:
        return _bundle(argv[2])
    if part not in PARTS or len(argv) != (5 if part == "c" else 4):
        print(__doc__.strip().splitlines()[3].strip(), file=sys.stderr)
        return 2
    version, bundle = argv[2], (REPO / argv[3]).resolve()
    tarball = (REPO / argv[4]).resolve() if part == "c" else None
    work = WORK / part
    try:
        built = _part(part, version, bundle, tarball)
        rest = f"{_digest(bundle)}  {bundle.name}\n" + "".join(
            f"{_digest(p)}  {p.relative_to(work)}\n" for p in built)
    except (Exception, SystemExit) as exc:
        return _record(part, f"failed: {_why(exc)}")
    shutil.rmtree(work)
    return _record(part, "passed", rest)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
