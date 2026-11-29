#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""The release `dsc`: linked once per row by the graph, read back, shipped stripped.

The Mercury compiler ships in two places: `bin/dsc` in the native libds
tarballs (`scripts/release/build_libds_tarball.py`) and `pyds/bin/dsc` inside
the pyds wheels (`buildlib.pip_wheel_pyds`). Each takes the one binary
release.build links for its platform: fully static per Linux architecture, so the
glibc and the musl tarball and the wheel of one architecture ship the same
`dsc`, and against its C library on NetBSD. There is one statement here of
what makes it shippable.

Two halves, as the graph needs them:

* **Step drivers**, run by release.build's `mercury-release-*` steps on the row's own
  host: `cc` runs a foreign unit's compile with its output directory made,
  `re2` compiles RE2's shim against the PINNED headers, and `link` runs the
  static `mmc --make` with the pinned archives. The vendored prefixes are
  content-addressed paths, known only in the row's container
  (`scripts/vendor/vendor.py`), so the graph states each command and these add the
  pinned half to it. Per-row steps, not one step under a parameter, because
  one release graph builds every row and a `-D` has one value for all of
  them.
* **The consumer's checks** (`take`): the binary the graph named is there,
  loads nothing a recipient lacks, says the version the libds.a beside it
  embeds, and compiles a program.

The version a release `dsc` carries is mercury.build's `ds.version.m`, the
provenance form `scripts/build/ds-version.py` derives at the commit; libds.a's is
the same derivation at the same commit, and `take` holds the two equal.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402
import buildlib
import vendor

REPO = Path(__file__).resolve().parents[2]

# The step names the binary its row ships, by root-relative path
# (release.build's tarball and wheel rows).
DSC_ENV = "DS_RELEASE_DSC"

# The rows that ship no `dsc`, in their tarball or their wheel, each with the
# reason. Every row ships it unless NAMED here, the
# `_ROWS_WITHOUT_A_DEBUG_PACK` pattern: an exclusion has to be written down to
# exist, and a row that should ship the compiler and does not fails the release
# gate rather than going quietly without. Here rather than beside the tarball's
# recipe because the
# wheels read it too (`buildlib._pyds_dsc_and_notices`), and every wheel step
# reads this file.
ROWS_WITHOUT_DSC: dict[str, str] = {
    "emscripten-wasm32-regex": "a wasm archive is linked into a module, not "
                               "run; the compiler for a host belongs to the "
                               "native rows",
    "linux-glibc-armv6hf": "a device row: the Pi Zero runs what an author "
                           "compiled on another machine, since a .dsc does "
                           "not depend on the machine",
}

# What a `dsc` linked against its C library (`link --c-library`, the NetBSD
# row) may still load at run time: the C library family, which every system of
# its platform has (NetBSD's `libc.so.12`, `libm.so.0`). `libexecinfo` is
# NetBSD's `backtrace(3)`, which Mercury's runtime links there; it is in the
# `base` set beside `libc.so.12` (`/etc/mtree/set.base`, NetBSD 11.0), so
# every NetBSD has it too. Anything else -- a libre2, Mercury's own libraries,
# a libstdc++, which `link` links statically -- is refused: a dependency the
# recipient may not have, or one the link was meant to fold in.
_ALLOWED_NEEDED = re.compile(
    r"^(libc|libm|libpthread|libdl|librt|libexecinfo)\.so\.\d+$"
    r"|^ld-linux[-\w.]*\.so\.\d+$")

# The two `link` modes, one per row of release.build's `MercuryRelease`, each
# named so the table says which a row takes.
_LINK_MODES = ("--fully-static", "--c-library")

# THE FULLY STATIC MODE: one `dsc` per Linux
# architecture, linked in ds-musl with `-static`, so it has no NEEDED entries
# and no program interpreter at all and runs on any Linux of its architecture,
# glibc or musl. It ships in both libds tarballs of the architecture and in its
# pyds wheel. A step links it with `link --fully-static`, and a row that ships it
# sets this to `1` so `take` holds it to "no NEEDED at all" rather than "the C
# library only".
STATIC_ENV = "DS_RELEASE_DSC_FULLY_STATIC"


