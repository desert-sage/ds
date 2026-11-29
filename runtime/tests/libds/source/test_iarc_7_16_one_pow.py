# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""libds evaluates every `pow` through `ds_pow` ([IARC.7.16]).

CORE-MATH's `pow`, compiled into libds as `ds_cm_pow`, is handed no exponent
its analysis leaves out only because one function, `ds_pow`
(core_math_pow.c), settles |y| >= 2^1014 before calling it. A second caller in
libds would bypass that, and no value test would notice: CORE-MATH gives the
same values whenever its rounding test passes.

So libds's sources are read here, and `ds_cm_pow` may appear in exactly two
places: its declaration in core_math.h, and the one call in core_math_pow.c.
Any other file that names it fails, by name. The Mercury runtime and the
compiler call `pow` through the same `ds_pow`.

The negative fixtures, fed to the same predicate on every run: libds's tree
with a caller planted in a new file, and with a second call planted beside the
legitimate one. Each must be refused.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
TREE = "runtime/src/libds"
SUFFIXES = (".c", ".h", ".cc")

DECL_FILE = f"{TREE}/core_math.h"
CALL_FILE = f"{TREE}/core_math_pow.c"

NAME = re.compile(r"\bds_cm_pow\b")
DECL = re.compile(r"^double ds_cm_pow\(double x, double y\);", re.M)
CALL = re.compile(r"\breturn ds_cm_pow\(x, y\);")


def _sources() -> dict[str, str]:
    """Every C source and header of libds, repo-relative path to text."""
    base = REPO / TREE
    assert base.is_dir(), f"{TREE} is gone: this scan is now reading nothing"
    return {str(p.relative_to(REPO)): p.read_text(errors="replace")
            for p in sorted(base.rglob("*"))
            if p.is_file() and p.suffix in SUFFIXES}


def violations(sources: dict[str, str]) -> list[str]:
    """What breaks the rule in `sources`; empty when it holds."""
    found: list[str] = []
    for path, text in sources.items():
        n = len(NAME.findall(text))
        if not n:
            continue
        if path == DECL_FILE:
            if n != 1 or not DECL.search(text):
                found.append(f"{path}: names ds_cm_pow {n} time(s); only its declaration may")
        elif path == CALL_FILE:
            if n != 1 or len(CALL.findall(text)) != 1:
                found.append(f"{path}: names ds_cm_pow {n} time(s); only ds_pow's one call may")
        else:
            found.append(f"{path}: names ds_cm_pow; every caller goes through ds_pow ([IARC.7.16])")
    for path in (DECL_FILE, CALL_FILE):
        if path not in sources or not NAME.search(sources[path]):
            found.append(f"{path}: does not name ds_cm_pow, so this scan reads the wrong tree")
    return found


def test_iarc_7_16__only_ds_pow_calls_ds_cm_pow():
    assert violations(_sources()) == []


_PLANTED = "double twice(double b, double e)\n{\n    return ds_cm_pow(b, e) * 2.0;\n}\n"


def test_iarc_7_16__a_planted_caller_is_refused():
    src = _sources()
    src[f"{TREE}/planted_pow.c"] = _PLANTED
    assert violations(src) == [
        f"{TREE}/planted_pow.c: names ds_cm_pow; every caller goes through "
        "ds_pow ([IARC.7.16])"]


def test_iarc_7_16__a_second_call_beside_the_first_is_refused():
    src = _sources()
    src[CALL_FILE] += _PLANTED
    assert violations(src) == [
        f"{CALL_FILE}: names ds_cm_pow 2 time(s); only ds_pow's one call may"]


def test_iarc_7_16__a_tree_without_ds_pow_is_refused():
    """A scan of a tree that lacks the two legitimate sites passes over
    nothing; it says so instead."""
    src = _sources()
    del src[CALL_FILE]
    assert violations(src) == [
        f"{CALL_FILE}: does not name ds_cm_pow, so this scan reads the wrong tree"]
