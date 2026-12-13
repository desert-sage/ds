#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""f2u_census.py — every floating-to-integer conversion an archive compiles.

    python3 scripts/release/f2u_census.py plan --buildfile libds.build \\
        --archive runtime/src/libds/libds.a --out .build/f2u/ci.plan.json
    python3 scripts/release/f2u_census.py run --plan .build/f2u/ci.plan.json --out .build/f2u/ci
    python3 scripts/release/f2u_census.py plan-rows --buildfile runtime/docker/release.build \\
        -D version=… --out-dir .build/f2u linux-glibc-amd64 netbsd-amd64 …
    python3 scripts/release/f2u_census.py plan-mercury --out .build/f2u/mercury.plan.json
    python3 scripts/release/f2u_census.py run-mercury --plan .build/f2u/mercury.plan.json \\
        --out .build/f2u/mercury

A double-to-unsigned conversion does run on a hosted row: CORE-MATH's pow.c
converts a rounded square root to uint64_t, in range by construction. What
[NDET.1.4]'s TestFloat check needs for its exclusion 2 is the narrower claim,
that no out-of-range floating-to-unsigned conversion runs, and its exclusion 3
the same of conversions to a signed type ([NDET.1.4]: an operand DS cannot
present is left out only where it is shown that none reaches the operation).
This is the census both rest on: every floating-to-integer conversion in the
archive's sources, under the row's own compile, each declared in range with
its argument or failing the check by name.

## The compiles are the graph's

`plan` asks build-unit for the archive's closure, the way
scripts/release/gen_libds_makefile.py does, and keeps every step that compiles a source:
its directory and its materialized argv. So the units, their flags and their
defines are the ones the archive is built with, and this file restates none of
them. It runs where build-unit runs; `run` needs only the plan, the tree and
the row's compiler, so it can run on a row's own host.

A RELEASE ROW'S PLAN IS ITS LibdsRow's. `plan-rows` loads
release.build once, with the release's own `-D`s, and writes each named row's
plan from the closure of `.build/libds-release/<triple>/libds.a`, the archive
release.build's `LibdsArchive` builds and the row's tarball packs. Those
compiles run through `scripts/release/libds_row.py` (`python3 ../../../scripts/release/libds_row.py
--env … cc …`), which adds the pinned headers and the row's hardening on the
row's host. `run` compiles through the same wrapper, so the census sees the
flags the archive was built with, and judges the compiler the wrapper runs.

## What a conversion is

`run` compiles each unit again, with the same argv, to assembly it throws
away, and has gcc dump each function's GIMPLE as gimplification leaves it,
before any optimisation (`-fdump-tree-gimple`). There every conversion of a
floating value to an integer is one `fix_trunc_expr` with a source location,
explicit casts and implicit conversions alike, whatever the optimiser later
makes of it. The raw dump says which statements those are; the plain dump of
the same statement says the type converted to, which for a store through a
pointer is held by a temporary nothing declares. A conversion to `_Bool` is a
comparison, not a `fix_trunc_expr`, and is rightly not counted.

The type is judged by name. A name in neither table is an error that names
it: a typedef this file does not know is either added, with the type it
stands for, or the census refuses to guess.

## Fail-closed

Every conversion to an integer type, unsigned or signed, is either in
DECLARED, keyed by its file and its source line's text, with the argument
that it is in range, or the run fails naming it. A key covers every line of
its file with that text, so each entry states how many lines its argument was
written for, and the run fails when the lines of that text that convert are
another number: a second line of the same text is a conversion no argument
was made for. A DECLARED entry whose file the archive compiles and which
matches nothing fails too, so the table cannot keep an argument for a line
that changed. The table grows only by a reviewed change.

What re-opens an entry is its own line. It goes stale when that line's text
changes, and is miscounted when another line of that text converts; nothing
re-opens it when what its argument leans on changes while its line stands:
the range test on the line before a cast, a caller's guard, the writers of
the value converted, a define the unit is compiled with. So the census shows
that every conversion has an argument someone read at its line, and not that
the argument still holds. CORE-MATH's arguments are read again when its pin
moves, the one way its sources change; libds's own, when a change to their
line makes them stale.

The run also fails unless it compiled a unit of each source set the bound
below names (`ARCHIVE_SCOPE`): a set that left the closure would take its
conversions and its entries with it, and the run would pass on less.

## The negative fixture, on every run

runtime/tests/testfloat/f2u_planted.c holds one `(uint32_t) d` and one `(int64_t) d`. Every
run compiles it with the argv of the archive's first C unit, the row's own
flags, and the run fails unless the census reports exactly those two
conversions, each undeclared. A census that cannot see them sees nothing.

## clang: its IR before any pass

