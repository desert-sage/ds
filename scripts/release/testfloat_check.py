#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""[NDET.1.4]'s double-backend check, part 1: TestFloat against a row's libds.a.

    python3 scripts/release/testfloat_check.py --cc CC --libds LIBDS_A --out DIR
        [--host-cc CC] [--ar AR] [--ldlibs "-lm"] [--runner R] [--exe-suffix S]
        [--results-only] [--nm NM] [--tininess after|before] [--jobs N]
        [--row TRIPLE] [--build-only]
    python3 scripts/release/testfloat_check.py --prebuilt DIR
        [--runner R] [--tininess after|before] [--jobs N]

Builds upstream's `testfloat_gen` and `testfloat_ver` from the snapshots
vendor/source.lock pins, and DS's subject (runtime/tests/testfloat/
ds_subject.c) with CC, libds's own flags and LIBDS_A. Then, round to nearest
even, for every function a double backend's part 1 covers ([NDET.1.4]):

    testfloat_gen -level L <operands> | ds_subject F | testfloat_ver <options> F

SoftFloat, inside testfloat_ver, is the reference and testfloat_ver the
comparison, both unmodified; the subject only computes. Exit 0 only if every
function reports "no errors found", every count below balances, and both
negative fixtures are refused.

ONE DRIVER FOR EVERY ROW. CI runs it on the CI image's row (the `testfloat`
gate); each hosted release row runs it with its own compiler and its own
libds.a (release.build). What differs per row is
the arguments, never this file. The reference is built with --host-cc and
runs here; only the subject is the row's, built with --cc and started through
--runner where the row's code does not run natively (wasm32: `--cc emcc
--host-cc gcc --runner node --exe-suffix .js --results-only --ldlibs "-lm
-sNODERAWFS=1 -sEXIT_RUNTIME=1"`: NODERAWFS so the subject reads its stdin
from the descriptor itself, where emscripten's default reads a pipe
non-blocking and fails the first time it is momentarily empty, and
EXIT_RUNTIME so its stdout is flushed when it returns).

BUILT IN ONE PLACE, JUDGED IN ANOTHER, on a device row: the device compiles
nothing and holds no checkout, so the whole pipeline, reference included, is
cross-built for it. `--build-only` builds into --out and writes bundle.json
beside the programs: their paths, whether the row judges results only, and the
helpers the subject's object leaves undefined. `--prebuilt DIR` judges what is
in DIR, reading nothing else: no compiler, archive, nm or pin, so this file and
DIR are all a device needs. The results-only set is derived from the bundle's
helpers through HELPER_FUNCTIONS again, as it is from the object, so a bundle
widens it no more than an argument can.

RESULTS ONLY, on a row with no exception flags: wasm32's engines raise none,
so its doubles are judged on their values.
testfloat_gen writes its function form, SoftFloat's result and flags beside
each case's operands, and the subject reports those flags as its own
(`--flags-from-input`, ds_testfloat_io.h), so testfloat_ver judges values by
its own rules and nothing DS wrote compares. The planted fma is fed through
this path on every run, native rows included, so it is shown able to fail
where it is never the row's.

RESULTS ONLY, for a function the row's link takes from a helper ([NDET.1.4]:
the flags an operation raises are not part of its result, [LDET.3.6.2]). Where
the row has no instruction for a conversion, the compiler calls a runtime
helper for the subject's cast (on ARMv6's VFPv2, libgcc's __aeabi_l2d,
__aeabi_ul2d, __aeabi_d2lz and __aeabi_d2ulz, which keep no exception flags).
That function is judged on its values alone, every other function with its
flags. The set is derived from the row's link, never written down: the
symbols the subject's own object leaves undefined (`nm -u`), each mapped to
its function by HELPER_FUNCTIONS, the one map helper_check.py's
PART_1_LOWERED is also read from. No argument names a function to judge
results only, so the set cannot widen by hand. Every run prints the set, and
says when it is empty.

RESULTS ONLY, for an operation whose flags a row's hardware, kernel or
compiler raises otherwise than IEEE 754 while its results are IEEE's
(ROW_RESULTS_ONLY): [NDET.1.4] judges results, and no flag is observable
([LDET.3.6.2]). Each entry names its row, its operation and the cause.
`--row` names the row when the check is built; it names a row of the table or
is refused, and a bundle carries the name alone. Every run prints the
operations and their causes.

THE LEVELS. Level 2 for every
function but mulAdd, which runs at level 1 here: its level 2 is
180,795,884,544 cases, about thirty hours on amd64, and runs once on amd64
whenever ds_libm_fma's source or flags change, outside this check.

