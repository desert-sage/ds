#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""[NDET.1.4]'s double-backend check, part 2: the helpers a row's libds.a calls.

    python3 scripts/release/helper_check.py --cc CC --libds LIBDS_A --out DIR [--nm NM]
        [the row arguments scripts/release/testfloat_check.py takes: --host-cc, --ar, --ldlibs,
         --runner, --exe-suffix, --results-only] [--tininess after|before]
        [--jobs N] [--classify-only | --build-only]
    python3 scripts/release/helper_check.py --prebuilt DIR
        [--runner R] [--tininess after|before] [--jobs N]

A device row is built in one place and judged in another, as part 1 is
(testfloat_check.py's BUILT IN ONE PLACE): `--build-only` derives, classifies
and builds, and writes the bundle (the reference, the harness, whether the row
judges results only, and the covered set); `--prebuilt DIR` judges it, reading
nothing else. The derivation, the classification and every check made with
the row's nm are the build's, so a build that fails them writes no bundle. A
bundle that covers a name this check has no case for is refused.

On a row with no exception flags (--results-only: wasm32) each helper's value
is judged and no flag: the rounding functions as part 1's are, the references
here with no flags to judge, and the environment as far as round to nearest,
the one direction such a row has. The planted floor is fed results only on
every run, native rows included; the planted environment cannot be fed where
no exception is raised, and a native run feeds it.

Part 2 of a double backend's admission ([NDET.1.4]): the helper set the link
uses, `nm -u` of the row's libds and CORE-MATH objects, every helper part 1
(scripts/release/testfloat_check.py) does not exercise covered, the set
derived from the link and never hand-picked.

DERIVED. Every symbol a member of LIBDS_A leaves undefined (`nm -u`, weak
references included) and no member defines. The members are libds's own,
CORE-MATH's and musl's: the release fold adds RE2's and Abseil's, named
`NNN-<name>` (`build_libds_tarball.FOLD_MEMBER`, the fold's one statement of
that shape), and those are left out: the set is the libds and CORE-MATH
objects'. They compute no DS value; what they leave undefined is
printed on every run, so the boundary can be read, not assumed.

CLASSIFIED FAIL-CLOSED. Each symbol is
  - COVERED: a case in runtime/tests/testfloat/ds_helpers.c, judged here;
  - DECLARED: not arithmetic, in DECLARED with its reason; or the RE2 seam's
    C++ calls (a `_Z` symbol that ds_re2.o alone references);
  - REFUSED: the C library's floating-to-integer conversions (LIBM_CONVERSIONS:
    lround, llround, lrint, llrint and their f and l forms), by name;
and anything else fails the check, by name and by the members that call it.

WHY A LIBM CONVERSION IS REFUSED, NOT JUDGED. C leaves its result unspecified
for an operand out of range or not finite, so a reference can only accept
whatever comes back there, and part 1's exclusions rest on the census
(scripts/release/f2u_census.py), which reads what the compiler emits and so
cannot see a conversion a library function makes inside itself. A call to
one would be judged with exactly the operands that have no value left out,
and nothing would hold that no such operand reaches it. The archive calls
none; a call that comes back fails here, and is replaced by a conversion the
census reads.
DECLARED grows only through a reviewed change. Two coverage claims are not
true by construction, and are checked against the row's own objects: a case
reached through a C operator (BY_OPERATOR: the ARM EABI divisions) must leave
its helper undefined in ds_helpers.o, and a conversion part 1 is said to
exercise (PART_1_LOWERED: the ARM EABI int64 <-> double conversions) must be
called by part 1's subject compiled for the row.

JUDGED, never by the program that computed:
  - the rounding functions through part 1's pipeline, as `f64_roundToInt` in
    the matching mode, so SoftFloat judges them. C11 F.10.6 lets floor, ceil,
    trunc and round raise inexact or not (its `rint` / `nearbyint` note), so
    the harness drops that one flag for them and they are judged `-notexact`;
    rint's inexact is C's and is judged `-exact`;
  - everything else against exact arithmetic here: Python's own correctly
    rounded int-to-float for __floatuntidf, integers
    for the runtime-ABI helpers, IEEE 754's rules for fmax, fmin and the
    classifications. Operands are testfloat_gen's, plus targeted draws at each
    helper's edges, which uniform random draws rarely reach. Random draws are
    seeded, so a run is repeatable;
  - the floating-point environment by a scenario against C11 7.6.

The harness leaves out a case with a signalling-NaN operand: no source the
language admits produces one ([NDET.1.4], [RDSC.9.10];
formal/alloy/float_sources.als derives it from the clause that gates each
source). No census shows that the code has no source the spec does not name.
The harness counts each case it leaves out; this counts the same cases in what
it sent, and the two counts must agree.

THE NEGATIVE FIXTURES (formal/FORMAL_METHODS_ARCHITECTURE.md §12.2), fed on
every run, each judged as the helper of its kind is and each required to be
refused: a floor that truncates, an fmax that returns the NaN, a signbit that
compares, a 128-bit product missing a cross term, a u128-to-double in two
roundings, a 64-bit division through double, and an
environment whose update drops the exceptions raised while held. And two
objects derived beside the archive, each of whose calls the classification
must refuse by name: runtime/tests/testfloat/planted_unknown_helper.c's
helper, which no table names, and planted_libm_conversion.c's llround.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import shlex
import struct
import subprocess
import sys
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402,F401
import testfloat_check as tfc  # noqa: E402  (part 1: the reference build and its pipeline)
# `build_libds_tarball` (FOLD_MEMBER) is imported where the derivation reads it:
# a `--prebuilt` run judges on a device that holds no checkout.

SUBJECT = tfc.SUBJECT

# ── the classification ──────────────────────────────────────────────────────

