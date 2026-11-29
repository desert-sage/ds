#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Give the folded RE2 and Abseil DS-private symbol names.

`build_libds_tarball._fold_in_vendored` copies RE2's and Abseil's objects into
the shipped `libds.a` under their own names. An integrator who links any RE2,
or the same Abseil release, beside it then has two definitions of one name,
and a static link takes whichever archive it reaches first: their program's
calls into RE2 can land in DS's copy, or DS's in theirs, with no diagnostic
for a weak pair. RE2's names carry no version at all; Abseil's carry its
release (`lts_20250127`), which separates two releases and not two copies of
one. This is not a printf question: [IARC.1.16] leaves the folded objects as
upstream built them.

## What is renamed

Every symbol the archive DEFINES whose name is RE2's or Abseil's: an Itanium
name with a `re2` or `absl` namespace component anywhere in it — so the
libraries' own code, and the `std::` templates instantiated over their types,
which DS's own `ds_re2.o` defines weakly too — and Abseil's C-linkage
`Absl*` / `absl_*` names. Each becomes `PREFIX` + the old name, in EVERY
member, so DS's references move with the definitions and libds keeps calling
its own copy.

Not renamed: `std::` code over other types (one definition per program, from
the C++ runtime both sides link), libc, and DS's own `ds_*` names, the
`ds_re2_*` seam included.

## How

`nm` lists the defined names, and `objcopy --redefine-syms` rewrites each
member, deterministically (`-D`), and the index is rebuilt. Both come from the
row's toolchain (`NM`, `OBJCOPY`), as `AR` and `STRIP` do.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

PREFIX = "ds_vendored_"

# A namespace component of an Itanium name: its length, then exactly that many
# characters. The length is what keeps `13re2_whatever` -- a 13-character
# component that only begins with re2 -- from reading as the namespace `re2`,
# so the one thing to rule out is a longer length ending in the digit.
_NAMESPACED = re.compile(r"(?<![0-9])(?:3re2|4absl)")
_C_LINKAGE = re.compile(r"^_?(?:Absl|absl_)")

# The `nm -P` symbol types that are a DEFINITION with external linkage.
_DEFINED = set("TDBRVWGSuiC")


def is_vendored(name: str) -> bool:
    return _NAMESPACED.search(name) is not None or _C_LINKAGE.match(name) is not None


def defined_names(nm_output: str) -> set[str]:
    """Externally visible names defined anywhere in `nm -A -P` output."""
    out = set()
    for line in nm_output.splitlines():
        head, sep, rest = line.partition(": ")
        parts = (rest if sep else line).split()
        if len(parts) >= 2 and parts[1] in _DEFINED:
            out.add(parts[0])
    return out


def rename_map(nm_output: str) -> dict[str, str]:
    return {n: PREFIX + n for n in sorted(defined_names(nm_output))
            if is_vendored(n) and not n.startswith(PREFIX)}


def privatise(archive: Path, nm: str, objcopy: str) -> int:
    """Rename `archive`'s RE2 and Abseil definitions in place; return how many."""
    listing = subprocess.run([nm, "-A", "-P", str(archive)], capture_output=True,
                             text=True, check=True).stdout
    names = rename_map(listing)
    if not names:
        print(f"error: {archive} defines no RE2 or Abseil symbol to make private, "
              f"after a fold that put them there -- the fold, or this check's "
              f"reading of `{nm}`, is broken", file=sys.stderr)
        raise SystemExit(1)
    table = archive.with_name(archive.name + ".private-syms")
    table.write_text("".join(f"{old} {new}\n" for old, new in names.items()))
    try:
        subprocess.run([objcopy, "-D", f"--redefine-syms={table}", str(archive)],
                       check=True)
    finally:
        table.unlink()
    still = rename_map(subprocess.run([nm, "-A", "-P", str(archive)],
                                      capture_output=True, text=True,
                                      check=True).stdout)
    if still:
        print(f"error: {len(still)} RE2/Abseil name(s) survived the rename, e.g. "
              f"{sorted(still)[:3]}", file=sys.stderr)
        raise SystemExit(1)
    return len(names)
