#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""test_device_pyds.py record|run <version> <triple> — a device row's pyds gate.

    python3 scripts/release/test_device_pyds.py record 1.1.1 linux-glibc-armv6hf
    python3 scripts/release/test_device_pyds.py run    1.1.1 linux-glibc-armv6hf

Every `ds-lang` wheel passes, on its own machine, the import gate and the pyds
suite (release.build's table PydsWheel, `-import`). A device row's machine
compiles nothing and its wheel carries no `dsc` (`release_dsc.ROWS_WITHOUT_DSC`),
so, as `test_device_row.py` does for the corpus, the suite's compiles are made
here by the release `dsc` and answered on the device from what was kept
(`dsc_replay.py`). Two halves, two steps, so only the second holds the device:

1. RECORD, on a host that runs the amd64 wheel of the same build:
   - the suite there against that wheel, every compile kept, and passing;
   - REHEARSED: the suite again, answered from the store alone and at another
     path, less LEFT_OUT, passing: every compile the device will make is held;
   - each LEFT_OUT test, answered the same way, failing: what is left out
     cannot be answered, and is not left out for another reason;
   - every LEFT_OUT id is a test the suite collects;
   - check_pyds_import's program compiled by that wheel's `dsc` (`check.dsc`);
   - the negative fixture: the row's wheel with its extension emptied;
   then the bundle `device_pyds.py` runs, as one tar.
2. RUN, on the coordinator, the one host that reaches the device (its
   `require` is the device's token, build.ini `[caps]`): the bundle gains the
   pinned wheels the device's venv installs (`test_device_row.DEVICE_WHEELS`,
   from the harness store) and goes to the device through `device_run.py`,
   which runs `device_pyds.py` there with
   the device's own `python3`, and the stamp the table's `-import` step would
   make is written when it passes.

LEFT_OUT names each test the device's run leaves out, and why. `device_pyds.py` prints what was left out on every run, and nothing in
the suite skips.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402,F401
import buildlib  # noqa: E402
import check_pyds_import  # noqa: E402
import test_device_row as row  # noqa: E402

SUITE = "bindings/python/tests"
ROOT = "bindings/python"

# What the suite reads, and only that, as paths from the tree's root: the
# binding's tests, configuration and licence; its source, which two tests read
# as text (test_imports_are_declared, test_no_libc_allocator); its example
# harness; the repository's licence; the protos test_proto_package lists; and
# the conformance files four tests take (the framing vectors, the seal, the
# harness's dialect). Directories are taken whole but for bytecode, so a path
# the suite comes to read fails the device's run by name.
PYDS_TREE = ("bindings/python/conftest.py", "bindings/python/pyproject.toml",
             "bindings/python/LICENSE", "bindings/python/tests",
             "bindings/python/examples", "bindings/python/src", "LICENSE", "proto",
             "specs/conformance/PBF_FRAMING_VECTORS.json",
             "specs/conformance/harness/dsc_seal.py",
             "specs/conformance/harness/dialects/restricted_v1.yaml")

_NOT_THE_DEVICES = ("which the artefact and its diagnostics name ([RDSC.14.2.3]), "
                    "so the compile recorded on the coordinator is not the one the "
                    "device makes, and the device has no dsc to make it")
_PATH = ("compiles a file under the test's temporary directory by its absolute "
         "path, " + _NOT_THE_DEVICES)
_TEXT_PATH = ("compiles text under the absolute path of a file in the test's "
              "temporary directory (`file=str(main)`), " + _NOT_THE_DEVICES)
_RANDOM = ("compiles, in a child process, a file under a directory mkdtemp names "
           "at random, so no recorded compile can answer it anywhere, and the "
           "device has no dsc to make it")
_TREE_PATH = ("runs bindings/python/examples/harness.py, which compiles "
              "harness.ds beside it by its absolute path in the tree, and the "
              "device's tree is not where the coordinator's is; " + _NOT_THE_DEVICES)

# The tests the device's run leaves out, by node id from bindings/python, each
# with its reason. The record step proves each fails when answered from the
# store at another path, and that every other test passes so.
LEFT_OUT = {
    "tests/test_compile_dialects.py::test_compile_file_passes_dialect_files_on": _PATH,
    "tests/test_compile_file_companion.py::"
    "test_ltsl_2_4__compile_file_carries_the_programs_own_companion": _PATH,
    "tests/test_compile_file_companion.py::"
    "test_ltsl_2_4__source_as_text_has_no_companion": _TEXT_PATH,
    "tests/test_compile_file_reads_utf8.py::"
    "test_a_utf8_source_compiles_under_an_ascii_locale": _RANDOM,
    "tests/test_example_harness.py::"
    "test_the_example_harness_runs_every_stage_and_ends_ok": _TREE_PATH,
    "tests/test_import_search_path.py::"
    "test_import_resolves_from_the_files_own_directory": _PATH,
    "tests/test_import_search_path.py::"
    "test_nfct_1_4_2__a_schema_is_found_by_its_own_name": _PATH,
    "tests/test_import_search_path.py::"
    "test_unresolvable_import_is_reported_not_ignored": _PATH,
    "tests/test_import_search_path.py::"
    "test_explicit_empty_search_path_still_reports": _PATH,
}


# The extension a wheel's planted copy is emptied of.
EXTENSION = "pyds/_pyds.abi3.so"


def tree_files(root: Path = REPO) -> list[Path]:
    """Every file of PYDS_TREE under `root`, sorted, less Python's bytecode."""
    out: list[Path] = []
    for rel in PYDS_TREE:
        p = root / rel
        if p.is_file():
            out.append(p)
        elif p.is_dir():
            out += [f for f in p.rglob("*") if f.is_file()
                    and "__pycache__" not in f.parts and f.suffix != ".pyc"]
        else:
            sys.exit(f"test_device_pyds: the suite reads {rel}, which the tree "
                     f"does not hold")
    return sorted(out)


def planted(wheel: Path, out: Path) -> Path:
    """`wheel` with EXTENSION's bytes removed, under `out/` by the same name:
    it installs, and its extension cannot load."""
    out.mkdir(parents=True, exist_ok=True)
    dest = out / wheel.name
    with zipfile.ZipFile(wheel) as src, zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as dst:
        found = False
        for info in src.infolist():
            data = src.read(info)
            if info.filename == EXTENSION:
                data, found = b"", True
            dst.writestr(info, data)
    if not found:
        sys.exit(f"test_device_pyds: {wheel.name} holds no {EXTENSION} to plant")
    return dest


class Suite:
    """The suite, run with the amd64 wheel's venv against the tree here."""

    def __init__(self, work: Path, store: Path, real: str):
        self.work, self.store, self.real = work, store, real
        self.python = str(work / "venv" / "bin" / "python")

    def run(self, label: str, args: list[str], record: bool, tree: Path = REPO) -> int:
        """The suite over `args`, from `tree`: the repository while recording,
        the bundle's own tree, unpacked elsewhere, when rehearsing."""
        cwd = self.work / f"run-{label}"
        shutil.rmtree(cwd, ignore_errors=True)
        cwd.mkdir(parents=True)
        env = {**os.environ,
               "DS_MERCURY_DSC": str(REPO / "scripts" / "release" / "dsc_replay.py"),
               "DS_DSC_REPLAY_STORE": str(self.store),
               "DS_MERCURY_SCRATCH": str(self.work / f"scratch-{label}")}
        env.pop("DS_DSC_REPLAY_REAL", None)
        if record:
            env["DS_DSC_REPLAY_REAL"] = self.real
        (self.work / f"scratch-{label}").mkdir(exist_ok=True)
        # The basetemp under the tree's own `.build`, as device_pyds.py puts it
        # (test_scratch_and_paths holds tmp_path inside the tree).
        (tree / ".build").mkdir(exist_ok=True)
        argv = [self.python, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                "--rootdir", str(tree / ROOT),
                "--basetemp", str(tree / ".build" / f"pytest-{label}"), *args]
        print(f"=== record: the suite, {label}: {' '.join(argv[3:])} ===", flush=True)
        return subprocess.run(argv, cwd=cwd, env=env).returncode

    def collected(self) -> set[str]:
        got = subprocess.run([self.python, "-m", "pytest", "-q", "--collect-only",
                              "-p", "no:cacheprovider", "--rootdir", str(REPO / ROOT),
                              str(REPO / SUITE)],
                             cwd=self.work, capture_output=True, text=True)
        if got.returncode != 0:
            sys.exit(f"test_device_pyds: the suite does not collect:\n{got.stdout}{got.stderr}")
        return {line.strip() for line in got.stdout.splitlines() if "::" in line}


def record(version: str, triple: str) -> int:
    work = REPO / ".build" / "device-pyds" / triple
    shutil.rmtree(work, ignore_errors=True)
    store, bundle = work / "store", work / "bundle"
    for d in (store, bundle / "wheels"):
        d.mkdir(parents=True)
    amd64 = row.one_wheel(version, row.RECORD_PLAT)
    device = row.one_wheel(version, row.DEVICE_ROWS[triple][2])

    # The amd64 wheel in a venv over the image's pytest, as the table's gate
    # installs it.
    buildlib.sh(sys.executable, "-m", "venv", "--system-site-packages", str(work / "venv"))
    buildlib.sh(str(work / "venv" / "bin" / "python"), "-m", "pip", "install", "--quiet",
                "--no-deps", "--no-index", "--force-reinstall", str(amd64))
    real = subprocess.run([str(work / "venv" / "bin" / "python"), "-c",
                           "import pyds; print(pyds._BUNDLED_DSC)"],
                          cwd=work, capture_output=True, text=True, check=True).stdout.strip()
    if not Path(real).is_file():
        sys.exit(f"test_device_pyds: {amd64.name} carries no dsc at {real} to record with")
    suite = Suite(work, store, real)

    missing = sorted(set(LEFT_OUT) - suite.collected())
    if missing:
        sys.exit(f"test_device_pyds: LEFT_OUT names tests the suite does not "
                 f"collect: {missing}")
    skipped = dict(LEFT_OUT)
    if suite.run("record", [str(REPO / SUITE)], record=True):
        sys.exit(f"test_device_pyds: the suite does not pass against {amd64.name} "
                 f"while recording, so its store cannot judge the device")
    kept = sum(1 for _ in store.rglob("*.json"))
    if not kept:
        sys.exit("test_device_pyds: the record run kept no compile; the suite did "
                 "not compile through dsc_replay.py")
    print(f"=== record: {kept} compile(s) kept ===", flush=True)

    # THE REHEARSAL IS THE DEVICE'S RUN, BUT FOR THE MACHINE: the bundle's own
    # tree, unpacked at another path, with no `.build` of its own until the run
    # makes one, answered from the store alone. A test that compiles by a path
    # in the tree or under its tmp_path, or that reads a file the bundle does
    # not carry, fails here, not after the hours the device's run waits for.
    row.pack(bundle / "tree.tar", tree_files(), REPO)
    rehearsal = work / "rehearse" / "tree"
    with tarfile.open(bundle / "tree.tar") as tf:
        tf.extractall(rehearsal, filter="data")
    deselect = [a for node in sorted(skipped) for a in ("--deselect", node)]
    if suite.run("rehearse", [*deselect, str(rehearsal / SUITE)], record=False,
                 tree=rehearsal):
        sys.exit("test_device_pyds: the suite, from the bundle's tree at another "
                 "path and answered from the store, does not pass less what is "
                 "left out: the device would fail it for a reason that is not the "
                 "device's")
    replayed = [node for node in sorted(LEFT_OUT)
                if suite.run("left-out", [str(rehearsal / ROOT / node)], record=False,
                             tree=rehearsal) == 0]
    if replayed:
        sys.exit(f"test_device_pyds: LEFT_OUT names tests the store answers from "
                 f"the bundle's tree, which the device can run: {replayed}")
    print(f"=== record: each of the {len(LEFT_OUT)} LEFT_OUT test(s) fails when "
          f"answered from the bundle's tree ===", flush=True)

    got = subprocess.run([real, "compile", "-", "-o", "-", "--filename", "check.ds"],
                         input=check_pyds_import.CHECK_SOURCE.encode(), capture_output=True)
    if got.returncode != 0:
        sys.exit(f"test_device_pyds: {real} refused check_pyds_import's program:\n"
                 f"{got.stderr.decode(errors='replace')}")
    (bundle / "check.dsc").write_bytes(got.stdout)

    row.pack(bundle / "store.tar", sorted(f for f in store.rglob("*.json")), store)
    (bundle / "left_out.json").write_text(json.dumps(skipped, indent=2, sort_keys=True)
                                          + "\n", encoding="utf-8")
    shutil.copy2(device, bundle / "wheels")
    planted(device, bundle / "planted")
    for script in ("device_pyds.py", "dsc_replay.py", "check_pyds_import.py",
                   "wheel_import_gate.py"):
        shutil.copy2(REPO / "scripts" / "release" / script, bundle / script)
    out = work / "bundle.tar"
    with tarfile.open(out, "w") as tf:
        tf.add(bundle, arcname="bundle")
    print(f"=== record: {out.relative_to(REPO)} for the device ===", flush=True)
    return 0


def run(version: str, triple: str) -> int:
    _, device_dir, plat = row.DEVICE_ROWS[triple]
    device = row.device_alias(triple)
    wheel = row.one_wheel(version, plat)
    work = REPO / ".build" / "device-pyds" / triple
    run_dir = work / "run"
    shutil.rmtree(run_dir, ignore_errors=True)
    run_dir.mkdir(parents=True)
    with tarfile.open(work / "bundle.tar") as tf:
        tf.extractall(run_dir, filter="data")
    # The pinned wheels from the harness store, which is the coordinator's,
    # as test_device_row.py takes them for the corpus.
    for name, (want, url) in row.DEVICE_WHEELS.items():
        shutil.copyfile(buildlib._pinned_wheel(name, url, want),
                        run_dir / "bundle" / "wheels" / name)
    print(f"=== run: the import gate and the pyds suite on {device}, against "
          f"{wheel.name} ===", flush=True)
    got = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "release" / "device_run.py"),
         "--device", device, "--dir", device_dir,
         "--put", "bundle", "--get", "bundle/pyds-junit.xml",
         "--", "python3", "bundle/device_pyds.py", "bundle"],
        cwd=run_dir)
    if got.returncode != 0:
        junit = run_dir / "bundle" / "pyds-junit.xml"
        print(f"error: {wheel.name} does not pass the import gate and the pyds "
              f"suite on {device} (exit {got.returncode})"
              f"{'; its junit.xml is ' + str(junit) if junit.is_file() else ''}",
              file=sys.stderr)
        return got.returncode
    stamp = REPO / ".build" / "pyds-import" / plat / "PASSED"
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(f"{wheel.name}\n", encoding="utf-8")
    print(f"=== {wheel.name}: the import gate and the pyds suite passed on "
          f"{device}, {len(LEFT_OUT)} test(s) left out ===", flush=True)
    return 0


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[0] not in ("record", "run"):
        print("usage: test_device_pyds.py record|run <version> <triple>", file=sys.stderr)
        return 2
    half, version, triple = argv
    if triple not in row.DEVICE_ROWS:
        print(f"test_device_pyds: {triple} is no device row; DEVICE_ROWS names "
              f"{sorted(row.DEVICE_ROWS)}", file=sys.stderr)
        return 2
    return (record if half == "record" else run)(version, triple)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