# testfloat_ver's rounding option for each rounding function, f64_roundToInt.
ROUNDING: dict[str, tuple[str, ...]] = {
    "floor": ("-rmin", "-notexact"),
    "ceil": ("-rmax", "-notexact"),
    "trunc": ("-rminMag", "-notexact"),
    "round": ("-rnear_maxMag", "-notexact"),
    "rint": ("-rnear_even", "-exact"),
}
FENV = frozenset({
    "feclearexcept", "fegetenv", "fegetexceptflag", "fegetround", "feholdexcept",
    "feraiseexcept", "fesetenv", "fesetexceptflag", "fetestexcept", "feupdateenv",
    "fesetround", "__fe_dfl_env",
})
# Judged here, in Python; each is a case in ds_helpers.c.
EXACT = frozenset({
    "fmax", "fmin", "__isnand", "__isinfd", "__isfinited", "__signbitd",
    "__popcountdi2", "__clzdi2", "__ctzdi2", "__ashlti3", "__lshrti3", "__multi3",
    "__floatuntidf",
    *("__aeabi_uldivmod", "__aeabi_ldivmod", "__aeabi_uidiv", "__aeabi_uidivmod"),
})
# The ARM EABI divisions, which a target with no divide instruction (the
# ARM1176) calls for C's `/` and `%`. ds_helpers.c reaches each through the
# operator, as libds does, so the helper its case is named for is the
# compiler's choice: the harness object is held to referencing it
# (`_unreferenced`), or the case would judge some other code.
BY_OPERATOR = frozenset({"__aeabi_uldivmod", "__aeabi_ldivmod", "__aeabi_uidiv",
                         "__aeabi_uidivmod"})
# Exercised by part 1, as libds calls it: ds_subject.c's f64_sqrt, and the
# ARM EABI conversions between 64-bit integers and doubles, which VFPv2 has
# no instruction for, so ds_subject.c's i64/ui64 <-> f64 casts compile to
# them on such a row (part 1's i64_to_f64, ui64_to_f64, f64_to_i64 and
# f64_to_ui64). Those four are part 1's only where its subject, compiled for
# the row, references them; `_unreferenced` holds it to that. Part 1 judges
# those four functions on their results where its subject calls the helper
# (testfloat_check.py's HELPER_FUNCTIONS, which this reads).
PART_1_LOWERED = frozenset(tfc.HELPER_FUNCTIONS)
PART_1 = frozenset({"sqrt"}) | PART_1_LOWERED
COVERED = frozenset(ROUNDING) | FENV | EXACT | PART_1

_ALLOC = "allocation: no double in or out"
_MEM = "memory and strings: bytes, no double in or out"
_PROTOBUF = "protobuf-c's runtime: the wire's integers and bytes"
_LINKER = "a symbol the linker or loader defines, not a function"
_CXX_EH = "C++ exception handling (the RE2 seam): no double in or out"
DECLARED: dict[str, str] = {
    "calloc": _ALLOC, "malloc": _ALLOC, "realloc": _ALLOC, "free": _ALLOC,
    "mmap": _ALLOC, "mprotect": _ALLOC, "munmap": _ALLOC,
    "memcmp": _MEM, "memcpy": _MEM, "memmove": _MEM, "memset": _MEM,
    # The fortified forms {harden}'s -D_FORTIFY_SOURCE=3 gives libds's own C;
    # CORE-MATH compiles without it, so a fortified printf is not here.
    "__memcpy_chk": _MEM, "__memset_chk": _MEM,
    "strchr": _MEM, "strcmp": _MEM, "strdup": _MEM, "strlen": _MEM,
    "strncmp": _MEM, "strncpy": _MEM, "strndup": _MEM,
    # clang's lowering of `memcmp(...) == 0` where only equality is read.
    "bcmp": _MEM,
    "qsort": "sorting by a comparator libds supplies: no double in or out",
    "strtol": "integer text parsing: no double in or out",
    "strtoll": "integer text parsing: no double in or out",
    "__ctype_b_loc": "character classification",
    "isspace": "NetBSD's character classification, a function there: no double in or out",
    "clock_gettime": "the monotonic clock, read and never computed on",
    "__clock_gettime50": "NetBSD's clock_gettime",
    "__clock_gettime64": "glibc's clock_gettime with a 64-bit time_t on a 32-bit "
                         "target (clock.c's _TIME_BITS=64)",
    "__errno_location": "errno", "__errno": "NetBSD's errno",
    "__assert_fail": "assert()'s failure path",
    "__assert13": "NetBSD's assert() failure path",
    "__stack_chk_fail": "the stack protector",
    "__stack_chk_guard": "the stack protector",
    "_GLOBAL_OFFSET_TABLE_": _LINKER,
    "__indirect_function_table": _LINKER, "__memory_base": _LINKER,
    "__stack_pointer": _LINKER, "__table_base": _LINKER,
    "__cxa_allocate_exception": _CXX_EH, "__cxa_begin_catch": _CXX_EH,
    "__cxa_end_catch": _CXX_EH, "__cxa_throw": _CXX_EH,
    "__gxx_personality_v0": _CXX_EH,
    # The ARM EHABI's personality routine for a compact unwind-table entry,
    # which a 32-bit ARM target's C++ (ds_re2.o) references in place of a
    # table the generic personality reads.
    "__aeabi_unwind_cpp_pr0": _CXX_EH,
    **{f"protobuf_c_{s}": _PROTOBUF for s in (
        "empty_string", "enum_descriptor_get_value", "message_descriptor_get_field",
        "message_free_unpacked",
        "message_get_packed_size", "message_pack", "message_pack_to_buffer",
        "message_unpack")},
}
# The RE2 seam: libds's own C++ member, whose C++ calls go into RE2, Abseil
# and the C++ runtime, none of which computes a DS double (ds_re2.h).
SEAM_MEMBER = "ds_re2.o"

PLANTED_UNKNOWN = "ds_testfloat_planted_unknown_helper"

