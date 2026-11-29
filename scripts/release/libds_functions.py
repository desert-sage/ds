# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""The functions libds.h declares, and a binding's coverage table checked
against them.

Every binding keeps a `coverage.tsv`: one row per function the header
declares, naming where that function lives in the binding or why it has no
home. A binding lane fails on a function with no row, or on a row for a
function the header does not declare, so a header change cannot leave a
binding silently behind. One implementation here serves every lane that
keeps such a table.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HEADER_DIR = ROOT / "runtime" / "include"


def declared(work: Path, lane: str) -> list[str]:
    """The functions libds.h declares, in header order, from `gcc -aux-info`:
    every prototype the translation unit saw, each tagged with its file and
    line, so the header's own are exactly the ones tagged libds.h. A pattern
    over the header's text would miss a declaration split across lines."""
    work.mkdir(parents=True, exist_ok=True)
    src = work / "coverage.c"
    aux = work / "coverage.aux"
    src.write_text('#include "libds.h"\n', encoding="utf-8")
    argv = ["gcc", "-fsyntax-only", f"-I{HEADER_DIR}", "-aux-info", str(aux), str(src)]
    print("+ " + " ".join(argv), flush=True)
    subprocess.run(argv, check=True)
    names = []
    for line in aux.read_text(encoding="utf-8").splitlines():
        if "/libds.h:" not in line.split("*/", 1)[0]:
            continue
        m = re.search(r"\b(ds_\w+)\s*\(", line.split("*/", 1)[1])
        if m is None:
            raise SystemExit(f"{lane}: cannot read a function name from -aux-info line: {line}")
        names.append(m.group(1))
    if not names:
        raise SystemExit(f"{lane}: gcc -aux-info listed no libds.h function — the probe is broken")
    return names


def rows(path: Path, columns: list[str], lane: str) -> dict[str, list[str]]:
    """A coverage table's rows, keyed by C function. `columns` is the header
    row the table must open with; its first column is the C function. Comment
    lines start with `#`. Every row has every column, none empty."""
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines()
             if ln and not ln.startswith("#")]
    rel = path.relative_to(ROOT)
    if not lines or lines[0].split("\t") != columns:
        raise SystemExit(f"{lane}: {rel} has no `{' '.join(columns)}` header row")
    out: dict[str, list[str]] = {}
    for n, ln in enumerate(lines[1:], start=2):
        cols = ln.split("\t")
        if len(cols) != len(columns) or not all(cols):
            raise SystemExit(f"{lane}: {rel} row {n} is not {len(columns)} non-empty columns: {ln!r}")
        if cols[0] in out:
            raise SystemExit(f"{lane}: {rel} lists {cols[0]} twice")
        out[cols[0]] = cols[1:]
    return out


def check(declared_fns: list[str], table: dict[str, list[str]], lane: str) -> None:
    """Every declared function has a row; every row names a declared function."""
    missing = [f for f in declared_fns if f not in table]
    stale = sorted(set(table) - set(declared_fns))
    for f in missing:
        print(f"  NO ROW     {f} — libds.h declares it and coverage.tsv does not say where it goes")
    for f in stale:
        print(f"  NO SUCH FN {f} — coverage.tsv lists it and libds.h does not declare it")
    if missing or stale:
        raise SystemExit(f"{lane}: coverage.tsv is out of step with libds.h "
                         f"({len(missing)} missing, {len(stale)} stale)")
