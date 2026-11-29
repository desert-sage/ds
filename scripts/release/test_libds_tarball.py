#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""test_libds_tarball.py <version> <triple> — run the corpus against a SHIPPED tarball.

    python3 scripts/release/test_libds_tarball.py 0.13.1 linux-glibc-amd64

A release row is not done until its artifact has passed the behaviour suite,
on the host that built it. This is that step. It is placed with the same
`require` tokens as the row it tests, so build-unit puts it on the same
machine, and `manifest` reads the stamp it writes, so SHA256SUMS cannot exist
for a row whose suite did not pass.

## It tests the ARTIFACT, not the tree

`runtime/src/libds/libds.a` is whatever the last build left there;
`builds/ds-libds-<v>-<triple>.tar.gz` is what an integrator receives. They can
differ, invisibly until something links the wrong one. So this unpacks the
tarball and puts its `lib/libds.a` and `include/libds.h` where pyds's meson
looks (`runtime/src/libds/`, `runtime/include/`; meson.build hardcodes both),
then builds the binding against them. What runs is the shipped bytes.

## The whole corpus

The full suite, on every row, the slow ones included: the suite's guarantee is
that a DS program compiles to the same program and runs identically on every
architecture DS ships, and a subset weakens it.

## No published wheel

The harness's pyds is a published wheel, which is not the artifact this row
just built, and a new architecture has none. So the binding is built here
from what is in hand.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402
import buildlib  # noqa: E402


