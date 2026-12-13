#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""[NDET.1.4]'s double-backend check, part 3: the CORE-MATH probe against a
row's SHIPPED libds.a.

    python3 scripts/release/core_math_probe.py hardcases [--from DIR | --cache DIR]
    python3 scripts/release/core_math_probe.py reference VERSION TRIPLE [--libds A] [--cc CC]
    python3 scripts/release/core_math_probe.py row VERSION TRIPLE [--libds A] [--cc CC]
        [--runner R] [--exe-suffix S] [--ldlibs L] [--build-only]
    python3 scripts/release/core_math_probe.py row-logs TRIPLE --shipped LOG --planted LOG
    python3 scripts/release/core_math_probe.py row-device TRIPLE
    python3 scripts/release/core_math_probe.py compare [--verdict V] ROW_JSON...

Four steps, in that order, each writing under .build/cmprobe/:

  hardcases  CORE-MATH's `.wc` hard cases for the fifteen functions libds.a
             exports as ds_cm_<fn>, downloaded from the build-inputs release
             core_math_wc.lock's [core-math-wc] pins (`wc_url`), or copied
             from --from's directory of them, or --cache's, where the step
             is not to reach the network; either way every file is checked
             against its digest there (vendor_source.verify). Makes
             hardcases/core-math-wc/.
  reference  The MPFR-judged run, where MPFR is (the coordinator's image
             carries libmpfr.so.6, as gcc depends on it): dev/probes/
             cr_probe.c linked against ONE row's shipped libds.a, every
             result of the fifteen compared with MPFR, over the hard cases
             and the core's random population and special values, with
             per-block hashes. It is also the only parser of the `.wc` text:
             it writes the inputs it read as binary records (`--emit-bin`),
             and every row reads those, so no row's strtod reads a hard case.
             Makes reference.log, reference.json and bin/<fn>.bin. It fails
             unless CORE-MATH matched MPFR everywhere and its own perturb
             negative fixture fired, so the row it ran on is judged here
             outright.
  row        On the row's own host, with the row's own compiler: dev/probes/
             cr_probe_mcu.c built hosted and linked against the row's
             unpacked lib/libds.a, so it calls the shipped ds_cm_<fn> and
             nothing compiled beside them, over bin/. The same front end
             is built a second time with exp replaced by cr_probe_plant.c's
             planted-wrong one and run on exp. Makes <TRIPLE>.json, both
             logs in it. A row needs no MPFR. First it decides, as
             double_backend_row.py does for part 1, whether the row's
             evidence carries from the release that last measured it
             ([NDET.1.4.1], backend_evidence.py); a row that carries runs
             nothing, and its JSON names the release it carries from.
             A device row (the Pi Zero) is built where its compiler is and
             run on the device: `row --build-only` decides, builds both
             probes, and runs neither. It packs them with their build
             record into <TRIPLE>.device.tar, the one file the device's
             step takes from it, as double_backend_row.py's `--build`
             does; a row that carries builds nothing, and its tar holds
             the record alone, so the build step makes the same files
             whatever it decides. The device runs each probe over bin/
             (`probe_args`), and `row-logs` writes <TRIPLE>.json from the
             build record and the two logs, the same file `row` writes.
             `row-device`, on the host that reaches the device
             (test_device_row.DEVICE_ROWS), does the device's part: both
             probes and bin/ put there in one device_run.py session, each
             run into its log, both logs brought back, then `row-logs`.
             For a carried row it runs nothing and writes the JSON from
             the record.
  compare    On the coordinator, over every row's JSON:
             dev/probes/cr_probe_compare.py sets each row's shipped run
             against reference.log, and must PASS it; and its planted run,
             whose exp it must FAIL. Makes verdict.txt, or --verdict's file
             for a set of rows judged apart from the cut's: per row, the
             archive's sha256, the commit it was built from, the reference
             it was set against, and the result; a row that carried is
             listed CARRIED with the release it carries from.

WHAT A ROW IS SET AGAINST, AND WHY THAT IS ENOUGH. A row passes where its
hashes equal the reference run's (cr_probe_core.h): the same inputs, the same
results with NaN canonicalised, every special-value row, and the platform the
results depend on -- libds's own fma (ds_libm_fma, `-Dfma=` below: libds's
CORE-MATH calls it, never the C library's, runtime/src/libds/core_math_fenv.h),
the row's double arithmetic, and the exact libm operations CORE-MATH calls. The
reference's results were each compared with MPFR, so equal results are
correctly rounded on those inputs too.

