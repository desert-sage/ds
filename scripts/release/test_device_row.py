#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""test_device_row.py <version> <triple> — run the corpus ON a device row's device.

    python3 scripts/release/test_device_row.py 1.1.1 linux-glibc-armv6hf

A release row is not done until its artifact has passed the behaviour suite on
the machine it ships for (`test_libds_tarball.py` is the hosted rows' form). A
device row's machine builds nothing and compiles nothing, and the row ships no
`dsc` (`release_dsc.ROWS_WITHOUT_DSC`). So its corpus runs on the device through the row's
pyds wheel, over `.dsc` artefacts compiled here, since a `.dsc` does not
depend on the machine that compiled it.

Run on the coordinator, the one host that reaches the device (its `require`
is the device's token, build.ini `[caps]`), in two halves:

1. RECORD. The corpus runs here against the amd64 pyds wheel of the same
   build, with `DS_MERCURY_DSC` naming `dsc_replay.py` over that wheel's own
   `dsc`: every compile runs the release `dsc` and is kept. Its `dsc` and the
   device's libds are of one commit, so they share the version a loader
   checks ([LDET.1.10]). The run must pass: a store from a red run lacks the
   compiles past each failure, and the device's run would fail on those for
   a reason that is not the device's.
2. RUN. The tree the corpus reads, the store, the row's wheel, the pinned
   wheels the run installs (`DEVICE_WHEELS`), `dsc_replay.py` and
   `device_corpus.py` go to the device through `device_run.py`, which runs
   `device_corpus.py` there with the device's own `python3`. Nothing is
   fetched or compiled on the device.

The stamp `.build/rowtest/<triple>.stamp` is written when the device's run
passes, as `test_libds_tarball.py` writes the hosted rows'.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402,F401
import buildlib  # noqa: E402

CORPUS = "specs/conformance/harness/test_conformance.py"

# Each device row: the environment variable naming the ssh alias the
# coordinator reaches its device by, which the deployment sets, the directory
# on the device's own disk a run goes under, and the platform tag of the row's
# wheel.
DEVICE_ROWS = {
    "linux-glibc-armv6hf": ("DS_DEVICE_ARMV6HF", "/srv/ds-run", "linux_armv6l"),
}


def device_alias(triple: str) -> str:
    """The ssh alias of `triple`'s device, from the variable its row names."""
    name = DEVICE_ROWS[triple][0]
    alias = os.environ.get(name, "").strip()
    if not alias:
        raise SystemExit(f"test_device_row: ${name} is not set. It names the ssh "
                         f"alias the coordinator reaches the {triple} device by.")
    return alias

# The amd64 wheel the record half runs: the one pyds row this host runs.
RECORD_PLAT = "manylinux_2_39_x86_64"

# What the corpus reads, and only that, as paths from the tree's root: the
# vectors and their harness, the clauses and the Mercury runtime's suite the
# harness holds its tables to, the protos `field_order` reads, and the
# standard library [RCTS.1.2.14] resolves against. The bundle carries nothing
# else, so a path the harness comes to read fails the device's run by name.
TREE = ("specs/conformance", "specs/runtime/CONFORMANCE_TESTS", "proto",
        "stdlib", "compiler/mercury/test/test_behave.m")
# The kinds of file under TREE's directories the corpus reads, as the step's
# `reads` names them in release.build; the rest (READMEs, bytecode) stay here.
TREE_SUFFIXES = (".json", ".py", ".yaml", ".proto", ".ds")

# The pure-Python wheels the device's venv installs beside the row's, each
# {file: (sha256, address)}: device_wheels.lock's, an address being
# `$DS_DEVICE_WHEELS/<file>` where that is set. Each is fetched once into the
# harness store and held to its digest there (`buildlib._pinned_wheel`).
DEVICE_WHEELS_LOCK = Path(__file__).resolve().with_name("device_wheels.lock")
DEVICE_WHEELS_ENV = "DS_DEVICE_WHEELS"


def device_wheels(path: Path = DEVICE_WHEELS_LOCK,
                  environ=os.environ) -> dict[str, tuple[str, str]]:
    import configparser
    cp = configparser.ConfigParser(interpolation=None)
    if not cp.read(path, encoding="utf-8") or "device-wheels" not in cp:
        sys.exit(f"test_device_row: {path.name} has no [device-wheels]")
    store = environ.get(DEVICE_WHEELS_ENV, "").strip().rstrip("/")
    out: dict[str, tuple[str, str]] = {}
    for line in cp["device-wheels"].get("files", "").splitlines():
        if not line.strip():
            continue
        parts = line.split()
        if (len(parts) != 3 or not parts[0].endswith(".whl") or parts[0] in out
                or len(parts[1]) != 64 or set(parts[1]) - set("0123456789abcdef")
                or not parts[2].endswith("/" + parts[0])):
            sys.exit(f"test_device_row: {path.name} line {line.strip()!r} is not "
                     f"`<file>.whl <sha256> <address ending in the file>`, or "
                     f"names a file twice")
        out[parts[0]] = (parts[1], f"{store}/{parts[0]}" if store else parts[2])
    if not out:
        sys.exit(f"test_device_row: {path.name} pins no wheel")
    return out


DEVICE_WHEELS = device_wheels()


def one_wheel(version: str, plat: str) -> Path:
    """The one ds_lang wheel of `version` and `plat` in dist/; any other count
    is refused, as the import gate refuses one (`dist/` holds every row's)."""
    found = sorted((REPO / "dist").glob(f"ds_lang-{version}-*-{plat}.whl"))
    if len(found) != 1:
        sys.exit(f"test_device_row: expected one ds_lang-{version} wheel tagged "
                 f"{plat} in dist/, found {[w.name for w in found]}")
    return found[0]


def tree_files(root: Path = REPO) -> list[Path]:
    """Every file of TREE under `root`, sorted, less Python's bytecode."""
    out: list[Path] = []
    for rel in TREE:
        p = root / rel
        if p.is_file():
            out.append(p)
        elif p.is_dir():
            out += [f for f in p.rglob("*") if f.is_file()
                    and f.suffix in TREE_SUFFIXES]
        else:
            sys.exit(f"test_device_row: the corpus reads {rel}, which the tree "
                     f"does not hold")
    return sorted(out)


def pack(out: Path, files: list[Path], root: Path) -> None:
    """`files` as a tar at `out`, each named by its path from `root`."""
    with tarfile.open(out, "w") as tf:
        for f in files:
            tf.add(f, arcname=f.relative_to(root).as_posix(), recursive=False)


def record(version: str, work: Path) -> Path:
    """The record half: the corpus here, every compile kept. The store."""
    wheel = one_wheel(version, RECORD_PLAT)
    site, store, scratch = work / "record-site", work / "store", work / "record-scratch"
    for d in (site, store, scratch):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
    buildlib.sh(sys.executable, "-m", "pip", "install", "--no-deps",
                "--ignore-installed", "--no-index", "--target", str(site), str(wheel))
    real = site / "pyds" / "bin" / "dsc"
    if not real.is_file():
        sys.exit(f"test_device_row: {wheel.name} carries no pyds/bin/dsc to "
                 f"record compiles with")
    env = {**os.environ,
           "DS_MERCURY_DSC": str(REPO / "scripts" / "release" / "dsc_replay.py"),
           "DS_DSC_REPLAY_STORE": str(store),
           "DS_DSC_REPLAY_REAL": str(real),
           "DS_MERCURY_SCRATCH": str(scratch),
           "PYTHONPATH": os.pathsep.join(
               p for p in (str(site), os.environ.get("PYTHONPATH", "")) if p)}
    print(f"=== record: the corpus against {wheel.name}, its dsc's compiles "
          f"kept in {store} ===", flush=True)
    got = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p",
                          "no:cacheprovider", CORPUS], cwd=REPO, env=env)
    if got.returncode != 0:
        sys.exit(f"test_device_row: the corpus does not pass against "
                 f"{wheel.name} (exit {got.returncode}), so its store lacks the "
                 f"compiles past each failure and cannot judge the device")
    kept = sum(1 for _ in store.rglob("*.json"))
    if not kept:
        sys.exit("test_device_row: the record run kept no compile; the corpus "
                 "did not compile through dsc_replay.py")
    print(f"=== record: {kept} compile(s) kept ===", flush=True)
    return store


