#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Set a target's cr_probe hashes against a host run's.

    python3 dev/probes/cr_probe_compare.py --host HOST.log --target TARGET.log [--name N]

The host log is cr_probe.c's, run with --blocks, where every result was also
compared with MPFR. The target log is cr_probe_mcu.c's (or cr_probe.c's, for a
hosted target).

THE REFERENCE, before anything is set against it. A target passes by equality
with the host, which says something only if the host itself matched MPFR. So
the host log is refused unless, for every function, every section it offers
hashes for reports `cr 0 mismatched` and no unquieted sNaN, the special table reports
`cr!=mpfr 0`, and the verdict is `no substitute seen` (a perturb negative
fixture that did not fire leaves a zero meaning nothing); and unless the host's own
fma agreed with MPFR's on every triple, since its hash is every target's fma
reference.

A function PASSES on the target when:

  - every section or block the target ran has the host's INPUT hash (the target
    was offered exactly the host's inputs -- without this, nothing else means
    anything), and the host's NaN-CANONICAL result hash;
  - its hard cases are covered: the whole `wc` section, or shards whose blocks
    together are every host block;
  - the random population matches;
  - the target printed every special-value row the host did, and each matches,
    NaN compared as a class.

Raw result hashes are compared too and reported, not judged: they differ
exactly where the hardware picks a different NaN (x86_64, aarch64 and riscv64
each do), which the canonical hash exists to set aside.

THE LIBM NEGATIVE FIXTURE, per block where the target printed blocks, else per
section:
the target's own libm hash must differ from its CORE-MATH hash. If it did not,
a target that had linked its libm in place of CORE-MATH would have produced the
same hashes, and this comparison could not have told. A unit where it did not
fire leaves the function PARTIAL, never PASS, and so does a target that
evaluated its libm in no unit at all. A target that evaluated its libm only in
some blocks is judged on those blocks.

`--libm-fixture function` judges it per function instead: it must fire on at
least one unit the libm was evaluated in. That is the hosted release rows'
reading (scripts/release/core_math_probe.py), where the libm is glibc's, musl's or
NetBSD's. glibc's acos and asin give CORE-MATH's results on every input of
some blocks, so the unit reading would leave both PARTIAL on every glibc row. On such a block a libm in
CORE-MATH's place would have given results equal to the MPFR-checked host's,
correct ones, so nothing wrong could have passed there; that the comparison
sees the libm at all is shown by the blocks where it fired, and that it sees a
wrong function by scripts/release/core_math_probe.py's planted exp, which every run feeds
it. A board run keeps the unit reading.

THE PLATFORM -- the target's fma, its double arithmetic, the exact libm
operations CORE-MATH calls, and its 128-bit-to-double conversion -- is a
verdict of its own: a double backend is admitted only once these match the
host. A difference, inputs that differ, or a section not run fails the run,
whatever the functions did.

THE CAPTURE, first: a target log arrives over a serial link, which can drop or
damage a line silently. Each run in it ends with a trailer giving the line
count and FNV-1a 64 hash of everything it printed, and a capture that does not
reproduce them is reported DAMAGED (or INCOMPLETE, with no `done` line, or
UNCHECKED, from a probe that predates the trailer) and fails whatever its
hashes say. Only lines inside an intact run are read as results; a log with no
run banner at all is a hosted front end's, read whole. A run built from a
CORE-MATH other than the pin fails; a board's run that does not say which
leaves the result PARTIAL.