WHAT IS LEFT OUT ([NDET.1.4]). The subject skips
a case with a signalling-NaN operand: no source the language admits produces
one ([NDET.1.4], [RDSC.9.10]; formal/alloy/float_sources.als derives it from
the clause that gates each source). No census shows that the code has no
source the spec does not name. It also skips a conversion to ui32 or ui64
whose operand has no value in it, and an f64_to_i64 whose operand has no i64
value (NaN, an infinity, 2^63 and above, below -2^63), on every row. C leaves
both conversions undefined, and
[NDET.1.4] leaves out an operand DS cannot present only where it is shown
that none reaches the operation: the second and third exclusions rest on
scripts/release/f2u_census.py, which shows that no conversion to an
integer type is compiled unless declared in range, in each row's archive and
the Mercury runtime's generated C. f64_to_i32's out-of-range cases are
tested. Outside the census are the fold's RE2 and Abseil objects
(scripts/vendor/vendor.py's lineage), on no path of the operations the subject tests, with
what they leave undefined printed by part 2's helper set; `bin/dsc`, which
bundles no host floating point ([LDET.3.3a.7]) and is not the subject; and
Mercury's standard library, whose one float-to-integer call from the runtime,
`float.truncate_to_int` in ds.i64, is guarded before it is called. The
subject counts each skipped case, and this prints the counts per
function and in total, on every run
(formal/FORMAL_METHODS_ARCHITECTURE.md §12.1). The counts must balance: the
cases the generator wrote are the cases the subject tested plus those it
skipped, and the cases it tested are the cases testfloat_ver judged. If a
source is found that produces a signalling NaN, or the census refuses a
conversion, that exclusion goes from the subject and this check runs the cases
again.

THE NEGATIVE FIXTURES ([STYL.5.10.5]; formal/FORMAL_METHODS_ARCHITECTURE.md
§12.2), fed on every run:
  - the subject built a second time with its mulAdd planted wrong (`x*y + z`,
    two roundings: DS_TESTFLOAT_PLANTED_FMA), which testfloat_ver must refuse.
    A check whose build, pipeline or parsing passed over the operation under
    test would pass that one too;
  - FILTER_CASES, operands either side of each exclusion's edge, whose fate
    the subject must decide exactly as written. An exclusion that reached
    past its edge would skip cases that DS can present, and every count would
    still balance.

WHAT A PASS SAYS, AND NO MORE. That on this row, for these functions, at
these levels, in round to nearest even, every case TestFloat generates but
those counted as skipped gives SoftFloat's result and SoftFloat's exception
flags, NaN payloads and the value of an invalid conversion excepted
(testfloat_ver's defaults: `-checkNaNs` and `-checkInvInts` off). Testing,
not proof.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import signal
import subprocess
import sys
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402,F401
# `vendor_source` is imported where the build reads the pins (`_vendor_source`):
# a `--prebuilt` run judges a bundle on a device that holds no checkout, and
# reads nothing but this file and its bundle.

SOFTFLOAT = REPO / "vendor" / "softfloat"
TESTFLOAT = REPO / "vendor" / "testfloat"
SUBJECT = REPO / "runtime" / "tests" / "testfloat"
LIBDS_SRC = REPO / "runtime" / "src" / "libds"

# libds's own compile flags, the ones that decide a double's result: what
# libds.build's archive compile passes, the two equal. -g, -fPIC, warnings
# and sections decide nothing.
SUBJECT_CFLAGS = ("-O2", "-std=c99", "-ffp-contract=off",
                  "-D_POSIX_C_SOURCE=200809L")

# A subject's exit status when its reader stopped (ds_testfloat_io.h's
# DS_TESTFLOAT_WRITE_ERROR).
WRITE_ERROR = 3

# mulAdd's level (module docstring, THE LEVELS).
MULADD_LEVEL = 1

# The programs' own objects; every other TestFloat source goes into
# testfloat.a, as upstream's Makefile builds it.
_PROGRAMS = {"testfloat_gen": ("genLoops", "testfloat_gen"),
             "testfloat_ver": ("verLoops", "testfloat_ver")}


@dataclass(frozen=True)
class Function:
    name: str                   # testfloat_ver's, and the subject's
    operands: tuple[str, ...]   # testfloat_gen's <type> [<num>]
    options: tuple[str, ...]    # testfloat_ver's, beside the tininess
    level: int


_NEAR = ("-rnear_even",)
_CAST = ("-rminMag", "-exact")      # a C cast truncates, raising inexact
_RINT = ("-rnear_even", "-exact")   # rint() raises inexact

# Part 1's functions, as testfloat_ver names them.
FUNCTIONS: tuple[Function, ...] = (
    Function("ui32_to_f64", ("ui32",), _NEAR, 2),
    Function("ui64_to_f64", ("ui64",), _NEAR, 2),
    Function("i32_to_f64", ("i32",), _NEAR, 2),
    Function("i64_to_f64", ("i64",), _NEAR, 2),
    Function("f64_to_ui32", ("f64",), _CAST, 2),
    Function("f64_to_ui64", ("f64",), _CAST, 2),
    Function("f64_to_i32", ("f64",), _CAST, 2),
    Function("f64_to_i64", ("f64",), _CAST, 2),
    Function("f64_roundToInt", ("f64",), _RINT, 2),
    Function("f64_add", ("f64", "2"), _NEAR, 2),
    Function("f64_sub", ("f64", "2"), _NEAR, 2),
    Function("f64_mul", ("f64", "2"), _NEAR, 2),
    Function("f64_mulAdd", ("f64", "3"), _NEAR, MULADD_LEVEL),
    Function("f64_div", ("f64", "2"), _NEAR, 2),
    Function("f64_sqrt", ("f64",), _NEAR, 2),
    Function("f64_eq", ("f64", "2"), _NEAR, 2),
    Function("f64_le", ("f64", "2"), _NEAR, 2),
    Function("f64_lt", ("f64", "2"), _NEAR, 2),
    Function("f64_eq_signaling", ("f64", "2"), _NEAR, 2),
    Function("f64_le_quiet", ("f64", "2"), _NEAR, 2),
    Function("f64_lt_quiet", ("f64", "2"), _NEAR, 2),
)

# The exclusions' negative fixture: (function, operands as testfloat_gen
# writes them, what the subject must do). "tested" cases sit on the near side
# of an edge; the others on the far side, by the reason the subject counts.
FILTER_CASES: tuple[tuple[str, str, str], ...] = (
    ("f64_add", "7FF0000000000001 3FF0000000000000", "snan"),     # least sNaN
    ("f64_add", "7FF7FFFFFFFFFFFF 0000000000000000", "snan"),     # greatest sNaN
    ("f64_add", "3FF0000000000000 FFF4000000000000", "snan"),     # second operand
    ("f64_add", "7FF8000000000000 3FF0000000000000", "tested"),   # quiet NaN
    ("f64_add", "7FF0000000000000 FFF0000000000000", "tested"),   # infinities
    ("f64_mulAdd", "3FF0000000000000 3FF0000000000000 7FF4000000000000", "snan"),
    ("f64_mulAdd", "0000000000000000 7FF0000000000000 7FF8000000000000", "tested"),
    ("f64_to_ui32", "7FF4000000000000", "snan"),       # sNaN before range
    ("f64_to_ui32", "BFF0000000000000", "unsigned"),   # -1
    ("f64_to_ui32", "BFEFFFFFFFFFFFFF", "tested"),     # just above -1: 0
    ("f64_to_ui32", "8000000000000000", "tested"),     # -0
    ("f64_to_ui32", "41EFFFFFFFE00000", "tested"),     # 2^32 - 1
    ("f64_to_ui32", "41EFFFFFFFFFFFFF", "tested"),     # just below 2^32
    ("f64_to_ui32", "41F0000000000000", "unsigned"),   # 2^32
    ("f64_to_ui32", "7FF0000000000000", "unsigned"),   # +inf
    ("f64_to_ui32", "7FF8000000000000", "unsigned"),   # quiet NaN
    ("f64_to_ui32", "FFF8000000000000", "unsigned"),   # quiet NaN, sign set
    ("f64_to_ui64", "43EFFFFFFFFFFFFF", "tested"),     # just below 2^64
    ("f64_to_ui64", "43F0000000000000", "unsigned"),   # 2^64
    ("f64_to_ui64", "BFF0000000000000", "unsigned"),   # -1
    ("f64_to_i32", "BFF0000000000000", "tested"),      # a signed target
    ("f64_to_i32", "C1F0000000000000", "tested"),      # out of range, signed
    ("f64_to_i64", "43DFFFFFFFFFFFFF", "tested"),      # just below 2^63
    ("f64_to_i64", "43E0000000000000", "signed"),      # 2^63
    ("f64_to_i64", "C3E0000000000000", "tested"),      # -2^63, in range
    ("f64_to_i64", "C3E0000000000001", "signed"),      # just below -2^63
    ("f64_to_i64", "7FF0000000000000", "signed"),      # +inf
    ("f64_to_i64", "FFF0000000000000", "signed"),      # -inf
    ("f64_to_i64", "7FF8000000000000", "signed"),      # quiet NaN
    ("ui32_to_f64", "FFFFFFFF", "tested"),
    ("i64_to_f64", "8000000000000000", "tested"),
)

# The runtime helpers a compiler calls for part 1's conversions where the
# target has no instruction for them, by the function each one computes: ARM
# EABI's on ARMv6's VFPv2. A function whose helper the subject's object calls
# is judged on its results (module docstring). helper_check.py's
# PART_1_LOWERED is this map's keys.
HELPER_FUNCTIONS: dict[str, str] = {
    "__aeabi_l2d": "i64_to_f64",
    "__aeabi_ul2d": "ui64_to_f64",
    "__aeabi_d2lz": "f64_to_i64",
    "__aeabi_d2ulz": "f64_to_ui64",
}

# The operations a row judges on their results alone because its exception
# flags differ from IEEE 754's where its results do not, by row, each with the
# cause (module docstring). The row is named by `--row`
# when the check is built, and a bundle carries the name, never the set: the
# run reads it from here again (`read_bundle`). A row not here judges every
# operation with its flags, but for the helpers its link calls.
_VCMP = ("clang compiles C's ordered compare to vcmp.f64, the quiet compare, not "
         "vcmpe.f64, so a quiet-NaN operand raises no invalid")
ROW_RESULTS_ONLY: dict[str, dict[str, str]] = {
    "linux-glibc-armv6hf": {
        "f64_le": _VCMP,
        "f64_lt": _VCMP,
        "f64_eq_signaling": _VCMP,
        "f64_mul": ("the ARM1176's VFP11 hands a tiny product to Linux's VFP support "
                    "code, which detects tininess after rounding, and only for the "
                    "operands it is handed, so no one tininess describes the row"),
        "f64_mulAdd": ("ds_libm_fma, musl's fma, raises inexact only through its int64 "
                       "to double conversion, which here is libgcc's __floatdidf, "
                       "integer code that raises no flag"),
    },
}


def row_results_only(row: str | None) -> dict[str, str]:
    """{function: cause} for ROW from ROW_RESULTS_ONLY: none for no row."""
    return dict(ROW_RESULTS_ONLY.get(row, {})) if row else {}

# testfloat_ver's verdict lines: "In N tests, no errors found in f64_add,
# rounding near_even." (or "... in f64_eq."), against "Errors found in ..."
# and "N tests performed; M errors found."
_FAIL = re.compile(r"(?<!no )\berrors found\b", re.I)
# The last line either subject writes to stderr: ds_subject.c's, and
# ds_helpers.c's (part 2, scripts/release/helper_check.py), which has
# no range exclusion.
SUBJECT_COUNTS = re.compile(
    r"^ds_(?:subject|helpers): (\S+) read=(\d+) tested=(\d+) skipped_snan=(\d+)"
    r"(?: skipped_unsigned_range=(\d+) skipped_signed_range=(\d+))?$", re.M)


def subject_counts(m: re.Match[str]) -> tuple[int, int, int, int, int]:
    """(read, tested, skipped_snan, skipped_unsigned_range,
    skipped_signed_range) from a SUBJECT_COUNTS match; a subject that writes
    no range counts skipped none."""
    return (int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5) or 0),
            int(m.group(6) or 0))