def bundle(version: str, triple: str, store: Path, work: Path) -> Path:
    """The directory `device_run.py` puts on the device."""
    plat = DEVICE_ROWS[triple][2]
    out = work / "bundle"
    shutil.rmtree(out, ignore_errors=True)
    (out / "wheels").mkdir(parents=True)
    pack(out / "tree.tar", tree_files(), REPO)
    pack(out / "store.tar", sorted(f for f in store.rglob("*.json")), store)
    shutil.copy2(one_wheel(version, plat), out / "wheels")
    for name, (want, url) in DEVICE_WHEELS.items():
        shutil.copyfile(buildlib._pinned_wheel(name, url, want), out / "wheels" / name)
    for script in ("device_corpus.py", "dsc_replay.py"):
        shutil.copy2(REPO / "scripts" / "release" / script, out / script)
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: test_device_row.py <version> <triple>", file=sys.stderr)
        return 2
    version, triple = argv
    if triple not in DEVICE_ROWS:
        print(f"test_device_row: {triple} is no device row; DEVICE_ROWS names "
              f"{sorted(DEVICE_ROWS)}", file=sys.stderr)
        return 2
    _, device_dir, _ = DEVICE_ROWS[triple]
    device = device_alias(triple)
    work = REPO / ".build" / "device-row" / triple
    work.mkdir(parents=True, exist_ok=True)

    store = record(version, work)
    out = bundle(version, triple, store, work)
    print(f"=== run: the corpus on {device}, against the {triple} wheel ===",
          flush=True)
    junit = out / "junit.xml"
    junit.unlink(missing_ok=True)
    got = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "release" / "device_run.py"),
         "--device", device, "--dir", device_dir,
         "--put", "bundle", "--get", "bundle/junit.xml",
         "--", "python3", "bundle/device_corpus.py", "bundle"],
        cwd=work)
    if got.returncode != 0:
        print(f"error: the {triple} wheel does not pass the corpus on {device} "
              f"(exit {got.returncode}){'; its junit.xml is ' + str(junit) if junit.is_file() else ''}. "
              f"The row is not done.", file=sys.stderr)
        return got.returncode
    stamp = REPO / ".build" / "rowtest" / f"{triple}.stamp"
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(f"{triple} passed the corpus on {device} against its own "
                     f"wheel\n", encoding="utf-8")
    print(f"=== {triple}: corpus passed on {device} ===", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
