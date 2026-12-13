#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""b2d_census.py — every site where bits become a double in an archive's code.

    python3 scripts/release/f2u_census.py plan --buildfile libds.build \\
        --archive runtime/src/libds/libds.a --out .build/f2u/ci.plan.json
    python3 scripts/release/b2d_census.py run --plan .build/f2u/ci.plan.json \\
        --archive runtime/src/libds/libds.a --out .build/b2d/ci

[NDET.1.4] lets the double-backend check leave a signalling-NaN operand out
only where it is shown that no such operand reaches the operation.
formal/alloy/float_sources.als shows that the nine value sources the spec
names produce none, and says what it does not check: that the code has no
other entry for bits into a double. This is that check. Every place a
floating value comes into being, other than as the result of an admitted
operation, is found in the compiler's own reading of the code and given one
disposition, or the run fails naming it.

## Terms

A floating type is `float`, `double` or `long double`, and a type holds one
when a member at any depth is one. An operation is arithmetic, a comparison,
a format or integer conversion, or a call that computes on the value; a
store, a copy, passing the value and reading its bits are not operations.

## The sites

    A  bytes into floating storage: a memcpy or memmove whose destination
       holds a floating type and whose source is not that type; a store
       through MEM at a type that is not the object's, neither floating, into
       storage holding one; and a pointer made by a conversion or a copy from
       a pointer to such storage, which stands for every store through it: to
       a scalar type that is not floating, to void unless const, or, from a
       floating scalar, to an aggregate or to a pointer (`pointer_into`). A
       pointer handed to a call is the call's (the copy family, the memset
       family, or F); handed to a function of the closure at a parameter
       that is a pointer to void and not const, it is a site of the call's,
       judged by callee and parameter (`handed`, WRITES_THROUGH). A variable
       of a pointer-to-void type made anywhere in its function from a
       pointer to such storage carries that storage to every copy and call
       it reaches (`carry`)
    B  a union holding a floating member beside one that does not: every
       read of the floating member, and every store to another member
    C  a reinterpreting access: a view conversion to a floating type, a read
       through MEM at a floating type of storage of another type, and a
       pointer to a floating type converted from any other pointer or from
       an integer (the conversion stands for every read through it)
    D  a wire field: every read of a floating member of a struct a generated
       `.pb-c.h` declares, and, for a oneof holding one, B's reads and stores.
       Every floating field of proto/ is read by such a site, or is one libds
       decodes with its own reader (WIRE_DECODED_BY_LIBDS). A struct whose
       declaring file no dump shows is UNKNOWN when it is named as protobuf-c
       names a message (`<Package>__<Message>`), and libds's own otherwise
    E  the host boundary, what a shipped header declares: a union's sites, as
       B's (its reads of the floating member and its stores to another); a
       read of a struct's floating member; and a floating parameter of a
       function, at its definition. Each is judged by the function it is in.
       Every parameter of a shipped function that is or points to floating
       storage has a HOST_PARAMS entry, the set derived from gcc's
       -aux-info over the shipped headers; a pointer to a record they declare
       and do not define is opaque to the host. A host callback's result is
       F's
    F  a call out of the closure that returns a floating value or is passed
       a pointer to floating storage. The closure is the functions the
       archive defines strongly, and the weak definitions in namespace `ds`:
       an integrator's definition of any other weak name, a C one included,
       replaces libds's at link
    G  a NaN the code spells, in a statement or in an initializer

## How the code is read

The plan is f2u_census.py's: the archive's compiles, read from the graph, so
the units, flags and defines are the archive's. Each unit is compiled again
with its own argv and `-g`, to an object thrown away, and four things are
read from that compile:

- the GIMPLE as gimplification leaves it, before any pass
  (`-fdump-tree-gimple-lineno`): the statements, with the location of each
  and of each reference inside it, and every local's declared type. The
  sites are read here, where a memcpy is still a call;
- the `ssa` dump: the types of the temporaries the GIMPLE dump uses and does
  not declare, which keep their names;
- the front end's raw tree (`-fdump-tree-original-raw`): the types of the
  globals and callees each function names, its callees' prototypes, its
  static data's initializers, and where each struct or union whose member
  it names is declared;
- the object's debug information (`readelf --debug-dump=info`): every
  struct, class and union with all its members and bases. The raw tree
  names only the members a function uses. In a C++ unit it also types what
  GIMPLE names too loosely to: a parameter (GIMPLE names a class template's
  instance by its bare name), a function's result, and a variable by its
  linkage name or at namespace scope.

A C++ unit is dumped with `-asmname`, so a function is keyed by its
mangled name, and the ssa dump's `;; Function` lines map each printed
header to that name.

Every operand of a statement is typed from these, and a site is decided by
its types. A decision a type it cannot find would settle is never
guessed: it fails the run by name (UNKNOWN), as does a statement the reader
cannot parse, a floating va_arg, and an asm statement with an operand that
may hold a floating value. An asm with an empty template whose every such
output is write-only and tied to an input of its own type, or of its
element type where the output is a vector, is none: it emits no
instruction, and each output is its input's bits (a vector's other lanes
are storage nothing wrote). `-MD` beside the dumps
names the headers each unit read, so a declaration's file is resolved to
its path.

## Entries

Each site ends as exactly one disposition: a source, by its name in
float_sources.als (SOURCES), `carried` (the bits are a Float the runtime
stored there) or `no operand` (no operation in the closure takes the value).
The tables hold them, each entry with the number of sites its argument was
written for, every line its argument stands on, by file and text, and every
file it pins, by sha256:

- SITES, by category, file and the site line's whole text; an entry for a
  site in a vendored file VENDORED does not judge whole (fast_float's
  header) pins the file, since the arithmetic is between the lines it names;
- UNIONS, B's, by union: its reads and its stores, in total and by the
  function they are in, so a read or a store in a function the entry does
  not name has no entry; and, where the tag is tested by a function's
  callers and not at its stores, how many calls each such function has in
  the closure;
- HOST_UNIONS, E's sites, by subject (a union, a struct's member, or a
  function's parameter), file and function: the function's reads and
  stores, so a read or a store in a function no entry names has no entry.
  A host union carries values of several sources, and each function's
  entry names the one its reads are;
- HOST_PARAMS, E's bound, by function and parameter index: each
  floating-holding parameter of a shipped function, in or out;
- TRANSFERS, B's for a union a compiler writes to move a value between two
  types of one size (mmc's float in a word): the form of one transfer, its
  reads and stores at one place, which each place it is read or stored at
  has a whole number of times;
- CALLEES, F's direct calls, by callee: an `Operation` callee is one part 2
  (scripts/release/helper_check.py) covers; one compiled outside the closure
  from a source the census reads whole (`judged_in`); or one outside every
  closure the census reads (Mercury's library) that reduces to operations
  part 1 or part 2 covers, or to a constant no NaN (`reduces_to`); or the
  run fails;
- WRITES_THROUGH, A's sites at a call, by callee and parameter: what the
  callee stores through the parameter, a fact about the callee that holds
  for any storage a caller hands it, so it keeps no count, unless its
  argument is about its callers' storage, when it counts their sites.

An entry whose argument is about every reader of a member (`member`) names
those readers, by file and function: a function that reads the member and
is not named re-opens it. Within those functions the member's value is
followed (`watched_members`), and a write through it, or the value handed
on to where it is not followed, is an A site (F out of the closure).

Each type the census reads keeps a pointer's const: a pointer to const void
stores nothing, so neither its conversion nor a parameter of its type is a
site.

## Fail-closed

A site with no entry; an entry that matches no site in a unit the run read;
an entry whose sites (a union's reads or stores, a function's callers) are
another number than it states; a reader of a member an entry speaks for that
the entry does not name, and one it names that reads it no longer; a weak
object outside namespace `ds` a unit reads that may hold a floating value
(an integrator's definition replaces it, so its value is not libds's); a
place a TRANSFERS union is read or stored
at that is not its form; a line an entry stands on that is no longer
in its file; a file an entry pins that is not at its sha256; anything UNKNOWN; a unit of the plan the run did not read; a
source set the bound names of which the run read no unit (f2u_census.py's
ARCHIVE_SCOPE); a disposition that is none of the eleven; a floating field of
proto/ that no D site reads and WIRE_DECODED_BY_LIBDS does not name; a
floating parameter of a shipped function no E site reads, a floating-holding
one HOST_PARAMS does not name, an entry there for none, and a parameter of a
type the census cannot read; an entry whose callers name a weak definition
outside namespace `ds`; a definition the archive holds in a vendored
namespace libds renames into `ds` (`fast_float`, Dragonbox's `jkj`); and either
negative fixture not refused. Each fails the run, by name. The run prints the
sites mapped to each disposition, zero included.

What re-opens an entry is its line, its count, the lines it names, the files
it pins, the readers of the member it speaks for, and nothing else: an
argument can stop holding while all of them stand.

## The negative fixture, on every run

runtime/tests/testfloat/b2d_planted.c holds sites of each kind, declared
nowhere: A (a copy, a store at uint64_t into a double, an unsigned char
pointer made from a double's address, directly and through an unstored
pointer to void, two pointers to void made from one, a copy through one of
them, a double's address handed to a function of the unit at a
pointer-to-void parameter, and through the value of a watched `void *`
member, PLANTED_MEMBER, a copy, a store, a store beside an index of 1, and
the value handed to a function of the unit at a pointer-to-void
parameter), B (a store and a read), C (twice: a cast of a
uint64_t pointer, and one through an unstored pointer to void), D (a
read of b2d_planted.pb-c.h's member), E (a store and a read of libds.h's
ds_slot_value_t, a read of ds_slot_desc_t's tolerance, and a definition of
ds_json_new_float), F (twice: a call returning a double, and a call out of
the closure handed a pointer to void made from a double's address) and G
(twice). It also makes a pointer to const void from a double's address and
hands it, and the address itself, at a pointer-to-const-void parameter,
which are no sites. Each run compiles it with the argv of the archive's
first C unit, and fails unless exactly those twenty-five are reported,
each with no entry.

A run of the archive also compiles the fast_float unit again with its argv
less `-Dfast_float=ds::fast_float`, and fails unless that object holds a
definition in the unrenamed namespace, the one the archive must not.

## What this run reads, and what it does not yet

It reads libds's own C and C++, and the vendored arithmetic, CORE-MATH (or,
on a row with no 128-bit integer, its portable 128-bit layer for the seven
wide functions) and musl's units libds compiles (READ_SETS), under the
row's compiler: gcc's and g++'s here, clang's in b2d_clang.py. VENDORED
judges each vendored file whole. libds's C++ units are its RE2 seam and
its two Float-text units, and the census reads every function they define,
those of the headers they include as well: fast_float, Dragonbox, RE2's and
the C++ library's. SITES judges fast_float's sites by line.

`run-mercury` reads the Mercury runtime's generated C: f2u_census.py's
Mercury units, every runtime module's C under the flags `mmc` states. The
closure is the objects `mmc` leaves under Mercury/os/, and the judgment is
MERCURY_TABLES', bound in the place of libds's for the run. D's and E's
bounds are libds's wire structs and shipped headers, and are not applied
there. The planted file is read under the first module's flags, with the
libds headers it includes. libds's functions in mercury_foreign.o and
Mercury's library are calls out of that closure (F).

Every call into Mercury's library is resolved to the module that defines
it, read from the installed libmer_std.a and libmer_rt.a, and the run fails
on a call into a module that makes a value from type information
(construct, deconstruct, univ, type_desc) whatever the callee's name, a
private_builtin unsafe cast called and not inlined, a Mercury callee no
library module defines, and a function of the library named outside a call
(library_refusals): the bound MR_Float_Word's argument rests on. Its
negative fixture is a fragment written from the installed library on every
run, with a call into construct, a call to a name no module defines, a
library procedure named without a call and, where the four modules define
one, a call to a function of theirs not named `mercury__…`, read as a
runtime module is and refused for each; the run says which, or that they
define none.

A unit of the plan the run does not read fails it, named under NOT READ: one
whose source is outside READ_SETS, or one a compiler other than gcc or clang
compiles. A Mercury run's units are the runtime's modules, each read.

## What it leaves out (formal/FORMAL_METHODS_ARCHITECTURE.md §12.1)

The bound is f2u_census.py's: outside it are the fold's RE2 and Abseil,
protobuf-c, the C library, the toolchain's helpers, `bin/dsc` and the
bindings' glue. The census does not show that a copy moves bits unchanged
(the row's ABI), what storage read before anything wrote it holds, that a
`void *` converted to a pointer to an aggregate addresses storage written as
that aggregate, nor anything of a pointer to one aggregate made from a
pointer to another (A's second form reads a pointer to a scalar), or
anything about memset, whose eight equal bytes are never a
signalling NaN. Nor does it count a union's stores to its tag: a union's
entry names where the tag is made floating, and a new such store re-opens
nothing. Of a watched member's value it does not read a store through a
pointer to an aggregate of the aggregate's own type made from it (the
aggregate bound above), the value returned, or the member's address handed
on or stored: the function doing each is a reader the entry names, and what
its caller or callee writes is not read.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import f2u_census as fc  # noqa: E402  (the plan, the compile argv, the paths)

CensusError = fc.CensusError

PLANTED = "runtime/tests/testfloat/b2d_planted.c"
# What the planted file must yield: one site of each kind, by category, the
# B site's direction, and the line's text.
PLANTED_SITES = {
    ("A", "", "memcpy(&d, &bits, sizeof d);"),
    ("B", "store", "w->i = i;"),
    ("B", "read", "return w->f;"),
    ("C", "", "return *(const double *) bits;"),
    ("F", "", "return ds_b2d_planted_external();"),
    ("G", "", "return NAN;"),
    ("G", "", 'return __builtin_nans("");'),
    ("D", "read", "return m->planted_val;"),
    ("E", "store", "v->v.i = i;"),
    ("E", "read", "return v->v.f;"),
    ("E", "read", "return d->tolerance;"),
    ("A", "", "*(uint64_t *) &d = bits;"),
    ("A", "", "unsigned char *p = (unsigned char *) &d;"),
    ("E", "read", "ds_result_t ds_json_new_float(double v, ds_json_t **out)"),
    ("A", "", "void *v = &d;"),
    ("A", "", "memcpy(v, &bits, sizeof bits);"),
    ("A", "", "ds_b2d_planted_sink(&d);"),
    ("A", "", "void *o = &d;"),
    ("F", "", "ds_b2d_planted_sink_out(o);"),
    ("A", "", "unsigned char *q = (unsigned char *)(void *)&d;"),
    ("C", "", "double *w = (double *)(void *)&bits;"),
    ("A", "", "memcpy(b->v, &bits, sizeof bits);"),
    ("A", "", "*(uint64_t *) b->v = bits;"),
    ("A", "", "((uint64_t *) b->v)[1] = bits;"),
    ("A", "", "ds_b2d_planted_sink(b->v);"),
}

SOURCES = ("HostAssert", "CallArgument", "ExternalFact", "ReplayedFact",
           "HostConversion", "TextParse", "JsonFloat", "Operation", "ArtefactLiteral")
DISPOSITIONS = SOURCES + ("carried", "no operand")

# The categories this run reads, and those it names as not read yet.
READ_CATEGORIES = "ABCDEFG"
NOT_READ_CATEGORIES: dict[str, str] = {}
# The units this run reads: libds's own C and C++, and the vendored arithmetic
# in C (CORE-MATH, and musl's units libds compiles: `fma` and its `scalbn`),
# whose sites VENDORED judges by file. A unit of the plan outside them fails
# the run (`partition`).
READ_SETS: dict[str, tuple[str, ...]] = {
    "libds's own C and C++": ("runtime/src/libds/",),
    "CORE-MATH": ("vendor/core-math/src/binary64/",),
    "CORE-MATH's portable 128-bit layer": ("vendor/core-math-u128/binary64/",),
    "musl's libm": ("vendor/musl/src/math/",),
}
# The vendored sets, whose every file VENDORED judges whole.
VENDORED_SETS = ("vendor/core-math/src/binary64/", "vendor/core-math-u128/binary64/",
                 "vendor/musl/src/math/")
# Where every vendored file is. One outside VENDORED_SETS (a header a libds
# C++ unit includes) has its sites judged by line in SITES, and each such
# entry pins the file.
VENDOR_ROOT = "vendor/"
# The categories a VENDORED entry counts. A vendored file's F sites are
# CALLEES's, so part 2's coverage holds for them as for libds's own.
VENDORED_CATEGORIES = "ABCG"

_TARBALL = "scripts/release/build_libds_tarball.py"


def shipped_headers() -> frozenset[str]:
    """The headers a libds tarball ships (`include/libds.h` and
    `include/internal/`), as build_libds_tarball.py copies them: a union one
    declares is the host's, E's. A union a generated `.pb-c.h` declares is a
    wire message's, D's."""
    text = (REPO / _TARBALL).read_text(encoding="utf-8")
    got = frozenset(re.findall(r'shutil\.copy\("(runtime/[^"]+\.h)",\s*stage\s*/\s*"include"',
                               text))
    if "runtime/include/libds.h" not in got:
        raise CensusError(f"{_TARBALL} copies no runtime/include/libds.h into a tarball's "
                          f"include/: the census cannot tell the host's unions from "
                          f"libds's own")
    return got

@dataclass(frozen=True)
class HostDecl:
    """A function a shipped header declares, as gcc's -aux-info gives it."""
    name: str
    file: str
    line: int
    params: tuple[str, ...]           # each parameter's type, as gcc prints it


_AUX = re.compile(r"^/\* (?P<file>.+?):(?P<line>\d+):\w+ \*/ (?P<decl>.*);\s*$")


def parse_aux(text: str, cwd: str, shipped: frozenset[str]) -> list[HostDecl]:
    """`-aux-info`'s prototypes, those of a function a shipped header
    declares. A line the parser cannot split is a CensusError: the bound is
    derived from these, so a lost one would shrink it."""
    out = []
    for line in text.splitlines():
        m = _AUX.match(line)
        if not m:
            continue
        file = fc._repo_path(m["file"], cwd)
        if file not in shipped:
            continue
        decl = m["decl"].rstrip()
        if not decl.endswith(")"):
            raise CensusError(f"-aux-info: a declaration of {file} the census cannot read: "
                              f"{decl}")
        depth, i = 0, len(decl) - 1
        while i >= 0:
            depth += {")": 1, "(": -1}.get(decl[i], 0)
            if depth == 0:
                break
            i -= 1
        name = re.search(r"(\w+)\s*$", decl[:i])
        if i < 0 or name is None:
            raise CensusError(f"-aux-info: a declaration of {file} the census cannot read: "
                              f"{decl}")
        params = [p.strip() for p in split_params(decl[i + 1:-1])]
        if params == ["void"]:
            params = []
        out.append(HostDecl(name[1], file, int(m["line"]), tuple(params)))
    return out


def classify_param(text: str, types: Types) -> str:
    """What a shipped function's parameter is to the census: `floating`, a
    floating value passed by value; `holding`, a pointer or an aggregate from
    which storage holding one is reachable, through any number of pointers
    and pointer members (reaches_float); `none`; or `unknown`. A pointer to a
    function is a callback, whose calls are F's. A pointer to a record the
    shipped headers declare and do not define is opaque to the host, which
    can write none of its members. A record the census finds no declaration
    of is `unknown`: a name -aux-info and the debug information spell apart,
    or a type the debug information lost, could hold a double."""
    t = ty_of_text(text, types)
    if t[0] == "unknown":
        return "unknown"
    if is_floating(t):
        return "floating"
    target = t[1] if t[0] == "ptr" else t
    if target[0] == "fn":
        return "none"
    if target[0] == "rec":
        r = types.record(target[1])
        if r is None:
            return "unknown"
        if r.fields is None:
            return "none" if t[0] == "ptr" else "unknown"
    hf = reaches_float(target, types)
    return "holding" if hf else ("unknown" if hf is None else "none")


def reaches_float(t: Ty | None, types: Types, seen: frozenset = frozenset()) -> bool | None:
    """Whether storage a value of type `t` reaches holds a floating value,
    through pointers, pointer members and aggregates: None where the census
    cannot tell. A pointer to a function reaches nothing, a callback's calls
    being F's; a record declared and not defined ends the walk, opaque to the
    host; a record the census finds no declaration of makes it None."""
    if t is None:
        return None
    k = t[0]
    if k == "real":
        return True
    if k in ("int", "void", "fn"):
        return False
    if k in ("ptr", "arr", "vec", "cplx"):
        return reaches_float(t[1], types, seen)
    if k == "rec":
        if t[1] in seen:
            return False
        r = types.record(t[1])
        if r is None:
            return None
        if r.fields is None:
            return False
        got = [reaches_float(ft, types, seen | {t[1]}) for _, ft in r.fields]
        return True if any(g is True for g in got) else (None if None in got else False)
    return None


def wire_message(key: str) -> str:
    """A protobuf-c record's message, as proto/ names it: `Ds__V1__Slot` is
    `Slot`, and a oneof's union, `Ds__V1__Arg.<anonymous>`, is its message's."""
    return key.split(".", 1)[0].rsplit("__", 1)[-1]


_PROTO_OPEN = re.compile(r"^\s*(?:(message|enum)\s+(\w+)|oneof\s+\w+)\s*\{")
_PROTO_FLOAT = re.compile(r"^\s*(?:optional\s+|repeated\s+)?(?:double|float)\s+(\w+)\s*=")


def proto_floats() -> list[tuple[str, str, str]]:
    """Every floating field proto/ declares: (the .proto's stem, its message,
    the field). D's bound: each must be read by a D site, or be one libds
    decodes with its own reader (WIRE_DECODED_BY_LIBDS)."""
    out = []
    for p in sorted((REPO / "proto").glob("*.proto")):
        stack: list[str | None] = []
        for line in p.read_text(encoding="utf-8").splitlines():
            code = line.split("//", 1)[0]
            m = _PROTO_OPEN.match(code)
            opens = code.count("{")
            if m:
                stack.append(m[2] if m[1] == "message" else None)
                opens -= 1
            # A field can follow its message's `{` on the same line.
            if (f := _PROTO_FLOAT.match(code[m.end():] if m else code)):
                msg = next((s for s in reversed(stack) if s), None)
                if msg is None:
                    raise CensusError(f"{p.relative_to(REPO)}: the floating field {f[1]} is "
                                      f"in no message the census can find")
                out.append((p.stem, msg, f[1]))
            stack.extend([None] * opens)
            for _ in range(code.count("}")):
                if stack:
                    stack.pop()
    if not out:
        raise CensusError("proto/ declares no floating field: D's bound would be empty, "
                          "and a census of no field certifies nothing")
    return out


# The copies, each (destination, source, length) first. NetBSD's
# _FORTIFY_SOURCE (<ssp/string.h>) calls its `__*_ichk` wrapper where the
# destination's size is unknown, and the `__builtin___*_chk` builtin where it
# is known.
MEMCPY_FAMILY = frozenset({
    "memcpy", "memmove", "__builtin_memcpy", "__builtin_memmove",
    "__builtin___memcpy_chk", "__builtin___memmove_chk", "mempcpy",
    "__builtin_mempcpy", "__builtin___mempcpy_chk",
    "__memcpy_ichk", "__memmove_ichk", "__mempcpy_ichk"})
# Writes of equal bytes, no site (the census's bound: eight equal bytes are
# never a signalling NaN). `.DEFERRED_INIT` and `__builtin_clear_padding`
# are -ftrivial-auto-var-init's initialization of an automatic variable and
# its padding, which libds's hardening sets to zero.
MEMSET_FAMILY = frozenset({"memset", "__builtin_memset", "__builtin___memset_chk",
                           "__memset_ichk", ".DEFERRED_INIT", "__builtin_clear_padding"})
def copy_name(callee: str) -> str:
    """A copy's function as the source spells it: `memcpy` for
    `__builtin___memcpy_chk` and `__memcpy_ichk`. NetBSD's fortified
    `memcpy` is both calls, the checked builtin and the wrapper, on two arms
    of one test: one copy, so one site."""
    return re.sub(r"_i?chk$", "", re.sub(r"^(?:__builtin_+|__)", "", callee))


# The size of the object a pointer addresses, a fortify check's bound: it
# reads no value through the pointer and makes no double, so it is no call,
# and its operand is no access.
OBJECT_SIZE = frozenset({"__builtin_object_size", "__builtin_dynamic_object_size"})

_STRUCTOR = re.compile(r"(?<=[A-Za-z0-9_])(?:C[123]|D[012])(?=[EIB])")


def structor_variants(name: str) -> set[str]:
    """A mangled name and, for a C++ constructor or destructor, its other
    variants: a compiler defines one and may alias the others to it (g++'s
    `__ct_comp` calls the C1 name of a C2 definition)."""
    out = {name}
    for m in _STRUCTOR.finditer(name):
        alts = ("C1", "C2", "C3") if m.group(0)[0] == "C" else ("D0", "D1", "D2")
        out |= {name[:m.start()] + a + name[m.end():] for a in alts}
    return out


@dataclass(frozen=True)
class Entry:
    disposition: str
    count: int                 # the sites it covers; a union's reads
    argument: str
    stands_on: tuple[tuple[str, str], ...] = ()     # (file, a line's whole text)
    stores: int = 0            # a union's stores
    callers: tuple[tuple[str, int], ...] = ()       # (function, its calls in the closure)
    # A B union's reads and stores by function: (file, function, reads, stores).
    functions: tuple[tuple[str, str, int, int], ...] = ()
    # The machines (MACHINES) the entry holds on; empty, every one. On any
    # other its sites have no entry, and it is never stale.
    on: tuple[str, ...] = ()
    # An `Operation` callee outside every closure the census reads (Mercury's
    # library): the operations it computes by, each part 1's (testfloat's
    # FUNCTIONS), part 2's (helper_check's COVERED) or a constant that is no
    # NaN (CONSTANTS).
    reduces_to: tuple[str, ...] = ()
    # A callee compiled outside the run's closure from a source another run
    # of the census reads whole (libds's, in mercury_foreign.o): that source.
    judged_in: str = ""
    # The counts on a machine whose compiler gives others, (machine, count,
    # stores): clang's AST has every call as written, gcc's GIMPLE some as
    # instructions, so a callee's calls differ by row.
    counts_on: tuple[tuple[str, int, int], ...] = ()
    # (file, its sha256): a file the argument read whole that VENDORED does
    # not judge. A line of it the entry does not name re-opens the entry too.
    pins: tuple[tuple[str, str], ...] = ()
    # A CALLEES entry whose argument is a fact about the callee alone, so it
    # holds for any call: no count is kept (`count` 0), and the entry is stale
    # only when no call to it is read.
    any_call: bool = False
    # A member (`record.member`) whose every reader the argument speaks for,
    # and those readers, (file, function): a function that reads it and is
    # not named re-opens the entry, and one named that reads it no longer
    # makes it stale.
    member: str = ""
    readers: tuple[tuple[str, str], ...] = ()


def holds_here(e: Entry) -> bool:
    return not e.on or TARGET[0] in e.on


def counts_here(e: Entry) -> tuple[int, int]:
    """An entry's count and stores on the run's machine."""
    for machine, n, stores in e.counts_on:
        if machine == TARGET[0]:
            return n, stores
    return e.count, e.stores


# The machine the run's units compile for: its compiler's target, which a
# cross row's (armv6hf's clang on an amd64 host) is not the host's. `run`
# sets it.
TARGET = [platform.machine()]


def target_machine(cc: str) -> str:
    """A compiler's target machine, the first part of `cc -dumpmachine`."""
    try:
        got = subprocess.run([cc, "-dumpmachine"], capture_output=True, text=True,
                             check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError) as e:
        raise CensusError(f"{cc} -dumpmachine failed: {e}") from None
    if not got:
        raise CensusError(f"{cc} -dumpmachine named no target")
    return got.split("-", 1)[0]


@dataclass(frozen=True)
class Vendored:
    """A vendored file, judged whole at its pin: its sha256, its sites by
    machine and category (VENDORED_CATEGORIES, each counted), and every line
    where it spells a NaN, each with why that NaN is quiet. A G site on a
    line `nans` does not name has no entry. The counts are by machine
    because a vendored file compiles another path on each (CORE-MATH's
    `__x86_64__` arms), and every machine in MACHINES has its counts, a
    category with no site left out."""
    sha256: str
    # machine -> category -> sites; None where the machine compiles another
    # file in its place (CORE-MATH's u128 layer on a row with no __int128).
    counts: dict[str, dict[str, int] | None]
    nans: tuple[tuple[str, str], ...]      # (a line's whole text, stripped; why)
    argument: str
    disposition: str = "Operation"


# The machines the census runs on, as a compiler's target names them: the
# testfloat gate's, on each CI row, armv6hf-libds's clang's, and the
# release rows' (wasm32's emcc).
MACHINES = ("x86_64", "aarch64", "arm", "wasm32", "riscv64")


def in_vendored(path: str) -> bool:
    return path.startswith(VENDORED_SETS)


def file_sha256(path: str) -> str:
    import hashlib
    p = REPO / path
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ""


# CORE-MATH's bit sites take six shapes; each file's entry names the ones it has.
_CM = (
    "CORE-MATH's correctly rounded {fn}, at its pin. Its union and view sites move a "
    "double's bits only in these shapes, each a value that is a signalling NaN only where "
    "an operand of the function is one. (1) An exponent field over a zero fraction, "
    "`k << 52`: a signed zero, a power of two or an infinity, whatever k. (2) A fraction "
    "under an explicit exponent field below all ones: finite. (3) A finite double's bits "
    "moved by one unit (`t.u++`, `t.u--`): finite, an infinity, or, from a zero "
    "decremented, a quiet NaN (every bit set from +0.0, every bit but the sign from "
    "-0.0), never a signalling one, since no value it moves is infinite. (4) An "
    "operand's bits masked, keeping its sign, exponent and quiet bit, or keeping only a "
    "finite value's fraction: a NaN keeps its class. (5) An exponent added to a finite "
    "value's field within the range the function's early returns leave: finite. (6) A "
    "member read as it was stored. A NaN the file makes of its own is a quiet constant "
    "(`nans`) or arithmetic on its operands. {own}")
_CM_DINT = (
    "dint_tod puts its significand under exponent 0x3ff and its scale under an exponent "
    "field in [1, 2046], or a single bit in the subnormal range (shapes 2 and 1).")
_CM_HYPER = (
    "Its {scales} `k << 52` (shape 1). as_{fn}_zero moves the finite low part of its "
    "result for |x| < {zero} by one unit (shape 3). `v`, an fma's result, has its low "
    "{n} fraction bits cleared, keeping its sign, exponent and quiet bit, by _mm_and_pd "
    "on x86_64 (CALLEES) and by the union on aarch64 (shape 4). On x86_64 the mask `tt`, "
    "viewed as doubles, is the C site: it is and's operand and nothing else's, its lane 0 "
    "a quiet NaN's bits and its lane 1 zero.")
_CM_ROOT = "vendor/core-math/src/binary64/"
# armv6hf's clang (`arm`) compiles these files from here, with these counts;
# it compiles the others from vendor/core-math-u128/, having no __int128,
# and their counts here are None.
_CM_ARM: dict[str, dict[str, int] | None] = {
    "acos/acos.c": {"B": 4, "G": 1}, "asin/asin.c": {"B": 3, "G": 1}, "atan/atan.c": {"B": 3},
    "atan2/atan2.c": None, "atan2/tint.h": None, "cos/cos.c": None,
    "cosh/cosh.c": {"B": 19}, "exp/exp.c": {"A": 1, "B": 15}, "log/log.c": None,
    "log10/log10.c": None, "log2/log2.c": {"B": 15, "G": 1}, "pow/pow.c": None,
    "pow/pow.h": None,
    "sin/sin.c": None, "sinh/sinh.c": {"B": 19}, "tan/tan.c": None, "tanh/tanh.c": {"B": 11},
}
# emcc (`wasm32`) compiles every file from here, with these counts: one B
# more than aarch64's where roundeven_finite takes its portable path, and
# where clang reads a static initializer's member as a store (`minf`).
_CM_WASM: dict[str, dict[str, int]] = {
    "acos/acos.c": {"B": 4, "G": 1}, "asin/asin.c": {"B": 3, "G": 1},
    "atan/atan.c": {"B": 3}, "atan2/atan2.c": {"B": 5}, "atan2/tint.h": {"B": 2},
    "cos/cos.c": {"B": 21, "G": 1}, "cosh/cosh.c": {"B": 19}, "exp/exp.c": {"A": 1, "B": 15},
    "log/log.c": {"B": 11, "G": 1}, "log10/log10.c": {"A": 1, "B": 11, "G": 1},
    "log2/log2.c": {"B": 15, "G": 1}, "pow/pow.c": {"B": 7, "G": 7}, "pow/pow.h": {"B": 25},
    "sin/sin.c": {"B": 3}, "sinh/sinh.c": {"B": 19}, "tan/tan.c": {"B": 17},
    "tanh/tanh.c": {"B": 11},
}
# The riscv64 rows' gcc compiles every file from here: aarch64's counts but
# for one B more where roundeven_finite takes its portable path (acos, asin,
# exp, pow.h). Its 0/0 stays a division, as on every gcc row.
_CM_RISCV64: dict[str, dict[str, int]] = {
    "acos/acos.c": {"B": 4}, "asin/asin.c": {"B": 3}, "atan/atan.c": {"B": 3},
    "atan2/atan2.c": {"B": 5}, "atan2/tint.h": {"B": 2}, "cos/cos.c": {"B": 21},
    "cosh/cosh.c": {"B": 19}, "exp/exp.c": {"A": 1, "B": 15}, "log/log.c": {"B": 10},
    "log10/log10.c": {"A": 1, "B": 10}, "log2/log2.c": {"B": 15},
    "pow/pow.c": {"B": 7, "G": 4}, "pow/pow.h": {"B": 25}, "sin/sin.c": {"B": 3},
    "sinh/sinh.c": {"B": 19}, "tan/tan.c": {"B": 17}, "tanh/tanh.c": {"B": 11},
}
_CM_ROUNDEVEN_ARM = (
    " On arm, wasm32 and riscv64, for which it has no rounding instruction, "
    "roundeven_finite rounds by __builtin_round and reads `v.f` as it stored it "
    "(shape 6).")
_ZERO_BY_ZERO = (
    "0/0 for an operand outside the domain: clang folds it to the default quiet NaN, "
    "invalid raised; gcc keeps the division, an operation")


def _cm(path: str, fn: str, sha: str, x86: dict[str, int], arm: dict[str, int], own: str,
        nans: tuple[tuple[str, str], ...] = ()) -> tuple[str, Vendored]:
    return (_CM_ROOT + path,
            Vendored(sha, {"x86_64": x86, "aarch64": arm, "arm": _CM_ARM[path],
                           "wasm32": _CM_WASM[path], "riscv64": _CM_RISCV64[path]}, nans,
                     _CM.format(fn=fn, own=own)))


# Each vendored file with a site, by its path from the repository's root.
VENDORED: dict[str, Vendored] = dict((
    _cm("acos/acos.c", "acos",
        "ecd6173837214367f0140c038c615a4f37d27795c0cc74e16bdaa59f7df8cff1",
        {"B": 3}, {"B": 3},
        "as_acos_refine moves pl, the finite low part of acos(x) for |x| < 1, by one unit "
        "(shape 3)." + _CM_ROUNDEVEN_ARM,
        nans=(("return 0./0.; // |x|>1", _ZERO_BY_ZERO),)),
    _cm("asin/asin.c", "asin",
        "08c4d31ad429e4aac3cc1adf9dbc6e31d59b6ff997626fbfcd3b60ebe2cbffe8",
        {"B": 2}, {"B": 2},
        "as_asin_refine makes tn from th's exponent field less 53 over a zero fraction "
        "(shape 1) and clears tl's sign bit (shape 4)." + _CM_ROUNDEVEN_ARM,
        nans=(("return 0./0.; // |x|>1", _ZERO_BY_ZERO),)),
    _cm("atan/atan.c", "atan",
        "2d62a4d780f233fd0460b8e6076880fcb9d2f55280ead5799180983b6b77c863",
        {"B": 3}, {"B": 3},
        "as_atan_refine2 moves t1, the finite low part of atan(x), by one unit (shape 3)."),
    _cm("atan2/atan2.c", "atan2",
        "404b0db90e536f8248101544d0fcad9141fd76b2a6cc3d189dd80dbfc865bd91",
        {"B": 5}, {"B": 5},
        "ds_cm_atan2 reads sgn.f, a table constant of 1 or -1, through the member it was "
        "stored as (shape 6)."),
    _cm("atan2/tint.h", "atan2's triple-word arithmetic",
        "41264d54812a8ce2b3f8ca4c8c033094df7cbf2d214da1c7555783328171b921",
        {"C": 1}, {"B": 2},
        "tint_tod calls as_ldexp(1.0, ex - 1) with -1021 <= ex <= 1024 after its overflow "
        "and underflow returns: 2^(ex - 1), finite (shape 5). On x86_64 the add is "
        "_mm_add_epi64's, viewed as doubles (the C site); on aarch64 it is the union's."),
    _cm("cos/cos.c", "cos",
        "04bffbc8b483c886f78f2c9ab3f2a1ca318dda78ab637a2983a4a9d82374e9d9",
        {"B": 21}, {"B": 21},
        _CM_DINT + " set_dd puts a double-double in (0, 1) under exponent fields from "
        "0x3fe down by at most 190 (shape 2). ds_cm_cos clears x's sign bit and reads it "
        "back (shape 4).",
        nans=(("return 0.0 / 0.0; // raise invalid flag", _ZERO_BY_ZERO),)),
    _cm("cosh/cosh.c", "cosh",
        "1a3394bc59cfc8aa6b684ad363cfa9d645576e70e5db106775513bff35524c1c",
        {"B": 17, "C": 1}, {"B": 19},
        _CM_HYPER.format(fn="cosh", n=26, zero="0.125", scales="scales `sp` and `sm` are")),
    _cm("exp/exp.c", "exp",
        "024b63b3433b455be57a6523f3acf3c82e7db1edf2cee414dc03d01be4359c63",
        {"A": 1, "B": 10, "C": 2}, {"A": 1, "B": 14},
        "as_ldexp adds ie to lb's exponent field where cr_exp's early returns leave "
        "-1022 <= ie <= 1024 and lb near 1, so the field stays at most 0x7fe (shape 5); the "
        "subnormal scale is `(1 - ie) << 52` (shape 1); as_todenormal keeps a finite "
        "value's fraction only (shape 4); as_exp_database and as_exp_accurate move a finite "
        "result by one unit (shape 3). On x86_64 as_ldexp's add is _mm_add_epi64's and "
        "as_todenormal's mask `sb`, a subnormal's bits, is and's operand only: the C "
        "sites. The A site, `c`, a const b64u64_u * over the table `db`, is only read, "
        "its `u` compared with ix.u: nothing is stored through it." + _CM_ROUNDEVEN_ARM),
    _cm("log/log.c", "log",
        "5f923601d1d0aab2e42136f5432794ecfcf4c23568f273ad8d32921bd1832bcf",
        {"B": 10}, {"B": 10},
        "cr_log puts x's fraction under exponent 0x3ff (shape 2), `minf` is minus "
        "infinity (shape 1), and `v.f *= 0x1p52` is read as stored (shape 6). " + _CM_DINT,
        nans=(("return 0.0 / 0.0;", _ZERO_BY_ZERO),)),
    _cm("log10/log10.c", "log10",
        "a83f2e651a55ee707876b0ba60094475c77028d785de30cb304b8d8a446e5ef0",
        {"A": 1, "B": 10}, {"A": 1, "B": 10},
        "cr_log10_fast puts x's fraction under exponent 0x3fe or 0x3ff (shape 2), `minf` is "
        "minus infinity (shape 1). " + _CM_DINT + " The A site, `pow10u`, a const "
        "uint64_t * over the table `pow10`, is only read, to compare with v.u: nothing is "
        "stored through it.",
        nans=(("return 0.0 / 0.0;", _ZERO_BY_ZERO),)),
    _cm("log2/log2.c", "log2",
        "b06b3c6ce071ad4298bc584f8087cbf9970b774bdab222ee05a08bbfc9a6f4a2",
        {"B": 15}, {"B": 15},
        "ds_cm_log2 and as_log2_refine put x's fraction under exponent 0x3ff (shape 2), and "
        "as_log2_refine moves v1, the finite low part, by one unit (shape 3).",
        nans=(("return 0.0 / 0.0;", _ZERO_BY_ZERO),)),
    _cm("pow/pow.c", "pow",
        "abec16a142154d9de8ea9e14f333c335ecc69f7b3106d66dc573a84e1a15a95c",
        {"B": 7, "G": 4}, {"B": 7, "G": 4},
        "log_1 puts x's fraction under exponent 0x3ff (shape 2); exp_1's scale is "
        "`M << 52` (shape 1).",
        nans=(("*eh = *el = NAN;", "exp_1's quiet NaN, set where the first phase cannot "
               "decide, so that res_min == res_max fails and pow defers to its second "
               "phase"),
              ("return NAN;", "pow's result for x < 0 and y not an integer, the quiet NaN "
               "C's pow returns there, with invalid raised"),
              ("lh = ll = NAN;", "the quiet NaN that defers to the second phase where y is "
               "outside the first's range"))),
    _cm("pow/pow.h", "pow's double-word arithmetic",
        "b7c21d4cf273c09e5d0d347907832de6013d18199bdf67f532132567dd9fcb0c",
        {"B": 24}, {"B": 24},
        "pow2's e2 is `k << 52` (shape 1). dint_tod and qint_tod put the significand under "
        "exponent 0x3ff and the scale under ex + 1023 in [1, 2046], or `1 << (ex + 1074)` "
        "in the subnormal range (shapes 2 and 1). dint_tod_subnormal's v is at most 2^52, "
        "an exponent field of 0 or 1 (shape 2)." + _CM_ROUNDEVEN_ARM),
    _cm("sin/sin.c", "sin",
        "c39d4665126ba054cf86936b1a0eacbd3f7be81cd8578e073361cef91c24ebf3",
        {"B": 3}, {"B": 3},
        "u128_tod subtracts at most 127 from the exponent field of 2^-53 (shape 5); "
        "reduce_large reads t.f as stored, an integer converted (shape 6)."),
    _cm("sinh/sinh.c", "sinh",
        "08ab3e040ba23221db02fe19652191958f5b025fba2c93659dcda112fc3d5bf4",
        {"B": 17, "C": 1}, {"B": 19},
        _CM_HYPER.format(fn="sinh", n=26, zero="0.25", scales="scales `sp` and `sm` are")),
    _cm("tan/tan.c", "tan",
        "dd662b7af88a86d85e01b88c57f9df4b6019ddfd02120ca381b5ba42283987ae",
        {"B": 17}, {"B": 17},
        _CM_DINT + " set_dd puts a double-double in (0, 1) under exponent fields from "
        "0x3fe down by at most 190 (shape 2)."),
    _cm("tanh/tanh.c", "tanh",
        "e89441340424ea7d137269ce4626b9c1426c37fade09c0853c0ffcca606fb111",
        {"B": 9, "C": 1}, {"B": 11},
        _CM_HYPER.format(fn="tanh", n=27, zero="0.25", scales="scale `sp` is")),
    ("vendor/musl/src/math/scalbn.c", Vendored(
        "a2e766283ed30c2b30c71e01dbdabef58faf92cc9aa84a01c1ce1069b6625696",
        {"x86_64": {"B": 2}, "aarch64": {"B": 2}, "arm": {"B": 2}, "wasm32": {"B": 2},
         "riscv64": {"B": 2}}, (),
        "musl's scalbn at its pin, libds's ds_libm_scalbn ([IARC.7.14]). Its union stores "
        "`(uint64_t)(0x3ff+n)<<52` in `u.i` and reads `u.f`; its branches leave "
        "-1022 <= n <= 1023, so the exponent field is in [1, 2046] over a zero fraction: a "
        "finite power of two, never a NaN.")),
))

# CORE-MATH's portable 128-bit layer (vendor/core-math-u128/README.md): each
# file is upstream's at CORE-MATH's pin, compiled as C++, changed only by the
# gate on its `u128` typedef and by declarations split where a `goto` jumps
# past them, so its bit sites are its upstream copy's and so is its argument.
# armv6hf's clang (`arm`) compiles it, with these counts; every other machine
# compiles the upstream copy in its place.
_CM_U128 = "vendor/core-math-u128/binary64/"
_CM_U128_ARM: dict[str, tuple[str, dict[str, int]]] = {
    "atan2/atan2.c": ("31e598dd75e27147bfff516d34389abf5624dc30095133b60cae44560614a38c",
                      {"B": 5}),
    "atan2/tint.h": ("d0ca204e1228fb52acf03783bb5c43d0babdf043b9bc95ae614e15b00b9c75f1",
                     {"B": 2}),
    "cos/cos.c": ("83bc51a3673a9a4279ca1476cbe0a314d320248516cd012dba226e843c56d445",
                  {"B": 21, "G": 1}),
    "log/log.c": ("5f923601d1d0aab2e42136f5432794ecfcf4c23568f273ad8d32921bd1832bcf",
                  {"B": 11, "G": 1}),
    "log10/log10.c": ("a83f2e651a55ee707876b0ba60094475c77028d785de30cb304b8d8a446e5ef0",
                      {"A": 1, "B": 11, "G": 1}),
    "pow/pow.c": ("18f086502c081f028397f4fa722b331ec4b50404041ee4b8a7e03771a5cbd700",
                  {"B": 7, "G": 7}),
    "pow/pow.h": ("fdb27b7b6cf8803faea881f3ecb33883b143444d8f0e5ddad2dfb8f99d390232",
                  {"B": 25}),
    "sin/sin.c": ("774dd941b6c22fff7affb3d4394bb55a4dc2f3dc11752fb58f272c3183c4f67d",
                  {"B": 3}),
    "tan/tan.c": ("f508e5063a8572f945a19549956bef47366e3744c4996d11d54db91176da5611",
                  {"B": 17}),
}
for _path, (_sha, _arm) in _CM_U128_ARM.items():
    _upstream = VENDORED[_CM_ROOT + _path]
    VENDORED[_CM_U128 + _path] = Vendored(
        _sha, {m: (_arm if m == "arm" else None) for m in MACHINES}, _upstream.nans,
        f"The portable 128-bit layer's copy of {_CM_ROOT + _path}, the same code at the "
        f"same pin compiled as C++. " + _upstream.argument)


_LD = "runtime/src/libds"
_EVAL = f"{_LD}/rete/eval.c"
_RB = f"{_LD}/series/ring_buffer.c"
_RBB = f"{_LD}/series/ring_buffer_backend.c"
_RES = f"{_LD}/series/reservoir.c"
_LOADER = f"{_LD}/dsc/loader.c"
_RLOAD = f"{_LD}/dsc/rete_loader.c"
_CODEC = f"{_LD}/rfcs/codec.c"
_ADAPT = f"{_LD}/engine_rete_adapters.c"

# ds_cm_roundeven, CORE-MATH's roundeven: each copy into `x` is a result built
# from the operand's bits after its NaN and infinity have returned by `x + x`.
_FENV = f"{_LD}/core_math_fenv.h"
_ROUNDEVEN = (
    "ds_cm_roundeven's result, roundeven of its operand x, assembled from x's bits. x's "
    "NaN or infinity returns first, as x + x (an operation), so every copy below it "
    "assembles a finite value.")
_ROUNDEVEN_ON = ((_FENV, "if (biased == 0x7ff) return x + x;             "
                         "/* NaN (quieted) or infinity */"),)

# The loader's refusal of an `initial:` item whose Float literal is a NaN.
_INITIAL_GATE = (
    (_LOADER, "return lit->kind == 3u && rdsc_9_10_nan_bits(lit->u64);"),
    (_LOADER, "if (rdsc_9_10_held_nan(&it->lits[j]))"),
)
_INITIAL = (
    "An `initial:` item's Float literal ([LGRA.24.3]; TestSlotLiteral.f_val, kind 3), "
    "which libds's own walker reads. The path: handle_initial reads each literal's 64 "
    "bits, refuses the item if any kind-3 literal's bits are a NaN ([RDSC.9.10], the "
    "line naming rdsc_9_10_held_nan), and the load fails on that refusal, so no item "
    "it refused is read. The test reads the bits, as rdsc_9_10_nan_bits does, and "
    "takes no operand. Nothing reads the literal between the decode and the test, and "
    "this copy is of a literal of an item that passed it.")

# The buffers of doubles the series aggregations sort and read: every element
# read was written first, in the same call, from a stored sample.
_SCRATCH = (
    "A buffer of doubles from the allocator, made a `double *`. Every element read "
    "through it was written first, in the same call, from a stored sample: "
    "ds_series_ring_buffer_percentile fills [0, n) from ring_sample_as_double, "
    "count_distinct fills it from the samples' `value.f64` in the FLOAT arm, and "
    "reservoir's percentile and query fill [0, m) from the samples' `v.f` under their "
    "kind tests or an Int converted. The allocator's bytes are not read ([NDET.1.4]'s "
    "census does not show storage read before anything wrote it).")
_SCRATCH_ON = (
    (_RB, "rb->pctl_scratch[i] = ring_sample_as_double(rb, i);"),
    (_RB, "for (size_t i = 0; i < n; i++) buf[i] = rb->samples[i].value.f64;"),
    (_RES, "vals[m++] = rs->samples[i].v.f;"),
    (_RES, "vals[m++] = (double) rs->samples[i].v.i;"),
    (_RES, "vals[m++] = (double) iv;"),
)
_QSORT_READ = (
    "qsort's comparator reading an element of the buffer it sorts. ring_cmp_double "
    "sorts count_distinct's buffer, and ring_cmp_double_signed the buffers "
    "ds_series_sort_for_quantile is given: the percentile scratch and reservoir's "
    "`vals`. Each element was written from a stored sample before the sort (the "
    "scratch buffers' entries), so the bits are a Float the runtime stored.")

# The emit and publish callbacks: libds's own bridge functions, set once.
_ADAPTER_ON = (
    (_ADAPT, ".publish_cb          = bridge_publish,"),
    (_ADAPT, ".emit_cb             = bridge_emit,"),
    (_ADAPT, ".emit_action_cb      = bridge_emit_action,"),
    (_ADAPT, "ds_rete_register_adapters(engine->rete_engine, &cfg);"),
)
_ADAPTER = (
    "A call through the rete engine's adapter, whose emit, emit-action and publish "
    "callbacks are set in one place, ds_engine's adapter configuration, to libds's own "
    "bridge_emit, bridge_emit_action and bridge_publish. Each is in the closure, and "
    "this census reads what it stores; the call takes no value from outside it.")

# The series backends: a closed set, registered by libds alone.
_BACKENDS_ON = (
    (f"{_LD}/series/builtin_backends.c",
     "ds_result_t r = ds_engine_register_series_backend(engine, k_vtables, n,"),
    (_RBB, "return ds_engine_register_series_backend(engine, vtables, 1, NULL);"),
)
_BACKENDS = (
    "A call through a series backend's vtable. ds_engine_register_series_backend is "
    "declared in no shipped header, and its two callers register libds's own builtin "
    "backends and the ring buffer's, so every vtable it holds is in the closure, which "
    "this census reads.")

_FF = "vendor/fast_float/fast_float.h"
_FPARSE = f"{_LD}/float_text/float_parse.cc"
_FF_JSON = (_FPARSE, "fast_float::from_chars(s, s + n, v, fast_float::chars_format::json);")
# The header as its entries read it, vendor/DIGESTS's digest of it: an entry
# names a few of its lines, and the arithmetic is between them.
_FF_PIN = ((_FF, "f23d93a4d1adf052e7b50e2a55ac54feeef91e188b71d35ae3038597e2659b90"),)
# libds's reader of a JSON number refuses the infinity fast_float can answer.
_JSON_FINITE = (f"{_LD}/json.c", "if (!isfinite(f)) {")

# (category, file, the site line's whole text, stripped) -> its entry.
SITES: dict[tuple[str, str, str], Entry] = {
    # ── fast_float, which float_text/float_parse.cc reads text through ───────
    ("A", _FF, "::memcpy(&value, &word, sizeof(T));"): Entry(
        "TextParse", 1,
        "to_float<double> assembles the parsed number's bits: the sign, `am.power2` as the "
        "exponent field and `am.mantissa` as the fraction. Its three callers in the closure "
        "(from_chars_float_advanced, from_chars_advanced, negative_digit_comp) hand it only "
        "what compute_float returns with power2 >= 0 (a negative power2, Eisel-Lemire's "
        "unresolved case, goes to digit_comp first) or what round<T> leaves. Each clamps "
        "the same way: the hidden bit is cleared, so the fraction is below 2^52, and an "
        "exponent at or above infinite_power() (0x7ff) becomes 0x7ff over a zero fraction. "
        "A subnormal leaves with power2 0 or 1 (round's `am.power2 += shift` brings a "
        "normal result to at least 1). So the exponent field is below all ones, or all ones "
        "over a zero fraction: a finite value or an infinity, never a NaN. libds reaches it "
        "through parse_json alone, with chars_format::json, for TextParse's decimal "
        "spellings and for ds_parse_float_json's JsonFloat. The same argument covers the "
        "JsonFloat, and ds_parse_float_json's one caller in libds, json.c's number, refuses "
        "the infinity: a JsonFloat is finite. That caller is counted, so a second re-opens "
        "this.",
        stands_on=((_FF, "answer.power2 = binary::infinite_power();"),
                   (_FF, "answer.mantissa &= ~(uint64_t(1) << "
                         "binary::mantissa_explicit_bits());"),
                   (_FF, "am.mantissa &= ~(uint64_t(1) << "
                         "binary_format<T>::mantissa_explicit_bits());"),
                   (_FF, "am.power2 = binary_format<T>::infinite_power();"),
                   (_FF, "am.power2 += shift;"),
                   (_FF, "if fastfloat_unlikely (am.power2 < 0) {"),
                   (_FF, "am = digit_comp<T>(pns, am);"),
                   _FF_JSON, _JSON_FINITE),
        callers=(("_ZN2ds10fast_float8to_floatIdEEvbNS0_17adjusted_mantissaERT_", 3),
                 ("ds_parse_float_json", 1)),
        pins=_FF_PIN),
    ("G", _FF, "value = minusSign ? -std::numeric_limits<T>::quiet_NaN()"): Entry(
        "TextParse", 1,
        "parse_infnan's `nan` spelling: std::numeric_limits<double>::quiet_NaN(), a quiet "
        "NaN, or its negation, which changes the sign bit alone and leaves it quiet. libds "
        "does not reach it: its one call of fast_float passes chars_format::json, which "
        "carries no_infnan, so from_chars_float_advanced refuses a spelling that is no "
        "number before parse_infnan.",
        stands_on=((_FF, ": std::numeric_limits<T>::quiet_NaN();"),
                   (_FF, "json = uint64_t(detail::basic_json_fmt) | fixed | scientific | "
                         "no_infnan,"),
                   (_FF, "if (uint64_t(fmt & chars_format::no_infnan)) {"),
                   _FF_JSON),
        pins=_FF_PIN),
    # clang calls quiet_NaN() at each arm of the conditional, where gcc folds
    # the two to one constant at its first line.
    ("G", _FF, ": std::numeric_limits<T>::quiet_NaN();"): Entry(
        "TextParse", 1,
        "parse_infnan's `nan` spelling, the conditional's second arm: "
        "std::numeric_limits<double>::quiet_NaN(), a quiet NaN. libds does not reach it: "
        "its one call of fast_float passes chars_format::json, which carries no_infnan, so "
        "from_chars_float_advanced refuses a spelling that is no number before parse_infnan.",
        stands_on=((_FF, "value = minusSign ? -std::numeric_limits<T>::quiet_NaN()"),
                   (_FF, "json = uint64_t(detail::basic_json_fmt) | fixed | scientific | "
                         "no_infnan,"),
                   (_FF, "if (uint64_t(fmt & chars_format::no_infnan)) {"),
                   _FF_JSON),
        on=("arm", "wasm32"), pins=_FF_PIN),
    # ── A: bytes copied into floating storage ────────────────────────────────
    ("A", f"{_LD}/core_math_pow.c", "memcpy(&d, &u, sizeof d);"): Entry(
        "Operation", 1,
        "ds_pow_double, whose one caller passes DS_POW_EXP_ALL, +Inf's bits: ds_pow's "
        "settled result for |x| > 1 with y > 0 or |x| < 1 with y < 0 and |y| >= 2^1014 "
        "([IARC.7.16]), assembled from bits as [LEXP.3.9.2]'s pow gives it. No NaN.",
        stands_on=((f"{_LD}/core_math_pow.c",
                    "case DS_POW_SETTLED_INF:  return ds_pow_double(DS_POW_EXP_ALL);"),
                   (f"{_LD}/core_math_pow.c",
                    "#define DS_POW_EXP_ALL    0x7ff0000000000000ULL   "
                    "/* an infinity; above it NaN */")),
        callers=(("ds_pow_double", 1),)),
    **{("A", _FENV, text): Entry("Operation", 1, _ROUNDEVEN + why, stands_on=_ROUNDEVEN_ON)
       for text, why in (
           ("memcpy(&x, &sign, 8);", " Here |x| < 0.5: the result is x's sign bit alone, "
                                     "a signed zero."),
           ("memcpy(&x, &r, 8);", " Here 0.5 <= |x| < 1: the result is a signed zero or "
                                  "one."),
           ("memcpy(&x, &u, 8);", " Here 0 <= e <= 51: x's bits with the fraction below "
                                  "the unit cleared and at most one unit added, which "
                                  "carries at most into the next binade, 2^52 at most, "
                                  "an exponent far below all ones."))},
    ("A", _LOADER, "memcpy(&out->v.f, &lit->u64, sizeof out->v.f);"): Entry(
        "ArtefactLiteral", 1, _INITIAL + " This one stores it as a Float slot value of "
        "the initial fact.", stands_on=_INITIAL_GATE),
    ("A", _LOADER, "memcpy(&d, &lit->u64, sizeof d);"): Entry(
        "ArtefactLiteral", 1, _INITIAL + " This one is a cache seed's value, made a "
        "Json float by ds_json_new_float.", stands_on=_INITIAL_GATE),
    ("A", f"{_LD}/reader/atom_reader.c", "float v; memcpy(&v, p, sizeof(v));"): Entry(
        "no operand", 1,
        "ds_rfcs_visit_atom's PROTOBUF_C_TYPE_FLOAT arm, which no field reaches: the "
        "five floating fields of proto/ are `double` (alfa.proto's float_val, "
        "fact_external.proto's float_value, rete_expr.proto's lit_float, slot.proto's "
        "tolerance, test_scenario.proto's f_val; [LDET.3.6.4]), and the reader visits "
        "only the descriptors generated from them.",
        stands_on=((f"{_LD}/reader/atom_reader.c", "case PROTOBUF_C_TYPE_FLOAT: {"),)),
    ("A", f"{_LD}/reader/atom_reader.c", "double v; memcpy(&v, p, sizeof(v));"): Entry(
        "no operand", 1,
        "ds_rfcs_visit_atom ([NDBG], rfcs.h, a shipped header) copies a decoded "
        "message's double into the field it hands the host's visitor as `f.v.d`, and "
        "takes no operand of it: the visitor is the host's (E), and nothing in the "
        "closure reads `f` after.",
        stands_on=((f"{_LD}/reader/atom_reader.c",
                    "f.kind = DS_RFCS_FIELD_DOUBLE; f.v.d = v;"),)),
    ("A", _EVAL, "static double   f64_from(uint64_t u) { double d; memcpy(&d, &u, 8); "
                 "return d; }"): Entry(
        "Operation", 1,
        "f64_from, with five callers, each a result assembled from its operands' bits "
        "([LEXP.7.5], [LEXP.7.6]): signed_zero's sign bit alone (a zero); exact_fmod's "
        "F64_NAN, the quiet NaN 0x7FF8000000000000 the clause gives a NaN or infinite "
        "dividend, a NaN divisor or a zero one; its signed zero; its finite remainder, "
        "whose exponent field is below 0x7FF; and ds_rete_eval's `%` by a zero divisor, "
        "F64_NAN again ([LEXP.7.15.1]). No signalling NaN.",
        stands_on=((_EVAL, "static double signed_zero(double x) { return "
                           "f64_from(f64_bits(x) & F64_SIGN); }"),
                   (_EVAL, "#define F64_NAN  0x7FF8000000000000ull"),
                   (_EVAL, "return f64_from(F64_NAN);"),
                   (_EVAL, "if (ma == 0) return f64_from(sign);        "
                           "/* ±0, the dividend's sign */"),
                   (_EVAL, "return f64_from(r | sign);"),
                   (_EVAL, "? af / bf : f64_from(F64_NAN));")),
        callers=(("f64_from", 5),)),
    ("A", f"{_LD}/wm.c", "uint8_t *p = (uint8_t *)f;"): Entry(
        "no operand", 1,
        "wm_fact_release's byte pointer to a released fact, made only to test whether the "
        "fact lies in the working memory's slab: nothing is stored through it, and the fact "
        "is cleared by memset, whose equal bytes are no site.",
        stands_on=((f"{_LD}/wm.c", "if (p >= wm->fact_slab &&"),
                   (f"{_LD}/wm.c", "memset(f, 0, wm->fact_stride);"))),
    **{("A", f"{_LD}/series/builtin_backends.c", text): Entry(
        "carried", n,
        "A series backend's state, made by its own constructor and handed out as `void *` "
        "through the vtable's instance_new or instance_clone out-parameter: " + which + " "
        "Every vtable function that takes the state back converts it to the backend's own "
        "type before any access and stores through it only by that type's members, a double "
        "as a double, so what holds is the bound the header states, that a `void *` "
        "converted to a pointer to an aggregate addresses storage written as that aggregate. "
        "The vtables are libds's own (the F entries' _BACKENDS), and every vtable function "
        "is in series/builtin_backends.c, which the entry pins: a store through the state "
        "added to any of them re-opens it.",
        stands_on=_BACKENDS_ON + (
            (f"{_LD}/series/builtin_backends.c",
             "ds_series_welford_ewma_free((ds_series_welford_ewma_t *) state);"),
            (f"{_LD}/series/builtin_backends.c",
             "ds_series_numeric_integral_free((ds_series_numeric_integral_t *) state);")),
        pins=((f"{_LD}/series/builtin_backends.c",
               "9ea51827cb7341c3a7c1fc617a0f83a9777149f8a8a5616409e843c07e2fe244"),))
       for text, n, which in (
           ("*out_state = we;", 1, "the Welford-EWMA accumulator, from sbwe_instance_new."),
           ("*out_state = ni;", 1, "the numeric integral, from sbni_instance_new."),
           ("*out_state = c;", 2, "the Welford-EWMA accumulator's clone, from "
                                  "sbwe_instance_clone, and the numeric integral's, from "
                                  "sbni_instance_clone. The other backends' clones hold no "
                                  "floating value and are no site."))},
    ("A", f"{_LD}/wm_rete_bridge.c", "cw->rete_fact       = crf;"): Entry(
        "no operand", 1,
        "ds_wm_bridge_clone stores the clone's rete fact, by its address, as its wrapper's "
        "`rete_fact`, a `void *` that keys the working-memory table by its value. Each of the "
        "member's readers, which the entry names, tests it against NULL, hands it on as a key "
        "or a `void *`, or converts it back to `ds_rete_fact_t *` before any access, so "
        "nothing is stored through the `void *`: the bound the header states, that a `void *` "
        "converted to a pointer to an aggregate addresses storage written as that aggregate. "
        "A function that reads it and is not named re-opens this.",
        stands_on=((f"{_LD}/wm_rete_bridge.c",
                    "r = ds_oa_put(&dst->wm.table, &cw->rete_fact, &vp, NULL);"),
                   (f"{_LD}/wm_rete_bridge.c",
                    "ds_rete_fact_t *rete_fact = (ds_rete_fact_t *)fact->rete_fact;")),
        member="ds_fact.rete_fact",
        readers=((f"{_LD}/wm.c", "wm_table_insert"),
                 (f"{_LD}/wm.c", "ds_wm_fact_free"),
                 (f"{_LD}/wm.c", "ds_wm_fact_detach"),
                 (f"{_LD}/wm_rete_bridge.c", "slot_to_rete_val"),
                 (f"{_LD}/wm_rete_bridge.c", "ds_rete_wm_retract_bridge"),
                 (f"{_LD}/wm_rete_bridge.c", "ds_wm_fact_ref_resolve"),
                 (f"{_LD}/wm_rete_bridge.c", "ds_wm_bridge_clone"),
                 (f"{_LD}/rfcs/codec.c", "fx_hold_target"),
                 (f"{_LD}/rfcs/codec.c", "fx_live_equal"),
                 (f"{_LD}/rfcs/codec.c", "fx_top_no_target"),
                 (f"{_LD}/engine_rete_adapters.c", "ds_engine_rete_match_trace"))),
    ("A", f"{_LD}/rfcs/codec.c", "memcpy(&values[idx].v.f, &bits, sizeof(double));"): Entry(
        "ReplayedFact", 1,
        "A recorded fact's Float slot ([RFCS.6.3]), its 64 bits read from the record. "
        "The line before refuses them when they are a NaN, judged on the bits as "
        "[RDSC.9.10] judges an artefact's, so no NaN is copied and no operation took "
        "them first.",
        stands_on=((f"{_LD}/rfcs/codec.c", "if (rdsc_9_10_nan_bits(bits)) {"),)),

    # ── C: a pointer to a floating type made from another ────────────────────
    ("C", _RES, "double *vals = n > 0 ? DS_MALLOC(n * sizeof(*vals)) : NULL;"): Entry(
        "carried", 1, _SCRATCH, stands_on=_SCRATCH_ON),
    ("C", _RES, "double *vals = DS_MALLOC(n * sizeof(*vals));"): Entry(
        "carried", 1, _SCRATCH, stands_on=_SCRATCH_ON),
    ("C", _RB, "rb->pctl_scratch = DS_CALLOC(max_samples, sizeof(*rb->pctl_scratch));"):
        Entry("carried", 1, _SCRATCH, stands_on=_SCRATCH_ON),
    ("C", _RB, "rb->pctl_scratch = DS_CALLOC(src->pctl_scratch_cap, "
               "sizeof(*rb->pctl_scratch));"):
        Entry("carried", 1, _SCRATCH, stands_on=_SCRATCH_ON),
    ("C", _RB, "double *grown = DS_REALLOC(rb->pctl_scratch, n * sizeof(*grown));"):
        Entry("carried", 1, _SCRATCH, stands_on=_SCRATCH_ON),
    ("C", _RB, "double *buf = rb->distinct_scratch;"):
        Entry("carried", 1, _SCRATCH, stands_on=_SCRATCH_ON),
    ("C", _RB, "double da = *(const double *) a;"): Entry(
        "carried", 2, _QSORT_READ, stands_on=_SCRATCH_ON + (
            (_RB, "qsort(vals, n, sizeof(*vals), ring_cmp_double_signed);"),
            (_RB, "qsort(buf, n, sizeof(double), ring_cmp_double);")),
        callers=(("ds_series_sort_for_quantile", 3),)),
    ("C", _RB, "double db = *(const double *) b;"): Entry(
        "carried", 2, _QSORT_READ, stands_on=_SCRATCH_ON,
        callers=(("ds_series_sort_for_quantile", 3),)),

    # ── D: a wire message's oneof stored ─────────────────────────────────────
    ("D", f"{_LD}/rfcs/fact_external.pb-c.c",
     "static const Ds__V1__Arg init_value = DS__V1__ARG__INIT;"): Entry(
        "no operand", 1,
        "protobuf-c's initial Arg, the static value ds__v1__arg__init copies into a new "
        "message: its oneof's case is DS__V1__ARG__VALUE__NOT_SET and its union the first "
        "member's zero, `{0}`. A oneof's member is read under its case only, so no member "
        "is read from these bits before a decode or a store sets one. clang reads the "
        "static initializer's member; gcc's GIMPLE copies the value and names no member.",
        on=("arm", "wasm32")),

    # ── F: indirect calls, whose callee the census cannot place ──────────────
    ("F", f"{_LD}/dispatcher.c", "re->adapter.emit_cb(re, fact, re->adapter.emit_user);"):
        Entry("carried", 1, _ADAPTER, stands_on=_ADAPTER_ON),
    ("F", f"{_LD}/dispatcher.c",
     "re->adapter.emit_action_cb(re, fact, re->adapter.emit_action_user);"):
        Entry("carried", 1, _ADAPTER, stands_on=_ADAPTER_ON),
    ("F", f"{_LD}/rete/engine.c", "engine->adapter.emit_cb("):
        Entry("carried", 1, _ADAPTER, stands_on=_ADAPTER_ON),
    ("F", f"{_LD}/rete/engine.c", "engine->adapter.emit_action_cb("):
        Entry("carried", 1, _ADAPTER, stands_on=_ADAPTER_ON),
    ("F", f"{_LD}/rete/fault_fact.c", "if (cb) cb(engine, fact, engine->adapter.emit_user);"):
        Entry("carried", 1, _ADAPTER, stands_on=_ADAPTER_ON),
    ("F", f"{_LD}/rete/fault_fact.c",
     "if (mcb) mcb(engine, fact, engine->adapter.emit_action_user);"):
        Entry("carried", 1, _ADAPTER, stands_on=_ADAPTER_ON),
    ("F", f"{_LD}/rete/adapters.c",
     "ds_result_t r = cb(engine, schema, slots, engine->adapter.publish_user);"):
        Entry("carried", 1, _ADAPTER, stands_on=_ADAPTER_ON),
    ("F", f"{_LD}/rete/alpha.c", "return node->alpha_fn(fact);"): Entry(
        "no operand", 1,
        "Never made: `alpha_fn` is assigned nowhere but ds_rete_alpha_node_clone's copy "
        "of its source's, and a node is allocated zeroed, so it is NULL in every node "
        "and the test above it is false.",
        stands_on=((f"{_LD}/rete/alpha.c", "if (node->alpha_fn != NULL)"),)),
    ("F", f"{_LD}/rete/beta.c", "return node->join_fn(left, right);"): Entry(
        "no operand", 1,
        "Never made: `join_fn` is assigned nowhere but ds_rete_beta_node_clone's copy of "
        "its source's, and a node is allocated zeroed, so it is NULL in every node.",
        stands_on=((f"{_LD}/rete/beta.c", "if (node->join_fn)"),)),
    ("F", f"{_LD}/rete/alpha.c", "int r = visitor(dv[i], ctx);"): Entry(
        "no operand", 1,
        "Never made: ds_rete_alpha_mem_for_each, whose visitor this is, is called "
        "nowhere in the closure and declared in no shipped header. Its callers are "
        "counted, so a first one re-opens this.",
        callers=(("ds_rete_alpha_mem_for_each", 0),)),
    ("F", f"{_LD}/rete/wm_rete.c",
     "int rv = visitor(*(ds_rete_fact_t **)ds_oa_val_at(&engine->wm_map, i), ctx);"): Entry(
        "carried", 1,
        "ds_rete_wm_for_each's visitor, which every caller passes as one of libds's own "
        "functions; the census reads it, and the call takes no value from outside the "
        "closure.",
        callers=(("ds_rete_wm_for_each", 2),)),
    ("F", _EVAL, "slot->fn(ctx->engine, ctx, argv, argc, &result);"): Entry(
        "Operation", 1,
        "A builtin through the function table ([RDSC.4a.9.5]): every handler is one of "
        "libds's own builtins, which this census reads, and the result it writes is "
        "that builtin's.",
        stands_on=((_EVAL, "if (ds_fn_operands[expr->call.op].shape != DS_FN_SHAPE_NONE"),)),
    ("F", f"{_LD}/series/dispatch.c", "ds_result_t r = vt->update("): Entry(
        "carried", 1, _BACKENDS + " An update stores the sample it is given.",
        stands_on=_BACKENDS_ON),
    ("F", _ADAPT, "return vt->query(st, agg, window_ns, out);"): Entry(
        "Operation", 1, _BACKENDS + " A query writes its aggregation's answer.",
        stands_on=_BACKENDS_ON),
    ("F", _ADAPT, "return vt->query_at(st, agg, window_ns, now_ns, out);"): Entry(
        "Operation", 1, _BACKENDS + " A query writes its aggregation's answer.",
        stands_on=_BACKENDS_ON),
    ("F", _ADAPT, "ds_result_t qr = vt->query_with_value("): Entry(
        "Operation", 1, _BACKENDS + " A query writes its aggregation's answer.",
        stands_on=_BACKENDS_ON),
    ("F", f"{_LD}/reader/atom_reader.c", "if (!w->fn(w->ctx, f))"): Entry(
        "no operand", 1,
        "The host's visitor for ds_rfcs_visit_atom (rfcs.h), handed a const field: the "
        "call returns a bool, and no value comes back into the closure through it.",
        stands_on=((f"{_LD}/reader/atom_reader.c", "static bool emit(walk_t *w, "
                                                   "const ds_rfcs_field_t *f)"),)),
    ("F", f"{_LD}/telemetry.c", "(void) cb(engine, metric, user);"): Entry(
        "no operand", 1,
        "The host's metric sink, set by ds_engine_set_metric_callback ([NCBK.1.5]), "
        "handed the metric: its result is discarded, and no value comes back into the "
        "closure through it.",
        stands_on=((f"{_LD}/telemetry.c", "engine->telemetry.metric_cb   = cb;"),)),
    ("F", f"{_LD}/wm.c", "ds_result_t r = visitor(e, user);"): Entry(
        "no operand", 1,
        "The host's ds_engine_for_each_fact visitor, run between ds_callback_enter and "
        "_leave so it cannot mutate working memory ([RARC.13.16], [RARC.13.17]); the "
        "fact is opaque to it, and no value comes back into the closure through the call.",
        stands_on=((f"{_LD}/wm.c", "ds_callback_enter(engine);"),)),

    # ── D: proto/'s floating fields, read from a protobuf-c struct ──────────
    **{("D", _LOADER, text): Entry(
        "ArtefactLiteral", 1,
        "Slot.tolerance is the artefact's, a slot's declared tolerance ([LGRA.5.9]). "
        "handle_slot refuses a NaN on its bits ([RDSC.9.10]) before any other read, then "
        "a negative ([RDSC.9.11]), then stores it in the slot's descriptor.",
        stands_on=((_LOADER, "if (rdsc_9_10_nan(m->tolerance)) {"),
                   (_LOADER, "if (m->tolerance < 0.0) {")))
       for text in ("if (rdsc_9_10_nan(m->tolerance)) {", "if (m->tolerance < 0.0) {",
                    "s->tolerance    = m->tolerance;")},
    **{("D", _RLOAD, text): Entry(
        "ArtefactLiteral", 1,
        "Expr.lit_float is an artefact literal. decode_expr_msg reads it only on the "
        "expression's LIT_FLOAT case, the oneof's winning member, refuses a NaN on its "
        "bits ([RDSC.9.10]), and stores it as the node's literal.",
        stands_on=((_RLOAD, "case DS_RETE_EXPR_LIT_FLOAT:"),
                   (_RLOAD, "if (rdsc_9_10_nan(msg->lit_float)) {")))
       for text in ("if (rdsc_9_10_nan(msg->lit_float)) {",
                    "node->lit_float = msg->lit_float;")},
    **{("D", _RLOAD, text): Entry(
        "ArtefactLiteral", 1,
        "AlphaLiteral.float_val is an artefact literal, an alpha test's operand. "
        "decode_alfa reads it only when value_case is FLOAT_VAL, refuses a NaN on its bits "
        "([RDSC.9.10]), and stores it as the test's literal.",
        stands_on=((_RLOAD, "case DS__V1__ALPHA_LITERAL__VALUE_FLOAT_VAL:"),
                   (_RLOAD, "if (rdsc_9_10_nan(lit->float_val)) {")))
       for text in ("if (rdsc_9_10_nan(lit->float_val)) {",
                    "o->literal = ds_rete_val_float(lit->float_val);")},
    **{("D", _CODEC, text): Entry(
        "ExternalFact", 1,
        "Arg.float_value is a FactExternal field's value, a fact from another tier "
        "([RFCS.23]). fx_field reads it only when FX_WANT finds the slot a Float and "
        "value_case FLOAT_VALUE, refuses a NaN on its bits ([LEXP.4.2], [NDET.1.4]), and "
        "stores it as the slot's value.",
        stands_on=((_CODEC, "FX_WANT(DS_SLOT_TYPE_FLOAT, DS__V1__ARG__VALUE_FLOAT_VALUE);"),
                   (_CODEC, "if (rdsc_9_10_nan(a->float_value))")))
       for text in ("if (rdsc_9_10_nan(a->float_value))", "v->v.f  = a->float_value;")},
    # The oneof's other members, stored where libds builds an Arg to write:
    # each store sets value_case to its own member, and the message goes only
    # to protobuf-c's pack, which writes the member value_case names.
    **{("D", _CODEC, store): Entry(
        "no operand", 1,
        f"{fn} builds an Arg for the wire and stores this member after setting value_case "
        f"to it. The Arg goes only to protobuf-c's pack, which writes the member "
        f"value_case names, and libds reads no member of it after.",
        stands_on=((_CODEC, case),))
       for fn, store, case in (
           ("fe_build", "a->int_value = v.v.i;",
            "a->value_case = DS__V1__ARG__VALUE_INT_VALUE;"),
           ("fe_build", 'a->string_value = (char *)(v.v.s ? v.v.s : "");',
            "a->value_case = DS__V1__ARG__VALUE_STRING_VALUE;"),
           ("fe_build", "a->bool_value = v.v.b ? 1 : 0;",
            "a->value_case = DS__V1__ARG__VALUE_BOOL_VALUE;"),
           ("fe_build", "a->json_value = text;",
            "a->value_case = DS__V1__ARG__VALUE_JSON_VALUE;"),
           ("fe_build", "a->bytes_value.data = (uint8_t *)v.v.bytes.data;",
            "a->value_case = DS__V1__ARG__VALUE_BYTES_VALUE;"),
           ("fe_build", "a->bytes_value.len  = v.v.bytes.len;",
            "a->value_case = DS__V1__ARG__VALUE_BYTES_VALUE;"),
           ("fe_build", "a->fact = inner;",
            "a->value_case = DS__V1__ARG__VALUE_FACT;"),
           ("call_arg_to_pb", "pb->int_value = a->value.v.i;",
            "pb->value_case = DS__V1__ARG__VALUE_INT_VALUE;"),
           ("call_arg_to_pb", 'pb->string_value = (char *)(a->value.v.s ? a->value.v.s : "");',
            "pb->value_case = DS__V1__ARG__VALUE_STRING_VALUE;"),
           ("call_arg_to_pb", "pb->bool_value = a->value.v.b ? 1 : 0;",
            "pb->value_case = DS__V1__ARG__VALUE_BOOL_VALUE;"),
           ("call_arg_to_pb", "pb->json_value = *json_owned;",
            "pb->value_case = DS__V1__ARG__VALUE_JSON_VALUE;"),
           ("call_arg_to_pb", "pb->bytes_value.data = (uint8_t *)a->value.v.bytes.data;",
            "pb->value_case = DS__V1__ARG__VALUE_BYTES_VALUE;"),
           ("call_arg_to_pb", "pb->bytes_value.len  = a->value.v.bytes.len;",
            "pb->value_case = DS__V1__ARG__VALUE_BYTES_VALUE;"),
           ("call_arg_to_pb", "pb->fact = fe;",
            "pb->value_case = DS__V1__ARG__VALUE_FACT;"))},

    # ── G: a NaN the code spells ─────────────────────────────────────────────
    ("G", f"{_LD}/builtins.c", "*out = ds_rete_val_float(NAN);"): Entry(
        "Operation", 1,
        "great_circle's result for a latitude outside [-90, 90] or a longitude outside "
        "[-180, 180], NaN and the infinities among them ([LEXP.5.11.3]): one range test "
        "per argument, so this is the function's value at an operand its clause gives "
        "NaN. NAN is a quiet NaN.",
        stands_on=((f"{_LD}/builtins.c", "if (!(lat1 >= -90.0 && lat1 <= 90.0) || "
                                         "!(lat2 >= -90.0 && lat2 <= 90.0) ||"),)),
}

# B, by union, for a union a compiler writes to move a value between two
# types of one size (Mercury's float in a word): its reads and stores in
# total, by no function, since its argument is the language's, not a tag's
# that a function tests. libds holds none.
TRANSFERS: dict[str, Entry] = {}

# B, by union: the union's tag or, for one with no tag, its container's and
# member's names.
UNIONS: dict[str, Entry] = {
    "ds_series_ring_sample.value": Entry(
        "carried", 11,
        "The tag is the ring's `element_type`, set at construction and in the clone and "
        "never again. Every read of `value.f64` is in a FLOAT arm of a test of it: "
        "ring_sample_as_double, avg, min, max, direction (numeric, not INT), "
        "count_distinct and value_matches_sample, called with the ring's own "
        "element_type. A store to another member is free_sample_string's and the "
        "clone's `str`, each under an `element_type == STRING` test, or one of "
        "ds_series_ring_buffer_update_int, _string and _bool, whose one caller, "
        "sbrb_update, calls each in the arm of a switch on the ring's element_type that "
        "names its type; update_float, the one store to `f64`, is called in the FLOAT "
        "arm alone. The callers are counted, so a second caller re-opens this.",
        stands_on=(
            (_RB, "rb->element_type = element_type;"),
            (_RB, "rb->element_type   = src->element_type;"),
            (_RB, "return rb->element_type == DS_SERIES_RING_ELEM_FLOAT"),
            (_RB, "sum += rb->element_type == DS_SERIES_RING_ELEM_FLOAT"),
            (_RB, "double m = rb->element_type == DS_SERIES_RING_ELEM_FLOAT"),
            (_RB, "double v = rb->element_type == DS_SERIES_RING_ELEM_FLOAT"),
            (_RB, "if (rb == NULL || out == NULL || !ring_is_numeric(rb)) return false;"),
            (_RB, "if (rb->element_type == DS_SERIES_RING_ELEM_INT) {"),
            (_RB, "switch (rb->element_type) {"),
            (_RB, "case DS_SERIES_RING_ELEM_FLOAT: {"),
            (_RB, "case DS_SERIES_RING_ELEM_FLOAT:"),
            (_RB, "if (value_matches_sample(rb->element_type, &rb->samples[i], value))"),
            (_RB, "if (rb->element_type == DS_SERIES_RING_ELEM_STRING"),
            (_RB, "if (src->element_type == DS_SERIES_RING_ELEM_STRING"),
            (_RBB, "switch (rb->element_type) {"),
            (_RBB, "case DS_SERIES_RING_ELEM_FLOAT:"),
            (_RBB, "case DS_SERIES_RING_ELEM_INT:"),
            (_RBB, "ds_series_ring_buffer_update_int(rb, value->v.i, ts_ns);"),
            (_RBB, "case DS_SERIES_RING_ELEM_STRING:"),
            (_RBB, "ds_series_ring_buffer_update_string(rb, value->v.s, ts_ns);"),
            (_RBB, "case DS_SERIES_RING_ELEM_BOOL:"),
            (_RBB, "ds_series_ring_buffer_update_bool(rb, value->v.b, ts_ns);"),
        ),
        stores=5,
        functions=tuple((_RB, fn, r, s) for fn, r, s in (
            ("ds_series_ring_buffer_avg", 1, 0), ("ds_series_ring_buffer_clone", 0, 1),
            ("ds_series_ring_buffer_count_distinct", 1, 0),
            ("ds_series_ring_buffer_direction", 2, 0), ("ds_series_ring_buffer_max", 2, 0),
            ("ds_series_ring_buffer_min", 2, 0), ("ds_series_ring_buffer_update_bool", 0, 1),
            ("ds_series_ring_buffer_update_int", 0, 1),
            ("ds_series_ring_buffer_update_string", 0, 1), ("free_sample_string", 0, 1),
            ("ring_sample_as_double", 1, 0), ("value_matches_sample", 2, 0))),
        callers=(("ds_series_ring_buffer_update_float", 2),
                 ("ds_series_ring_buffer_update_int", 1),
                 ("ds_series_ring_buffer_update_string", 1),
                 ("ds_series_ring_buffer_update_bool", 1))),
    "ds_json.v": Entry(
        "carried", 9,
        "The tag is the node's `kind`, set by json_new_node at allocation and by "
        "clone_node from its source, json.c's only stores to it; only json.c constructs "
        "nodes (internal/json.h). Every store to another member is to a node "
        "json_new_node just made with that member's kind, to an array or object under "
        "ds_json_array_append's and ds_json_object_set's kind refusals, or under "
        "clone_node's switch on the source's kind. Every read of `f` is in a "
        "DS_JSON_FLOAT arm: clone_node, ds_json_deep_equal (whose `b->v.f` is under "
        "the arm only because it returns first when the two kinds differ), "
        "ds_json_deep_hash, "
        "serialize_node, ds_json_get_float after json_check_kind, and "
        "ds_rete_json_to_val. The Float there was stored by json_new_float_node, the one "
        "store to `f`.",
        stands_on=(
            ("runtime/src/libds/json.c", "node->kind   = kind;"),
            ("runtime/src/libds/json.c", "node->kind   = src->kind;"),
            ("runtime/src/libds/json.c", "switch (src->kind) {"),
            ("runtime/src/libds/json.c", "case DS_JSON_FLOAT:"),
            ("runtime/src/libds/json.c", "if (a->kind != b->kind) return false;"),
            ("runtime/src/libds/json.c", "case DS_JSON_FLOAT:  return a->v.f == b->v.f;"),
            ("runtime/src/libds/json.c", "case DS_JSON_FLOAT: {"),
            ("runtime/src/libds/json.c",
             "ds_result_t rk = json_check_kind(node, DS_JSON_FLOAT,"),
            ("runtime/src/libds/json.c", "if (array->kind != DS_JSON_ARRAY)"),
            ("runtime/src/libds/json.c", "if (object->kind != DS_JSON_OBJECT)"),
            ("runtime/src/libds/json.c", "ds_json_t *node = json_new_node(DS_JSON_STRING);"),
            ("runtime/src/libds/json.c", "ds_json_t *node = json_new_node(DS_JSON_INT);"),
            ("runtime/src/libds/json.c", "ds_json_t *node = json_new_node(DS_JSON_ARRAY);"),
            ("runtime/src/libds/json.c", "ds_json_t *node = json_new_node(DS_JSON_OBJECT);"),
            ("runtime/src/libds/json.c", "ds_json_t *node = json_new_node(DS_JSON_BOOL);"),
            ("runtime/src/libds/json.c", "if (node != NULL) node->v.f = (f == 0.0) ? 0.0 : f;"),
            (_EVAL, "case DS_JSON_FLOAT:  return ds_rete_val_float(node->v.f);"),
        ),
        stores=24,
        functions=tuple(("runtime/src/libds/json.c", fn, r, s) for fn, r, s in (
            ("clone_node", 1, 7), ("ds_json_array_append", 0, 2), ("ds_json_deep_equal", 2, 0),
            ("ds_json_deep_hash", 2, 0), ("ds_json_get_float", 1, 0), ("ds_json_new_bool", 0, 1),
            ("ds_json_new_int", 0, 1), ("ds_json_new_string", 0, 1),
            ("ds_json_object_set", 0, 2), ("parse_array", 0, 3), ("parse_number", 0, 1),
            ("parse_object", 0, 3), ("parse_string", 0, 1), ("parse_value_at", 0, 2),
            ("serialize_node", 2, 0))) + ((_EVAL, "ds_rete_json_to_val", 1, 0),)),
    "ds_rete_expr.<anonymous>": Entry(
        "carried", 3,
        "The tag is the node's `kind`, set by ds_rete_expr_alloc (rete/expr.c), its one "
        "store, from the kind the loader decodes or the clone's source has. Every store "
        "to another member is in the arm of the loader's or the clone's switch on that "
        "kind which names the member. Every read of `lit_float` is in a "
        "DS_RETE_EXPR_LIT_FLOAT arm: known_value, ds_rete_eval and the clone. The Float "
        "was stored by the loader after [RDSC.9.10]'s refusal of a NaN Expr.lit_float, or "
        "copied from such a node by the clone.",
        stands_on=(
            (f"{_LD}/rete/expr.c", "if (e) e->kind = kind;"),
            (f"{_LD}/dsc/rete_loader.c", "ds_rete_expr_t *node = ds_rete_expr_alloc(kind);"),
            (f"{_LD}/dsc/rete_loader.c", "switch (kind) {"),
            (f"{_LD}/dsc/rete_loader.c", "if (rdsc_9_10_nan(msg->lit_float)) {"),
            (f"{_LD}/dsc/rete_loader.c", "node->lit_float = msg->lit_float;"),
            (f"{_LD}/dsc/rete_loader.c", "r = decode_interp(msg->interp, re, depth, node);"),
            (f"{_LD}/rete/clone.c", "ds_rete_expr_t *e = ds_rete_expr_alloc(src->kind);"),
            (f"{_LD}/rete/clone.c", "switch (src->kind) {"),
            (f"{_LD}/rete/clone.c",
             "case DS_RETE_EXPR_LIT_FLOAT: e->lit_float = src->lit_float; break;"),
            (_EVAL, "case DS_RETE_EXPR_LIT_FLOAT: *out = ds_rete_val_float(e->lit_float); "
                    "return true;"),
            (_EVAL, "case DS_RETE_EXPR_LIT_FLOAT:"),
        ),
        stores=59,
        functions=((_RLOAD, "decode_expr_msg", 0, 28), (_RLOAD, "decode_interp", 0, 2),
                   (f"{_LD}/rete/clone.c", "ds_rete_clone_expr", 1, 29),
                   (_EVAL, "ds_rete_eval", 1, 0), (_EVAL, "known_value", 1, 0))),
    "ds_rete_val.<anonymous>": Entry(
        "carried", 70,
        "The tag is the value's `kind`. It is FLOAT only through ds_rete_val_float "
        "(rete/val.h), which stores `f` beside it; every other constructor in val.h "
        "stores its kind with its member, and the other stores to a member (the clone, "
        "the rete loader's alpha literal, the bridge's Json and fact reference, eval's "
        "fact reference, the replay codec's live and paired values, the Json release) "
        "set `kind` first or are in an arm of a test of it naming the member. Every read "
        "of `f` is under a test of `kind`: a FLOAT arm or a FLOAT-only branch "
        "(call_arg_value, val_stringify_identity, series_narrow_to_slot_type, "
        "rete_val_to_slot_value, rete_val_to_sample, the alpha filter's format, "
        "nfct_1_4_6_convert, publish's NaN test, corr_key_eq, rk_walk, jt_value, the "
        "float adapters, cmp_vals, lmem_idx_val_hash and _eq, numeric_pair, val_cmp, "
        "render_value, the is-tests, negation, hash_idval, idkey_equal, slots_equal, "
        "the slot refusals, rete_val_to_slot, abs, currency_receiver, fx_visit), or is "
        "to_double's, whose `INT ? i : f` every caller reaches only after a test that "
        "the operand is INT or FLOAT (NUM_REQUIRE1, NUM_REQUIRE2, GEO_REQUIRE, fma's own "
        "loop, first_wins after NUM_REQUIRE2); floor, ceil, trunc and round read it after "
        "NUM_REQUIRE1 and INT_IS_ITS_OWN_ROUNDING's return of an Int. The callers of "
        "to_double are counted.",
        stands_on=(
            (f"{_LD}/rete/val.h",
             "ds_rete_val_t r; r.kind = DS_RETE_VAL_FLOAT;  r.f = v; return r;"),
            (f"{_LD}/builtins.c",
             "return (v->kind == DS_RETE_VAL_INT) ? (double)v->i : v->f;"),
            (f"{_LD}/builtins.c", "args[0].kind != DS_RETE_VAL_FLOAT) \\"),
            (f"{_LD}/builtins.c", "} else if (args[0].kind == DS_RETE_VAL_FLOAT) {"),
            (f"{_LD}/builtins.c", "} else if (a->kind == DS_RETE_VAL_FLOAT) {"),
            (_ADAPT, "if (v.kind != DS_RETE_VAL_FLOAT) return v;"),
            (_ADAPT, "if (v.kind != DS_RETE_VAL_FLOAT || isnan(v.f)) {"),
            (f"{_LD}/rete/adapters.c", "&& slots[bad].kind == DS_RETE_VAL_FLOAT"),
            (f"{_LD}/rete/adapters.c", "case DS_RETE_VAL_FLOAT: return a->f == b->f;"),
            (f"{_LD}/rete/adapters.c", "if (args[0].kind != DS_RETE_VAL_FLOAT) {"),
            (f"{_LD}/rete/alpha.c",
             "double av = (a->kind == DS_RETE_VAL_INT) ? (double)a->i : a->f;"),
            (f"{_LD}/rete/alpha.c",
             "double bv = (b->kind == DS_RETE_VAL_INT) ? (double)b->i : b->f;"),
            (f"{_LD}/rete/beta.c", "double   f = (v->f == 0.0) ? 0.0 : v->f;"),
            (_EVAL, "if (a->kind == DS_RETE_VAL_FLOAT && b->kind == DS_RETE_VAL_FLOAT) {"),
            (_EVAL, "double da = (a->kind == DS_RETE_VAL_INT) ? (double)a->i : a->f;"),
            (_EVAL, "} else if (v.kind == DS_RETE_VAL_FLOAT) {"),
            (_EVAL, "if (v.kind == DS_RETE_VAL_FLOAT) f = v.f;"),
            (_EVAL, "r.kind = DS_RETE_VAL_FACT_REF;"),
            (f"{_LD}/rete/wm_rete.c", "if (a[i].kind != b[i].kind) return false;"),
            (f"{_LD}/rete/wm_rete.c", "if (slot_values[i].kind == DS_RETE_VAL_FLOAT"),
            (f"{_LD}/wm_rete_bridge.c",
             "out.v.f = (v->kind == DS_RETE_VAL_FLOAT) ? v->f : 0.0;"),
            (f"{_LD}/wm_rete_bridge.c", "rv.kind = DS_RETE_VAL_FACT_REF;"),
            (f"{_LD}/wm_rete_bridge.c", "rv.kind = DS_RETE_VAL_JSON;"),
            (f"{_LD}/rfcs/codec.c", "out[i].kind = DS_RETE_VAL_JSON;"),
            (f"{_LD}/rfcs/codec.c", "o[s]->kind = DS_RETE_VAL_JSON;"),
            (f"{_LD}/rete/engine.c", "slots[es].kind = DS_RETE_VAL_JSON;"),
            (f"{_LD}/rete/loader.c",
             "out->literal.kind == DS_RETE_VAL_STR && out->literal.s.ptr) {"),
            (f"{_LD}/rete/clone.c", "switch (src->kind) {"),
        ),
        stores=33,
        functions=tuple((f"{_LD}/{file}", fn, r, s) for file, fn, r, s in (
            ("builtins.c", "builtin_abs", 1, 0), ("builtins.c", "builtin_ceil", 1, 0),
            ("builtins.c", "builtin_floor", 1, 0), ("builtins.c", "builtin_round", 1, 0),
            ("builtins.c", "builtin_trunc", 1, 0), ("builtins.c", "currency_receiver", 1, 0),
            ("builtins.c", "fx_visit", 1, 0), ("builtins.c", "to_double", 1, 0),
            ("engine_rete_adapters.c", "_fmt_alpha_filter", 1, 0),
            ("engine_rete_adapters.c", "call_arg_value", 1, 0),
            ("engine_rete_adapters.c", "nfct_1_4_6_convert", 2, 0),
            ("engine_rete_adapters.c", "rete_val_to_sample", 1, 0),
            ("engine_rete_adapters.c", "rete_val_to_slot_value", 1, 0),
            ("engine_rete_adapters.c", "series_narrow_to_slot_type", 4, 0),
            ("engine_rete_adapters.c", "val_stringify_identity", 1, 0),
            ("rete/adapters.c", "adapter_ds_float_to_int", 1, 0),
            ("rete/adapters.c", "adapter_ds_float_to_string", 1, 0),
            ("rete/adapters.c", "corr_key_eq", 2, 0),
            ("rete/adapters.c", "ds_rete_publish_values", 2, 0),
            ("rete/adapters.c", "jt_value", 2, 0), ("rete/adapters.c", "rk_walk", 1, 0),
            ("rete/alpha.c", "cmp_vals", 4, 0),
            ("rete/beta.c", "lmem_idx_val_eq", 2, 0), ("rete/beta.c", "lmem_idx_val_hash", 2, 0),
            ("rete/clone.c", "ds_rete_clone_val", 0, 5), ("rete/engine.c", "eval_actions", 0, 1),
            ("rete/eval.c", "ds_rete_eval", 6, 1), ("rete/eval.c", "numeric_pair", 4, 0),
            ("rete/eval.c", "render_value", 5, 0), ("rete/eval.c", "val_cmp", 6, 0),
            ("rete/loader.c", "convert_alpha_test", 0, 1),
            ("rete/val.h", "ds_rete_val_bool", 0, 1), ("rete/val.h", "ds_rete_val_bytes", 0, 2),
            ("rete/val.h", "ds_rete_val_int", 0, 1),
            ("rete/val.h", "ds_rete_val_json_borrow", 0, 1),
            ("rete/val.h", "ds_rete_val_null", 0, 1), ("rete/val.h", "ds_rete_val_ratio", 0, 2),
            ("rete/val.h", "ds_rete_val_str", 0, 2), ("rete/val.h", "ds_rete_val_time", 0, 2),
            ("rete/val.h", "ds_rete_val_unbound", 0, 1),
            ("rete/wm_rete.c", "ds_rete_slot_refused", 2, 0),
            ("rete/wm_rete.c", "hash_idval", 2, 0), ("rete/wm_rete.c", "idkey_equal", 2, 0),
            ("rete/wm_rete.c", "rete_validate_slot_kinds", 2, 0),
            ("rete/wm_rete.c", "slots_equal", 4, 0),
            ("rete/wm_rete.c", "wm_release_owned_json_slots", 0, 1),
            ("rfcs/codec.c", "fx_live_vals", 0, 3), ("rfcs/codec.c", "fx_pair_vals", 0, 4),
            ("wm_rete_bridge.c", "rete_val_to_slot", 1, 0),
            ("wm_rete_bridge.c", "slot_to_rete_val", 0, 4))),
        callers=(("to_double", 77),)),
}

_SLOT = "ds_slot_value.v"
_ARG = "ds_arg_value.v"
_RFCS_FIELD = "ds_rfcs_field.v"
_WM = f"{_LD}/wm.c"
_BRIDGE = f"{_LD}/wm_rete_bridge.c"
_BB = f"{_LD}/series/builtin_backends.c"
_SDISP = f"{_LD}/series/dispatch.c"
_FD = f"{_LD}/series/fifo_deque.c"
_WE = f"{_LD}/series/welford_ewma.c"
_DISPATCHER = f"{_LD}/dispatcher.c"

# A store to a member of a host union other than its floating one. The tag
# is the value's `kind`; each such store sets `kind` to the stored member's
# kind in the same arm, or is in an arm of a test of `kind` naming that
# member, so no read of the floating member under the tag reads its bits.
_TAGGED_STORE = (
    "Stores to members other than the floating one, under the union's tag rule: the tag "
    "is `kind`, and each store sets `kind` to its member's kind in the same arm, or is "
    "in an arm of a test of `kind` naming its member (the lines named). No read of the "
    "floating member under the tag reads these bits.")


def _stores(n: int, *on: tuple[str, str], why: str = "") -> Entry:
    return Entry("carried", 0, (why + " " if why else "") + _TAGGED_STORE,
                 stands_on=tuple(on), stores=n)


# A series backend's update reads its sample: every sample reaches it through
# ds_series_absorb_one, from rete_val_to_sample's copy of a fact slot's value
# with that value's kind, or, for a null, `nulls: zero`'s 0.0 or `nulls:
# hold`'s last absorbed sample.
_SAMPLE = (
    "A series sample, read in a FLOAT arm of a test of its `kind`. Every sample reaches a "
    "backend's update through ds_series_absorb_one's vt->update: rete_val_to_sample's "
    "copy of a fact slot's value with its kind, or for a null `nulls: zero`'s 0.0 and "
    "`nulls: hold`'s last absorbed sample ([LNUL.8.6]). The Float is one the runtime "
    "stored.")
_SAMPLE_ON = (
    (_SDISP, "ds_result_t r = vt->update("),
    (_ADAPT, "out->kind = DS_SLOT_FLOAT; out->v.f = rv->f; return true;"),
    (_SDISP, "substituted.v.f  = 0.0;"),
    (_SDISP, "substituted = row->last_value;"),
)
_QUERY = (
    "A series backend's query: `kind` is made FLOAT before the aggregation writes its "
    "answer through `&out_value->v.f` (stdev, variance, rate, a percentile), or is made "
    "null where the aggregation has none ([LSER.16.3.3], [LSER.16.9], [LSER.17.2]). The "
    "answer is arithmetic on stored samples, quiet whenever no sample is a signalling NaN "
    "(ldet_3_6_2__results_are_quiet).")

# E: a union a shipped header declares, by (union, the file its site is in,
# the function): the reads of its floating member and the stores to another
# member that function makes. A host union carries values of several sources,
# so each function's entry names the source its reads are.
HOST_UNIONS: dict[tuple[str, str, str], Entry] = {
    # ── ds_arg_value_t: a call argument, built by libds for the host ─────────
    (_ARG, _DISPATCHER, "ds_dispatcher_call_typed"): Entry(
        "carried", 2,
        "The NaN refusal of a call's arguments, `v.f != v.f` under `kind == DS_ARG_FLOAT`: "
        "a comparison, not a test of the bits. Every argument reaching it is one "
        "call_arg_value built in the rete engine's call adapter, storing `v.f` from a rete "
        "value's Float in the FLOAT arm. ds_dispatcher_call, its other caller, is called "
        "nowhere in the closure and named once, its address stored in the dispatch table "
        "for a compiled RHS function, and a terminal's rhs_fn is set only by the clone's "
        "copy of its source's, in a node allocated zeroed, so no compiled RHS runs. The "
        "callers are counted, a function named as a value with its calls, so a call of "
        "ds_dispatcher_call, or another naming, re-opens this.",
        stands_on=((_DISPATCHER, "if (args[i].value.kind == DS_ARG_FLOAT"),
                   (_ADAPT, "out->kind = DS_ARG_FLOAT;  out->v.f = v->f;            "
                            "return DS_OK_R;"),
                   (_DISPATCHER, "engine->dispatch_table.call         = ds_dispatcher_call;"),
                   (f"{_LD}/rete/terminal.c", "n->rhs_fn            = src->rhs_fn;"),
                   (f"{_LD}/rete/engine.c", "if (term->rhs_fn != NULL) {")),
        callers=(("ds_dispatcher_call_typed", 2), ("ds_dispatcher_call", 1))),
    (_ARG, _ADAPT, "call_arg_value"): _stores(
        12, (_ADAPT, "out->kind = DS_ARG_INT;    out->v.i = v->i;            return DS_OK_R;"),
        (_ADAPT, "out->kind = DS_ARG_BYTES;"), (_ADAPT, "out->kind = DS_ARG_ENCODED_FACT;")),
    (_ARG, _CODEC, "call_arg_to_pb"): Entry(
        "no operand", 1,
        "call_arg_to_pb copies a call argument's Float into the Arg it builds for the "
        "recorded call, in the DS_ARG_FLOAT arm, after setting value_case to it. The Arg "
        "goes only to protobuf-c's pack, which writes its bits.",
        stands_on=((_CODEC, "case DS_ARG_FLOAT:"),
                   (_CODEC, "pb->value_case = DS__V1__ARG__VALUE_FLOAT_VALUE;"))),

    # ── ds_rfcs_field_t: a decoded field, handed to the host's visitor ───────
    (_RFCS_FIELD, f"{_LD}/reader/atom_reader.c", "visit_value"): _stores(
        11, (f"{_LD}/reader/atom_reader.c", "f.kind = DS_RFCS_FIELD_ENUM;"),
        (f"{_LD}/reader/atom_reader.c", "f.kind = DS_RFCS_FIELD_STRING;"),
        (f"{_LD}/reader/atom_reader.c", "f.kind = DS_RFCS_FIELD_BYTES;"),
        why="The field goes to the host's visitor (rfcs.h); libds reads no member of it."),

    # ── ds_slot_value_t: a slot's value, libds's and the host's ─────────────
    (_SLOT, _LOADER, "initial_slot_value"): Entry(
        "ArtefactLiteral", 1, _INITIAL + " This one copies the bits into `v.f` under kind 3's "
        "DS_SLOT_FLOAT; every other member is stored after its own kind.",
        stands_on=_INITIAL_GATE + ((_LOADER, "out->kind = DS_SLOT_FLOAT;"),
                                   (_LOADER, "out->kind = DS_SLOT_STRING;")),
        stores=4),
    (_SLOT, _LOADER, "lgra_24_3_item"): _stores(1, (_LOADER, "vals[i].kind = DS_SLOT_INT;")),
    (_SLOT, f"{_LD}/engine_clone.c", "clone_series"): _stores(
        1, (f"{_LD}/engine_clone.c",
            "if (sr->has_last_value && sr->last_value.kind == DS_SLOT_STRING) {")),
    (_SLOT, _ADAPT, "ds_rete_engine_absorb_pending"): _stores(
        1, (_ADAPT, "if (ent.value.kind == DS_SLOT_STRING)")),
    (_SLOT, _ADAPT, "nfct_1_4_6_convert"): Entry(
        "HostConversion", 2,
        "ds_schema_slot_to_stored's and _from_stored's `in` ([NFCT.1.4.6], libds.h), the "
        "host's value. nfct_1_4_6_convert refuses an `in` whose kind is not the slot's "
        "([NFCT.2.3]), then one that is a NaN, on its bits, before ds_api_enter's "
        "environment: that test is the first read. The second makes it the conversion's "
        "operand, after the test. The one store, `v.i`, sets `kind` to Int first.",
        stands_on=((_ADAPT, "if (in->kind != (is_float ? DS_SLOT_FLOAT : DS_SLOT_INT))"),
                   (_ADAPT, "if (is_float && rdsc_9_10_nan(in->v.f))"),
                   (_ADAPT, "out->kind = DS_SLOT_INT;")),
        stores=1),
    (_SLOT, _ADAPT, "rete_val_to_sample"): _stores(4, (_ADAPT, "out->kind = DS_SLOT_STRING;")),
    (_SLOT, _ADAPT, "rete_val_to_slot_value"): _stores(
        4, (_ADAPT, "case DS_RETE_VAL_INT:   out->kind = DS_SLOT_INT;    out->v.i = rv->i; "
                    "break;")),
    (_SLOT, _ADAPT, "slot_value_to_rete_val"): Entry(
        "carried", 1,
        "A series read's `result`, in the DS_SLOT_FLOAT arm of a switch on its kind. Its "
        "two callers pass the value a backend's query or query_with_value wrote: an "
        "aggregation's answer (the backends' query entries). The callers are counted.",
        stands_on=((_ADAPT, "case DS_SLOT_FLOAT:  return ds_rete_val_float(sv->v.f);"),),
        callers=(("slot_value_to_rete_val", 2),)),
    (_SLOT, _CODEC, "decode_body"): Entry(
        "ReplayedFact", 1,
        "A recorded fact's Float slot ([RFCS.6.3]): decode_body reads its 64 bits, refuses "
        "them when they are a NaN, on the bits as [RDSC.9.10] judges an artefact's, and "
        "copies them into `v.f` (SITES's A entry for the same line). Every other store "
        "sets `kind` from the slot's type first, or is under a test of `kind` naming its "
        "member.",
        stands_on=((_CODEC, "if (rdsc_9_10_nan_bits(bits)) {"),
                   (_CODEC, "if (idx < n && values[idx].kind == DS_SLOT_FLOAT) {"),
                   (_CODEC, "values[i].kind = DS_SLOT_STRING;"),
                   (_CODEC, "if (values[idx].kind == DS_SLOT_BOOL)"),
                   (_CODEC, "if (values[idx].kind == DS_SLOT_STRING) {"),
                   (_CODEC, "} else if (values[idx].kind == DS_SLOT_BYTES) {"),
                   (_CODEC, "} else if (values[idx].kind == DS_SLOT_JSON) {"),
                   (_CODEC, "if (values[i].kind != DS_SLOT_FACT_REF || !(state[i] & NB_SEEN))")),
        stores=12),
    (_SLOT, _CODEC, "emit_fact_fields"): Entry(
        "no operand", 1,
        "emit_fact_fields writes a fact's Float slot to the stream as its 64 bits, in the "
        "DS_SLOT_FLOAT arm: the copy reads the bits, and the one test is of the bits.",
        stands_on=((_CODEC, "case DS_SLOT_FLOAT: {"),
                   (_CODEC, "if (present || bits != 0) {"))),
    (_SLOT, _CODEC, "fe_build"): Entry(
        "no operand", 1,
        "fe_build copies a live fact's Float slot into the FactExternal Arg it builds, in the "
        "DS_SLOT_FLOAT arm, after setting value_case to it. The Arg goes only to "
        "protobuf-c's pack, which writes its bits.",
        stands_on=((_CODEC, "a->value_case = DS__V1__ARG__VALUE_FLOAT_VALUE;"),)),
    (_SLOT, _CODEC, "free_owned_json"): _stores(
        1, (_CODEC, "if (values[i].kind == DS_SLOT_JSON && values[i].v.json != NULL) {")),
    (_SLOT, _CODEC, "fx_deliver"): _stores(
        1, (_CODEC, "if (x->ref[k] < 0) continue;"), (_CODEC, "v->kind  = DS_SLOT_FACT_REF;"),
        why="fx_deliver fills `v.ref` only for a slot fx_field planned as a reference, "
            "setting `kind` to DS_SLOT_FACT_REF where it sets `*ref`."),
    (_SLOT, _CODEC, "fx_field"): _stores(
        8, (_CODEC, "v->kind = DS_SLOT_INT;"), (_CODEC, "v->kind = DS_SLOT_STRING;"),
        (_CODEC, "v->kind = DS_SLOT_BOOL;"), (_CODEC, "v->kind   = DS_SLOT_JSON;"),
        (_CODEC, "v->kind = DS_SLOT_BYTES;"), (_CODEC, "v->kind   = DS_SLOT_FACT_REF;"),
        (_CODEC, "v->kind  = DS_SLOT_FACT_REF;")),
    **{(_SLOT, _CODEC, fn): Entry(
        "carried", n,
        f"{fn} reads a planned copy's Float key or slot value, in a DS_SLOT_FLOAT arm"
        f"{extra}. A planned value's Float was stored by fx_field after its NaN refusal on "
        f"the bits ([LEXP.4.2]; D's Arg.float_value entry); a live fact's slot is one the "
        f"engine holds.",
        stands_on=((_CODEC, line), (_CODEC, "if (rdsc_9_10_nan(a->float_value))")) + more)
       for fn, n, line, extra, more in (
           ("fx_key_val_eq", 2, "case DS_SLOT_FLOAT:  return a->v.f == b->v.f;",
            ", after it returns on two kinds that differ",
            ((_CODEC, "if (a->kind != b->kind) return false;"),)),
           ("fx_live_vals", 1, "case DS_SLOT_FLOAT: out[i] = ds_rete_val_float(v->v.f); break;",
            "", ()),
           ("fx_pair_vals", 1,
            "case DS_SLOT_FLOAT: *o[s] = ds_rete_val_float(v->v.f); break;", "", ()))},
    (_SLOT, _CODEC, "fx_top_no_target"): _stores(
        1, (_CODEC, "x->values[i].kind  = DS_SLOT_FACT_REF;")),
    (_SLOT, _BB, "sbfd_query"): _stores(2, (_BB, "out_value->kind = DS_SLOT_BOOL;")),
    (_SLOT, _BB, "sbmd_query"): _stores(2, (_BB, "out_value->kind = DS_SLOT_INT;")),
    (_SLOT, _BB, "sbmd_update"): Entry(
        "carried", 1, _SAMPLE,
        stands_on=_SAMPLE_ON + ((_BB, "ds_series_mono_deque_update(md, value->v.f, ts_ns);"),)),
    (_SLOT, _BB, "sbni_update"): Entry(
        "carried", 1, _SAMPLE,
        stands_on=_SAMPLE_ON + ((_BB, "case DS_SLOT_FLOAT: v = value->v.f;          break;"),)),
    (_SLOT, _BB, "sbwe_update"): Entry(
        "carried", 1, _SAMPLE, stands_on=_SAMPLE_ON + ((_BB, "v = value->v.f;"),)),
    (_SLOT, _BB, "sbwe_query"): Entry(
        "Operation", 3, _QUERY + " " + _TAGGED_STORE,
        stands_on=((_BB, "out_value->kind = DS_SLOT_FLOAT;"),
                   (_BB, "if (!ds_series_welford_ewma_stdev(we, &out_value->v.f))"),
                   (_BB, "out_value->kind = DS_SLOT_INT;"),
                   (_BB, "out_value->kind = DS_SLOT_BOOL;")),
        stores=7),
    (_SLOT, _BB, "sbwe_set_typed"): _stores(1, (_BB, "dst->kind = DS_SLOT_STRING;")),
    (_SLOT, _SDISP, "ds_series_absorb_one"): _stores(
        2, (_SDISP, "substituted.kind = DS_SLOT_INT;"),
        (_SDISP, "if (sample->kind == DS_SLOT_STRING) {")),
    (_SLOT, _FD, "ds_series_fifo_deque_clone"): _stores(
        1, (_FD, "if (src->buf[i].value.kind == DS_SLOT_STRING")),
    (_SLOT, _FD, "ds_series_fifo_deque_update"): _stores(
        1, (_FD, "if (value->kind == DS_SLOT_STRING && value->v.s) {")),
    (_SLOT, _FD, "entry_release"): Entry(
        "carried", 0,
        "entry_release clears a released entry's `v.s` whatever its kind. Its one caller, "
        "fd_pop_front, then moves `head` past the entry, and nothing reads it until "
        "fd_push_back overwrites it whole. The callers are counted.",
        stands_on=((_FD, "entry_release(e);"),
                   (_FD, "fd->head = (fd->head + 1) % fd->cap;"),
                   (_FD, "fd->buf[fd->tail] = entry;")),
        stores=1, callers=(("entry_release", 1),)),
    (_SLOT, _RES, "ds_series_reservoir_clone"): _stores(
        1, (_RES, "if (rs->samples[i].kind == DS_SLOT_STRING)")),
    (_SLOT, _RES, "ds_series_reservoir_percentile"): Entry(
        "carried", 1,
        _SAMPLE + " slot_set stores each sample whole from the value its update is given.",
        stands_on=_SAMPLE_ON + ((_RES, "if (rs->samples[i].kind == DS_SLOT_FLOAT)"),
                                (_RES, "rs->samples[idx] = *v;"))),
    (_SLOT, _RES, "ds_series_reservoir_query"): Entry(
        "carried", 1,
        _SAMPLE + " slot_set stores each sample whole from the value its update is given. "
        + _TAGGED_STORE,
        stands_on=_SAMPLE_ON + ((_RES, "if (rs->samples[i].kind == DS_SLOT_FLOAT) {"),
                                (_RES, "rs->samples[idx] = *v;"),
                                (_RES, "out_value->kind = DS_SLOT_BOOL;"),
                                (_RES, "out_value->kind = DS_SLOT_INT;")),
        stores=3),
    (_SLOT, _RES, "slot_set"): _stores(1, (_RES, "rs->samples[idx].kind = DS_SLOT_STRING;")),
    (_SLOT, _RB, "value_matches_sample"): Entry(
        "carried", 2,
        "count_of's and contains' lookup value, compared in a DS_SLOT_FLOAT test of its "
        "kind: sbrb_query_with_value's lookup_value, which the rete engine's series read "
        "makes from a rule's value with rete_val_to_slot_value, storing `v.f` in the FLOAT "
        "arm. The callers are counted.",
        stands_on=((_RB, "if (v->kind == DS_SLOT_FLOAT) return s->value.f64 == v->v.f;"),
                   (_ADAPT, "rete_val_to_slot_value(&args[5], &lookup);"),
                   (_ADAPT, "case DS_RETE_VAL_FLOAT: out->kind = DS_SLOT_FLOAT;  "
                            "out->v.f = rv->f; break;")),
        callers=(("ds_series_ring_buffer_count_of", 1), ("ds_series_ring_buffer_contains", 1),
                 ("rete_val_to_slot_value", 1))),
    (_SLOT, _RBB, "sbrb_percentile"): Entry(
        "Operation", 1, _QUERY,
        stands_on=((_RBB, "switch (ds_series_ring_buffer_percentile(rb, pct, "
                          "&out_value->v.f)) {"),
                   (_RBB, "case DS_SERIES_RING_PCTL_VALUE:"))),
    (_SLOT, _RBB, "sbrb_query"): Entry(
        "Operation", 3, _QUERY + " " + _TAGGED_STORE,
        stands_on=((_RBB, "out_value->kind = DS_SLOT_FLOAT;"),
                   (_RBB, "if (!ds_series_ring_buffer_stdev(rb, &out_value->v.f))"),
                   (_RBB, "out_value->kind = DS_SLOT_INT;")),
        stores=6),
    (_SLOT, _RBB, "sbrb_query_with_value"): _stores(
        2, (_RBB, "out_value->kind = DS_SLOT_INT;"), (_RBB, "out_value->kind = DS_SLOT_BOOL;")),
    (_SLOT, _RBB, "sbrb_update"): Entry(
        "carried", 1, _SAMPLE,
        stands_on=_SAMPLE_ON + ((_RBB, "if (value->kind == DS_SLOT_FLOAT) {"),)),
    (_SLOT, _WE, "ds_series_welford_ewma_clone"): _stores(
        2, (_WE, "if (we->typed_last.kind == DS_SLOT_STRING)"),
        (_WE, "if (we->typed_first.kind == DS_SLOT_STRING)")),
    (_SLOT, _WE, "typed_as_double"): Entry(
        "carried", 1,
        _SAMPLE + " typed_first and typed_last are sbwe_set_typed's whole copies of samples.",
        stands_on=_SAMPLE_ON + (
            (_WE, "if (v->kind == DS_SLOT_FLOAT) { *out = v->v.f;            return true; }"),
            (_BB, "*dst = *src;"))),
    (_SLOT, _WM, "ds_fact_get_slot_unchecked"): _stores(
        1, (_WM, "if (out_value->kind == DS_SLOT_FACT_REF)")),
    (_SLOT, _WM, "canonical_slot_value"): Entry(
        "carried", 0,
        "A Duration's canonical value, `(ds_slot_value_t){ .kind = DS_SLOT_INT, .v.i = 0 }`, "
        "the zero Int stored with its kind in one initializer. gcc clears the object for "
        "it and stores nothing to `v.i`; clang stores the member. " + _TAGGED_STORE,
        stands_on=((_WM, "*out = (ds_slot_value_t){ .kind = DS_SLOT_INT, .v.i = 0 };"),),
        stores=1, on=("arm", "wasm32")),
    (_SLOT, _WM, "engine_assert_canonical"): Entry(
        "HostAssert", 1,
        "ds_engine_assert's `values` (libds.h), the host's, and every other assert's, which "
        "all pass here. After wm_validate_assert_values, engine_assert_canonical refuses a "
        "Float slot value that is a NaN, on its bits ([LEXP.4.2], [NDET.1.4]): that test "
        "is this read, and nothing reads the value before it. The store is the CallError "
        "code's `v.s`, under its `kind == DS_SLOT_STRING` test.",
        stands_on=((_WM, "ds_result_t vr = wm_validate_assert_values(schema, values, "
                         "n_values);"),
                   (_WM, "if (values[i].kind == DS_SLOT_FLOAT && "
                         "rdsc_9_10_nan(values[i].v.f)) {"),
                   (_WM, "if (values[i].kind == DS_SLOT_STRING && cs != NULL")),
        stores=1),
    (_SLOT, _WM, "wm_fact_release"): _stores(
        1, (_WM, "if (f->slots[i].kind == DS_SLOT_JSON && f->slots[i].v.json != NULL) {")),
    (_SLOT, f"{_LD}/wm.h", "ds_wm_slot_of_ref_id"): _stores(
        1, (f"{_LD}/wm.h", "v.kind = DS_SLOT_FACT_REF;")),
    (_SLOT, _BRIDGE, "assert_bridge_body"): _stores(
        2, (_BRIDGE, "} else if (fact->slots[i].kind == DS_SLOT_JSON")),
    (_SLOT, _BRIDGE, "ds_rete_wm_wrap_emitted_fact"): _stores(
        2, (_BRIDGE, "if (wrapper->slots[j].kind == DS_SLOT_JSON)"),
        (_BRIDGE, "if (wrapper->slots[i].kind == DS_SLOT_JSON")),
    (_SLOT, _BRIDGE, "ds_wm_bridge_clone"): _stores(
        2, (_BRIDGE, "if (cw->slots[s].kind == DS_SLOT_JSON && cw->slots[s].v.json != NULL) {")),
    (_SLOT, _BRIDGE, "rete_val_to_slot"): _stores(
        10, (_BRIDGE, "out.kind = DS_SLOT_INT;"), (_BRIDGE, "out.kind = DS_SLOT_BOOL;"),
        (_BRIDGE, "out.kind = DS_SLOT_STRING;"), (_BRIDGE, "out.kind = DS_SLOT_BYTES;"),
        (_BRIDGE, "out.kind = DS_SLOT_JSON;")),
    (_SLOT, _BRIDGE, "slot_to_rete_val"): Entry(
        "carried", 1,
        "An asserted value, in the DS_SLOT_TYPE_FLOAT arm of the slot's type after a null "
        "returns. Its one caller, ds_rete_wm_assert_inner, is reached only through "
        "assert_bridge_body from engine_assert_canonical, after wm_validate_assert_values "
        "holds each value's kind to its slot's type and the NaN refusal on the bits (the "
        "HostAssert entry). The read is by the slot's declared type and the NaN refusal by "
        "the value's kind, so the kind-to-type refusal of a non-FLOAT value in a FLOAT slot "
        "is what joins them. The callers are counted.",
        stands_on=((_BRIDGE, "if (v->kind == DS_SLOT_NULL)"),
                   (_BRIDGE, "case DS_SLOT_TYPE_FLOAT: return ds_rete_val_float(v->v.f);"),
                   (_WM, "if (kind != DS_SLOT_FLOAT)"),
                   (_WM, "ar = ds_rete_wm_assert_bridge(engine, schema, values, n_values, "
                         "out_fact);")),
        callers=(("ds_rete_wm_assert_inner", 1), ("assert_bridge_body", 1),
                 ("ds_rete_wm_assert_bridge", 1))),
    (_SLOT, _BRIDGE, "wrapper_bind_interned"): _stores(
        3, (_BRIDGE, "if (slot->kind == DS_SLOT_STRING) {"),
        (_BRIDGE, "} else if (slot->kind == DS_SLOT_BYTES) {")),

    # ── a struct's floating member, and a floating parameter ─────────────────
    ("ds_slot_desc.tolerance", f"{_LD}/schema.c", "ds_schema_new"): Entry(
        "no operand", 1,
        "ds_schema_new's one caller in the closure is ds_engine_register_schema, which "
        "libds's own C calls nowhere: engine.h declares it for libds's unit tests, and a "
        "schema reaches an integrator's engine only from an artefact ([NFCT.1.1]). The "
        "callers are counted, so a first call re-opens this.",
        callers=(("ds_schema_new", 1), ("ds_engine_register_schema", 0))),
    ("ds_slot_desc.tolerance", _ADAPT, "ds_engine_register_schema_in_rete"): Entry(
        "no operand", 1,
        "ds_engine_register_schema_in_rete's one caller is ds_engine_register_schema, "
        "which libds's own C calls nowhere (the ds_schema_new entry). The callers are "
        "counted.",
        callers=(("ds_engine_register_schema_in_rete", 1), ("ds_engine_register_schema", 0))),
    ("ds_slot_desc.tolerance", _CODEC, "rfcs_announce_schemas"): Entry(
        "no operand", 1,
        "rfcs_announce_schemas copies a slot's tolerance, where has_tolerance is set, into "
        "the SchemaDef's Slot message it packs for the stream; protobuf-c writes its bits.",
        stands_on=((_CODEC, "sm.tolerance     = sl->has_tolerance ? sl->tolerance : 0.0;"),)),
    ("ds_json_new_float(v)", f"{_LD}/json.c", "ds_json_new_float"): Entry(
        "JsonFloat", 1,
        "ds_json_new_float's `v` (libds.h), the host's value for a Json float. "
        "ds_float_nonfinite refuses it on its bits when it is not finite, a NaN among them "
        "([LGRA.5.8.10], [IDAT.3.3.9]), before anything else reads it; "
        "json_new_float_node then stores it, folding a zero's sign ([LGRA.5.8.8]), an "
        "operation on a finite value.",
        stands_on=((f"{_LD}/json.c", "if (ds_float_nonfinite(v))"),
                   (f"{_LD}/json.c", "ds_json_t *node = json_new_float_node(v);"),
                   (f"{_LD}/float_bits.h",
                    "return ((ds_float_bits(d) >> 52) & 0x7FFu) == 0x7FFu;"))),
}

_OUT = (
    "An out parameter: libds writes through it and reads no Float the host put there. "
    "Each read of a floating member libds makes is an E site its function's entry judges.")

# E's bound: every parameter of a function a shipped header declares that
# points to, or is, storage holding a floating value, by (function, its
# index). -aux-info gives the set; one with no entry, or an entry for none,
# fails the run.
HOST_PARAMS: dict[tuple[str, int], Entry] = {
    ("ds_engine_assert", 2): Entry(
        "HostAssert", 1,
        "`values`, the host's: read in engine_assert_canonical, whose E entry is "
        "HostAssert, at its NaN refusal on the bits and after it.",
        stands_on=((_WM, "if (values[i].kind == DS_SLOT_FLOAT && "
                         "rdsc_9_10_nan(values[i].v.f)) {"),)),
    **{(fn, 2): Entry(
        "HostConversion", 1,
        "`in`, the host's: read in nfct_1_4_6_convert, whose E entry is HostConversion, at "
        "its NaN refusal on the bits and after it.",
        stands_on=((_ADAPT, "if (is_float && rdsc_9_10_nan(in->v.f))"),))
       for fn in ("ds_schema_slot_to_stored", "ds_schema_slot_from_stored")},
    **{(fn, 3): Entry("no operand", 1, _OUT + " The conversion's result goes here.")
       for fn in ("ds_schema_slot_to_stored", "ds_schema_slot_from_stored")},
    ("ds_schema_get_slot", 2): Entry(
        "no operand", 1, _OUT + " ds_schema_get_slot copies the slot's descriptor into it."),
    ("ds_fact_get_slot", 3): Entry(
        "no operand", 1, _OUT + " ds_fact_get_slot copies the fact's slot value into it."),
    ("ds_json_get_float", 1): Entry(
        "no operand", 1,
        "The out-parameter `double *out`, which ds_json_get_float writes a Json float "
        "node's value through. It has no member, so a read of `*out` is a read at `double` "
        "through a `double *`: no C site and no E site. That libds reads no Float the host "
        "put there rests on reading the function, whose one use of `out` is the store.",
        stands_on=((f"{_LD}/json.c", "*out = node->v.f;"),)),
    ("ds_rfcs_encode_call", 6): Entry(
        "no operand", 1,
        "The host's call arguments, each copied into the ActionCall record's Arg by "
        "call_arg_to_pb, whose E entry is no operand: protobuf-c writes their bits."),
    ("ds_rfcs_recorder_on_event", 1): Entry(
        "no operand", 1,
        "`ev`, the stream event the host's callback received, handed back. The floating "
        "storage it reaches is the action_call arm's `args`, call arguments libds built "
        "(call_arg_value, carried); its other pointer members reach an opaque ds_fact_t or "
        "ds_json_t, text or integers. The recorder hands `args` whole to ds_rfcs_encode_call, "
        "whose parameter 6 is no operand.",
        stands_on=((f"{_LD}/rfcs/codec.c", "ev->p.action_call.args,"),)),
    **{(fn, i): Entry(
        "no operand", 1, _OUT + " decode_body writes each slot's value into it (its E entry, "
        "ReplayedFact).")
       for fn, i in (("ds_rfcs_decode_fact_body", 3), ("ds_rfcs_decode_fact_body_resolving", 3),
                     ("ds_rfcs_decode_announced_fact_body", 4),
                     ("ds_rfcs_decode_announced_fact_body_handles", 4))},
}

_LIBM = (
    "The C library's {fn}, the row's double arithmetic ([NDET.1.3]): its result is an "
    "operation's, judged by part 1 or part 2 of the double-backend check "
    "(scripts/release/helper_check.py's COVERED), and quiet whenever no operand is a "
    "signalling NaN (ldet_3_6_2__results_are_quiet).")
_BUILTIN = (
    "CORE-MATH's __builtin_{fn}, gcc's builtin form of the C library's {fn}: gcc emits "
    "the row's instruction for it, or a call to {fn}, which part 2 derives from the link "
    "and judges (scripts/release/helper_check.py's COVERED). Its result is an "
    "operation's, quiet whenever no operand is a signalling NaN "
    "(ldet_3_6_2__results_are_quiet).")
_PROTOBUF = (
    "protobuf-c's runtime, handed a generated message to {what}: it reads the "
    "message's bits to write bytes, or frees it, and writes no floating value back "
    "into the closure.")

# F's direct calls, by callee.
CALLEES: dict[str, Entry] = {
    "sqrt": Entry("Operation", 14, _LIBM.format(fn="sqrt"),
                  counts_on=(("arm", 15, 0), ("wasm32", 15, 0))),
    # gcc's GIMPLE has fabs as an operation (ABS_EXPR), clang's AST as a call.
    "fabs": Entry(
        "Operation", 11,
        "The C library's fabs on a row whose clang reads it as a call: its result is its "
        "operand's other 63 bits under a clear sign bit, VFP's vabs.f64 or wasm's f64.abs, "
        "so a signalling NaN only where its operand is one "
        "(ldet_3_6_2__results_are_quiet; OPEN_CODED).",
        on=("arm", "wasm32")),
    "floor": Entry("Operation", 4, _LIBM.format(fn="floor")),
    "ceil": Entry("Operation", 1, _LIBM.format(fn="ceil")),
    "trunc": Entry("Operation", 1, _LIBM.format(fn="trunc")),
    "rint": Entry("Operation", 1, _LIBM.format(fn="rint")),
    # libds's allocator hooks: weak definitions (ds_alloc.c) an integrator
    # overrides at link with a strong matched set ([IALC.5]), so out of the
    # closure. What a hook does with the storage it is handed is a fact about
    # the hook, so each holds for every call and keeps no count.
    "ds_free": Entry(
        "no operand", 0,
        "libds's deallocation hook, libds's or the integrator's ([IALC.5]): it is handed "
        "storage libds has finished with, and returns nothing. The storage is released, "
        "and libds reads nothing from it afterwards, so no bits it holds or the hook "
        "writes reach an operation.",
        stands_on=(("runtime/src/libds/ds_alloc.c",
                    "__attribute__((weak)) void  ds_free(void *p)                { free(p); }"),),
        any_call=True),
    "ds_realloc": Entry(
        "carried", 0,
        "libds's reallocation hook, libds's or the integrator's ([IALC.5]): it returns "
        "storage holding the old block's bytes, and a double libds reads from it is one it "
        "stored before the move. That the move changes no bit is the bound the header "
        "states, that the census does not show a copy moves bits unchanged; an "
        "integrator's hook is held to realloc's contract by [IALC.5].",
        stands_on=(("runtime/src/libds/ds_alloc.c",
                    "__attribute__((weak)) void *ds_realloc(void *p, size_t n)   "
                    "{ return realloc(p, n); }"),),
        any_call=True),
    "qsort": Entry(
        "carried", 2,
        "The C library's sort, handed a buffer of doubles each written from a stored "
        "sample (the C entries' scratch buffers) and one of libds's comparators: it "
        "permutes the elements' bits and computes on none of them."),
    "protobuf_c_message_get_packed_size": Entry(
        "no operand", 5, _PROTOBUF.format(what="size")),
    "protobuf_c_message_pack": Entry("no operand", 5, _PROTOBUF.format(what="pack")),
    "protobuf_c_message_pack_to_buffer": Entry(
        "no operand", 5, _PROTOBUF.format(what="pack")),
    "protobuf_c_message_free_unpacked": Entry(
        "no operand", 5, _PROTOBUF.format(what="free")),
    # CORE-MATH's builtins.
    "__builtin_sqrt": Entry("Operation", 6, _BUILTIN.format(fn="sqrt")),
    "__builtin_floor": Entry("Operation", 2, _BUILTIN.format(fn="floor")),
    "__builtin_round": Entry("Operation", 1, _BUILTIN.format(fn="round"),
                             counts_on=(("arm", 5, 0), ("wasm32", 5, 0), ("riscv64", 5, 0))),
    "__builtin_fmax": Entry("Operation", 1, _BUILTIN.format(fn="fmax")),
    "__builtin_fmin": Entry("Operation", 1, _BUILTIN.format(fn="fmin")),
    "__builtin_fabs": Entry(
        "Operation", 44,
        "CORE-MATH's fabs on a row whose clang reads it as a call: its operand's other 63 "
        "bits under a clear sign bit, VFP's vabs.f64 or wasm's f64.abs, so a signalling "
        "NaN only where its operand is one (ldet_3_6_2__results_are_quiet; OPEN_CODED).",
        on=("arm", "wasm32")),
    "__builtin_fma": Entry(
        "Operation", 141,
        "CORE-MATH's fma where the row has the instruction (__FP_FAST_FMA): gcc emits it, "
        "fmadd on aarch64 and fmadd.d on riscv64, the instruction part 1's f64_mulAdd "
        "judges. Where the row has "
        "none, core_math_fenv.h maps the builtin to libds's ds_libm_fma, a function in the "
        "closure, and there is no such call. Its result is an operation's, quiet whenever "
        "no operand is a signalling NaN (ldet_3_6_2__results_are_quiet; OPEN_CODED).",
        on=("aarch64", "riscv64")),
    "__builtin_copysign": Entry(
        "Operation", 50,
        "CORE-MATH's copysign: an operation on doubles the census reads, its result the "
        "first operand's other 63 bits with the second's sign, so a signalling NaN only "
        "where the first operand is one (ldet_3_6_2__results_are_quiet; OPEN_CODED).",
        counts_on=(("arm", 54, 0), ("wasm32", 54, 0), ("riscv64", 54, 0))),
    "__builtin_ia32_andpd": Entry(
        "Operation", 1,
        "_mm_and_pd's andpd, the one F site of its four calls, each on a vector "
        "_mm_set_sd made, whose lane 1 is zero. exp.c's as_todenormal ands with `sb`: lane "
        "0 keeps only the operand's 52 fraction bits, a subnormal or zero, never a NaN. "
        "cosh.c, sinh.c and tanh.c and `v0`, an fma's result, with `tt`, which clears the "
        "low 26 (27 in tanh) fraction bits and keeps the sign, the exponent and the top "
        "fraction bit, the quiet bit: a NaN keeps its quiet bit, so the result is a "
        "signalling NaN only where v0 is one. An and of a quiet NaN's bits can in general "
        "make a signalling one, so the argument is these four masks', and another call of "
        "_mm_and_pd re-opens it.",
        stands_on=tuple((f"vendor/core-math/src/binary64/{f}", text) for f, text in (
            ("exp/exp.c", "__m128i sb = {~(u64)0>>12, 0};"),
            ("exp/exp.c", "r = _mm_and_pd(r, (__m128d)sb);"),
            ("cosh/cosh.c", "__m128i tt = {~((1<<26)-1l),0};"),
            ("cosh/cosh.c", "v = _mm_and_pd(v,(__m128d)tt);"),
            ("sinh/sinh.c", "__m128i tt = {~((1<<26)-1l),0};"),
            ("sinh/sinh.c", "v = _mm_and_pd(v,(__m128d)tt);"),
            ("tanh/tanh.c", "__m128i tt = {~((1<<27)-1l), 0};"),
            ("tanh/tanh.c", "v = _mm_and_pd(v,(__m128d)tt);"))),
        callers=(("_mm_and_pd", 4),), on=("x86_64",)),
}

# A's third form, by callee and parameter: a function of the closure handed a
# pointer to storage holding a floating value at a parameter that is a
# pointer to void and not const. What the callee stores through the
# parameter is a fact about the callee, so each entry holds for any storage a
# caller hands it, stands on the callee's own lines, and keeps no count: a new
# call is covered by the entry it has, and a call at a parameter with none is
# a site with no entry.
WRITES_THROUGH: dict[tuple[str, int], Entry] = {
    ("ds_rete_pool_free", 1): Entry(
        "no operand", 0,
        "rete/pool.c's ds_rete_pool_free reads only the pointer's value, to find the object's "
        "index in the pool's block, and stores nothing through it: the object goes back on "
        "the pool's free stack, and ds_rete_pool_alloc hands its storage to a caller that "
        "writes the object it makes there (the census does not show storage read before "
        "anything wrote it).",
        stands_on=((f"{_LD}/rete/pool.c", "uint32_t idx = (uint32_t)(((uint8_t *)ptr - "
                                          "pool->base) / pool->obj_size);"),
                   (f"{_LD}/rete/pool.c", "pool->free_stack[pool->free_top++] = idx;")),
        any_call=True),
    ("ds_oa_list_add", 1): Entry(
        "no operand", 0,
        "oa.c's ds_oa_list_add stores the pointer `elem` itself, its value, in the list's "
        "inline slots or its heap array, both of `void *`, and never reads or writes through "
        "it.",
        stands_on=((f"{_LD}/oa.c", "l->inl[l->n++] = elem;"),
                   (f"{_LD}/oa.c", "l->heap[hi] = elem;")),
        any_call=True),
    ("ds_wm_fact_new", 2): Entry(
        "no operand", 0,
        "wm.c's ds_wm_fact_new tests the pointer `rete_fact` against NULL and stores it, its "
        "value, as the new wrapper's `rete_fact`, the `void *` that keys the working-memory "
        "table; it never reads or writes through it.",
        stands_on=((f"{_LD}/wm.c", "if (rete_fact == NULL) {"),
                   (f"{_LD}/wm.c", "f->rete_fact = rete_fact;")),
        any_call=True),
    ("wm_table_remove", 1): Entry(
        "no operand", 0,
        "wm.c's wm_table_remove takes the address of its parameter `rete_fact`, the "
        "working-memory table's key, and hands that address to ds_oa_get and ds_oa_del, "
        "which compare and erase the key's bytes; it never reads or writes through the "
        "pointer. ds_wm_fact_free and ds_wm_fact_detach hand it ds_fact.rete_fact's value.",
        stands_on=((f"{_LD}/wm.c", "ds_fact_t **vp = (ds_fact_t **)ds_oa_get(&wm->table, "
                                   "&rete_fact);"),
                   (f"{_LD}/wm.c", "ds_oa_del(&wm->table, &rete_fact);")),
        any_call=True),
    ("ds_rete_wm_for_each", 2): Entry(
        "carried", 1,
        "rete/wm_rete.c's ds_rete_wm_for_each hands `ctx` to its visitor and does nothing "
        "else with it, so what is stored through it is the visitors'. Its two callers in the "
        "closure, counted, pass libds's own: builtins.c's fx_visit, which converts its "
        "context to the struct fx_probe it is and stores its one floating member, "
        "best_asof, only as a double, a Float slot's `f` or an Int slot's value converted; "
        "and rete/adapters.c's retract_corr_visitor, whose context holds no floating value. "
        "A third caller, with a visitor this does not name, re-opens it, and so does a "
        "second site: the entry counts its one, so retract_corr_visitor's context gaining "
        "a floating member is seen.",
        stands_on=((f"{_LD}/rete/wm_rete.c",
                    "int rv = visitor(*(ds_rete_fact_t **)ds_oa_val_at(&engine->wm_map, i), "
                    "ctx);"),
                   (f"{_LD}/builtins.c", "struct fx_probe *p = (struct fx_probe *)ctx;"),
                   (f"{_LD}/builtins.c", "asof = a->f;"),
                   (f"{_LD}/builtins.c", "asof = (double)a->i;"),
                   (f"{_LD}/builtins.c", "p->found = true; p->best_asof = asof;")),
        callers=(("ds_rete_wm_for_each", 2),)),
}

# CALLEES's Operations the row's compiler expands to instructions on every row
# it compiles them for, never a call: so part 2, which judges calls, never
# sees them. A
# call to the library function would be in part 2's derived set, in neither
# its COVERED nor its DECLARED, and fail it by name.
OPEN_CODED: dict[str, str] = {
    "__builtin_copysign": "the sign bit's and, or and xor: the model's copy operation",
    "fabs": "the sign bit cleared: VFP's vabs.f64, wasm's f64.abs, on the rows whose clang "
            "reads it as a call",
    "__builtin_fabs": "the sign bit cleared: VFP's vabs.f64, wasm's f64.abs, on the rows "
                      "whose clang reads it as a call",
    "__builtin_fma": "the fused multiply-add instruction, on a row with one",
    "__builtin_ia32_andpd": "SSE2's andpd, through emmintrin.h's _mm_and_pd",
}


# ── the raw tree: layouts, globals and callees ──────────────────────────────

# D's bound, the other half: a floating field of proto/ whose message libds
# decodes with its own PBF reader, not a protobuf-c struct, is read as bytes,
# and its bits become a double at a site of another category, whose entry
# holds the argument. Keyed by (message, field); each stands on the lines
# that show the reader is libds's own.
WIRE_DECODED_BY_LIBDS: dict[tuple[str, str], Entry] = {
    ("TestSlotLiteral", "f_val"): Entry(
        "ArtefactLiteral", 1,
        "test_scenario.proto's TestSlotLiteral (an `initial:` item's slot literal) is "
        "walked by dsc/loader.c's own PBF reader (libds.build's `reader test_scenario` "
        "and the initial block's walk), which holds f_val as its eight bytes and makes "
        "the double from them where SITES's `initial:` entry ([LGRA.24.3]) maps it. No "
        "protobuf-c struct of the message is read.",
        stands_on=((_LOADER,
                    "uint64_t u64;     /* i_val, b_val, d_val as read; f_val's bits */"),
                   ("libds.build", "reader  test_scenario"))),
}


# A constant an `Operation` callee may reduce to: C's HUGE_VAL, +Inf where
# doubles are IEEE 754's, and no NaN.
CONSTANTS = frozenset({"HUGE_VAL"})


# ── the Mercury runtime's generated C ───────────────────────────────────────
#
# Its sites, judged in their own tables: a Mercury run binds them in the
# place of libds's (judged_by), by the names the judgment reads. The
# runtime's own Mercury makes no double from bits: ds.wire's float_from_bits
# computes the value from the fields and reads a NaN's bits as 0.0. So its
# sites are mmc's transfers of a float through a word, and its calls into
# Mercury's library and into mercury_foreign.o. The library is the installed
# compiler's, and its entries stand on its `.opt` files' lines, which carry
# the bodies `mmc` may inline.
_MINC = "/opt/mercury/lib/mercury/inc"
_MOPT = "/opt/mercury/lib/mercury/ints/hlc.gc"
_MBUILD = "mercury.build"
_MFT = "runtime/mercury/src/ds.float_text.m"
_CMB = "vendor/core-math/src/binary64"
# mercury.build's MercuryCxx row for the Float-text unit: its source, and
# fast_float renamed into `ds` as libds.build's row renames it.
_MFPARSE = (_MBUILD, "float_parse.o      runtime/src/libds/float_text/float_parse.cc"
                     '       "-Ivendor -Dfast_float=ds::fast_float"')
_CM_ROW = ("run   cc -O2 -std=gnu11 -ffp-contract=off -fPIC -Dcr_{c.stem}=ds_cm_{c.stem} "
           "-Dprintf=ds_cm_unreachable_report -Dexit=ds_cm_unreachable_exit -include "
           "runtime/src/libds/core_math_fenv.h -c -o {{outputs}} {c.name}")

MERCURY_SITES: dict[tuple[str, str, str], Entry] = {}
MERCURY_UNIONS: dict[str, Entry] = {}

# The Mercury the run's image installs: ds-base.Dockerfile builds it from this
# source release, checked against this digest, in this grade, and ds-deps and
# ds-test are built on ds-base. An entry whose argument is read from the
# installed library's code stands on these three lines, so a moved Mercury
# re-opens it.
_MERCURY_PIN = tuple(("runtime/docker/ds-base.Dockerfile", line) for line in (
    "ARG MERCURY_VERSION=22.01.8",
    "ARG MERCURY_SHA256=a097e8cc8eca0152ed9527c1caf73e5c9c83f6ada1d313a25b80fe79072fbad8",
    "ARG MERCURY_GRADE=hlc.gc"))

MERCURY_TRANSFERS: dict[str, Entry] = {
    "MR_Float_Word": Entry(
        "carried", 1,
        "mmc's float in a word, in grade hlc.gc on a 64-bit target, where MR_BOXED_FLOAT is "
        "not defined: MR_float_to_word stores the union's `f` and reads its `w` (no site), "
        "and MR_word_to_float stores `w` and reads `f`, one store and one read here for "
        "each. A word unboxed as a float is a term of Mercury type float, and every such "
        "term was made by MR_float_to_word from an MR_Float: Mercury admits no other "
        "constructor of the type, and no foreign procedure of the runtime writes a float "
        "term's word from an integer's bits (float_from_bits computes, and its NaN is 0.0). "
        "A float term the runtime unboxes was boxed by the runtime, or handed back by "
        "Mercury's library. A monomorphic library procedure the runtime calls hands back "
        "a bare float, an F site, and no term holding one. A polymorphic one makes no "
        "value of a type variable: it hands back values it was given, or results of "
        "closures the runtime supplies, which are the runtime's code or, where a closure "
        "is a library procedure, a call the code generator writes in the runtime's own "
        "wrapper, an F site. That is a reading of the pinned library's bodies, which make "
        "no value from type information and call no private_builtin unsafe cast. The run "
        "holds what the reading cannot: library_refusals fails it on a call into "
        "construct, deconstruct, univ or type_desc, on a private_builtin unsafe cast "
        "called and not inlined, on a Mercury callee no library module defines, and on a "
        "library procedure named outside a call. So the bits read are a Float the runtime "
        "stored, made by the runtime or by an F site. The argument is the macro's, so it "
        "is checked by its form at each place, a store of `w` and a read of `f` together, "
        "and not by how many places there are.",
        stands_on=((f"{_MINC}/mercury_float.h",
                    "(__extension__ ((union MR_Float_Word) (MR_Float) (f)).w)"),
                   (f"{_MINC}/mercury_float.h",
                    "(__extension__ ((union MR_Float_Word) (MR_Word) (w)).f)"),
                   *_MERCURY_PIN),
        stores=1),
}


def _cm_callee(fn: str) -> tuple[str, Entry]:
    return (f"ds_cm_{fn}", Entry(
        "Operation", 1,
        f"CORE-MATH's correctly rounded {fn}, compiled into mercury_foreign.o by "
        f"mercury.build's CORE-MATH glob, from the source libds's run reads and VENDORED "
        f"judges at its pin, under source.lock's flags and the same rename: a result that "
        f"is a signalling NaN only where an operand is one.",
        stands_on=((_MBUILD, _CM_ROW),), judged_in=f"{_CMB}/{fn}/{fn}.c"))


def _library(n: int, what: str, reduces_to: tuple[str, ...],
             on: tuple[tuple[str, str], ...] = ()) -> Entry:
    return Entry("Operation", n, what + " Its result is the row's double arithmetic on its "
                 "operands, so no signalling NaN where no operand is one "
                 "(ldet_3_6_2__results_are_quiet).", stands_on=on, reduces_to=reduces_to)


MERCURY_CALLEES: dict[str, Entry] = dict((
    *(_cm_callee(fn) for fn in ("acos", "asin", "atan", "atan2", "cos", "cosh", "exp", "log",
                                "log10", "log2", "sin", "sinh", "tan", "tanh")),
    ("ds_libm_fma", Entry(
        "Operation", 1,
        "libds's own fma ([IARC.7.14]), musl's, compiled into mercury_foreign.o by "
        "mercury.build's MercuryLibm rows from the source libds's run reads and VENDORED "
        "judges, with the same rename: a correctly rounded fused multiply-add.",
        stands_on=((_MBUILD, "run   cc -O2 -std=gnu11 -ffp-contract=off -fno-builtin -fPIC "
                             "-Dfma=ds_libm_fma -Dscalbn=ds_libm_scalbn "
                             "-Iruntime/src/libds/mcu_libm -c -o {{outputs}} "
                             "vendor/musl/src/math/{l.fn}.c"),),
        judged_in="vendor/musl/src/math/fma.c")),
    ("ds_pow", Entry(
        "Operation", 1,
        "libds's ds_pow ([IARC.7.16]), compiled into mercury_foreign.o by mercury.build's "
        "MercuryC row from core_math_pow.c, the source libds's run reads, whose sites "
        "SITES judges there.",
        stands_on=((_MBUILD, "core_math_pow.o           runtime/src/libds/core_math_pow.c"
                             "           -Iruntime/src/libds"),),
        judged_in=f"{_LD}/core_math_pow.c")),
    ("ds_parse_float_text", Entry(
        "TextParse", 2,
        "ds.float_text's DS numeric literal, read by libds's ds_parse_float_text, compiled "
        "into mercury_foreign.o by mercury.build's MercuryCxx row from float_parse.cc, the "
        "source libds's run reads: a value fast_float or the radix-2 reader makes, finite "
        "or an infinity, whose one bit site SITES judges there (fast_float's to_float).",
        stands_on=(_MFPARSE,),
        judged_in=f"{_LD}/float_text/float_parse.cc")),
    ("ds_parse_float_json", Entry(
        "JsonFloat", 2,
        "ds.float_text's JSON number, read by libds's ds_parse_float_json, the same unit's "
        "parse_json: fast_float under chars_format::json, finite or an infinity. mmc writes "
        "foreign_parse's body into each of its two callers, so the call is read in "
        "ds.float_text's parse_json and in its parse_text, which passes mode 1 and so never "
        "makes it. parse_json's one caller in the runtime, ds.json_text's number, refuses "
        "the infinity: a JsonFloat is finite. That caller is counted, so a second re-opens "
        "this.",
        stands_on=(_MFPARSE,
                   (_MFT, "int rc = (Mode == 0) ? ds_parse_float_json(Text, n, &v)"),
                   (_MFT, "foreign_parse(Text, 0, F)."),
                   (_MFT, "foreign_parse(Text, 1, F)."),
                   ("runtime/mercury/src/ds.json_text.m", "( if float.is_infinite(F0) then")),
        callers=(("ds__float_text__parse_json_2_p_0", 1),),
        judged_in=f"{_LD}/float_text/float_parse.cc")),
    ("mercury__float__f_slash_2_f_0", _library(
        21, "Mercury's float `/`: a zero divisor throws domain_error, and otherwise it is "
        "unchecked_quotient, C's `/`.", ("f64_div",),
        ((f"{_MOPT}/float.opt", "V_6 = float.unchecked_quotient(V_4, V_5)"),))),
    ("mercury__float__float_1_f_0", _library(
        23, "Mercury's float(int): C's conversion of an MR_Integer.", ("i64_to_f64",),
        ((f"{_MOPT}/float.opt", "FloatVal = IntVal;"),))),
    ("mercury__float__cast_from_int64_1_f_0", _library(
        2, "Mercury's float.cast_from_int64: C's conversion of an int64.", ("i64_to_f64",),
        ((f"{_MOPT}/float.opt", "FloatVal = Int64Val;"),))),
    ("mercury__float__infinity_0_f_0", _library(
        8, "Mercury's float.infinity: HUGE_VAL, +Inf.", ("HUGE_VAL",),
        ((f"{_MOPT}/float.opt", "F = HUGE_VAL;"),))),
    ("mercury__float__max_2_f_0", _library(
        1, "Mercury's float.max: the first operand where it is >= the second, else the "
        "second, so one of its operands.", ("f64_le",),
        ((f"{_MOPT}/float.opt", "float.(V_4 >= V_5)"),))),
    ("mercury__float__abs_1_f_0", _library(
        5, "Mercury's float.abs, read from the installed libmer_std.a's code: 0.0 - X "
        "where X <= 0.0, and X otherwise.", ("f64_le", "f64_sub"), _MERCURY_PIN)),
    ("mercury__float__pow_2_f_0", _library(
        5, "Mercury's float.pow(X, N) for an integer N, read from the installed "
        "libmer_std.a's code: products of X by repeated squaring, and 1.0 over that "
        "product where N < 0; X = 0.0 with N < 0 throws.", ("f64_mul", "f64_div"),
        _MERCURY_PIN)),
    ("mercury__integer__float_1_f_0", _library(
        1, "Mercury's integer.float: float_list's sum of each digit, made a float, times "
        "the base's powers.", ("i64_to_f64", "f64_mul", "f64_add"),
        ((f"{_MOPT}/integer.opt", "V_2 = integer.float_list(V_5, V_7, V_4),"),))),
    ("mercury__math__ceiling_1_f_0", _library(
        1, "Mercury's math.ceiling: ML_FLOAT_CEIL, C's ceil.", ("ceil",),
        ((f"{_MOPT}/math.opt", "Ceil = ML_FLOAT_CEIL(Num);"),))),
    ("mercury__math__floor_1_f_0", _library(
        7, "Mercury's math.floor: ML_FLOAT_FLOOR, C's floor.", ("floor",),
        ((f"{_MOPT}/math.opt", "Floor = ML_FLOAT_FLOOR(Num);"),))),
    ("mercury__math__truncate_1_f_0", _library(
        1, "Mercury's math.truncate: math.ceiling of an operand below 0.0, math.floor of "
        "any other.", ("f64_lt", "ceil", "floor"),
        ((f"{_MOPT}/math.opt", "V_2 = math.ceiling(V_3)"),))),
    ("mercury__math__unchecked_sqrt_1_f_0", _library(
        5, "Mercury's math.unchecked_sqrt: ML_SQRT, C's sqrt.", ("sqrt",),
        ((f"{_MOPT}/math.opt", "SquareRoot = ML_SQRT(X);"),))),
    ("mercury__math__sqrt_1_f_0", _library(
        4, "Mercury's math.sqrt, read from the installed libmer_std.a's code: an operand "
        "below 0.0 throws domain_error, and any other is unchecked_sqrt's.", ("f64_sqrt",),
        _MERCURY_PIN)),
))
MERCURY_TABLES: dict[str, dict] = {
    "SITES": MERCURY_SITES, "UNIONS": MERCURY_UNIONS, "TRANSFERS": MERCURY_TRANSFERS,
    "HOST_UNIONS": {}, "HOST_PARAMS": {}, "CALLEES": MERCURY_CALLEES,
    "WRITES_THROUGH": {}, "WIRE_DECODED_BY_LIBDS": {}, "VENDORED": {}}


_NODE = re.compile(r"^@(?P<id>\d+)\s+(?P<kind>\w+)\s*(?P<rest>.*)$")
_STRG = re.compile(r"strg:\s(?P<s>.*?)\s+lngt:\s*\d+")
_ATTR = re.compile(r"(?:^|\s)(?P<k>op \d+|\d+|[a-z]+)\s*:\s+(?P<v>\S+)")


@dataclass
class Node:
    kind: str
    attrs: dict[str, str]
    strg: str | None = None


def parse_raw(text: str, cxx: bool = False) -> list[tuple[str, dict[int, Node]]]:
    """`-fdump-tree-original-raw`: one block of nodes per function, each
    numbered within its block. A C++ block is named by the mangled name its
    header gives in parentheses, as the `-asmname` GIMPLE dump names it."""
    blocks: list[tuple[str, dict[int, Node]]] = []
    pending: dict[int, list[str]] | None = None
    last: list[str] | None = None
    for line in text.splitlines():
        if line.startswith(";; Function "):
            pending = {}
            blocks.append((function_line(line, cxx)[1], pending))  # type: ignore[arg-type]
            last = None
            continue
        if pending is None:
            continue
        m = _NODE.match(line)
        if m:
            last = [m["kind"], m["rest"]]
            pending[int(m["id"])] = last
        elif line.startswith(" ") and last is not None:
            last[1] += " " + line.strip()
    out = []
    for name, nodes in blocks:
        parsed: dict[int, Node] = {}
        for nid, (kind, rest) in nodes.items():  # type: ignore[misc]
            strg = None
            s = _STRG.search(rest)
            if s:
                strg = s["s"]
                rest = rest[:s.start()] + rest[s.end():]
            parsed[nid] = Node(kind, {m["k"]: m["v"] for m in _ATTR.finditer(rest)}, strg)
        out.append((name, parsed))
    return out


# A type: ("real", name), ("int",), ("void",), ("ptr", T), ("arr", T),
# ("vec", T), ("cplx", T), ("rec", key), ("fn", T), ("unknown", what). A
# pointer to a const-qualified type is ("ptr", T, "const"); canon drops the
# qualifier, so it never decides whether two types are one storage.
Ty = tuple


def ptr_to(t: Ty, const: bool = False) -> Ty:
    return ("ptr", t, "const") if const else ("ptr", t)


def points_to_const(t: Ty | None) -> bool:
    """A pointer whose pointee is const: nothing is stored through it."""
    return t is not None and t[0] == "ptr" and len(t) > 2 and t[2] == "const"


@dataclass
class Record:
    kind: str                              # "struct" or "union"
    key: str
    fields: list[tuple[str | None, Ty]] | None   # None: declared, not defined here


class Types:
    """One unit's aggregates and typedefs: the layouts from its debug
    information, and where each is declared from its raw tree."""

    def __init__(self) -> None:
        self.records: dict[str, Record] = {}
        # A key with several layouts (its Record's fields None) -> each of them.
        self.layouts: dict[str, list[list[tuple[str | None, Ty]]]] = {}
        self.alias: dict[str, str] = {}
        self.typedefs: dict[str, Ty] = {}
        self.decl: dict[str, str] = {}     # key -> a member's srcp, basename:line
        # The raw tree's anonymous records (`<anonymous union @N>`) -> their
        # members' names.
        self.members_of: dict[str, set[str]] = {}
        # File-scope and namespace-scope variables, and every variable with a
        # linkage name by it, as the debug information types them.
        self.variables: dict[str, Ty] = {}
        # A C++ function's result, and its parameters by name, by its linkage
        # (assembler) name, as the debug information types them.
        self.results: dict[str, Ty] = {}
        self.params: dict[str, dict[str, Ty]] = {}

    def record(self, name: str) -> Record | None:
        return self.records.get(self.alias.get(name, name))

    def declared(self, key: str) -> str | None:
        """Where a record is declared: its own member's srcp, or, for one
        that is the type of a member (`S.v`, `S.<anonymous 2>`), the
        container's, since C declares such a type inside its container."""
        start = key
        while key not in self.decl:
            outer, dot, _ = key.rpartition(".")
            if not dot or not outer:
                return self._declared_anonymous(start)
            key = outer
        return self.decl[key]

    def _declared_anonymous(self, key: str) -> str | None:
        """Where an anonymous record the debug information keys by its offset
        is declared: the raw tree keys it by its node, so by the raw tree's
        anonymous records of its kind with its member names, where those
        are all declared in one file."""
        m = re.match(r"<anonymous (struct|union) @dwarf[0-9a-f]+>$", key)
        r = self.records.get(key)
        if m is None or r is None or not r.fields:
            return None
        names = {n for n, _ in r.fields if n}
        srcps = sorted(self.decl[k] for k, ns in self.members_of.items()
                       if k.startswith(f"<anonymous {m[1]} @") and ns == names and k in self.decl)
        return srcps[0] if srcps and len({s.rpartition(":")[0] for s in srcps}) == 1 else None

    def by_body(self, kind: str, body: str) -> str | None:
        """A record GIMPLE spells by its body, `{ double f; uint64_t i; }`
        (a local variable's anonymous union): the record of its kind whose
        members are those names in that order, or the first of several with
        one layout (one unit's several local unions of the same members);
        None where none is, or several layouts are."""
        names = _body_names(body)
        if names is None:
            return None
        got = sorted(k for k, r in self.records.items()
                     if r.kind == kind and r.fields is not None
                     and [n for n, _ in r.fields] == names)
        if not got or any(self.records[k].fields != self.records[got[0]].fields for k in got):
            return None
        return got[0]


def _body_names(body: str) -> list[str | None] | None:
    """The member names of a record body as GIMPLE prints it, None for an
    unnamed member; None where the body does not read as members."""
    inner = body.strip()
    if not (inner.startswith("{") and inner.endswith("}")):
        return None
    parts, depth, cur = [], 0, ""
    for c in inner[1:-1]:
        depth += {"{": 1, "}": -1, "(": 1, ")": -1}.get(c, 0)
        if c == ";" and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += c
    if cur.strip():
        return None
    names: list[str | None] = []
    for p in parts:
        p = re.sub(r"\s*:\s*\d+$", "", re.sub(r"(?:\[[^\]]*\])+$", "", p)).strip()
        if p.endswith("}"):
            names.append(None)
            continue
        m = re.search(r"([A-Za-z_]\w*)$", p)
        if m is None or m.start() == 0:
            return None
        names.append(m[1])
    return names


def _ref(v: str | None) -> int | None:
    return int(v[1:]) if v and v.startswith("@") else None


def _decl_key(block: dict[int, Node], node: Node, cxx: bool) -> str | None:
    """A decl's name as the GIMPLE dump names it: under `-asmname`, a C++
    decl's mangled name (`mngl`) where it has one."""
    if cxx:
        m = block.get(_ref(node.attrs.get("mngl")) or -1)
        if m is not None and m.kind == "identifier_node" and m.strg:
            return m.strg
    return _name_of(block, node)[0]


def _name_of(block: dict[int, Node], node: Node) -> tuple[str | None, bool]:
    """A node's name, and whether it is a typedef's (a type_decl's)."""
    n = block.get(_ref(node.attrs.get("name")) or -1)
    if n is None:
        return None, False
    if n.kind == "identifier_node":
        return n.strg, False
    if n.kind == "type_decl":
        i = block.get(_ref(n.attrs.get("name")) or -1)
        return (i.strg if i else None), True
    return None, False


class RawUnit:
    """What a unit's raw tree says: per function the types of the globals,
    parameters and callees it names, its static data's initializers, its
    callees' prototypes, and where each struct or union a member it names
    belongs to is declared. The raw tree chains no struct's members, so the
    layouts are the debug information's (read_dwarf)."""

    def __init__(self, text: str, types: Types, cxx: bool = False,
                 printed: dict[str, str] | None = None) -> None:
        self.types = types
        self.cxx = cxx
        # A block the original dump names as printed takes the assembler
        # name the ssa dump gives that printed name alone. A function with no
        # assembler name yet is printed with its signature there,
        # `int {anonymous}::f(const char*) (null)`: its name is the last word
        # before the parameters.
        # Such a function's own declaration carries no `mngl`: it is found by
        # its unqualified name.
        self.plain_of: dict[str, str] = {}

        def asm_of(name: str) -> str:
            pretty = name
            got = (printed or {}).get(name)
            if got is None and "(" in name:
                pretty = name.split("(", 1)[0].rsplit(" ", 1)[-1]
                got = (printed or {}).get(pretty)
            if got is None:
                return name
            self.plain_of[got] = pretty.rsplit("::", 1)[-1]
            return got
        self.blocks = [(asm_of(name), block) for name, block in parse_raw(text, cxx)]
        self.names: dict[str, dict[str, Ty]] = {}          # function -> name -> type
        self.protos: dict[str, tuple[Ty, list[Ty]]] = {}   # callee -> (ret, params)
        # (function, srcp, variable, whether it is the function's own)
        self.nan_data: list[tuple[str, str, str, bool]] = []
        self.globals_read: dict[str, Ty] = {}              # file-scope variables named
        self.globals_init: set[str] = set()
        self.parm_srcp: dict[tuple[str, str], str] = {}    # (function, parameter) -> srcp
        # A C++ unit's function declarations by their plain name, each with
        # where it is declared and its result; and each function's own
        # declaration's place.
        self.fn_plain: dict[str, set[tuple[str, Ty]]] = {}
        self.own_srcp: dict[str, str] = {}
        self._fname = ""
        for fname, block in self.blocks:
            self._block(fname, block)

    def _block(self, fname: str, block: dict[int, Node]) -> None:
        memo: dict[int, Ty] = {}
        names: dict[str, Ty] = {}
        self.names[fname] = names
        # A block numbers its nodes from 1, so an anonymous record's node is
        # its own only with the block's function.
        self._fname = fname
        # An anonymous struct or union is named by the member whose type it is.
        self._context: dict[int, int] = {}
        for nid, node in block.items():
            if node.kind == "field_decl":
                t = _ref(node.attrs.get("type"))
                if t is not None and t in block and \
                        block[t].kind in ("record_type", "union_type") and \
                        _name_of(block, block[t])[0] is None:
                    self._context.setdefault(t, nid)
        # `typedef union { … } u_t;`: C names a variant of the record by the
        # typedef and leaves the record itself, which its members' scope is,
        # with no name. read_dwarf names such a record by the typedef.
        self._typedef_of: dict[int, str] = {}
        for node in block.values():
            if node.kind in ("record_type", "union_type"):
                main = _ref(node.attrs.get("unql"))
                n, is_typedef = _name_of(block, node)
                if n and is_typedef and main is not None and main in block and \
                        _name_of(block, block[main])[0] is None:
                    self._typedef_of.setdefault(main, n)
        for node in block.values():
            if node.kind == "type_decl":
                n, _ = _name_of(block, node)
                t = self._ty(block, _ref(node.attrs.get("type")), memo)
                if n and t[0] != "unknown":
                    self.types.typedefs.setdefault(n, t)
                    if t[0] == "rec":
                        self.types.alias.setdefault(n, t[1])
            elif node.kind == "field_decl":
                scope = _ref(node.attrs.get("scpe"))
                if scope is not None and scope in block:
                    rt = self._ty(block, scope, memo)
                    if rt[0] == "rec" and node.attrs.get("srcp"):
                        self.types.decl.setdefault(rt[1], node.attrs["srcp"])
                    if rt[0] == "rec" and rt[1].startswith("<anonymous "):
                        n, _ = _name_of(block, node)
                        if n:
                            self.types.members_of.setdefault(rt[1], set()).add(n)
        own = next((nid for nid, n in block.items() if n.kind == "function_decl"
                    and _decl_key(block, n, self.cxx) == fname), None)
        if own is None and fname in self.plain_of:
            cands = [nid for nid, n in block.items() if n.kind == "function_decl"
                     and n.attrs.get("mngl") is None
                     and _name_of(block, n)[0] == self.plain_of[fname]]
            own = cands[0] if len(cands) == 1 else None
        if own is not None and block[own].attrs.get("srcp"):
            self.own_srcp.setdefault(fname, block[own].attrs["srcp"])
        # `-asmname` prints a C++ decl with no assembler name yet by its plain
        # name: a plain name one decl of the block has names that decl too.
        plain: dict[str, set[str]] = {}
        for node in block.values():
            if node.kind in ("var_decl", "parm_decl", "function_decl"):
                n = _decl_key(block, node, self.cxx)
                if not n:
                    continue
                if self.cxx:
                    p = _name_of(block, node)[0]
                    if p and p != n:
                        plain.setdefault(p, set()).add(n)
                t = self._ty(block, _ref(node.attrs.get("type")), memo)
                if node.kind == "function_decl":
                    ft = block.get(_ref(node.attrs.get("type")) or -1)
                    params = self._params(block, ft, memo) if ft else []
                    ret = t[1] if t[0] == "fn" else ("unknown", n)
                    self.protos.setdefault(n, (ret, params))
                    names.setdefault(n, ("ptr", t))
                    p = _name_of(block, node)[0]
                    if self.cxx and p:
                        self.fn_plain.setdefault(p, set()).add(
                            (node.attrs.get("srcp", "?"), ret))
                    continue
                names[n] = t
                if node.kind == "parm_decl" and own is not None and \
                        _ref(node.attrs.get("scpe")) == own and node.attrs.get("srcp"):
                    self.parm_srcp.setdefault((fname, n), node.attrs["srcp"])
                if node.kind != "var_decl":
                    continue
                local = _ref(node.attrs.get("scpe")) == own and own is not None
                if not local:
                    self.globals_read.setdefault(n, t)
                init = _ref(node.attrs.get("init"))
                if init is not None:
                    if not local:
                        self.globals_init.add(n)
                    if self._holds_nan(block, init):
                        self.nan_data.append((fname if local else "<file scope>",
                                              node.attrs.get("srcp", "?"), n, local))
        for p, keys in plain.items():
            if len(keys) == 1 and p not in names and next(iter(keys)) in names:
                names[p] = names[next(iter(keys))]

    def _params(self, block, ft: Node, memo) -> list[Ty]:
        out, link = [], _ref(ft.attrs.get("prms"))
        while link is not None and link in block:
            tl = block[link]
            t = self._ty(block, _ref(tl.attrs.get("valu")), memo)
            if t == ("void",):
                break
            out.append(t)
            link = _ref(tl.attrs.get("chan"))
        return out

    @staticmethod
    def _holds_nan(block: dict[int, Node], start: int) -> bool:
        seen, todo = set(), [start]
        while todo:
            nid = todo.pop()
            if nid in seen or nid not in block:
                continue
            seen.add(nid)
            node = block[nid]
            if node.kind == "real_cst" and "NaN" in node.attrs.get("valu", ""):
                return True
            if node.kind.endswith(("_type", "_decl")) or node.kind == "identifier_node":
                continue
            todo.extend(r for r in map(_ref, node.attrs.values()) if r is not None)
        return False

    def _ty(self, block: dict[int, Node], nid: int | None, memo: dict[int, Ty],
            context: str = "") -> Ty:
        if nid is None or nid not in block:
            return ("unknown", "no type")
        if nid in memo:
            return memo[nid]
        node = block[nid]
        k = node.kind
        if k == "real_type":
            n, is_typedef = _name_of(block, node)
            main = _ref(node.attrs.get("unql"))
            # A typedef of a floating type (Mercury's `MR_Float`) is a variant
            # named by the typedef: the type is its main variant's.
            if is_typedef and main is not None and main in block and main != nid:
                t: Ty = self._ty(block, main, memo)
            else:
                t = ("real", n or f"real{node.attrs.get('prec', '')}")
        elif k in ("integer_type", "enumeral_type", "boolean_type", "bitint_type"):
            t = ("int",)
        elif k == "void_type":
            t = ("void",)
        elif k in ("pointer_type", "reference_type"):
            memo[nid] = ("ptr", ("unknown", "cycle"))
            # A qualified type is a variant node of its own, `qual: c` for const.
            ptd = _ref(node.attrs.get("ptd"))
            const = ptd in block and "c" in block[ptd].attrs.get("qual", "")
            t = ptr_to(self._ty(block, ptd, memo), const)
        elif k == "array_type":
            t = ("arr", self._ty(block, _ref(node.attrs.get("elts")), memo))
        elif k == "vector_type":
            t = ("vec", self._ty(block, _ref(node.attrs.get("elts")), memo))
        elif k == "complex_type":
            inner = _ref(node.attrs.get("elts")) or _ref(node.attrs.get("type"))
            t = ("cplx", self._ty(block, inner, memo) if inner else ("real", "complex"))
        elif k in ("function_type", "method_type"):
            t = ("fn", self._ty(block, _ref(node.attrs.get("retn")), memo))
        elif k in ("record_type", "union_type"):
            t = self._record(block, nid, node, memo, context)
        else:
            t = ("unknown", k)
        memo[nid] = t
        return t

    def _record(self, block, nid, node: Node, memo, context: str) -> Ty:
        """A struct or union, by its key: its tag, its typedef's name, or,
        for one with neither, its container's key and the member it is the
        type of, as read_dwarf names it."""
        unql = _ref(node.attrs.get("unql"))
        name, _ = _name_of(block, node)
        if unql is not None and unql in block:
            t = self._ty(block, unql, memo, context)
            if name and t[0] == "rec":
                self.types.alias.setdefault(name, t[1])
            return t
        if name is None and nid in self._typedef_of:
            name = self._typedef_of[nid]
        elif name is None and nid in self._context:
            member = block[self._context[nid]]
            outer = self._ty(block, _ref(member.attrs.get("scpe")), memo)
            mname, _ = _name_of(block, member)
            if outer[0] == "rec":
                name = f"{outer[1]}.{mname or '<anonymous>'}"
        kind = "union" if node.kind == "union_type" else "struct"
        return ("rec", name or f"<anonymous {kind} @{nid} in {self._fname}>")


# ── the debug information: every struct and union's whole layout ────────────

_RECORD_TAGS = ("DW_TAG_structure_type", "DW_TAG_class_type", "DW_TAG_union_type")
_DIE = re.compile(r"^\s*<(?P<depth>\d+)><(?P<off>[0-9a-f]+)>: Abbrev Number: \d+"
                  r"(?: \((?P<tag>DW_TAG_\w+)\))?")
_DW_AT = re.compile(r"^\s*<[0-9a-f]+>\s+(?P<at>DW_AT_\w+)\s*:\s*(?P<v>.*)$")


def _dw_name(v: str) -> str:
    """A name as readelf prints it: bare, or after an `(indirect string,
    offset: 0x…): ` or `(strx1) ` prefix."""
    v = v.strip()
    if v.startswith("("):
        close = v.find("): ")
        if close >= 0:
            return v[close + 3:].strip()
        close = v.find(") ")
        return v[close + 2:].strip() if close >= 0 else v
    return v


def read_dwarf(text: str, types: Types) -> None:
    """`readelf --debug-dump=info` of the unit's object: every struct and
    union with all its members, and every typedef. The raw tree names only
    the members a function uses."""
    dies: dict[int, tuple[str, dict[str, str]]] = {}
    parent: dict[int, int] = {}
    children: dict[int, list[int]] = {}
    stack: list[int] = []
    cur: dict[str, str] | None = None
    for line in text.splitlines():
        m = _DIE.match(line)
        if m:
            depth, off = int(m["depth"]), int(m["off"], 16)
            del stack[depth:]
            if m["tag"] is None:
                cur = None
                continue
            cur = {}
            dies[off] = (m["tag"], cur)
            if stack:
                parent[off] = stack[-1]
                children.setdefault(stack[-1], []).append(off)
            stack.append(off)
            continue
        a = _DW_AT.match(line)
        if a and cur is not None:
            cur[a["at"]] = a["v"].strip()

    def ref(v: str | None) -> int | None:
        m = re.search(r"<0x([0-9a-f]+)>", v or "")
        return int(m[1], 16) if m else None

    # An anonymous member is `<anonymous>`, or `<anonymous N>`, N counting
    # from 1 in declaration order, where its container has several.
    anonymous: dict[int, list[int]] = {}
    for off, (tag, attrs) in dies.items():
        if tag == "DW_TAG_member" and off in parent and "DW_AT_name" not in attrs:
            anonymous.setdefault(parent[off], []).append(off)

    def member_name(off: int, attrs: dict[str, str]) -> str:
        if "DW_AT_name" in attrs:
            return _dw_name(attrs["DW_AT_name"])
        peers = anonymous[parent[off]]
        return "<anonymous>" if len(peers) == 1 else f"<anonymous {peers.index(off) + 1}>"

    member_of: dict[int, tuple[int, str]] = {}
    for off, (tag, attrs) in dies.items():
        if tag == "DW_TAG_member" and off in parent:
            t = ref(attrs.get("DW_AT_type"))
            if t in dies and dies[t][0] in _RECORD_TAGS and "DW_AT_name" not in dies[t][1]:
                member_of.setdefault(t, (parent[off], member_name(off, attrs)))
    named_by_typedef: dict[int, str] = {}
    for off, (tag, attrs) in dies.items():
        if tag == "DW_TAG_typedef" and "DW_AT_name" in attrs:
            t = ref(attrs.get("DW_AT_type"))
            if t in dies and "DW_AT_name" not in dies[t][1]:
                named_by_typedef.setdefault(t, _dw_name(attrs["DW_AT_name"]))

    keys: dict[int, str] = {}

    def key(off: int) -> str:
        if off in keys:
            return keys[off]
        tag, attrs = dies[off]
        if "DW_AT_name" in attrs:
            k = _dw_name(attrs["DW_AT_name"])
        elif off in named_by_typedef:
            k = named_by_typedef[off]
        elif off in member_of:
            outer, mname = member_of[off]
            k = f"{key(outer)}.{mname}"
        else:
            k = f"<anonymous {'union' if tag == 'DW_TAG_union_type' else 'struct'} @dwarf{off:x}>"
        keys[off] = k
        return k

    memo: dict[int, Ty] = {}

    def const_at(off: int | None) -> bool:
        """Whether a DIE names a const type, through the qualifiers and
        typedefs over it."""
        for _ in range(8):
            if off not in dies:
                return False
            tag, attrs = dies[off]
            if tag == "DW_TAG_const_type":
                return True
            if tag not in ("DW_TAG_volatile_type", "DW_TAG_restrict_type",
                           "DW_TAG_atomic_type", "DW_TAG_typedef"):
                return False
            off = ref(attrs.get("DW_AT_type"))
        return False

    def ty(off: int | None) -> Ty:
        if off is None:
            return ("void",)
        if off not in dies:
            return ("unknown", f"DIE {off:x}")
        if off in memo:
            return memo[off]
        tag, attrs = dies[off]
        memo[off] = ("unknown", "cycle")
        inner = ref(attrs.get("DW_AT_type"))
        if tag == "DW_TAG_base_type":
            enc = attrs.get("DW_AT_encoding", "")
            name = _dw_name(attrs.get("DW_AT_name", ""))
            if "complex" in enc:
                t: Ty = ("cplx", ("real", name))
            elif "float" in enc:
                t = ("real", name)
            else:
                t = ("int",)
        elif tag in ("DW_TAG_pointer_type", "DW_TAG_reference_type",
                     "DW_TAG_rvalue_reference_type"):
            memo[off] = ("ptr", ("unknown", "cycle"))
            t = ptr_to(ty(inner), const_at(inner))
        elif tag in ("DW_TAG_const_type", "DW_TAG_volatile_type", "DW_TAG_restrict_type",
                     "DW_TAG_atomic_type", "DW_TAG_typedef"):
            t = ty(inner)
        elif tag == "DW_TAG_array_type":
            t = ("arr", ty(inner))
        elif tag == "DW_TAG_enumeration_type":
            t = ("int",)
        elif tag == "DW_TAG_subroutine_type":
            t = ("fn", ty(inner))
        elif tag in _RECORD_TAGS:
            t = ("rec", key(off))
        else:
            t = ("unknown", tag)
        memo[off] = t
        return t

    def linkage(off: int, hops: int = 0) -> str | None:
        """A subprogram's linkage name: its own, or its declaration's
        (`DW_AT_specification`) or abstract instance's (`DW_AT_abstract_origin`)."""
        tag, attrs = dies[off]
        if "DW_AT_linkage_name" in attrs:
            return _dw_name(attrs["DW_AT_linkage_name"])
        for at in ("DW_AT_specification", "DW_AT_abstract_origin"):
            r = ref(attrs.get(at))
            if r in dies and hops < 8:
                got = linkage(r, hops + 1)
                if got:
                    return got
        return None

    def own_or_origin(off: int, at: str, hops: int = 0) -> str | None:
        attrs = dies[off][1]
        if at in attrs:
            return attrs[at]
        r = ref(attrs.get("DW_AT_abstract_origin"))
        return own_or_origin(r, at, hops + 1) if r in dies and hops < 8 else None

    # A variable by its name and by its linkage name, each with every type
    # it is given; a name given two is typed by neither.
    variables: dict[str, set[Ty]] = {}
    several: set[str] = set()
    for off, (tag, attrs) in dies.items():
        if tag in _RECORD_TAGS:
            k = key(off)
            kind = "union" if tag == "DW_TAG_union_type" else "struct"
            if "DW_AT_declaration" in attrs:
                types.records.setdefault(k, Record(kind, k, None))
                continue
            # A C++ base class is a member with no name, as g++'s GIMPLE
            # names it (`this->D.1234`): a class holds what its bases hold.
            fields: list[tuple[str | None, Ty]] = []
            for c in children.get(off, []):
                ctag, cattrs = dies[c]
                if ctag == "DW_TAG_member":
                    fields.append((_dw_name(cattrs["DW_AT_name"]) if "DW_AT_name" in cattrs
                                   else None, ty(ref(cattrs.get("DW_AT_type")))))
                elif ctag == "DW_TAG_inheritance":
                    fields.append((None, ty(ref(cattrs.get("DW_AT_type")))))
            # C++ names a class by its bare name in every namespace: two
            # layouts under one name are neither's, and the census cannot
            # tell which a use names.
            old = types.records.get(k)
            if k in several:
                if fields not in types.layouts[k]:
                    types.layouts[k].append(fields)
                continue
            if old is not None and old.fields is not None and old.fields != fields:
                several.add(k)
                types.layouts[k] = [old.fields, fields]
                types.records[k] = Record(kind, k, None)
            elif old is None or old.fields is None:
                types.records[k] = Record(kind, k, fields)
        elif tag == "DW_TAG_typedef" and "DW_AT_name" in attrs:
            n = _dw_name(attrs["DW_AT_name"])
            t = ty(ref(attrs.get("DW_AT_type")))
            if t[0] != "unknown":
                types.typedefs[n] = t
                if t[0] == "rec":
                    types.alias[n] = t[1]
        elif tag == "DW_TAG_variable" and "DW_AT_type" not in attrs and \
                ref(attrs.get("DW_AT_specification")) in dies:
            # A definition that refers to its declaration carries no type: a
            # class's static member under DWARF 4, whose declaration is a
            # DW_TAG_member. By its linkage name, its own or its declaration's.
            spec = dies[ref(attrs["DW_AT_specification"])][1]
            name = attrs.get("DW_AT_linkage_name") or spec.get("DW_AT_linkage_name")
            if name and "DW_AT_type" in spec:
                variables.setdefault(_dw_name(name), set()).add(
                    ty(ref(spec.get("DW_AT_type"))))
        elif tag == "DW_TAG_variable" and "DW_AT_type" in attrs:
            # A file-scope or namespace-scope variable by its name, and any,
            # a class's static member included, by its linkage name.
            t = ty(ref(attrs.get("DW_AT_type")))
            if "DW_AT_linkage_name" in attrs:
                variables.setdefault(_dw_name(attrs["DW_AT_linkage_name"]), set()).add(t)
            if "DW_AT_name" in attrs and dies.get(parent.get(off, -1), ("",))[0] in \
                    ("DW_TAG_compile_unit", "DW_TAG_namespace"):
                variables.setdefault(_dw_name(attrs["DW_AT_name"]), set()).add(t)
        elif tag == "DW_TAG_subprogram":
            if "DW_AT_linkage_name" in attrs:
                types.results.setdefault(_dw_name(attrs["DW_AT_linkage_name"]),
                                         ty(ref(attrs.get("DW_AT_type"))))
            # A function's parameters by name, where its definition or
            # abstract instance names them.
            ln = linkage(off)
            for c in children.get(off, []):
                if ln is None or dies[c][0] != "DW_TAG_formal_parameter":
                    continue
                pn, pt = own_or_origin(c, "DW_AT_name"), own_or_origin(c, "DW_AT_type")
                if pn and pt:
                    types.params.setdefault(ln, {}).setdefault(_dw_name(pn), ty(ref(pt)))
    for n, ts in variables.items():
        types.variables[n] = next(iter(ts)) if len(ts) == 1 else ("unknown", "several types")
    # A C++ class template's instance is named with its arguments
    # (`stackvec<62>`), where g++'s GIMPLE names its type `struct stackvec`:
    # the bare name is the instance's where the unit has one instance of it.
    # A member's record (`basic_string<char>.<anonymous>`) is no instance.
    instances: dict[str, set[str]] = {}
    for k in types.records:
        base = _template_base(k)
        if base is not None:
            instances.setdefault(base, set()).add(k)
    for base, ks in instances.items():
        if len(ks) == 1 and base not in types.records and base not in types.alias:
            types.alias[base] = next(iter(ks))


def _template_base(k: str) -> str | None:
    """A class template instance's bare name: `stackvec` for `stackvec<62>`,
    whose first `<` closes at its end; None for any other key."""
    m = re.match(r"[A-Za-z_]\w*", k)
    if m is None or not k.startswith("<", m.end()):
        return None
    depth = 0
    for i in range(m.end(), len(k)):
        depth += {"<": 1, ">": -1}.get(k[i], 0)
        if depth == 0:
            return m[0] if i == len(k) - 1 else None
    return None


# ── types, by name, as GIMPLE prints them ────────────────────────────────────

_QUALS = frozenset({"const", "volatile", "restrict", "__restrict", "__restrict__",
                    "_Atomic", "static", "register", "extern", "__thread"})
REAL_NAMES = frozenset({
    "double", "float", "long double", "_Float16", "_Float32", "_Float64", "_Float128",
    "_Float32x", "_Float64x", "_Float128x", "__float128", "__ibm128", "__bf16"})
INT_NAMES = fc.UNSIGNED | fc.SIGNED | frozenset({
    "_Bool", "bool", "long long unsigned int", "short unsigned int", "unsigned char",
    "signed char", "long unsigned int", "unsigned int", "sizetype", "bitsizetype",
    "ssizetype", "char8_t", "wint_t", "off_t", "time_t", "clockid_t", "__int128 unsigned"})
# The words C spells its integer types with, in any order GIMPLE prints them.
_INT_WORDS = frozenset({"unsigned", "signed", "long", "short", "int", "char", "__int128"})


def ty_of_text(text: str, types: Types) -> Ty:
    """A type as GIMPLE prints it: `const struct S *`, `double (*<T1>) (int)`,
    `vector(2) double`, `char * {ref-all}`."""
    # A C++ reference (`T &`, `T &&`) is passed and stored as a pointer to T.
    s = text.replace("{ref-all}", " ").replace("&&", "*").replace("&", "*").strip()
    # An anonymous record spelled by its body, `union { double f; uint64_t i; } *`:
    # the record whose members its body names, else its body as its name.
    body = re.match(r"^((?:(?:const|volatile)\s+)*)(struct|union)\s*(\{.*\})([\s*]*)$", s, re.S)
    if body:
        rt: Ty = ("rec", types.by_body(body[2], body[3]) or body[3])
        for n in range(body[4].count("*")):
            rt = ptr_to(rt, n == 0 and "const" in body[1].split())
        return rt
    if "(*" in s:
        return ("ptr", ("fn", ty_of_text(s.split("(*", 1)[0], types)))
    # A pointer to an array prints its bounds on the element: `char[32] *`.
    dims = len(re.findall(r"\[[^\]]*\]", s))
    s = re.sub(r"\[[^\]]*\]", " ", s)
    words = s.replace("*", " * ").split()
    depth = words.count("*")
    # Each pointer level's pointee is const where `const` is written between
    # the level's `*` and the one before it: `const char *const *`.
    consts, start = [], 0
    for i, w in enumerate(words):
        if w == "*":
            consts.append("const" in words[start:i])
            start = i + 1
    base = " ".join(w for w in words if w != "*" and w not in _QUALS)
    if base.startswith(("struct ", "union ")):
        key = base.split(None, 1)[1]
        t: Ty = ("rec", types.alias.get(key, key))
    elif base.startswith("enum "):
        t = ("int",)
    elif base.startswith("vector("):
        m = re.match(r"vector\(\d+\)\s+(.*)$", base)
        t = ("vec", ty_of_text(m[1], types)) if m else ("unknown", base)
    elif base.startswith(("complex ", "_Complex ", "__complex__ ")):
        t = ("cplx", ty_of_text(base.split(None, 1)[1], types))
    elif base in REAL_NAMES:
        t = ("real", base)
    elif base == "void":
        t = ("void",)
    elif base in INT_NAMES or re.fullmatch(r"<unnamed-(?:un)?signed:\d+>", base):
        t = ("int",)
    elif base in types.typedefs:
        t = types.typedefs[base]
    elif base and set(base.split()) <= _INT_WORDS:
        t = ("int",)
    else:
        t = ("unknown", base)
    for _ in range(dims):
        t = ("arr", t)
    for const in consts:
        t = ptr_to(t, const)
    return t


def holds_float(t: Ty | None, types: Types, seen: frozenset = frozenset()) -> bool | None:
    """Whether a value of type `t` is or holds a floating value: None where
    the census cannot tell."""
    if t is None:
        return None
    k = t[0]
    if k == "real":
        return True
    if k in ("int", "void", "ptr", "fn"):
        return False
    if k in ("arr", "vec", "cplx"):
        return holds_float(t[1], types, seen)
    if k == "rec":
        if t[1] in seen:
            return False
        r = types.record(t[1])
        if r is None or r.fields is None:
            return None
        got = [holds_float(ft, types, seen | {t[1]}) for _, ft in r.fields]
        return True if any(g is True for g in got) else (None if None in got else False)
    return None


def is_floating(t: Ty | None) -> bool:
    """A floating scalar, vector or complex value, or an array of them: what
    C's reinterpreting access reads. An aggregate that holds one is not
    (a `void *` taken to address storage written as that aggregate is
    outside the census)."""
    if t is None:
        return False
    if t[0] == "real":
        return True
    if t[0] in ("vec", "cplx", "arr"):
        return is_floating(t[1])
    return False


def canon(t: Ty | None, types: Types) -> Ty | None:
    """`t` with names resolved, every integer type one, for asking whether
    two types are the same storage."""
    if t is None or t[0] == "unknown":
        return None
    if t[0] == "int":
        return ("int",)
    if t[0] == "rec":
        return ("rec", types.alias.get(t[1], t[1]))
    if t[0] == "ptr" and t[1][0] == "arr":
        return canon(("ptr", t[1][1]), types)       # an array's address is its first element's
    if t[0] in ("ptr", "arr", "vec", "cplx", "fn"):
        inner = canon(t[1], types)
        return None if inner is None else (t[0], inner)
    return t


def pointee(t: Ty | None) -> Ty | None:
    return t[1] if t is not None and t[0] in ("ptr", "arr") else None


def show(t: Ty | None) -> str:
    if t is None:
        return "?"
    k = t[0]
    if k == "real":
        return t[1]
    if k == "rec":
        return t[1]
    if k in ("ptr", "arr"):
        return show(t[1]) + (" *" if k == "ptr" else "[]")
    if k in ("vec", "cplx", "fn"):
        return f"{k}({show(t[1])})"
    if k == "unknown":
        return f"?{t[1]}"
    return k


# ── GIMPLE: statements and the operands in them ─────────────────────────────

_LOC = re.compile(r"\[(?P<file>[^\]\s]+?):(?P<line>\d+):(?P<col>\d+)(?: discrim \d+)?\]\s?")
# A name: a variable, a temporary (`D.4113`, `iftmp.0`, `ip.2_2`), a parameter's
# default definition (`bits_1(D)`), an internal function (`.ADD_OVERFLOW`), or
# a constant-pool object (`.LC1`).
_NAME = re.compile(r"<retval>|\.LC\d+|\.[A-Z][A-Z_]*|"
                   # g++'s names for a constructor's, destructor's and conversion
                   # operator's clones, and an operator, as `-asmname` prints
                   # one it gives no assembler name.
                   r"__(?:ct|dt|conv)_\w*|operator (?:new|delete)(?: ?\[\])?|"
                   r"operator(?:\(\)|\[\]|[^\w\s(]+)|"
                   # A function parameter pack's element is `args#0`.
                   r"[A-Za-z_$][\w$]*(?:#\d+)?(?:\.\d+(?:_\d+)?)*(?:\(D\))?")
_FIELD = re.compile(r"D\.\d+|<anonymous>|[A-Za-z_$][\w$]*")
# An automatic variable gcc initializes by copying a constant-pool object whole.
_POOLED = re.compile(r"^(?:\[[^\]]*\]\s*)*(?P<v>[A-Za-z_$][\w$]*) = \*\.LC\d+;$")
# A number: GIMPLE prints an integer constant wider than 64 bits in hex.
_NUM = re.compile(r"0x[0-9a-fA-F]+|\d+(?:\.\d+)?(?:e[+-]?\d+)?[A-Za-z]*")
_BINOPS = ("r<<", "r>>", "w<<", "w*", "w+", "w-", "/[fl]", "/[cl]", "/[rd]", "/[ex]",
           "%[fl]", "%[cl]", "%[rd]", "<<", ">>", "<=", ">=", "==", "!=", "&&", "||",
           "+", "-", "*", "/", "%", "<", ">", "&", "|", "^", "<>", "unord", "ord",
           "u<", "u<=", "u>", "u>=", "u==", "u!=", "max", "min")


@dataclass
class Loc:
    file: str
    line: int
    col: int


@dataclass
class Ex:
    kind: str                  # name num nan str ctor addr deref field index mem vce cast call un bin cond xexpr
    a: Any = None              # the name, the text, the operator, the type's text
    kids: list = field(default_factory=list)
    loc: Loc | None = None


class ParseError(Exception):
    pass


class _P:
    def __init__(self, s: str) -> None:
        self.s, self.i = s, 0

    def ws(self) -> None:
        while self.i < len(self.s) and self.s[self.i] == " ":
            self.i += 1

    def at(self, lit: str) -> bool:
        return self.s.startswith(lit, self.i)

    def eat(self, lit: str) -> None:
        self.ws()
        if not self.at(lit):
            raise ParseError(f"expected {lit!r} at {self.s[self.i:self.i + 30]!r}")
        self.i += len(lit)

    def locs(self) -> list[Loc]:
        out = []
        while True:
            self.ws()
            m = _LOC.match(self.s, self.i)
            if not m:
                return out
            out.append(Loc(m["file"], int(m["line"]), int(m["col"])))
            self.i = m.end()

    def balanced(self, opener: str, closer: str) -> str:
        self.eat(opener)
        depth, start = 1, self.i
        while self.i < len(self.s):
            c = self.s[self.i]
            if c == opener:
                depth += 1
            elif c == closer:
                depth -= 1
                if depth == 0:
                    self.i += 1
                    return self.s[start:self.i - 1]
            self.i += 1
        raise ParseError(f"unbalanced {opener}{closer}")

    def expr(self) -> Ex:
        e = self.unary()
        op = self.binop()
        if op is not None:
            e = Ex("bin", op, [e, self.unary()])
        if self.at(" ? "):
            self.i += 3
            t = self.unary()
            if not self.at(" : "):
                raise ParseError(f"no ' : ' at {self.s[self.i:self.i + 30]!r}")
            self.i += 3
            e = Ex("cond", None, [e, t, self.unary()])
        return e

    def binop(self) -> str | None:
        if not self.at(" "):
            return None
        for op in _BINOPS:
            if self.s.startswith(f" {op} ", self.i):
                self.i += len(op) + 2
                return op
        return None

    def unary(self) -> Ex:
        locs = self.locs()
        self.ws()
        s, i = self.s, self.i
        if i >= len(s):
            raise ParseError("an operand is missing")
        c = s[i]
        if c == "&":
            self.i += 1
            e = Ex("addr", None, [self.unary()])
        elif c == "*":
            self.i += 1
            e = Ex("deref", None, [self.unary()])
        elif c == "-" and (s.startswith(("-Nan", "-Inf"), i) or s[i + 1:i + 2].isdigit()):
            self.i += 1
            e = self.primary()
            if e.kind in ("num", "nan"):
                e.a = f"-{e.a}"
        elif c in "-~!":
            self.i += 1
            e = Ex("un", c, [self.unary()])
        elif c == "(" and s.startswith(("(*", "(&"), i):
            e = self.postfix(_whole(self.balanced("(", ")")))
        elif c == "(":
            t = self.balanced("(", ")")
            # A parenthesized expression a member access follows
            # (`((const struct ._anon_14 *) __closure)->__exponent`, a
            # lambda's capture) is that expression; otherwise `(T) e`, a cast,
            # whose operand may begin with its location, `[file:line:col]`.
            if self.at("->") or (self.at(".") and not self.at("..")):
                e = self.postfix(_whole(t))
            else:
                e = Ex("cast", t, [self.unary()])
        else:
            e = self.postfix(self.primary())
        chain, k = e, 0
        while chain is not None and k < len(locs):
            chain.loc = locs[k]
            k += 1
            chain = chain.kids[0] if chain.kind in ("field", "index") else None
        if e.loc is None and locs:
            e.loc = locs[0]
        return e

    def postfix(self, e: Ex) -> Ex:
        while True:
            if self.at("->") or (self.at(".") and not self.at("..")):
                arrow = self.at("->")
                self.i += 2 if arrow else 1
                m = _FIELD.match(self.s, self.i)
                if not m:
                    raise ParseError(f"no member at {self.s[self.i:self.i + 20]!r}")
                self.i = m.end()
                e = Ex("field", (m[0], arrow), [e])
            elif self.at("["):
                self.i += 1
                idx = self.expr()
                self.eat("]")
                e = Ex("index", None, [e, idx])
                if self.at("{lb:"):
                    self.balanced("{", "}")
            else:
                return e

    def primary(self) -> Ex:
        s, i = self.s, self.i
        if s.startswith(("MEM[", "MEM <", "MEM<"), i):
            self.i += 3
            self.ws()
            acc = self.balanced("<", ">") if self.at("<") else None
            self.ws()
            self.eat("[")
            self.ws()
            ptr = self.balanced("(", ")")
            base = self.unary()
            self.ws()
            if self.at("+ "):
                self.i += 2
                self.ws()
                m = _NUM.match(s, self.i)
                if not m:
                    raise ParseError("a MEM offset is not a number")
                self.i = m.end()
            self.eat("]")
            return Ex("mem", (acc, ptr), [base])
        if s.startswith('"', i):
            j = i + 1
            while j < len(s) and s[j] != '"':
                j += 2 if s[j] == "\\" else 1
            self.i = j + 1
            return Ex("str", s[i:j + 1])
        if s.startswith("{", i):
            return Ex("ctor", self.balanced("{", "}"))
        if s[i].isdigit():
            num = _NUM.match(s, i)
            assert num is not None
            self.i = num.end()
            return Ex("num", num[0])
        m = _NAME.match(s, i)
        if not m:
            raise ParseError(f"no operand at {s[i:i + 30]!r}")
        word = m[0]
        self.i = m.end()
        if word in ("Nan", "Inf"):
            return Ex("nan" if word == "Nan" else "num", word)
        if word == "VIEW_CONVERT_EXPR":
            t = self.balanced("<", ">")
            self.ws()
            self.eat("(")
            inner = self.expr()
            self.eat(")")
            return Ex("vce", t, [inner])
        if (word.endswith("_EXPR") or word == "BIT_FIELD_REF") and \
                (self.at(" <") or self.at("<")):
            self.ws()
            self.eat("<")
            args = [self.expr()]
            while self.at(", "):
                self.i += 2
                args.append(self.expr())
            self.eat(">")
            return Ex("xexpr", word, args)
        # g++ prints a clone's name with two spaces before its arguments.
        if self.at(" (") or (word.startswith("__") and self.at("  (")):
            self.ws()
            self.eat("(")
            args: list[Ex] = []
            self.ws()
            if not self.at(")"):
                args.append(self.expr())
                while self.at(", "):
                    self.i += 2
                    args.append(self.expr())
            self.eat(")")
            return Ex("call", word, args)
        return Ex("name", word)


def _top_level(s: str, sep: str) -> int:
    depth, i = 0, 0
    while i < len(s):
        c = s[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == '"':
            i += 1
            while i < len(s) and s[i] != '"':
                i += 2 if s[i] == "\\" else 1
        elif depth == 0 and s.startswith(sep, i):
            return i
        i += 1
    return -1


@dataclass
class Stmt:
    kind: str                  # assign call cond switch return asm
    loc: Loc | None
    text: str
    lhs: Ex | None = None
    rhs: Ex | None = None


_SKIP = re.compile(r"^(?:\{|\}|try|finally|catch|else|<<<.*>>>|//.*|<[^>]+>:|[A-Za-z_]\w*:|"
                   r"goto <[^>]+>;|goto [A-Za-z_]\w*;|return;|# DEBUG.*|catch \(.*\)|"
                   r"eh_filter.*|eh_else.*|resx.*|.*\{CLOBBER(?:\(\w+\))?\};)$")
# What GIMPLE notes after a call statement: no operand.
_CALL_NOTE = re.compile(r";\s*\[(?:return slot optimization|tail call|must tail call)\]$")


def parse_stmt(raw: str) -> Stmt | None:
    """One GIMPLE statement line; None for one that holds no operand. The
    first location is the statement's; any after it are its operands'."""
    s = raw.strip()
    m = _LOC.match(s)
    loc = Loc(m["file"], int(m["line"]), int(m["col"])) if m else None
    body = _CALL_NOTE.sub(";", s[m.end():].strip() if m else s)
    if not body or _SKIP.match(body):
        return None
    if body.startswith("__asm__"):
        return Stmt("asm", loc, body)
    m = re.match(r"^if \((?P<c>.*)\) goto <[^>]+>; else goto <[^>]+>;$", body)
    if m:
        return Stmt("cond", loc, body, rhs=_whole(m["c"]))
    m = re.match(r"^switch \((?P<c>.*?)\) <.*>$", body)
    if m:
        return Stmt("switch", loc, body, rhs=_whole(m["c"]))
    if body.startswith("return "):
        return Stmt("return", loc, body, rhs=_whole(body[len("return "):].rstrip(";")))
    if not body.endswith(";"):
        raise ParseError("not a statement")
    body = body[:-1]
    eq = _top_level(body, " = ")
    if eq >= 0:
        return Stmt("assign", loc, body, lhs=_whole(body[:eq]), rhs=_whole(body[eq + 3:]))
    e = _whole(body)
    if e.kind != "call":
        raise ParseError("an expression statement that is not a call")
    return Stmt("call", loc, body, rhs=e)


def _split_top(s: str, sep: str) -> list[str]:
    out = []
    while (i := _top_level(s, sep)) >= 0:
        out.append(s[:i])
        s = s[i + len(sep):]
    return out + [s]


def asm_parts(text: str) -> tuple[str, list[tuple[str, str]], list[tuple[str, str]]] | None:
    """An asm statement as GIMPLE prints it, `__asm__ ("tmpl" : "=x" r :
    "0" x : clobbers)`: its template's text and its outputs and inputs, each
    (constraint, operand). None where it is not in that form."""
    m = re.match(r'^__asm__(?: __volatile__)?\s*\((?P<in>.*)\);?$', text)
    if not m:
        return None
    parts = _split_top(m["in"], ":")
    tmpl = parts[0].strip()
    if not re.fullmatch(r'"(?:[^"\\]|\\.)*"', tmpl):
        return None

    def operands(part: str) -> list[tuple[str, str]] | None:
        out = []
        for op in filter(None, (o.strip() for o in _split_top(part, ","))):
            om = re.fullmatch(r'"(?P<c>[^"]*)"\s+(?P<e>.+)', op)
            if not om:
                return None
            out.append((om["c"], om["e"]))
        return out
    outs = operands(parts[1]) if len(parts) > 1 else []
    ins = operands(parts[2]) if len(parts) > 2 else []
    if outs is None or ins is None:
        return None
    return tmpl[1:-1], outs, ins


def _whole(text: str) -> Ex:
    p = _P(text)
    e = p.expr()
    p.ws()
    if p.i != len(p.s):
        raise ParseError(f"unread: {p.s[p.i:p.i + 40]!r}")
    return e


# ── the GIMPLE dump, by function ─────────────────────────────────────────────

_DECL = re.compile(r"^(?P<type>.*?)\s*(?P<name><retval>|"
                   r"[A-Za-z_$][\w$]*(?:#\d+)?(?:\.\d+(?:_\d+)?)*)"
                   r"(?P<dims>(?:\[[^\]]*\])*)$")


def parse_decl(text: str, types: Types) -> tuple[str, Ty] | None:
    text = text.strip()
    if text.startswith("static "):
        text = text[len("static "):]
    eq = _top_level(text, " = ")
    if eq >= 0:
        text = text[:eq]
    # A variable-length array: `T * a[0:D.1] [value-expr: *a.9]`.
    text = re.sub(r"\s*\[value-expr: [^\]]*\]$", "", text.strip())
    m = _DECL.match(text.strip())
    if not m or not m["type"]:
        return None
    t = ty_of_text(m["type"], types)
    for _ in re.findall(r"\[", m["dims"]):
        t = ("arr", t)
    return m["name"], t


def split_params(text: str) -> list[str]:
    out, depth, cur = [], 0, ""
    for c in text:
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        if c == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += c
    if cur.strip():
        out.append(cur)
    return [p.strip() for p in out if p.strip() not in ("", "void", "...")]


@dataclass
class Scope:
    """A block's declarations. GIMPLE keeps C's blocks, and two blocks of
    one function may each declare a `v` of another type."""
    vars: dict[str, Ty] = field(default_factory=dict)
    parent: Scope | None = None

    def get(self, name: str) -> Ty | None:
        s: Scope | None = self
        while s is not None:
            if name in s.vars:
                return s.vars[name]
            s = s.parent
        return None


@dataclass
class Function:
    name: str
    ret: Ty
    env: dict[str, Ty]                     # the parameters
    lines: list[tuple[str, Scope]] = field(default_factory=list)
    statics: set[str] = field(default_factory=set)
    # A declaration's initializer, which no statement of the dump holds.
    inits: list[tuple[Loc | None, str]] = field(default_factory=list)


def _is_header(line: str) -> bool:
    return (bool(line) and not line[0].isspace() and line[0] not in "[{}<;#"
            and not line.startswith("__attribute__") and line.rstrip().endswith(")"))


def _balance(text: str) -> int:
    depth, i = 0, 0
    while i < len(text):
        c = text[i]
        if c == '"':
            i += 1
            while i < len(text) and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif c in "({[":
            depth += 1
        elif c in ")}]":
            depth -= 1
        i += 1
    return depth


_STRUCTURAL = re.compile(r"^(?:\{|\}|try|finally|catch|else|<<<.*>>>|//.*|# DEBUG.*|"
                         r"<[^>]+>:|[A-Za-z_]\w*:)$")


def _value_expr(text: str) -> tuple[str, str | None]:
    """A declaration with its `[value-expr: E]` taken out, and E: the
    expression gcc's dump says the name stands for. E holds locations of its
    own, `[file:line:col]`, so the brackets are matched."""
    mark = " [value-expr: "
    i = text.find(mark)
    if i < 0:
        return text, None
    depth = 0
    for k in range(i + 1, len(text)):
        depth += {"[": 1, "]": -1}.get(text[k], 0)
        if depth == 0:
            return text[:i] + text[k + 1:], text[i + len(mark):k].strip()
    return text, None


def _declaration(text: str) -> bool:
    """A line of the dump that declares: no location, not a statement, and
    no assignment but an initializer, whose left side is a type and a name."""
    if text.startswith(("[", "goto ", "return", "//", "if ", "switch ", "# DEBUG")) or \
            (text.startswith("<") and not text.startswith("<unnamed")):
        return False
    text = _value_expr(text)[0]
    lhs = text[:_top_level(text, " = ")] if _top_level(text, " = ") >= 0 else text
    m = _DECL.match(lhs.rstrip(";").strip())
    return bool(m and m["type"].strip())


def ssa_headers(text: str) -> dict[str, tuple[str, str]]:
    """A C++ unit's function headers, as the ssa dump prints each after its
    `;; Function <printed> (<assembler name>, ...)` line: header -> (printed
    name, assembler name). The gimple dump prints the same header with no
    such line, and overloads share a printed name, so the whole header,
    parameters and all, is the key."""
    out: dict[str, tuple[str, str]] = {}
    announced: tuple[str, str] | None = None
    for line in text.splitlines():
        if line.startswith(";; Function "):
            announced = function_line(line, True)
        elif announced is not None and _is_header(line):
            out.setdefault(line.rstrip(), announced)
            announced = None
    return out


def parse_gimple(text: str, types: Types,
                 headers: dict[str, tuple[str, str]] | None = None) -> list[Function]:
    """`headers` names a C++ function by its assembler name, its header being
    `<ret> <printed name> (<params>)`, the printed name holding spaces."""
    funcs: list[Function] = []
    cur: Function | None = None
    pending = ""
    scope = Scope()
    for line in text.splitlines():
        if _is_header(line):
            head = line.rstrip()
            known = (headers or {}).get(head)
            if known is not None and f"{known[0]} (" in head:
                at = head.index(f"{known[0]} (")
                name, ret_text = known[1], head[:at]
                open_ = at + len(known[0])
            elif headers is not None:
                # A C++ function the ssa dump gives no header for: named by its
                # header, which no call names, so the reader refuses it.
                name, ret_text, open_ = f"<unmapped C++ header: {head}>", "", -1
            else:
                open_ = head.find(" (")
                if open_ < 0:
                    continue
                name = head[:open_].split()[-1].lstrip("*")
                ret_text = " ".join(head[:open_].split()[:-1])
            ret = ty_of_text(ret_text, types)
            env: dict[str, Ty] = {}
            for prm in split_params(head[open_ + 2:-1] if open_ >= 0 else ""):
                d = parse_decl(prm, types)
                if d:
                    env[d[0]] = d[1]
            cur = Function(name, ret, env)
            funcs.append(cur)
            pending = ""
            scope = Scope()
            continue
        if cur is None or not line.strip():
            continue
        if not line[0].isspace() and line[0] not in "{}":
            continue                       # an attribute line, or the like
        stripped = line.strip()
        bare = _LOC.sub("", stripped, count=1).strip() if _LOC.match(stripped) else stripped
        if not pending and bare == "{":
            scope = Scope(parent=scope)
            continue
        if not pending and bare == "}":
            scope = scope.parent or Scope()
            continue
        if not pending and stripped.startswith(("extern ", "typedef ")):
            # A local prototype or type: no operand. A typedef may run on.
            if _balance(stripped) > 0 or not stripped.endswith(";"):
                pending = stripped
            continue
        if pending:
            pending += " " + stripped
            if _balance(pending) > 0 or not pending.endswith(";"):
                continue
            stripped, pending = pending, ""
            if stripped.startswith(("extern ", "typedef ")):
                continue
        elif not _LOC.match(stripped) and not _STRUCTURAL.match(stripped) and \
                (_balance(stripped) > 0 or not stripped.endswith(";")):
            pending = stripped
            continue
        decl, alias = _value_expr(stripped)
        if not _LOC.match(decl) and decl.endswith(";") and _declaration(decl):
            body = decl[:-1]
            if body.startswith(("typedef ", "extern ")) or body.endswith("<<< error >>>"):
                continue
            d = parse_decl(body, types)
            if d:
                scope.vars[d[0]] = d[1]
                if alias is not None:
                    # A name for another expression (a structured binding's
                    # element, a lambda's capture): read as an assignment of
                    # it, so what it reads is read where it is named.
                    m = _LOC.match(alias)
                    at, expr = (m[0], alias[m.end():]) if m else ("", alias)
                    cur.lines.append((f"{at}{d[0]} = {expr};", scope))
                    continue
                eq = _top_level(body, " = ")
                if body.startswith("static "):
                    cur.statics.add(d[0])
                elif eq >= 0:
                    init = body[eq + 3:]
                    m = _LOC.search(init)
                    cur.inits.append((Loc(m["file"], int(m["line"]), int(m["col"]))
                                      if m else None, init))
                continue
        cur.lines.append((stripped, scope))
    return funcs


def function_line(line: str, cxx: bool) -> tuple[str, str]:
    """A dump's `;; Function <name> (<assembler name>, ...)` line: the name
    as printed, and the function's key, its assembler name in a C++ unit,
    whose `-asmname` dumps name every callee so."""
    head = line[len(";; Function "):]
    pretty = head.split(" (", 1)[0]
    if cxx and head.endswith(")") and " (" in head:
        asm = head.rsplit(" (", 1)[1][:-1].split(",", 1)[0].strip()
        if asm and asm != "null":
            return head.rsplit(" (", 1)[0], asm
    return pretty, pretty


def _skip_name(m: str, i: int) -> int | None:
    """Past a `<length><identifier>` source name at `i`."""
    j = i
    while j < len(m) and m[j].isdigit():
        j += 1
    n = int(m[i:j])
    return j + n if j + n <= len(m) else None


def _skip_args(m: str, i: int) -> int | None:
    """Past a template argument list, `I … E`, at `i`. A source name is
    skipped whole, since its letters may be any; a literal `L<type><value>E`
    to its `E`. Any form this does not read is None."""
    depth = 0
    while i < len(m):
        c = m[i]
        if c.isdigit():
            got = _skip_name(m, i)
            if got is None:
                return None
            i = got
            continue
        if c == "L":
            if m.startswith("L_Z", i):
                return None
            end = m.find("E", i)
            if end < 0:
                return None
            i = end + 1
            continue
        if c in "INX":
            depth += 1
        elif c == "E":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return None


def _mangled_name(m: str) -> str | None:
    """A mangled function name's unqualified name, the last source name of
    its name: `_ZN10fast_float15umul128_genericEmmPm` is `umul128_generic`.
    None for any form this does not read (a constructor, an operator, a
    local name)."""
    if not m.startswith("_Z"):
        return None
    i = 2 + m.startswith("L", 2)
    if not m.startswith("N", i):
        if i < len(m) and m[i].isdigit():
            end = _skip_name(m, i)
            j = i
            while m[j].isdigit():
                j += 1
            return m[j:end] if end is not None else None
        return None
    i += 1
    while i < len(m) and m[i] in "rVKRO":
        i += 1
    last: str | None = None
    while i < len(m):
        c = m[i]
        if c.isdigit():
            end = _skip_name(m, i)
            if end is None:
                return None
            j = i
            while m[j].isdigit():
                j += 1
            last, i = m[j:end], end
        elif m.startswith("St", i):
            i += 2
        elif c == "S":
            sub = re.match(r"S[0-9A-Z]*_", m[i:])
            if sub is None:
                return None
            last, i = None, i + sub.end()
        elif c == "I" and last is not None:
            got = _skip_args(m, i)
            if got is None:
                return None
            i = got
        elif c == "L":
            i += 1
        elif c == "E":
            return last
        else:
            return None
    return None


def parse_ssa_decls(text: str, types: Types, cxx: bool = False) -> dict[str, dict[str, Ty]]:
    """The `ssa` dump's declarations, per function: the temporaries'
    types."""
    out: dict[str, dict[str, Ty]] = {}
    cur: dict[str, Ty] | None = None
    in_decls = False
    for line in text.splitlines():
        if line.startswith(";; Function "):
            cur = out.setdefault(function_line(line, cxx)[1], {})
            in_decls = False
            continue
        if cur is None:
            continue
        if line == "{":
            in_decls = True
            continue
        if in_decls:
            if not line.strip() or line.lstrip().startswith("<bb"):
                in_decls = False
                continue
            s = line.strip()
            if s.endswith(";"):
                d = parse_decl(s[:-1], types)
                if d:
                    cur.setdefault(d[0], d[1])
    return out


# ── sites ────────────────────────────────────────────────────────────────────

@dataclass
class Site:
    category: str
    file: str
    line: int
    col: int
    function: str
    detail: str
    subject: str = ""          # B: the union; F: the callee
    direction: str = ""        # B: read or store
    units: list[str] = field(default_factory=list)

    @property
    def key(self) -> tuple:
        return (self.category, self.file, self.line, self.col, self.detail)

    def where(self) -> str:
        return (f"{self.category} {self.file}:{self.line}:{self.col} in {self.function}: "
                f"{self.detail}")


@dataclass
class Unit:
    """What one unit's three dumps yield."""
    sites: list[Site] = field(default_factory=list)
    unknown: list[Site] = field(default_factory=list)
    calls: dict[str, int] = field(default_factory=dict)     # calls and uses, by function
    # Functions out of the closure named as a value, outside a call.
    named: dict[str, int] = field(default_factory=dict)
    defined: set[str] = field(default_factory=set)
    globals_float: dict[str, bool | None] = field(default_factory=dict)
    globals_init: set[str] = field(default_factory=set)
    files: set[str] = field(default_factory=set)            # every file the unit read
    # The reads of a member an entry names (watched_members), each
    # (record.member, file, function).
    member_reads: set[tuple[str, str, str]] = field(default_factory=set)


class Reader:
    """Reads one unit: its dumps, typed, into sites."""

    def __init__(self, raw: str, gimple: str, ssa: str, dwarf: str, cwd: str,
                 headers: dict[str, set[str]], closure: set[str],
                 shipped: frozenset[str] = frozenset(),
                 host_floats: dict[str, set[int]] | None = None, cxx: bool = False) -> None:
        self.shipped = shipped
        self.host_floats = host_floats or {}
        self.types = Types()
        read_dwarf(dwarf, self.types)
        heads = ssa_headers(ssa) if cxx else {}
        # A printed name the ssa dump gives one assembler name for, for the
        # raw tree's blocks, which the original dump may name as printed.
        printed: dict[str, set[str]] = {}
        for p, m in heads.values():
            printed.setdefault(p, set()).add(m)
        self.raw = RawUnit(raw, self.types, cxx,
                           {p: next(iter(ms)) for p, ms in printed.items() if len(ms) == 1})
        self.cwd = cwd
        self.headers = headers
        self.closure = closure
        self.cxx = cxx
        self.ssa = parse_ssa_decls(ssa, self.types, cxx)
        self.funcs = parse_gimple(gimple, self.types, heads if cxx else None)
        # g++ prints a call by the callee's plain name where it has given the
        # callee no assembler name yet (an anonymous namespace's function
        # called before its definition is emitted). Such a name is the unit's
        # own function where one function the unit defines has it as its
        # unqualified name, the archive defines no symbol of it, and every
        # declaration of it the raw tree holds is that function's own.
        plain: dict[str, set[str]] = {}
        for p, m in heads.values():
            last = p.rsplit("::", 1)[-1]
            if re.fullmatch(r"[A-Za-z_]\w*", last) and last != m:
                plain.setdefault(last, set()).add(m)
        self.own_plain = {
            last: next(iter(ms)) for last, ms in plain.items()
            if len(ms) == 1 and last not in closure
            and self.raw.own_srcp.get(next(iter(ms))) is not None
            and {s for s, _ in self.raw.fn_plain.get(last, set())}
            == {self.raw.own_srcp[next(iter(ms))]}}
        # A global a function names, typed by the raw tree, or by the debug
        # information where the raw tree's type is a declaration's.
        floats = {n: holds_float(t, self.types) for n, t in self.raw.globals_read.items()}
        for n in floats:
            if floats[n] is None and n in self.types.variables:
                floats[n] = holds_float(self.types.variables[n], self.types)
        self.unit = Unit(
            globals_float=floats,
            globals_init=set(self.raw.globals_init),
            files={p for ps in headers.values() for p in ps})
        self.unit.defined = {f.name for f in self.funcs}
        self.watched = watched_members()
        self.mixed = self._mixed_unions()
        self.fn = Function("<file scope>", ("void",), {})
        self.env: dict[str, Ty] = {}
        self.scope = Scope()

    def path(self, file: str) -> str:
        return fc._repo_path(file, self.cwd)

    def resolve(self, srcp: str) -> tuple[str, int]:
        """A raw tree's `basename:line` as a repository path and line."""
        base, _, line = srcp.rpartition(":")
        got = self.headers.get(base, set())
        if len(got) != 1:
            return (f"?{base}", int(line or 0))
        return (next(iter(got)), int(line or 0))

    def _mixed_unions(self) -> dict[str, Record]:
        out = {}
        for key, r in self.types.records.items():
            if r.kind != "union" or not r.fields:
                continue
            got = [holds_float(t, self.types) for _, t in r.fields]
            if True in got and (False in got or None in got):
                out[key] = r
        return out

    def union_category(self, r: Record) -> str | None:
        """B for libds's own union, D for a wire message's (a generated
        `.pb-c.h`), E for one a shipped header declares; None where no
        member of it the unit names says where it is declared."""
        srcp = self.types.declared(r.key)
        if srcp is None:
            return None
        file, _ = self.resolve(srcp)
        if file.startswith("?"):
            return None
        if file.endswith(".pb-c.h"):
            return "D"
        return "E" if file in self.shipped else "B"

    def read(self) -> Unit:
        statics = {f.name: f.statics for f in self.funcs}
        pooled = {f.name: {m["v"] for line, _ in f.lines if (m := _POOLED.match(line.strip()))}
                  for f in self.funcs}
        for (fname, srcp, var, local) in self.raw.nan_data:
            # An automatic variable's initializer is a statement GIMPLE holds,
            # where the walk reads it, unless gcc copies it whole from the
            # constant pool (`v = *.LC1;`); a static one's is data. Those two
            # are read here.
            if local and var not in statics.get(fname, set()) and \
                    var not in pooled.get(fname, set()):
                continue
            file, line = self.resolve(srcp)
            self._site("G", Loc(file, line, 0), fname, f"a NaN in {var}'s initializer",
                       absolute=True)
        for f in self.funcs:
            for loc, text in f.inits:
                if re.search(r"(?<![\w.])-?Nan\b", text):
                    self.fn = f
                    self._site("G", loc, f.name, "a NaN in an initializer")
        # E: a floating parameter of a function a shipped header declares, at
        # its definition: the host's value arriving.
        for f in self.funcs:
            want = self.host_floats.get(f.name)
            if not want:
                continue
            self.fn = f
            params = list(f.env.items())
            for i in sorted(want):
                if i >= len(params) or not is_floating(params[i][1]):
                    self._unknown(None, f"{f.name}'s parameter {i}, which -aux-info gives as "
                                        f"floating and its definition does not")
                    continue
                pname = params[i][0]
                srcp = self.raw.parm_srcp.get((f.name, pname))
                file, line = self.resolve(srcp) if srcp else ("?", 0)
                if file.startswith("?"):
                    self._unknown(None, f"{f.name}'s floating parameter {pname}, whose "
                                        f"location the census cannot find")
                    continue
                self._site("E", Loc(file, line, 0), f.name,
                           f"the floating parameter {pname} of {f.name}",
                           subject=f"{f.name}({pname})", direction="read", absolute=True)
        for f in self.funcs:
            self.fn = f
            if f.name.startswith("<unmapped C++ header: "):
                self._unknown(None, f"a C++ function whose header the ssa dump does not "
                                    f"give, so the census cannot name it: {f.name[22:-1]}")
            # A name is its block's, then a parameter, then the ssa dump's
            # temporary, then the raw tree's global or callee.
            self.env = dict(self.raw.names.get(f.name, {}))
            self.env.update(self.ssa.get(f.name, {}))
            self.env.update(f.env)
            # A C++ parameter as the debug information types it: GIMPLE names
            # a class template's instance by its bare name, which several
            # instances share.
            self.env.update({n: t for n, t in self.types.params.get(f.name, {}).items()
                             if t[0] != "unknown"})
            stmts: list[tuple[Stmt, Scope]] = []
            for line, scope in f.lines:
                try:
                    st = parse_stmt(line)
                except ParseError as e:
                    m = _LOC.search(line)
                    loc = Loc(m["file"], int(m["line"]), int(m["col"])) if m else None
                    self._unknown(loc, f"a statement the reader cannot parse ({e}): "
                                       f"{line.strip()}")
                    continue
                if st is not None:
                    for part in (st.lhs, st.rhs):
                        if part is not None:
                            self._own_calls(part, scope)
                    stmts.append((st, scope))
            # A temporary the ssa dump dropped (a folded copy's address) is
            # typed by the one statement that defines it.
            self.defs: dict[str, Ex] = {}
            self.def_scope: dict[str, Scope] = {}
            for st, scope in stmts:
                if st.kind == "assign" and st.lhs is not None and st.lhs.kind == "name" \
                        and re.fullmatch(r"_\d+", st.lhs.a):
                    if st.lhs.a in self.defs:
                        self.defs[st.lhs.a] = Ex("unknown")
                    else:
                        self.defs[st.lhs.a] = st.rhs  # type: ignore[assignment]
                        self.def_scope[st.lhs.a] = scope
            self.typing: set[str] = set()
            self.copy_sources = _copy_source_temps(stmts)
            self.size_operands = _size_operand_temps(stmts)
            self.carry(stmts)
            for st, scope in stmts:
                self.scope = scope
                self.stmt(st)
        return self.unit

    def _own_calls(self, e: Ex, scope: Scope) -> None:
        """A call by a plain name `own_plain` gives, named by its assembler
        name: a name the raw tree declares a function by, and no parameter's
        or local's."""
        if e.kind == "call" and e.a in self.own_plain and e.a in self.raw.protos and \
                e.a not in self.fn.env and scope.get(e.a) is None:
            e.a = self.own_plain[e.a]
        for kid in e.kids:
            if isinstance(kid, Ex):
                self._own_calls(kid, scope)

    # each site, where it is
    def _site(self, cat: str, loc: Loc | None, function: str, detail: str,
              subject: str = "", direction: str = "", absolute: bool = False) -> None:
        if loc is None:
            loc = Loc("?", 0, 0)
        file = loc.file if absolute else self.path(loc.file)
        self.unit.sites.append(Site(cat, file, loc.line, loc.col, function, detail,
                                    subject, direction))

    def _unknown(self, loc: Loc | None, why: str) -> None:
        loc = loc or Loc("?", 0, 0)
        self.unit.unknown.append(Site("?", self.path(loc.file), loc.line, loc.col,
                                      self.fn.name, why))

    # types
    def lookup(self, name: str) -> Ty | None:
        n = name[:-3] if name.endswith("(D)") else name
        for cand in (n, re.sub(r"_\d+$", "", n), re.sub(r"\.\d+(?:_\d+)?$", "", n)):
            t = self.scope.get(cand)
            if t is None:
                t = self.env.get(cand)
            if t is not None:
                return None if t[0] == "unknown" else t
        d = getattr(self, "defs", {}).get(n)
        if d is not None and n not in self.typing:
            self.typing.add(n)
            outer, self.scope = self.scope, self.def_scope.get(n, self.scope)
            try:
                return self.ty(d)
            finally:
                self.scope = outer
                self.typing.discard(n)
        # A file-scope variable the raw tree's blocks do not name (a static
        # array whose address is taken), as the debug information types it.
        t = self.types.variables.get(n)
        if t is not None and t[0] != "unknown":
            return t
        if n in self.closure_fns():
            return ("ptr", ("fn", ("unknown", n)))
        return None

    def field_ty(self, rec_t: Ty | None, member: str, hint: str | None = None) -> Ty | None:
        if rec_t is None or rec_t[0] != "rec":
            return None
        r = self.types.record(rec_t[1])
        if r is None or r.fields is None:
            return None
        if member.startswith("D.") or member == "<anonymous>":
            anon = [t for n, t in r.fields if n is None]
            if len(anon) == 1:
                return anon[0]
            if hint:
                fit = [t for t in anon if self.field_ty(t, hint) is not None]
                return fit[0] if len(fit) == 1 else None
            return None
        for n, t in r.fields:
            if n == member:
                return t
        for n, t in r.fields:
            if n is None:
                got = self.field_ty(t, member)
                if got is not None:
                    return got
        return None

    def ty(self, e: Ex, hint: str | None = None) -> Ty | None:
        k = e.kind
        if k == "name":
            return self.lookup(e.a)
        if k == "num":
            if str(e.a).lstrip("-").startswith("0x"):
                return ("int",)
            return ("real", "double") if re.search(r"[.e]|Inf", str(e.a)) and \
                not str(e.a).endswith("B") else ("int",)
        if k == "nan":
            return ("real", "double")
        if k == "str":
            return ("ptr", ("int",))
        if k == "addr":
            t = self.ty(e.kids[0])
            return ("ptr", t) if t is not None else None
        if k == "deref":
            return pointee(self.ty(e.kids[0]))
        if k == "field":
            member, arrow = e.a
            bt = self.ty(e.kids[0], hint=member)
            if arrow:
                bt = pointee(bt)
            return self.field_ty(bt, member, hint)
        if k == "index":
            return pointee(self.ty(e.kids[0]))
        if k == "mem":
            acc, ptr = e.a
            return ty_of_text(acc, self.types) if acc else pointee(ty_of_text(ptr, self.types))
        if k in ("vce", "cast"):
            t = ty_of_text(e.a, self.types)
            return None if t[0] == "unknown" else t
        if k == "call":
            return self.ret_of(e)
        if k == "bin":
            if e.a in ("<", "<=", ">", ">=", "==", "!=", "&&", "||", "unord", "ord",
                       "u<", "u<=", "u>", "u>=", "u==", "u!=", "<>"):
                return ("int",)
            return self.ty(e.kids[0])
        if k == "un":
            return self.ty(e.kids[0])
        if k == "cond":
            return self.ty(e.kids[1])
        if k == "xexpr":
            if e.a in ("ABS_EXPR", "ABSU_EXPR", "MIN_EXPR", "MAX_EXPR", "NEGATE_EXPR"):
                return self.ty(e.kids[0])
            return None
        return None

    def ret_of(self, call: Ex) -> Ty | None:
        callee = call.a
        t = self.lookup(callee)
        if t is not None and t[0] == "ptr" and t[1][0] == "fn":
            r = t[1][1]
            return None if r[0] == "unknown" else r
        proto = self.raw.protos.get(callee)
        if proto and proto[0][0] != "unknown":
            return proto[0]
        r = self.types.results.get(callee)
        if r is not None and r[0] != "unknown":
            return r
        # A C++ callee the raw tree declares by its plain name alone, and the
        # object never defines (a constexpr function whose every call is in
        # a branch g++ folds away): its result, where every function of that
        # name the unit declares has the one result.
        if self.cxx:
            rets = {canon(t, self.types) for _, t in
                    self.raw.fn_plain.get(_mangled_name(callee) or "", set())}
            if len(rets) == 1 and None not in rets:
                return next(t for _, t in self.raw.fn_plain[_mangled_name(callee) or ""])
        return None

    def is_indirect(self, callee: str) -> bool:
        """A call through a pointer: a callee no prototype names and no
        function of the closure is (a C++ unit's own function may have no
        prototype the raw tree keys by its assembler name)."""
        return callee not in self.raw.protos and callee not in self.closure_fns() \
            and self.lookup(callee) is not None

    # the walk
    def stmt(self, st: Stmt) -> None:
        if st.kind == "asm":
            if self.asm_moves_nothing(st):
                return
            # An asm statement's operands, `"constraint" operand`: one whose
            # type is not known to hold no floating value is refused.
            ops = re.findall(r'"[^"]*"\s+([^,:()"]+?)\s*(?=[,:)]|$)', st.text.split(":", 1)[1]
                             if ":" in st.text else "")
            for op in ops:
                try:
                    t = self.ty(_whole(op.strip()))
                except ParseError:
                    t = None
                if holds_float(t, self.types) is not False:
                    self._unknown(st.loc, f"an asm statement whose operand {op.strip()} "
                                          f"the census cannot show holds no floating "
                                          f"value: {st.text}")
                    return
            return
        if st.kind == "assign":
            assert st.lhs is not None and st.rhs is not None
            self.walk(st.lhs, "store", st)
            if st.lhs.kind == "name" and st.lhs.a in getattr(self, "size_operands", set()) \
                    and st.rhs.kind == "addr":
                # `_3 = &v->i; _4 = __builtin_dynamic_object_size (_3, 0)`:
                # the address goes only to a size, so its object is not accessed.
                pass
            elif st.lhs.kind == "name" and st.lhs.a in getattr(self, "copy_sources", set()) \
                    and st.rhs.kind == "addr":
                # `_3 = &v->i; memcpy (&u, _3, 8)`: the address goes only to a
                # copy's source, so its object is read.
                self.walk(st.rhs.kids[0], "read", st)
            else:
                self.walk(st.rhs, "read", st)
            if st.rhs.kind == "call":
                self.call(st.rhs, st, st.lhs)
            self.conversion(st.lhs, st.rhs, st)
            self.store_through_value(st.lhs, st)
            self.value_stored(st.lhs, st.rhs, st)
            if st.rhs.kind == "xexpr" and st.rhs.a == "VA_ARG_EXPR":
                if holds_float(self.ty(st.lhs), self.types) is not False:
                    self._unknown(st.loc, f"a floating va_arg: {st.text}")
            return
        assert st.rhs is not None
        self.walk(st.rhs, "read", st)
        if st.kind == "call":
            self.call(st.rhs, st, None)
        if st.kind == "return":
            rt = self.fn.ret
            if rt[0] == "ptr" and is_floating(rt[1]):
                self.pointer_from(rt, st.rhs, st)

    def asm_moves_nothing(self, st: Stmt) -> bool:
        """An asm with an empty template whose every output that may hold a
        floating value is write-only (`=` and register letters, no `&`) and
        tied by a matching constraint to an input of its own type, or of its
        element type where the output is a vector. It emits no instruction,
        and a tied output is its input's register, so each such output is its
        input's bits: no site. A vector's other lanes are what the register
        held, storage nothing wrote, which the census does not show."""
        parts = asm_parts(st.text)
        if parts is None or parts[0] != "":
            return False
        _, outs, ins = parts
        try:
            for n, (c, op) in enumerate(outs):
                t = self.ty(_whole(op))
                if holds_float(t, self.types) is False:
                    continue
                own = canon(t, self.types)
                if not re.fullmatch(r"=[A-Za-z]+", c) or own is None:
                    return False
                tied = [self.ty(_whole(iop)) for ic, iop in ins if ic == str(n)]
                if len(tied) != 1:
                    return False
                # The debug information gives a vector typedef (`__m128d`) as an
                # array of its element; no register operand is an array.
                theirs = canon(tied[0], self.types)
                if theirs is None or (theirs != own and not (own[0] in ("vec", "arr")
                                                             and own[1] == theirs)):
                    return False
        except ParseError:
            return False
        return bool(outs)

    def walk(self, e: Ex, pos: str, st: Stmt) -> None:
        k = e.kind
        if k == "addr":
            self.walk(e.kids[0], "addr", st)
        elif k == "deref":
            self.walk(e.kids[0], "read", st)
        elif k == "field":
            self.union_member(e, pos, st)
            self.several_layouts(e, pos, st)
            self.wire_member(e, pos, st)
            self.host_member(e, pos, st)
            self.member_read(e, pos, st)
            self.walk(e.kids[0], "read" if e.a[1] else pos, st)
        elif k == "index":
            base = e.kids[0]
            bt = self.ty(base)
            self.walk(base, pos if bt is not None and bt[0] == "arr" else "read", st)
            self.walk(e.kids[1], "read", st)
        elif k == "mem":
            if pos in ("read", "addr"):
                self.reinterpret(e, st)
            elif pos == "store":
                self.reinterpret_store(e, st)
            base = e.kids[0]
            # MEM[(T *)&x] accesses x itself, in the access's own direction: a
            # copy gcc folded into a load reads its source.
            if base.kind == "addr":
                self.walk(base.kids[0], pos, st)
            else:
                self.walk(base, "read", st)
        elif k == "vce":
            t = ty_of_text(e.a, self.types)
            hf = holds_float(t, self.types)
            if hf is None:
                self._unknown(e.loc or st.loc, f"a view conversion to a type the census "
                                              f"cannot read: {e.a}")
            elif hf:
                self._site("C", e.loc or st.loc, self.fn.name,
                           f"a view conversion to {show(t)}")
            self.walk(e.kids[0], pos, st)
        elif k == "nan":
            self._site("G", e.loc or st.loc, self.fn.name, "a NaN constant")
        elif k == "ctor":
            if re.search(r"(?<![\w.])-?Nan\b", str(e.a)):
                self._site("G", e.loc or st.loc, self.fn.name, "a NaN in a constructor")
        elif k == "name":
            # A function named as a value can be called from anywhere it
            # reaches, so it counts as a call of it.
            # The raw tree names each function a body refers to, so a name
            # the environment has is a function's unless a parameter or a
            # local of the body has it. A function out of the closure named
            # as a value is kept apart (`named`), for the run to judge.
            is_fn = (e.a in self.raw.protos and e.a not in self.fn.env
                     and self.scope.get(e.a) is None)
            if e.a in self.closure_fns() and (e.a not in self.env or is_fn):
                self.unit.calls[e.a] = self.unit.calls.get(e.a, 0) + 1
            elif is_fn:
                self.unit.named[e.a] = self.unit.named.get(e.a, 0) + 1
        elif k == "call" and e.a in OBJECT_SIZE:
            return
        else:
            for n, kid in enumerate(e.kids):
                if not isinstance(kid, Ex):
                    continue
                # A copy's source is read, not written: `&v->i` there is a
                # read of `i`, not a store.
                if k == "call" and e.a in MEMCPY_FAMILY and n == 1 and kid.kind == "addr":
                    self.walk(kid.kids[0], "read", st)
                else:
                    self.walk(kid, "read", st)

    def closure_fns(self) -> set[str]:
        return self.closure | self.unit.defined

    def member_read(self, e: Ex, pos: str, st: Stmt) -> None:
        """A read of a member an entry names (watched_members), by the
        function it is in. A member of that name on a record the census
        cannot type is UNKNOWN: it may be the one watched."""
        member, arrow = e.a
        if pos not in ("read", "addr") or \
                not any(w.rsplit(".", 1)[-1] == member for w in self.watched):
            return
        bt = self.ty(e.kids[0], hint=member)
        if arrow:
            bt = pointee(bt)
        if bt is None or bt[0] != "rec":
            self._unknown(e.loc or st.loc, f"a read of a member `{member}` of a record the "
                                           f"census cannot type, a name an entry watches")
            return
        name = f"{self.types.alias.get(bt[1], bt[1])}.{member}"
        if name in self.watched:
            loc = e.loc or st.loc
            self.unit.member_reads.add((name, self.path(loc.file) if loc else "?",
                                        self.fn.name))

    def member_value(self, e: Ex) -> str | None:
        """The watched member (`record.member`) whose value `e` is: a read of
        it; a pointer conversion of one; one plus or minus an offset; either
        arm of a conditional; a read through the member's address
        (`member_address`); or a name assigned one anywhere in its function
        (`carry`)."""
        if e.kind == "cast":
            return self.member_value(e.kids[0])
        if e.kind == "bin" and e.a in ("+", "-"):
            return self.member_value(e.kids[0])
        if e.kind == "cond":
            return self.member_value(e.kids[1]) or self.member_value(e.kids[2])
        if e.kind in ("deref", "mem"):
            return self.member_address(e.kids[0])
        if e.kind == "name":
            n = e.a[:-3] if e.a.endswith("(D)") else e.a
            return getattr(self, "member_values", {}).get(n)
        return self.watched_field(e)

    def member_address(self, e: Ex) -> str | None:
        """The watched member whose address `e` is: `&s->p`, a pointer
        conversion of it, or a name assigned it anywhere in its function
        (`carry`)."""
        if e.kind == "cast":
            return self.member_address(e.kids[0])
        if e.kind == "addr":
            return self.watched_field(e.kids[0])
        if e.kind == "name":
            n = e.a[:-3] if e.a.endswith("(D)") else e.a
            return getattr(self, "member_addresses", {}).get(n)
        return None

    def watched_field(self, e: Ex) -> str | None:
        """The watched member `e` accesses, where it is a member access."""
        if e.kind != "field":
            return None
        member, arrow = e.a
        if not any(w.rsplit(".", 1)[-1] == member for w in self.watched):
            return None
        bt = self.ty(e.kids[0], hint=member)
        if arrow:
            bt = pointee(bt)
        if bt is None or bt[0] != "rec":
            return None
        name = f"{self.types.alias.get(bt[1], bt[1])}.{member}"
        return name if name in self.watched else None

    def union_member(self, e: Ex, pos: str, st: Stmt) -> None:
        member, arrow = e.a
        bt = self.ty(e.kids[0], hint=member)
        if arrow:
            bt = pointee(bt)
        if bt is None or bt[0] != "rec":
            if any(n == member for r in self.mixed.values() for n, _ in r.fields or []):
                self._unknown(e.loc or st.loc,
                              f"a member `{member}` of a type the census cannot read, "
                              f"named as a member of a union holding a floating member")
            return
        key = self.types.alias.get(bt[1], bt[1])
        r = self.mixed.get(key)
        if r is None:
            # Every union a unit accesses is in its debug information, so one
            # the census cannot place (or that has two layouts under its
            # name), named with a mixed union's member, may be that union.
            rec = self.types.record(key)
            unplaced = rec is None or (rec.kind == "union" and rec.fields is None)
            if unplaced and \
                    any(n == member for u in self.mixed.values() for n, _ in u.fields or []):
                self._unknown(e.loc or st.loc,
                              f"a member `{member}` of {key}, a record the census cannot "
                              f"place, named as a member of a union holding a floating member")
            return
        mt = self.field_ty(bt, member)
        hf = holds_float(mt, self.types)
        if hf is None:
            self._unknown(e.loc or st.loc, f"the member `{member}` of {key}, which the "
                                           f"census cannot type")
            return
        if hf and pos in ("read", "addr"):
            direction = "read"
        elif not hf and pos in ("store", "addr"):
            direction = "store"
        else:
            return
        cat = self.union_category(r)
        if cat is None:
            self._unknown(e.loc or st.loc, f"the union {key}, whose declaring file the "
                                           f"census cannot find")
            return
        # A wire message's oneof is named by its message and member, as
        # proto/ declares it; B's union by the union.
        subject = f"{wire_message(key)}.{member}" if cat == "D" else key
        site = Site(cat, "", 0, 0, self.fn.name, f"{direction} {key}.{member}", subject,
                    direction)
        loc = e.loc or st.loc or Loc("?", 0, 0)
        site.file, site.line, site.col = self.path(loc.file), loc.line, loc.col
        self.unit.sites.append(site)

    def several_layouts(self, e: Ex, pos: str, st: Stmt) -> None:
        """A read of a member of a struct with several layouts under its key,
        floating in any of them: UNKNOWN. The debug information keys a record
        by its name and the raw tree keeps one declaration a key, so neither
        the member's type nor its declaring file is the access's own, and D's
        and E's judgment needs both. A union's members are union_member's."""
        if pos not in ("read", "addr"):
            return
        member, arrow = e.a
        bt = self.ty(e.kids[0], hint=member)
        if arrow:
            bt = pointee(bt)
        if bt is None or bt[0] != "rec":
            return
        key = self.types.alias.get(bt[1], bt[1])
        r = self.types.record(key)
        if r is None or r.kind == "union" or r.fields is not None or \
                not self.types.layouts.get(r.key):
            return
        floating = False
        for fields in self.types.layouts.get(r.key, []):
            t = next((t for n, t in fields if n == member), None)
            for n, anon in fields:
                if t is None and n is None:
                    t = self.field_ty(anon, member)
            floating = floating or is_floating(t)
        if floating:
            self._unknown(e.loc or st.loc, f"a read of the member `{member}` of {key}, which "
                                           f"has several layouts, floating in one: the "
                                           f"census cannot tell which this access names")

    def wire_member(self, e: Ex, pos: str, st: Stmt) -> None:
        """D: a read of a floating member of a wire message's struct, one a
        generated `.pb-c.h` declares. A oneof's members are union_member's."""
        if pos not in ("read", "addr"):
            return
        member, arrow = e.a
        bt = self.ty(e.kids[0], hint=member)
        if arrow:
            bt = pointee(bt)
        if bt is None or bt[0] != "rec":
            return
        key = self.types.alias.get(bt[1], bt[1])
        r = self.types.record(key)
        if r is None or r.kind == "union" or not is_floating(self.field_ty(bt, member)):
            return
        # The raw tree names a record by its tag or by its typedef, the debug
        # information by its own key: any of them finds where it is declared.
        srcp = next(filter(None, map(self.types.declared, (r.key, key, bt[1]))), None)
        file = self.resolve(srcp)[0] if srcp else "?"
        if file.startswith("?"):
            # protobuf-c names every message's struct `<Package>__<Message>`; a
            # record named otherwise is libds's own, wherever it is declared.
            if "__" in r.key or "__" in key:
                self._unknown(e.loc or st.loc, f"a read of the floating member `{member}` "
                                               f"of {key}, named as protobuf-c names a "
                                               f"message, whose declaring file the census "
                                               f"cannot find")
            return
        if file.endswith(".pb-c.h"):
            self._site("D", e.loc or st.loc, self.fn.name, f"read {key}.{member}",
                       subject=f"{wire_message(key)}.{member}", direction="read")

    def host_member(self, e: Ex, pos: str, st: Stmt) -> None:
        """E: a read of a floating member of a struct a shipped header
        declares. A union's members are union_member's. A struct whose
        declaring file the census cannot place, named in a header of a
        shipped header's name, is UNKNOWN."""
        if pos not in ("read", "addr"):
            return
        member, arrow = e.a
        bt = self.ty(e.kids[0], hint=member)
        if arrow:
            bt = pointee(bt)
        if bt is None or bt[0] != "rec":
            return
        key = self.types.alias.get(bt[1], bt[1])
        r = self.types.record(key)
        if r is None or r.kind == "union" or not is_floating(self.field_ty(bt, member)):
            return
        srcp = next(filter(None, map(self.types.declared, (r.key, key, bt[1]))), None)
        file = self.resolve(srcp)[0] if srcp else "?"
        if file.startswith("?"):
            if srcp and srcp.rpartition(":")[0] in {os.path.basename(h) for h in self.shipped}:
                self._unknown(e.loc or st.loc, f"a read of the floating member `{member}` of "
                                               f"{key}, declared in {srcp}, which the census "
                                               f"cannot place")
            return
        if file in self.shipped:
            self._site("E", e.loc or st.loc, self.fn.name, f"read {r.key}.{member}",
                       subject=f"{r.key}.{member}", direction="read")

    def reinterpret(self, e: Ex, st: Stmt) -> None:
        acc, ptr = e.a
        at = ty_of_text(acc, self.types) if acc else pointee(ty_of_text(ptr, self.types))
        if at is None or at[0] == "unknown":
            self._unknown(e.loc or st.loc, f"a MEM access at a type the census cannot "
                                           f"read: {acc or ptr}")
            return
        if not is_floating(at):
            return
        base = e.kids[0]
        bt = self.ty(base)
        if base.kind == "addr":
            obj = self.ty(base.kids[0])
            same = obj is not None and canon(obj, self.types) == canon(at, self.types)
        else:
            same = bt is not None and canon(pointee(bt), self.types) == canon(at, self.types)
        if bt is None and base.kind != "addr":
            self._unknown(e.loc or st.loc, f"a MEM access at {show(at)} through a "
                                           f"pointer the census cannot type")
            return
        if not same:
            self._site("C", e.loc or st.loc, self.fn.name,
                       f"{show(at)} read through {ptr}")

    def reinterpret_store(self, e: Ex, st: Stmt) -> None:
        """A's second form: a store through MEM at a type that is not the
        object's into storage holding a floating value. A store at a
        floating type, or into storage that holds none, is no site."""
        acc, ptr = e.a
        at = ty_of_text(acc, self.types) if acc else pointee(ty_of_text(ptr, self.types))
        if at is None or at[0] == "unknown":
            self._unknown(e.loc or st.loc, f"a MEM store at a type the census cannot read: "
                                           f"{acc or ptr}")
            return
        base = e.kids[0]
        watched = None if base.kind == "addr" else self.member_value(base)
        if watched is not None:
            # A store through a watched member's value, as `copy` judges a
            # copy into one.
            self._site("A", e.loc or st.loc, self.fn.name,
                       f"a store at {show(at)} through the value of {watched}")
            return
        if is_floating(at):
            return
        obj = self.ty(base.kids[0]) if base.kind == "addr" else pointee(self.ty(base))
        if obj is not None and canon(obj, self.types) == canon(at, self.types):
            return
        hf = holds_float(obj, self.types)
        if hf is None:
            self._unknown(e.loc or st.loc, f"a MEM store at {show(at)} into storage the "
                                           f"census cannot type: {st.text}")
            return
        if hf:
            self._site("A", e.loc or st.loc, self.fn.name,
                       f"a store at {show(at)} into {show(obj)}")

    def store_through_value(self, lhs: Ex, st: Stmt) -> None:
        """A's store through a watched member's value without a MEM access:
        `*t = x`, or `t[i] = x`, where `t` is the value (member_value) and
        the access is not to an aggregate. GIMPLE writes a MEM access for a
        store through a converted pointer, which `reinterpret_store` judges,
        and none for one through a pointer of the access's own type; through
        a pointer to an aggregate of its own type it is the header's bound
        for an aggregate (`struct T *t = s->p; *t = x;`)."""
        if lhs.kind == "deref":
            base = lhs.kids[0]
        elif lhs.kind == "index" and (bt := self.ty(lhs.kids[0])) is not None and \
                bt[0] == "ptr":
            base = lhs.kids[0]
        else:
            return
        watched = self.member_value(base)
        if watched is None:
            return
        at = self.ty(lhs)
        if at is None:
            self._unknown(st.loc, f"a store through the value of {watched} at a type the "
                                  f"census cannot read: {st.text}")
            return
        el = _element(at)
        if el is not None and el[0] == "rec":
            return
        self._site("A", st.loc, self.fn.name,
                   f"a store at {show(at)} through the value of {watched}")

    def value_stored(self, lhs: Ex, rhs: Ex, st: Stmt) -> None:
        """A watched member's value stored in an object the census does not
        follow: one that is not a local of the function (`carry` follows
        those) nor the watched member itself. What is written through it
        from there is read nowhere, so the store is an A site."""
        watched = self.member_value(rhs)
        if watched is None or self.watched_field(lhs) == watched:
            return
        lt = self.ty(lhs)
        if lt is not None and lt[0] != "ptr":
            return
        if lhs.kind == "name" and self.is_local(lhs.a):
            return
        self._site("A", st.loc, self.fn.name, f"the value of {watched} stored in another object")

    def is_local(self, name: str) -> bool:
        """A name of the function's own automatic storage: a temporary, a
        parameter, or a variable a block declares that is not static."""
        n = name[:-3] if name.endswith("(D)") else name
        if re.fullmatch(r"_\d+|D\.\d+", n):
            return True
        for cand in (n, re.sub(r"_\d+$", "", n), re.sub(r"\.\d+(?:_\d+)?$", "", n)):
            if cand in self.fn.statics:
                return False
            if cand in self.fn.env or self.scope.get(cand) is not None:
                return True
        return bool(re.fullmatch(r"[A-Za-z_]\w*\.\d+(?:_\d+)?", n))

    def handed_value(self, callee: str, i: int, pt: Ty | None, arg: Ex, st: Stmt) -> None:
        """A's third form for a watched member's value: handed to a function
        of the closure at a parameter that is a pointer, not const, to
        anything but an aggregate, judged by callee and parameter
        (WRITES_THROUGH). What the callee writes through it is read nowhere
        else. At a pointer to an aggregate it is the header's bound."""
        watched = self.member_value(arg)
        if watched is None:
            return
        t = pt if pt is not None else self.ty(arg)
        if t is None or t[0] != "ptr" or points_to_const(t):
            return
        if (_element(t[1]) or ("unknown",))[0] == "rec":
            return
        self._site("A", st.loc, self.fn.name,
                   f"{callee}'s parameter {i} handed the value of {watched}",
                   subject=f"{callee}({i})")

    def conversion(self, lhs: Ex, rhs: Ex, st: Stmt) -> None:
        lt = self.ty(lhs)
        if lt is None or lt[0] != "ptr":
            return
        src = rhs.kids[0] if rhs.kind == "cast" else rhs
        if rhs.kind in ("bin", "cond", "xexpr", "un"):
            return
        if is_floating(lt[1]):
            self.pointer_from(lt, src, st)
        elif rhs.kind in ("cast", "name", "addr"):
            self.pointer_into(lt, src, st)

    def pointer_into(self, lt: Ty, src: Ex, st: Stmt) -> None:
        """A's second form: a pointer made by a conversion or a copy from a
        pointer to storage holding a floating value, through which bytes that
        are not that value can be stored. It stands for every store through
        it. A load or a call's result makes no conversion.

        Pointer levels the two share are peeled first (`uint64_t **` from
        `double **` is a `uint64_t *` from a `double *`). Then:
        - a pointer to a scalar type that is not floating (`unsigned char *`,
          `uint64_t *`) is a site when the storage holds a floating value;
        - a pointer to an aggregate or to a pointer (`struct W *`,
          `uint8_t **`) is a site when the storage is a floating scalar, or
          an array or vector of them;
        - a pointer to void that is not const is a site when the storage
          holds a floating value. A pointer to const void stores nothing.

        Outside the census: a pointer to an aggregate made from a pointer to another
        aggregate, which would need layouts by offset; and a pointer to an
        aggregate or to a pointer made from an operand, or from storage, the
        census cannot type, which is a call's result or a field load in
        libds's own C, and so the aggregate-to-aggregate case again or no
        floating storage. A pointer to a scalar from either is UNKNOWN."""
        target = _element(lt[1])
        if target is None or src.kind == "num":
            return
        rt = self.ty(src)
        if rt is None:
            if target[0] == "int" or (target[0] == "void" and not points_to_const(lt)):
                self._unknown(st.loc, f"a pointer to {show(target)} from an operand the "
                                      f"census cannot type: {st.text}")
            return
        if rt[0] != "ptr":
            return
        into, storage = target, _element(rt[1])
        into_const = points_to_const(lt)
        while into is not None and storage is not None \
                and into[0] == "ptr" and storage[0] == "ptr":
            into_const = points_to_const(into)
            into, storage = _element(into[1]), _element(storage[1])
        if into is None or storage is None or \
                canon(storage, self.types) == canon(into, self.types):
            return
        if into[0] == "void":
            if into_const:
                return
            hf = holds_float(storage, self.types)
            if hf is None:
                self._unknown(st.loc, f"a pointer to void from {show(rt)}, whose storage the "
                                      f"census cannot type: {st.text}")
                return
        elif into[0] == "int":
            hf = holds_float(storage, self.types)
            if hf is None:
                self._unknown(st.loc, f"a pointer to {show(target)} from {show(rt)}, whose "
                                      f"storage the census cannot type: {st.text}")
                return
        elif into[0] in ("rec", "ptr"):
            hf = is_floating(storage)
        else:
            return
        if hf:
            self._site("A", st.loc, self.fn.name,
                       f"a pointer to {show(target)} from {show(rt)}, which stands for every "
                       f"store through it")

    def pointer_from(self, lt: Ty, src: Ex, st: Stmt) -> None:
        """A pointer to a floating type made from `src`: a C site unless
        `src` points to that type already. A constant is a null pointer."""
        if src.kind == "num":
            return
        rt = self.ty(src)
        if rt is None:
            self._unknown(st.loc, f"a pointer to {show(lt[1])} from an operand the "
                                  f"census cannot type: {st.text}")
            return
        if rt[0] == "ptr" and canon(rt, self.types) == canon(lt, self.types):
            return
        if rt[0] == "ptr" and rt[1][0] == "fn":
            return
        self._site("C", st.loc, self.fn.name, f"{show(lt)} from {show(rt)}")

    def call(self, e: Ex, st: Stmt, lhs: Ex | None) -> None:
        callee = e.a
        if callee in OBJECT_SIZE:
            return
        indirect = self.is_indirect(callee)
        if not indirect:
            self.unit.calls[callee] = self.unit.calls.get(callee, 0) + 1
        if callee in MEMCPY_FAMILY:
            self.copy(e, st)
            return
        if callee in MEMSET_FAMILY:
            return
        if callee.startswith("."):
            # An internal function: the compiler's own operation, no call.
            if lhs is not None and holds_float(self.ty(lhs) or self.ret_of(e),
                                               self.types) is not False:
                self._unknown(st.loc, f"an internal function the census cannot read "
                                      f"with a result that may be floating: {st.text}")
            return
        proto = None if indirect else self.raw.protos.get(callee)
        if proto:
            for arg, pt in zip(e.kids, proto[1]):
                if pt[0] == "ptr" and is_floating(pt[1]):
                    self.pointer_from(pt, arg, st)
        if not indirect and structor_variants(callee) & self.closure_fns():
            for i, arg in enumerate(e.kids):
                pt = proto[1][i] if proto and i < len(proto[1]) else None
                self.handed(callee, i, pt, arg, st)
                self.handed_value(callee, i, pt, arg, st)
            return
        why = []
        if lhs is not None:
            lt = self.ty(lhs) or self.ret_of(e)
            hf = holds_float(lt, self.types)
            if hf is None:
                self._unknown(st.loc, f"the result of {callee}, of a type the census "
                                      f"cannot read: {st.text}")
                return
            if hf:
                why.append(f"returns {show(lt)}")
        for arg in e.kids:
            watched = self.member_value(arg)
            at_ty = self.ty(arg)
            if watched is not None and (at_ty is None or at_ty[0] == "ptr"):
                # A watched member's value handed out of the closure.
                why.append(f"is passed the value of {watched}")
                continue
            at = self.storage(arg)
            if at is None:
                if arg.kind in ("num", "str", "nan"):
                    continue
                self._unknown(st.loc, f"an argument to {callee} the census cannot type "
                                      f"({arg.kind} {arg.a!r}): {st.text}")
                return
            if at[0] == "ptr" and holds_float(at[1], self.types):
                why.append(f"is passed {show(at)}")
        if why:
            name = "(indirect)" if indirect else callee
            self._site("F", st.loc, self.fn.name, f"{name} {' and '.join(why)}",
                       subject=name)

    def handed(self, callee: str, i: int, pt: Ty | None, arg: Ex, st: Stmt) -> None:
        """A's third form: a pointer to storage holding a floating value
        handed to a function of the closure at a parameter that is a pointer
        to void and not const. What the callee writes through it is a fact
        about the callee, so the site is the call's, judged by callee and
        parameter (WRITES_THROUGH). A pointer to const void stores nothing,
        and a parameter of another pointer type is reached only by a
        conversion C writes, judged where it is made."""
        if pt is None or pt[0] != "ptr" or points_to_const(pt) or \
                _element(pt[1]) != ("void",) or arg.kind == "num":
            return
        at = self.storage(arg)
        if at is None:
            self._unknown(st.loc, f"an argument to {callee}'s parameter {i}, a pointer to "
                                  f"void, the census cannot type: {st.text}")
            return
        if at[0] != "ptr":
            return
        storage = _element(at[1])
        hf = holds_float(storage, self.types)
        if hf is None:
            self._unknown(st.loc, f"{callee}'s parameter {i}, a pointer to void, handed "
                                  f"{show(at)}, whose storage the census cannot type: "
                                  f"{st.text}")
            return
        if hf:
            self._site("A", st.loc, self.fn.name,
                       f"{callee}'s parameter {i}, a pointer to void, handed {show(at)}",
                       subject=f"{callee}({i})")

    def storage(self, e: Ex) -> Ty | None:
        """A pointer operand's type, with a pointer to void taken back to the
        storage it was made from (`carried`): `void *v = &d;` then `v`."""
        if e.kind == "cast":
            t = self.ty(e)
            inner = self.storage(e.kids[0])
            if t is not None and t[0] == "ptr" and _element(t[1]) == ("void",) and \
                    inner is not None and inner[0] == "ptr":
                return inner
            return t
        if e.kind == "name":
            n = e.a[:-3] if e.a.endswith("(D)") else e.a
            got = getattr(self, "carried", {}).get(n)
            if got is not None:
                return got
            d = getattr(self, "defs", {}).get(n)
            typing = getattr(self, "typing", set())
            if d is not None and n not in typing:
                t = self.ty(e)
                typing.add(n)
                try:
                    inner = self.storage(d)
                finally:
                    typing.discard(n)
                if t is not None and t[0] == "ptr" and _element(t[1]) == ("void",) and \
                        inner is not None and inner[0] == "ptr":
                    return inner
                return t
        return self.ty(e)

    def carry(self, stmts: list[tuple[Stmt, Scope]]) -> dict[str, Ty]:
        """Each variable of a pointer-to-void type that some assignment in the
        function makes from a pointer to storage holding a floating value,
        with that pointer's type: the storage behind the name, carried to
        each copy and call it reaches. Read over the whole function, so a
        name made so anywhere is carried everywhere."""
        carried: dict[str, Ty] = {}
        self.carried = carried
        # And each name assigned a watched member's value (member_value), and
        # each assigned its address (member_address). A name of a type that
        # is not a pointer (`(uintptr_t) s->p`) holds no value written
        # through.
        self.member_values: dict[str, str] = {}
        self.member_addresses: dict[str, str] = {}
        changed = True
        while changed:
            changed = False
            for st, scope in stmts:
                if st.kind != "assign" or st.lhs is None or st.rhs is None or \
                        st.lhs.kind != "name":
                    continue
                n = st.lhs.a[:-3] if st.lhs.a.endswith("(D)") else st.lhs.a
                self.scope = scope
                lt = self.ty(st.lhs)
                pointer = lt is None or lt[0] == "ptr"
                if pointer and n not in self.member_values:
                    m = self.member_value(st.rhs)
                    if m is not None:
                        self.member_values[n] = m
                        changed = True
                if pointer and n not in self.member_addresses:
                    m = self.member_address(st.rhs)
                    if m is not None:
                        self.member_addresses[n] = m
                        changed = True
                if n in carried:
                    continue
                if lt is None or lt[0] != "ptr" or _element(lt[1]) != ("void",):
                    continue
                rt = self.storage(st.rhs)
                if rt is not None and rt[0] == "ptr" and \
                        holds_float(_element(rt[1]), self.types) is True:
                    carried[n] = rt
                    changed = True
        return carried

    def copy(self, e: Ex, st: Stmt) -> None:
        if len(e.kids) < 2:
            self._unknown(st.loc, f"a copy with fewer than two operands: {st.text}")
            return
        watched = self.member_value(e.kids[0])
        if watched is not None:
            # A copy into a watched member's value: the entry speaking for
            # its readers argues that none writes through it.
            self._site("A", st.loc, self.fn.name,
                       f"{copy_name(e.a)} into the value of {watched}")
            return
        dt, srt = pointee(self.storage(e.kids[0])), pointee(self.storage(e.kids[1]))
        hf = holds_float(dt, self.types)
        if hf is None:
            self._unknown(st.loc, f"a copy into a destination the census cannot type: "
                                  f"{st.text}")
            return
        if not hf:
            return
        if srt is not None and canon(_element(srt), self.types) == \
                canon(_element(dt), self.types):
            return
        self._site("A", st.loc, self.fn.name,
                   f"{copy_name(e.a)} into {show(dt)} from {show(srt)}")


def _names(e: Ex):
    if e.kind == "name":
        yield e.a
    for kid in e.kids:
        if isinstance(kid, Ex):
            yield from _names(kid)


def _copy_source_temps(stmts: list) -> set[str]:
    """The temporaries (`_N`) whose one use is as a copy's source operand."""
    uses: dict[str, int] = {}
    as_source: dict[str, int] = {}
    for st, _ in stmts:
        for part in (st.rhs, st.lhs if st.kind == "assign" and st.lhs is not None
                     and st.lhs.kind != "name" else None):
            if part is None:
                continue
            for n in _names(part):
                uses[n] = uses.get(n, 0) + 1
            if part.kind == "call" and part.a in MEMCPY_FAMILY and len(part.kids) > 1 \
                    and part.kids[1].kind == "name":
                src = part.kids[1].a
                as_source[src] = as_source.get(src, 0) + 1
    return {n for n, k in as_source.items()
            if re.fullmatch(r"_\d+", n) and uses.get(n) == k}


def _size_operand_temps(stmts: list) -> set[str]:
    """The temporaries (`_N`) whose every use is as an object size's
    operand (OBJECT_SIZE): the address in them is no access."""
    uses: dict[str, int] = {}
    as_operand: dict[str, int] = {}
    for st, _ in stmts:
        for part in (st.rhs, st.lhs if st.kind == "assign" and st.lhs is not None
                     and st.lhs.kind != "name" else None):
            if part is None:
                continue
            for n in _names(part):
                uses[n] = uses.get(n, 0) + 1
            if part.kind == "call" and part.a in OBJECT_SIZE:
                for kid in part.kids:
                    if isinstance(kid, Ex) and kid.kind == "name":
                        as_operand[kid.a] = as_operand.get(kid.a, 0) + 1
    return {n for n, k in as_operand.items()
            if re.fullmatch(r"_\d+", n) and uses.get(n) == k}


def _element(t: Ty | None) -> Ty | None:
    """An array's element, at any depth: a copy between arrays of a type and
    objects of it is a copy of that type."""
    while t is not None and t[0] == "arr":
        t = t[1]
    return t


# ── run ──────────────────────────────────────────────────────────────────────

def read_deps(path: Path, cwd: str) -> dict[str, set[str]]:
    """A `-MD` file's prerequisites, by basename."""
    if not path.is_file():
        return {}
    text = path.read_text(encoding="utf-8", errors="replace").replace("\\\n", " ")
    out: dict[str, set[str]] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        for dep in line.split(":", 1)[1].split():
            p = fc._repo_path(dep, cwd)
            out.setdefault(os.path.basename(p), set()).add(p)
    return out


def _without_deps(argv: list[str]) -> list[str]:
    out, skip = [], False
    for a in argv:
        if skip:
            skip = False
        elif a in ("-MF", "-MT", "-MQ"):
            skip = True
        elif a in ("-MD", "-MMD", "-MP", "-M", "-MM"):
            continue
        else:
            out.append(a)
    return out


def is_cxx(unit: dict) -> bool:
    return (fc.source_of(unit["argv"]) or "").endswith((".cc", ".cpp"))


@dataclass
class Dumps:
    raw: str
    gimple: str
    ssa: str
    dwarf: str
    headers: dict[str, set[str]]
    cxx: bool = False


def dump(unit: dict, into: Path) -> Dumps:
    """The unit compiled again with its own argv, to an object with debug
    information that is read and thrown away, writing the three dumps and
    the headers it read."""
    shutil.rmtree(into, ignore_errors=True)
    into.mkdir(parents=True)
    deps, obj = into / "unit.d", into / "unit.o"
    # A C++ unit's functions and namespace-scope names are dumped by their
    # mangled names, identifiers the reader reads; the raw tree gives each
    # decl's as `mngl`.
    asm = "-asmname" if is_cxx(unit) else ""
    cmd = _without_deps(fc._without_output(unit["argv"])) + [
        "-c", "-g", "-o", str(obj), "-fdump-tree-original-raw",
        f"-fdump-tree-gimple-lineno{asm}", f"-fdump-tree-ssa{asm}", "-dumpdir", f"{into}/",
        "-MD", "-MF", str(deps)]
    got = subprocess.run(cmd, cwd=REPO / unit["cwd"], capture_output=True, text=True)
    if got.returncode != 0:
        raise CensusError(f"the census compile failed (rc {got.returncode}): "
                          f"{shlex.join(cmd)}\n{got.stderr[-3000:]}")
    info = subprocess.run(["readelf", "--wide", "--debug-dump=info", str(obj)],
                          capture_output=True, text=True)
    if info.returncode != 0:
        raise CensusError(f"readelf --debug-dump=info {obj} failed:\n{info.stderr[-2000:]}")

    def one(pattern: str) -> str:
        found = sorted(into.glob(pattern))
        if len(found) > 1:
            raise CensusError(f"{unit['step']}: {len(found)} {pattern} dumps, not one")
        return found[0].read_text(encoding="utf-8", errors="replace") if found else ""
    return Dumps(one("*.original"), one("*.gimple"), one("*.ssa"), info.stdout,
                 read_deps(deps, unit["cwd"]), is_cxx(unit))


def shipped_decls(unit: dict, into: Path,
                  shipped: frozenset[str]) -> tuple[list[HostDecl], Types]:
    """Every function the shipped headers declare, and every type they
    define. One file including each shipped header is compiled with `unit`'s
    own argv, gcc's -aux-info writing each prototype it saw with its file
    and line, and with -fno-eliminate-unused-debug-types, so the object's
    debug information holds every type, used or not."""
    shutil.rmtree(into, ignore_errors=True)
    into.mkdir(parents=True)
    src, obj, aux = into / "shipped.c", into / "shipped.o", into / "shipped.aux"
    order = sorted(shipped, key=lambda h: (h != "runtime/include/libds.h", h))
    src.write_text("".join(f'#include "{REPO / h}"\n' for h in order), encoding="utf-8")
    own = fc.source_of(unit["argv"])
    argv = [str(src) if a == own else a for a in unit["argv"]]
    cmd = _without_deps(fc._without_output(argv)) + [
        "-c", "-g", "-fno-eliminate-unused-debug-types", "-o", str(obj), "-aux-info", str(aux)]
    got = subprocess.run(cmd, cwd=REPO / unit["cwd"], capture_output=True, text=True)
    if got.returncode != 0:
        raise CensusError(f"the shipped headers' compile failed (rc {got.returncode}): "
                          f"{shlex.join(cmd)}\n{got.stderr[-3000:]}")
    info = subprocess.run(["readelf", "--wide", "--debug-dump=info", str(obj)],
                          capture_output=True, text=True)
    if info.returncode != 0:
        raise CensusError(f"readelf --debug-dump=info {obj} failed:\n{info.stderr[-2000:]}")
    types = Types()
    read_dwarf(info.stdout, types)
    decls = parse_aux(aux.read_text(encoding="utf-8", errors="replace"), unit["cwd"], shipped)
    if not any(d.file == "runtime/include/libds.h" for d in decls):
        raise CensusError("-aux-info gave no function libds.h declares: the host boundary's "
                          "bound would be empty")
    return decls, types


def host_params(decls: list[HostDecl], types: Types) -> dict[str, list[tuple[str, int, str]]]:
    """The shipped functions' parameters the census judges, by kind:
    `floating` (each must be read by an E site in its definition), `holding`
    (each must have a HOST_PARAMS entry) and `unknown` (each fails the run),
    as (function, index, type)."""
    out: dict[str, list[tuple[str, int, str]]] = {"floating": [], "holding": [], "unknown": []}
    for d in decls:
        for i, p in enumerate(d.params):
            kind = classify_param(p, types)
            if kind != "none":
                out[kind].append((d.name, i, p))
    return out


def read_unit(unit: dict, scratch: Path, closure: set[str],
              shipped: frozenset[str] = frozenset(),
              host_floats: dict[str, set[int]] | None = None) -> Unit:
    tag = re.sub(r"[^A-Za-z0-9_.-]", "_", unit["step"])
    d = dump(unit, scratch / tag)
    src = fc._repo_path(fc.source_of(unit["argv"]), unit["cwd"])
    d.headers.setdefault(os.path.basename(src), set()).add(src)
    if d.gimple.strip() and not d.dwarf.strip():
        raise CensusError(f"{unit['step']} defines functions and its object carries no "
                          f"debug information: the census cannot read a layout")
    got = Reader(d.raw, d.gimple, d.ssa, d.dwarf, unit["cwd"], d.headers, closure,
                 shipped, host_floats or {}, cxx=d.cxx).read()
    for s in got.sites + got.unknown:
        s.units.append(unit["step"])
    return got


# The `nm` that reads the archive: the row's, for a cross row's objects.
NM = ["nm"]


def read_any(unit: dict, scratch: Path, closure: set[str], shipped: frozenset[str],
             host_floats: dict[str, set[int]], families: dict[str, str]) -> Unit:
    """A unit read by its compiler's reader: gcc's here, clang's in
    b2d_clang.py."""
    if fc._family(fc.compiler_of(unit["argv"]), families) == "clang":
        import b2d_clang
        return b2d_clang.read_unit(unit, scratch, closure, shipped, host_floats)
    return read_unit(unit, scratch, closure, shipped, host_floats)


# A C++ name in namespace `ds`, which libds owns, in the Itanium mangling: a
# nested name whose first component is `2ds`; a vtable, VTT, typeinfo or guard
# variable over one (runtime/tests/libds/source/test_exports_ds_prefixed.py's
# IN_DS); or an entity local to a function so named (`_ZZ`), a lambda's call
# operator among them.
IN_DS = re.compile(r"^_Z(?:T[VTIS]|GVZ|Z)?N[rVKRO]*2ds\d")
# The vendored C++ libraries libds compiles with their namespace renamed into
# `ds` (libds.build's float_text rows, mercury.build's MercuryCxx row): a
# symbol still in one is a unit compiled without its rename.
RENAMED = re.compile(r"^_Z(?:T[VTIS]|GVZ|Z)?N[rVKRO]*(?:10fast_float|3jkj)\d")
WEAK = "Ww"


def archive_names(*paths: str) -> list[tuple[str, str]]:
    """(symbol, nm kind) for each definition in an archive or a set of
    objects."""
    got = subprocess.run([NM[0], "--defined-only", *(str(REPO / p) for p in paths)],
                         capture_output=True, text=True)
    if got.returncode != 0:
        raise CensusError(f"nm --defined-only {' '.join(paths)} failed:\n"
                          f"{got.stderr[-2000:]}")
    out = []
    for line in got.stdout.splitlines():
        parts = line.split()
        if len(parts) == 3:
            out.append((parts[2], parts[1]))
    return out


def closure_of(defs: list[tuple[str, str]], what: str) -> tuple[set[str], set[str]]:
    """The functions of the closure, and the initialized data. A weak
    definition is libds's only in namespace `ds`: any other, a C one
    included, is replaced at an integrator's link by the integrator's
    definition of the name, so a call to it is a call out of the closure,
    and an object so defined is not libds's data (weak_foreign_data)."""
    fns, data = set(), set()
    for sym, kind in defs:
        if kind in "Tti" or (kind in WEAK and IN_DS.match(sym)):
            fns.add(sym)
        elif kind in "DdRr" or (kind in "Vv" and IN_DS.match(sym)):
            data.add(sym)
    if not fns:
        raise CensusError(f"nm read no function in {what}: the closure would be "
                          f"empty, and every call would read as one out of it")
    return fns, data


def weak_foreign_data(defs: list[tuple[str, str]]) -> set[str]:
    """The weak objects outside namespace `ds`: an integrator's definition of
    the name replaces each at link, so its value is not libds's."""
    return {sym for sym, kind in defs if kind in "Vv" and not IN_DS.match(sym)}


def foreign_data_unknown(globals_float: dict[str, bool | None], foreign: set[str]
                         ) -> list[Site]:
    """Each weak object outside namespace `ds` a unit read names that may
    hold a floating value: UNKNOWN, since what it holds is whatever an
    integrator's definition put there."""
    return [Site("?", "?", 0, 0, "<file scope>",
                 f"the global {name}, a weak object outside namespace ds, which an "
                 f"integrator's definition of the name replaces at link, and which may hold "
                 f"a floating value")
            for name, hf in sorted(globals_float.items()) if name in foreign and hf is not False]


def archive_symbols(*paths: str) -> tuple[set[str], set[str]]:
    """The functions of an archive's closure, or a set of objects', and its
    initialized data."""
    return closure_of(archive_names(*paths), " ".join(paths))


def unrenamed(defs: list[tuple[str, str]]) -> list[str]:
    """The definitions in a vendored namespace libds renames into `ds`."""
    return sorted({sym for sym, _ in defs if RENAMED.match(sym)})


def weak_stood_on(defs: list[tuple[str, str]], tabs: tuple[tuple[str, dict], ...]
                  ) -> list[str]:
    """Each entry whose callers name a weak definition outside namespace `ds`:
    an argument that stands on a function an integrator's link can replace."""
    weak = {sym for sym, kind in defs if kind in WEAK and not IN_DS.match(sym)}
    return [f"{name}[{key!r}] stands on {fn}, a weak definition outside namespace ds, "
            f"which an integrator's definition of the name replaces at link"
            for name, table in tabs for key, e in table.items()
            for fn, _ in e.callers if fn in weak]


def unrenamed_fixture(units: list[dict], into: Path) -> list[str]:
    """The fast_float unit compiled again without its rename, and its
    definitions in an unrenamed namespace: the negative fixture of the
    namespace check, compiled on every run."""
    for u in units:
        if fc._repo_path(fc.source_of(u["argv"]), u["cwd"]) != _FPARSE:
            continue
        shutil.rmtree(into, ignore_errors=True)
        into.mkdir(parents=True)
        obj = into / "unrenamed.o"
        cmd = [a for a in _without_deps(fc._without_output(u["argv"]))
               if not a.startswith("-Dfast_float=")] + ["-c", "-o", str(obj)]
        got = subprocess.run(cmd, cwd=REPO / u["cwd"], capture_output=True, text=True)
        if got.returncode != 0:
            raise CensusError(f"the unrenamed fast_float unit did not compile "
                              f"(rc {got.returncode}): {shlex.join(cmd)}\n{got.stderr[-3000:]}")
        return unrenamed(archive_names(str(obj)))
    raise CensusError(f"the plan compiles no {_FPARSE}: the namespace check has no "
                      f"negative fixture")


def mercury_objects(units: list[dict]) -> list[str]:
    """The object `mmc --make` leaves for each runtime module, under
    `Mercury/os/` beside its generated C: the closure of a Mercury run."""
    out = []
    for u in units:
        src = fc.source_of(u["argv"]) or ""
        obj = Path(u["cwd"]) / "Mercury" / "os" / f"{Path(src).stem}.o"
        if not (REPO / obj).is_file():
            raise CensusError(f"{u['step']}: `mmc --make` left no {obj}, so the census "
                              f"cannot tell which functions the runtime defines")
        out.append(str(obj))
    return out


# The library's modules that make a value of a type from its type
# information, so a term they hand back may hold a float no F site made.
CONSTRUCTING = frozenset({"construct", "deconstruct", "univ", "type_desc"})
# A function of the planted fragment no library defines.
NOWHERE = "mercury__b2d_planted__nowhere_0_p_0"


def archive_members(text: str) -> dict[str, str]:
    """`nm --defined-only` of an archive: each function it defines with
    external linkage, by its name, with the stem of the member that defines
    it. A local function is no member's to another object's call."""
    out: dict[str, str] = {}
    member = ""
    for line in text.splitlines():
        s = line.strip()
        if s.endswith(":") and " " not in s:
            member = Path(s[:-1].split("[")[-1].rstrip("]")).stem
            continue
        parts = s.split()
        if len(parts) == 3 and parts[1] in "TWi" and member:
            out.setdefault(parts[2], member)
    return out


def mercury_library(link: dict) -> dict[str, str]:
    """Every function Mercury's installed library defines, by its C name,
    with the module whose object defines it: libmer_std.a and libmer_rt.a of
    the installation the census reads its headers from (`_MINC`), in the
    grade `mmc` builds the link in."""
    mmc, options = link["argv"][0], fc.mercury_options(link["argv"])
    got = subprocess.run([mmc, *options, "--output-grade-string"], cwd=REPO / link["cwd"],
                         capture_output=True, text=True)
    if got.returncode != 0 or not got.stdout.strip():
        raise CensusError(f"{mmc} --output-grade-string failed (rc {got.returncode}):\n"
                          f"{got.stderr[-2000:]}")
    lib_dir = Path(_MINC).parent / "lib" / got.stdout.strip()
    out: dict[str, str] = {}
    for name in ("libmer_std.a", "libmer_rt.a"):
        path = lib_dir / name
        got = subprocess.run([NM[0], "--defined-only", str(path)], capture_output=True,
                             text=True)
        if got.returncode != 0:
            raise CensusError(f"nm --defined-only {path} failed:\n{got.stderr[-2000:]}")
        for sym, member in archive_members(got.stdout).items():
            out.setdefault(sym, member)
    if not any(m in CONSTRUCTING for m in out.values()):
        raise CensusError(f"{lib_dir}'s libraries define nothing of "
                          f"{', '.join(sorted(CONSTRUCTING))}: the module of a callee "
                          f"cannot be read from them")
    return out


def library_refusals(calls: dict[str, int], named: dict[str, int], closure: set[str],
                     library: dict[str, str]) -> list[str]:
    """What breaks the bound MR_Float_Word's argument rests on, by name: a
    call out of the closure into a module that makes a value from type
    information, whatever the callee's name (a `foreign_proc` body inlined
    from a `.opt` file calls the library's C functions directly); a
    private_builtin unsafe cast the C calls rather than inlines; a call to a
    Mercury procedure out of the closure that no library module defines (a
    C callee no module defines is the C library's, F's); and a function of
    the library named outside a call, a closure the code generator does not
    wrap."""
    out = []
    for fn in sorted(calls):
        if fn in closure:
            continue
        mod = library.get(fn)
        if mod is None:
            if fn.startswith("mercury__"):
                out.append(f"{fn}: a call the census cannot resolve to a module of "
                           f"Mercury's library")
        elif mod in CONSTRUCTING:
            out.append(f"{fn}: a call into {mod}, which makes a value of a type from its "
                       f"type information")
        elif mod == "private_builtin" and fn.startswith("mercury__private_builtin__unsafe"):
            out.append(f"{fn}: a private_builtin unsafe cast, called and not inlined")
    for fn in sorted(named):
        if fn not in closure and (fn.startswith("mercury__") or fn in library):
            out.append(f"{fn}: a procedure of Mercury's library named outside a call")
    return out


def library_c_maker(library: dict[str, str]) -> str | None:
    """A function of construct, deconstruct, univ or type_desc not named as
    a Mercury procedure (`mercury__…`), the first by name; None where the
    four define none."""
    got = sorted(s for s, m in library.items()
                 if m in CONSTRUCTING and not s.startswith("mercury__"))
    return got[0] if got else None


def library_fixture(unit: dict, library: dict[str, str], into: Path, closure: set[str]
                    ) -> tuple[list[str], str | None]:
    """The negative fixture of library_refusals, written from the installed
    library on every run and read as a module of the runtime is: a call
    into `construct`, a call to a name no library defines, a library
    procedure named without being called, and a call to a function of the
    four modules not named `mercury__…` (library_c_maker) where they define
    one. Its refusals, one for each, and that function."""
    def first(module: str) -> str:
        got = sorted(s for s, m in library.items() if m == module and s.startswith("mercury__"))
        if not got:
            raise CensusError(f"Mercury's library defines no procedure of {module}: the "
                              f"library check has no negative fixture")
        return got[0]
    construct, listed = first("construct"), first("list")
    maker = library_c_maker(library)
    into.mkdir(parents=True, exist_ok=True)
    src = into / "b2d_planted_mercury.c"
    decl = f"extern void {maker}(void);\n" if maker else ""
    call = f"    {maker}();\n" if maker else ""
    src.write_text(f"extern void {construct}(void);\nextern void {NOWHERE}(void);\n"
                   f"extern void {listed}(void);\n{decl}void (*b2d_planted_named)(void);\n"
                   f"void b2d_planted_mercury(void)\n{{\n    {construct}();\n"
                   f"    {NOWHERE}();\n{call}    b2d_planted_named = {listed};\n}}\n",
                   encoding="utf-8")
    old = fc.source_of(unit["argv"])
    rel = os.path.relpath(src, REPO / unit["cwd"])
    plant = {**unit, "step": "negative-fixture-mercury",
             "argv": [rel if a == old else a for a in unit["argv"]]}
    got = read_unit(plant, into / "dumps", closure)
    return library_refusals(got.calls, got.named, closure, library), maker


def library_fixture_refused(refused: list[str], maker: str | None = None) -> bool:
    """The planted fragment yields its refusals and no other: its three, and
    a fourth for the call to `maker` where the library defines one."""
    mercury_maker = sum(r.startswith("mercury__") and ": a call into construct" in r
                        for r in refused)
    c_maker = sum(bool(maker) and r.startswith(f"{maker}: a call into ") for r in refused)
    return len(refused) == 3 + bool(maker) and mercury_maker == 1 \
        and c_maker == bool(maker) \
        and sum(r.startswith(NOWHERE + ":") for r in refused) == 1 \
        and sum(r.endswith("named outside a call") for r in refused) == 1


def merge(sites: list[Site]) -> list[Site]:
    by: dict[tuple, Site] = {}
    for s in sites:
        if s.key in by:
            by[s.key].units.extend(u for u in s.units if u not in by[s.key].units)
        else:
            by[s.key] = s
    return sorted(by.values(), key=lambda s: (s.category, s.file, s.line, s.col, s.detail))


def site_text(s: Site) -> str:
    return fc.source_text(fc.Site(s.file, s.line, s.col, s.function, ""))


@dataclass
class Verdict:
    mapped: list[tuple[Site, str]] = field(default_factory=list)
    undeclared: list[Site] = field(default_factory=list)
    stale: list[str] = field(default_factory=list)
    miscounted: list[str] = field(default_factory=list)
    gone: list[str] = field(default_factory=list)
    bad: list[str] = field(default_factory=list)


def tables() -> tuple[tuple[str, dict], ...]:
    """Every table of entries, by its name, as the module holds it now."""
    return (("SITES", SITES), ("UNIONS", UNIONS), ("TRANSFERS", TRANSFERS),
            ("HOST_UNIONS", HOST_UNIONS), ("HOST_PARAMS", HOST_PARAMS),
            ("CALLEES", CALLEES), ("WRITES_THROUGH", WRITES_THROUGH),
            ("WIRE_DECODED_BY_LIBDS", WIRE_DECODED_BY_LIBDS))


# The planted file's watched member: a `void *` the census follows, so a
# write through its value is seen to be refused (PLANTED_SITES).
PLANTED_MEMBER = "ds_b2d_planted_box.v"


def watched_members() -> set[str]:
    """The members whose readers an entry names, `record.member`, and the
    planted file's. An entry that speaks for a member's readers argues that
    none of them writes through its value, so each reader's writes through
    it are sites no entry covers. The value is followed through a pointer
    conversion, a pointer plus or minus an offset, a conditional, a read
    through the member's address and a local it is assigned to
    (`member_value`). A copy into it, a store through it (other than to an
    aggregate through a pointer of the aggregate's own type, the header's
    bound), the value stored in an object that is not a local, and the value
    handed to a function of the closure at a pointer parameter that is not
    const and not to an aggregate (judged by callee and parameter,
    WRITES_THROUGH), are A sites; handed out of the closure it is F. The
    header's "What it leaves out" names what is not read."""
    return {e.member for _, table in tables() for e in table.values() if e.member} | \
        {PLANTED_MEMBER}


def host_unread(sites: list[Site], params: dict[str, list[tuple[str, int, str]]]) -> list[str]:
    """E's bound, derived from the shipped headers: each floating parameter
    is read by an E site in its function's definition; each floating-holding
    one has a HOST_PARAMS entry, and each entry names one; none is unknown."""
    bad = []
    read = {s.function for s in sites if s.category == "E" and s.subject.endswith(")")}
    for fn, i, ty in params.get("floating", []):
        if fn not in read:
            bad.append(f"{fn}'s floating parameter {i} ({ty}): no E site reads it, so its "
                       f"definition was not read")
    holding = {(fn, i) for fn, i, _ in params.get("holding", [])}
    for fn, i, ty in params.get("holding", []):
        if (fn, i) not in HOST_PARAMS:
            bad.append(f"{fn}'s parameter {i} ({ty}) holds a floating value, and "
                       f"HOST_PARAMS has no entry for it")
    for key in HOST_PARAMS:
        if key not in holding:
            bad.append(f"HOST_PARAMS names {key[0]}'s parameter {key[1]}, which no shipped "
                       f"header declares as holding a floating value")
    for fn, i, ty in params.get("unknown", []):
        bad.append(f"{fn}'s parameter {i} ({ty}), a type the census cannot read")
    return bad


def check_tables() -> list[str]:
    """Each entry's disposition is one of the eleven, an `Operation` callee
    is one part 2 covers, one whose source the census reads, or one that
    reduces to operations parts 1 and 2 cover, and every count is at least
    one, but a CALLEES entry for any call's, which keeps none. A pin is a
    sha256, and a SITES entry for a site in a vendored file VENDORED does not
    judge whole pins that file."""
    import helper_check
    import testfloat_check
    reducible = ({f.name for f in testfloat_check.FUNCTIONS} | helper_check.COVERED
                 | CONSTANTS)
    bad = []
    for name, table in tables():
        for key, e in table.items():
            if e.disposition not in DISPOSITIONS:
                bad.append(f"{name}[{key!r}]: {e.disposition!r} is none of the "
                           f"nine sources, `carried` or `no operand`")
            if e.any_call:
                if name not in ("CALLEES", "WRITES_THROUGH") or e.count or e.stores or \
                        e.counts_on:
                    bad.append(f"{name}[{key!r}]: an entry for any call is a CALLEES or "
                               f"WRITES_THROUGH entry, and keeps no count")
            elif e.count < 0 or e.stores < 0 or (e.count + e.stores) < 1:
                bad.append(f"{name}[{key!r}]: an entry for no site")
            if not e.argument.strip():
                bad.append(f"{name}[{key!r}]: no argument")
            if any(m not in MACHINES for m in e.on):
                bad.append(f"{name}[{key!r}]: holds on a machine not in MACHINES")
            if any(not re.fullmatch(r"[0-9a-f]{64}", sha) for _, sha in e.pins):
                bad.append(f"{name}[{key!r}]: a pin that is no sha256")
            if any(m not in MACHINES or n < 0 or s < 0 or n + s < 1 for m, n, s in e.counts_on):
                bad.append(f"{name}[{key!r}]: counts on a machine not in MACHINES, or for "
                           f"no site")
            if e.judged_in and not ((REPO / e.judged_in).is_file()
                                    and (in_read_set(e.judged_in)
                                         or in_vendored(e.judged_in))):
                bad.append(f"{name}[{key!r}]: judged in {e.judged_in}, which is no source "
                           f"the census reads")
            for r in e.reduces_to:
                if r not in reducible:
                    bad.append(f"{name}[{key!r}]: reduces to {r}, which is none of part "
                               f"1's functions, part 2's COVERED or CONSTANTS")
            if e.reduces_to and e.disposition != "Operation":
                bad.append(f"{name}[{key!r}]: reduces to operations and is no Operation")
            if bool(e.member) != bool(e.readers) or (e.member and "." not in e.member):
                bad.append(f"{name}[{key!r}]: a member is named with its readers, as "
                           f"`record.member`, or neither is")
    for callee, e in CALLEES.items():
        library = callee.removeprefix("__builtin_")
        if e.disposition == "Operation" and callee not in OPEN_CODED and \
                library not in helper_check.COVERED and not e.judged_in and \
                not e.reduces_to:
            bad.append(f"CALLEES[{callee!r}]: an Operation part 2 does not cover "
                       f"(scripts/release/helper_check.py's COVERED), as itself or as "
                       f"the library function its builtin names, not OPEN_CODED, judged "
                       f"in no source the census reads, and reduced to no operation")
    for key, e in SITES.items():
        if key[0] not in READ_CATEGORIES or key[0] in "BE":
            bad.append(f"SITES[{key!r}]: category {key[0]} is not one SITES keys")
        if key[1].startswith(VENDOR_ROOT) and not in_vendored(key[1]) and \
                key[1] not in {path for path, _ in e.pins}:
            bad.append(f"SITES[{key!r}]: a site in a vendored file VENDORED does not judge "
                       f"whole, and the entry does not pin the file")
    for key, e in UNIONS.items():
        fns = [(f, fn) for f, fn, _, _ in e.functions]
        if not fns:
            bad.append(f"UNIONS[{key!r}]: no function: a union's reads and stores are "
                       f"counted by the function they are in")
        elif len(set(fns)) != len(fns):
            bad.append(f"UNIONS[{key!r}]: a function named twice")
        elif (sum(r for *_, r, _ in e.functions), sum(s for *_, s in e.functions)) != \
                (e.count, e.stores):
            bad.append(f"UNIONS[{key!r}]: its functions' reads and stores do not add up to "
                       f"its {e.count} and {e.stores}")
    return bad


def wire_unread(sites: list[Site], fields: list[tuple[str, str, str]]) -> list[str]:
    """D's bound: every floating field of proto/ is read by a D site, or is
    one libds decodes with its own reader, and not both."""
    read = {s.subject for s in sites if s.category == "D" and s.direction == "read"}
    named = {(m, f) for _, m, f in fields}
    bad = []
    for stem, msg, fld in fields:
        own = (msg, fld) in WIRE_DECODED_BY_LIBDS
        if own and f"{msg}.{fld}" in read:
            bad.append(f"WIRE_DECODED_BY_LIBDS names {msg}.{fld} as decoded by libds's own "
                       f"reader, and a D site reads it from a protobuf-c struct")
        elif not own and f"{msg}.{fld}" not in read:
            bad.append(f"proto/{stem}.proto's floating field {msg}.{fld}: no D site reads "
                       f"it, and WIRE_DECODED_BY_LIBDS does not name it")
    for key in WIRE_DECODED_BY_LIBDS:
        if key not in named:
            bad.append(f"WIRE_DECODED_BY_LIBDS names {key[0]}.{key[1]}, which is no floating "
                       f"field of proto/")
    return bad


def check_vendored() -> list[str]:
    """Each VENDORED entry's counts are of the categories it judges, its
    disposition is one of the eleven, and it has an argument."""
    bad = []
    for path, e in VENDORED.items():
        if not in_vendored(path):
            bad.append(f"VENDORED[{path!r}]: not in a vendored set ({', '.join(VENDORED_SETS)})")
        if e.disposition not in DISPOSITIONS:
            bad.append(f"VENDORED[{path!r}]: {e.disposition!r} is none of the nine sources, "
                       f"`carried` or `no operand`")
        if set(e.counts) != set(MACHINES):
            bad.append(f"VENDORED[{path!r}]: counts for {', '.join(sorted(e.counts))}, "
                       f"not for each of {', '.join(MACHINES)}")
        for machine, counts in e.counts.items():
            if counts is None:
                continue
            if any(c not in VENDORED_CATEGORIES for c in counts):
                bad.append(f"VENDORED[{path!r}][{machine!r}]: counts are by category, of "
                           f"{VENDORED_CATEGORIES}")
            if any(n < 1 for n in counts.values()):
                bad.append(f"VENDORED[{path!r}][{machine!r}]: a count below one; a category "
                           f"with no site is left out")
        if not e.argument.strip() or any(not why.strip() for _, why in e.nans):
            bad.append(f"VENDORED[{path!r}]: no argument")
    return bad


def judge_vendored(sites: list[Site], read_files: set[str], v: Verdict) -> list[Site]:
    """The vendored files' sites of VENDORED_CATEGORIES, judged by file; the
    other sites, for the other tables."""
    rest: list[Site] = []
    seen: dict[str, dict[str, int]] = {}
    for s in sites:
        if s.category not in VENDORED_CATEGORIES or not in_vendored(s.file):
            rest.append(s)
            continue
        e = VENDORED.get(s.file)
        if e is None or (s.category == "G" and site_text(s) not in {t for t, _ in e.nans}):
            v.undeclared.append(s)
            continue
        got = seen.setdefault(s.file, {})
        got[s.category] = got.get(s.category, 0) + 1
        v.mapped.append((s, e.disposition))
    for path, e in VENDORED.items():
        elsewhere = e.counts.get(TARGET[0], {}) is None
        if path not in read_files:
            if not elsewhere:
                v.stale.append(f"VENDORED names {path}, which no unit the run read compiles")
            continue
        if elsewhere:
            v.bad.append(f"VENDORED[{path!r}]: a unit the run read compiles it, and its entry "
                         f"says {TARGET[0]} compiles another in its place")
            continue
        digest = file_sha256(path)
        if digest != e.sha256:
            v.bad.append(f"VENDORED[{path!r}]: the file's sha256 is {digest or 'unreadable'}, "
                         f"not its entry's {e.sha256}: its pin moved, which re-opens the entry")
        machine = TARGET[0]
        got = seen.get(path, {})
        if machine not in e.counts:
            read = ", ".join(f"{c} {got[c]}" for c in VENDORED_CATEGORIES if c in got)
            v.bad.append(f"VENDORED[{path!r}]: no counts for this machine, {machine} "
                         f"(the run read {read or 'no site'})")
            continue
        want = e.counts[machine]
        for c in VENDORED_CATEGORIES:
            if got.get(c, 0) != want.get(c, 0):
                v.miscounted.append(f"VENDORED[{path!r}] covers {want.get(c, 0)} {c} site(s), "
                                    f"and {got.get(c, 0)} were read")
        lines = [x.strip() for x in (REPO / path).read_text(encoding="utf-8").splitlines()] \
            if (REPO / path).is_file() else []
        for text, _ in e.nans:
            if text not in lines:
                v.gone.append(f"VENDORED[{path!r}] names {text!r}, which is no longer in it")
    v.bad += check_vendored()
    return rest


def judge(sites: list[Site], read_files: set[str], calls: dict[str, int],
          member_reads: set[tuple[str, str, str]] | frozenset = frozenset()) -> Verdict:
    v = Verdict()
    seen_sites: dict[tuple, int] = {}
    seen_unions: dict[str, list[int]] = {}
    seen_host: dict[tuple[str, str, str], list[int]] = {}
    seen_callees: dict[str, int] = {}
    seen_writes: dict[tuple[str, int], int] = {}
    writes = {f"{c}({i})": (c, i) for c, i in WRITES_THROUGH}
    seen_ufn: dict[tuple[str, str, str], list[int]] = {}
    # A transfer union's reads and stores, by the place each was read at.
    seen_transfers: dict[str, dict[tuple[str, int, int, str], list[int]]] = {}
    for s in judge_vendored(sites, read_files, v):
        if s.category == "B" and s.subject in UNIONS:
            e = UNIONS[s.subject]
            if (s.file, s.function) not in {(f, fn) for f, fn, _, _ in e.functions}:
                # A read or a store in a function the union's argument was
                # not made for.
                v.undeclared.append(s)
                continue
            seen_unions.setdefault(s.subject, [0, 0])[s.direction == "store"] += 1
            seen_ufn.setdefault((s.subject, s.file, s.function), [0, 0])[
                s.direction == "store"] += 1
            v.mapped.append((s, e.disposition))
            continue
        if s.category == "B" and s.subject in TRANSFERS:
            seen_transfers.setdefault(s.subject, {}).setdefault(
                (s.file, s.line, s.col, s.function), [0, 0])[s.direction == "store"] += 1
            v.mapped.append((s, TRANSFERS[s.subject].disposition))
            continue
        host = (s.subject, s.file, s.function)
        if s.category == "E" and host in HOST_UNIONS and holds_here(HOST_UNIONS[host]):
            seen_host.setdefault(host, [0, 0])[s.direction == "store"] += 1
            v.mapped.append((s, HOST_UNIONS[host].disposition))
            continue
        if s.category == "F" and s.subject in CALLEES and holds_here(CALLEES[s.subject]):
            seen_callees[s.subject] = seen_callees.get(s.subject, 0) + 1
            v.mapped.append((s, CALLEES[s.subject].disposition))
            continue
        if s.category == "A" and s.subject in writes and \
                holds_here(WRITES_THROUGH[writes[s.subject]]):
            seen_writes[writes[s.subject]] = seen_writes.get(writes[s.subject], 0) + 1
            v.mapped.append((s, WRITES_THROUGH[writes[s.subject]].disposition))
            continue
        if s.category == "A" and s.subject:
            # A pointer handed to a function of the closure is judged by
            # callee and parameter, never by line.
            v.undeclared.append(s)
            continue
        key = (s.category, s.file, site_text(s))
        if s.category not in "BE" and key in SITES and holds_here(SITES[key]):
            seen_sites[key] = seen_sites.get(key, 0) + 1
            v.mapped.append((s, SITES[key].disposition))
            continue
        v.undeclared.append(s)
    for key, e in SITES.items():
        if not holds_here(e):
            continue
        got = seen_sites.get(key, 0)
        if got == 0 and key[1] in read_files:
            v.stale.append(f"SITES names {key[0]} at {key[1]}: {key[2]!r}, which the run "
                           f"read and no site matches")
        elif got and got != counts_here(e)[0]:
            v.miscounted.append(f"SITES[{key!r}] covers {counts_here(e)[0]} site(s), and "
                                f"{got} match")
    for key, e in TRANSFERS.items():
        # The entry's count and stores are one transfer's form, its reads and
        # stores at one place: every place has it some whole number of times,
        # and how many places there are is no part of the argument.
        places = seen_transfers.get(key, {})
        if not places:
            v.stale.append(f"TRANSFERS names {key}, and no site of it was read")
        for (file, line, col, fn), (reads, stores) in sorted(places.items()):
            if reads * e.stores != stores * e.count:
                v.miscounted.append(f"TRANSFERS[{key!r}] is {e.count} read(s) and "
                                    f"{e.stores} store(s) at one place, and {file}:{line}:"
                                    f"{col} in {fn} has {reads} and {stores}")
    for key, e in UNIONS.items():
        reads, stores = seen_unions.get(key, [0, 0])
        if reads == 0 and stores == 0:
            v.stale.append(f"UNIONS names {key}, and no site of it was read")
        elif (reads, stores) != (e.count, e.stores):
            v.miscounted.append(f"UNIONS[{key!r}] covers {e.count} read(s) and {e.stores} "
                                f"store(s), and {reads} and {stores} were read")
        for f, fn, r, st in e.functions:
            got = seen_ufn.get((key, f, fn), [0, 0])
            if got == [0, 0]:
                v.stale.append(f"UNIONS[{key!r}] names {fn} ({f}), in which no site of it "
                               f"was read")
            elif tuple(got) != (r, st):
                v.miscounted.append(f"UNIONS[{key!r}] covers {r} read(s) and {st} store(s) "
                                    f"in {fn} ({f}), and {got[0]} and {got[1]} were read")
    for key, e in HOST_UNIONS.items():
        if not holds_here(e):
            continue
        reads, stores = seen_host.get(key, [0, 0])
        if reads == 0 and stores == 0:
            if key[1] in read_files:
                v.stale.append(f"HOST_UNIONS names {key[0]} in {key[2]} ({key[1]}), which "
                               f"the run read and in which no site of it was found")
        elif (reads, stores) != counts_here(e):
            want = counts_here(e)
            v.miscounted.append(f"HOST_UNIONS[{key!r}] covers {want[0]} read(s) and "
                                f"{want[1]} store(s), and {reads} and {stores} were read")
    for key, e in CALLEES.items():
        if not holds_here(e):
            continue
        got = seen_callees.get(key, 0)
        if got == 0:
            v.stale.append(f"CALLEES names {key}, and no call to it was read")
        elif not e.any_call and got != counts_here(e)[0]:
            v.miscounted.append(f"CALLEES[{key!r}] covers {counts_here(e)[0]} call(s), and "
                                f"{got} were read")
    for key, e in WRITES_THROUGH.items():
        if not holds_here(e):
            continue
        got = seen_writes.get(key, 0)
        if got == 0:
            v.stale.append(f"WRITES_THROUGH names {key[0]}'s parameter {key[1]}, and no call "
                           f"handing it floating storage was read")
        elif not e.any_call and got != counts_here(e)[0]:
            v.miscounted.append(f"WRITES_THROUGH[{key!r}] covers {counts_here(e)[0]} "
                                f"site(s), and {got} were read")
    for name, table in tables():
        for key, e in table.items():
            if not e.member or not holds_here(e):
                continue
            # The member's readers, by function: the argument is about each.
            got = {(f, fn) for m, f, fn in member_reads if m == e.member}
            want = set(e.readers)
            for f, fn in sorted(got - want):
                v.miscounted.append(f"{name}[{key!r}] speaks for {e.member}'s readers, and "
                                    f"{fn} ({f}) reads it too")
            for f, fn in sorted(want - got):
                if f in read_files:
                    v.stale.append(f"{name}[{key!r}] names {fn} ({f}) as a reader of "
                                   f"{e.member}, and the run read no read of it there")
    for name, table in tables():
        for key, e in table.items():
            if not holds_here(e):
                continue
            # A function whose callers the argument stands on: one more call
            # in the closure is one the argument was not made for. A site in
            # a file no unit the run read compiles is not judged here.
            if name == "SITES" and key[1] not in read_files:
                continue
            for fn, n in e.callers:
                if calls.get(fn, 0) != n:
                    v.miscounted.append(f"{name}[{key!r}] stands on {fn} having {n} "
                                        f"call(s) in the closure, and it has "
                                        f"{calls.get(fn, 0)}")
            for path, text in e.stands_on:
                p = REPO / path
                lines = ([x.strip() for x in p.read_text(encoding="utf-8").splitlines()]
                         if p.is_file() else [])
                if text not in lines:
                    v.gone.append(f"{name}[{key!r}] stands on {path}: {text!r}, which "
                                  f"is no longer in it")
            for path, sha in e.pins:
                got = file_sha256(path)
                if got != sha:
                    v.gone.append(f"{name}[{key!r}] stands on {path} at sha256 {sha}, and "
                                  f"the file is {('at ' + got) if got else 'not in the tree'}")
    v.bad += check_tables()
    return v


def planted_refused(planted: list[Site]) -> bool:
    """The negative fixture is seen: the planted file yields exactly its
    sites (PLANTED_SITES), none with an entry."""
    got = sorted((s.category, s.direction, site_text(s)) for s in planted
                 if s.file == PLANTED)
    if len(planted) != len(PLANTED_SITES) or set(got) != PLANTED_SITES or \
            len(got) != len(PLANTED_SITES):
        return False
    v = judge(planted, set(), {})
    return len(v.undeclared) == len(PLANTED_SITES)


def planted_unit(units: list[dict], includes: tuple[str, ...] = ()) -> dict:
    """The first C unit's compile, of the planted file, with `includes`, the
    repository's directories, searched first: the libds headers it plants
    D's and E's sites in, for a run whose own units do not search them."""
    for u in units:
        src = fc.source_of(u["argv"])
        if src and src.endswith(".c"):
            rel = os.path.relpath(REPO / PLANTED, REPO / u["cwd"])
            argv = [rel if a == src else a for a in u["argv"]]
            extra = [f"-I{os.path.relpath(REPO / d, REPO / u['cwd'])}" for d in includes]
            return {**u, "step": "negative-fixture", "argv": argv[:1] + extra + argv[1:]}
    raise CensusError("the archive compiles no C unit to plant the fixture in")


# The libds headers the planted file includes, for a Mercury run, whose
# generated C searches none of them.
PLANTED_INCLUDES = ("runtime/include", "runtime/src/libds", "runtime/src/libds/rfcs")


def in_read_set(path: str) -> bool:
    return any(path.startswith(p) and path.endswith((".c", ".cc"))
               for ps in READ_SETS.values() for p in ps)


def partition(units: list[dict], mercury: bool, families: dict[str, str]
              ) -> tuple[list[tuple[dict, str]], list[tuple[str, str]]]:
    """The plan's units this census reads, each with its source, and the ones
    it does not, each source with why: it is outside READ_SETS, or its
    compiler is neither gcc nor clang. A Mercury run's units are the runtime's
    generated C, whatever their paths."""
    read: list[tuple[dict, str]] = []
    unread: list[tuple[str, str]] = []
    for u in units:
        src = fc._repo_path(fc.source_of(u["argv"]), u["cwd"])
        cc = fc.compiler_of(u["argv"])
        fam = fc._family(cc, families)
        if not (mercury or in_read_set(src)):
            unread.append((src, "outside the source sets this census reads"))
        elif fam not in ("gcc", "clang"):
            unread.append((src, f"compiled by {cc}, which is {fam}: the census reads "
                                f"gcc's and clang's units and no other compiler's"))
        else:
            read.append((u, src))
    return read, unread


def missing_sets(read: list[tuple[dict, str]], mercury: bool) -> list[str]:
    """The source sets of the bound, f2u_census.py's ARCHIVE_SCOPE, of which
    the run read no unit. A Mercury run's bound is the runtime's modules,
    which `fc.mercury_units` holds whole."""
    if mercury:
        return []
    return fc.missing_sets({src for _, src in read}, fc.ARCHIVE_SCOPE)


def refusals(blind: bool, v: Verdict, unknown: list[Site], unaccounted: list[str],
             unread: list[tuple[str, str]], missing: list[str]) -> list[str]:
    """Why a run fails, a line for each kind of thing it found: the units it
    did not read and the source sets it read nothing of are named."""
    bad = []
    if blind:
        bad.append("the negative fixture was not refused: the census cannot see each "
                   "planted site, so it certifies nothing")
    if unread:
        bad.append(f"{len(unread)} unit(s) of the plan the census did not read: "
                   + ", ".join(src for src, _ in unread))
    if missing:
        bad.append(f"the run read nothing of {', '.join(missing)}: a source set the "
                   f"bound names left the closure")
    if v.undeclared:
        bad.append(f"{len(v.undeclared)} site(s) have no entry")
    if unknown:
        bad.append(f"{len(unknown)} thing(s) the census cannot classify")
    for what, msgs in (("stale", v.stale), ("miscounted", v.miscounted),
                       ("standing on a gone line or a moved pin", v.gone),
                       ("malformed", v.bad)):
        if msgs:
            bad.append(f"{len(msgs)} entr(y/ies) {what}")
    if unaccounted:
        bad.append(f"{len(unaccounted)} floating field(s) or parameter(s) D's or E's bound "
                   f"does not account for")
    return bad


def namespace_refusals(weak: list[str], left: list[str], fixture: list[str] | None
                       ) -> list[str]:
    """Why the closure's names fail a run: an entry standing on a weak
    definition outside namespace `ds`; a definition left in a vendored
    namespace libds renames; and the unrenamed fast_float unit (`fixture`,
    None for a run that compiles none) yielding nothing to refuse."""
    bad = []
    if weak:
        bad.append(f"{len(weak)} entr(y/ies) standing on a weak definition outside "
                   f"namespace ds")
    if left:
        bad.append(f"{len(left)} definition(s) in a vendored namespace libds renames: "
                   + ", ".join(left[:5]) + (" …" if len(left) > 5 else ""))
    if fixture is not None and not fixture:
        bad.append("the fast_float unit compiled without its rename left no definition "
                   "in an unrenamed namespace: the namespace check cannot be seen to fail")
    return bad


@contextlib.contextmanager
def judged_by(tables: dict[str, dict] | None):
    """The judgment reads the module's tables by name. A run of another
    subject's (MERCURY_TABLES) binds its own in their place for its length,
    so libds's entries are neither matched nor stale there."""
    if tables is None:
        yield
        return
    g = globals()
    saved = {name: g[name] for name in tables}
    g.update(tables)
    try:
        yield
    finally:
        g.update(saved)


def run(units: list[dict], archive: str | None, out: Path, mercury: bool = False,
        library: dict[str, str] | None = None) -> int:
    """`mercury`: the units are the Mercury runtime's generated C, read
    whole; the closure is the objects `mmc` made of them; the judgment is
    MERCURY_TABLES'; and D's and E's bounds, libds's wire structs and its
    shipped headers, are not the subject's. The planted file is read under
    the same flags, with the libds headers it includes. `library` is
    mercury_library's, by which the run's calls into Mercury's library are
    judged (library_refusals), with its own negative fixture."""
    if mercury and not library:
        raise CensusError("a Mercury run with no library to judge its calls by")
    scratch = out / "dumps"
    objects = mercury_objects(units) if mercury else [archive or ""]
    defs = archive_names(*objects)
    fns, data = closure_of(defs, " ".join(objects))
    shipped = shipped_headers()
    families: dict[str, str] = {}
    # clang's units, C and C++, are b2d_clang.py's.
    read, skipped = partition(units, mercury, families)
    missing = missing_sets(read, mercury)
    if not read:
        raise CensusError("the plan holds no unit this census reads: a census of no units "
                          "certifies nothing")
    TARGET[0] = target_machine(fc.compiler_of(read[0][0]["argv"]))
    plant = planted_unit([u for u, _ in read], PLANTED_INCLUDES if mercury else ())
    clang = fc._family(fc.compiler_of(plant["argv"]), families) == "clang"
    # E's bound: the shipped headers' functions and their parameters, from
    # the compiler, before any unit is read: gcc's -aux-info, or clang's AST.
    if clang:
        import b2d_clang
        decls: list[HostDecl] = []
        params = b2d_clang.host_params(plant, out / "shipped", shipped)
    else:
        decls, host_types = shipped_decls(plant, out / "shipped", shipped)
        params = host_params(decls, host_types)
    host_floats: dict[str, set[int]] = {}
    for fn, i, _ in params["floating"]:
        host_floats.setdefault(fn, set()).add(i)
    sites: list[Site] = []
    unknown: list[Site] = []
    calls: dict[str, int] = {}
    named: dict[str, int] = {}
    globals_float: dict[str, bool | None] = {}
    globals_init: set[str] = set()
    read_files: set[str] = set()
    member_reads: set[tuple[str, str, str]] = set()
    for u, src in read:
        got = read_any(u, scratch, fns, shipped, host_floats, families)
        sites += got.sites
        unknown += got.unknown
        member_reads |= got.member_reads
        for k, n in got.calls.items():
            calls[k] = calls.get(k, 0) + n
        for k, n in got.named.items():
            named[k] = named.get(k, 0) + n
        for n, hf in got.globals_float.items():
            # A unit that reads the layout settles it: True over False over
            # a unit that saw only a declaration.
            old = globals_float.get(n)
            if old is None or hf is True:
                globals_float[n] = hf
        globals_init |= got.globals_init
        read_files |= got.files | {src}
    sites = merge(sites)
    unknown = merge(unknown)
    for name, hf in sorted(globals_float.items()):
        if name in data and name not in globals_init and hf is not False:
            unknown.append(Site("?", "?", 0, 0, "<file scope>",
                                f"the global {name}, which may hold a floating value "
                                f"and is initialized in the archive, and whose "
                                f"initializer no dump the census read showed"))
    unknown += foreign_data_unknown(globals_float, weak_foreign_data(defs))

    planted = merge(read_any(plant, scratch, fns, shipped, host_floats, families).sites)
    with judged_by(MERCURY_TABLES if mercury else None):
        blind = not planted_refused(planted)
        v = judge(sites, read_files, calls, member_reads)
        counted = {c for _, table in tables() for e in table.values() for c, _ in e.callers}
        weak = weak_stood_on(defs, tables())
    # The vendored namespaces libds renames: none is left in the archive, and
    # the fast_float unit compiled without its rename is seen to leave one.
    # The Mercury runtime's objects compile no vendored C++.
    left = [] if mercury else unrenamed(defs)
    fixture = [] if mercury else unrenamed_fixture([u for u, _ in read], out / "unrenamed")
    # The Mercury runtime's calls into Mercury's library, and the fragment
    # planted to be refused by the same judgment.
    lib_bad = library_refusals(calls, named, fns, library) if mercury and library else []
    lib_plant, lib_maker = (library_fixture(read[0][0], library, out / "library", fns)
                            if mercury and library else ([], None))
    fields = [] if mercury else proto_floats()
    unread = [] if mercury else wire_unread(sites, fields) + host_unread(sites, params)

    counts = {d: 0 for d in DISPOSITIONS}
    for _, d in v.mapped:
        counts[d] = counts.get(d, 0) + 1
    by_cat = {c: sum(s.category == c for s in sites) for c in READ_CATEGORIES}
    print(f"b2d census{' of the Mercury runtime' if mercury else ''}: "
          f"{len(read)} units read; {len(sites)} sites "
          f"({', '.join(f'{c} {n}' for c, n in by_cat.items())}); "
          f"{len(v.mapped)} mapped, {len(v.undeclared)} with no entry, "
          f"{len(unknown)} unknown", flush=True)
    print("  sites mapped to each disposition: "
          + ", ".join(f"{d} {n}" for d, n in counts.items()))
    unions: dict[str, list[int]] = {}
    for s in sites:
        if s.category == "B":
            unions.setdefault(s.subject, [0, 0])[s.direction == "store"] += 1
    for key, (reads, stores) in sorted(unions.items()):
        print(f"  B, the union {key}: {reads} read(s), {stores} store(s)")
    host: dict[tuple[str, str, str], list[int]] = {}
    for s in sites:
        if s.category == "E":
            host.setdefault((s.subject, s.file, s.function), [0, 0])[
                s.direction == "store"] += 1
    for (u, f, fn), (reads, stores) in sorted(host.items()):
        print(f"  E, {u} in {fn} ({f}): {reads} read(s), {stores} store(s)")
    by_fn: dict[tuple[str, str, str], list[int]] = {}
    for s in sites:
        if s.category == "B":
            by_fn.setdefault((s.subject, s.file, s.function), [0, 0])[
                s.direction == "store"] += 1
    for (u, f, fn), (reads, stores) in sorted(by_fn.items()):
        print(f"  B, {u} in {fn} ({f}): {reads} read(s), {stores} store(s)")
    for stem, msg, fld in fields:
        n = sum(s.category == "D" and s.direction == "read" and s.subject == f"{msg}.{fld}"
                for s in sites)
        how = ("decoded by libds's own reader" if (msg, fld) in WIRE_DECODED_BY_LIBDS
               else f"{n} read(s)")
        print(f"  D, proto/{stem}.proto's {msg}.{fld}: {how}")
    callees: dict[str, int] = {}
    for s in sites:
        if s.category == "F":
            callees[s.subject] = callees.get(s.subject, 0) + 1
    for name, n in sorted(callees.items()):
        print(f"  F, calls of {name}: {n}")
    vendored: dict[str, dict[str, int]] = {}
    for s in sites:
        if s.category in VENDORED_CATEGORIES and in_vendored(s.file):
            got = vendored.setdefault(s.file, {})
            got[s.category] = got.get(s.category, 0) + 1
    for path in sorted(set(vendored) | (set() if mercury else set(VENDORED))):
        got = vendored.get(path, {})
        print(f"  VENDORED, {path}, on {TARGET[0]}: "
              + ", ".join(f"{c} {got.get(c, 0)}" for c in VENDORED_CATEGORIES)
              + f"; sha256 {file_sha256(path)}")
    for fn in sorted(counted):
        print(f"  calls of {fn} in the closure: {calls.get(fn, 0)}")
    for s, d in v.mapped:
        print(f"  {d}: {s.where()}")
    for s in v.undeclared:
        print(f"  NO ENTRY: {s.where()}\n      {site_text(s)}\n      "
              f"compiled by {', '.join(s.units[:3])}{' …' if len(s.units) > 3 else ''}")
    for s in unknown:
        print(f"  UNKNOWN: {s.file}:{s.line}:{s.col} in {s.function}: {s.detail}")
    for msg in v.stale:
        print(f"  STALE: {msg}")
    for msg in v.miscounted:
        print(f"  MISCOUNTED: {msg}")
    for msg in v.gone:
        print(f"  GONE: {msg}")
    for msg in v.bad:
        print(f"  BAD ENTRY: {msg}")
    for msg in unread:
        print(f"  UNREAD: {msg}")
    if not mercury:
        print(f"  E, the shipped headers: {len(decls)} function(s) declared; floating "
              f"parameters {len(params['floating'])}, floating-holding "
              f"{len(params['holding'])}, unknown {len(params['unknown'])}")
        for kind in ("floating", "holding"):
            for fn, i, ty in params[kind]:
                print(f"  E, {kind} parameter {i} of {fn}: {ty}")
    for c, what in NOT_READ_CATEGORIES.items():
        print(f"  NOT READ: category {c}, {what}")
    for src, why in skipped:
        print(f"  NOT READ: {src}, {why}")
    for name in missing:
        print(f"  OUT OF THE CLOSURE: no unit read is {name}'s, which the census's bound "
              f"names")
    print(f"  negative fixture: {PLANTED} -> "
          + ("; ".join(f"{s.where()}" for s in planted) or "nothing"))
    for msg in weak:
        print(f"  WEAK: {msg}")
    for sym in left:
        print(f"  UNRENAMED: {sym}")
    if not mercury:
        print(f"  negative fixture: {_FPARSE} without its rename -> {len(fixture)} "
              f"definition(s) in an unrenamed namespace")
    else:
        lib = library or {}
        lib_calls = sorted(fn for fn in calls if fn not in fns
                           and (fn.startswith("mercury__") or fn in lib))
        print(f"  Mercury's library: {len(lib_calls)} function(s) called, "
              f"{sum(fn not in fns and (fn.startswith('mercury__') or fn in lib) for fn in named)}"
              f" named outside a call")
        for fn in lib_calls:
            print(f"  LIBRARY: {fn}, in {lib.get(fn, '?')}")
        for msg in lib_bad:
            print(f"  LIBRARY REFUSED: {msg}")
        print("  negative fixture: the planted library fragment -> "
              + ("; ".join(lib_plant) or "nothing"))
        print(f"  negative fixture: the fragment's call to a function of "
              f"{', '.join(sorted(CONSTRUCTING))} not named mercury__: "
              + (lib_maker or "none, since those modules define no such function"))

    out.mkdir(parents=True, exist_ok=True)
    (out / "census.json").write_text(json.dumps({
        "units": [u["step"] for u, _ in read],
        "not_read": [src for src, _ in skipped],
        "sites": [{**asdict(s), "text": site_text(s)} for s in sites],
        "unknown": [asdict(s) for s in unknown],
        "planted": [asdict(s) for s in planted],
    }, indent=1) + "\n", encoding="utf-8")

    bad = refusals(blind, v, unknown, unread, skipped, missing)
    bad += namespace_refusals(weak, left, None if mercury else fixture)
    if lib_bad:
        bad.append(f"{len(lib_bad)} call(s) or name(s) into Mercury's library outside the "
                   f"bound MR_Float_Word's argument rests on")
    if mercury and not library_fixture_refused(lib_plant, lib_maker):
        bad.append("the planted library fragment was not refused for each of its "
                   "things: the library check certifies nothing")
    for b in bad:
        print(f"error: b2d census: {b}", file=sys.stderr)
    return 1 if bad else 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="b2d_census")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--plan", required=True)
    r.add_argument("--archive", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--nm", default="nm", help="the nm that reads the archive's objects")
    rm = sub.add_parser("run-mercury")
    rm.add_argument("--plan", required=True, help="f2u_census.py plan-mercury's link")
    rm.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    NM[0] = getattr(a, "nm", "nm")
    try:
        if a.cmd == "run-mercury":
            link = json.loads(Path(a.plan).read_text(encoding="utf-8"))
            return run(fc.mercury_census_units(link), None, Path(a.out).resolve(),
                       mercury=True, library=mercury_library(link))
        units = json.loads(Path(a.plan).read_text(encoding="utf-8"))
        return run(units, a.archive, Path(a.out).resolve())
    except CensusError as e:
        print(f"error: b2d census: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
