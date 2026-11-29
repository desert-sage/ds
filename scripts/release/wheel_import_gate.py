#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Install a built wheel into a clean venv and import it.

Parameterized over the distribution (`--dist`, `--pattern`, `--check`,
`--work`). A wheel can link cleanly and fail at load on an undefined symbol;
importing it where it was built catches that before it ships.

The venv and the install are shared. The property is not: each distribution
names its own `--check` script stating what it must be able to do, since a
check that only proves "something imported" is weak.

A native wheel is per-architecture, so each gate names its own with
`--pattern` or `--plat`, and more than one match is refused rather than
picked between.

build-unit runs one argv per step with no inline shell, and the check needs a
venv, an install, and a working directory that is not the repo root first:
this is that driver.

`--system-site-packages`: the property under test is whether the wheel
carries what its import needs, not whether its dependencies can be
downloaded, and the build host has no network. Installing the wheel
`--no-deps` over the image's site-packages isolates exactly one package, the
artifact, and its dependencies come from the image.

THE CWD MOVES: from a directory where the source tree is importable, the
check would pass on the tree rather than on the artifact.

`.build/`, NOT A TEMPDIR: it is gitignored, on real disk, and survives the
run so a failure can be inspected.

Usage, from the repo root::

    python3 scripts/release/wheel_import_gate.py [--assets dist]