def results_only_functions(undefined: set[str]) -> dict[str, str]:
    """{function: helper} for each helper in HELPER_FUNCTIONS among the
    symbols the subject's object leaves undefined: the functions judged on
    their results. Nothing outside HELPER_FUNCTIONS can enter it."""
    return {fn: helper for helper, fn in HELPER_FUNCTIONS.items() if helper in undefined}


def undefined_symbols(nm: list[str], obj: Path) -> set[str]:
    """What `obj` leaves undefined, by name, as the row's nm reads it."""
    done = subprocess.run([*nm, "-u", "-j", str(obj)], capture_output=True, text=True)
    if done.returncode != 0:
        sys.exit(f"testfloat_check: {shlex.join([*nm, '-u', '-j', str(obj)])} failed:\n"
                 f"{done.stderr}")
    return set(done.stdout.split())


def _passed_line(fn: str) -> re.Pattern[str]:
    return re.compile(rf"\bIn (\d+) tests, no errors found in {re.escape(fn)}\b")


def _vendor_source():
    """vendor_source, which only the build reads."""
    import vendor_source
    return vendor_source


def _sources(name: str) -> list[Path]:
    vs = _vendor_source()
    root = REPO / "vendor" / name
    vs.verify(name, root)
    return [root / p for p, _ in vs.files(vs.row(name)) if p.endswith(".c")]


