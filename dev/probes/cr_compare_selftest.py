#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Prove cr_probe_compare.py's verdicts fire: a negative fixture for each.

    python3 dev/probes/cr_compare_selftest.py --work DIR

A comparator that has never been seen to refuse is indistinguishable from one
that cannot. This writes a small host log and a board capture that agree, checks
the pair passes, then feeds it each negative fixture and checks the exit status:

  host refused       CORE-MATH differed from MPFR in a section or a special row;
                     the host's fma differed from MPFR's; the perturb negative
                     fixture did not fire; a section whose hashes carry no MPFR
                     judgement
  platform           the target's fma or one arithmetic operation differs
  special rows       the target printed fewer rows than the host
  libm fixture       the target's libm hash equals its CORE-MATH hash, or its
                     libm was evaluated in no unit (PARTIAL, both); judged per
                     function (`--libm-fixture function`), equal in one unit of
                     two passes, and equal in every unit, or evaluated in none,
                     stays PARTIAL
  identity           built from a CORE-MATH other than the pin
  capture            a damaged byte; a result line outside the run's trailer,
                     which must not be read
  hosted             a log with no run banner is read whole, and passes

The logs are synthetic and carry one function; the shapes are cr_probe.c's and
cr_probe_mcu.c's. Exit 0 only if every case gives its expected status. Writes
under DIR, never /tmp.
"""

import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from cr_probe_run import PIN  # noqa: E402

C, L, I, R = "1" * 16, "2" * 16, "3" * 16, "4" * 16  # cr, libm, inputs, random-section cr
RL, RI = "5" * 16, "6" * 16
FMA, FIN = "7" * 16, "8" * 16
ARITH = " ".join(f"{op} {k:016x}" for k, op in enumerate(
    ["add", "sub", "mul", "div", "cmp", "d2l", "l2d"], 1))
LIBM = " ".join(f"{op} {k:016x}" for k, op in enumerate(
    ["sqrt", "round", "roundeven", "floor", "ceil", "trunc", "fmin", "fmax"], 0x10))
ROWS = [("0000000000000000", "0000000000000000", "3ff0000000000000"),
        ("7ff0000000000000", "0000000000000000", "7ff0000000000000")]


def h(cr, libm, inp):
    return f"hash cr {cr} cr-nan-canonical {cr} libm {libm} inputs {inp}"


def host_log(cr_bad=0, special_bad=0, fma_bad=0, verdict="no substitute seen"):
    head = (f"checked 10 | cr {cr_bad} mismatched, 0 NaN-payload-only | libm 4 mismatched "
            f"(worst 1 ulp) | perturb 1 | sNaN inputs 0, not quieted: cr 0 libm 0 | ")
    return [
        f"cr_probe_run: CORE-MATH {PIN}, cflags -O2",
        "u128: selftest ok",
        f"libc fma: offered 1000000 | against mpfr {fma_bad} mismatched | hash fma {FMA} "
        f"inputs {FIN}",
        f"arith: offered 1000000 | hash {ARITH} inputs {FIN}",
        f"libm: offered 1000000 | hash {LIBM} inputs {FIN}",
        f"exp wc block 0: {h(C, L, I)}",
        f"exp wc: {head}offered 10 | {h(C, L, I)}",
        f"exp random block 0: {h(R, RL, RI)}",
        f"exp random: {head}offered 10 | {h(R, RL, RI)}",
        *[f"exp special ({a}, {b}) cr {c} libm {c} mpfr {c}" for a, b, c in ROWS],
        f"exp special: 2 rows | cr!=mpfr {special_bad} | cr!=libm 0 | NaN bits differ cr/libm 0",
        f"exp verdict: {verdict}",
    ]


def board_body(fma=FMA, arith=ARITH, rows=ROWS, libm=L, pin=PIN):
    return [
        "cr_probe_mcu: 1 functions, samples 10",
        f"cr_probe_mcu: probe abc core-math {pin} target selftest variant base",
        "cr_probe_mcu: compiler selftest",
        "u128: selftest ok",
        f"libc fma: offered 1000000 | hash fma {fma} inputs {FIN}",
        f"arith: offered 1000000 | hash {arith} inputs {FIN}",
        f"libm: offered 1000000 | hash {LIBM} inputs {FIN}",
        "exp compiled",
        f"exp wc block 0: {h(C, libm, I)}",
        f"exp wc: offered 10 | {h(C, libm, I)}",
        f"exp random block 0: {h(R, RL, RI)}",
        f"exp random: offered 10 | {h(R, RL, RI)}",
        *[f"exp special ({a}, {b}) cr {c}" for a, b, c in rows],
        "cr_probe_mcu: runtime 1 ms",
    ]


def sealed(body):
    """the body and its trailer, as cr_probe_mcu.c's out() computes it"""
    hsh = 0xcbf29ce484222325
    for line in body:
        for byte in (line + "\n").encode():
            hsh = ((hsh ^ byte) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return ["ESP-ROM boot noise", *body,
            f"cr_probe_mcu: done lines {len(body)} fnv1a64 {hsh:016x}"]


def run_case(work, k, host, target, extra=()):
    hp, tp = os.path.join(work, f"case{k}.host.log"), os.path.join(work, f"case{k}.target.log")
    for path, lines in ((hp, host), (tp, target)):
        with open(path, "w") as f:
            f.write("\n".join(lines) + "\n")
    p = subprocess.run([sys.executable, os.path.join(HERE, "cr_probe_compare.py"),
                        "--host", hp, "--target", tp, "--name", f"case{k}", *extra],
                       text=True, capture_output=True)
    return p.returncode, p.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True, help="scratch directory, on real disk")
    a = ap.parse_args()
    work = os.path.abspath(a.work)
    os.makedirs(work, exist_ok=True)

    good_host, good_board = host_log(), sealed(board_body())
    arith_off = ARITH.replace("add 0000000000000001", "add 00000000000000ff")
    damaged = list(good_board)
    damaged[9] = damaged[9][:-1] + ("0" if damaged[9][-1] != "0" else "1")
    # the random section moved out of the run, after its trailer
    body = board_body()
    outside = sealed([ln for ln in body if " random" not in ln]) + \
        [ln for ln in body if " random" in ln]
    # the host's random section carries hashes and no MPFR judgement: a board's
    # line shape, in a host log
    unjudged = [f"exp random: offered 10 | {h(R, RL, RI)}" if ln.startswith("exp random: ")
                else ln for ln in good_host]
    # the target evaluated its libm in no unit at all
    no_libm = sealed([ln.replace(L, "0" * 16).replace(RL, "0" * 16) for ln in board_body()])
    # the target's libm gave CORE-MATH's results in every unit: the random
    # section's too, where board_body(libm=C) changes only the hard cases'
    libm_everywhere = sealed([ln.replace(RL, R) for ln in board_body(libm=C)])
    per_function = ("--libm-fixture", "function")

    cases = [
        ("the agreeing pair", good_host, good_board, 0),
        ("host: CORE-MATH differed from MPFR", host_log(cr_bad=1), good_board, 1),
        ("host: a special row differed from MPFR", host_log(special_bad=1), good_board, 1),
        ("host: its fma differed from MPFR's", host_log(fma_bad=2), good_board, 1),
        ("host: the perturb negative fixture did not fire",
         host_log(verdict="PERTURB DID NOT FIRE"), good_board, 1),
        ("host: a section with hashes and no MPFR judgement", unjudged, good_board, 1),
        ("target: its fma differs", good_host, sealed(board_body(fma="9" * 16)), 1),
        ("target: one arithmetic operation differs", good_host,
         sealed(board_body(arith=arith_off)), 1),
        ("target: one special row not printed", good_host, sealed(board_body(rows=ROWS[:1])), 1),
        ("target: libm hash equals CORE-MATH's", good_host, sealed(board_body(libm=C)), 3),
        ("target: libm evaluated in no unit", good_host, no_libm, 3),
        ("per function: libm equal to CORE-MATH's in one unit of two", good_host,
         sealed(board_body(libm=C)), 0, per_function),
        ("per function: libm equal to CORE-MATH's in every unit", good_host,
         libm_everywhere, 3, per_function),
        ("per function: libm evaluated in no unit", good_host, no_libm, 3, per_function),
        ("target: another CORE-MATH", good_host, sealed(board_body(pin="0" * 40)), 1),
        ("target: one byte damaged", good_host, damaged, 1),
        ("target: results outside the run are not read", good_host, outside, 3),
        ("hosted target, no banner, read whole", good_host, board_body()[3:-1], 0),
    ]
    bad = 0
    for k, (what, host, target, want, *extra) in enumerate(cases):
        got, out = run_case(work, k, host, target, *extra)
        ok = got == want
        bad += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {what}: exit {got} (want {want})")
        if not ok:
            print("     " + out.replace("\n", "\n     "))
    print("PASS" if not bad else f"FAIL: {bad} of {len(cases)}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