# The C library's floating-to-integer conversions, refused wherever the link
# uses one (WHY A LIBM CONVERSION IS REFUSED, above), and the one the planted
# object calls.
LIBM_CONVERSIONS = frozenset(f"{fn}{suffix}" for fn in ("lround", "llround", "lrint", "llrint")
                             for suffix in ("", "f", "l"))
PLANTED_CONVERSION = "llround"

_UNDEF = re.compile(r"^(?P<loc>\S+?):\s+[Uw]\s+(?P<sym>\S+)$")


@dataclass
class Derivation:
    external: dict[str, set[str]]   # symbol -> the derived members calling it
    left_out: dict[str, set[str]]   # symbol -> the folded members calling it


def _nm(nm: list[str], paths: list[Path], *flags: str) -> str:
    done = subprocess.run([*nm, *flags, *map(str, paths)], capture_output=True, text=True)
    if done.returncode != 0:
        sys.exit(f"helper_check: {shlex.join([*nm, *flags])} failed:\n{done.stderr}")
    return done.stdout


def derive(nm: list[str], paths: list[Path]) -> Derivation:
    """`nm -u` over PATHS (archives or objects), less what they define."""
    import build_libds_tarball  # FOLD_MEMBER: what the fold names a member
    defined = set(_nm(nm, paths, "-g", "--defined-only", "-j").split())
    if not defined:
        sys.exit("helper_check: nm read no defined symbol: it cannot read this archive")
    own: dict[str, set[str]] = {}
    folded: dict[str, set[str]] = {}
    for line in _nm(nm, paths, "-A", "-u").splitlines():
        m = _UNDEF.match(line.strip())
        if not m:
            continue
        member = Path(m.group("loc").split(":")[-1]).name
        sym = m.group("sym")
        if sym in defined:
            continue
        into = folded if build_libds_tarball.FOLD_MEMBER.match(member) else own
        into.setdefault(sym, set()).add(member)
    if not own:
        sys.exit("helper_check: the derivation found no undefined symbol in libds's "
                 "own members: it read nothing, and every check below would pass over "
                 "nothing")
    return Derivation(own, {s: m for s, m in folded.items() if s not in own})


def _unreferenced(nm: list[str], obj: Path, claimed: Iterable[str]) -> list[str]:
    """Of CLAIMED, the symbols OBJ does not call: a coverage claim whose call
    the compiler did not make, so what was judged was some other code."""
    called = set(_nm(nm, [obj], "-u", "-j").split())
    return sorted(set(claimed) - called)


@dataclass
class Classification:
    covered: set[str]
    declared: dict[str, str]        # symbol -> reason
    seam: set[str]
    unknown: dict[str, set[str]]    # symbol -> members
    refused: dict[str, set[str]]    # a LIBM_CONVERSIONS symbol -> members


def classify(d: Derivation) -> Classification:
    c = Classification(set(), {}, set(), {}, {})
    for sym, members in d.external.items():
        if sym in LIBM_CONVERSIONS:
            c.refused[sym] = members
        elif sym in COVERED:
            c.covered.add(sym)
        elif sym in DECLARED:
            c.declared[sym] = DECLARED[sym]
        elif sym.startswith("_Z") and members == {SEAM_MEMBER}:
            c.seam.add(sym)
        else:
            c.unknown[sym] = members
    return c


# ── the references ─────────────────────────────────────────────────────────────

OK, UNSPECIFIED = "ok", "unspecified"
M64, M128 = (1 << 64) - 1, (1 << 128) - 1


def _f(b: int) -> float:
    return struct.unpack("<d", struct.pack("<Q", b))[0]


def _b(x: float) -> int:
    return struct.unpack("<Q", struct.pack("<d", x))[0]


def _is_snan(b: int) -> bool:
    return (b & 0x7FF0000000000000) == 0x7FF0000000000000 and \
        (b & 0x000FFFFFFFFFFFFF) != 0 and not b & 0x0008000000000000


# (operands, result, flags) -> OK, UNSPECIFIED or what was wanted. Flags are
# None on a row that has none (results only); an reference then judges the value.
Reference = Callable[[list[int], int, "int | None"], str]


def _minmax(pick: Callable[[float, float], float]) -> Reference:
    def reference(ops: list[int], z: int, flags: int | None) -> str:
        a, b = _f(ops[0]), _f(ops[1])
        if flags:
            return f"raised flags {flags:02X} on quiet operands"
        if math.isnan(a) and math.isnan(b):
            return OK if math.isnan(_f(z)) else "want a NaN"
        if math.isnan(a) or math.isnan(b):
            want = ops[1] if math.isnan(a) else ops[0]
            return OK if z == want else f"want {want:016X}, the number"
        if a == b == 0.0 and ops[0] != ops[1]:
            return OK if z in (ops[0], ops[1]) else "want a zero"  # F.10.9.2: either
        want = _b(pick(a, b))
        return OK if z == want else f"want {want:016X}"
    return reference


def _classifier(test: Callable[[int], bool]) -> Reference:
    def reference(ops: list[int], z: int, flags: int | None) -> str:
        if flags:
            return f"raised flags {flags:02X}"
        return OK if bool(z) == test(ops[0]) else f"want {'true' if test(ops[0]) else 'false'}"
    return reference


def _exp_all_ones(b: int) -> bool:
    return (b & 0x7FF0000000000000) == 0x7FF0000000000000


def _int(fn: Callable[[list[int]], int]) -> Reference:
    def reference(ops: list[int], z: int, flags: int | None) -> str:
        want = fn(ops)
        return OK if z == want else f"want {want:X}"
    return reference


