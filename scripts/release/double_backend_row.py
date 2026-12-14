#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""double_backend_row.py <version> <triple> — [NDET.1.4]'s check on a SHIPPED tarball.

    python3 scripts/release/double_backend_row.py 1.0.0 linux-glibc-arm64

[NDET.1.4] binds every hosted row: a row's double arithmetic is admitted only
once it is shown correct on that row, in three parts. This step runs parts 1
and 2 against the row's own archive, on the host that built it:

  1. scripts/release/testfloat_check.py, TestFloat against the archive;
  2. scripts/release/helper_check.py, the helpers the archive calls, derived and classified.

Part 3, the CORE-MATH probe compiled into the archive, is the `cmprobe` steps
(scripts/release/core_math_probe.py).

Part 1 runs, or carries from the release that last measured this row
([NDET.1.4.1]; scripts/release/backend_evidence.py says when). The census and
part 2 run at every release whether part 1 carries or not. The decision is
made first, said, written to `.build/backend/<triple>.decision.json` for
`backend_evidence.py record`, and repeated in the stamp.

First, on every row, the two censuses of the row's own compiles. Exclusions
2 and 3's: every floating-to-integer conversion the row's archive compiles,
declared in range or refused. Exclusion 1's (scripts/release/b2d_census.py):
every site where bits become a double, each mapped to its source, the shipped
archive's functions the closure its calls are judged against. Each refuses
its negative fixture. Their plan is the row's own,
`.build/f2u/<triple>.plan.json`, which release.build's `-f2u-plan` step wrote
on the coordinator; this host compiles each unit again, through the row's
scripts/release/libds_row.py. Part 1 relies on the exclusions the censuses
bear out, so they run whatever parts 1 and 2 then say, and a row fails if
any part refused. wasm32's emcc is clang, whose AST and IR the censuses read.

## It runs at the cut, and must never join CI

This step costs hours on each row. It runs when a release is cut, and nothing
a merge's CI runs may ever run it: no CI workflow, no gate CI selects, no
ci.build step. A change to it, or to a check it runs (the censuses, parts 1
and 2), is tried by hand on the row's host before it merges.

## It tests the ARTIFACT, not the tree

As scripts/release/test_libds_tarball.py does, for its reason: the bytes an integrator
links are the tarball's `lib/libds.a`, not whatever the last build left under
runtime/src/libds. This unpacks the tarball and hands both drivers ITS archive.
The release archive is stripped and carries the folded RE2 and Abseil members;
part 2 reads that shape (`build_libds_tarball.FOLD_MEMBER`).

## What differs per row is the arguments, never the drivers

Both drivers say so, and the arguments are here, keyed by what decides them:

  * the compiler: on a native row, the one that built the archive,
    `$CC` or `cc`, as scripts/release/build_libds_tarball.py takes it;
  * the underflow tininess, which is the machine's: AArch64 detects it before
    rounding, x86-64 and RISC-V after, which is testfloat_ver's default.
    `platform.machine()` decides it, as the gate's does, so a row on new
    hardware gets its architecture's answer and not a row name's;
  * wasm32, the one row with no exception flags, judged on its results: emcc
    with gcc for the reference, emsdk's own Node to run the subject, and
    emsdk's `llvm-nm` and `emar` for part 2.

## Both parts run, then the row fails if either did

So a red row names every part that refused, not the first. The output of each
is printed whole: the counts of what it leaves out are on every run, and
the release keeps every step's output under its `logs/build-<time>.steps/`.
The stamp repeats each driver's last lines, its verdict.

## Jobs