THE NEGATIVE FIXTURES, fed on every run ([STYL.5.10.5]):
  - the planted exp, built with the row's own compiler and run on the row:
    the comparison must refuse it, or a substitute wrong one time in a
    thousand would pass;
  - the row's own libm, a column of every run: cr_probe_compare.py leaves a
    function PARTIAL, not PASS, unless that column's hash differs from
    CORE-MATH's on at least one unit (`--libm-fixture function`), since
    otherwise a libm linked in CORE-MATH's place would have passed too;
  - the reference's perturb fixture, which cr_probe.c judges against MPFR;
  - dev/probes/cr_compare_selftest.py, run by `compare` before any row is
    judged: the comparator fed each defect it must refuse.

WHAT A PASS SAYS, AND NO MORE. That on this row, for these fifteen functions,
over CORE-MATH's hard cases at the pin, a seeded million random inputs and the
special values, in round to nearest even, the shipped archive gives the
results MPFR gives. Substitution detection over a sample, not proof of
correct rounding (dev/probes/cr_probe.c's WHAT IT PINS).

--libds names an archive in place of the row's tarball, for a run against
the tree's own libds.a; the result is then about that archive, and the
commit is unstated. --cc, --runner, --exe-suffix and --ldlibs are the row's,
as scripts/release/testfloat_check.py takes them. On wasm32 they default to emcc, emsdk's
Node, `.js` and `-lm -sNODERAWFS=1 -sEXIT_RUNTIME=1` (`_row_defaults`), so
release.build names no compiler.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path, PurePosixPath

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402
import backend_evidence  # noqa: E402
import vendor_source  # noqa: E402

PROBES = REPO / "dev" / "probes"
OUT = REPO / ".build" / "cmprobe"
SCRATCH = REPO / ".build" / "cmprobe-scratch"
WC = "core-math-wc"
WC_LOCK = Path(__file__).resolve().with_name("core_math_wc.lock")

# libds.a's CORE-MATH entry points, runtime/src/libds/core_math.h's fifteen
FUNCTIONS = ("exp", "log", "log2", "log10", "sin", "cos", "tan", "asin", "acos",
             "atan", "atan2", "sinh", "cosh", "tanh", "pow")

# The front ends' own flags: -ffp-contract=off so every draw is the same bits
# on every row (cr_probe_core.h), -fno-builtin so no libm call is folded at
# compile time. Nothing here compiles CORE-MATH: the archive's objects are
# what runs.
CFLAGS = ("-O2", "-std=gnu11", "-ffp-contract=off", "-fno-builtin")


def renames(planted: bool = False) -> list[str]:
    """The core calls cr_<fn>; these make it call the archive's ds_cm_<fn>
    (exp the planted one's, for the negative fixture), and its fma section
    the archive's ds_libm_fma."""
    out = []
    for fn in FUNCTIONS:
        target = "cr_planted_exp" if planted and fn == "exp" else f"ds_cm_{fn}"
        out += [f"-Dcr_{fn}={target}", f"-DCR_HAVE_{fn}"]
    return out + ["-Dfma=ds_libm_fma"]


def pin() -> str:
    return vendor_source.row("core-math")["commit"].strip()


def say(msg: str) -> None:
    print(f"core_math_probe: {msg}", flush=True)


def sha256(path: Path) -> str:
    return vendor_source.digest(path)


def run(argv: list[object]) -> None:
    print("+ " + " ".join(shlex.quote(str(a)) for a in argv), flush=True)
    subprocess.run([str(a) for a in argv], check=True)


# ── the archive under test ───────────────────────────────────────────────────

def archive(version: str, triple: str, libds: str | None) -> tuple[Path, str, str]:
    """(libds.a, its sha256, the commit it was built from) for the row: its
    shipped tarball's, unpacked under scratch, or --libds's."""
    if libds:
        lib = Path(libds).resolve()
        if not lib.is_file():
            sys.exit(f"core_math_probe: no archive at {lib}")
        return lib, sha256(lib), "unstated"
    tarball = REPO / "builds" / f"ds-libds-{version}-{triple}.tar.gz"
    if not tarball.is_file():
        sys.exit(f"core_math_probe: {tarball} does not exist. This step runs after "
                 f"the row that makes it; if it ran first, the graph edge is "
                 f"missing rather than the file.")
    into = SCRATCH / triple / "tarball"
    shutil.rmtree(into, ignore_errors=True)
    into.mkdir(parents=True)
    with tarfile.open(tarball) as tf:
        tf.extractall(into, filter="data")
    roots = [p for p in into.iterdir() if p.is_dir()]
    if len(roots) != 1:
        sys.exit(f"core_math_probe: expected one top-level directory in "
                 f"{tarball.name}, found {[p.name for p in roots]}")
    lib = roots[0] / "lib" / "libds.a"
    if not lib.is_file():
        sys.exit(f"core_math_probe: {tarball.name} carries no lib/libds.a")
    commit = "unstated"
    prov = roots[0] / "PROVENANCE.txt"
    if prov.is_file():
        m = re.search(r"^commit\s+(\S+)", prov.read_text(encoding="utf-8"), re.M)
        if m:
            commit = m.group(1)
    return lib, sha256(lib), commit


# ── hardcases ────────────────────────────────────────────────────────────────

def wc_url(r, rel: str) -> str:
    """Where the pinned file `rel` is served: `<store>/<release>/<its name>`,
    the store being $DS_BUILD_INPUTS where it is set, else the lock's."""
    store = os.environ.get("DS_BUILD_INPUTS") or r["store"].strip()
    return f"{store.rstrip('/')}/{r['release'].strip()}/{Path(rel).name}"


def hardcases(source: str | None) -> int:
    """The pinned files, under OUT/hardcases/core-math-wc/, downloaded from
    the build-inputs release WC_LOCK pins, or copied from SOURCE, a directory
    holding them at their pinned paths (the host's cache, filled before the
    run so a release container reaches no network). Either way every file is then
    checked against its digest in WC_LOCK, so where it came from cannot
    change what is used."""
    pins = vendor_source.lock(WC_LOCK)
    r = vendor_source.row(WC, pins)
    into = OUT / "hardcases" / WC
    shutil.rmtree(into, ignore_errors=True)
    if source:
        src = Path(source).resolve()
        for rel, _ in vendor_source.files(r):
            dest = into / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src / rel, dest)
        where = str(src)
    else:
        for rel, _ in vendor_source.files(r):
            dest = into / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            with urllib.request.urlopen(wc_url(r, rel), timeout=300) as got, \
                    open(dest, "wb") as fh:
                shutil.copyfileobj(got, fh)
        where = wc_url(r, "").rsplit("/", 1)[0]
    got = vendor_source.verify(WC, into, pins)
    say(f"{len(got)} files from {where}, each at its {WC_LOCK.name} digest, under "
        f"{into.relative_to(REPO)}")
    return 0


