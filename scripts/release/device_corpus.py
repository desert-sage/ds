#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Run the conformance corpus on a device, against its row's wheel.

    python3 device_corpus.py BUNDLE

Run ON THE DEVICE, by `test_device_row.py` through `device_run.py`, in the
directory `device_run.py` made for the run, with the device's own `python3`.
It uses the standard library alone: nothing is installed on the device for it.

BUNDLE is the directory `test_device_row.py` put there:

    tree.tar       the tree the corpus reads: the vectors and their harness,
                   the clauses and protos it holds itself to, the standard
                   library
    store.tar      the compiles the coordinator's run recorded (`dsc_replay.py`)
    wheels/        the row's pyds wheel and the pinned wheels the run installs
    dsc_replay.py  the `dsc` the run compiles with

It unpacks both archives, makes a venv with the device's interpreter, installs
the wheels into it from BUNDLE alone (`--no-index`: the device fetches
nothing), and runs `specs/conformance/harness/test_conformance.py` there, with
`DS_MERCURY_DSC` naming `dsc_replay.py` over the store. Nothing is compiled on
the device: a compile the store does not hold fails its fixture.

pytest's summary goes to standard output and `BUNDLE/junit.xml`, which the
step copies back. The exit status is pytest's, or 2 when a setup command fails.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tarfile
from pathlib import Path

CORPUS = "specs/conformance/harness/test_conformance.py"


def sh(*argv: str, env: dict[str, str] | None = None, cwd: Path | None = None) -> int:
    print("device_corpus: " + " ".join(argv), flush=True)
    return subprocess.run(argv, env=env, cwd=cwd).returncode


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: device_corpus.py BUNDLE", file=sys.stderr)
        return 2
    bundle = Path(argv[0]).resolve()
    tree, store, venv = bundle / "tree", bundle / "store", bundle / "venv"
    for name, into in (("tree.tar", tree), ("store.tar", store)):
        with tarfile.open(bundle / name) as tf:
            tf.extractall(into, filter="data")
    wheels = sorted((bundle / "wheels").glob("*.whl"))
    rows = [w for w in wheels if w.name.startswith("ds_lang-")]
    if len(rows) != 1:
        print(f"device_corpus: expected one ds_lang wheel in the bundle, found "
              f"{[w.name for w in rows]}", file=sys.stderr)
        return 2
    print(f"device_corpus: {sys.version.split()[0]} on {os.uname().machine}; "
          f"{rows[0].name}", flush=True)

    if sh(sys.executable, "-m", "venv", str(venv)):
        return 2
    python = str(venv / "bin" / "python")
    if sh(python, "-m", "pip", "install", "--no-index", "--no-cache-dir",
          "--disable-pip-version-check", *map(str, wheels)):
        return 2

    replay = bundle / "dsc_replay.py"
    replay.chmod(0o755)
    scratch = bundle / "scratch"
    scratch.mkdir()
    env = {**os.environ,
           "DS_MERCURY_DSC": str(replay),
           "DS_DSC_REPLAY_STORE": str(store),
           "DS_MERCURY_SCRATCH": str(scratch),
           # dsc_replay.py's `#!/usr/bin/env python3` is the venv's.
           "PATH": f"{venv / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}"}
    env.pop("DS_DSC_REPLAY_REAL", None)
    return sh(python, "-m", "pytest", "-q", "-p", "no:cacheprovider",
              f"--junitxml={bundle / 'junit.xml'}", CORPUS, env=env, cwd=tree)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