Exit 0 when the host is a reference, the platform matches, every function the
target ran passes and every function the host ran was run; 1 when the host is
refused, the platform differs, one fails or the capture is damaged; 3 when one
was not run, is partial, or the run does not name its CORE-MATH.
"""

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cr_probe_run import PIN  # noqa: E402

H = r"hash cr ([0-9a-f]{16}) cr-nan-canonical ([0-9a-f]{16}) libm ([0-9a-f]{16}) inputs ([0-9a-f]{16})"
SECTION = re.compile(
    r"^(\w+) (wc|random)((?:\[shard\])?(?:\[partial\])?): (?:.*?)offered (\d+) \| " + H)
NOT_EVALUATED = "0" * 16  # cr_probe_mcu's libm hash where it skipped the libm
BLOCK = re.compile(r"^(\w+) (wc|random) block (\d+): " + H)
SPECIAL = re.compile(r"^(\w+) special \(([0-9a-f]{16}), ([0-9a-f]{16})\) cr ([0-9a-f]{16})")
FMA = re.compile(r"^libc fma: offered (\d+) \|.*?hash fma ([0-9a-f]{16}) inputs ([0-9a-f]{16})")
U128_FAILED = re.compile(r"^u128: selftest FAILED")

# what only the host front end prints: its own judgement against MPFR
HOST_SECTION = re.compile(r"^(\w+) (wc|random): checked \d+ \| cr (\d+) mismatched,.*?"
                          r"\| perturb (\d+) \| sNaN inputs \d+, not quieted: cr (\d+) ")
HOST_SPECIAL = re.compile(r"^(\w+) special: (\d+) rows \| cr!=mpfr (\d+) ")
HOST_VERDICT = re.compile(r"^(\w+) verdict: (.*)$")
HOST_FMA = re.compile(r"^libc fma: offered \d+ \| against mpfr (\d+) mismatched ")
CLEAN_VERDICT = "no substitute seen"

# which CORE-MATH a run was built from: the bare-metal banner, or the host driver
CM_MCU = re.compile(r"^cr_probe_mcu: probe \S+ core-math (\S+) ")
CM_RUN = re.compile(r"^cr_probe_run: CORE-MATH (\S+),")


def host_refusals(lines):
    """why the host log is not a reference; empty if it is one"""
    why, fns, verdicts, specials, fma = [], set(), {}, set(), None
    judged = set()
    for line in lines:
        m = HOST_SECTION.match(line)
        if m:
            fn, sec, bad, perturb, snan = m.groups()
            fns.add(fn)
            judged.add((fn, sec))
            if int(bad):
                why.append(f"{fn} {sec}: CORE-MATH differed from MPFR on {bad} inputs")
            if int(snan):
                why.append(f"{fn} {sec}: {snan} sNaN inputs not quieted")
            if int(perturb) == 0:
                why.append(f"{fn} {sec}: the perturb negative fixture did not fire")
            continue
        m = HOST_SPECIAL.match(line)
        if m:
            fn, _, bad = m.groups()
            specials.add(fn)
            if int(bad):
                why.append(f"{fn} special: CORE-MATH differed from MPFR in {bad} rows")
            continue
        m = HOST_VERDICT.match(line)
        if m:
            verdicts[m.group(1)] = m.group(2)
            continue
        m = HOST_FMA.match(line)
        if m:
            fma = int(m.group(1))
    if not fns:
        why.append("no section judged against MPFR -- not a cr_probe.c host log")
    # every section the host offers hashes for must carry its own MPFR judgement:
    # a hash with none beside it is a number nobody checked, whatever the rest says
    sections, blocks, _, hashed_fns = parse(lines)
    offered = set(sections) | {(f, s) for (f, s, _) in blocks}
    for fn, sec in sorted(offered - judged):
        why.append(f"{fn} {sec}: hashes with no MPFR judgement")
    fns |= hashed_fns
    for fn in sorted(fns):
        if fn not in specials:
            why.append(f"{fn}: no special table")
        if verdicts.get(fn) != CLEAN_VERDICT:
            why.append(f"{fn}: verdict {verdicts.get(fn, 'absent')!r}, not {CLEAN_VERDICT!r}")
    if fma is None:
        why.append("the host's fma was not compared with MPFR")
    elif fma:
        why.append(f"the host's fma differed from MPFR on {fma} triples -- no fma reference")
    return why


def fma_line(lines):
    for line in lines:
        m = FMA.match(line)
        if m:
            return m.groups()
    return None


NAMED_OP = re.compile(r"(\w+) ([0-9a-f]{16})")


def named_line(lines, section):
    """(inputs hash, {op: hash}) from an `arith:` or `libm:` line"""
    pat = re.compile(rf"^{section}: offered (\d+) \| hash (.*) inputs ([0-9a-f]{{16}})")
    for line in lines:
        m = pat.match(line)
        if m:
            return m.group(3), dict(NAMED_OP.findall(m.group(2)))
    return None


BANNER = re.compile(rb"^cr_probe_mcu: \d+ functions, samples \d+$")
TRAILER = re.compile(rb"^cr_probe_mcu: done lines (\d+) fnv1a64 ([0-9a-f]{16})$")
OLD_DONE = re.compile(rb"^cr_probe_mcu: done$")
INFO = re.compile(rb"^cr_probe_mcu: (probe |compiler |clock |runtime |memory )")


def read_lines(path):
    """the log's lines as bytes; a carriage return before a newline is the
    console's, and dropped"""
    with open(path, "rb") as f:
        return [ln[:-1] if ln.endswith(b"\r") else ln for ln in f.read().split(b"\n")]


