#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Build ds-libds-<version>-<triple>.tar.gz — the native libds static-lib tarball
(headers + libds.a + libprotobuf-c.a) for the host's platform: release.build's
per-platform libds steps. It packs the row's libds.a, which release.build builds
from libds.build and names in DS_LIBDS_ARCHIVE, and builds none.
Auto-detects OS/arch/libc; run from a clone.

    python3 scripts/release/build_libds_tarball.py [version]
Env: DS_LIBDS_ARCHIVE, CC, CXX, LD, AR, EXTRA_CFLAGS, DIST_DIR (default: <repo>/out).
"""
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402
import buildlib  # noqa: E402
import hardening_check  # noqa: E402  (ROW_MACHINE: a row's architecture, as gcc names it)
import provenance  # noqa: E402  (the pins, into the artifact)
import vendor     # noqa: E402  (where each vendored library is)
import release_dsc  # noqa: E402  (bin/dsc: the graph's, read back, stripped)
import vendor_private  # noqa: E402  (the folded copies' private names)


def _vendored() -> bool:
    """Whether to build against the vendored set: `vendor.enabled()`, which
    the wheel rows read too, so one switch decides every row."""
    return vendor.enabled()


def _find_libprotobuf_c(root: str = "/usr/lib") -> str:
    """The distro's archive, for an unvendored build.

    The build images install no `libprotobuf-c-dev` or `protobuf-c-dev`, so
    this returns "" there and `main` refuses with a message naming the switch:
    a release row links only what it built from the pinned source.
    """
    r = subprocess.run(["find", root, "-name", "libprotobuf-c.a"],
                       capture_output=True, text=True)
    return r.stdout.splitlines()[0] if r.stdout.strip() else ""


# To emcc these are REQUESTS, not library names: either one links the `-mt`
# sysroot and hands `--shared-memory` to wasm-ld.
THREAD_REQUESTS = ("-pthread", "-lpthread")


def strip_thread_requests(target: str, flags: list[str]) -> list[str]:
    """A wasm link carries no threading request, whoever asked for it.

    Applied to the assembled line, not to each contributor, since there are
    several: `-lpthread`, and `-pthread` from `pkg-config --static --libs re2`
    inside `vendor.link_flags()`, which survives `_fold_in_vendored` as
    residue. The vendored wasm set is built single-threaded, and wasm-ld
    refuses a link that demands shared memory:

        wasm-ld: error: --shared-memory is disallowed by 051-raw_logging.cc.o
                 because it was not compiled with 'atomics' or 'bulk-memory'

    libds is thread-free by construction: no `_Atomic`, no `pthread_mutex_t`
    in any layout, the pump is the only writer ([IDAT.1.5], [IARC.1.10]). It
    has nothing to synchronise, and a browser module demanding
    SharedArrayBuffer would need cross-origin isolation.

    This line is also what `provenance.write` records as `[link]`, which
    integrators read in preference to any documented link line.
    """
    if target != "wasm32":
        return flags
    return [f for f in flags if f not in THREAD_REQUESTS]


# THE FOLD'S MEMBER NAMES ARE A CONTRACT, and this is its one statement. Every
# member `_fold_in_vendored` adds is named `NNN-<name>`, and the release checks
# that sort an archive's members (hardening_check.py, helper_check.py) read
# that prefix as "vendored". A second spelling of it in a check would let the
# two drift apart.
FOLD_MEMBER = re.compile(r"^\d{3,}-")


def fold_member_name(index: int, name: str) -> str:
    """The name the fold gives the `index`-th vendored archive's member `name`."""
    return f"{index:03d}-{name}"


# THE ENGINE'S DS_DEBUG-ONLY CHECKS, which a release archive must not carry:
# the invariant walks ([IRET.28.15]) and the step check (`rete/lawful.c`,
# named by its judge). libds compiles them under DS_DEBUG alone, the per-node
# walk runs at every pump's quiescence at a cost more than linear in what each
# node holds, and no release row defines DS_DEBUG. The names are looked for as
# bytes, not through `nm`: wasm32's objects are no ELF, and a name the compile
# never saw (the declarations and the calls are gated with the definitions)
# is in no symbol table, section name, assert string or DWARF entry of any
# format.
DEBUG_CHECK_NAMES = ("ds_rete_beta_check", "ds_oa_check", "rete_invariant_check",
                     "ds_rete_lawful_firing")


def debug_checks_in(archive: Path) -> list[str]:
    """The DS_DEBUG-only checks `archive` carries: empty for a release archive."""
    data = archive.read_bytes()
    return [n for n in DEBUG_CHECK_NAMES if n.encode("ascii") in data]