def _link_order(flags: list[str], ours: list[Path]) -> list[Path]:
    """`ours` in the LINK order pkg-config gave, duplicates kept.

    `vendor.split_link_flags` returns the vendored archives sorted: it feeds
    `ar` for the fold, where one archive with an index makes order meaningless
    and a stable order makes the bytes reproduce. A link has no index across
    archives. The linker takes each in turn and only what is already wanted,
    so `libabsl_*` sorted ahead of `libre2.a` would leave every Abseil symbol
    RE2 needs unresolved. pkg-config's own order is topological and repeats a
    library where the order needs it twice, so it is followed as given,
    repeats and all.
    """
    by_name = {p.name: p for p in ours}
    out: list[Path] = []
    for f in flags:
        if f.startswith("-l") and f"lib{f[2:]}.a" in by_name:
            out.append(by_name[f"lib{f[2:]}.a"])
        elif f.endswith(".a") and Path(f).name in by_name:
            out.append(by_name[Path(f).name])
    missing = set(ours) - set(out)
    if missing:
        raise SystemExit(f"release_dsc: archives the link line resolved but whose "
                         f"place in it was not found: {sorted(map(str, missing))}")
    return out


def _pinned() -> None:
    """Refuse an unvendored build: it would compile and link the image's RE2,
    and ds-build has none on purpose."""
    if not vendor.enabled():
        raise SystemExit("release_dsc: the release dsc links the PINNED RE2, "
                         "and this build is not vendored (DS_VENDORED unset)")


def _out_dir(command: list[str]) -> None:
    """Create the directory a compile's `-o` names.

    A step placed on a row's host runs in that host's run tree, where nothing
    has made `.build/mdsc-release/<arch>/foreign/` yet, and build-unit does not
    make an output's directory for a remote step. A compiler does not either,
    and fails with `can't create ...: No such file or directory`. Steps that
    run a script make their own; these run a compiler, so this does it for
    them.
    """
    if "-o" not in command[:-1]:
        raise SystemExit(f"release_dsc: no `-o` in {command}")
    Path(command[command.index("-o") + 1]).parent.mkdir(parents=True, exist_ok=True)


def cc(command: list[str]) -> int:
    """`cc <compile argv>`: run the graph's compile of one foreign unit on the
    row's host, its output directory made first."""
    if not command:
        raise SystemExit("release_dsc cc: no compile command")
    _out_dir(command)
    buildlib.sh(*command)
    return 0


def re2(command: list[str]) -> int:
    """`re2 <compile argv>`: run the graph's compile of `ds_re2.cc` with the
    pinned RE2 and Abseil headers, so the shim agrees with the archives `link`
    names and the image's own RE2 stays off the line."""
    _pinned()
    if not command:
        raise SystemExit("release_dsc re2: no compile command")
    _out_dir(command)
    buildlib.sh(command[0], *vendor.cflags().split(), *command[1:])
    return 0


def _musl_toolchain() -> None:
    """Refuse a fully static link outside a musl toolchain.

    glibc's static libc still dlopens its NSS modules for a name lookup, so a
    `-static` glibc binary is not one: it needs the glibc it was linked against
    at run time and says nothing of it in NEEDED. Only musl links truly static,
    which is why the static `dsc` is ds-musl's.
    """
    machine = subprocess.run(["gcc", "-dumpmachine"], capture_output=True,
                             text=True, check=True).stdout.strip()
    if not machine.endswith("-musl"):
        raise SystemExit(f"release_dsc: a fully static dsc links against musl, "
                         f"and this gcc targets {machine!r}. Link it in ds-musl.")


def with_jobs(command: list[str], jobs: int) -> list[str]:
    """`mmc --make ...` with `--jobs <jobs>` after `--make`.

    `mmc --make` compiles one module at a time unless told otherwise. The
    count is the host's, `vendor.build_jobs()`: the cores, capped by memory so
    a small board keeps answering ssh. It is added here, on the host, so no
    step's argv and no step key moves.
    """
    if command[:2] != ["mmc", "--make"] or "--jobs" in command:
        raise SystemExit(f"release_dsc: expected `mmc --make ...` with no "
                         f"--jobs of its own, got {command}")
    return [*command[:2], "--jobs", str(max(1, jobs)), *command[2:]]


