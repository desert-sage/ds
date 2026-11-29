#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Import `pyds` from an installed wheel and prove its native extension LOADS.

Run inside the venv `scripts/release/wheel_import_gate.py` built, from that venv's directory:

    wheel_import_gate.py --dist ds_lang --pattern 'ds_lang-*manylinux_2_39_x86_64.whl' \\
                         --check scripts/release/check_pyds_import.py --work .build/pyds-import

## The property, and why `import pyds` alone is nearly enough

`pyds` is a C extension statically linked against `libds.a`. A static archive
does not resolve its own undefined symbols, so an archive that is MISSING
compile units still links into `_pyds.*.so` without complaint; the failure
appears the first time the dynamic loader is asked for the extension, as

    ImportError: _pyds.cpython-314-riscv64-linux-gnu.so:
    undefined symbol: ds_series_register_builtin_backends

That is the whole defect that put a broken wheel on the v0.13.1 release. So the
load IS the check, and it is cheap — importing the extension is what makes the
loader resolve every symbol it needs.

## Why it does not stop at the import

`import pyds` may not import the extension: a package's `__init__` can defer
it, and then a wheel with a dead `_pyds` imports perfectly and the gate reports
green on exactly the thing it exists to catch. So the extension module is named
explicitly and then USED — `Engine()` crosses into native code, which is the
difference between "the shared object loaded" and "the shared object works".

## Why it refuses a tree import

`bindings/python/src/pyds/` is the source package, and it is importable from
anywhere its parent lands on `sys.path`. An import that resolves there would
pass against a tree that always has everything, while the artifact under test is
short — the same false green `check_wheel_import` refuses for `ds_compiler`, and
worse here, because the tree's `_pyds` is built from the tree's `libds.a`.

## A row whose wheel carries no compiler

    check_pyds_import.py --recorded-artefact CHECK.dsc

A row in `release_dsc.ROWS_WITHOUT_DSC` ships its wheel with no `dsc`, and its
machine compiles nothing (a device row's, run there by
`scripts/release/device_pyds.py`). Then the wheel must carry no `pyds/bin/dsc`,
so the row's statement is checked rather than assumed, and the compile half is
CHECK_SOURCE compiled on the coordinator by the release `dsc` of the same
build: this wheel's libds loads it only if the two share the version a loader
checks ([LDET.1.10]), and the rule fires when its fact is asserted.
"""
from __future__ import annotations

import sys
from pathlib import Path

# The program the compile half compiles and loads, on every row: compiled here
# by the bundled `dsc`, or on the coordinator for a row with none.
CHECK_SOURCE = ('use default\n\n'
                'schema Trig scope logical:\n    v: Int key\n\n'
                'rule r:\n    Trig\n->\n    log info "ok"\n')


def main(argv: list[str]) -> int:
    recorded = None
    if argv[:1] == ["--recorded-artefact"] and len(argv) == 2:
        recorded = Path(argv[1])
    elif argv:
        print("usage: check_pyds_import.py [--recorded-artefact CHECK.dsc]",
              file=sys.stderr)
        return 2
    try:
        import pyds                                            # noqa: PLC0415
    except Exception as e:                                     # noqa: BLE001
        print(f"check_pyds_import: REFUSED — `import pyds` failed: "
              f"{type(e).__name__}: {e}")
        return 1

    where = Path(pyds.__file__).resolve().parent
    print(f"check_pyds_import: pyds at {where}")

    # Derived defensively, as check_wheel_import does: this file may be run from
    # a path where parents[1] is not the repo, and a check that crashes reports
    # nothing.
    parents = Path(__file__).resolve().parents
    tree = (parents[2] / "bindings" / "python" / "src" / "pyds"
            if len(parents) > 1 else None)
    if tree is not None and (tree == where or tree in where.parents):
        print(f"check_pyds_import: REFUSED — imported {where}, which is the "
              f"in-tree package, not the installed wheel. The tree's extension "
              f"is built from the tree's libds.a; only the artifact can be "
              f"short.")
        return 2

    # THE EXTENSION, NAMED. `import pyds` alone can succeed while `_pyds` is
    # never loaded, which is the case this gate exists for.
    try:
        import pyds._pyds as _ext                               # noqa: PLC0415
    except Exception as e:                                      # noqa: BLE001
        print(f"check_pyds_import: REFUSED — the native extension did not "
              f"load: {type(e).__name__}: {e}")
        return 1
    print(f"check_pyds_import: extension at {getattr(_ext, '__file__', '?')}")

    # AND USED. Loading resolves the symbols; calling proves the library behind
    # them is the one that was meant to ship.
    try:
        eng = pyds.Engine()
    except Exception as e:                                      # noqa: BLE001
        print(f"check_pyds_import: REFUSED — the extension loaded but "
              f"pyds.Engine() failed: {type(e).__name__}: {e}")
        return 1
    del eng

    rc = (_check_bundled_compiler(pyds) if recorded is None
          else _check_without_compiler(pyds, recorded))
    if rc:
        return rc
    print(f"check_pyds_import: OK — {where}")
    return 0


def _check_without_compiler(pyds, recorded: Path) -> int:
    """The wheel carries no compiler, and loads and runs what the same
    build's release `dsc` compiled from CHECK_SOURCE."""
    bundled = pyds._BUNDLED_DSC
    if bundled.exists():
        print(f"check_pyds_import: REFUSED — this row's wheel ships no dsc "
              f"(release_dsc.ROWS_WITHOUT_DSC), and it carries {bundled}")
        return 1
    try:
        dsc_bytes = recorded.read_bytes()
        eng = pyds.Engine()
        eng.load_dsc(dsc_bytes)
        seen: list[str] = []
        eng.on_log = lambda ev: seen.append(ev.message)
        eng.assert_("Trig", v=1)
        eng.pump()
    except Exception as e:                                     # noqa: BLE001
        print(f"check_pyds_import: REFUSED — the artefact recorded on the "
              f"coordinator ({recorded.name}) did not load and run: "
              f"{type(e).__name__}: {e}")
        return 1
    if seen != ["ok"]:
        print(f"check_pyds_import: REFUSED — the recorded artefact loaded, and "
              f"its rule logged {seen}, not ['ok']")
        return 1
    print(f"check_pyds_import: no dsc in the wheel, as its row ships none; "
          f"the recorded artefact loads and its rule fires")
    return 0