def _fold_in_vendored(archive: Path, ar: str, ar_flags: str,
                      smoke_libs: list[str]) -> list[str]:
    """Merge the vendored archives INTO `libds.a`, so the tarball links anywhere.

    The tarball ships no RE2 and no Abseil, so without the fold the shipped
    `lib/libds.a` leaves RE2's symbols undefined for every consumer. A smoke
    link on the build host would not show it, since the vendored store
    resolves them there.

    MERGED, NOT SHIPPED BESIDE IT. The documented link line is
    `lib/libds.a lib/libprotobuf-c.a -lpthread -lm`, and an integrator keeps
    it. Shipping the archives beside libds.a would add some sixty flags and
    require an Abseil matching the pin: mixing Abseil versions leaves the
    `AbslInternalSpinLockWake_lts_*` undefined reference `vendor.store_key`
    describes.

    EXTRACTED PER ARCHIVE, into separate directories, because member names
    collide: Abseil ships more than one `string_view.cc.o` across its
    archives, and `ar x` into one directory keeps the last of each. The merge
    is over paths, not names.

    DETERMINISTIC. Both lists are sorted and `ar_flags` carries `D` on the
    release rows, so members land in a fixed order with zero timestamps and
    uids, and the archive is reproducible.
    """
    ours, rest = vendor.split_link_flags(smoke_libs)
    if not ours:
        print("error: DS_VENDORED is set but no vendored archive resolved from "
              f"the link line {smoke_libs!r} — refusing to ship a libds.a whose "
              "RE2 symbols nothing satisfies", file=sys.stderr)
        raise SystemExit(1)

    work = Path("vendor-fold")
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    members: list[str] = []
    for i, lib in enumerate(ours):
        into = work / f"{i:03d}-{lib.stem}"
        into.mkdir()
        # COUNT FIRST, and compare. `ar x` writes members into a directory by
        # name, so an archive holding two members of one name loses the first,
        # with a zero exit, and the result links and is missing code the smoke
        # test never calls. Some archives in the vendored store hold such
        # duplicates (libprotoc.a among them), though none in re2's closure.
        listed = subprocess.run([ar, "t", str(lib.resolve())],
                                capture_output=True, text=True, check=True)
        want = [ln for ln in listed.stdout.splitlines() if ln.strip()]
        buildlib.sh(ar, "x", str(lib.resolve()), cwd=str(into))
        got = sorted(p for p in into.iterdir() if p.suffix == ".o")
        if not got:
            print(f"error: {lib} yielded no objects — `ar x` extracted nothing, "
                  "so the merge would silently ship an incomplete archive",
                  file=sys.stderr)
            raise SystemExit(1)
        if len(got) != len(want):
            dupes = sorted({n for n in want if want.count(n) > 1})
            print(f"error: {lib} lists {len(want)} members but {len(got)} files "
                  f"were extracted — `ar x` collapsed same-named members and the "
                  f"fold would ship an archive missing {len(want) - len(got)} "
                  f"object(s).\n  duplicated names: {dupes[:8]}"
                  f"{' …' if len(dupes) > 8 else ''}\n"
                  "  Extract per-member (`ar xN <n> <archive> <name>`) or exclude "
                  "this archive; do NOT relax the check.", file=sys.stderr)
            raise SystemExit(1)
        # RENAMED: `ar` keys members by basename and `r` replaces a member of
        # the same name, and Abseil ships same-named objects in different
        # archives. The directory does not travel into the archive, so the
        # member name carries the archive's index.
        for p in got:
            members.append(str(p.rename(p.with_name(fold_member_name(i, p.name)))))

    print(f"--- fold {len(ours)} vendored archive(s), {len(members)} objects, "
          f"into {archive} ---", flush=True)
    # Appended in batches: the Abseil archives are thousands of objects, and
    # one argv would exceed NetBSD's ARG_MAX (196608).
    for i in range(0, len(members), 256):
        buildlib.sh(ar, ar_flags or "rcs", str(archive), *members[i:i + 256])
    shutil.rmtree(work, ignore_errors=True)
    return rest


# ── the cross targets a row declares (`DS_TARGET`) ──────────────────────────
#
# What each names: the shipped triple, the architecture word hardening_check
# reads the machine from, the prefix of the target's binutils (the host's
# `strip`, `nm` and `objcopy` cannot read its objects), and how the smoke
# program runs on this host. wasm32's answers are spelt in place below, where
# they were first written; armv6hf's are here.
#
# armv6hf's smoke run is qemu as an ARM1176, against the sysroot's own loader
# and libraries: it shows the archive links and runs as ARMv6 code. It is not
# the row's judgement, which runs on the Zero itself (release.build's device
# steps, scripts/release/device_run.py).
ARMV6HF = "armv6hf"
CROSS_TRIPLE = {ARMV6HF: "linux-glibc-armv6hf"}
CROSS_ARCH = {ARMV6HF: "armv6hf"}
CROSS_BINUTILS = {ARMV6HF: "arm-linux-gnueabihf-"}