def runs(lines):
    """Each run in a target log -- banner to `done` -- checked against its own
    trailer: the probe counts the lines it printed and hashes their bytes
    (cr_probe_mcu.c's out()), so a serial capture that dropped or damaged
    anything does not reproduce them. Yields (state, detail, info lines,
    first line, end line), state being intact, DAMAGED, INCOMPLETE or
    unchecked (a probe that predates the trailer)."""
    i = 0
    while i < len(lines):
        if not BANNER.match(lines[i]):
            i += 1
            continue
        h, n, info = 0xcbf29ce484222325, 0, []
        j = i
        m = old = None
        while j < len(lines):
            line = lines[j]
            m, old = TRAILER.match(line), OLD_DONE.match(line)
            if m or old:
                break
            if INFO.match(line):
                info.append(line.decode("ascii", "replace"))
            for byte in line + b"\n":
                h = ((h ^ byte) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
            n += 1
            j += 1
        if j == len(lines):
            yield ("INCOMPLETE", f"no `done` line after {n} lines -- the capture stopped early",
                   info, i, j)
            return
        if old:
            yield ("unchecked", "the probe that wrote it predates the integrity trailer",
                   info, i, j)
        elif int(m.group(1)) == n and int(m.group(2), 16) == h:
            yield "intact", f"{n} lines", info, i, j
        else:
            yield ("DAMAGED", f"the probe printed {m.group(1).decode()} lines hashing to "
                   f"{m.group(2).decode()}; the capture has {n} lines hashing to {h:016x}",
                   info, i, j)
        i = j + 1


def captures(path):
    """(state, detail, info lines) per run in the log at `path`"""
    for state, detail, info, _, _ in runs(read_lines(path)):
        yield state, detail, info


def is_nan(bits):
    v = int(bits, 16)
    return ((v >> 52) & 0x7FF) == 0x7FF and (v & ((1 << 52) - 1)) != 0


def parse(lines):
    sections, blocks, specials, fns = {}, {}, {}, set()
    for line in lines:
        m = SECTION.match(line)
        if m:
            fn, sec, qual, n, cr, canon, libm, inp = m.groups()
            if not qual:  # a shard's or a partial run's total is not the section's
                sections[(fn, sec)] = dict(n=int(n), cr=cr, canon=canon, libm=libm,
                                           inp=inp)
            fns.add(fn)
            continue
        m = BLOCK.match(line)
        if m:
            fn, sec, k, cr, canon, libm, inp = m.groups()
            blocks[(fn, sec, int(k))] = dict(cr=cr, canon=canon, libm=libm, inp=inp)
            fns.add(fn)
            continue
        m = SPECIAL.match(line)
        if m:
            fn, a, b, cr = m.groups()
            specials[(fn, a, b)] = cr
            fns.add(fn)
    return sections, blocks, specials, fns


def decode(lines):
    return [ln.decode("ascii", "replace") for ln in lines]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True)
    ap.add_argument("--target", required=True)
    ap.add_argument("--name", default="target")
    ap.add_argument("--libm-fixture", choices=("unit", "function"), default="unit",
                    help="where the libm negative fixture must fire: every unit "
                         "(a board), or at least one unit per function (a hosted row)")
    a = ap.parse_args()
    name = a.name

    host_lines = decode(read_lines(a.host))
    hs, hb, hsp, hfns = parse(host_lines)
    if not hfns:
        print(f"compare {name}: the host log has no results -- nothing to compare against")
        return 1
    refused = host_refusals(host_lines)
    if refused:
        print(f"compare {name}: the host log is NOT a reference -- it did not pass MPFR:")
        for w in refused:
            print(f"compare {name}:   {w}")
        return 1

    # the capture itself, before anything in it is believed: only lines inside
    # an intact run are read, and a log with no run in it is a hosted front
    # end's, written by a local process rather than over a serial link
    raw = read_lines(a.target)
    found = list(runs(raw))
    damaged = unnamed = False
    if found:
        target_raw = []
        for k, (state, detail, info, first, end) in enumerate(found):
            print(f"compare {name} capture {k}: {state} ({detail})")
            for line in info:
                print(f"compare {name} capture {k}: {line[len('cr_probe_mcu: '):]}")
            if state == "intact":
                target_raw.extend(raw[first:end])
            else:
                damaged = True
    else:
        target_raw = raw
    target_lines = decode(target_raw)
    ts, tb, tsp, tfns = parse(target_lines)

    # which CORE-MATH the run was built from
    pins = {m.group(1) for line in target_lines for m in [CM_MCU.match(line) or CM_RUN.match(line)]
            if m}
    wrong = sorted(pins - {PIN, "unstated"})
    if wrong:
        print(f"compare {name}: built from CORE-MATH {', '.join(wrong)}, not the pin {PIN}")
        damaged = True
    elif found and PIN not in pins:
        # a capture handed back from a board must say what it was built from;
        # a hosted front end's log is written by the driver that checked out
        # the pin, here, and is not asked to
        print(f"compare {name}: the run does not name its CORE-MATH commit -- PARTIAL at best")
        unnamed = True

    # the platform: what a double backend is admitted on
    platform_bad = []
    hf, tf = fma_line(host_lines), fma_line(target_lines)
    if hf and tf:
        if hf[2] != tf[2]:
            platform_bad.append("fma: offered different triples")
            print(f"compare {name} libc fma: offered different triples")
        else:
            same = hf[1] == tf[1]
            print(f"compare {name} libc fma: "
                  + ("identical to the host's correctly-rounded fma" if same
                     else "DIFFERS from the host's correctly-rounded fma -- this "
                          "target's fma is not correctly rounded"))
            if not same:
                platform_bad.append("fma")
    else:
        platform_bad.append("fma: not run")
        print(f"compare {name} libc fma: not run on {'the host' if not hf else 'the target'}")

    # + - * / and the rest, which CORE-MATH's error-free transformations assume
    # exact-rounded; then the exact libm operations CORE-MATH calls
    for section, what, ref in (("arith", "double runtime is not the IEEE operation there",
                                "the host's IEEE hardware"),
                               ("libm", "libm gives another answer to an exact operation "
                                        "CORE-MATH relies on", "glibc")):
        hl, tl = named_line(host_lines, section), named_line(target_lines, section)
        if hl and tl:
            if hl[0] != tl[0]:
                platform_bad.append(f"{section}: offered different inputs")
                print(f"compare {name} {section}: offered different inputs")
                continue
            bad = [op for op, h in hl[1].items() if tl[1].get(op) != h]
            print(f"compare {name} {section}: "
                  + (f"{' '.join(hl[1])} identical to {ref}" if not bad
                     else f"DIFFERS in {', '.join(bad)} -- this target's {what}"))
            if bad:
                platform_bad.append(f"{section}: {', '.join(bad)}")
        else:
            platform_bad.append(f"{section}: not run")
            print(f"compare {name} {section}: not run on "
                  f"{'the host' if not hl else 'the target'}")
    if any(U128_FAILED.match(line) for line in target_lines):
        platform_bad.append("u128 selftest")
        print(f"compare {name} u128: the 128-bit-to-double conversion FAILED its selftest")

    passed, partial, failed, missing = [], [], [], sorted(hfns - tfns)
    for fn in sorted(tfns & hfns):
        why, gaps, raw_only, units = [], [], 0, 0

        def unit(h, t, label):
            nonlocal raw_only, units
            units += 1
            if t["inp"] != h["inp"]:
                why.append(f"{label}: offered different inputs")
            elif t["canon"] != h["canon"]:
                why.append(f"{label}: RESULTS DIFFER")
            elif t["cr"] != h["cr"]:
                raw_only += 1

        # each section: whole where both sides ran it whole, else block by block
        for sec in ("wc", "random"):
            hw, tw = hs.get((fn, sec)), ts.get((fn, sec))
            if tw and hw and tw["n"] == hw["n"]:
                unit(hw, tw, sec)
                continue
            host_k = {k for (f, s, k) in hb if f == fn and s == sec}
            done = {k for (f, s, k) in tb if f == fn and s == sec}
            if not host_k:
                why.append(f"{sec}: the host has no block hashes (run it with --blocks)")
                continue
            if not done:
                gaps.append(f"{sec}: not run")
                continue
            for k in sorted(done):
                if (fn, sec, k) in hb:
                    unit(hb[(fn, sec, k)], tb[(fn, sec, k)], f"{sec} block {k}")
                else:
                    why.append(f"{sec} block {k}: not in the host run")
            if not host_k <= done:
                gaps.append(f"{sec}: {len(done & host_k)} of {len(host_k)} blocks run")

        # the libm negative fixture, block by block where the target printed blocks: a
        # target that evaluated its libm in some blocks only is judged on those
        bt = [v for (f, _, _), v in tb.items() if f == fn] or \
             [v for (f, _), v in ts.items() if f == fn]
        libm_seen = sum(1 for v in bt if v["libm"] != NOT_EVALUATED)
        libm_same = sum(1 for v in bt if v["libm"] != NOT_EVALUATED and v["libm"] == v["cr"])

        # the special table: every row the host has, and no other
        want_rows = {(x, y): cr for (f, x, y), cr in hsp.items() if f == fn}
        got_rows = {(x, y): cr for (f, x, y), cr in tsp.items() if f == fn}
        sp_bad = sp_raw = 0
        for (x, y), cr in got_rows.items():
            want = want_rows.get((x, y))
            if want is None:
                why.append(f"special ({x}, {y}): not in the host run")
            elif is_nan(want) and is_nan(cr):
                sp_raw += want != cr
            elif want != cr:
                sp_bad += 1
                if sp_bad <= 3:
                    why.append(f"special ({x}, {y}): target {cr}, host {want}")
        unrun = len(set(want_rows) - set(got_rows))
        if not got_rows:
            why.append("special: not run")
        elif unrun:
            why.append(f"special: {unrun} of {len(want_rows)} host rows not printed")
        if sp_bad:
            why.append(f"special: {sp_bad} of {len(got_rows)} rows differ")

        if libm_seen == 0:
            # a negative fixture that never ran has shown nothing, like one
            # that ran and did not fire
            fired = "NOT EVALUATED"
            gaps.append("libm negative fixture: libm evaluated in no unit")
        elif libm_same == 0:
            fired = f"fired ({libm_seen} unit(s))"
        elif a.libm_fixture == "function" and libm_same < libm_seen:
            fired = (f"fired on {libm_seen - libm_same} of {libm_seen} unit(s) "
                     f"(judged per function)")
        else:
            fired = f"DID NOT FIRE on {libm_same} of {libm_seen} unit(s)"
            gaps.append(f"libm negative fixture: did not fire on {libm_same} of {libm_seen} unit(s)")
        # PARTIAL: nothing differed, but not everything was run -- never a pass
        verdict = "FAIL" if why else "PARTIAL" if gaps or unnamed else "PASS"
        print(f"compare {name} {fn}: {verdict} | {units} units, raw-only (NaN) {raw_only} | "
              f"special {len(got_rows) - sp_bad}/{len(want_rows)} (NaN bits differ {sp_raw}) | "
              f"libm negative fixture {fired}")
        for w in why + gaps:
            print(f"compare {name} {fn}:   {w}")
        {"PASS": passed, "PARTIAL": partial, "FAIL": failed}[verdict].append(fn)

    print(f"compare {name}: {len(passed)} pass, {len(partial)} partial (no difference, "
          f"not all run), {len(failed)} fail, {len(missing)} not run on the target"
          f"{': ' + ', '.join(missing) if missing else ''}")
    if platform_bad:
        print(f"compare {name}: the platform DIFFERS from the host ({'; '.join(platform_bad)}) "
              "-- this backend is not shown correct")
    if damaged:
        print(f"compare {name}: the capture is damaged, incomplete, unchecked or of another "
              "CORE-MATH -- no verdict above stands until it is captured again")
        return 1
    if failed or platform_bad:
        return 1
    return 3 if missing or partial else 0


if __name__ == "__main__":
    sys.exit(main())