def _floatuntidf(ops: list[int], z: int, flags: int | None) -> str:
    n = ops[0]
    want = _b(float(n))                          # CPython rounds half to even
    want_flags = 0x01 if int(float(n)) != n else 0
    if z != want:
        return f"want {want:016X}"
    if flags is None:                            # a row with no flags: results only
        return OK
    return OK if flags == want_flags else f"want flags {want_flags:02X}, got {flags:02X}"


def _signed64(v: int) -> int:
    return v - (1 << 64) if v >> 63 else v


def _ldivmod(o: list[int]) -> int:
    """C's signed 64-bit `/` and `%`: the quotient truncated toward zero,
    as the high word, and the remainder taking the dividend's sign, as the
    low one."""
    n, d = _signed64(o[0]), _signed64(o[1])
    q = abs(n) // abs(d) * (1 if (n < 0) == (d < 0) else -1)
    return (q & M64) << 64 | (n - q * d) & M64


REFERENCES: dict[str, Reference] = {
    "fmax": _minmax(max),
    "fmin": _minmax(min),
    "__isnand": _classifier(lambda b: _exp_all_ones(b) and bool(b & 0x000FFFFFFFFFFFFF)),
    "__isinfd": _classifier(lambda b: (b & ~(1 << 63)) == 0x7FF0000000000000),
    "__isfinited": _classifier(lambda b: not _exp_all_ones(b)),
    "__signbitd": _classifier(lambda b: bool(b >> 63)),
    "__popcountdi2": _int(lambda o: bin(o[0]).count("1")),
    "__clzdi2": _int(lambda o: 63 - (o[0].bit_length() - 1)),
    "__ctzdi2": _int(lambda o: (o[0] & -o[0]).bit_length() - 1),
    "__ashlti3": _int(lambda o: (o[0] << o[1]) & M128),
    "__lshrti3": _int(lambda o: o[0] >> o[1]),
    "__multi3": _int(lambda o: (o[0] * o[1]) & M128),
    "__floatuntidf": _floatuntidf,
    "__aeabi_uldivmod": _int(lambda o: (o[0] // o[1]) << 64 | o[0] % o[1]),
    "__aeabi_ldivmod": _int(_ldivmod),
    "__aeabi_uidiv": _int(lambda o: o[0] // o[1]),
    "__aeabi_uidivmod": _int(lambda o: o[0] % o[1]),
}
# Each planted wrong helper, and the kind it is judged as.
PLANTED = {"planted_fmax": "fmax", "planted_signbitd": "__signbitd",
           "planted_multi3": "__multi3", "planted_floatuntidf": "__floatuntidf",
           "planted_uldivmod": "__aeabi_uldivmod"}

# ── the operands ────────────────────────────────────────────────────────────

_RNG_SEED = 1472
_RANDOM = 20000


def _edges(width: int) -> list[int]:
    """0..3, each power of two and its neighbours, and the alternating and
    all-ones patterns, within `width` bits."""
    mask = (1 << width) - 1
    out = {0, 1, 2, 3, mask, mask // 3, (mask // 3) << 1, 0x0123456789ABCDEF & mask}
    for k in range(width):
        out |= {(1 << k) & mask, ((1 << k) - 1) & mask, ((1 << k) + 1) & mask,
                (mask ^ (1 << k))}
    return sorted(out)


def _random(width: int, n: int, rng: random.Random) -> list[int]:
    """Random values of random bit lengths, so small and large both occur."""
    return [rng.getrandbits(rng.randint(1, width)) for _ in range(n)]


_F64_TARGETED = sorted({
    0x0000000000000000, 0x8000000000000000, 0x0000000000000001, 0x8000000000000001,
    0x000FFFFFFFFFFFFF, 0x0010000000000000, 0x3FE0000000000000, 0xBFE0000000000000,
    0x3FDFFFFFFFFFFFFF, 0xBFDFFFFFFFFFFFFF, 0x3FF0000000000000, 0xBFF0000000000000,
    0x3FF8000000000000, 0xBFF8000000000000, 0x4004000000000000, 0xC004000000000000,
    0x432FFFFFFFFFFFFF, 0x4330000000000000, 0xC330000000000000, 0x4340000000000000,
    0x43DFFFFFFFFFFFFF, 0x43E0000000000000, 0xC3E0000000000000, 0xC3E0000000000001,
    0x7FEFFFFFFFFFFFFF, 0xFFEFFFFFFFFFFFFF, 0x7FF0000000000000, 0xFFF0000000000000,
    0x7FF8000000000000, 0xFFF8000000000000, 0x7FF8000000000001,
    0x7FF0000000000001, 0xFFF4000000000000,     # signalling: left out, and counted
    *(_b(k + 0.5) for k in range(-20, 20)),
})


def _floatuntidf_targeted() -> list[int]:
    """The rounding of a u128 is decided by bits a uniform
    draw rarely sets. For each width past 53 bits, a 53-bit head followed by a
    tail at, either side of and far below the halfway point, including a
    sticky bit alone in the low 64-bit word."""
    out: set[int] = set()
    heads = (1 << 52, (1 << 52) + 1, (1 << 53) - 1, ((1 << 53) - 1) // 3 | (1 << 52))
    for s in range(1, 76):
        half = 1 << (s - 1)
        tails = {0, 1, half - 1, half, half + 1, (1 << s) - 1}
        if s > 64:
            tails |= {half | (1 << 63), (1 << 63), half + (1 << 64)}
        for head in heads:
            for tail in tails:
                if tail < (1 << s):
                    out.add(head << s | tail)
    return sorted(out)


def _gen(built: dict[str, Path], level: int, *operands: str) -> list[str]:
    done = subprocess.run([str(built["testfloat_gen"]), "-level", str(level), *operands],
                          capture_output=True, text=True)
    if done.returncode != 0 or not done.stdout:
        sys.exit(f"helper_check: testfloat_gen {operands} failed:\n{done.stderr}")
    return done.stdout.splitlines()


def operands(sym: str, built: dict[str, Path]) -> list[str]:
    """The operand lines for a Python-judged helper, in ds_helpers' widths."""
    rng = random.Random(f"{_RNG_SEED}:{sym}")
    h64 = lambda v: f"{v:016X}"                                     # noqa: E731
    h128 = lambda v: f"{v:032X}"                                    # noqa: E731
    if sym in ("fmax", "fmin", "planted_fmax"):
        pairs = [f"{h64(a)} {h64(b)}" for a in _F64_TARGETED for b in _F64_TARGETED]
        return _gen(built, 1, "f64", "2") + pairs
    if sym in ("__isnand", "__isinfd", "__isfinited", "__signbitd", "planted_signbitd"):
        return _gen(built, 2, "f64") + [h64(v) for v in _F64_TARGETED] + \
            [h64(rng.getrandbits(64)) for _ in range(_RANDOM)]
    if sym in ("__popcountdi2", "__clzdi2", "__ctzdi2"):
        vals = _edges(64) + _random(64, _RANDOM, rng)
        if sym != "__popcountdi2":
            vals = [v for v in vals if v]        # the runtime ABI: undefined at 0
        return [h64(v) for v in vals]
    if sym in ("__ashlti3", "__lshrti3"):
        vals = _edges(128) + _random(128, 2000, rng)
        return [f"{h128(v)} {b:08X}" for v in vals for b in range(128)]
    if sym in ("__multi3", "planted_multi3"):
        e = _edges(128)
        return [f"{h128(a)} {h128(b)}" for a in e for b in e] + \
            [f"{h128(rng.getrandbits(128))} {h128(rng.getrandbits(128))}"
             for _ in range(_RANDOM)]
    if sym in ("__floatuntidf", "planted_floatuntidf"):
        return [h128(v) for v in _floatuntidf_targeted() + _edges(128)
                + _random(128, _RANDOM, rng)]
    if sym in ("__aeabi_uldivmod", "__aeabi_ldivmod", "planted_uldivmod",
               "__aeabi_uidiv", "__aeabi_uidivmod"):
        # Every pair of edge values, each sign's extremes among them, and
        # random draws of random lengths. A zero divisor, and INT64_MIN / -1
        # for the signed division, have no C result and are not sent.
        width = 32 if sym in ("__aeabi_uidiv", "__aeabi_uidivmod") else 64
        e = _edges(width)
        pairs = [(n, d) for n in e for d in e] + list(zip(_random(width, _RANDOM, rng),
                                                          _random(width, _RANDOM, rng)))
        bad = (1 << 63, M64) if sym == "__aeabi_ldivmod" else None
        digits = width // 4
        return [f"{n:0{digits}X} {d:0{digits}X}" for n, d in pairs
                if d and (n, d) != bad]
    raise KeyError(sym)


# ── running the harness ─────────────────────────────────────────────────────

@dataclass
class Judged:
    name: str
    passed: bool
    errors: list[str]               # the run's own defects, then the first mismatches
    sent: int = 0
    tested: int = 0
    skipped_snan: int = 0
    unspecified: int = 0
    mismatches: int = 0             # cases the reference refused
    ran: bool = False               # the harness ran and its counts balanced


def judge(harness: list[str], sym: str, reference: Reference, lines: list[str],
          float_in: bool, results_only: bool = False) -> Judged:
    """Run the harness's SYM over LINES and hold every case to REFERENCE; on a
    row with no exception flags (RESULTS_ONLY) the reference is given none to
    judge."""
    done = subprocess.run([*harness, sym], input="".join(f"{ln}\n" for ln in lines),
                          capture_output=True, text=True)
    counts = tfc.SUBJECT_COUNTS.search(done.stderr)
    j = Judged(sym, False, [], sent=len(lines))
    if done.returncode != 0 or not counts or counts.group(1) != sym:
        j.errors.append(f"the harness failed: {done.stderr.strip()[-400:]}")
        return j
    read, j.tested, j.skipped_snan, _, _ = tfc.subject_counts(counts)
    sent_snan = sum(any(_is_snan(int(tok, 16)) for tok in ln.split()) for ln in lines) \
        if float_in else 0
    if read != len(lines) or read != j.tested + j.skipped_snan:
        j.errors.append(f"counts do not balance: sent {len(lines)}, read {read}, "
                        f"tested {j.tested}, skipped {j.skipped_snan}")
    if j.skipped_snan != sent_snan:
        j.errors.append(f"skipped {j.skipped_snan} as signalling NaNs; {sent_snan} were sent")
    out = done.stdout.splitlines()
    if len(out) != j.tested:
        j.errors.append(f"wrote {len(out)} results for {j.tested} cases tested")
    j.ran = not j.errors and j.tested > 0
    for ln in out:
        *ops_hex, z_hex, flags_hex = ln.split()
        verdict = reference([int(t, 16) for t in ops_hex], int(z_hex, 16),
                         None if results_only else int(flags_hex, 16))
        if verdict == UNSPECIFIED:
            j.unspecified += 1
        elif verdict != OK:
            j.mismatches += 1
            if j.mismatches <= 8:
                j.errors.append(f"{ln}: {verdict}")
    if j.mismatches > 8:
        j.errors.append(f"... {j.mismatches - 8} more")
    j.passed = j.ran and not j.mismatches
    return j


_FENV_KEYS = re.compile(r"^(\S+) (-?\d+)$")


def judge_fenv(harness: list[str], scenario: str, results_only: bool = False) -> list[str]:
    """Run the environment scenario and hold each observation to C11 7.6; the
    defects, if any. On a row with no exception flags and only one rounding
    direction (RESULTS_ONLY: wasm32), what C11 7.6 lets such a row show is
    held: round to nearest, read back and set back, and 1/3 rounded so; the
    other directions' and the flags' observations are not judged."""
    done = subprocess.run([*harness, scenario], capture_output=True, text=True)
    if done.returncode != 0:
        return [f"the scenario failed: {done.stderr.strip()}"]
    o = {m.group(1): int(m.group(2)) for m in map(_FENV_KEYS.match, done.stdout.splitlines())
         if m}
    try:
        INEXACT, UNDER, OVER, DIVZ, INV = (o[k] for k in (
            "FE_INEXACT", "FE_UNDERFLOW", "FE_OVERFLOW", "FE_DIVBYZERO", "FE_INVALID"))
        modes = {k: o[k] for k in ("FE_TONEAREST", "FE_DOWNWARD", "FE_UPWARD",
                                   "FE_TOWARDZERO")}
    except KeyError as missing:
        return [f"the scenario did not report {missing}"]
    defects: list[str] = []

    def want(key: str, ok: Iterable[int]) -> None:
        ok = set(ok)
        if o.get(key) not in ok:
            defects.append(f"{key} = {o.get(key)}, want one of {sorted(ok)}")

    # 1/3 and -1/3 rounded in each mode: the low 16 bits of the result.
    third = {"FE_TONEAREST": 0x5555, "FE_DOWNWARD": 0x5555, "FE_UPWARD": 0x5556,
             "FE_TOWARDZERO": 0x5555}
    negthird = {"FE_TONEAREST": 0x5555, "FE_DOWNWARD": 0x5556, "FE_UPWARD": 0x5555,
                "FE_TOWARDZERO": 0x5555}
    want("round.initial", [modes["FE_TONEAREST"]])
    if results_only:
        m = modes["FE_TONEAREST"]
        want(f"round.set.{m}", [0])
        want(f"round.get.{m}", [m])
        want(f"third.{m}", [third["FE_TONEAREST"]])
        want(f"negthird.{m}", [negthird["FE_TONEAREST"]])
        want("default.set", [0])
        want("default.round", [m])
        return defects
    for name, m in modes.items():
        want(f"round.set.{m}", [0])
        want(f"round.get.{m}", [m])
        want(f"third.{m}", [third[name]])
        want(f"negthird.{m}", [negthird[name]])
    # C11 7.6.2.3: raising overflow or underflow may also raise inexact.
    for f in (INEXACT, UNDER, OVER, DIVZ, INV):
        extra = INEXACT if f in (UNDER, OVER) else 0
        want(f"raise.{f}", [0])
        want(f"test.{f}", {f, f | extra})
        want(f"cleared.{f}", {0, extra})
    want("flag.get", [0])
    want("flag.between", [0])
    want("flag.set", [0])
    want("flag.after", [INEXACT | OVER])
    want("env.get", [0])
    want("env.set", [0])
    want("env.round", [modes["FE_DOWNWARD"]])
    want("env.flags", [DIVZ])
    want("hold", [0])
    want("hold.flags", [0])
    want("hold.round", [modes["FE_UPWARD"]])
    want("update", [0])
    want("update.flags", {INV | UNDER, INV | UNDER | INEXACT})
    want("update.round", [modes["FE_UPWARD"]])
    want("default.set", [0])
    want("default.round", [modes["FE_TONEAREST"]])
    want("default.flags", [0])
    return defects


def _harness(row: tfc.Row, covered: Iterable[str], out: Path) -> list[str]:
    """ds_helpers.c, with a case for each covered symbol this row references,
    as the argv that starts it. libds's flags (part 1's SUBJECT_CFLAGS), and
    two more: -fno-builtin, so each call reaches the symbol and not an
    instruction, and -frounding-math, so the environment scenario's divisions
    stay where it put them."""
    have = [f"-DDS_HAVE_{s}" for s in sorted(covered) if s in ROUNDING or s in EXACT]
    exe = out / f"ds_helpers{row.exe_suffix}"
    obj = tfc._compile(row.cc, [*tfc.SUBJECT_CFLAGS, "-fno-builtin", "-frounding-math",
                                f"-I{SUBJECT}", *have], SUBJECT / "ds_helpers.c",
                       out / "ds_helpers.o")
    tfc._run([*row.cc, "-o", str(exe), str(obj), *row.ldlibs], "link ds_helpers")
    return row.argv(exe)


# What a `--build-only` run leaves in its bundle (testfloat_check.py's BUNDLE):
# the reference both judges use, and the harness.
BUNDLED = ("testfloat_gen", "testfloat_ver", "ds_helpers")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    tfc.row_args(ap, cc_required=False)
    ap.add_argument("--nm", default="nm", help="the row's nm (llvm-nm for wasm32)")
    ap.add_argument("--libds", type=Path, help="the row's libds.a")
    ap.add_argument("--out", type=Path, help="a scratch directory")
    ap.add_argument("--tininess", choices=("after", "before"))
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--classify-only", action="store_true",
                      help="derive and classify, with the classification's fixture, "
                           "and run nothing: a row's set read where its code cannot run")
    mode.add_argument("--build-only", action="store_true",
                      help=f"derive, classify and build into --out, write its "
                           f"{tfc.BUNDLE}, and judge nothing: a device row is judged "
                           "where it runs")
    mode.add_argument("--prebuilt", type=Path, metavar="DIR",
                      help=f"judge the programs a --build-only run left in DIR, by its "
                           f"{tfc.BUNDLE}; nothing is derived or compiled")
    a = ap.parse_args(argv[1:])
    failed: list[str] = []
    if a.prebuilt is not None:
        if a.cc or a.libds or a.out or a.results_only:
            ap.error("--prebuilt takes its programs and its judging from the bundle: "
                     "--cc, --libds, --out and --results-only belong to the build")
        try:
            doc, built = tfc.bundle_doc(a.prebuilt, BUNDLED, ("covered",))
        except tfc.BadBundle as e:
            sys.exit(f"helper_check: REFUSED: {e}")
        covered = frozenset(doc["covered"])
        if not covered <= COVERED:
            sys.exit(f"helper_check: REFUSED: {a.prebuilt / tfc.BUNDLE} covers "
                     f"{sorted(covered - COVERED)}, which this check has no case for")
        row = tfc.Row([], [], [], [], shlex.split(a.runner), "", doc["results_only"])
        harness = row.argv(built["ds_helpers"])
        print(f"helper_check: judging {a.prebuilt}, built elsewhere; covered there: "
              f"{' '.join(sorted(covered))}", flush=True)
        return _judge(row, built, harness, covered, a.tininess, a.jobs, failed)
    if not (a.cc and a.libds and a.out):
        ap.error("--cc, --libds and --out are required unless --prebuilt is given")
    if not a.libds.is_file():
        sys.exit(f"helper_check: no libds.a at {a.libds}")
    row, nm = tfc.row_of(a), shlex.split(a.nm)
    a.out.mkdir(parents=True, exist_ok=True)

    # The derivation and its classification.
    d = derive(nm, [a.libds.resolve()])
    c = classify(d)
    print(f"helper_check: {len(d.external)} symbols libds's own, CORE-MATH and musl "
          f"members call and the archive does not define: {len(c.covered)} covered, "
          f"{len(c.declared)} declared not arithmetic, {len(c.seam)} the RE2 seam's C++",
          flush=True)
    print(f"helper_check: covered on this row: {' '.join(sorted(c.covered))}", flush=True)
    left = sorted(s for s in d.left_out if not s.startswith("_Z"))
    print(f"helper_check: left out, called only from the folded RE2/Abseil members: "
          f"{len(d.left_out)} symbols ({len(d.left_out) - len(left)} C++), "
          f"{' '.join(left) or 'none'}", flush=True)
    for sym, members in sorted(c.unknown.items()):
        print(f"helper_check: FAIL {sym}: neither covered nor declared (called from "
              f"{' '.join(sorted(members))})", flush=True)
        failed.append(sym)
    for sym, members in sorted(c.refused.items()):
        print(f"helper_check: FAIL {sym}: a C library floating-to-integer conversion, "
              f"whose result C leaves unspecified where the census cannot see the "
              f"operand (called from {' '.join(sorted(members))})", flush=True)
        failed.append(sym)
    if not c.refused:
        print(f"helper_check: no C library floating-to-integer conversion is called "
              f"({' '.join(sorted(LIBM_CONVERSIONS))})", flush=True)

    # The classification's fixture: a planted object beside the archive.
    planted_obj = tfc._compile(row.cc, ["-O2"], SUBJECT / "planted_unknown_helper.c",
                               a.out / "planted_unknown_helper.o")
    with_plant = classify(derive(nm, [a.libds.resolve(), planted_obj]))
    if set(with_plant.unknown) - set(c.unknown) == {PLANTED_UNKNOWN}:
        print(f"helper_check: the classification's fixture is refused: "
              f"{PLANTED_UNKNOWN} is neither covered nor declared", flush=True)
    else:
        failed.append("the classification's fixture")
        print(f"helper_check: FAIL the classification's fixture: it let "
              f"{PLANTED_UNKNOWN} through ({sorted(with_plant.unknown)})", flush=True)
    # And the refusal's: a planted object that calls llround, compiled so the
    # call is the library's.
    planted_conv = tfc._compile(row.cc, ["-O2", "-fno-builtin"],
                                SUBJECT / "planted_libm_conversion.c",
                                a.out / "planted_libm_conversion.o")
    with_conv = classify(derive(nm, [a.libds.resolve(), planted_conv]))
    if set(with_conv.refused) - set(c.refused) == {PLANTED_CONVERSION}:
        print(f"helper_check: the conversion fixture is refused: {PLANTED_CONVERSION} "
              f"is a C library floating-to-integer conversion", flush=True)
    else:
        failed.append("the conversion fixture")
        print(f"helper_check: FAIL the conversion fixture: it let {PLANTED_CONVERSION} "
              f"through (refused {sorted(with_conv.refused)}, covered "
              f"{sorted(with_conv.covered & LIBM_CONVERSIONS)})", flush=True)

    # Part 1's claim on the lowered conversions: its subject, compiled for
    # this row, calls each one this row's archive does.
    lowered = c.covered & PART_1_LOWERED
    if lowered:
        subject = tfc._compile(row.cc, [*tfc.SUBJECT_CFLAGS, f"-I{tfc.LIBDS_SRC}"],
                               SUBJECT / "ds_subject.c", a.out / "part1" / "ds_subject.o")
        for sym in _unreferenced(nm, subject, lowered):
            failed.append(sym)
            print(f"helper_check: FAIL {sym}: classified as part 1's, and part 1's "
                  f"subject, compiled for this row, does not call it", flush=True)
        print(f"helper_check: part 1's subject calls {' '.join(sorted(lowered))} on "
              f"this row", flush=True)

    if a.classify_only:
        if failed:
            print(f"helper_check: FAILED: {', '.join(failed)}", flush=True)
            return 1
        print("helper_check: classified; nothing run (--classify-only)", flush=True)
        return 0

    built = tfc.build_reference(row.host_cc, row.ar, a.out)
    harness = _harness(row, c.covered, a.out)
    by_operator = c.covered & BY_OPERATOR
    missing = _unreferenced(nm, a.out / "ds_helpers.o", by_operator)
    for sym in missing:
        failed.append(sym)
        print(f"helper_check: FAIL {sym}: ds_helpers.c's case for it does not call "
              f"it; the compiler lowered its operator to other code", flush=True)
    if by_operator and not missing:
        print(f"helper_check: ds_helpers.o calls {' '.join(sorted(by_operator))}, "
              f"each from the case named for it", flush=True)
    if a.build_only:
        if failed:
            print(f"helper_check: FAILED: {', '.join(failed)}", flush=True)
            return 1
        exe = a.out / f"ds_helpers{row.exe_suffix}"
        progs = {"testfloat_gen": built["testfloat_gen"],
                 "testfloat_ver": built["testfloat_ver"], "ds_helpers": exe}
        bundle = a.out / tfc.BUNDLE
        bundle.write_text(json.dumps(
            {"programs": {k: p.relative_to(a.out).as_posix() for k, p in progs.items()},
             "results_only": row.results_only, "covered": sorted(c.covered)},
            indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(f"helper_check: derived, classified and built, not judged: {bundle} "
              f"({len(c.covered)} covered, {len(c.declared)} declared)", flush=True)
        return 0
    return _judge(row, built, harness, frozenset(c.covered), a.tininess, a.jobs, failed,
                  len(c.declared))


def _judge(row: tfc.Row, built: dict[str, Path], harness: list[str],
           covered: frozenset[str], tininess: str | None, jobs: int,
           failed: list[str], declared: int | None = None) -> int:
    """Run and judge every case for the COVERED helpers, and the planted ones,
    adding each failure to FAILED; the check's status. A `--prebuilt` run is
    this alone, and has no DECLARED count: the classification was the build's."""
    if row.results_only:
        print("helper_check: RESULTS ONLY: this row raises no exception flags; each "
              "helper's value is judged, and no flag", flush=True)

    # The rounding functions, and the planted floor, through part 1's pipeline:
    # the planted one results only on every run, as part 1's fma is.
    rounding = [s for s in ROUNDING if s in covered]
    modes = (True,) if row.results_only else (False, True)
    floor_fn = tfc.Function("f64_roundToInt", ("f64",), ROUNDING["floor"], 2)
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        runs = {s: pool.submit(tfc.pipeline, built, [*harness, s],
                               tfc.Function("f64_roundToInt", ("f64",), ROUNDING[s], 2),
                               tininess, row.results_only)
                for s in rounding}
        planted_floor = {m: pool.submit(tfc.pipeline, built, [*harness, "planted_floor"],
                                        floor_fn, tininess, m) for m in modes}
        for s, r in runs.items():
            o = r.result()
            print(f"helper_check: {'ok  ' if o.passed else 'FAIL'} {s} (f64_roundToInt "
                  f"{' '.join(ROUNDING[s])}, level 2): {o.generated} generated, "
                  f"{o.tested} tested, {o.judged} judged, {o.skipped_snan} with a "
                  f"signalling-NaN operand, which no source the language admits "
                  f"produces", flush=True)
            if not o.passed:
                print(o.shown, flush=True)
                failed.append(s)
        for m, p in planted_floor.items():
            judging = "results only" if m else "results and flags"
            if p.result().refused_by_ver:
                print(f"helper_check: the planted floor (truncation) is refused "
                      f"({judging})", flush=True)
            else:
                failed.append(f"planted_floor ({judging})")
                print(f"helper_check: FAIL the planted floor passed ({judging}):\n"
                      + p.result().shown, flush=True)

    # Everything else against exact arithmetic.
    for sym in sorted(s for s in EXACT if s in covered):
        j = judge(harness, sym, REFERENCES[sym], operands(sym, built), sym in _FLOAT_IN,
                  row.results_only)
        note = f", {j.unspecified} unspecified by C" if j.unspecified else ""
        snan = (f", {j.skipped_snan} with a signalling-NaN operand, which no "
                f"source the language admits produces" if j.skipped_snan else "")
        print(f"helper_check: {'ok  ' if j.passed else 'FAIL'} {sym}: {j.sent} sent, "
              f"{j.tested} tested{snan}{note}", flush=True)
        if not j.passed:
            print("  " + "\n  ".join(j.errors), flush=True)
            failed.append(sym)
    for planted, kind in PLANTED.items():
        j = judge(harness, planted, REFERENCES[kind], operands(planted, built),
                  kind in _FLOAT_IN, row.results_only)
        if j.ran and j.mismatches:
            print(f"helper_check: the planted {kind} is refused ({j.mismatches} cases)",
                  flush=True)
        else:
            failed.append(planted)
            print(f"helper_check: FAIL the planted {kind} passed "
                  f"({'; '.join(j.errors) or 'no error found'})", flush=True)

    # The environment.
    if covered & FENV:
        defects = judge_fenv(harness, "fenv", row.results_only)
        judging = " (round to nearest only)" if row.results_only else ""
        print(f"helper_check: {'ok  ' if not defects else 'FAIL'} the floating-point "
              f"environment{judging} ({' '.join(sorted(covered & FENV))})", flush=True)
        if defects:
            print("  " + "\n  ".join(defects), flush=True)
            failed.append("fenv")
    if row.results_only:
        # Its defect is exceptions lost across feholdexcept/feupdateenv, which
        # a row raising none cannot show; a native run feeds it every time.
        print("helper_check: the planted environment is not fed here: this row "
              "raises no exceptions for it to lose", flush=True)
    elif judge_fenv(harness, "planted_fenv"):
        print("helper_check: the planted environment (an update that drops the held "
              "exceptions) is refused", flush=True)
    else:
        failed.append("planted_fenv")
        print("helper_check: FAIL the planted environment passed", flush=True)

    if "sqrt" in covered:
        print("helper_check: sqrt is part 1's (f64_sqrt, as libds calls it)", flush=True)
    if failed:
        print(f"helper_check: FAILED: {', '.join(failed)}", flush=True)
        return 1
    decl = f", {declared} declared" if declared is not None else ""
    print(f"helper_check: {len(covered)} helpers covered{decl}, no errors found",
          flush=True)
    return 0


# The Python-judged helpers whose operands are f64, and so carry the
# signalling-NaN exclusion; the harness's table says the same.
_FLOAT_IN = frozenset({"fmax", "fmin", "__isnand", "__isinfd", "__isfinited",
                       "__signbitd"})


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