# ── reference ────────────────────────────────────────────────────────────────

def reference(a: argparse.Namespace) -> int:
    lib, lib_sha, commit = archive(a.version, a.triple, a.libds)
    wc_dir = OUT / "hardcases" / WC / "vendor" / "core-math" / "src" / "binary64"
    if not wc_dir.is_dir():
        sys.exit(f"core_math_probe: no hard cases at {wc_dir}; run `hardcases` first")
    work = SCRATCH / "reference"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    bins = OUT / "bin"
    shutil.rmtree(bins, ignore_errors=True)
    bins.mkdir(parents=True)
    exe = work / "cr_probe_reference"
    run([a.cc, *CFLAGS, *renames(), f"-I{PROBES}", "-o", exe,
         PROBES / "cr_probe.c", PROBES / "cr_probe_core.c", lib, "-lm",
         "-l:libmpfr.so.6"])
    log = OUT / "reference.log"
    say(f"reference: {a.triple}'s libds.a ({lib_sha[:16]}) against MPFR -> "
        f"{log.relative_to(REPO)}")
    with open(log, "w", encoding="utf-8") as fh:
        print(f"cr_probe_run: CORE-MATH {pin()}, cflags {' '.join(CFLAGS)}", file=fh,
              flush=True)
        rc = subprocess.run([str(exe), "--wc-dir", str(wc_dir),
                             "--only", ",".join(FUNCTIONS), "--blocks", "--reps", "0",
                             "--emit-bin", str(bins)], stdout=fh).returncode
    tail = log.read_text(encoding="utf-8").splitlines()
    for line in tail:
        if line.startswith(("cr_probe:", "libc fma:")) or " verdict: " in line:
            print(f"    {line}", flush=True)
    meta = {"triple": a.triple, "archive_sha256": lib_sha, "commit": commit,
            "core_math": pin(), "rc": rc}
    (OUT / "reference.json").write_text(json.dumps(meta, indent=1) + "\n",
                                        encoding="utf-8")
    # cr_probe.c: 0 no mismatch and every perturb fixture fired; 1 a mismatch
    # against MPFR; 3 a perturb fixture did not fire; 2 usage or input
    if rc != 0:
        say(f"reference: cr_probe exit {rc} -- {a.triple}'s archive is NOT shown "
            f"correctly rounded against MPFR, and nothing can be set against it")
        return 1
    say(f"reference: every result of the fifteen matched MPFR on {a.triple}")
    return 0