def _run(cmd: list[str], what: str) -> None:
    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode != 0:
        sys.exit(f"testfloat_check: {what} failed: {shlex.join(cmd)}\n"
                 f"{done.stdout}{done.stderr}")


def _compile(cc: list[str], flags: list[str], src: Path, obj: Path) -> Path:
    obj.parent.mkdir(parents=True, exist_ok=True)
    _run([*cc, "-c", *flags, "-o", str(obj), str(src)], "compile")
    return obj


def build_reference(cc: list[str], ar: list[str], out: Path) -> dict[str, Path]:
    """Upstream's testfloat_gen and testfloat_ver from the pinned snapshots,
    as {name: path}: the generator and the judge both parts use."""
    vs = _vendor_source()
    sf_flags = [*vs.cflags("softfloat"), "-DDS_TESTFLOAT_SOFTFLOAT",
                f"-I{SUBJECT}", f"-I{SOFTFLOAT / 'source' / '8086-SSE'}",
                f"-I{SOFTFLOAT / 'source' / 'include'}"]
    tf_flags = [*vs.cflags("testfloat"), f"-I{SUBJECT}",
                f"-I{TESTFLOAT / 'source'}", f"-I{SOFTFLOAT / 'source' / 'include'}"]

    softfloat_a = out / "softfloat.a"
    testfloat_a = out / "testfloat.a"
    sf_objs = [_compile(cc, sf_flags, s, out / "softfloat" / (s.stem + ".o"))
               for s in _sources("softfloat")]
    tf_objs = {s.stem: _compile(cc, tf_flags, s, out / "testfloat" / (s.stem + ".o"))
               for s in _sources("testfloat")}
    own = {stem for stems in _PROGRAMS.values() for stem in stems}
    missing = own - tf_objs.keys()
    if missing:
        sys.exit(f"testfloat_check: the TestFloat pin lacks {sorted(missing)}")
    for archive, objs in ((softfloat_a, sf_objs),
                          (testfloat_a, [o for s, o in tf_objs.items() if s not in own])):
        archive.unlink(missing_ok=True)
        _run([*ar, "rcs", str(archive), *map(str, objs)], f"archive {archive.name}")

    built: dict[str, Path] = {}
    for prog, stems in _PROGRAMS.items():
        exe = out / prog
        _run([*cc, "-o", str(exe), *(str(tf_objs[s]) for s in stems),
              str(testfloat_a), str(softfloat_a)], f"link {prog}")
        built[prog] = exe
    return built


