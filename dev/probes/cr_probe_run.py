#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Build cr_probe for every CORE-MATH function libds carries, and run it.

The probe's evidence -- E1 substitution detection, E6 cross-target hashes, E8
cost, the special-value table and the directed rounding modes -- gathered
against CORE-MATH at ONE pinned
commit, compiled with the flags libds compiles with. Nothing here links CORE-MATH
into either runtime; the probe links it into itself.

CORE-MATH is fetched by commit, not by branch, and the checkout is refused unless
HEAD is exactly PIN: the `.wc` hard-to-round files and the sources travel
together, and a result is only a result about the commit it names.

EACH FUNCTION IS COMPILED ON ITS OWN FIRST. A toolchain that cannot compile one
(on a 32-bit target, gcc has no 128-bit integer type) loses that row, and the
row is reported as NOT COMPILED -- never silently absent. The probe is then
linked once, with -DCR_HAVE_<fn> for the functions that compiled.

    python3 dev/probes/cr_probe_run.py --fetch --work DIR [--only exp,log]
    python3 dev/probes/cr_probe_run.py --core-math DIR --work DIR [--blocks]
                                         [--emit-bin DIR] [--u128 portable|checked]

--u128 portable builds the functions the vendor/core-math-u128/ layer carries
from its copies, as C++ with u128 = cr_u128 (see its README), and `checked`
adds CR_U128_CHECK; the others are upstream's either way. The layer carries
the seven libds compiles, so hypot, which computes in 128 bits upstream, is
upstream's too, and a compiler without a 128-bit integer reports it NOT
COMPILED.