# ── row ──────────────────────────────────────────────────────────────────────

WASM = "emscripten-wasm32-regex"


def _row_defaults(a: argparse.Namespace) -> None:
    """wasm32's arguments, held here as scripts/release/double_backend_row.py holds
    TestFloat's, so release.build's run line names the row and no compiler:
    emcc builds the probe and emsdk's own Node runs it. Any the command line
    gives stand."""
    if a.triple != WASM:
        return
    from js_dsc_build import EMSDK_NODE
    for name, value in (("cc", "emcc"), ("runner", EMSDK_NODE),
                        ("nm", "/emsdk/upstream/bin/llvm-nm"),
                        ("exe_suffix", ".js"),
                        ("ldlibs", "-lm -sNODERAWFS=1 -sEXIT_RUNTIME=1")):
        if getattr(a, name) is None:
            setattr(a, name, value)


def row(a: argparse.Namespace) -> int:
    _row_defaults(a)
    for name, value in (("cc", "cc"), ("runner", ""), ("exe_suffix", ""),
                        ("ldlibs", "-lm"), ("nm", "nm")):
        if getattr(a, name) is None:
            setattr(a, name, value)
    lib, lib_sha, commit = archive(a.version, a.triple, a.libds)
    out = OUT / f"{a.triple}.json"
    meta = {"triple": a.triple, "archive_sha256": lib_sha, "commit": commit,
            "core_math": pin(), "carried_from": None}
    # [NDET.1.4.1]: the probe runs, or carries from the release that last
    # measured this row, decided as double_backend_row.py decides part 1, and
    # left for `backend_evidence.py record`. An archive named by --libds is no
    # shipped row's, so it is always run.
    if not a.libds:
        try:
            d = backend_evidence.decision_for(a.triple, lib.parent.parent, shlex.split(a.nm))
        except backend_evidence.Unreadable as e:
            sys.exit(f"core_math_probe: REFUSED: the {a.triple} row's probe can be "
                     f"neither run nor carried: {e}")
        say(backend_evidence.say(d, "row"))
        decisions = REPO / ".build" / "backend"
        decisions.mkdir(parents=True, exist_ok=True)
        (decisions / f"{a.triple}.probe-decision.json").write_text(
            json.dumps(d.as_json(), indent=1, sort_keys=True) + "\n", encoding="utf-8")
        if d.carry_from:
            meta["carried_from"] = d.carry_from
            if a.build_only:
                # A device row's build is then not run: its tar holds the
                # record alone, and `row-device` writes the JSON from it.
                out.unlink(missing_ok=True)
                pack_device(a.triple, meta, SCRATCH / a.triple)
                say(f"row {a.triple}: not built; carried from {d.carry_from}")
                return 0
            out.write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
            say(f"row {a.triple}: not run; carried from {d.carry_from}")
            return 0
    bins = OUT / "bin"
    missing = [fn for fn in FUNCTIONS if not (bins / f"{fn}.bin").is_file()]
    if missing:
        sys.exit(f"core_math_probe: no hard cases for {missing} under {bins}; "
                 f"the reference writes them")
    work = SCRATCH / a.triple
    work.mkdir(parents=True, exist_ok=True)
    ldlibs = shlex.split(a.ldlibs)
    cc_version = subprocess.run([a.cc, "--version"], capture_output=True,
                                text=True).stdout.splitlines()[:1]
    meta["cc"] = cc_version[0] if cc_version else a.cc
    if a.build_only:
        # No earlier run's JSON stands for this one until `row-logs` writes it.
        out.unlink(missing_ok=True)
        for variant, planted in VARIANTS:
            _build_probe(a, lib, commit, work, variant, planted, ldlibs)
        tar = pack_device(a.triple, {
            **meta, "programs": {v: f"cr_probe_{v}{a.exe_suffix}" for v, _ in VARIANTS},
            "dir": str(work.relative_to(REPO))}, work)
        say(f"row {a.triple}: built, not run: {tar.relative_to(REPO)}. The device "
            f"runs each over {bins.relative_to(REPO)}, and `row-logs` writes its JSON")
        return 0
    logs = {}
    for variant, planted in VARIANTS:
        exe = _build_probe(a, lib, commit, work, variant, planted, ldlibs)
        argv = [*shlex.split(a.runner), str(exe), *probe_args(str(bins), planted)]
        say(f"row {a.triple}: {variant} run")
        got = subprocess.run(argv, capture_output=True, text=True)
        if got.returncode != 0:
            sys.stderr.write(got.stderr)
            sys.exit(f"core_math_probe: the {variant} probe exited {got.returncode} "
                     f"on {a.triple}")
        logs[variant] = got.stdout
    meta.update({"shipped_log": logs["shipped"], "planted_log": logs["planted"]})
    out.write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
    say(f"row {a.triple}: both runs written to {out.relative_to(REPO)}; "
        f"`compare` judges them")
    return 0