@dataclass(frozen=True)
class Row:
    """How a row's code is built and run. The reference, testfloat_gen and
    testfloat_ver, is built with HOST_CC and runs where the driver does: it
    is SoftFloat, the same everywhere, and only the subject is the row's. On
    a row whose code runs elsewhere (wasm32 under Node), the subject is built
    with CC, named with EXE_SUFFIX, and started through RUNNER."""
    cc: list[str]
    host_cc: list[str]
    ar: list[str]
    ldlibs: list[str]
    runner: list[str]
    exe_suffix: str
    results_only: bool

    def argv(self, exe: Path, *args: str) -> list[str]:
        return [*self.runner, str(exe), *args]


def row_args(ap: argparse.ArgumentParser, cc_required: bool = True) -> None:
    """The arguments both parts take to describe a row. CC_REQUIRED false
    leaves `--cc` to the caller, which needs none for a `--prebuilt` run."""
    ap.add_argument("--cc", required=cc_required, help="the row's C compiler")
    ap.add_argument("--host-cc", help="the compiler for the reference programs, which "
                                      "run here (default: --cc)")
    ap.add_argument("--ar", default="ar", help="the archiver for the reference")
    ap.add_argument("--ldlibs", default="-lm")
    ap.add_argument("--runner", default="",
                    help="what starts a program built with --cc (`node` on wasm32)")
    ap.add_argument("--exe-suffix", default="",
                    help="the name --cc gives a program (`.js` for emcc)")
    ap.add_argument("--results-only", action="store_true",
                    help="the row has no exception flags (wasm32): judge results "
                         "alone, with the reference's flags reported as the "
                         "subject's (ds_testfloat_io.h)")


def row_of(a: argparse.Namespace) -> Row:
    cc = shlex.split(a.cc)
    return Row(cc, shlex.split(a.host_cc) if a.host_cc else cc, shlex.split(a.ar),
               shlex.split(a.ldlibs), shlex.split(a.runner), a.exe_suffix,
               a.results_only)


def _build(row: Row, libds: Path, out: Path) -> dict[str, Path]:
    """The two upstream programs and the two subjects, as {name: path}."""
    built = build_reference(row.host_cc, row.ar, out)
    subj_flags = [*SUBJECT_CFLAGS, f"-I{LIBDS_SRC}"]
    for kind, extra in (("subject", []), ("planted", ["-DDS_TESTFLOAT_PLANTED_FMA"])):
        obj = _compile(row.cc, [*subj_flags, *extra], SUBJECT / "ds_subject.c",
                       out / kind / "ds_subject.o")
        exe = out / kind / f"ds_subject{row.exe_suffix}"
        _run([*row.cc, "-o", str(exe), str(obj), str(libds), *row.ldlibs], f"link {kind}")
        built[kind] = exe
    return built


# A device row's check is built where its compiler is and judged on the device
# (scripts/release/double_backend_row.py): `--build-only` writes the programs and
# BUNDLE beside them, and `--prebuilt` judges them where they are copied to.
BUNDLE = "bundle.json"
# The programs a bundle holds, by the name `_build` gives each.
BUNDLED = ("testfloat_gen", "testfloat_ver", "subject", "planted")


class BadBundle(ValueError):
    """A bundle this check will not judge, said before anything runs."""