def _check_bundled_compiler(pyds) -> int:
    """The wheel's own `dsc` compiles a rule this wheel's libds then loads.

    A pyds wheel installed with no `dsc` on PATH and no `DS_MERCURY_DSC`
    compiles with
    `pyds.compile()`. So both are REMOVED here, not assumed absent — a
    `dsc` left on the runner's PATH would otherwise answer for a wheel that
    carries none, which is exactly the false green this gate exists against.

    And the two halves are held to one version: libds loads an artefact only if
    its compiler shares the `<major>.<minor>.` ([LDET.1.10]), and the wheel
    stamps both from one value, so they must be equal.
    """
    import os                                                  # noqa: PLC0415
    import shutil                                              # noqa: PLC0415
    import subprocess                                          # noqa: PLC0415

    bundled = pyds._BUNDLED_DSC
    if not bundled.is_file():
        print(f"check_pyds_import: REFUSED — the wheel carries no compiler at "
              f"{bundled}")
        return 1
    if not os.access(bundled, os.X_OK):
        print(f"check_pyds_import: REFUSED — {bundled} is installed without "
              f"its execute bit")
        return 1

    os.environ.pop("DS_MERCURY_DSC", None)
    os.environ["PATH"] = os.pathsep.join(
        d for d in os.environ.get("PATH", "").split(os.pathsep)
        if d and not (Path(d) / "dsc").exists())
    if shutil.which("dsc") is not None:
        print("check_pyds_import: REFUSED — a dsc is still on PATH after "
              "removing every directory that holds one")
        return 1
    if pyds._dsc() != str(bundled):
        print(f"check_pyds_import: REFUSED — pyds.compile() would run "
              f"{pyds._dsc()!r}, not the bundled {bundled}")
        return 1

    got = subprocess.run([str(bundled), "--version"], capture_output=True,
                         text=True, check=False).stdout.strip()
    want = f"dsc {pyds._libds_version()}"
    if got != want:
        print(f"check_pyds_import: REFUSED — the bundled compiler says "
              f"{got!r}; this wheel's libds is {want!r}")
        return 1

    try:
        dsc_bytes = pyds.compile(CHECK_SOURCE)
        pyds.Engine().load_dsc(dsc_bytes)
    except Exception as e:                                     # noqa: BLE001
        print(f"check_pyds_import: REFUSED — the bundled compiler's output "
              f"did not compile and load: {type(e).__name__}: {e}")
        return 1
    print(f"check_pyds_import: {got} compiles, and this libds loads it")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