# The two probes a row runs: the shipped archive's, and the planted exp's.
VARIANTS = (("shipped", False), ("planted", True))


def probe_args(bins: str, planted: bool) -> list[str]:
    """A probe's arguments: the inputs' directory, and `exp` for the planted
    one, which is run on exp alone. A device runs each with these."""
    return [bins, "exp"] if planted else [bins]


# The rows whose runtime has no __floatuntidf, a 128-bit unsigned integer to
# double. cr_probe_core.c's cr_u128_selftest converts one: clang compiles the
# 128-bit arithmetic inline on a 32-bit target and lowers the conversion to that
# helper, and 32-bit ARM's libgcc builds no TImode helpers. The probe links its
# own there (dev/probes/cr_soft_floatuntidf.c, AAPCS's four registers), and the
# self-test checks on every run, through the same libcall, that it receives the
# argument right. libds needs none: on these rows its wide CORE-MATH functions
# are the portable layer's (vendor/core-math-u128).
SOFT_FLOATUNTIDF_ROWS = frozenset({"linux-glibc-armv6hf"})


def _build_probe(a: argparse.Namespace, lib: Path, commit: str, work: Path,
                 variant: str, planted: bool, ldlibs: list[str]) -> Path:
    exe = work / f"cr_probe_{variant}{a.exe_suffix}"
    idents = [f'-DCR_PROBE_COMMIT="{commit}"', f'-DCR_CM_PIN="{pin()}"',
              f'-DCR_TARGET="{a.triple}"', f'-DCR_VARIANT="{variant}"']
    srcs = [PROBES / "cr_probe_mcu.c", PROBES / "cr_probe_core.c",
            # libds inlines its own roundeven (core_math_fenv.h) and calls
            # no C library's; the probe's libm section hashes one, and musl
            # and NetBSD have none, so the probe brings its own on every row
            PROBES / "cr_soft_roundeven.c"]
    if a.triple in SOFT_FLOATUNTIDF_ROWS:
        srcs.append(PROBES / "cr_soft_floatuntidf.c")
    if planted:
        srcs.append(PROBES / "cr_probe_plant.c")
    run([a.cc, *CFLAGS, "-DCR_MCU_HOSTED", *idents, *renames(planted),
         f"-I{PROBES}", "-o", exe, *srcs, lib, *ldlibs])
    return exe


# What a device row's `row --build-only` leaves for `row-device`, whatever it
# decided: RECORD, the build record, and the programs it names, if any.
DEVICE_TAR = "{triple}.device.tar"
RECORD = "build.json"