A unit whose compiler is clang (wasm32's emcc is) is read from the LLVM IR
clang's front end emits, before any LLVM pass runs (`-S -emit-llvm -Xclang
-disable-llvm-passes`, with `-g`): gcc's GIMPLE's counterpart. Every
floating-to-integer conversion, explicit or implicit, is one `fptoui` or
`fptosi` instruction, which says the signedness the census judges; its
`!dbg` location gives line and column, and the location's scope chain the
file.

The IR and not clang's AST, for the population. The IR holds the functions
the unit emits, as gcc's GIMPLE does: its own, and the header inlines it
uses. The AST holds every inline body of every header it read, and clang's
`used` marks some the object never contains (libstdc++'s _M_next_bkt in
ds_re2.cc). A unit any other compiler compiles is refused by name.

## The Mercury runtime: its generated C

The claim covers both runtimes, and Mercury's conversions are in foreign C and
in what `mmc` generates, so the census reads the C. `plan-mercury` reads the
`mmc --make` link of `test_ds` from mercury.build. `run-mercury` runs it, since
`mercury.build` brings back no generated C or headers, then compiles each
`runtime/mercury/src` module's `Mercury/cs/<module>.c` with the flags `mmc`
states for that link (`--output-cc`, `--output-cflags`), and judges them as any
other unit. A module with no generated C, or whose C leaves no dump, is refused,
and the planted conversion is refused under the same flags. It runs on one row.

## What it leaves out (formal/FORMAL_METHODS_ARCHITECTURE.md §12.1)

The bound is the archive's compiled closure (libds's own C, CORE-MATH, musl's
`fma`, the fast_float units) and the Mercury runtime's own modules. Outside it
are the fold's RE2 and Abseil objects (scripts/vendor/vendor.py's lineage), on no path of
the operations the TestFloat subject tests, with what they leave undefined
printed by part 2's helper set; `bin/dsc`, which bundles no host floating point
([LDET.3.3a.7]) and is not the subject; and Mercury's standard library, so
`float.truncate_to_int` (ds.i64), the runtime's one float-to-integer call into
it, is a call here, and its conversion is in the library. ds.i64's
`truncate_float` calls it only on a value it has split into pieces below
2^42.

A conversion a library function makes is not read either: the census reads
the conversions the compiler emits (`fix_trunc_expr`, `fptosi`, `fptoui`), and
`llround`, `lrint` and their kin convert inside libm, where a call to one is a
call. Part 2 refuses such a call by name wherever the link makes one
(scripts/release/helper_check.py's LIBM_CONVERSIONS), so none is left unread.
The bindings' glue (bindings/js/src/ds.c, `_pyds`) is outside the bound
as well, whatever [NDET.1.4]'s admission is read to reach. So are the compiles
behind `mercury_foreign.o`, which the Mercury trees link: mercury.build
compiles libds's own foreign units (float_fmt.c, ds_text.c,
core_math_unreachable.c, core_math_pow.c, ds_re2.cc and the float_text units),
and CORE-MATH and musl's `fma` and `scalbn` a second time, under flags of its
own, and neither half of the census reads those compiles.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402

PLANTED = "runtime/tests/testfloat/f2u_planted.c"
PLANTED_TEXT = "return (uint32_t) d;"
PLANTED_SIGNED_TEXT = "return (int64_t) d;"
# What the planted file must yield: its two conversions, by class and text.
PLANTED_SITES = {("unsigned", PLANTED_TEXT), ("signed", PLANTED_SIGNED_TEXT)}

_CM = "vendor/core-math/src/binary64"

# exact_pow's conversion of G = E*y, x = 2^E, in both trees: the vendored
# file and the portable layer's copy a `none` row compiles.
_EXACT_POW_G = (
    "exact_pow, x = 2^E with |E| <= 1074: every caller reaches ds_cm_pow "
    "through ds_pow, which settles a finite y with |y| >= 2^1014 itself "
    "([IARC.7.16]): libds's callers are held to it by "
    "runtime/tests/libds/source/test_iarc_7_16_one_pow.py, and the Mercury "
    "trees' and bindings/'s by a pin test of their own. An "
    "infinite or NaN operand returns before phase 1. exact_pow is reached only "
    "from phase 2, and the argument is about what phase 1 lets into it, so it "
    "holds where phase 1 is compiled: POW_ITERATION's default, 15 (pow.c "
    "lines 80-87), since libds.build passes no -DPOW_ITERATION. With "
    "2^-969 <= |y| < 2^1014, phase 2 is entered only when phase 1's rh lies in "
    "[RHO0, RHO1) or (RHO2, RHO3], or its rounding test failed in range, so "
    "|G| = |y log2|x|| <= 1075. With |y| < 2^-969, |G| < 1074 * 2^-969 < 1")

# reduce_fast's argument in cos.c and tan.c: what bounds h is that x is
# positive and finite on entry.
_REDUCE_FAST = (
    "reduce_fast's return, its one line of this text that converts: "
    "i = floor(h 2^11) with |h| <= 1 (h = x/(2 pi) for x < 2 pi, CH x_max "
    "< 1; frac(x/(2 pi)) otherwise, set_dd's |h| < 1), so i is in "
    "[-2048, 2048]. That bounds h only because x is positive and finite on "
    "entry: {caller}")

# (repo-relative file, the source line's whole text, stripped) -> (the number
# of lines of that text its argument was written for, why each is in range).
# The whole line, comment and all, so an edit to it is a stale entry that a
# person reads again. A key covers every line of its file with that text, so
# the number is the argument's own bound on what it covers: `judge` fails when
# the lines that convert differ from it.
DECLARED: dict[tuple[str, str], tuple[int, str]] = {
    ("vendor/core-math/src/binary64/pow/pow.c",
     "m = (uint64_t) s; // m remains odd (square root of an odd number)"): (1,
        "s is the rounded square root of an odd integer below 2^53, checked "
        "exact before the cast, so it is an integer in [0, 2^27)"),
    ("runtime/src/libds/series/welford_ewma.c",
     "return (uint64_t) (we->w + 0.5);"): (1,
        "w is set only to 1.0 at the first sample and to w + 1.0 after "
        "(ds_series_welford_ewma_update, _update_count_only; the clone copies "
        "it), so it is an integer in [1, 2^53], where adding 1.0 stops moving "
        "it, and w + 0.5 is below 2^54; the read returns 0 before any sample"),

    # ── to a signed type ─────────────────────────────────────────────────
    ("runtime/src/libds/builtins.c", "*out = ds_rete_val_int((int64_t)r);"): (1,
        "rounded_to_int: the line before refuses r unless "
        "-2^63 <= r < 2^63, which a NaN fails too ([LEXP.3.2.1]'s "
        "NOT_REPRESENTABLE)"),
    ("runtime/src/libds/builtins.c", "*num = (int64_t)scaled;"): (1,
        "double_to_ratio: d is finite (isfinite), scaled is d times a power of "
        "two and an integer, and the line before returns false unless "
        "-2^63 <= scaled < 2^63"),
    ("runtime/src/libds/rete/adapters.c", "*out = ds_rete_val_int((int64_t)f);"): (1,
        "adapter_ds_float_to_int: the test before refuses f unless it is finite "
        "and -2^63 <= f < 2^63 (NOT_REPRESENTABLE)"),
    ("runtime/src/libds/engine_rete_adapters.c",
     "const int64_t i = (int64_t) v.f;"): (1,
        "series_narrow_to_slot_type: inside `v.f >= -2^63 && v.f < 2^63`, "
        "which a NaN fails too; any other Float is NOT_REPRESENTABLE"),
    ("runtime/src/libds/rete/wm_rete.c",
     "<= (uint64_t)(int64_t)(tol - 9223372036854775808.0);"): (1,
        "int_within: reached only when 2^63 <= tol < 2^64 (the two tests "
        "before; a NaN returns at the first), so tol - 2^63 is exact and in "
        "[0, 2^63)"),
    ("runtime/src/libds/rete/wm_rete.c", "return diff <= (uint64_t)(int64_t)tol;"): (1,
        "int_within: reached only when tol < 2^63 (a NaN returns at the first "
        "test); its one caller, slots_equal, calls it only under "
        "`d->tolerance > 0.0`, which a NaN, a negative, -inf and zero all "
        "fail, so tol is in (0, 2^63) on every path, the loader's and "
        "ds_engine_register_schema's alike"),
    (f"{_CM}/acos/acos.c", "int64_t j = jd;"): (1,
        "ds_cm_acos: NaN and |x| >= 1 return before it; for 0.5 < |x| < 1, "
        "t = 2 - 2|x| is in (0, 1) and jd = roundeven(32 t) is in [0, 32]; for "
        "|x| <= 0.5, jd = roundeven(128 x^2) is in [0, 32]"),
    (f"{_CM}/acos/acos.c",
     "int jf = roundeven_finite(__builtin_fabs(phi - 0x1.921fb54442d18p+0) * "
     "0x1.45f306dc9c883p+4);"): (1,
        "as_acos_refine: phi is ds_cm_acos's fast-path value for a finite "
        "|x| < 1, within an ulp of acos(x) in [0, pi], so jf = "
        "roundeven(|phi - pi/2| 64/pi) is in [0, 32]"),
    (f"{_CM}/asin/asin.c", "int64_t j = jd;"): (1,
        "ds_cm_asin: NaN and |x| >= 1 return before it; for 0.5 < |x| < 1, "
        "t = 2 - 2|x| is in (0, 1) and jd = roundeven(32 t) is in [0, 32]; for "
        "|x| <= 0.5, jd = roundeven(128 x^2) is in [0, 32]"),
    (f"{_CM}/asin/asin.c",
     "int64_t jf = roundeven_finite(__builtin_fabs(phi) * 0x1.45f306dc9c883p+4);"): (1,
        "as_asin_refine: phi is ds_cm_asin's fast-path value for a finite "
        "|x| < 1, within an ulp of asin(x) in [-pi/2, pi/2], so jf = "
        "roundeven(|phi| 64/pi) is in [0, 32]"),
    (f"{_CM}/cos/cos.c", "return i;"): (1,
        _REDUCE_FAST.format(caller=(
            "cr_cos returns a NaN or an infinity before it and passes t.f with "
            "the sign cleared (cos.c, cr_cos)"))),
    (f"{_CM}/tan/tan.c", "return i;"): (1,
        _REDUCE_FAST.format(caller=(
            "tan_fast passes absx, after cr_tan's same exit for a NaN or an "
            "infinity (tan.c, cr_tan and tan_fast)"))),
    (f"{_CM}/exp/exp.c", "i64 jt = t, i0 = (jt>>6)&0x3f, i1 = jt&0x3f, ie = jt>>12;"): (2,
        "both lines of this text, in ds_cm_exp and in as_exp_accurate, which "
        "only ds_cm_exp calls, after the same exits: NaN, the infinities, "
        "x >= 0x1.62e42fefa39fp+9 and x <= -0x1.74910d52d3052p+9 return before "
        "it, so |x| < 746 and t = roundeven(x 2^12/log 2) has |t| < 2^23"),
    (f"{_CM}/pow/pow.c",
     "int64_t K = k; /* Note: k is an integer, this is just a conversion. */"): (1,
        "exp_1: a NaN rh and rh > RHO2 return at its first test and rh < RHO1 "
        "at its second, so RHO1 <= rh <= RHO2 (|rh| < 710) and "
        "k = roundeven(rh 2^12/log 2) has |k| < 2^23"),
    (f"{_CM}/pow/pow.c", "int y_int = (int) y;"): (1,
        "is_exact: inside `y >= 0 && is_int (y)`, after y = 0, y = 1 and "
        "33 < y return, so y is an integer in [2, 33]"),
    (f"{_CM}/pow/pow.c",
     "int y_parity = __builtin_fabs (y) >= 0x1p53 ? 0 : ((int64_t) y & 0x1);"): (1,
        "ds_cm_pow, x <= 0: a y that is not an integer returned before it "
        "(is_int, which a NaN fails), and the cast is taken only when "
        "|y| < 2^53"),
    (f"{_CM}/pow/pow.c", "int64_t g = (int64_t) G;"): (1, _EXACT_POW_G),
    (f"{_CM}/sin/sin.c", "int64_t j = k;"): (1,
        "cr_sin_moderate, which ds_cm_sin calls only for |x| < 2^31 (its "
        "exponent test, e < 1054): k = roundeven(|x| 2^14/pi) < 2^44"),
}

# The portable 128-bit layer (vendor/core-math-u128), which a `none` row
# compiles in place of vendor/core-math for each function it copies. A copy is
# upstream's code with its 128-bit integer resolved to the layer's class
# (vendor/core-math-u128/README.md), and the class converts no floating value
# to an integer, so each upstream key in a copied function has
# its twin in the copy, with the same argument. Derived, never restated; a
# copy whose line moved fails by name.
_U128 = "vendor/core-math-u128/binary64"
DECLARED.update({
    (f"{_U128}/{path[len(_CM) + 1:]}", text): entry
    for (path, text), entry in list(DECLARED.items())
    if path.startswith(_CM + "/") and (REPO / _U128 / path[len(_CM) + 1:]).is_file()})

# THE BOUND, AS SOURCE SETS. An archive's run must compile at least one
# unit of each set the scope paragraph names, by its repo-relative source, or
# fail naming the one it lacks: a graph change that moved a set out of the
# closure would otherwise drop its conversions and its entries together, and
# the run would print fewer units and pass.
ARCHIVE_SCOPE: dict[str, tuple[str, ...]] = {
    "libds's own C": ("runtime/src/libds/",),
    "CORE-MATH": (_CM + "/", _U128 + "/"),
    "musl's fma": ("vendor/musl/src/math/fma.c",),
    "the fast_float unit": ("runtime/src/libds/float_text/float_parse.cc",),
}


def missing_sets(compiled: set[str], scope: dict[str, tuple[str, ...]]) -> list[str]:
    """The sets of `scope` no compiled source belongs to. A set is named by
    path prefixes; libds's own is its `.c` files."""
    def holds(name: str, p: str) -> bool:
        return p.startswith(scope[name]) and (name != "libds's own C" or p.endswith(".c"))
    return [name for name in scope if not any(holds(name, p) for p in compiled)]

# Integer types by the name gcc prints, qualifiers removed. `char` is
# unsigned on aarch64 and riscv64, so it is judged as unsigned everywhere.
UNSIGNED = frozenset({
    "unsigned char", "char", "short unsigned int", "unsigned int",
    "long unsigned int", "long long unsigned int", "__int128 unsigned",
    "uint8_t", "uint16_t", "uint32_t", "uint64_t",
    "uint_least8_t", "uint_least16_t", "uint_least32_t", "uint_least64_t",
    "uint_fast8_t", "uint_fast16_t", "uint_fast32_t", "uint_fast64_t",
    "uintptr_t", "uintmax_t", "size_t", "char16_t", "char32_t",
    "unsigned __int128", "unsigned _BitInt(128)",
    # CORE-MATH's own: `typedef uint64_t u64;` beside the function, and
    # `u128` in its dint.h, qint.h and tint.h
    "u64", "u128",
    # Mercury's runtime headers
    "MR_Unsigned", "MR_Word", "MR_uint_least8_t", "MR_uint_least16_t",
    "MR_uint_least32_t", "MR_uint_least64_t",
})
SIGNED = frozenset({
    "signed char", "short int", "int", "long int", "long long int", "__int128",
    "int8_t", "int16_t", "int32_t", "int64_t",
    "int_least8_t", "int_least16_t", "int_least32_t", "int_least64_t",
    "int_fast8_t", "int_fast16_t", "int_fast32_t", "int_fast64_t",
    "intptr_t", "intmax_t", "ptrdiff_t", "ssize_t", "wchar_t",
    # CORE-MATH's `typedef int64_t i64;`
    "i64",
    # Mercury's runtime headers
    "MR_Integer", "MR_int_least8_t", "MR_int_least16_t", "MR_int_least32_t",
    "MR_int_least64_t",
})

_SOURCE_SUFFIXES = (".c", ".cc", ".cpp")
# a function's header line in a GIMPLE dump: unindented, not a location
_FUNC = re.compile(r"^(?![\s\[<>]).*\)\s*$")
_FIX = re.compile(r"^\s*\[(?P<file>[^\]]+?):(?P<line>\d+):(?P<col>\d+)\] "
                  r"gimple_assign <fix_trunc_expr, (?P<lhs>[^,]+), ")
_CAST = re.compile(r"^\s*\[(?P<file>[^\]]+?):(?P<line>\d+):(?P<col>\d+)\] "
                   r"(?P<lhs>\S+) = \((?P<type>[^()]+(?:\(\d+\))?)\) [^;]+;\s*$")

# clang's IR: a function's definition, a conversion in either of its two
# forms, its debug location, and the metadata that location resolves
# through. A unit compiled under strict floating-point semantics (CORE-MATH's
# fenv access) converts by calling `llvm.experimental.constrained.fpto[us]i`
# instead of the instruction: pow.c:1472 is one, and the instruction alone
# missed 14 of gcc's 18 on CI's row.
_DEFINE = re.compile(r"^define\b.*?@(?P<name>\"[^\"]+\"|[\w.$]+)\(")
_FPTO = re.compile(r"=\s*fpto(?P<s>[us])i\s+.+?\s+to\s+(?P<to>[^,]+)")
_CFPTO = re.compile(r"=\s*(?:\w+\s+)*call\s+(?:\w+\s+)*(?P<to><[^>]+>|\S+)\s+"
                    r"@llvm\.experimental\.constrained\.fpto(?P<s>[us])i\.")
_DBG = re.compile(r"!dbg\s+!(?P<dbg>\d+)")
_MD = re.compile(r"^!(?P<id>\d+)\s*=\s*(?:distinct\s+)?(?P<body>!\w+\(.*\))\s*$")
_FIELD = {k: re.compile(rf"\b{k}:\s*(?P<v>!\d+|\d+|\"(?:[^\"\\]|\\.)*\")")
          for k in ("line", "column", "scope", "file", "filename", "directory")}


class CensusError(Exception):
    """Something the census cannot account for, and so cannot certify."""


@dataclass
class Site:
    file: str            # repo-relative, or absolute outside the tree
    line: int
    col: int
    function: str
    type: str
    units: list[str] = field(default_factory=list)

    @property
    def key(self) -> tuple[str, int, int, str]:
        return (self.file, self.line, self.col, self.type)

    def where(self) -> str:
        return f"{self.file}:{self.line}:{self.col} in {self.function}, to {self.type}"


# ── plan: the archive's compiles, from the graph ─────────────────────────────

def source_of(argv: list[str]) -> str | None:
    """The source a compile argv compiles: its last argument with a C or C++
    suffix that is not an option's value."""
    takes_value = {"-o", "-include", "-I", "-D", "-U", "-MF", "-MT", "-MQ", "-x"}
    found = None
    for prev, a in zip([""] + argv, argv):
        if prev in takes_value or a.startswith("-"):
            continue
        if a.endswith(_SOURCE_SUFFIXES):
            found = a
    return found


def _units(session, steps, archive: str, buildfile: str) -> list[dict]:
    import gen_libds_makefile as gml                    # needs build-unit
    from build_unit import effects
    units = []
    for sid, cmd in sorted(gml.recipes(session, steps).items()):
        argv = shlex.split(cmd)
        if "-c" not in argv or source_of(argv) is None:
            continue
        units.append({"step": sid, "cwd": effects.workdir(session.tape, sid) or ".",
                      "argv": argv})
    if not units:
        raise CensusError(f"{archive}'s closure in {buildfile} compiles nothing: "
                          f"a census of no units certifies nothing")
    return units


def plan(buildfile: str, archive: str, params: dict[str, str]) -> list[dict]:
    import gen_libds_makefile as gml                    # needs build-unit
    session, need = gml.load(REPO, REPO / buildfile, archive, params)
    return _units(session, need.steps, archive, buildfile)


def row_archive(triple: str) -> str:
    """The archive release.build's `LibdsArchive` row builds for `triple`."""
    return f".build/libds-release/{triple}/libds.a"


def plan_rows(buildfile: str, triples: list[str],
              params: dict[str, str]) -> dict[str, list[dict]]:
    """Each release row's plan, from one load of the graph: the closure of
    the row's own archive, so no row's plan holds another's compiles."""
    import gen_libds_makefile as gml                    # needs build-unit
    archives = [row_archive(t) for t in triples]
    session, _ = gml.load(REPO, REPO / buildfile, archives, params)
    return {t: _units(session, gml.demand(session.tape, [a]).steps, a, buildfile)
            for t, a in zip(triples, archives)}


MERCURY_BUILDFILE = "mercury.build"
MERCURY_LINK = ".build/mercury/runtime/test_ds"
MERCURY_SRC = "runtime/mercury/src"


def plan_mercury() -> dict:
    """The one `mmc --make` that links `test_ds`: its directory and its argv."""
    import gen_libds_makefile as gml                    # needs build-unit
    from build_unit import effects
    session, need = gml.load(REPO, REPO / MERCURY_BUILDFILE, MERCURY_LINK, {})
    links = {sid: shlex.split(cmd) for sid, cmd in gml.recipes(session, need.steps).items()
             if "--make" in shlex.split(cmd)}
    if len(links) != 1:
        raise CensusError(f"{MERCURY_LINK}'s closure holds {len(links)} `mmc --make` "
                          f"steps, not one: {', '.join(sorted(links)) or 'none'}")
    sid, argv = next(iter(links.items()))
    return {"cwd": effects.workdir(session.tape, sid) or ".", "argv": argv}


def mercury_options(argv: list[str]) -> list[str]:
    """A `mmc --make ... <target>` argv's options: what `mmc` compiles C under."""
    if "--make" not in argv or len(argv) < 3 or argv[-1].startswith("-"):
        raise CensusError(f"not a `mmc --make ... <target>` argv: {shlex.join(argv)}")
    return [a for a in argv[1:-1] if a != "--make"]


def mercury_units(cwd: str, cc: str, cflags: list[str], stems: list[str]) -> list[dict]:
    """One census unit per runtime module's generated C."""
    if not stems:
        raise CensusError(f"{MERCURY_SRC} holds no module: a census of no units "
                          f"certifies nothing")
    missing = [s for s in stems if not (REPO / cwd / "Mercury" / "cs" / f"{s}.c").is_file()]
    if missing:
        raise CensusError(f"`mmc` generated no C for {', '.join(missing)}")
    return [{"step": f"mercury/{s}", "cwd": cwd, "defines": True,
             "argv": [cc, *cflags, "-I", "Mercury/mihs", "-I", "Mercury/mhs", "-I", ".",
                      "-c", f"Mercury/cs/{s}.c", "-o", f"Mercury/os/{s}.o"]}
            for s in stems]


def mercury_census_units(link: dict) -> list[dict]:
    """The link run again where the graph ran it, since mercury.build brings
    back no generated C, and one unit per runtime module's C, compiled with
    the C compiler and flags `mmc` states for that link. scripts/release/
    b2d_census.py reads the same units."""
    cwd, argv = link["cwd"], link["argv"]
    options = mercury_options(argv)

    def mmc(*args: str) -> str:
        got = subprocess.run([argv[0], *args], cwd=REPO / cwd, capture_output=True,
                             text=True)
        if got.returncode != 0:
            raise CensusError(f"{shlex.join([argv[0], *args])} failed (rc "
                              f"{got.returncode}):\n{got.stderr[-3000:]}")
        return got.stdout.strip()

    mmc(*argv[1:])
    stems = sorted(p.stem for p in (REPO / MERCURY_SRC).glob("*.m"))
    return mercury_units(cwd, mmc(*options, "--output-cc"),
                         shlex.split(mmc(*options, "--output-cflags")), stems)


def run_mercury(link: dict, out: Path) -> int:
    # Its scope is the runtime's own modules, which mercury_units holds whole.
    return run(mercury_census_units(link), out, scope={})


# ── run: each unit's conversions, from gcc's GIMPLE ──────────────────────────

def _repo_path(name: str, cwd: str) -> str:
    p = Path(os.path.normpath(REPO / cwd / name))
    try:
        return str(p.relative_to(REPO))
    except ValueError:
        return str(p)


def parse(raw: str, plain: str, cwd: str) -> list[Site]:
    """The floating-to-integer conversions in one unit's two GIMPLE dumps."""
    types: dict[tuple[str, str, str, str], set[str]] = {}
    for m in map(_CAST.match, plain.splitlines()):
        if m:
            types.setdefault((m["file"], m["line"], m["col"], m["lhs"]),
                             set()).add(m["type"].strip())
    sites, function = [], "?"
    for text in raw.splitlines():
        if _FUNC.match(text):
            function = text.split(" (", 1)[0].split()[-1]
            continue
        m = _FIX.match(text)
        if not m:
            continue
        got = types.get((m["file"], m["line"], m["col"], m["lhs"]), set())
        if len(got) != 1:
            raise CensusError(
                f"{m['file']}:{m['line']}:{m['col']}: a conversion to "
                f"{m['lhs']} whose type the plain dump gives "
                f"{'no' if not got else len(got)} answers for")
        sites.append(Site(_repo_path(m["file"], cwd), int(m["line"]),
                          int(m["col"]), function, got.pop()))
    return sites


def _md_field(body: str, key: str) -> str | None:
    m = _FIELD[key].search(body)
    if m is None:
        return None
    v = m["v"]
    return v[1:-1] if v.startswith('"') else v


def parse_ir(lines, cwd: str) -> list[Site]:
    """The floating-to-integer conversions in one unit's LLVM IR, read a line
    at a time: each `fptoui`/`fptosi` with its function, and, once the
    metadata at the end is read, the file and line its `!dbg` names."""
    pending: list[tuple[str, str, str, str]] = []   # function, s, to, dbg
    md: dict[str, str] = {}
    function = "?"
    for text in lines:
        if text.startswith("define"):
            d = _DEFINE.match(text)
            function = d["name"].strip('"') if d else "?"
        elif text.startswith("!"):
            m = _MD.match(text.rstrip("\n"))
            if m:
                md[m["id"]] = m["body"]
        elif "fpto" in text:
            m = _FPTO.search(text) or _CFPTO.search(text)
            if m:
                dbg = _DBG.search(text)
                if dbg is None:
                    raise CensusError(f"a conversion in {function} with no debug "
                                      f"location: {text.strip()}")
                pending.append((function, m["s"], m["to"].strip(), dbg["dbg"]))

    def body(ref: str) -> str:
        if ref not in md:
            raise CensusError(f"the IR names metadata !{ref} and defines none")
        return md[ref]

    def file_of(scope: str) -> str:
        seen = set()
        while scope not in seen:
            seen.add(scope)
            b = body(scope)
            f = _md_field(b, "file")
            if f is not None:
                fb = body(f.lstrip("!"))
                name = _md_field(fb, "filename") or ""
                return os.path.join(_md_field(fb, "directory") or "", name)
            up = _md_field(b, "scope")
            if up is None:
                break
            scope = up.lstrip("!")
        raise CensusError(f"debug scope !{scope} leads to no file")

    sites = []
    for function, s, to, dbg in pending:
        loc = body(dbg)
        line, col, scope = (_md_field(loc, k) for k in ("line", "column", "scope"))
        if line is None or scope is None:
            raise CensusError(f"!{dbg} is no location: {loc}")
        kind = "fptoui" if s == "u" else "fptosi"
        sites.append(Site(_repo_path(file_of(scope.lstrip("!")), cwd), int(line),
                          int(col or 0), function, f"{kind} {to}"))
    return sites


def _clang_sites(argv: list[str], cwd: str, into: Path) -> list[Site]:
    """The unit's IR before any LLVM pass, written to `into` and read a line
    at a time: ds_re2.cc's is tens of megabytes."""
    shutil.rmtree(into, ignore_errors=True)
    into.mkdir(parents=True)
    ir = into / "unit.ll"
    cmd = _without_output(argv) + ["-S", "-emit-llvm", "-g", "-Xclang",
                                   "-disable-llvm-passes", "-o", str(ir)]
    got = subprocess.run(cmd, cwd=REPO / cwd, capture_output=True, text=True)
    if got.returncode != 0 or not ir.is_file():
        raise CensusError(f"the census IR compile failed (rc {got.returncode}): "
                          f"{shlex.join(cmd)}\n{got.stderr[-3000:]}")
    with ir.open(encoding="utf-8", errors="replace") as fh:
        return parse_ir(fh, cwd)


def _family(cc: str, seen: dict[str, str]) -> str:
    if cc not in seen:
        try:
            v = subprocess.run([cc, "--version"], capture_output=True, text=True,
                               check=True).stdout
        except (OSError, subprocess.CalledProcessError) as e:
            raise CensusError(f"{cc} --version failed: {e}") from None
        seen[cc] = ("clang" if "clang" in v or "Emscripten" in v
                    else "gcc" if "Free Software Foundation" in v else "unknown")
    return seen[cc]


def compiler_of(argv: list[str]) -> str:
    """The compiler a compile argv runs: its first word, or, through a release
    row's `scripts/release/libds_row.py`, the command the wrapper runs after its `--env`s."""
    if len(argv) > 1 and Path(argv[1]).name == "libds_row.py":
        import libds_row
        try:
            _, command = libds_row.parse(argv[2:])
        except SystemExit as e:
            raise CensusError(f"a libds_row.py compile the census cannot read: "
                              f"{e}") from None
        return command[0]
    return argv[0]


def _without_output(argv: list[str]) -> list[str]:
    out, skip = [], False
    for a in argv:
        if skip:
            skip = False
        elif a == "-o":
            skip = True
        elif a != "-c":
            out.append(a)
    return out


def _dump(argv: list[str], cwd: str, flag: str, into: Path) -> str:
    shutil.rmtree(into, ignore_errors=True)
    into.mkdir(parents=True)
    cmd = _without_output(argv) + ["-S", "-o", os.devnull, flag,
                                   "-dumpdir", f"{into}/"]
    got = subprocess.run(cmd, cwd=REPO / cwd, capture_output=True, text=True)
    if got.returncode != 0:
        raise CensusError(f"the census compile failed (rc {got.returncode}): "
                          f"{shlex.join(cmd)}\n{got.stderr[-3000:]}")
    dumps = sorted(into.glob("*.gimple"))
    # NONE is a unit that defines no function (copyright.c is data). A gcc
    # that wrote no dump for anything would read the same way, and the
    # negative fixture, which has a function, is what refuses that.
    if len(dumps) > 1:
        raise CensusError(f"{flag} left {len(dumps)} dumps in {into}, not one: "
                          f"{shlex.join(cmd)}")
    return dumps[0].read_text(encoding="utf-8", errors="replace") if dumps else ""


def require_a_dump(unit: dict, raw: str) -> None:
    """A unit marked `defines` must leave a dump. `mmc` gives every module
    functions, so an empty dump there is a census reading nothing, which would
    otherwise count as a module with no conversions."""
    if unit.get("defines") and not raw.strip():
        raise CensusError(f"{unit['step']} left no GIMPLE dump, and its generated "
                          f"C defines functions: the census read nothing of it")


def census(unit: dict, scratch: Path, families: dict[str, str]) -> list[Site]:
    argv, cwd = unit["argv"], unit["cwd"]
    cc = compiler_of(argv)
    fam = _family(cc, families)
    tag = re.sub(r"[^A-Za-z0-9_.-]", "_", unit["step"])
    if fam == "gcc":
        raw = _dump(argv, cwd, "-fdump-tree-gimple-raw-lineno", scratch / tag / "raw")
        plain = _dump(argv, cwd, "-fdump-tree-gimple-lineno", scratch / tag / "plain")
        require_a_dump(unit, raw)
        sites = parse(raw, plain, cwd)
    elif fam == "clang":
        sites = _clang_sites(argv, cwd, scratch / tag / "ast")
    else:
        raise CensusError(
            f"{unit['step']} compiles with {cc}, which is {fam}: the census "
            f"reads gcc's GIMPLE or clang's AST, and no other compiler's.")
    for s in sites:
        s.units.append(unit["step"])
    return sites


def classify(t: str) -> str:
    """"unsigned", "signed", or "unknown": a type in neither table, which the
    run refuses rather than guess at. A clang site is typed by its IR
    instruction (`fptoui i32`), which states the signedness itself."""
    if t.startswith("fptoui "):
        return "unsigned"
    if t.startswith("fptosi "):
        return "signed"
    bare = " ".join(w for w in t.split() if w not in ("const", "volatile"))
    if bare in UNSIGNED:
        return "unsigned"
    if bare in SIGNED:
        return "signed"
    return "unknown"


def source_text(s: Site) -> str:
    p = Path(s.file) if os.path.isabs(s.file) else REPO / s.file
    try:
        return p.read_text(encoding="utf-8", errors="replace").splitlines()[s.line - 1].strip()
    except (OSError, IndexError):
        return ""


def merge(sites: list[Site]) -> list[Site]:
    by: dict[tuple, Site] = {}
    for s in sites:
        if s.key in by:
            by[s.key].units.extend(u for u in s.units if u not in by[s.key].units)
        else:
            by[s.key] = s
    return sorted(by.values(), key=lambda s: s.key)


@dataclass
class Verdict:
    declared: list[tuple[Site, str]]
    undeclared: list[Site]
    unknown: list[Site]
    stale: list[tuple[str, str]]
    # (key, the lines its entry states, the lines that matched it)
    miscounted: list[tuple[tuple[str, str], int, int]] = field(default_factory=list)


def judge(sites: list[Site], compiled_files: set[str]) -> Verdict:
    """Every conversion to an integer type, unsigned or signed, declared in
    range or undeclared; a type in neither table unknown. An entry whose
    matching lines are not the number it states is miscounted: a second line
    of its text is a conversion its argument was not written for."""
    declared, undeclared, unknown = [], [], []
    lines: dict[tuple[str, str], set[int]] = {}
    for s in sites:
        if classify(s.type) == "unknown":
            unknown.append(s)
            continue
        key = (s.file, source_text(s))
        if key in DECLARED:
            declared.append((s, DECLARED[key][1]))
            lines.setdefault(key, set()).add(s.line)
        else:
            undeclared.append(s)
    stale = [k for k in DECLARED if k[0] in compiled_files and k not in lines]
    miscounted = [(k, DECLARED[k][0], len(got)) for k, got in sorted(lines.items())
                  if len(got) != DECLARED[k][0]]
    return Verdict(declared, undeclared, unknown, stale, miscounted)


def planted_refused(planted: list[Site]) -> bool:
    """The negative fixture is seen: the planted file yields exactly its two
    conversions, one to an unsigned and one to a signed type, neither
    declared."""
    got = {(classify(s.type), source_text(s)) for s in planted
           if s.file == PLANTED}
    return (len(planted) == len(PLANTED_SITES) and got == PLANTED_SITES
            and not any((PLANTED, text) in DECLARED for _, text in PLANTED_SITES))


def planted_unit(units: list[dict]) -> dict:
    """The archive's first C unit, compiling the planted conversion instead."""
    for u in units:
        src = source_of(u["argv"])
        if src and src.endswith(".c"):
            planted = os.path.relpath(REPO / PLANTED, REPO / u["cwd"])
            return {**u, "step": "negative-fixture",
                    "argv": [planted if a == src else a for a in u["argv"]]}
    raise CensusError("the archive compiles no C unit to plant the fixture in")


def run(units: list[dict], out: Path,
        scope: dict[str, tuple[str, ...]] = ARCHIVE_SCOPE) -> int:
    scratch = out / "dumps"
    families: dict[str, str] = {}
    sites: list[Site] = []
    for u in units:
        sites.extend(census(u, scratch, families))
    sites = merge(sites)
    compiled = {_repo_path(source_of(u["argv"]), u["cwd"]) for u in units}

    planted = census(planted_unit(units), scratch, families)
    blind = not planted_refused(planted)

    v = judge(sites, compiled)
    signed = sum(classify(s.type) == "signed" for s in sites)
    print(f"f2u census: {len(units)} units; {len(sites)} floating-to-integer "
          f"conversions: {signed} to a signed type, "
          f"{len(sites) - signed - len(v.unknown)} to an unsigned one; "
          f"{len(v.declared)} declared in range, {len(v.undeclared)} undeclared",
          flush=True)
    for s, why in v.declared:
        print(f"  declared in range: {s.where()}\n      {why}")
    for s in v.undeclared:
        print(f"  UNDECLARED: {s.where()}\n      {source_text(s)}\n      "
              f"compiled by {', '.join(s.units)}")
    for s in v.unknown:
        print(f"  UNKNOWN TYPE: {s.where()}\n      {source_text(s)}")
    for f, text in v.stale:
        print(f"  STALE: DECLARED names {f}: {text!r}, which the archive "
              f"compiles and no conversion matches")
    for (f, text), want, got in v.miscounted:
        print(f"  MISCOUNTED: DECLARED's argument for {f}: {text!r} covers "
              f"{want} line(s), and {got} line(s) of that text convert")
    missing = missing_sets(compiled, scope)
    for name in missing:
        print(f"  OUT OF THE CLOSURE: no compiled unit is {name}'s, which the "
              f"census's scope names")
    print(f"  negative fixture: {PLANTED} -> "
          + ("; ".join(s.where() for s in planted) or "nothing"))

    out.mkdir(parents=True, exist_ok=True)
    (out / "census.json").write_text(json.dumps({
        "units": [u["step"] for u in units],
        "sites": [{**asdict(s), "text": source_text(s),
                   "class": classify(s.type)} for s in sites],
        "planted": [asdict(s) for s in planted],
    }, indent=1) + "\n", encoding="utf-8")

    bad = []
    if blind:
        bad.append("the negative fixture was not refused: the census cannot see "
                   "the planted (uint32_t) and (int64_t) conversions, so it "
                   "certifies nothing")
    if v.undeclared:
        bad.append(f"{len(v.undeclared)} conversion(s) to an integer type are "
                   f"not declared in range")
    if v.unknown:
        bad.append(f"{len(v.unknown)} conversion(s) to a type the census does "
                   f"not know ({', '.join(sorted({s.type for s in v.unknown}))}): "
                   f"add each to UNSIGNED or SIGNED, by the type it stands for")
    if v.stale:
        bad.append(f"{len(v.stale)} DECLARED entr(y/ies) match nothing")
    if v.miscounted:
        bad.append(f"{len(v.miscounted)} DECLARED entr(y/ies) match another "
                   f"number of lines than their argument covers")
    if missing:
        bad.append(f"the run compiled nothing of {', '.join(missing)}: a source "
                   f"set the scope names left the closure")
    for b in bad:
        print(f"error: f2u census: {b}", file=sys.stderr)
    return 1 if bad else 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="f2u_census")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--buildfile", required=True)
    p.add_argument("--archive", required=True)
    p.add_argument("-D", dest="params", action="append", default=[],
                   metavar="NAME=VALUE")
    p.add_argument("--out", required=True)
    pr = sub.add_parser("plan-rows")
    pr.add_argument("--buildfile", required=True)
    pr.add_argument("-D", dest="params", action="append", default=[],
                    metavar="NAME=VALUE")
    pr.add_argument("--out-dir", required=True)
    pr.add_argument("triples", nargs="+", metavar="TRIPLE")
    r = sub.add_parser("run")
    r.add_argument("--plan", required=True)
    r.add_argument("--out", required=True)
    pm = sub.add_parser("plan-mercury")
    pm.add_argument("--out", required=True)
    rm = sub.add_parser("run-mercury")
    rm.add_argument("--plan", required=True)
    rm.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "plan-mercury":
            link = plan_mercury()
            Path(a.out).parent.mkdir(parents=True, exist_ok=True)
            Path(a.out).write_text(json.dumps(link, indent=1) + "\n", encoding="utf-8")
            print(f"f2u census: {MERCURY_LINK}'s link -> {a.out}")
            return 0
        if a.cmd == "run-mercury":
            link = json.loads(Path(a.plan).read_text(encoding="utf-8"))
            return run_mercury(link, Path(a.out).resolve())
        if a.cmd == "plan-rows":
            params = dict(kv.split("=", 1) for kv in a.params)
            out = Path(a.out_dir)
            out.mkdir(parents=True, exist_ok=True)
            for triple, units in plan_rows(a.buildfile, a.triples, params).items():
                (out / f"{triple}.plan.json").write_text(
                    json.dumps(units, indent=1) + "\n", encoding="utf-8")
                print(f"f2u census: {len(units)} compiles in "
                      f"{row_archive(triple)}'s closure -> {out}/{triple}.plan.json")
            return 0
        if a.cmd == "plan":
            params = dict(kv.split("=", 1) for kv in a.params)
            units = plan(a.buildfile, a.archive, params)
            Path(a.out).parent.mkdir(parents=True, exist_ok=True)
            Path(a.out).write_text(json.dumps(units, indent=1) + "\n", encoding="utf-8")
            print(f"f2u census: {len(units)} compiles in {a.archive}'s closure "
                  f"-> {a.out}")
            return 0
        units = json.loads(Path(a.plan).read_text(encoding="utf-8"))
        # absolute: each unit compiles in its own directory, and gcc writes
        # its dump relative to that
        return run(units, Path(a.out).resolve())
    except CensusError as e:
        print(f"error: f2u census: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