def cross_runner(target: str, environ=os.environ) -> list[str]:
    """The argv prefix that runs a program built for `target` on this host:
    nothing for a native build. Refused where the target's runner has nothing
    to run against."""
    if target != ARMV6HF:
        return []
    sysroot = environ.get("DS_ARMV6HF_SYSROOT", "").strip()
    if not sysroot:
        raise SystemExit("build_libds_tarball: DS_TARGET=armv6hf and no "
                         "$DS_ARMV6HF_SYSROOT: the row builds in ds-armv6hf")
    return ["qemu-arm", "-cpu", "arm1176", "-L", sysroot]


def main(argv: list[str]) -> int:
    os.chdir(REPO)
    rel = (argv[1] if len(argv) > 1 else "") or os.environ.get("DS_BUILD_VERSION") \
        or buildlib.ds_version(clean=True)
    # Optional output dir as argv[2]: release.build declares its Outputs under
    # builds/, and build-unit runs a step's argv with no shell, so an argument
    # is how a buildfile names it.
    dist_arg = argv[2] if len(argv) > 2 else ""
    if not rel:
        print("error: no version — create the repo-root VERSION file (source of truth).",
              file=sys.stderr)
        return 1
    # ENV FIRST, then local derivation. Where the tree has no git history,
    # `ds_version()` returns the release form, which is truthy, so a
    # local-first order would never read the provenance version the step
    # passes, and tarballs from one release would disagree about their origin.
    build_v = (os.environ.get("DS_PROVENANCE_VERSION", "").strip()
               or buildlib.ds_version() or rel)

    # libds.a carries ds_re2.o, so the smoke link needs RE2 and a C++ runtime
    # on every platform.
    #
    # THE C++ RUNTIME IS NOT NAMED in these lists. A runtime is the ABI library
    # and an unwinder, in an order the platform decides, so naming one library
    # leaves symbols such as __cxa_end_catch and _Unwind_Resume undefined. The
    # C++ driver knows the answer on every platform, so the link below uses
    # `cxx`, which every row already needs to compile ds_re2.cc.
    #
    # ar DETERMINISM, per platform. `ar` stamps each member header with the
    # wall clock unless told not to. GNU ar (linux, musl) is deterministic by
    # default, so the modifier is added only where a platform's ar needs it.
    ar_flags = ""                       # "" = libds.build's `rcs`, unchanged
    osname, arch = platform.system(), platform.machine()

    # ── THE CROSS TARGET IS DECLARED, NOT DETECTED ──────────────────────────
    #
    # Every arm below reads the host (`platform.system()`, `platform.machine()`,
    # `cc -dumpmachine`). A cross build runs on a host that is not its target:
    # a wasm build on an amd64 glibc host would be named `linux-glibc-amd64`.
    # So the release row says what it builds, in `DS_TARGET`, as it says
    # `DS_VENDORED`.
    target = os.environ.get("DS_TARGET", "").strip()
    # `re2` selects a side of libds.build's RE2 seam, so one row can ship the
    # regex archive and another the stub, from one recipe.
    re2 = os.environ.get("DS_LIBDS_RE2", "").strip() or "re2"
    # The exploit mitigations, as the row's step names them (`LibdsTarball` in
    # release.build). Required, so a row cannot ship the Makefile's default,
    # which has no CET or BTI, by saying nothing.
    harden, harden_cfi = buildlib.row_hardening()

    if osname == "Darwin":
        # DS builds no macOS tarball: a macOS build is a downstream packaging
        # of a pinned ds revision. Refused here, where the error names the
        # cause, rather than in the Linux branch's protobuf-c lookup.
        print("build_libds_tarball: DS builds no macOS tarball.\n"
              "  DS commits to repeatable builds and cannot hold macOS to that:\n"
              "  the toolchain ships with the OS and its SDK is not an\n"
              "  independently versioned artifact. A macOS build is a downstream\n"
              "  packaging of a pinned ds revision, without that guarantee.",
              file=sys.stderr)
        return 2
    # ── THE VENDORED PATH IS OS-INDEPENDENT, AND IS CHECKED FIRST ───────────
    #
    # Every release row links the pinned set. The values below read from the
    # vendored store, which has one shape on every platform; what differs per
    # OS is where its ports live, and that stays in the per-OS arms.
    #
    # No fallback if a prefix is missing: `vendor.prefixes` refuses. A tarball
    # built against the system RE2 looks like a correct one.
    vendored = _vendored()
    if vendored:
        # `re2=stub` LINKS NO RE2, AND MUST NOT FOLD ONE IN.
        #
        # `vendor.link_flags()` resolves `pkg-config --static --libs re2`, RE2
        # and some forty Abseil archives, whichever projection is built. On a
        # stub build `split_link_flags` would call that closure "ours" and
        # `_fold_in_vendored` would merge it into `libds.a`: a `noregex`
        # archive carrying the engine and RE2's redistribution obligation.
        # `scripts/release/notices_check.py` reads the artifact for it.
        #
        # protobuf-c ships as its own `lib/libprotobuf-c.a`, not folded, and
        # every configuration links it.
        #
        # `-lpthread` is added on every target and removed from the assembled
        # line for wasm32 by `strip_thread_requests`, which says why.
        if re2 == "stub":
            smoke_libs = ["-lpthread", "-lm"]
        else:
            smoke_libs = vendor.link_flags() + ["-lpthread", "-lm"]
        default_extra = vendor.cflags()
        libprotobuf_c = vendor.libprotobuf_c()

    if osname == "Linux":
        plat = "linux"
        if not vendored:
            smoke_libs = ["-lre2", "-lpthread", "-lm"]
            default_extra = ""
            libprotobuf_c = _find_libprotobuf_c()
    elif osname == "OpenBSD":
        # Ports install under /usr/local, never /usr, so the Linux branch's
        # `find /usr/lib` returns nothing here, and the headers need an
        # explicit -I. `cc` is clang from base, and pthreads are a real
        # library. -L/usr/local/lib: without it the link fails with `ld:
        # error: unable to find library -lre2` with the package installed, and
        # with it lld resolves the bare `-l` against the versioned
        # libre2.so.4.0 OpenBSD packages ship.
        plat = "openbsd"
        if not vendored:
            smoke_libs = ["-L/usr/local/lib", "-lre2", "-lpthread", "-lm"]
            default_extra = "-I/usr/local/include"
            libprotobuf_c = _find_libprotobuf_c("/usr/local/lib")
    elif osname == "FreeBSD":
        # Ports live in /usr/local, OpenBSD's prefix, so this arm is the
        # OpenBSD one with another `plat`. `cc` is clang from base. `uname -m`
        # says `arm64`, which the arch table below maps through unchanged.
        # -L/usr/local/lib because the base linker does not search the ports
        # prefix.
        plat = "freebsd"
        if not vendored:
            smoke_libs = ["-L/usr/local/lib", "-lre2", "-lpthread", "-lm"]
            default_extra = "-I/usr/local/include"
            libprotobuf_c = _find_libprotobuf_c("/usr/local/lib")
    elif osname == "NetBSD":
        # pkgsrc lives under /usr/pkg, a third prefix. NetBSD's base linker
        # does not search /usr/pkg/lib, so the link needs -L/usr/pkg/lib as
        # well as default_extra's -I, which reaches the compiles only (RE2 is
        # the first `-l` here from pkgsrc; libprotobuf-c is named by absolute
        # path). -Wl,-R as well: NetBSD's ld.elf_so does not search
        # /usr/pkg/lib either, and the smoke gate runs what it links, so -L
        # alone links and then fails at exec with `Shared object
        # "libre2.so.11" not found`.
        # BSD ar's `D` modifier, "use zero for timestamps and UIDs/GIDs":
        # NetBSD's ar is not deterministic by default.
        ar_flags = "rcsD"
        plat = "netbsd"
        if not vendored:
            smoke_libs = ["-L/usr/pkg/lib", "-Wl,-R/usr/pkg/lib",
                          "-lre2", "-lpthread", "-lm"]
            default_extra = "-I/usr/pkg/include -L/usr/pkg/lib"
            libprotobuf_c = _find_libprotobuf_c("/usr/pkg/lib")
        # NetBSD's uname -m is the PORT, not the cpu: this machine reports
        # `evbarm`, and only uname -p says `aarch64`. platform.machine() is
        # uname -m, so the arch table below would pass `evbarm` straight through
        # and name the artifact ds-libds-<v>-netbsd-evbarm.tar.gz — a triple that
        # tells an integrator nothing about which cpu it runs on, and that no
        # other row in the matrix would match. Every other platform here agrees
        # with itself; NetBSD is the one that does not.
        #
        # platform.processor() shells out to `uname -p` and returns '' if that
        # fails. Falling back to `arch` would then quietly resurrect `evbarm` in
        # the artifact name — a wrong tarball that builds, links, runs and ships.
        # Refusing to guess is the only safe behaviour.
        arch = platform.processor()
        if not arch:
            print("error: NetBSD reports no cpu from `uname -p`; refusing to "
                  "name the artifact from `uname -m`, which is the port "
                  "(evbarm), not the architecture", file=sys.stderr)
            return 1
    else:
        print(f"error: unsupported OS {osname!r}", file=sys.stderr)
        return 1

    # `riscv64` -> `rv64gc` (RV64ISA1). The rule the rename set is that riscv64
    # names a MACHINE and rv64gc names WHAT WE COMPILE FOR, so caps tokens,
    # image tags and `uname` keep the first while shipped artifact names take
    # the second. This table is where a shipped name is decided, so this is
    # where the rule has to be applied. Every consumer says rv64gc —
    # release.build's `makes`, both gate lanes, `ci/rv64_tarball.py`'s TRIPLE —
    # and a mismatch here cannot fail early: the build has to finish before
    # anybody asks for the artifact by name. The test beside it guards that.
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "amd64",
            "amd64": "amd64", "riscv64": "rv64gc"}.get(arch, arch)

    cc = os.environ.get("CC", "cc")
    # `c++`, not `g++`: this script runs on five platforms and two of them
    # (Darwin, OpenBSD) are clang-only and have no `g++` at all. `c++` is the
    # generic driver name everywhere, which is the same reason CC defaults to
    # `cc` here while libds.build's ParamDefault says `gcc`.
    cxx = os.environ.get("CXX", "c++")
    ld = os.environ.get("LD", "ld")
    ar = os.environ.get("AR", "ar")
    # STRIP follows the CC/AR/LD idiom — the row names its own toolchain — but
    # DEFAULTS BY TARGET rather than to `strip`, because the wasm rows' binutils
    # cannot read a wasm object at all. emsdk ships `emstrip`, a thin llvm-strip
    # wrapper, and reaching it through DS_TARGET keeps the two wasm rules from
    # having to carry an Env line each for a value derivable from what they
    # already declare.
    binutils = CROSS_BINUTILS.get(target, "")
    strip = os.environ.get("STRIP") or ("emstrip" if target == "wasm32"
                                        else f"{binutils}strip")
    extra = os.environ.get("EXTRA_CFLAGS", default_extra)
    dist = Path(dist_arg or os.environ.get("DIST_DIR") or (REPO / "out"))
    if not dist.is_absolute():
        dist = REPO / dist
    dist.mkdir(parents=True, exist_ok=True)

    if plat == "linux":
        triple_out = subprocess.run([cc, "-dumpmachine"], capture_output=True, text=True).stdout
        plat = "linux-musl" if "musl" in triple_out else "linux-glibc"
    triple = f"{plat}-{arch}"

    if target == "wasm32":
        # `emscripten-wasm32`, not `wasm-wasm32` and not a bare `wasm32`: the
        # other rows are <platform>-<arch> and this keeps that shape honestly —
        # Emscripten is the platform and ABI, wasm32 the architecture. The netbsd
        # row records the cost of getting this wrong the other way, naming a
        # kernel port where every other row names an architecture.
        #
        # AND THE CONFIGURATION IS IN THE NAME, ON BOTH, which the five native
        # rows do not need because they are all regex-enabled. Here two assets
        # differ in what they CONTAIN, and a consumer picks by filename. A bare
        # `emscripten-wasm32` alongside `…-regex` would make the plain name the
        # one that silently rejects `~` at compile time — the kind of default
        # nobody discovers until a rule does not compile. Neither is default.
        triple = f"emscripten-wasm32-{'regex' if re2 == 're2' else 'noregex'}"
    elif target in CROSS_TRIPLE:
        # Declared, as wasm32's is: this host's uname and `cc -dumpmachine`
        # are amd64 glibc.
        triple, arch = CROSS_TRIPLE[target], CROSS_ARCH[target]
    elif target:
        print(f"error: DS_TARGET={target!r} is no target this script builds "
              f"(wasm32, {', '.join(CROSS_TRIPLE)})", file=sys.stderr)
        return 1

    print(f"=== libds native tarball: {triple}, release {rel}, build {build_v} ===", flush=True)
    print(f"    CC={cc}  CXX={cxx}  LD={ld}  AR={ar}\n    EXTRA_CFLAGS={extra}\n"
          f"    HARDEN={harden}  HARDEN_CFI={harden_cfi}\n"
          f"    libprotobuf-c.a={libprotobuf_c}", flush=True)

    if not libprotobuf_c or not Path(libprotobuf_c).is_file():
        print(f"error: libprotobuf-c.a not found ({libprotobuf_c or 'nowhere under /usr'})",
              file=sys.stderr)
        if not vendored:
            # Name the decision, not only the missing file: every release row
            # is vendored, so an unvendored build here has not said which set
            # it wants.
            print(
                "\n  DS_VENDORED is unset, and every release row is vendored. The\n"
                "  pinned set is the answer here, not a package manager.\n"
                "\n"
                "  Build through release.build, whose rows build the set and set\n"
                "  the switch together.\n"
                "\n"
                "  A bare `DS_VENDORED=1` needs this lineage's prefixes already installed\n"
                "  under the store; `vendor.prefixes()` refuses rather than falling back.",
                file=sys.stderr)
            if plat.startswith("linux"):
                print(
                    "\n  On linux the build images carry no libprotobuf-c-dev or\n"
                    "  protobuf-c-dev, so a release build links only the pinned set.",
                    file=sys.stderr)
        return 1

    # THE ROW'S ARCHIVE, FROM THE GRAPH. A release row's step names the
    # libds.a release.build built for it from libds.build's units, on this
    # host, with this row's toolchain, hardening and version
    # (`.build/libds-release/<triple>/libds.a`), and this script packs it. It
    # builds none: every libds DS builds is libds.build's, and a step that
    # names no archive is refused rather than given one.
    archive = os.environ.get("DS_LIBDS_ARCHIVE", "").strip()
    if not archive:
        print("error: DS_LIBDS_ARCHIVE is unset. This script packs the row's "
              "libds.a, which release.build builds from libds.build and names "
              "there; it builds none.", file=sys.stderr)
        return 1
    if not Path(archive).is_file():
        print(f"error: DS_LIBDS_ARCHIVE names {archive}, which is not there. "
              f"The step reads its row's archive, so build-unit should have "
              f"built it first.", file=sys.stderr)
        return 1
    print(f"--- libds.a: the row's archive, {archive} ---", flush=True)
    carried = debug_checks_in(Path(archive))
    if carried:
        print(f"error: {archive} carries the engine's DS_DEBUG-only checks "
              f"({', '.join(carried)}), which run at every pump and cost more "
              f"than linear in the facts held. They compile under "
              f"DS_DEBUG alone: a release row passes no `-D debug_checks`.",
              file=sys.stderr)
        return 1
    shutil.copy(archive, "libds.a")

    if vendored and re2 != "stub":
        smoke_libs = _fold_in_vendored(Path("libds.a"), ar, ar_flags, smoke_libs)
        # The folded RE2 and Abseil take DS-private names, so an
        # integrator's own copies link beside them. Not on wasm32: emsdk's
        # llvm-objcopy cannot rename a symbol in a wasm object.
        if target != "wasm32":
            nm = os.environ.get("NM", f"{binutils}nm")
            objcopy = os.environ.get("OBJCOPY", f"{binutils}objcopy")
            n = vendor_private.privatise(Path("libds.a"), nm, objcopy)
            buildlib.sh(ar, "s", "libds.a")
            print(f"--- {n} RE2/Abseil symbol(s) made private ({vendor_private.PREFIX}*) "
                  f"---", flush=True)
    elif vendored:
        # NOTHING TO FOLD: a stub build compiles no `ds_re2.cc`, so it has no
        # RE2 symbols for `_fold_in_vendored` to satisfy, and that function
        # refuses an empty set.
        print("--- re2=stub: no vendored archive to fold ---", flush=True)

    # AFTER the fold, so it sees the residue `_fold_in_vendored` hands back,
    # where `pkg-config`'s `-pthread` survives, and so one list reaches the
    # link and `PROVENANCE.txt`'s `[link]`.
    smoke_libs = strip_thread_requests(target, smoke_libs)

    # Two steps: engine_smoke_link.c is C and is compiled by the C compiler,
    # while libds.a contains C++ objects and is linked by the C++ driver, which
    # brings its own runtime and unwinder.
    #
    # THE LINK AN INTEGRATOR MAKES: `libds.a`, then the `libprotobuf-c.a` this
    # tarball ships as `lib/libprotobuf-c.a`, then the platform residue. The
    # archive is the one staged below, not `smoke_libs`, so PROVENANCE.txt's
    # `[link]` names only the platform's libraries.
    print("--- smoke-link gate ---", flush=True)
    buildlib.sh(cc, "-c", "-O0", "-Wall", "-Iruntime/include",
                "-o", ".engine_smoke_link.o",
                "runtime/tests/registry_smoke/engine_smoke_link.c")
    if target == "wasm32":
        # THE GATE RUNS on wasm32 too: linking shows no symbol dangles, and
        # only running shows the archive works. A wasm module is not
        # executable by the host, so `em++` emits JS and wasm and node runs it.
        # emsdk brings its own node, which ds-build puts on PATH.
        buildlib.sh(cxx, "-o", ".engine_smoke_link.js", ".engine_smoke_link.o",
                    "libds.a", libprotobuf_c, *smoke_libs)
        buildlib.sh("node", ".engine_smoke_link.js")
        for leftover in (".engine_smoke_link.js", ".engine_smoke_link.wasm"):
            Path(leftover).unlink(missing_ok=True)
    else:
        buildlib.sh(cxx, "-o", ".engine_smoke_link", ".engine_smoke_link.o",
                    "libds.a", libprotobuf_c, *smoke_libs)
        buildlib.sh(*cross_runner(target), "./.engine_smoke_link")
        Path(".engine_smoke_link").unlink(missing_ok=True)
    Path(".engine_smoke_link.o").unlink(missing_ok=True)

    # bin/dsc. Only from the pinned set: an unvendored build would link the
    # image's RE2, and ds-build has none, so a row that ships the compiler
    # refuses to ship one any other way. mercury.build links it for this row
    # and the step names it in DS_RELEASE_DSC.
    dsc_bin: Path | None = None
    if triple in release_dsc.ROWS_WITHOUT_DSC:
        print(f"--- no bin/dsc for {triple} — "
              f"{release_dsc.ROWS_WITHOUT_DSC[triple]} ---", flush=True)
    elif not vendored or re2 == "stub":
        print(f"error: {triple} ships bin/dsc, which links the PINNED RE2 "
              f"(DS_VENDORED=1, re2=re2); this build is "
              f"vendored={vendored}, re2={re2}. Name the row in "
              f"release_dsc.ROWS_WITHOUT_DSC with its reason, or build it "
              f"vendored.",
              file=sys.stderr)
        return 1
    else:
        # `build_v`, the version this libds.a was built with, and not the
        # tarball's name: a release-row test names the tarball
        # `<VERSION>+relarchgate` while libds.a embeds `<VERSION>.<sha>`.
        dsc_bin = release_dsc.take(build_v)

    stage_name = f"ds-libds-{rel}-{triple}"
    stage = dist / stage_name
    print(f"--- stage {stage} ---", flush=True)
    shutil.rmtree(stage, ignore_errors=True)
    (stage / "include" / "internal" / "rfcs").mkdir(parents=True, exist_ok=True)
    (stage / "lib").mkdir(parents=True, exist_ok=True)
    shutil.copy("runtime/include/libds.h", stage / "include")
    shutil.copy("libds.a", stage / "lib")
    shutil.copy(libprotobuf_c, stage / "lib" / "libprotobuf-c.a")
    shutil.copy("runtime/src/libds/sha256.h", stage / "include" / "internal" / "sha256.h")
    shutil.copy("runtime/src/libds/rfcs/rfcs.h", stage / "include" / "internal" / "rfcs" / "rfcs.h")
    # atoms.h, which rfcs.h includes: the DS_ATOM_* field numbers its API takes,
    # generated from the atom registry. Without it the shipped rfcs.h does not
    # compile.
    shutil.copy("runtime/src/libds/rfcs/atoms.h", stage / "include" / "internal" / "rfcs" / "atoms.h")
    # ds_re2.h, so a host linking libds's RE2 seam (the browser playground over
    # the wasm32 regex archive) declares ds_re2_* from the archive it links
    # rather than copying declarations out of the source bundle. Every row: the stub
    # build defines the same symbols, each reporting that no pattern compiles.
    shutil.copy("runtime/src/libds/ds_re2.h", stage / "include" / "internal" / "ds_re2.h")
    if dsc_bin is not None:
        (stage / "bin").mkdir(parents=True, exist_ok=True)
        shutil.copy2(dsc_bin, stage / "bin" / "dsc")
        # THE STANDARD LIBRARY THE COMPILER SHIPS WITH ([LIMP.3.3.1]),
        # at `share/ds/stdlib`, where `dsc` looks beside its own binary
        # (`<bin>/../share/ds/stdlib`). With it, `import units.si` resolves
        # for an integrator who passes no `-L`. Only beside a
        # `dsc`: a row that ships no compiler has nothing to resolve them.
        shutil.copytree("stdlib", stage / "share" / "ds" / "stdlib")
    # THE NOTICES. RE2 is BSD-3-Clause and its second condition binds binary
    # redistribution, which a notice in a source tree the recipient never
    # receives does not satisfy, and the fold puts RE2 and Abseil into
    # libds.a, so every tarball is such a redistribution.
    #
    # Every configuration carries protobuf-c and owes its notice. A notice for
    # a component that is absent is its own inaccuracy, so the noregex archive
    # ships the notices without RE2's and Abseil's sections, and a row that
    # ships no compiler drops bin/dsc's three Mercury sections. PROVENANCE.txt
    # records the re2 configuration beside them. notices_check fails both ways.
    import notices_check
    # emnapi and Emscripten are in the wasm tools package's two linked programs,
    # never in a libds tarball: libds.a is an archive, linked by no one here.
    # The docs' font is in the docs tarball alone.
    absent: set[str] = (set(notices_check.WASM_TOOLS_COMPONENTS)
                        | set(notices_check.DOCS_COMPONENTS))
    if re2 == "stub":
        absent |= {"RE2", "Abseil"}
    if dsc_bin is None:
        absent |= set(notices_check.DSC_COMPONENTS)
    (stage / "THIRD_PARTY_NOTICES.md").write_text(
        notices_check.strip_sections(
            Path("THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8"), absent),
        encoding="utf-8")
    # PROVENANCE.txt: the pins this tarball was built with, in the artifact
    # itself. Observed from this container, through the `tool_identity` the
    # content-addressed store keys on, so it is the string that decided
    # whether a cached archive could be reused.
    # `build_v`, resolved and logged above, not a second call to ds_version():
    # two derivations could disagree when a build straddles a commit.
    # `smoke_libs` is the residue here: when vendored, `_fold_in_vendored`
    # returned the platform's flags and dropped the archives it folded in, so
    # the file carries the line this row's own gate linked and ran with.
    # A row that sets no CFI asks its own compiler whether it could, so
    # hardening_check can name an exemption the toolchain has outgrown. Not on
    # wasm32, whose objects are not ELF and which has no CFI to ask about.
    cfi_probe = None
    if not harden_cfi and target != "wasm32":
        cfi_probe = provenance.cfi_probe(cc, hardening_check.ROW_MACHINE.get(arch, arch),
                                         REPO)
        print(f"--- CFI probe: {cfi_probe} ---", flush=True)
    provenance.write(stage, rel, triple, build_v, link_flags=smoke_libs,
                     harden=harden, harden_cfi=harden_cfi, cfi_probe=cfi_probe)

    # Reproducible: normalised mtimes and ownership, and a gzip header that
    # carries the build's epoch rather than the wall clock.
    # TWO TARBALLS FROM ONE STAGE: the debug pack first, while lib/libds.a
    # still carries its DWARF, then the primary from the same tree with a
    # stripped copy in place. The pair differs only in the archive: same
    # header, same notices, same PROVENANCE.txt, same commit. Symbols that
    # cannot be shown to belong to a build give wrong answers to a debugger.
    #
    # A separate debug file (`.gnu_debuglink`, build-id lookup) is resolved by
    # the debugger against an executable or shared object. A `.a` is never
    # loaded by a debugger: the consumer's linker copies debug info out of its
    # members. So for a static library the debug pack is the unstripped
    # archive.
    debug_tarball = dist / f"{stage_name}-debug.tar.gz"
    buildlib.reproducible_tar(debug_tarball, stage, stage_name)

    # `--strip-debug`, never `--strip-all` or `--strip-unneeded`. A static
    # archive's symbol table is what the consumer's linker resolves against;
    # `--strip-debug` drops the DWARF sections and keeps the symbols.
    #
    # `-D` ON NETBSD. Its GNU strip rewrites every member header it touches
    # with the time and the caller's uid/gid unless told not to (`-U` is its
    # default), undoing `ar rcsD`. The other rows' tools are deterministic.
    print(f"--- strip lib/libds.a for the primary tarball ({strip}) ---", flush=True)
    staged_archive = stage / "lib" / "libds.a"
    before = staged_archive.stat().st_size
    strip_flags = ["-D"] if plat == "netbsd" else []
    buildlib.sh(strip, *strip_flags, "--strip-debug", str(staged_archive))
    after = staged_archive.stat().st_size
    print(f"    {before} -> {after} bytes ({before - after} of debug info removed)",
          flush=True)
    if after >= before:
        print(f"error: {strip} --strip-debug removed nothing from lib/libds.a "
              f"({before} -> {after}). Either the archive was already stripped — "
              f"in which case the debug pack beside it is empty of symbols and "
              f"the pair is a lie — or {strip} does not understand this target's "
              f"objects. Refusing to ship a pair whose halves are identical.",
              file=sys.stderr)
        return 1

    # bin/dsc the same way, for the same pairing: the debug pack took the
    # unstripped copy above, and the primary's is stripped in place.
    if dsc_bin is not None:
        release_dsc.strip_into(dsc_bin, stage / "bin" / "dsc", strip)

    tarball = dist / f"{stage_name}.tar.gz"
    buildlib.reproducible_tar(tarball, stage, stage_name)
    shutil.rmtree(stage, ignore_errors=True)

    # Report where it ACTUALLY went. This said "out/" unconditionally, which was
    # true only for the default; under release.build it wrote to builds/ while
    # announcing out/, so the log agreed with the wrong mental model.
    print(f"\n=== artifact ({triple}) ===\n==> {tarball.relative_to(REPO)} "
          f"({tarball.stat().st_size} bytes)\n"
          f"==> {debug_tarball.relative_to(REPO)} "
          f"({debug_tarball.stat().st_size} bytes, debug pack)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