def pack_device(triple: str, record: dict, work: Path) -> Path:
    """OUT/<TRIPLE>.device.tar: RECORD, and each program RECORD names, from
    WORK, at its name. A carried row's record names none."""
    tar = OUT / DEVICE_TAR.format(triple=triple)
    tar.unlink(missing_ok=True)
    with tarfile.open(tar, "w") as tf:
        for rel in record.get("programs", {}).values():
            tf.add(work / rel, arcname=rel)
        data = (json.dumps(record, indent=1) + "\n").encode("utf-8")
        info = tarfile.TarInfo(RECORD)
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    return tar


def _device_tar(triple: str) -> tuple[Path, dict]:
    """(the row's tar, the build record in it), refused unless the record is
    this row's."""
    tar = OUT / DEVICE_TAR.format(triple=triple)
    if not tar.is_file():
        sys.exit(f"core_math_probe: no {tar.relative_to(REPO)}; `row --build-only` "
                 f"writes it, and this step reads it")
    with tarfile.open(tar) as tf:
        member = tf.extractfile(RECORD) if RECORD in tf.getnames() else None
        if member is None:
            sys.exit(f"core_math_probe: {tar.name} holds no {RECORD}; it is no "
                     f"`row --build-only` output")
        meta = json.loads(member.read().decode("utf-8"))
    if meta.get("triple") != triple:
        sys.exit(f"core_math_probe: {tar.name} is {meta.get('triple')!r}'s, not "
                 f"{triple}'s")
    return tar, meta


def row_logs(a: argparse.Namespace) -> int:
    """A device row's <TRIPLE>.json from what `row --build-only` wrote and the
    two logs the device's runs wrote: the same file `row` writes where the
    probe runs on the host that built it. Nothing runs here."""
    _, meta = _device_tar(a.triple)
    if meta.get("carried_from"):
        sys.exit(f"core_math_probe: {a.triple} carried from {meta['carried_from']}; "
                 f"no probe was built, so there are no logs to take")
    logs = {}
    for variant, path in (("shipped", a.shipped), ("planted", a.planted)):
        p = Path(path)
        text = p.read_text(encoding="utf-8") if p.is_file() else ""
        if not text.strip():
            sys.exit(f"core_math_probe: the {variant} probe's log {p} is missing or "
                     f"empty: the device's run wrote nothing to judge")
        logs[variant] = text
    for key in ("programs", "dir"):
        meta.pop(key, None)
    meta.update({"shipped_log": logs["shipped"], "planted_log": logs["planted"]})
    out = OUT / f"{a.triple}.json"
    out.write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
    say(f"row {a.triple}: the device's two runs written to {out.relative_to(REPO)}; "
        f"`compare` judges them")
    return 0


def device_argv(meta: dict, device: str, device_dir: str, bins: str) -> list[str]:
    """The device_run.py argv that runs a device row's two probes on its
    device, from the build record META: both programs and BINS put there at
    their paths here, each run over BINS with `probe_args` into its own log,
    the shipped probe first, and both logs brought back. The copy is not held
    to keep a file's mode, so the programs are made executable there first. A
    probe that exits non-zero ends the run, as it ends `row`."""
    work = PurePosixPath(meta["dir"])
    progs = {v: str(work / meta["programs"][v]) for v, _ in VARIANTS}
    logs = {v: str(work / f"{v}.log") for v, _ in VARIANTS}
    script = " && ".join([shlex.join(["chmod", "u+x", *progs.values()]),
                          *(f"{shlex.join([progs[v], *probe_args(bins, planted)])} "
                            f"> {shlex.quote(logs[v])}" for v, planted in VARIANTS)])
    return [sys.executable, str(Path(__file__).resolve().with_name("device_run.py")),
            "--device", device, "--dir", device_dir,
            *(x for v, _ in VARIANTS for x in ("--put", progs[v])), "--put", bins,
            *(x for v, _ in VARIANTS for x in ("--get", logs[v])),
            "--", "sh", "-c", script]


def _device_call(argv: list[str]) -> int:
    return subprocess.run(argv, cwd=REPO).returncode