def write_bundle(out: Path, built: dict[str, Path], results_only: bool,
                 undefined: set[str], row: str | None = None) -> Path:
    """BUNDLE in OUT: each program's path under OUT, whether the row judges
    results only, the helpers the subject's object leaves undefined, and the
    row ROW_RESULTS_ONLY names, or null. The helpers and the row are kept,
    never the functions they decide: the run derives the functions through
    HELPER_FUNCTIONS and ROW_RESULTS_ONLY again (`read_bundle`), so a bundle
    can widen the results-only set no more than an argument can."""
    doc = {"programs": {k: built[k].relative_to(out).as_posix() for k in BUNDLED},
           "results_only": results_only,
           "helpers": sorted(undefined & HELPER_FUNCTIONS.keys()),
           "row": row}
    path = out / BUNDLE
    path.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return path


def bundle_doc(root: Path, names: Iterable[str], lists: Iterable[str] = ()
               ) -> tuple[dict, dict[str, Path]]:
    """(ROOT's BUNDLE, {program: path}), for a bundle that must name exactly
    the programs NAMES, carry `results_only` as a boolean and each of LISTS as
    a list of names. Refused: anything else, and a program path that leaves
    ROOT or names no file. helper_check.py's bundle is read through this too."""
    try:
        doc = json.loads((root / BUNDLE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise BadBundle(f"{root / BUNDLE}: {e}") from e
    if not isinstance(doc, dict):
        raise BadBundle(f"{root / BUNDLE}: not an object")
    programs = doc.get("programs")
    if not isinstance(programs, dict) or set(programs) != set(names):
        raise BadBundle(f"{root / BUNDLE}: programs are "
                        f"{sorted(programs) if isinstance(programs, dict) else programs}, "
                        f"want {sorted(names)}")
    if not isinstance(doc.get("results_only"), bool):
        raise BadBundle(f"{root / BUNDLE}: results_only is not a boolean")
    for key in lists:
        v = doc.get(key)
        if not isinstance(v, list) or not all(isinstance(s, str) for s in v):
            raise BadBundle(f"{root / BUNDLE}: {key} is not a list of names")
    built: dict[str, Path] = {}
    for name, rel in programs.items():
        p = Path(rel) if isinstance(rel, str) else None
        if p is None or p.is_absolute() or ".." in p.parts or not (root / p).is_file():
            raise BadBundle(f"{root / BUNDLE}: {name} is {rel!r}, which is no "
                            f"file under {root}")
        built[name] = root / p
    return doc, built


def read_bundle(root: Path) -> tuple[dict[str, Path], bool, dict[str, str], str | None]:
    """(the programs, results only, {function: helper}, the row) from ROOT's
    BUNDLE, which must hold exactly BUNDLED (`bundle_doc`), and name a row of
    ROW_RESULTS_ONLY or none."""
    doc, built = bundle_doc(root, BUNDLED, ("helpers",))
    row = doc.get("row")
    if row is not None and (not isinstance(row, str) or row not in ROW_RESULTS_ONLY):
        raise BadBundle(f"{root / BUNDLE}: row is {row!r}, which ROW_RESULTS_ONLY "
                        f"does not name")
    return (built, doc["results_only"], results_only_functions(set(doc["helpers"])),
            row)


@dataclass
class Outcome:
    fn: Function
    passed: bool
    refused_by_ver: bool        # testfloat_ver reported errors
    generated: int | None       # the lines the subject read
    tested: int | None
    skipped_snan: int | None
    skipped_unsigned: int | None
    skipped_signed: int | None
    judged: int | None          # testfloat_ver's own count
    shown: str


def _pipeline(built: dict[str, Path], row: Row, subject: str, fn: Function,
              tininess: str | None, results_only: bool) -> Outcome:
    return pipeline(built, row.argv(built[subject], fn.name), fn, tininess, results_only)


def pipeline(built: dict[str, Path], subject_argv: list[str], fn: Function,
             tininess: str | None, results_only: bool = False) -> Outcome:
    """testfloat_gen | SUBJECT_ARGV | testfloat_ver for `fn`, judged. The
    subject's last argument names what it computes, and its count line must
    name the same; `fn.name` is testfloat_ver's function.

    RESULTS_ONLY: testfloat_gen writes its function form, each case's
    operands with SoftFloat's result and flags, under testfloat_ver's own
    options, and the subject runs with `--flags-from-input`, so the flags
    testfloat_ver compares are the reference's own and only the values can
    differ."""
    tiny = [f"-tininess{tininess}"] if tininess else []
    if results_only:
        gen_argv = [str(built["testfloat_gen"]), "-level", str(fn.level), *fn.options,
                    *tiny, fn.name]
        subject_argv = [*subject_argv[:-1], "--flags-from-input", subject_argv[-1]]
    else:
        gen_argv = [str(built["testfloat_gen"]), "-level", str(fn.level), *fn.operands]
    gen = subprocess.Popen(gen_argv, stdout=subprocess.PIPE)
    subj = subprocess.Popen(subject_argv, stdin=gen.stdout,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert gen.stdout is not None and subj.stdout is not None
    gen.stdout.close()
    ver = subprocess.Popen([str(built["testfloat_ver"]), *fn.options, *tiny, fn.name],
                           stdin=subj.stdout, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT)
    subj.stdout.close()
    ver_out, _ = ver.communicate()
    assert subj.stderr is not None
    subj_err = subj.stderr.read().decode("utf-8", "replace")
    subj.wait()
    gen.wait()

    text = ver_out.decode("utf-8", "replace").replace("\r", "\n")
    lines = [ln for ln in text.splitlines()
             if ln.strip() and not re.fullmatch(r"[\d ]+", ln)]
    shown = "\n".join([*lines[:24], *subj_err.strip().splitlines()[-4:]])
    counts = SUBJECT_COUNTS.search(subj_err)
    judged_m = _passed_line(fn.name).search(text)
    generated = tested = snan = unsigned = signed = judged = None
    if counts and counts.group(1) == subject_argv[-1]:
        generated, tested, snan, unsigned, signed = subject_counts(counts)
    if judged_m:
        judged = int(judged_m.group(1))
    refused = _FAIL.search(text) is not None
    passed = (gen.returncode == 0 and subj.returncode == 0 and ver.returncode == 0
              and judged is not None and not refused and counts is not None
              and generated is not None and tested is not None
              and generated > 0 and tested > 0 and tested == judged
              and generated == tested + (snan or 0) + (unsigned or 0) + (signed or 0))
    # A refusal is testfloat_ver's error report on this function's cases. It
    # stops after its first 20 errors (`-errors`), so the stages before it may
    # die writing to it: SIGPIPE is how a refused run ends, or, for a subject
    # under node, where that write is an error, its write-error status. A read
    # error or any other failure is not a refusal.
    ended = {0, -signal.SIGPIPE}
    refused_by_ver = (re.search(rf"^Errors found in {re.escape(fn.name)}\b", text, re.M)
                      is not None and gen.returncode in ended
                      and subj.returncode in ended | {WRITE_ERROR})
    return Outcome(fn, passed, refused_by_ver, generated, tested, snan, unsigned,
                   signed, judged, shown)


def _filter_fixture(row: Row, subject: Path) -> list[str]:
    """Feed FILTER_CASES to the subject; the defects, if any."""
    defects: list[str] = []
    by_fn: dict[str, list[tuple[str, str]]] = {}
    for fn, operands, fate in FILTER_CASES:
        by_fn.setdefault(fn, []).append((operands, fate))
    for fn, cases in by_fn.items():
        done = subprocess.run(row.argv(subject, fn), capture_output=True, text=True,
                              input="".join(f"{ops}\n" for ops, _ in cases))
        counts = SUBJECT_COUNTS.search(done.stderr)
        if done.returncode != 0 or not counts:
            defects.append(f"{fn}: the subject failed: {done.stderr.strip()}")
            continue
        kept = [ln.rsplit(" ", 2)[0] for ln in done.stdout.splitlines()]
        want_kept = [ops for ops, fate in cases if fate == "tested"]
        if kept != want_kept:
            defects.append(f"{fn}: tested {kept}, want {want_kept}")
        want = (len(cases), len(want_kept),
                sum(f == "snan" for _, f in cases), sum(f == "unsigned" for _, f in cases),
                sum(f == "signed" for _, f in cases))
        got = subject_counts(counts)
        if got != want:
            defects.append(f"{fn}: counted (read, tested, snan, unsigned, signed) {got}, "
                           f"want {want}")
    return defects


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    row_args(ap, cc_required=False)
    ap.add_argument("--libds", type=Path, help="the row's libds.a")
    ap.add_argument("--out", type=Path, help="a scratch directory")
    ap.add_argument("--tininess", choices=("after", "before"),
                    help="the row's underflow tininess, when it is not "
                         "testfloat_ver's default (after rounding)")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1,
                    help="pipelines run at once (three processes each)")
    ap.add_argument("--nm", default="nm",
                    help="the row's nm, which reads the helpers the subject calls")
    ap.add_argument("--row", choices=sorted(ROW_RESULTS_ONLY),
                    help="the row, for the operations ROW_RESULTS_ONLY judges on "
                         "their results alone there")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--build-only", action="store_true",
                      help=f"build into --out, write its {BUNDLE}, and judge nothing: "
                           "a device row is judged where it runs")
    mode.add_argument("--prebuilt", type=Path, metavar="DIR",
                      help=f"judge the programs a --build-only run left in DIR, by its "
                           f"{BUNDLE}; nothing is compiled, and the row's compiler, "
                           "archive and nm are not read")
    a = ap.parse_args(argv[1:])
    if a.prebuilt is not None:
        if a.cc or a.libds or a.out or a.results_only or a.row:
            ap.error("--prebuilt takes its programs and its judging from the bundle: "
                     "--cc, --libds, --out, --results-only and --row belong to the build")
        try:
            built, results_only, by_link, row_name = read_bundle(a.prebuilt)
        except BadBundle as e:
            sys.exit(f"testfloat_check: REFUSED: {e}")
        row = Row([], [], [], [], shlex.split(a.runner), "", results_only)
    else:
        if not (a.cc and a.libds and a.out):
            ap.error("--cc, --libds and --out are required unless --prebuilt is given")
        if not a.libds.is_file():
            sys.exit(f"testfloat_check: no libds.a at {a.libds}")
        row = row_of(a)
        row_name = a.row
        built = _build(row, a.libds.resolve(), a.out)
        undefined = (set() if row.results_only else
                     undefined_symbols(shlex.split(a.nm),
                                       a.out / "subject" / "ds_subject.o"))
        by_link = results_only_functions(undefined)
        if a.build_only:
            bundle = write_bundle(a.out, built, row.results_only, undefined, row_name)
            print(f"testfloat_check: built, not judged: {bundle}", flush=True)
            return 0
    by_row = row_results_only(row_name)
    if row.results_only:
        print("testfloat_check: RESULTS ONLY: this row raises no exception flags; "
              "each case's value is judged, and its flags are the reference's",
              flush=True)
    else:
        print("testfloat_check: results only, by the row's link: "
              + (", ".join(f"{fn} ({h})" for fn, h in sorted(by_link.items()))
                 or "none: the subject calls no conversion helper on this row"),
              flush=True)
        if by_row:
            print(f"testfloat_check: results only, by the row's flags ({row_name}; "
                  "[NDET.1.4] judges results, and no flag is observable, [LDET.3.6.2]):"
                  + "".join(f"\n  {fn}: {why}" for fn, why in sorted(by_row.items())),
                  flush=True)

    failed: list[str] = []
    defects = _filter_fixture(row, built["subject"])
    if defects:
        failed.append("the exclusions' fixture (FILTER_CASES)")
        print("testfloat_check: the exclusions' fixture fails:\n  "
              + "\n  ".join(defects), flush=True)
    else:
        print(f"testfloat_check: the exclusions' fixture holds: {len(FILTER_CASES)} "
              "cases, each tested or skipped as written", flush=True)

    # The planted fma in each judging this row can run: results only always,
    # so the path a flagless row takes is shown able to fail on every run,
    # here included; and results and flags where the row has flags.
    planted_fn = next(f for f in FUNCTIONS if f.name == "f64_mulAdd")
    modes = (True,) if row.results_only else (False, True)
    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:
        planted = {m: pool.submit(_pipeline, built, row, "planted", planted_fn,
                                  a.tininess, m) for m in modes}
        runs = [pool.submit(_pipeline, built, row, "subject", fn, a.tininess,
                            row.results_only or fn.name in by_link or fn.name in by_row)
                for fn in FUNCTIONS]
        planted_out = {m: p.result() for m, p in planted.items()}
        outcomes = [r.result() for r in runs]

    for m, out in planted_out.items():
        judging = "results only" if m else "results and flags"
        if out.refused_by_ver:
            print(f"testfloat_check: the negative fixture is refused ({judging}): a "
                  "two-rounding fma fails f64_mulAdd", flush=True)
        else:
            failed.append(f"the negative fixture ({judging}): testfloat_ver did not "
                          "refuse a two-rounding fma")
            print(out.shown, flush=True)

    skipped_snan = skipped_unsigned = skipped_signed = 0
    for o in outcomes:
        skipped = (o.skipped_snan or 0) + (o.skipped_unsigned or 0) + (o.skipped_signed or 0)
        skipped_snan += o.skipped_snan or 0
        skipped_unsigned += o.skipped_unsigned or 0
        skipped_signed += o.skipped_signed or 0
        note = (f"; {skipped} skipped ({o.skipped_snan} with a signalling-NaN operand, "
                f"which no source the language admits produces; {o.skipped_unsigned} "
                f"unsigned and {o.skipped_signed} i64 out of range, by the "
                f"float-to-integer census)"
                if skipped else "")
        judging = (f", results only ({by_link[o.fn.name]})" if o.fn.name in by_link
                   else f", results only (the row's flags, {row_name})"
                   if o.fn.name in by_row else "")
        print(f"testfloat_check: {'ok  ' if o.passed else 'FAIL'} {o.fn.name} level "
              f"{o.fn.level}: {o.generated} generated, {o.tested} tested, "
              f"{o.judged} judged{judging}{note}", flush=True)
        if not o.passed:
            print(o.shown, flush=True)
            failed.append(o.fn.name)
    print(f"testfloat_check: skipped in all: {skipped_snan} with a signalling-NaN "
          f"operand, which no source the language admits produces; "
          f"{skipped_unsigned} unsigned and {skipped_signed} i64 conversions out of "
          "range, by the float-to-integer census", flush=True)
    if failed:
        print(f"testfloat_check: FAILED: {', '.join(failed)}", flush=True)
        return 1
    print(f"testfloat_check: {len(FUNCTIONS)} functions, no errors found", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