Each pipeline is three processes. The gate takes two, never nproc, on a
shared CI runner. This takes half the host's cores, and at least two: the
4-core riscv64 board is the slowest row.
"""
from __future__ import annotations

import io
import json
import os
import platform
import shlex
import shutil
import subprocess
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402,F401
import backend_evidence  # noqa: E402
from js_dsc_build import EMSDK_NODE  # noqa: E402

WASM = "emscripten-wasm32-regex"


def _device(triple: str) -> tuple[str, str]:
    """(the device's ssh alias, the directory a run goes under on it), from
    test_device_row.DEVICE_ROWS, the one place they are named. Imported here
    and not above: a hosted row's step never reads it."""
    from test_device_row import DEVICE_ROWS, device_alias
    return device_alias(triple), DEVICE_ROWS[triple][1]

# what the stamp keeps of each driver's output: its verdict lines
TAIL = 12


@dataclass(frozen=True)
class DeviceBuild:
    """How a device row's check is built: the row's compiler, archiver and nm,
    in its image. The reference is built with the same compiler, since the
    whole pipeline runs on the device. TININESS
    is the device's: glibc's arm, as its aarch64, detects tininess before
    rounding."""
    cc: str
    ar: str
    nm: str
    tininess: str | None


# Each device row (test_device_row.DEVICE_ROWS names its device): how its
# check is built. Every key is a DEVICE_ROWS key.
DEVICE_BUILDS = {
    "linux-glibc-armv6hf": DeviceBuild("armv6hf-cc", "armv6hf-ar",
                                       "arm-linux-gnueabihf-nm", "before"),
}

# What a device row's `--build` leaves for its `--device` step, and the files
# of it: the two drivers and the module they import, the two bundles, and
# PLAN, which says which parts run and how.
DEVICE_TAR = "{triple}.device.tar"
PLAN = "plan.json"
DEVICE_SCRIPTS = ("testfloat_check.py", "helper_check.py", "_release_paths.py")
# Each part a device runs: its driver and its bundle's directory in the tar.
DEVICE_PARTS = {"part 1, TestFloat": ("testfloat_check.py", "testfloat"),
                "part 2, the helpers": ("helper_check.py", "helpers")}
# The device is one core: one pipeline at a time.
DEVICE_JOBS = "1"


def _row_args(triple: str) -> tuple[list[str], list[str]]:
    """(both parts' arguments, part 2's own) for this row"""
    if triple == WASM:
        both = ["--cc", "emcc", "--host-cc", "gcc", "--runner", EMSDK_NODE,
                "--exe-suffix", ".js", "--results-only",
                "--ldlibs", "-lm -sNODERAWFS=1 -sEXIT_RUNTIME=1"]
        return both, ["--nm", "/emsdk/upstream/bin/llvm-nm", "--ar", "emar"]
    tininess = ["--tininess", "before"] if platform.machine() in ("aarch64", "arm64") else []
    return ["--cc", os.environ.get("CC", "cc"), *tininess], []


def _unpack(version: str, triple: str, into: Path) -> Path:
    tarball = REPO / "builds" / f"ds-libds-{version}-{triple}.tar.gz"
    if not tarball.is_file():
        sys.exit(f"double_backend_row: {tarball} does not exist. This step runs "
                 f"AFTER the row that makes it; if it ran first, the graph edge "
                 f"is missing rather than the file.")
    shutil.rmtree(into, ignore_errors=True)
    into.mkdir(parents=True)
    with tarfile.open(tarball) as tf:
        tf.extractall(into, filter="data")
    roots = [p for p in into.iterdir() if p.is_dir()]
    if len(roots) != 1:
        sys.exit(f"double_backend_row: expected one top-level directory in "
                 f"{tarball.name}, found {[p.name for p in roots]}")
    return roots[0]


def _run_parts(parts: list[tuple[str, list[str]]], cwd: Path
               ) -> tuple[list[str], list[str]]:
    """Run each (what, argv) in CWD, printing its output whole; (the failures,
    each part's last TAIL lines for the stamp)."""
    failed, kept = [], []
    for what, argv_ in parts:
        print(f"=== {what}: {shlex.join(argv_)} ===", flush=True)
        got = subprocess.run(argv_, cwd=cwd, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True)
        sys.stdout.write(got.stdout)
        sys.stdout.flush()
        kept.append(f"--- {what} (rc {got.returncode}) ---\n"
                    + "\n".join(got.stdout.splitlines()[-TAIL:]) + "\n")
        if got.returncode != 0:
            failed.append(f"{what} (rc {got.returncode})")
    return failed, kept


def _decide(triple: str, staged: Path, nm: list[str]) -> backend_evidence.Decision:
    """[NDET.1.4.1]: part 1 runs, or carries from the release that last
    measured this row. Decided before anything runs, and left for
    `backend_evidence.py record`; the census and part 2 run either way."""
    try:
        decision = backend_evidence.decision_for(triple, staged, nm)
    except backend_evidence.Unreadable as e:
        sys.exit(f"double_backend_row: REFUSED: the {triple} row's evidence can be "
                 f"neither measured nor carried: {e}")
    print(backend_evidence.say(decision, "double_backend_row"), flush=True)
    (REPO / ".build" / "backend").mkdir(parents=True, exist_ok=True)
    (REPO / ".build" / "backend" / f"{triple}.decision.json").write_text(
        json.dumps(decision.as_json(), indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return decision


def _censuses(triple: str, scratch: Path, lib: Path, nm: list[str]
              ) -> list[tuple[str, list[str]]]:
    """The two censuses of the row's own compiles, from one plan: exclusions
    2 and 3's, every floating-to-integer conversion, and exclusion 1's, every
    site where bits become a double, each mapped to its source. Exclusion 1's
    takes the shipped archive's functions as the closure its calls are judged
    against, read by the row's nm."""
    plan = REPO / ".build" / "f2u" / f"{triple}.plan.json"
    if not plan.is_file():
        sys.exit(f"double_backend_row: {plan} does not exist. release.build's "
                 f"`-f2u-plan` step writes it on the coordinator, and this "
                 f"step reads it; if it is missing, the graph edge is.")
    return [("exclusions 2 and 3's census", [sys.executable, "scripts/release/f2u_census.py",
             "run", "--plan", str(plan), "--out", str(scratch / "f2u")]),
            ("exclusion 1's census", [sys.executable, "scripts/release/b2d_census.py",
             "run", "--plan", str(plan), "--archive", str(lib), "--nm", shlex.join(nm),
             "--out", str(scratch / "b2d")])]


def _stamp(triple: str, passed: str, decision_json: dict, kept: list[str],
           where: str) -> None:
    stamp = REPO / ".build" / "backend" / f"{triple}.stamp"
    stamp.parent.mkdir(parents=True, exist_ok=True)
    carry = decision_json.get("carry_from")
    carried = (f"part 1 carried from {carry} ([NDET.1.4.1])\n" if carry else
               "part 1 measured: " + "; ".join(decision_json.get("why", [])) + "\n")
    stamp.write_text(f"{triple}: [NDET.1.4] {passed} passed against its own "
                     f"tarball{where}\n" + carried + "".join(kept), encoding="utf-8")


def _staged(version: str, triple: str, scratch: Path) -> tuple[Path, Path]:
    """(the unpacked tarball's root, its lib/libds.a)"""
    staged = _unpack(version, triple, scratch / "tarball")
    lib = staged / "lib" / "libds.a"
    if not lib.is_file():
        sys.exit(f"double_backend_row: lib/libds.a is not in the {triple} tarball. "
                 f"The row staged something this step cannot test.")
    return staged, lib


def hosted(version: str, triple: str) -> int:
    """A hosted row: built and judged here, on the row's own host."""
    # THE ROW'S SCRATCH, on the host checkout's real disk, which the next
    # sync's `clean -qfdx` removes (BUILD-RUNBOOK §4).
    scratch = REPO / ".build" / "backend-scratch" / triple
    staged, lib = _staged(version, triple, scratch)
    print(f"=== [NDET.1.4] the double-backend check on the SHIPPED {triple} "
          f"archive, on {platform.machine()} ===", flush=True)
    both, part2 = _row_args(triple)
    jobs = str(max(2, (os.cpu_count() or 2) // 2))
    nm = shlex.split(part2[part2.index("--nm") + 1]) if "--nm" in part2 else ["nm"]
    censuses = _censuses(triple, scratch, lib, nm)
    decision = _decide(triple, staged, nm)

    drivers = [("part 2, the helpers", "scripts/release/helper_check.py", part2)]
    if decision.carry_from is None:
        drivers.insert(0, ("part 1, TestFloat", "scripts/release/testfloat_check.py", []))
    parts = censuses + [(what, [sys.executable, driver, *both, *extra, "--libds", str(lib),
                                "--out", str(scratch / Path(driver).stem), "--jobs", jobs])
                        for what, driver, extra in drivers]
    failed, kept = _run_parts(parts, REPO)
    if failed:
        print(f"error: the {triple} archive's doubles are not shown correct: "
              f"{', '.join(failed)}. The row is not admitted ([NDET.1.4]).",
              file=sys.stderr)
        return 1
    passed = ", ".join(what for what, _ in parts)
    _stamp(triple, passed, decision.as_json(), kept, "")
    print(f"=== {triple}: {passed} passed against the shipped archive ===",
          flush=True)
    return 0


def device_part_argv(triple: str, what: str, lib: Path, out: Path) -> list[str]:
    """The command that builds part WHAT of a device row's check against LIB
    into OUT, and judges nothing: the row's compiler, archiver and nm, the
    reference's compile included, since the whole pipeline runs on the device.
    device_build runs it, and the armv6hf-libds gate runs it on every change
    that selects it, so the release's step meets no build the gate has not."""
    row = DEVICE_BUILDS[triple]
    script = DEVICE_PARTS[what][0]
    # Part 1 reads the operations the row judges on results alone by the
    # row's name (testfloat_check.ROW_RESULTS_ONLY), which its bundle carries.
    named = ["--row", triple] if script == "testfloat_check.py" else []
    return [sys.executable, f"scripts/release/{script}",
            "--cc", row.cc, "--host-cc", row.cc, "--ar", row.ar, "--nm", row.nm,
            *named, "--libds", str(lib), "--build-only", "--out", str(out)]


def device_build(version: str, triple: str) -> int:
    """A device row's half in its image: the census, which only compiles, and
    each part built and not judged (`--build-only`), packed for `--device`.
    Every check made with the row's nm is made here, so a build that fails
    one packs nothing. It runs on a build host, which is not given the
    device's alias, so it names no device."""
    row = DEVICE_BUILDS[triple]
    scratch = REPO / ".build" / "backend-scratch" / triple
    staged, lib = _staged(version, triple, scratch)
    print(f"=== [NDET.1.4] the double-backend check on the SHIPPED {triple} "
          f"archive: built here, judged on its device ===", flush=True)
    censuses = _censuses(triple, scratch, lib, [row.nm])
    decision = _decide(triple, staged, [row.nm])
    run = [p for p in DEVICE_PARTS if p != "part 1, TestFloat" or decision.carry_from is None]
    parts = censuses + [
        (f"{what}, built",
         device_part_argv(triple, what, lib, scratch / DEVICE_PARTS[what][1]))
        for what in run]
    failed, _ = _run_parts(parts, REPO)
    tar = REPO / ".build" / "backend" / DEVICE_TAR.format(triple=triple)
    tar.unlink(missing_ok=True)
    if failed:
        print(f"error: the {triple} archive's check could not be built for its "
              f"device: {', '.join(failed)}. The row is not admitted ([NDET.1.4]).",
              file=sys.stderr)
        return 1
    plan = {"triple": triple, "parts": run, "tininess": row.tininess,
            "census": "passed", "decision": decision.as_json()}
    pack_device(tar, scratch, plan)
    print(f"=== {triple}: the census passed, and {', '.join(run)} built for "
          f"its device: {tar.relative_to(REPO)} ===", flush=True)
    return 0


def pack_device(tar: Path, scratch: Path, plan: dict) -> None:
    """TAR: PLAN, DEVICE_SCRIPTS under scripts/, and each planned part's
    bundle, its bundle.json and the programs it names and nothing else, under
    the part's directory."""
    tar.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tar, "w") as tf:
        for name in DEVICE_SCRIPTS:
            tf.add(REPO / "scripts" / "release" / name, arcname=f"scripts/{name}")
        for what in plan["parts"]:
            sub = DEVICE_PARTS[what][1]
            root = scratch / sub
            doc = json.loads((root / "bundle.json").read_text(encoding="utf-8"))
            tf.add(root / "bundle.json", arcname=f"{sub}/bundle.json")
            for rel in doc["programs"].values():
                tf.add(root / rel, arcname=f"{sub}/{rel}")
        data = (json.dumps(plan, indent=1, sort_keys=True) + "\n").encode("utf-8")
        info = tarfile.TarInfo(PLAN)
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))


def device_argv(plan: dict, what: str, device: str, device_dir: str) -> list[str]:
    """The device_run.py argv that judges part WHAT on the device: the whole
    unpacked tar put there as `device/`, and the part's driver run over its
    bundle by the device's own python3, one pipeline at a time. The copy is
    not held to keep a file's mode, so the bundle's programs are made
    executable there first."""
    script, sub = DEVICE_PARTS[what]
    tiny = ["--tininess", plan["tininess"]] if plan.get("tininess") else []
    judge = ["python3", f"device/scripts/{script}", "--prebuilt", f"device/{sub}",
             "--jobs", DEVICE_JOBS, *tiny]
    return [sys.executable, str(REPO / "scripts" / "release" / "device_run.py"),
            "--device", device, "--dir", device_dir, "--put", "device", "--",
            "sh", "-c", f"chmod -R u+x device/{sub} && exec {shlex.join(judge)}"]


def device_judge(triple: str) -> int:
    """A device row's half on the host that reaches its device: each part the
    build planned, judged there over its bundle (device_run.py)."""
    device, device_dir = _device(triple)
    tar = REPO / ".build" / "backend" / DEVICE_TAR.format(triple=triple)
    if not tar.is_file():
        sys.exit(f"double_backend_row: {tar} does not exist. The row's `--build` "
                 f"step makes it, and this step reads it; if it ran first, the "
                 f"graph edge is missing rather than the file.")
    work = REPO / ".build" / "backend-scratch" / triple / "judge"
    shutil.rmtree(work, ignore_errors=True)
    (work / "device").mkdir(parents=True)
    with tarfile.open(tar) as tf:
        tf.extractall(work / "device", filter="data")
    plan = json.loads((work / "device" / PLAN).read_text(encoding="utf-8"))
    if plan.get("triple") != triple or plan.get("census") != "passed":
        sys.exit(f"double_backend_row: REFUSED: {tar.name} is not a passed build "
                 f"of {triple}'s check: {plan.get('triple')!r}, census "
                 f"{plan.get('census')!r}")
    unknown = [p for p in plan.get("parts", []) if p not in DEVICE_PARTS]
    if unknown or "part 2, the helpers" not in plan.get("parts", []):
        sys.exit(f"double_backend_row: REFUSED: {tar.name} plans {plan.get('parts')}; "
                 f"part 2 runs on every release, and nothing else may be named")
    print(f"=== [NDET.1.4] the double-backend check on the SHIPPED {triple} "
          f"archive, judged on {device} ===", flush=True)
    parts = [(what, device_argv(plan, what, device, device_dir)) for what in plan["parts"]]
    failed, kept = _run_parts(parts, work)
    if failed:
        print(f"error: the {triple} archive's doubles are not shown correct on "
              f"{device}: {', '.join(failed)}. The row is not admitted ([NDET.1.4]).",
              file=sys.stderr)
        return 1
    passed = ", ".join(["exclusions 2 and 3's census", "exclusion 1's census",
                        *plan["parts"]])
    _stamp(triple, passed, plan["decision"], kept, f", judged on {device}")
    print(f"=== {triple}: {passed} passed against the shipped archive, on "
          f"{device} ===", flush=True)
    return 0


def main(argv: list[str]) -> int:
    modes = [a for a in argv if a in ("--build", "--device")]
    rest = [a for a in argv if a not in modes]
    if len(rest) != 2 or len(modes) > 1:
        print("usage: double_backend_row.py <version> <triple> [--build | --device]",
              file=sys.stderr)
        return 2
    version, triple = rest
    mode = modes[0] if modes else None
    if (triple in DEVICE_BUILDS) != (mode is not None):
        print(f"double_backend_row: {triple} is "
              f"{'a device row, built with --build and judged with --device' if triple in DEVICE_BUILDS else 'built and judged on its own host, with neither --build nor --device'}",
              file=sys.stderr)
        return 2
    if mode == "--build":
        return device_build(version, triple)
    if mode == "--device":
        return device_judge(triple)
    return hosted(version, triple)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