def row_device(a: argparse.Namespace) -> int:
    """A device row's two runs, from the host that reaches its device
    (test_device_row.DEVICE_ROWS names both): what `row --build-only` built,
    run there over bin/ (`device_argv`), and then `row-logs` over the two
    logs it brought back. A row that carried built nothing and runs nothing:
    its JSON is the record's, as `row` writes it for a hosted row that
    carries."""
    tar, meta = _device_tar(a.triple)
    out = OUT / f"{a.triple}.json"
    out.unlink(missing_ok=True)
    if meta.get("carried_from"):
        for key in ("programs", "dir"):
            meta.pop(key, None)
        out.write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
        say(f"row {a.triple}: carried from {meta['carried_from']}; nothing to run "
            f"on its device")
        return 0
    # Imported here and not above: no other step reads it.
    from test_device_row import DEVICE_ROWS, device_alias
    if a.triple not in DEVICE_ROWS:
        sys.exit(f"core_math_probe: {a.triple} is no device row; DEVICE_ROWS names "
                 f"{sorted(DEVICE_ROWS)}")
    device, device_dir = device_alias(a.triple), DEVICE_ROWS[a.triple][1]
    bins = OUT / "bin"
    missing = [fn for fn in FUNCTIONS if not (bins / f"{fn}.bin").is_file()]
    if missing:
        sys.exit(f"core_math_probe: no hard cases for {missing} under {bins}; "
                 f"the reference writes them")
    # The programs where the build made them, in a directory of their own:
    # no earlier run's log is taken for this one's.
    work = REPO / meta["dir"]
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    with tarfile.open(tar) as tf:
        for rel in meta["programs"].values():
            tf.extract(rel, work, filter="data")
    logs = {v: work / f"{v}.log" for v, _ in VARIANTS}
    say(f"row {a.triple}: both probes run on {device}")
    rc = _device_call(device_argv(meta, device, device_dir, str(bins.relative_to(REPO))))
    if rc != 0:
        sys.exit(f"core_math_probe: the {a.triple} probes' run on {device} exited "
                 f"{rc}; device_run.py's output above says which part failed")
    return row_logs(argparse.Namespace(triple=a.triple, shipped=str(logs["shipped"]),
                                       planted=str(logs["planted"])))


# ── compare ──────────────────────────────────────────────────────────────────

def compare_one(ref_log: Path, log_text: str, name: str, work: Path) -> tuple[int, str]:
    target = work / f"{name}.log"
    target.write_text(log_text, encoding="utf-8")
    # --libm-fixture function: a hosted libm can give CORE-MATH's results on a
    # whole block (glibc's acos and asin do), which says nothing wrong could
    # pass there; cr_probe_compare.py's docstring has the measurement
    got = subprocess.run([sys.executable, str(PROBES / "cr_probe_compare.py"),
                          "--host", str(ref_log), "--target", str(target),
                          "--name", name, "--libm-fixture", "function"],
                         capture_output=True, text=True)
    return got.returncode, got.stdout + got.stderr