On a host without Python the same build is one compiler command; the probe's
header gives it.
"""

import argparse
import hashlib
import os
import platform
import subprocess
import sys

UPSTREAM = "https://gitlab.inria.fr/core-math/core-math.git"
PIN = "6b84457310ad90b644b3335af2faa8c7301e1c47"

# the binary64 functions libds takes from CORE-MATH; sqrt is IEEE-754 basic
# and not probed
FUNCTIONS = ["exp", "exp2", "exp10", "expm1", "log", "log2", "log10", "log1p",
             "sin", "cos", "tan", "asin", "acos", "atan",
             "sinh", "cosh", "tanh", "asinh", "acosh", "atanh", "cbrt",
             "atan2", "hypot", "pow"]

# libds's own flags (libds.build), except -std: CORE-MATH needs
# unsigned __int128 / _BitInt, which -std=c99 does not admit cleanly
CFLAGS = ["-O2", "-std=gnu11", "-ffp-contract=off"]

# the vendored layer, the one copy, which every probe here takes this name
# for, and the functions it carries: one directory each under binary64/, read
# from the tree, so a function leaves every probe when it leaves the layer
U128_PORT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                          os.pardir, os.pardir, "vendor", "core-math-u128"))
U128_FUNCTIONS = sorted(os.listdir(os.path.join(U128_PORT, "binary64")))
# as cr_u128_build.py compiles them: C++, the prelude force-included, and no
# C++ runtime needed (no exceptions or RTTI), so the probe links as C
U128_CXXFLAGS = ["-x", "c++", "-std=gnu++20", "-fno-exceptions", "-fno-rtti"]
# clang only: C++11 reads tint.h's `"%"PRIx64` as a user-defined literal and
# rejects it; demoted to a warning it reads it as C does. gcc already only
# warns (-Wliteral-suffix), and REFUSES the whole compile over an option it
# does not know -- so this is added for clang and never for gcc.
U128_CLANG_ONLY = ["-Wno-error=reserved-user-defined-literal"]


def u128_cxxflags(cxx):
    return U128_CXXFLAGS + (U128_CLANG_ONLY if "clang" in os.path.basename(cxx) else [])


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, text=True, capture_output=True, **kw)


def fetch(work):
    dest = os.path.join(work, "core-math")
    if not os.path.isdir(dest):
        run(["git", "clone", "-q", UPSTREAM, dest])
    run(["git", "-C", dest, "checkout", "-q", PIN])
    return dest


def source_digest(core_math, fn, sub=os.path.join("src", "binary64")):
    """sha256 over the function's directory's .c/.h, name-sorted"""
    d = os.path.join(core_math, sub, fn)
    h = hashlib.sha256()
    for name in sorted(os.listdir(d)):
        if name.endswith((".c", ".h")) and not name.endswith("_mpfr.c") \
                and name != "check_special.c":
            h.update(name.encode())
            with open(os.path.join(d, name), "rb") as f:
                h.update(f.read())
    return h.hexdigest()[:16]


def main():
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--fetch", action="store_true", help=f"clone {UPSTREAM} at the pin")
    src.add_argument("--core-math", help="an existing checkout, which must be at the pin")
    ap.add_argument("--work", required=True, help="scratch directory, on real disk")
    ap.add_argument("--cc", default="cc")
    ap.add_argument("--cflags", help="replace the compile flags (space-separated)")
    ap.add_argument("--only", help="comma-separated subset")
    ap.add_argument("--samples", help="random population per function")
    ap.add_argument("--reps", help="timing repetitions; 0 skips timing")
    ap.add_argument("--blocks", action="store_true", help="print per-block hashes")
    ap.add_argument("--emit-bin", help="write each function's hard cases as binary records")
    ap.add_argument("--u128", choices=["native", "portable", "checked"], default="native",
                    help="build the layer's 128-bit functions with the compiler's own type "
                         "(upstream), or from vendor/core-math-u128/ with cr_u128")
    ap.add_argument("--cxx", default="c++", help="the C++ compiler, for --u128")
    ap.add_argument("--u128-inc", help="a directory searched ahead of vendor/core-math-u128/ "
                                       "(a negative fixture's cr_u128.hpp)")
    ap.add_argument("--u128-src", help="a copy of vendor/core-math-u128/ to build from instead "
                                       "(a negative fixture's function source)")
    ap.add_argument("--wc-dir", help="read the hard cases from DIR/<fn>/<fn>.wc instead of "
                                     "the checkout's src/binary64 -- a board's sample "
                                     "(cr_board_golden.py); the sources stay the pin's")
    args = ap.parse_args()
    port = os.path.abspath(args.u128_src) if args.u128_src else U128_PORT

    os.makedirs(args.work, exist_ok=True)
    core_math = fetch(args.work) if args.fetch else args.core_math
    head = run(["git", "-C", core_math, "rev-parse", "HEAD"]).stdout.strip()
    if head != PIN:
        sys.exit(f"CORE-MATH at {head}, not the pin {PIN}; refusing")

    fns = FUNCTIONS
    if args.only:
        fns = [f for f in args.only.split(",") if f]
        unknown = set(fns) - set(FUNCTIONS)
        if unknown:
            sys.exit(f"not in the admitted set: {sorted(unknown)}")
    cflags = args.cflags.split() if args.cflags else CFLAGS
    here = os.path.dirname(os.path.abspath(__file__))

    cc_version = run([args.cc, "--version"]).stdout.splitlines()[0]
    print(f"cr_probe_run: machine {platform.machine()}, {cc_version}, "
          f"libc {os.confstr('CS_GNU_LIBC_VERSION')}")
    print(f"cr_probe_run: CORE-MATH {PIN}, cflags {' '.join(cflags)}")
    if args.u128 != "native":
        cxx_version = run([args.cxx, "--version"]).stdout.splitlines()[0]
        print(f"cr_probe_run: u128 {args.u128}: {', '.join(U128_FUNCTIONS)} from "
              f"{port} as C++, {cxx_version}"
              + (f", cr_u128.hpp from {args.u128_inc}" if args.u128_inc else ""))

    objs, have, lost = [], [], []
    for fn in fns:
        src_c = os.path.join(core_math, "src", "binary64", fn, f"{fn}.c")
        obj = os.path.join(args.work, f"cm_{fn}.o")
        cmd = [args.cc, *cflags, "-c", "-o", obj, src_c]
        if args.u128 != "native" and fn in U128_FUNCTIONS:
            src_c = os.path.join(port, "binary64", fn, f"{fn}.c")
            # the prelude includes "cr_u128.hpp" with quotes, which searches the
            # prelude's own directory before any -I: a substituted header is
            # only reached through a prelude beside it (the negative fixtures
            # copy both)
            prelude_dir = (args.u128_inc if args.u128_inc and os.path.exists(
                os.path.join(args.u128_inc, "cr_u128_prelude.h")) else port)
            cmd = [args.cxx, *[f for f in cflags if not f.startswith("-std=")],
                   *u128_cxxflags(args.cxx),
                   *([f"-I{args.u128_inc}"] if args.u128_inc else []), f"-I{port}",
                   "-include", os.path.join(prelude_dir, "cr_u128_prelude.h"),
                   *(["-DCR_U128_CHECK"] if args.u128 == "checked" else []),
                   "-c", "-o", obj, src_c]
        r = subprocess.run(cmd, text=True, capture_output=True)
        if r.returncode != 0:
            lost.append(fn)
            first = next((ln for ln in r.stderr.splitlines() if "error" in ln), "")
            print(f"cr_probe_run: {fn} NOT COMPILED: {first.strip()}")
            continue
        objs.append(obj)
        have.append(fn)
        if args.u128 != "native" and fn in U128_FUNCTIONS:
            print(f"cr_probe_run: source {fn} sha256[:16] "
                  f"{source_digest(port, fn, 'binary64')} (the vendor/core-math-u128 copy"
                  + (f" at {port})" if args.u128_src else ")"))
        else:
            print(f"cr_probe_run: source {fn} sha256[:16] {source_digest(core_math, fn)}")
    if not have:
        sys.exit("cr_probe_run: no function compiled")

    exe = os.path.join(args.work, "cr_probe")
    run([args.cc, *cflags, "-fno-builtin", *[f"-DCR_HAVE_{fn}" for fn in have],
         "-o", exe, os.path.join(here, "cr_probe.c"), os.path.join(here, "cr_probe_core.c"),
         *objs, "-lm", "-l:libmpfr.so.6"])

    wc_dir = os.path.abspath(args.wc_dir) if args.wc_dir else os.path.join(core_math, "src",
                                                                            "binary64")
    if args.wc_dir:
        print(f"cr_probe_run: hard cases from {wc_dir}")
    cmd = [exe, "--wc-dir", wc_dir, "--only", ",".join(have)]
    if args.samples:
        cmd += ["--samples", args.samples]
    if args.reps:
        cmd += ["--reps", args.reps]
    if args.blocks:
        cmd += ["--blocks"]
    if args.emit_bin:
        os.makedirs(args.emit_bin, exist_ok=True)
        cmd += ["--emit-bin", args.emit_bin]
    sys.stdout.flush()
    rc = subprocess.run(cmd).returncode
    print(f"cr_probe_run: probe rc={rc}; compiled {len(have)} of {len(fns)}"
          + (f"; NOT COMPILED: {lost}" if lost else ""))
    return rc if rc else (4 if lost else 0)


if __name__ == "__main__":
    sys.exit(main())
