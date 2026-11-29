#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""The pyds wheel's import gate and suite, on a device, against its row's wheel.

    python3 device_pyds.py BUNDLE

Run ON THE DEVICE, by `test_device_pyds.py run` through `device_run.py`, in the
directory `device_run.py` made for the run, with the device's own `python3`.
It uses the standard library alone: nothing is installed on the device for it.
It is the device row's form of `wheel_import_gate.py --abi3 … --check
check_pyds_import.py --suite bindings/python/tests`, the table PydsWheel's
`-import` step every hosted wheel passes on its own machine.

BUNDLE is the directory `test_device_pyds.py record` made:

    tree.tar              what the suite reads (`test_device_pyds.PYDS_TREE`)
    store.tar             the compiles the coordinator's run recorded
    check.dsc             check_pyds_import's program, compiled there by the
                          release `dsc` of this build
    left_out.json         the tests this run leaves out, each with its reason
    wheels/               the row's wheel and the pinned wheels the run installs
    planted/              the negative fixture: the row's wheel with its
                          extension emptied, which the check must refuse
    dsc_replay.py, check_pyds_import.py, wheel_import_gate.py

In order, each of which fails the run:

1. the row's wheel is the stable-ABI wheel pyproject promises
   (`wheel_import_gate.stable_abi_refusal`);
2. the planted wheel, installed in a venv of its own, is refused by the check;
3. the row's wheel, installed with the pinned wheels in a venv of the device's
   interpreter from BUNDLE alone (`--no-index`), passes
   `check_pyds_import.py --recorded-artefact check.dsc` from outside the tree;
4. the pyds suite, `bindings/python/tests`, passes in that venv, with
   `DS_MERCURY_DSC` naming `dsc_replay.py` over the store, less the tests
   `left_out.json` names, which are printed with their reasons first.

Nothing is fetched or compiled on the device: a compile the store does not hold
fails its test. pytest's summary goes to standard output and
`BUNDLE/pyds-junit.xml`, which the step copies back. The exit status is the
suite's, 1 when a check before it fails, or 2 when a setup command fails.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

SUITE = "bindings/python/tests"
ROOT = "bindings/python"


def sh(*argv: str, env: dict[str, str] | None = None, cwd: Path | None = None) -> int:
    print("device_pyds: " + " ".join(argv), flush=True)
    return subprocess.run(argv, env=env, cwd=cwd).returncode


def venv(where: Path, wheels: list[Path]) -> str | None:
    """A venv of this interpreter at `where` with `wheels` installed from the
    bundle alone; its python, or None when a setup command fails."""
    if sh(sys.executable, "-m", "venv", str(where)):
        return None
    python = str(where / "bin" / "python")
    if sh(python, "-m", "pip", "install", "--no-index", "--no-cache-dir",
          "--disable-pip-version-check", *map(str, wheels)):
        return None
    return python


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: device_pyds.py BUNDLE", file=sys.stderr)
        return 2
    bundle = Path(argv[0]).resolve()
    tree, store = bundle / "tree", bundle / "store"
    for name, into in (("tree.tar", tree), ("store.tar", store)):
        with tarfile.open(bundle / name) as tf:
            tf.extractall(into, filter="data")
    wheels = sorted((bundle / "wheels").glob("*.whl"))
    rows = [w for w in wheels if w.name.startswith("ds_lang-")]
    planted = sorted((bundle / "planted").glob("ds_lang-*.whl"))
    if len(rows) != 1 or len(planted) != 1:
        print(f"device_pyds: expected one ds_lang wheel and one planted one in "
              f"the bundle, found {[w.name for w in rows]} and "
              f"{[w.name for w in planted]}", file=sys.stderr)
        return 2
    row = rows[0]
    print(f"device_pyds: {sys.version.split()[0]} on {os.uname().machine}; "
          f"{row.name}", flush=True)

    # 1. The stable-ABI wheel pyproject promises.
    sys.path.insert(0, str(bundle))
    import wheel_import_gate  # noqa: E402,PLC0415
    refused = wheel_import_gate.stable_abi_refusal(
        str(row), tree / ROOT / "pyproject.toml")
    if refused:
        print(f"device_pyds: REFUSED — {refused}", file=sys.stderr)
        return 1
    print(f"device_pyds: {row.name} is the stable-ABI wheel "
          f"{ROOT}/pyproject.toml promises", flush=True)

    check = [str(bundle / "check_pyds_import.py"), "--recorded-artefact",
             str(bundle / "check.dsc")]
    protobuf = [w for w in wheels if w.name.startswith("protobuf-")]

    # 2. The negative fixture: the check refuses a wheel whose extension is
    # empty, on this device, every run.
    bad = venv(bundle / "venv-planted", [*planted, *protobuf])
    if bad is None:
        return 2
    (bundle / "check-planted").mkdir()
    if sh(bad, *check, cwd=bundle / "check-planted") == 0:
        print(f"device_pyds: the check passed {planted[0].name}, whose "
              f"extension is empty: it refuses nothing here", file=sys.stderr)
        return 1
    print("device_pyds: the planted wheel is refused, as it must be", flush=True)

    # 3. The import gate, from outside the tree.
    python = venv(bundle / "venv", wheels)
    if python is None:
        return 2
    (bundle / "check").mkdir()
    if sh(python, *check, cwd=bundle / "check"):
        return 1

    # 4. The suite, less what left_out.json names, said before it runs.
    left_out = json.loads((bundle / "left_out.json").read_text(encoding="utf-8"))
    print(f"device_pyds: {len(left_out)} test(s) of the suite are left out of "
          f"this run:", flush=True)
    for node, why in sorted(left_out.items()):
        print(f"device_pyds:   {node}: {why}", flush=True)
    replay = bundle / "dsc_replay.py"
    replay.chmod(0o755)
    scratch = bundle / "scratch"
    scratch.mkdir()
    (bundle / "run").mkdir()
    env = {**os.environ,
           "DS_MERCURY_DSC": str(replay),
           "DS_DSC_REPLAY_STORE": str(store),
           "DS_MERCURY_SCRATCH": str(scratch),
           # dsc_replay.py's `#!/usr/bin/env python3` is the venv's.
           "PATH": f"{bundle / 'venv' / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}"}
    env.pop("DS_DSC_REPLAY_REAL", None)
    deselect = [a for node in sorted(left_out) for a in ("--deselect", node)]
    # The basetemp's parent: pytest makes the basetemp and not what is above
    # it, and the bundle's tree has no `.build` (test_scratch_and_paths holds
    # tmp_path inside the tree).
    (tree / ".build").mkdir(exist_ok=True)
    # `-rs`: a test the suite itself skips on this machine is named, with its
    # reason, on every run.
    return sh(python, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider",
              "--rootdir", str(tree / ROOT), "--basetemp", str(tree / ".build" / "pytest"),
              f"--junitxml={bundle / 'pyds-junit.xml'}", *deselect,
              str(tree / SUITE), env=env, cwd=bundle / "run")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