def compare(a: argparse.Namespace) -> int:
    ref_log, ref_json = OUT / "reference.log", OUT / "reference.json"
    if not ref_log.is_file() or not ref_json.is_file():
        sys.exit("core_math_probe: no reference run under .build/cmprobe; it comes first")
    ref = json.loads(ref_json.read_text(encoding="utf-8"))
    # A set judged apart from the cut's writes its own verdict, and works in a
    # directory of its own, so the two may run at once.
    verdict = Path(a.verdict) if getattr(a, "verdict", None) else OUT / "verdict.txt"
    work = SCRATCH / ("compare" if verdict == OUT / "verdict.txt" else f"compare-{verdict.stem}")
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)

    # the comparator fed each defect it must refuse, before it judges a row
    say("compare: cr_probe_compare.py's own negative fixtures")
    selftest = subprocess.run([sys.executable, str(PROBES / "cr_compare_selftest.py"),
                               "--work", str(work / "selftest")])
    if selftest.returncode != 0:
        say("compare: the comparator did not refuse every defect it is fed; no "
            "verdict it gives can be believed")
        return 1

    lines = [f"reference {ref['triple']} archive {ref['archive_sha256']} commit "
             f"{ref['commit']} core-math {ref['core_math']} "
             f"result {'MPFR' if ref['rc'] == 0 else 'REFUSED'}"]
    bad = ref["rc"] != 0
    for path in a.rows:
        meta = json.loads(Path(path).read_text(encoding="utf-8"))
        name = meta["triple"]
        if meta.get("carried_from"):
            # [NDET.1.4.1]: the row step found this archive's arithmetic to be
            # the one a published release measured, and ran nothing.
            lines.append(f"row {name} archive {meta['archive_sha256']} commit "
                         f"{meta['commit']} core-math {meta['core_math']} result "
                         f"CARRIED from {meta['carried_from']}")
            continue
        rc, text = compare_one(ref_log, meta["shipped_log"], name, work)
        print(text, end="", flush=True)
        prc, ptext = compare_one(ref_log, meta["planted_log"], f"{name}-planted", work)
        print(ptext, end="", flush=True)
        fired = prc == 1 and re.search(rf"^compare {re.escape(name)}-planted exp: FAIL",
                                       ptext, re.M) is not None
        # cr_probe_compare.py: 0 every function passes; 1 one fails, or the
        # platform or the capture does; 3 one was not run or is PARTIAL
        result = ("PLANTED-NOT-REFUSED" if not fired else
                  "PASS" if rc == 0 else "PARTIAL" if rc == 3 else "FAIL")
        bad |= result != "PASS"
        lines.append(f"row {name} archive {meta['archive_sha256']} commit "
                     f"{meta['commit']} core-math {meta['core_math']} reference "
                     f"{ref['archive_sha256']} compare {rc} planted {prc} result {result}")
    verdict.parent.mkdir(parents=True, exist_ok=True)
    verdict.write_text("\n".join(lines) + "\n", encoding="utf-8")
    for line in lines:
        say(line)
    if bad:
        say("compare: a row is not shown correct -- [NDET.1.4] admits none of them "
            "until every one passes")
        return 1
    say(f"compare: {len(a.rows)} row(s) give the reference's results, and every "
        f"planted exp was refused")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="step", required=True)
    p = sub.add_parser("hardcases")
    src = p.add_mutually_exclusive_group()
    src.add_argument("--from", dest="source",
                     help="a directory holding the pinned files at their paths, in "
                          "place of the download")
    src.add_argument("--cache", dest="cache",
                     help="a directory holding one such directory per pinned "
                          "release, named by it: the release's /ds-cache/core-math-wc, "
                          "which is filled on the host before the run")
    for name in ("reference", "row"):
        p = sub.add_parser(name)
        p.add_argument("version")
        p.add_argument("triple")
        p.add_argument("--libds", help="an archive in place of the row's tarball")
        if name == "row":
            p.add_argument("--cc", help="the row's C compiler (default cc; "
                                        "emcc on wasm32)")
            p.add_argument("--runner",
                           help="what starts the probe, where it does not run natively")
            p.add_argument("--exe-suffix")
            p.add_argument("--ldlibs")
            p.add_argument("--nm", help="the row's nm, for the helper set the "
                                        "carry is judged by (default nm; llvm-nm on wasm32)")
            p.add_argument("--build-only", action="store_true",
                           help="decide and build both probes, and run neither: a "
                                "device row runs them where it is, and `row-logs` "
                                "writes the row's JSON from their logs")
        else:
            p.add_argument("--cc", default="cc", help="the row's C compiler")
    p = sub.add_parser("row-logs")
    p.add_argument("triple")
    p.add_argument("--shipped", required=True, help="the shipped probe's stdout")
    p.add_argument("--planted", required=True, help="the planted probe's stdout")
    p = sub.add_parser("row-device")
    p.add_argument("triple")
    p = sub.add_parser("compare")
    p.add_argument("--verdict", help="where the verdict goes, for rows judged apart "
                                     "from the cut's (default .build/cmprobe/verdict.txt)")
    p.add_argument("rows", nargs="+", help="each row's .build/cmprobe/<triple>.json")
    a = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    if a.step == "hardcases":
        source = a.source
        if a.cache:
            source = str(Path(a.cache) / vendor_source.row(WC, vendor_source.lock(WC_LOCK))["release"].strip())
            if not Path(source).is_dir():
                sys.exit(f"core_math_probe: no {WC} at {source}. It is fetched "
                         f"there, on the host, before the container starts; "
                         f"the run's log names why it was not")
        return hardcases(source)
    return {"reference": reference, "row": row, "row-logs": row_logs,
            "row-device": row_device, "compare": compare}[a.step](a)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