"""
from __future__ import annotations

import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _wheel(assets: str, dist: str, pattern: str) -> str | None:
    """The one `dist` wheel matching `pattern` in `assets`, or None with a reason.

    MORE THAN ONE IS AN ERROR, NOT A PICK-THE-NEWEST. `dist/` accumulates across
    builds, and choosing one could pass the gate against an artifact the
    release does not ship.

    `pattern` NARROWS BEYOND THE DISTRIBUTION NAME because a native wheel is
    per-architecture: a release builds three `pyds-*` wheels into one `dist/`
    on a shared fs-host, and only the one for THIS machine can be imported
    here. Without it every arch's gate would see three and refuse.
    """
    found = sorted(glob.glob(os.path.join(assets, pattern)))
    if not found:
        print(f"wheel_import_gate: no {dist} wheel matching {pattern} in "
              f"{assets}/ — nothing to check (did the wheel step run?)")
        return None
    if len(found) > 1:
        names = ", ".join(os.path.basename(f) for f in found)
        print(f"wheel_import_gate: REFUSED — {len(found)} {dist} wheels in "
              f"{assets}/ matching {pattern} ({names}). Which one ships is "
              f"ambiguous, and checking the wrong one passes while the released "
              f"artifact is broken.")
        return None
    return found[0]


def _floor(pyproject: Path) -> tuple[int, int]:
    """`requires-python = ">=3.12"` -> (3, 12): the one statement of the floor."""
    import tomllib
    spec = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["requires-python"]
    m = re.fullmatch(r">=\s*3\.(\d+)", spec.strip())
    if not m:
        raise SystemExit(f"wheel_import_gate: {pyproject} says requires-python "
                         f"{spec!r}, not `>=3.N`")
    return 3, int(m.group(1))


def stable_abi_refusal(wheel: str, pyproject: Path) -> str | None:
    """Why WHEEL is not the stable-ABI wheel PYPROJECT promises, or None.

    pyds ships abi3 wheels built against the
    floor's limited API. One wheel per platform then installs on every CPython
    from the floor up, so three things must agree with `requires-python`: the
    wheel's tags (`cp3N-abi3-<plat>`), its METADATA's `Requires-Python`, and the
    extension's own name (`_pyds.abi3.so`). A cp312-cp312 wheel installs on 3.12
    alone; a cp314-abi3 one refuses 3.12. Both build, both import here, and
    neither is the wheel the release promises."""
    major, minor = _floor(pyproject)
    want = f"cp{major}{minor}"
    parts = os.path.basename(wheel)[:-len(".whl")].split("-")
    if len(parts) < 5 or (parts[-3], parts[-2]) != (want, "abi3"):
        tags = "-".join(parts[-3:-1]) if len(parts) >= 5 else "no tags"
        return f"{os.path.basename(wheel)} is tagged {tags}, not {want}-abi3"
    with zipfile.ZipFile(wheel) as z:
        names = z.namelist()
        metas = [n for n in names if n.endswith(".dist-info/METADATA")]
        if len(metas) != 1:
            return f"{os.path.basename(wheel)} holds {len(metas)} METADATA files"
        meta = z.read(metas[0]).decode("utf-8").splitlines()
    requires = [line.split(":", 1)[1].strip() for line in meta
                if line.startswith("Requires-Python:")]
    if requires != [f">={major}.{minor}"]:
        return f"its METADATA says Requires-Python {requires}, not ['>={major}.{minor}']"
    ext = [n for n in names if re.search(r"/_pyds\.[^/]*\.so$", n)]
    if len(ext) != 1 or not ext[0].endswith("_pyds.abi3.so"):
        return f"its extension is {ext}, not one _pyds.abi3.so"
    return None


def run_suite(py: Path, work: Path, paths: list[Path]) -> int:
    """pytest over PATHS with the interpreter PY, from WORK; its exit status."""
    version = subprocess.run([str(py), "--version"],
                             capture_output=True, text=True).stdout.strip()
    print(f"wheel_import_gate: the suite on {version}: "
          f"{' '.join(str(p) for p in paths)}", flush=True)
    return subprocess.run([str(py), "-m", "pytest", "-q", "-p", "no:cacheprovider",
                           "--basetemp", str(work / "pytest"), *map(str, paths)],
                          cwd=str(work)).returncode


def main() -> int:
    p = argparse.ArgumentParser(prog="wheel_import_gate")
    p.add_argument("--assets", default="dist",
                   help="directory holding the built wheel (default: dist)")
    p.add_argument("--dist", required=True,
                   help="distribution name, for messages")
    p.add_argument("--plat", default=None,
                   help="platform tag of the ONE wheel to check (e.g. "
                        "manylinux_2_39_x86_64); forms <dist>-*<plat>.whl")
    p.add_argument("--pattern", default=None,
                   help="glob selecting the ONE wheel to check, relative to "
                        "--assets (default: from --plat, else <dist>-*.whl)")
    p.add_argument("--check", required=True,
                   help="repo-relative script stating the property, run inside "
                        "the venv")
    p.add_argument("--abi3", default=None,
                   help="repo-relative pyproject.toml whose requires-python the "
                        "wheel's cp3N-abi3 tags, METADATA and extension name "
                        "must match")
    p.add_argument("--work", default=".build/wheel-import",
                   help="repo-relative venv/stamp directory "
                        "(default: .build/wheel-import)")
    p.add_argument("--suite", action="append", default=[],
                   help="repo-relative test path pytest runs with the venv's "
                        "interpreter, against the installed wheel, after the "
                        "check (repeatable)")
    args = p.parse_args()

    # PER-DISTRIBUTION, so two gates on one host cannot share a venv or a stamp.
    # The `pyds` gates are placed per architecture, and may share a host.
    work = REPO / args.work
    # `--plat` RATHER THAN A GLOB ON THE COMMAND LINE. A remote step's argv
    # reaches the host through its shell, so a `*` written in a buildfile would
    # be expanded against the step's cwd before this process sees it. The
    # wildcard is formed here, where nothing can expand it.
    pattern = (args.pattern
               or (f"{args.dist}-*{args.plat}.whl" if args.plat
                   else f"{args.dist}-*.whl"))

    wheel = _wheel(args.assets, args.dist, pattern)
    if wheel is None:
        return 1
    if args.abi3:
        refused = stable_abi_refusal(wheel, REPO / args.abi3)
        if refused:
            print(f"wheel_import_gate: REFUSED — {refused}. The wheel is "
                  f"built; it is not the one {args.abi3} promises.")
            return 1
        print(f"wheel_import_gate: {os.path.basename(wheel)} is the stable-ABI "
              f"wheel {args.abi3} promises")

    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)

    py = work / "bin" / "python"
    steps = [
        [sys.executable, "-m", "venv", "--system-site-packages", str(work)],
        [str(py), "-m", "pip", "install", "--quiet", "--no-deps", "--no-index",
         "--force-reinstall", os.path.abspath(wheel)],
    ]
    for cmd in steps:
        r = subprocess.run(cmd)
        if r.returncode != 0:
            print(f"wheel_import_gate: FAILED at: {' '.join(cmd)}")
            return r.returncode

    print(f"wheel_import_gate: installed {os.path.basename(wheel)}, importing "
          f"it from {work}")
    # cwd=work, and the check is named by absolute path so the interpreter puts
    # the check's own directory on sys.path rather than the repo root.
    r = subprocess.run([str(py), str(REPO / args.check)], cwd=str(work))
    if r.returncode != 0:
        return r.returncode

    # THE SUITE, AGAINST THE ARTIFACT. The import proves the wheel
    # loads; the suite proves it behaves, on the interpreter the wheel is
    # certified for, which is the one this venv was made from. The tests
    # import the pyds this venv installed: the binding's source is under
    # src/, which pytest's rootdir insertion does not reach, so the tree
    # cannot answer for the artifact. --basetemp inside the clone, as the pyds
    # gate's, and no cache
    # provider, which would write .pytest_cache into the tree. pytest exits 5
    # when it collects nothing, so a suite that ran no test fails here too.
    if args.suite:
        rc = run_suite(py, work, [REPO / s for s in args.suite])
        if rc != 0:
            print(f"wheel_import_gate: FAILED — the suite against "
                  f"{os.path.basename(wheel)} exited {rc}")
            return rc

    # An explicit stamp, written ONLY on success, rather than declaring the
    # venv's own `pyvenv.cfg` as the step's Output. The venv exists as soon as
    # it is created, so it would be present after a FAILED check too — a
    # product whose existence does not mean what the step means.
    (work / "PASSED").write_text(f"{os.path.basename(wheel)}\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
