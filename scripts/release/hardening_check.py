#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Every object libds ships carries the exploit mitigations.

    python3 scripts/release/hardening_check.py --archive A.a             libds.build's archive
    python3 scripts/release/hardening_check.py --row ROW TARBALL PACK    one release row
    python3 scripts/release/hardening_check.py --shared SO [ROW]         one binding's glue

Every libds compile takes the mitigations its row's `harden` profile names
(`buildlib.HARDEN_PROFILES`). A flag in a build file proves nothing about the
bytes that ship, so this reads the bytes. The first form runs per pull request
at the end of `libds-unit`, over the archive the lanes test. The second runs
on each `release-*` row, over the tarball it built and its debug pack. The
third runs per pull request in the `pyds` and `js` lanes, over the extension
each builds (`_pyds*.so`, `ds.node`): the glue that links libds into a host's
process, hardened like libds and linked with full RELRO.

## A linked shared object (`--shared`)

The linker has already ANDed its inputs' property notes into the object's
one note, so a single unhardened input shows as the object lacking `cfi`, and
the object's own symbol table carries the stack-protector and `__*_chk`
references. Two more, from the link itself:

| mitigation | read from |
|------------|-----------|
| `relro`    | a `GNU_RELRO` program header (`-z relro`) |
| `bind-now` | the dynamic section's `BIND_NOW`, `FLAGS BIND_NOW` or `FLAGS_1 NOW` (`-z now`); with `relro`, full RELRO |

The compile flags are read from every compile unit the object records them
for, an assembler's excepted (it takes none of these switches). An object
built without `-g` records none, and then only the link-level evidence is
read: the residue below says what that leaves.

`SHARED_EXPECTED_ABSENT` is the glue's work still owed, by extension and
machine, two-sided as `EXPECTED_ABSENT` is. It judges the glue CI builds.

A WHEEL ROW NAMES ITSELF (`--shared SO ROW`). Each `release.build`
wheel row links its own `_pyds`, in its own image or on its own host, with
the vendored set, so what it lacks is not what CI's lacks. With a ROW the
object is held to `WHEEL_EXPECTED_ABSENT[ROW]` instead, to the row's machine,
and to `NO_CFI_ROWS` and `NO_CFI` as a tarball row is. Two-sided too.

## What a part must carry

| mitigation        | read from |
|-------------------|-----------|
| `stack-protector` | each compile unit's `DW_AT_producer` ends its family on `-fstack-protector-strong` (or `-all`), and some member references `__stack_chk_fail` |
| `stack-clash`     | the producer: `-fstack-clash-protection` |
| `auto-var-init`   | the producer: `-ftrivial-auto-var-init=zero` |
| `cfi`             | the producer: the architecture's switch (`CFI`), and every member's GNU property note carries its features: IBT and SHSTK on x86_64, BTI and PAC on aarch64 |
| `fortify`         | glibc and NetBSD: some member references a `__*_chk` function, except for a part `FORTIFY_BY_PROVENANCE` names, which is read as musl's is. musl: PROVENANCE.txt defines `_FORTIFY_SOURCE` in its `harden` line for `libds`, and in its `vendored_harden` line for `vendored` and `protobuf-c` |

THE LAST SWITCH OF A FAMILY DECIDES, as it does for gcc, and gcc records them
in order: `-fstack-protector-strong ... -fno-stack-protector` is off.

PER COMPILE UNIT, NOT PER MEMBER. `ld -r` folds several units into one member
(`dsc_combined.o`), and each keeps its own producer.

THE NOTE IS READ ON EVERY MEMBER because the linker ANDs the feature bits of
every object it links: one member without them switches CET or BTI off for
the integrator's whole program, and an archive-wide answer would hide which
one.

`-D` IS NOT IN THE PRODUCER, so FORTIFY is read from its effect: glibc's and
NetBSD's fortified functions are out-of-line `__*_chk` symbols. musl's
fortify-headers check inline, so a musl object references none, and the row's
PROVENANCE.txt is the evidence there.

## The parts of a release row

  * `libds`       lib/libds.a's own members;
  * `vendored`    the members the fold adds (RE2, Abseil), named by
                  `build_libds_tarball.FOLD_MEMBER`;
  * `protobuf-c`  lib/libprotobuf-c.a, which every row stages beside libds.a
                  and an integrator links with it.

The primary tarball's archive is stripped (`--strip-debug`), so its producers
are gone; its notes and references are read. The debug pack's archive is the
same archive with its DWARF, and all of it is read.

## The tables

`NOT_HARDENED_ROWS` names the rows a mitigation cannot apply to, with the
reason, never inferred from what the bytes hold (`_ROWS_WITHOUT_A_DEBUG_PACK`'s
pattern). `NO_CFI` names the architectures without control-flow protection,
and `NO_CFI_ROWS` the rows whose OS gives it no effect. `NO_STACK_CLASH` names
the architectures whose compiler takes the stack-clash switch and ignores it:
their parts are not held to `stack-clash`, since the recorded switch would
pass a probe the code does not make.

`NO_CFI` AND `NO_CFI_ROWS` ARE TWO-SIDED. An exempted part is not held
to `cfi`, and its notes are read anyway: a part whose every member carries
what the entry says the row cannot fails, naming the entry to delete. On an
architecture in `CFI` that is its whole feature set; on one in `NO_CFI`,
which has no set to compare with, any GNU property note (the table says why).
A part with one member short of it gives the integrator no protection, since
the linker ANDs the notes, and passes as the entry says.