def link(workdir: str, out: str, command: list[str],
         fully_static: bool = False) -> int:
    """`link --fully-static|--c-library <workdir> <out> mmc --make ... <program>`:
    the graph's static link, with the pinned archives, libstdc++ and the
    platform's libraries put where `mmc` places them, then the binary moved to
    `out`.

    `--fully-static` adds the C library to what is linked in (`-static`), and
    holds the result to no NEEDED entry and no program interpreter
    (`needed`). It is refused outside a musl toolchain (`_musl_toolchain`).
    `--c-library` leaves the C library shared and holds the result to it
    alone.

    HOW THEY REACH THE LINKER. An archive must follow the objects that need
    it. `--ld-flags` is placed before the objects, and `--ld-libflags` is for
    linking a shared library: for an executable mmc does not use it at all.
    So each archive is a
    `--link-object` (mmc appends those after the program's objects, in order),
    libstdc++ is its own static archive the same way, and a platform `-lX` is a
    `--library`. They go in just before the program, the argv's last word.

    `--no-strip` is the graph's: the strip belongs to `strip_into`, which
    refuses a strip that removes nothing, as a binary linked stripped would.
    """
    _pinned()
    if len(command) < 3 or command[:2] != ["mmc", "--make"]:
        raise SystemExit(f"release_dsc link: expected `mmc --make ... <program>`, "
                         f"got {command}")
    if fully_static:
        _musl_toolchain()
    flags = vendor.link_flags()
    ours, rest = vendor.split_link_flags(flags)
    if not ours:
        raise SystemExit("release_dsc: the pinned link line names none of our "
                         "archives, so dsc would link nothing for RE2")
    stdcxx = subprocess.run(["g++", "-print-file-name=libstdc++.a"],
                            capture_output=True, text=True, check=True).stdout.strip()
    if not os.path.isabs(stdcxx):
        raise SystemExit(f"release_dsc: g++ knows no libstdc++.a ({stdcxx!r}); "
                         f"a release dsc links it statically")
    pinned: list[str] = []
    for a in _link_order(flags, ours):
        pinned += ["--link-object", str(a)]
    pinned += ["--link-object", stdcxx]
    for f in rest:
        pinned += ["--library", f[2:]] if f.startswith("-l") else ["--ld-flags", f]
    if fully_static:
        # A mode flag, so its place before the objects is right for it, unlike
        # an archive's.
        pinned += ["--ld-flags", "-static"]

    program = command[-1]
    target = (REPO / out).resolve()
    here = (REPO / workdir).resolve()
    how = "fully static" if fully_static else "static"
    command = with_jobs(command, vendor.build_jobs())
    print(f"--- link {program} in {workdir} ({how}, pinned RE2, "
          f"{command[3]} jobs) ---", flush=True)
    buildlib.sh(*command[:-1], *pinned, program, cwd=str(here))
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(here / program), target)
    print(f"    NEEDED: {needed(target, fully_static)} -- "
          f"{_needed_claim(fully_static)}", flush=True)
    return 0


def _needed_claim(fully_static: bool) -> str:
    return "none at all" if fully_static else "the C library only"


def needed(binary: Path, fully_static: bool = False) -> list[str]:
    """`binary`'s NEEDED entries, refusing any a recipient would not have.

    READ THE BINARY, not the recipe: `--mercury-linkage static` and the
    archive paths are what was asked for, and NEEDED is what was produced.

    `fully_static` refuses every NEEDED entry, and a program interpreter: a
    binary that still names `ld-musl` or `ld-linux` there is dynamically
    loaded whatever it links, and starts only where that loader is.
    """
    dyn = subprocess.run(["readelf", "-d", str(binary)], capture_output=True,
                         text=True, check=True).stdout
    found = re.findall(r"\(NEEDED\)\s+Shared library: \[([^\]]+)\]", dyn)
    if fully_static:
        segments = subprocess.run(["readelf", "-l", str(binary)],
                                  capture_output=True, text=True,
                                  check=True).stdout
        interp = re.findall(r"Requesting program interpreter: ([^\]]+)\]",
                            segments)
        if found or interp:
            raise SystemExit(f"release_dsc: {binary} is not fully static "
                             f"(NEEDED: {found}, interpreter: {interp}). It "
                             f"ships in the glibc and the musl rows of its "
                             f"architecture alike, so it may load nothing.")
        return found
    stray = [n for n in found if not _ALLOWED_NEEDED.match(n)]
    if stray:
        raise SystemExit(f"release_dsc: {binary} still loads {stray} at run time "
                         f"(NEEDED: {found}). A recipient has none of this "
                         f"image's libraries, so it would ship and not start.")
    return found