def _unpack(version: str, triple: str) -> Path:
    tarball = REPO / "builds" / f"ds-libds-{version}-{triple}.tar.gz"
    if not tarball.is_file():
        sys.exit(f"test_libds_tarball: {tarball} does not exist. This step runs "
                 f"AFTER the row that makes it; if it ran first, the graph edge "
                 f"is missing rather than the file.")
    out = Path(tempfile.mkdtemp(prefix=f"rowtest-{triple}."))
    with tarfile.open(tarball) as tf:
        tf.extractall(out, filter="data")
    roots = [p for p in out.iterdir() if p.is_dir()]
    if len(roots) != 1:
        sys.exit(f"test_libds_tarball: expected one top-level directory in "
                 f"{tarball.name}, found {[p.name for p in roots]}")
    return roots[0]


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: test_libds_tarball.py <version> <triple>", file=sys.stderr)
        return 2
    version, triple = argv

    # EXCUSED BY NAME, never inferred. The corpus compiles every fixture
    # through `pyds.compile()`, which needs a `dsc` that runs on this row's
    # machine; a row that ships none has none to give it. The list is
    # `ROWS_WITHOUT_DSC`, so a row that starts shipping a compiler starts being
    # tested here with no edit to this file.
    import release_dsc
    if triple in release_dsc.ROWS_WITHOUT_DSC:
        why = release_dsc.ROWS_WITHOUT_DSC[triple]
        print(f"=== {triple}: corpus NOT run -- the row ships no dsc ({why}); "
              f"excused until it does ===", flush=True)
        _stamp(triple, f"{triple} excused: ships no dsc ({why})\n")
        return 0

    staged = _unpack(version, triple)
    print(f"=== testing the SHIPPED {triple} artifact, not the tree ===", flush=True)

    lib = staged / "lib" / "libds.a"
    hdr = staged / "include" / "libds.h"
    for p in (lib, hdr):
        if not p.is_file():
            sys.exit(f"test_libds_tarball: {p.relative_to(staged)} is not in the "
                     f"tarball. The row staged something this step cannot test.")

    # SUBSTITUTE, deliberately overwriting. pyds's meson.build hardcodes
    # `runtime/src/libds` and `runtime/include`, so this is the seam where a
    # shipped archive can be put under the binding without patching meson.
    shutil.copy2(lib, REPO / "runtime" / "src" / "libds" / "libds.a")
    shutil.copy2(hdr, REPO / "runtime" / "include" / "libds.h")
    print(f"--- {lib.name} <- {triple} tarball ---", flush=True)

    # pyds is built here, over the archive just staged, and not taken from
    # build_harness_substrate(): that is the harness's published pyds, which is
    # not this row's artifact.
    dsc = staged / "bin" / "dsc"
    if not dsc.is_file():
        sys.exit(f"test_libds_tarball: {triple} is not in ROWS_WITHOUT_DSC but its "
                 f"tarball has no bin/dsc, so there is no compiler to run the "
                 f"corpus with. The row and the list disagree.")

    # The interpreter the image names for tests. ds-musl-test builds CPython
    # 3.14 beside Alpine's 3.12 and exports DS_TEST_PYTHON rather than replacing
    # the `python3` every build step runs; pyds requires >= 3.14.
    python = os.environ.get("DS_TEST_PYTHON") or sys.executable

    # VENDORED, as the wheel is (`buildlib.pip_wheel_pyds`): no image carries
    # the system protobuf-c, so meson finds `libprotobuf-c` only through the
    # vendored prefixes' pkg-config. PATH is put back for the reason the wheel
    # puts it back: `protoc` stays the image's.
    import vendor
    env = None
    opts: list[str] = []
    if vendor.enabled():
        env = vendor.dep_env(list(vendor.prefixes().values()))
        env["PATH"] = os.environ["PATH"]
        opts = ["-Csetup-args=-Dvendored=true"]
    # meson-python looks for `meson` on PATH, and ds-musl-test installs it beside
    # DS_TEST_PYTHON, which is deliberately not on PATH (see above).
    env = {**(env or os.environ),
           "PATH": f"{Path(python).parent}{os.pathsep}{os.environ['PATH']}"}
    # INTO THE ROW'S SCRATCH, not the image's site-packages: the step runs as
    # the ssh user (`[docker] run-as`), who cannot write the image.
    # `--target` plus PYTHONPATH below is the same pyds,
    # reachable by the corpus run and by nothing else.
    scratch = REPO / ".build" / "rowtest-scratch" / triple
    site = scratch / "site"
    shutil.rmtree(site, ignore_errors=True)
    site.mkdir(parents=True)
    print(f"=== pyds ({python}{', vendored' if opts else ''}) -> {site} ===",
          flush=True)
    # `--ignore-installed --no-deps`: `--target` alone resolves against the
    # ambient environment and skips what is already satisfied there (see
    # buildlib.harness_substrate), so a pyds in the image would leave the
    # target empty and the corpus would test the image's. pyds's own
    # dependencies are the image's, as they were.
    buildlib.sh(python, "-m", "pip", "install", *opts, "--no-build-isolation",
                "--ignore-installed", "--no-deps", "--target", str(site),
                "bindings/python", env=env)

    # The compiler is the ROW'S OWN `bin/dsc`, so the corpus also proves the
    # shipped compiler and the shipped runtime agree.
    run_env = {**os.environ, "DS_MERCURY_DSC": str(dsc),
               "DS_MERCURY_SCRATCH": str(scratch),
               "PYTHONPATH": os.pathsep.join(
                   p for p in (str(site), os.environ.get("PYTHONPATH", "")) if p)}
    print(f"=== conformance corpus against {triple} (dsc: the tarball's) ===",
          flush=True)
    got = subprocess.run(
        [python, "-m", "pytest", "-q",
         "specs/conformance/harness/test_conformance.py"],
        cwd=REPO, env=run_env)
    if got.returncode != 0:
        print(f"error: the {triple} artifact does not pass the behaviour suite. "
              f"The row is not done.", file=sys.stderr)
        return got.returncode

    _stamp(triple, f"{triple} passed the corpus against its own tarball\n")
    print(f"=== {triple}: corpus passed against the shipped artifact ===", flush=True)
    return 0


def _stamp(triple: str, text: str) -> None:
    stamp = REPO / ".build" / "rowtest" / f"{triple}.stamp"
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