AN EXEMPTED ROW'S COMPILER IS ASKED, TOO. The row passes no CFI
switch, so its notes show only what the toolchain writes unasked. On its own
host, as it builds the tarball, the row compiles one probe unit with its
architecture's switch (`provenance.CFI_PROBE`) and writes the answer as
PROVENANCE.txt's `cfi_probe` line: `<switch>: property note: <readelf's
Properties>`, `<switch>: no property note`, or `<switch>: refused (<the
compiler's first line>)`. The exemption fails, naming its entry, when the
probe's note carries what the entry says the row cannot, by the rule above. A
refusal and no note bear the entry out. An exempted row whose PROVENANCE.txt
has no such line, or one that asked another switch, fails: an answer to no
question, or to another one, says nothing about the entry.

`NO_FORTIFY_PARTS` names the parts whose OS gives FORTIFY no effect on what
they are written in, by (row, part), two-sided too: an exempted part that
references a `__*_chk` function fails, naming the entry.

`FORTIFY_BY_PROVENANCE` names the parts, by part, whose FORTIFY a glibc or
NetBSD row reads from PROVENANCE.txt's `vendored_harden` line, as a musl row
does, because their bytes cannot show it: compiled with FORTIFY, the part has
no call FORTIFY checks at run time, so it references no `__*_chk` function.
The line must define
`_FORTIFY_SOURCE` to 1 or more, and a row without it fails, naming the part.
Every other part keeps the byte criterion. TWO-SIDED: a named part whose
members reference a `__*_chk` function fails, naming the entry to delete, and
its bytes decide again. `FORTIFY_BY_BYTES` names the (row, part) pairs whose
compiler leaves such a part's checks in its bytes: there the bytes decide, as
for any other part.

`EXPECTED_ABSENT` is the work still owed: per row, each (part, mitigation) a
row does not carry yet, with the reason. IT IS TWO-SIDED. Over
the debug pack, which shows everything, an entry whose mitigation the part now
carries fails and names the entry to delete, so the change that hardens a row
is the change that empties its entries. The primary shows less, so it is held
to the first direction only.

## How a member is read

`readelf -h -n -s -W --debug-dump=info --dwarf-depth=1` over each member,
extracted, in `ar t`'s order: over the whole archive, readelf misreads the
producer clang writes as a DWARF 5 indexed string (`read_archive`).
A block readelf did not print cannot pass as a member with nothing wrong. A
member readelf cannot read is a failure, not a skip.

A member that defines no global or weak symbol is not judged, and the report
names it: a linker extracts an archive member only to resolve a symbol it
defines, so such a member is in no program.

## Residue

  * A producer says the option was on, and a reference says it took effect
    somewhere. Neither says each frame that should be protected is; gcc
    decides that.
  * The per-PR form runs in ds-test, a glibc image, so its FORTIFY criterion
    is glibc's.
  * A glue built without `-g` records no compile flags, so `stack-clash` and
    `auto-var-init`, which leave no other trace, are read for it only from
    the libds members it links, which carry DWARF. Its own units' are then
    unread, and the report says so.
  * The glue is attested per pull request, as CI builds it, and each wheel
    as its row builds it, at the cut. No pull request builds a wheel, so a
    wheel row's entries are first measured by a release build.
  * `bin/dsc` is not hardened.
  * An exempted row's compiler is asked about one trivial unit. Its
    answer says the compiler writes the note when asked. It does not say that
    libds's own compile, with the row's other flags, would.
  * An architecture in `NO_STACK_CLASH` has no stack-clash protection, and
    nothing here can see the day its compiler starts honouring the switch.
  * clang records its switches only under `-grecord-command-line`
    (`vendor.record_flags()`), and then records the whole command line, so a
    switch it ignored still reads as given. `NO_STACK_CLASH` is the one such
    switch known.
  * `cfi_probe` keeps only the first line of readelf's Properties, the
    lowest property type, which is the feature line on x86_64 and aarch64. A
    toolchain that printed another property first would hide its features
    from the probe, and the entry would still hold.
"""
from __future__ import annotations

import re
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

MITIGATIONS = ("stack-protector", "stack-clash", "auto-var-init", "cfi", "fortify")


@dataclass(frozen=True)
class Switch:
    """One compiler option as a producer records it: every spelling that sets
    it (`family`), and the spellings that, last, carry the mitigation."""
    family: re.Pattern[str]
    want: frozenset[str]

    def final(self, producer: str) -> str | None:
        last = None
        for tok in producer.split():
            if self.family.fullmatch(tok):
                last = tok
        return last


PORTABLE = {
    "stack-protector": Switch(re.compile(r"-f(no-)?stack-protector(-[a-z]+)?"),
                              frozenset({"-fstack-protector-strong",
                                         "-fstack-protector-all"})),
    "stack-clash": Switch(re.compile(r"-f(no-)?stack-clash-protection"),
                          frozenset({"-fstack-clash-protection"})),
    "auto-var-init": Switch(re.compile(r"-ftrivial-auto-var-init=\S+"),
                            frozenset({"-ftrivial-auto-var-init=zero"})),
}


@dataclass(frozen=True)
class Cfi:
    switch: Switch
    features: frozenset[str]


# The architecture's control-flow protection: the switch gcc takes (the values
# the gates and the release rows pass) and the
# features its property note then carries.
CFI = {
    "x86_64": Cfi(Switch(re.compile(r"-fcf-protection(=\S+)?"),
                         frozenset({"-fcf-protection", "-fcf-protection=full"})),
                  frozenset({"IBT", "SHSTK"})),
    "aarch64": Cfi(Switch(re.compile(r"-mbranch-protection=\S+"),
                          frozenset({"-mbranch-protection=standard"})),
                   frozenset({"BTI", "PAC"})),
}
# An architecture without control-flow protection. Its entry goes stale when
# every member of a part carries a GNU property note: with no feature set in
# CFI to compare against, the note's presence is the evidence. On riscv64 gcc
# writes that note only for Zicfilp/Zicfiss. The rule reads the note's
# `NT_GNU_PROPERTY_TYPE_0` heading, which readelf prints alike on every
# architecture, and not its wording of riscv64's feature bits, which no
# fixture here can build an object to pin.
NO_CFI = {
    "riscv64": "gcc 14 has no stable riscv64 control-flow protection "
               "(Zicfilp/Zicfiss)",
    "arm": "32-bit ARM before ARMv8.1-M has neither BTI nor PAC, and the "
           "armv6hf row's ARM1176 is ARMv6",
}
# An architecture whose compiler takes -fstack-clash-protection and does
# nothing with it, by machine. Its parts are not held to `stack-clash`: the
# switch is still in each unit's recorded command line, so reading it would
# pass a protection the code does not have. One-sided, unlike NO_CFI: no byte
# of an object shows whether a stack probe was meant, so nothing here can say
# the entry has gone stale. The toolchain's own warning is the evidence.
NO_STACK_CLASH = {
    "arm": "clang 22 ignores -fstack-clash-protection for 32-bit ARM "
           "(`argument unused during compilation`, every compile of the "
           "armv6hf row in ds-armv6hf)",
}
# A row whose OS toolchain gives its architecture's control-flow protection no
# effect, by row. NO_CFI is by architecture; this is the same answer, for one
# platform on an architecture that has it elsewhere. Its entry goes stale when
# every member of a part carries the architecture's whole feature set.
NO_CFI_ROWS = {
    "netbsd-amd64": "NetBSD's gcc 12.5 writes no GNU property note under "
                    "-fcf-protection=full (every member's note is empty), so "
                    "no linker or loader there can switch CET on from it; the "
                    "row sets no CFI",
}

# A part whose OS gives FORTIFY no effect on what it is written in, by (row,
# part). TWO-SIDED, as NO_CFI_ROWS is: an exempted part is not held to
# `fortify`, and one that references a `__*_chk` function fails, naming its
# entry to delete.
NO_FORTIFY_PARTS = {
    ("netbsd-amd64", "vendored"):
        "RE2 and Abseil are C++, and NetBSD's FORTIFY is C only: "
        "/usr/include/ssp/ssp.h wraps it in `#if !defined(__cplusplus)`",
}

# A part whose FORTIFY a glibc or NetBSD row reads from PROVENANCE.txt's
# `vendored_harden` line, by part. TWO-SIDED: a named part whose
# members reference a `__*_chk` function fails, naming its entry to delete.
FORTIFY_BY_PROVENANCE = {
    "protobuf-c":
        "protobuf-c.c's fortifiable calls are memcpy, memmove and memset of a "
        "fixed size into an object of known size, which gcc proves in bounds, "
        "or into the ProtobufCAllocator's result, whose size nothing gives; "
        "compiled with FORTIFY it references no __*_chk function "
        "(linux-glibc-amd64 and netbsd-amd64)",
}
# A row whose compiler leaves a FORTIFY_BY_PROVENANCE part's checks in its
# bytes, by (row, part): there the bytes decide, as for every other part, and
# a part that stops referencing a `__*_chk` function lacks FORTIFY. The entry
# above reasons from what gcc proves; clang proves less.
FORTIFY_BY_BYTES = {
    ("linux-glibc-armv6hf", "protobuf-c"):
        "clang 22 leaves protobuf-c.c's memcpy checked: the armv6hf row's "
        "libprotobuf-c.a references __memcpy_chk",
}

# readelf's `Machine:` line, to the architecture names above.
MACHINES = {
    "Advanced Micro Devices X86-64": "x86_64",
    "AArch64": "aarch64",
    "RISC-V": "riscv64",
    "ARM": "arm",
}

# ── the release rows ─────────────────────────────────────────────────────────

# Every release row is in exactly one of these two.
# The libc decides the FORTIFY criterion; the row's last word, its machine.
ROW_LIBC = {
    "linux-glibc-amd64": "glibc",
    "linux-glibc-arm64": "glibc",
    "linux-glibc-rv64gc": "glibc",
    "linux-musl-amd64": "musl",
    "linux-musl-arm64": "musl",
    "linux-musl-rv64gc": "musl",
    "netbsd-amd64": "netbsd",
    "linux-glibc-armv6hf": "glibc",
}
ROW_MACHINE = {"amd64": "x86_64", "arm64": "aarch64", "rv64gc": "riscv64",
               "armv6hf": "arm"}
# A row whose vendored set is a cross lineage, named for its target rather
# than its libc and architecture (scripts/vendor/vendor.py's CROSS_HOSTS).
ROW_LINEAGE = {"linux-glibc-armv6hf": "armv6hf"}

NOT_HARDENED_ROWS = {
    "emscripten-wasm32-regex":
        "wasm32 has no CET or BTI, and the stack protector and FORTIFY are not "
        "supported there; the row sets `harden` empty. Its objects are not ELF.",
}

def _mitigations(row: str) -> tuple[str, ...]:
    machine = ROW_MACHINE.get(row.rsplit("-", 1)[-1], "")
    no_cfi = machine in NO_CFI or row in NO_CFI_ROWS
    return tuple(m for m in MITIGATIONS if not (m == "cfi" and no_cfi)
                 and not (m == "stack-clash" and machine in NO_STACK_CLASH))


# Empty on every row: the vendored set is built with each lineage's hardening
# (scripts/vendor/vendor.py's LINEAGE_HARDENING), and protobuf-c's FORTIFY is
# read from `vendored_harden` (FORTIFY_BY_PROVENANCE).
EXPECTED_ABSENT: dict[str, dict[tuple[str, str], str]] = {
    row: {} for row in ROW_LIBC
}


class Unreadable(Exception):
    """An archive this check cannot read, and therefore cannot certify."""


@dataclass
class Member:
    name: str
    machine: str = ""
    producers: list[str] = field(default_factory=list)
    features: set[str] | None = None        # None: no feature line read
    undefined: set[str] = field(default_factory=set)
    property_note: bool = False             # a GNU property note, any content
    # Whether it defines a global or weak symbol: an archive member that
    # defines none is never extracted into a link. None: not read (a linked
    # object, which is judged whole).
    defines: bool | None = None


# ── reading ──────────────────────────────────────────────────────────────────

# The staged path of the protobuf-c runtime, beside notices_check's `_ARCHIVE`.
_PROTOBUF_C = re.compile(r"^[^/]+/lib/libprotobuf-c\.a$")

_FILE = re.compile(r"^File: .*\((?P<member>[^()]*)\)$")
_MACHINE = re.compile(r"^\s*Machine:\s+(?P<m>.+?)\s*$")
_FEATURE = re.compile(r"(?:x86|AArch64) feature: (?P<f>.*?)\s*$")
_PROPERTY_NOTE = re.compile(r"\sNT_GNU_PROPERTY_TYPE_0\s")
# readelf names a string attribute's form before its value, in one group or
# two: `(indirect string, offset: 0x30): …`, and under -W `(strp) (offset:
# 0x30): …`. Each group is stripped, or an assembler's unit reads as one that
# starts "(strp)" and is judged for switches it never takes.
_FORM = r"(?:\([^)]*\)\s*)*(?::\s*)?"
_PRODUCER = re.compile(rf"DW_AT_producer\s*:\s*{_FORM}(?P<p>.*?)\s*$")
_UND = re.compile(r"^\s*\d+:\s+[0-9a-f]+\s+\S+\s+\S+\s+\S+\s+\S+\s+UND\s+(?P<n>[^@\s]+)")
# A symbol the member defines and a link can resolve to it: global or weak,
# in a section of its own (not UND).
_DEF = re.compile(r"^\s*\d+:\s+[0-9a-f]+\s+\S+\s+\S+\s+(?:GLOBAL|WEAK|UNIQUE)\s+\S+"
                  r"\s+(?!UND\s)\S+\s+\S")


def parse(text: str) -> list[Member]:
    """readelf's dump of an archive, one Member per `File:` block."""
    members: list[Member] = []
    cur: Member | None = None
    for line in text.splitlines():
        m = _FILE.match(line)
        if m:
            cur = Member(m.group("member"), defines=False)
            members.append(cur)
            continue
        if cur is None:
            continue
        if _PROPERTY_NOTE.search(line):
            cur.property_note = True
        if (m := _MACHINE.match(line)):
            cur.machine = m.group("m")
        elif (m := _FEATURE.search(line)):
            got = {f.strip() for f in m.group("f").split(",") if f.strip()}
            # One note per object; were there two, the linker would AND them.
            cur.features = got if cur.features is None else cur.features & got
        elif (m := _PRODUCER.search(line)):
            cur.producers.append(m.group("p"))
        elif (m := _UND.match(line)):
            cur.undefined.add(m.group("n"))
        elif _DEF.match(line):
            cur.defines = True
    return members


_READELF = ("readelf", "-h", "-n", "-s", "-W", "--debug-dump=info", "--dwarf-depth=1")


def read_archive(path: Path) -> list[Member]:
    """Each member, read as an object of its own. readelf given the archive
    whole resolves a DWARF 5 indexed string (`strx`, which clang writes the
    producer as) against the wrong member's string offsets, so the producer
    it prints is the tail of some other string (binutils 2.44, on the armv6hf
    row's members). gcc writes the producer as `strp`, which it reads
    right either way. Member names must be distinct, since they are
    extracted by name."""
    listed = subprocess.run(["ar", "t", str(path)], capture_output=True,
                            text=True, errors="replace")
    if listed.returncode != 0:
        raise Unreadable(f"ar t exited {listed.returncode}: "
                         f"{listed.stderr.strip()[:300]}")
    names = listed.stdout.splitlines()
    if len(set(names)) != len(names):
        raise Unreadable("two members share a name, so they cannot be read one "
                         "by one")
    text = ""
    with tempfile.TemporaryDirectory(prefix="members.", dir=path.parent) as d:
        x = subprocess.run(["ar", "x", str(path.resolve())], cwd=d,
                           capture_output=True, text=True, errors="replace")
        if x.returncode != 0:
            raise Unreadable(f"ar x exited {x.returncode}: {x.stderr.strip()[:300]}")
        for name in names:
            r = subprocess.run([*_READELF, str(Path(d) / name)],
                               capture_output=True, text=True, errors="replace")
            if r.returncode != 0:
                raise Unreadable(f"{name}: readelf exited {r.returncode}: "
                                 f"{r.stderr.strip()[:300]}")
            text += f"\nFile: {path}({name})\n{r.stdout}"
    members = parse(text)
    if [m.name for m in members] != names:
        raise Unreadable(f"readelf printed {len(members)} member block(s) and "
                         f"ar lists {len(names)}: what was read is not the "
                         f"archive's member list")
    if not members:
        raise Unreadable("no member")
    for m in members:
        if not m.machine:
            raise Unreadable(f"{m.name}: readelf printed no ELF header")
    return members


# ── judging ──────────────────────────────────────────────────────────────────

_STACK_CHK = frozenset({"__stack_chk_fail", "__stack_chk_fail_local"})
_FORTIFIED = re.compile(r"__\w+_chk")


@dataclass
class Verdict:
    """One part of one archive. `absent` maps each mitigation this read can
    show to the reasons the part lacks it: empty when it carries it. `stale`
    names each NO_CFI or NO_CFI_ROWS entry the part does not bear out.
    `cfi_probe` is the row's PROVENANCE.txt line, on the part it was judged
    with."""
    label: str
    complete: bool
    members: int = 0
    units: int = 0
    absent: dict[str, list[str]] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    stale: list[str] = field(default_factory=list)
    cfi_probe: str | None = None
    inert: list[str] = field(default_factory=list)   # members defining no symbol


def judge(label: str, members: list[Member], *, flags: bool,
          fortify: str | None, machine: str | None = None,
          provenance_harden: str | None = None, row: str | None = None,
          provenance_key: str = "harden",
          provenance_source: str = "PROVENANCE.txt") -> Verdict:
    """`flags`: read the producers (the archive has its DWARF). `fortify`:
    "chk" for a glibc or NetBSD part, "provenance" for one whose evidence is
    `provenance_harden`, `provenance_source`'s `provenance_key` line, None for
    a part nothing records the compile of.
    `machine`, when given, is the architecture the row must be. `row`, when
    NO_CFI_ROWS names it, is exempt from its architecture's protection, as an
    architecture NO_CFI names is: neither is held to `cfi`, and each fails,
    naming its entry, when every member carries what the entry says it
    cannot."""
    v = Verdict(label, complete=flags, members=len(members))
    if not members:
        v.problems.append("no member to read")
        return v
    # A MEMBER THAT DEFINES NO SYMBOL IS NOT JUDGED. A linker
    # extracts an archive member only to resolve a symbol it defines, so one
    # that defines none never reaches a program: no frame of it runs, and its
    # property note is in no link's AND. Abseil's win32_waiter.cc compiles to
    # such a member off Windows, with no compile unit for its flags. It is
    # named in the report, and a member that defines anything is judged whole.
    v.inert = [m.name for m in members if m.defines is False]
    members = [m for m in members if m.defines is not False]
    if not members:
        v.problems.append("no member defines a symbol: nothing of it can be "
                          "linked, and nothing to read")
        return v
    raw = {m.machine for m in members}
    if len(raw) != 1:
        v.problems.append(f"members for more than one machine: {sorted(raw)}")
        return v
    arch = MACHINES.get(next(iter(raw)))
    if arch is None:
        v.problems.append(f"machine {next(iter(raw))!r} has no row in MACHINES")
        return v
    if machine is not None and arch != machine:
        v.problems.append(f"the row ships {machine} and its members are {arch}")
        return v
    switches = dict(PORTABLE)
    if arch in NO_STACK_CLASH:
        del switches["stack-clash"]
    if arch not in CFI and arch not in NO_CFI:
        v.problems.append(f"{arch} is in neither CFI nor NO_CFI")
        return v
    exempt = _exemption(arch, row)
    if exempt is None:
        switches["cfi"] = CFI[arch].switch
    else:
        v.stale += _stale_exemption(arch, members, *exempt)

    if flags:
        v.units = sum(len(m.producers) for m in members)
        for name, sw in switches.items():
            bad: list[str] = []
            for m in members:
                if not m.producers:
                    bad.append(f"{m.name}: no compile unit records its flags")
                for p in m.producers:
                    got = sw.final(p)
                    if got not in sw.want:
                        bad.append(f"{m.name}: {got or 'no ' + name + ' switch'}")
            v.absent[name] = bad

    undefined = set().union(*(m.undefined for m in members))
    v.absent.setdefault("stack-protector", [])
    if not undefined & _STACK_CHK:
        v.absent["stack-protector"].append(
            "no member references __stack_chk_fail: no frame is protected")

    if exempt is None:
        need = CFI[arch].features
        v.absent.setdefault("cfi", [])
        v.absent["cfi"] += [
            f"{m.name}: property note carries "
            f"{', '.join(sorted(m.features)) if m.features else 'nothing'}"
            for m in members if not need <= (m.features or set())]

    if fortify == "chk":
        v.absent["fortify"] = [] if _chk_refs(members) else [
            "no member references a __*_chk function"]
    elif fortify == "provenance":
        v.absent["fortify"] = [] if re.search(
            r"-D_FORTIFY_SOURCE=[1-9]", provenance_harden or "") else [
            f"{provenance_source}'s {provenance_key} line defines no _FORTIFY_SOURCE"
            if provenance_harden is not None
            else f"{provenance_source} carries no {provenance_key} line"]
    else:
        v.absent["fortify"] = ["nothing records how this part was compiled"]
    return v


def _chk_refs(members: list[Member]) -> list[str]:
    """The fortified functions the members that can be linked reference: the
    `fortify` criterion's evidence on glibc and NetBSD."""
    undefined = set().union(*(m.undefined for m in members if m.defines is not False))
    return sorted(n for n in undefined
                  if _FORTIFIED.fullmatch(n) and n not in _STACK_CHK)


def _exemption(arch: str, row: str | None) -> tuple[str, str] | None:
    """The entry that exempts `row` on `arch` from `cfi`, by name and reason:
    NO_CFI_ROWS's for the row, else NO_CFI's for the architecture."""
    if row in NO_CFI_ROWS:
        return f"NO_CFI_ROWS[{row!r}]", NO_CFI_ROWS[row]
    if arch in NO_CFI:
        return f"NO_CFI[{arch!r}]", NO_CFI[arch]
    return None


def _stale_exemption(arch: str, members: list[Member], name: str,
                     why: str) -> list[str]:
    """The exemption `name` as a problem, when every member carries what it
    says the part cannot: on an architecture in CFI its whole feature set, on
    one in NO_CFI a GNU property note."""
    if arch in CFI:
        need = CFI[arch].features
        if all(need <= (m.features or set()) for m in members):
            return [f"every member's property note carries "
                    f"{', '.join(sorted(need))}, and {name} still says this "
                    f"row cannot ({why}): delete the entry"]
    elif all(m.property_note for m in members):
        return [f"every member carries a GNU property note, which gcc writes "
                f"on {arch} only for its control-flow protection, and {name} "
                f"still says {arch} has none ({why}): delete the entry"]
    return []


# PROVENANCE.txt's `cfi_probe` line, in the three forms `provenance.cfi_probe`
# writes it. No switch has ": " in it, so the first one ends it.
_PROBE = re.compile(r"(?P<switch>.+?): (?:property note: (?P<props>.*)"
                    r"|no property note|refused \(.*\))")


def judge_probe(row: str, arch: str, probe: str | None) -> list[str]:
    """`row`'s CFI exemption against what its own compiler answered when asked
    for the architecture's switch: the entry is stale when the probe's
    note carries what `_stale_exemption` reads from the members, the whole
    feature set on an architecture in CFI, any note on one in NO_CFI. A row no
    table exempts owes `cfi` from its notes, and its probe is not read."""
    exempt = _exemption(arch, row)
    if exempt is None:
        return []
    name, why = exempt
    import provenance  # CFI_PROBE: the switch each architecture is asked
    want = provenance.CFI_PROBE.get(arch)
    if probe is None:
        return [f"PROVENANCE.txt carries no cfi_probe line, so nothing asked "
                f"this row's compiler whether {name} still holds"]
    m = _PROBE.fullmatch(probe)
    if m is None:
        return [f"PROVENANCE.txt's cfi_probe line is in none of the forms "
                f"provenance.cfi_probe writes: {probe!r}"]
    if m.group("switch") != want:
        return [f"the cfi_probe asked {m.group('switch')!r}, and "
                f"provenance.CFI_PROBE names {want!r} for {arch}: its answer "
                f"says nothing about {name}"]
    props = m.group("props")
    if props is None:
        return []
    if arch not in CFI:
        return [f"the row's compiler writes a GNU property note when asked "
                f"({want}), which gcc writes on {arch} only for its control-"
                f"flow protection, and {name} still says {arch} has none "
                f"({why}): delete the entry"]
    got: set[str] = set()
    for prop in props.split("; "):
        if (f := _FEATURE.search(prop)):
            got |= {x.strip() for x in f.group("f").split(",") if x.strip()}
    need = CFI[arch].features
    if not need <= got:
        return []
    return [f"the row's compiler writes {', '.join(sorted(need))} when asked "
            f"({want}), and {name} still says this row cannot ({why}): delete "
            f"the entry"]


def _summary(reasons: list[str]) -> str:
    head = "; ".join(reasons[:3])
    return head + (f"; and {len(reasons) - 3} more" if len(reasons) > 3 else "")


def compare(v: Verdict, expected: dict[str, str]) -> list[str]:
    """Problems: `v`'s own, a mitigation lacked that nothing expects, a CFI
    exemption the part does not bear out, and, where `v` is complete, an
    expectation the part does not bear out."""
    out = list(v.problems)
    if out:
        return out
    out += v.stale
    for mit, reasons in v.absent.items():
        if reasons and mit not in expected:
            out.append(f"lacks {mit}: {_summary(reasons)}")
        elif v.complete and not reasons and mit in expected:
            out.append(f"carries {mit} now, and EXPECTED_ABSENT still says it "
                       f"lacks it ({expected[mit]}): delete the entry")
    if v.complete:
        out += [f"EXPECTED_ABSENT names {mit}, which this part cannot carry: "
                f"delete the entry" for mit in expected if mit not in v.absent]
    return out


# ── the two forms ────────────────────────────────────────────────────────────

@dataclass
class Outcome:
    label: str
    verdict: Verdict
    problems: list[str]


def check_archive(path: Path) -> Outcome:
    """The per-PR form: libds.build's archive, built in ds-test (glibc), every
    member DS's and every mitigation owed. No table applies to it."""
    label = str(path)
    try:
        members = read_archive(path)
    except (Unreadable, OSError) as e:
        v = Verdict(label, complete=True)
        return Outcome(label, v, [f"the archive itself: {e}"])
    v = judge(label, members, flags=True, fortify="chk")
    return Outcome(label, v, compare(v, {}))


LINK_MITIGATIONS = ("relro", "bind-now")

# The glue's work still owed, by the extension's name before its first `.`
# (`_pyds.abi3.so` is `_pyds`, `ds.node` is `js`) and then by
# the machine the object is for (MACHINES' names): each mitigation it does not
# carry, with the reason. Two-sided, as EXPECTED_ABSENT is: an entry the
# object bears out fails and names the entry to delete. By machine because a
# mitigation's evidence is the machine's own.
#
# Empty: the build images link DS's own glibc, whose start files carry the CET
# note.
SHARED_EXPECTED_ABSENT: dict[str, dict[str, dict[str, str]]] = {}

# Each wheel row's `_pyds` as `release.build` ships it, by the row (ROW_LIBC's
# names), with the reason for what it lacks. Two-sided. The musl rows' FORTIFY
# is read from the build's `harden` (`check_shared`). The row decides the
# machine and the CFI exemption, so `cfi` is owed only where `_mitigations`
# owes it. Empty on every glibc and NetBSD row: scripts/vendor/vendor.py builds
# the vendored protobuf-c.c with its lineage's hardening.
#
# The musl rows link Alpine's libstdc++ and libgcc into `_pyds` (meson.options'
# `static_cxx`), which carry no CFI property, so the whole extension loses
# CET or BTI, and two of their units no stack protector and no auto-var-init.
_MUSL_CXX_RUNTIME = ("Alpine's libstdc++ and libgcc, linked into _pyds for "
                     "musllinux, carry no CFI property, and two of their "
                     "units neither the stack protector nor auto-var-init")
WHEEL_EXPECTED_ABSENT: dict[str, dict[str, str]] = {
    **{row: {} for row in ("linux-glibc-amd64", "linux-glibc-arm64",
                           "linux-glibc-rv64gc", "netbsd-amd64",
                           "linux-glibc-armv6hf")},
    **{row: {m: _MUSL_CXX_RUNTIME for m in ("cfi", "stack-protector", "auto-var-init")}
       for row in ("linux-musl-amd64", "linux-musl-arm64")},
}

_CU = re.compile(r"^\s*Compilation Unit @")
_CU_NAME = re.compile(rf"DW_AT_name\s*:\s*{_FORM}(?P<n>.*?)\s*$")
_RELRO = re.compile(r"^\s*GNU_RELRO\s")
_DYN_TAG = re.compile(r"^\s*0x[0-9a-f]+\s+\((?P<tag>[A-Z_0-9]+)\)\s*(?P<v>.*)$")


@dataclass
class Linked:
    """One linked shared object: the member `judge` reads, its compile units'
    names (beside `member.producers`, one each), and the link's two flags."""
    member: Member
    unit_names: list[str] = field(default_factory=list)
    relro: bool = False
    bind_now: bool = False
    shared: bool = False


def parse_linked(text: str, name: str) -> Linked:
    """readelf's dump of one ELF object (`-h -n -s -l -d`, the CU DIEs). An
    assembler's compile unit is dropped: it records no compiler switch."""
    out = Linked(Member(name))
    m_ = out.member
    cu_producer: str | None = None
    for line in text.splitlines():
        if _CU.match(line):
            cu_producer = None
            continue
        if _PROPERTY_NOTE.search(line):
            m_.property_note = True
        if (m := _MACHINE.match(line)):
            m_.machine = m.group("m")
        elif re.match(r"^\s*Type:\s+DYN\b", line):
            out.shared = True
        elif (m := _FEATURE.search(line)):
            got = {f.strip() for f in m.group("f").split(",") if f.strip()}
            m_.features = got if m_.features is None else m_.features & got
        elif (m := _PRODUCER.search(line)):
            cu_producer = m.group("p")
            if not cu_producer.startswith("GNU AS"):
                m_.producers.append(cu_producer)
        elif (m := _CU_NAME.search(line)) and cu_producer is not None:
            if not cu_producer.startswith("GNU AS"):
                out.unit_names.append(m.group("n"))
            cu_producer = None
        elif _RELRO.match(line):
            out.relro = True
        elif (m := _DYN_TAG.match(line)):
            tag, v = m.group("tag"), m.group("v")
            if tag == "BIND_NOW" or (tag == "FLAGS" and "BIND_NOW" in v.split()) \
                    or (tag == "FLAGS_1" and "NOW" in v.split()):
                out.bind_now = True
        elif (m := _UND.match(line)):
            m_.undefined.add(m.group("n"))
    return out


def read_linked(path: Path) -> Linked:
    r = subprocess.run(["readelf", "-h", "-n", "-s", "-l", "-d", "-W",
                        "--debug-dump=info", "--dwarf-depth=1", str(path)],
                       capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        raise Unreadable(f"readelf exited {r.returncode}: "
                         f"{r.stderr.strip()[:300]}")
    linked = parse_linked(r.stdout, path.name)
    if not linked.member.machine:
        raise Unreadable("readelf printed no ELF header")
    if not linked.shared:
        raise Unreadable("not a shared object (ELF type DYN)")
    return linked


def check_shared(path: Path, row: str | None = None,
                 harden: str | None = None) -> Outcome:
    """The glue's form: one linked extension, every mitigation owed, and RELRO
    and BIND_NOW from its link. The compile flags are read when the object
    records them; when it records none, the verdict says so rather than
    passing them.

    With no `row`, the glue CI builds in ds-test (glibc), held to
    SHARED_EXPECTED_ABSENT. With a `row`, the `_pyds` that wheel row ships,
    held to WHEEL_EXPECTED_ABSENT[row], to the row's machine and to its CFI
    exemption.

    FORTIFY on a musl row is read from `harden`, the hardening the wheel's
    build passed the glue, as a musl tarball row's is read from PROVENANCE.txt's
    `harden` line: musl's FORTIFY is inline in its headers and leaves
    no `__*_chk` reference to read. Every other row reads the references."""
    label = str(path)
    if row is not None and row not in WHEEL_EXPECTED_ABSENT:
        return Outcome(label, Verdict(label, complete=True), [
            f"{row} is no wheel row WHEEL_EXPECTED_ABSENT names: say what "
            f"its `_pyds` owes"])
    try:
        linked = read_linked(path)
    except (Unreadable, OSError) as e:
        return Outcome(label, Verdict(label, complete=True), [f"the object itself: {e}"])
    member = linked.member
    machine = None if row is None else ROW_MACHINE[row.rsplit("-", 1)[-1]]
    musl = row is not None and ROW_LIBC.get(row) == "musl"
    v = judge(label, [member], flags=bool(member.producers),
              fortify="provenance" if musl else "chk",
              machine=machine, row=row, provenance_harden=harden,
              provenance_source="the wheel's build")
    v.absent["relro"] = [] if linked.relro else [
        "no GNU_RELRO segment: it was not linked -z relro"]
    v.absent["bind-now"] = [] if linked.bind_now else [
        "no BIND_NOW in its dynamic section: it was not linked -z now, so "
        "the GOT stays writable after relocation"]
    if row is None:
        owed = SHARED_EXPECTED_ABSENT.get(path.name.split(".")[0], {}).get(
            MACHINES.get(member.machine, ""), {})
    else:
        owed = WHEEL_EXPECTED_ABSENT[row]
    problems = compare(v, owed)
    glue = sum(1 for n in linked.unit_names if "bindings/" in n)
    print(f"    {label}: {len(member.producers)} compile unit(s) record their "
          f"flags, {glue} of them the binding's own"
          + ("" if glue else "; the glue's own units are unread (built without "
                             "-g)"), flush=True)
    return Outcome(label, v, problems)


def _provenance_field(body: str, key: str) -> str | None:
    m = re.search(rf"^{re.escape(key)}\s+(?P<v>.*?)\s*$", body, re.M)
    return m.group("v") if m else None


def _provenance_harden(body: str) -> str | None:
    return _provenance_field(body, "harden")


def row_lineage(row: str) -> str:
    """The scripts/vendor/vendor.py lineage a release row's vendored set is built for."""
    return ROW_LINEAGE.get(row) or row.removeprefix("linux-")


def lineage_problems(row: str, lineage: str | None) -> list[str]:
    """`vendored_harden` states the hardening of the lineage of the process that
    wrote PROVENANCE.txt, so it is this row's evidence only if that lineage is
    this row's."""
    want = row_lineage(row)
    if lineage == want:
        return []
    if lineage is None:
        return [f"PROVENANCE.txt carries no vendored_lineage line, so nothing says "
                f"its vendored_harden line describes {want}"]
    return [f"PROVENANCE.txt's vendored_lineage is {lineage}, not {want}: its "
            f"vendored_harden line describes another row's set"]


def check_row(row: str, tarball: Path, pack: Path) -> list[Outcome]:
    """The release form: `row`'s tarball (stripped) and its debug pack."""
    import build_libds_tarball  # FOLD_MEMBER: the one statement of the fold's names
    import notices_check        # the staged layout, shared with the other release checks

    if row not in ROW_LIBC:
        o = Outcome(row, Verdict(row, complete=True), [
            f"{row} is in neither ROW_LIBC nor NOT_HARDENED_ROWS: say which "
            f"libc it is, or why it is not hardened"])
        return [o]
    libc, machine = ROW_LIBC[row], ROW_MACHINE.get(row.rsplit("-", 1)[-1])
    expected = EXPECTED_ABSENT.get(row, {})
    out: list[Outcome] = []
    for path, flags in ((tarball, False), (pack, True)):
        blobs: dict[str, bytes] = {}
        harden: str | None = None
        vendored_harden: str | None = None
        probe: str | None = None
        try:
            with tarfile.open(path, "r:gz") as tf:
                for member in tf:
                    if notices_check._ARCHIVE.match(member.name):
                        key = "libds.a"
                    elif _PROTOBUF_C.match(member.name):
                        key = "libprotobuf-c.a"
                    elif notices_check._PROVENANCE.match(member.name):
                        key = "PROVENANCE.txt"
                    else:
                        continue
                    fh = tf.extractfile(member)
                    if fh is not None:
                        blobs[key] = fh.read()
        except (OSError, tarfile.TarError) as e:
            out.append(Outcome(path.name, Verdict(path.name, flags),
                               [f"cannot be opened: {e}"]))
            continue
        if "PROVENANCE.txt" in blobs:
            text = blobs["PROVENANCE.txt"].decode("utf-8", "replace")
            harden = _provenance_harden(text)
            vendored_harden = _provenance_field(text, "vendored_harden")
            probe = _provenance_field(text, "cfi_probe")
        fortify = "provenance" if libc == "musl" else "chk"
        parts: dict[str, list[Member]] = {}
        problems: list[str] = []
        if "PROVENANCE.txt" in blobs:
            problems += lineage_problems(row, _provenance_field(text, "vendored_lineage"))
        with tempfile.TemporaryDirectory(prefix="hardening.", dir=path.parent) as d:
            for key in ("libds.a", "libprotobuf-c.a"):
                if key not in blobs:
                    problems.append(f"ships no lib/{key}")
                    continue
                staged = Path(d) / key
                staged.write_bytes(blobs[key])
                try:
                    members = read_archive(staged)
                except Unreadable as e:
                    problems.append(f"lib/{key}: {e}")
                    continue
                if key == "libprotobuf-c.a":
                    parts["protobuf-c"] = members
                else:
                    folded = build_libds_tarball.FOLD_MEMBER
                    parts["libds"] = [m for m in members if not folded.match(m.name)]
                    parts["vendored"] = [m for m in members if folded.match(m.name)]
        if problems:
            out.append(Outcome(path.name, Verdict(path.name, flags), problems))
            continue
        for part, members in parts.items():
            label = f"{path.name}: {part}"
            want = {m: why for (p, m), why in expected.items() if p == part}
            if not members:
                out.append(Outcome(label, Verdict(label, flags), [] if not want else [
                    "has no member, and EXPECTED_ABSENT names it: delete its "
                    "entries"]))
                continue
            # A musl row's FORTIFY is read from what PROVENANCE.txt records of
            # each part's compile: libds's `harden`, and the vendored set's
            # `vendored_harden` for the folded members and protobuf-c.
            # So is a FORTIFY_BY_PROVENANCE part's on every row but the
            # rows FORTIFY_BY_BYTES names.
            key = "harden" if part == "libds" else "vendored_harden"
            by_line = (fortify == "chk" and part in FORTIFY_BY_PROVENANCE
                       and (row, part) not in FORTIFY_BY_BYTES)
            v = judge(label, members, flags=flags,
                      fortify="provenance" if by_line else fortify,
                      machine=machine,
                      provenance_harden=harden if part == "libds" else vendored_harden,
                      row=row, provenance_key=key)
            why = NO_FORTIFY_PARTS.get((row, part))
            stale = []
            if by_line and (refs := _chk_refs(members)):
                stale = [f"references {refs[0]}, and "
                         f"FORTIFY_BY_PROVENANCE[{part!r}] still says its bytes "
                         f"cannot show FORTIFY ({FORTIFY_BY_PROVENANCE[part]}): "
                         f"delete the entry"]
            if why is not None and "fortify" in v.absent:
                if not v.absent.pop("fortify"):
                    stale += [f"references a __*_chk function, and "
                             f"NO_FORTIFY_PARTS[{(row, part)!r}] still says it "
                             f"cannot ({why}): delete the entry"]
            found = compare(v, want) + stale
            # The probe is the row's compiler's, judged once per file, with
            # the part that compiler built.
            if part == "libds":
                v.cfi_probe = probe
                found += judge_probe(row, machine or "", probe)
            out.append(Outcome(label, v, found))
    return out


def report(o: Outcome) -> bool:
    v = o.verdict
    carried = [m for m, r in v.absent.items() if not r]
    lacked = [m for m, r in v.absent.items() if r]
    print(f"    {o.label}\n        members: {v.members}, compile units: "
          f"{v.units if v.complete else 'not read (stripped)'}; carries: "
          f"{', '.join(carried) or 'nothing'}; lacks: {', '.join(lacked) or 'nothing'}",
          flush=True)
    if v.cfi_probe is not None:
        print(f"        cfi_probe: {v.cfi_probe}", flush=True)
    if v.inert:
        print(f"        not judged, defining no symbol: {', '.join(v.inert)}",
              flush=True)
    for p in o.problems:
        print(f"        {p}", file=sys.stderr, flush=True)
    return not o.problems


def main(argv: list[str]) -> int:
    args = argv[1:]
    if args[:1] == ["--archive"] and len(args) == 2:
        outcomes = [check_archive(Path(args[1]))]
    elif args[:1] == ["--row"] and len(args) == 4:
        row = args[1]
        if row in NOT_HARDENED_ROWS:
            print(f"hardening: {row} is not hardened, by name: "
                  f"{NOT_HARDENED_ROWS[row]}", flush=True)
            return 0
        outcomes = check_row(row, Path(args[2]), Path(args[3]))
    elif args[:1] == ["--shared"] and len(args) in (2, 3):
        outcomes = [check_shared(Path(args[1]), *args[2:])]
    else:
        print("usage: hardening_check.py --archive A.a\n"
              "       hardening_check.py --row ROW TARBALL DEBUG_PACK\n"
              "       hardening_check.py --shared SO [ROW]",
              file=sys.stderr)
        return 2
    ok = [report(o) for o in outcomes]
    if all(ok):
        print(f"\nhardening: {len(outcomes)} part(s); every mitigation is "
              f"carried, or named in EXPECTED_ABSENT with its reason",
              flush=True)
        return 0
    print(f"\nhardening: {ok.count(False)} of {len(outcomes)} part(s) fail. A "
          f"member without its mitigations weakens every program that links "
          f"it; an EXPECTED_ABSENT entry the part does not bear out is an entry "
          f"to delete.", file=sys.stderr, flush=True)
    return 1


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import _release_paths  # noqa: E402
    sys.exit(main(sys.argv))