def take(version: str) -> Path:
    """The `dsc` the graph linked for this row, proven to run where it ships.

    The step names it in `DS_RELEASE_DSC` and reads it, so this row cannot
    take another row's binary or build one of its own.
    """
    named = os.environ.get(DSC_ENV, "").strip()
    if not named:
        raise SystemExit(f"release_dsc: {DSC_ENV} is unset. A row that ships dsc "
                         f"reads mercury.build's binary for its arch and names it "
                         f"there (runtime/docker/release.build).")
    binary = (REPO / named).resolve()
    if not binary.is_file():
        raise SystemExit(f"release_dsc: {DSC_ENV} names {named}, which is not here")
    fully_static = _fully_static_row()
    work = REPO / ".build" / "release-dsc"
    work.mkdir(parents=True, exist_ok=True)
    print(f"--- dsc {named} ---", flush=True)
    print(f"    NEEDED: {needed(binary, fully_static)} -- "
          f"{_needed_claim(fully_static)}", flush=True)

    # RUN IT, on a program, the way a recipient will: a version other than the
    # one the libds beside it embeds would be refused by that libds when it
    # loads the output ([LDET.1.10]), and a binary that starts but cannot
    # compile is not a compiler.
    #
    # Equality, not containment -- `0.13.1` is inside `0.13.10`.
    got = subprocess.run([str(binary), "--version"], capture_output=True,
                         text=True, check=True).stdout.strip()
    if got != f"dsc {version}":
        raise SystemExit(f"release_dsc: `dsc --version` says {got!r}; the "
                         f"libds.a it ships beside embeds {version!r}")
    src = work / "smoke_release.ds"
    src.write_text('use default\n\n'
                   'schema Trig scope logical:\n    v: Int key\n\n'
                   'rule r:\n    Trig\n->\n    log info "ok"\n', encoding="utf-8")
    artefact = work / "smoke_release.dsc"
    buildlib.sh(str(binary), "compile", str(src), "-o", str(artefact))
    if artefact.stat().st_size == 0:
        raise SystemExit("release_dsc: `dsc compile` wrote an empty artefact")
    print(f"    {got}; compiles", flush=True)
    return binary


def _fully_static_row() -> bool:
    """Whether the row ships the fully static `dsc` (`STATIC_ENV`): `1` or
    unset/empty, anything else refused, so a typo is not a quiet downgrade to
    the C-library check."""
    value = os.environ.get(STATIC_ENV, "").strip()
    if value not in ("", "1"):
        raise SystemExit(f"release_dsc: {STATIC_ENV}={value!r}; it is `1` or "
                         f"unset")
    return value == "1"


def strip_into(binary: Path, dest: Path, strip: str) -> None:
    """Copy `binary` to `dest` and `--strip-all` the copy, which must shrink.

    `--strip-all`: an EXECUTABLE resolves nothing against its own symbol table
    at run time, so what `--strip-debug` keeps for an archive is dead weight in
    a program. A strip that removes nothing means the shipped copy and the
    unstripped one are the same binary, which is refused rather than shipped.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(binary, dest)
    before = dest.stat().st_size
    buildlib.sh(strip, "--strip-all", str(dest))
    after = dest.stat().st_size
    print(f"    {dest.name} {before} -> {after} bytes", flush=True)
    if after >= before:
        raise SystemExit(f"release_dsc: {strip} --strip-all removed nothing "
                         f"from {dest} ({before} -> {after})")


def main(argv: list[str]) -> int:
    if len(argv) >= 3 and argv[1] == "cc":
        return cc(argv[2:])
    if len(argv) >= 3 and argv[1] == "re2":
        return re2(argv[2:])
    if len(argv) >= 6 and argv[1] == "link" and argv[2] in _LINK_MODES:
        return link(argv[3], argv[4], argv[5:],
                    fully_static=argv[2] == "--fully-static")
    print("usage: release_dsc.py cc <compile argv>\n"
          "       release_dsc.py re2 <compile argv>\n"
          "       release_dsc.py link --fully-static|--c-library <workdir> "
          "<out> mmc --make ... <program>",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
