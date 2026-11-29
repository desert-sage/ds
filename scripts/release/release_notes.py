#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Write builds/RELEASE_NOTES_<version>.md, the notes of one release.

    python3 scripts/release/release_notes.py <version> [--root DIR]

RELEASE_NOTES.md, at the repository root, is the one record of what each
release changes: a `## <version>` section per release, newest first. This
writes the section of <version>, its heading included, under the file's
licence lines, as a release asset, so the notes ship beside what they describe
and are a row of SHA256SUMS like every other asset.

REFUSED, and nothing written, when a `## ` heading is not a release version,
when the sections are not newest first or a version has two, when the file has
no section for <version>, or when that section holds nothing but its heading.
A release whose notes are not written does not build.

`DIST_DIR` names another output directory, as for the other packers; `--root`
another tree, for the tests.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
NOTES = "RELEASE_NOTES.md"

_HEADING = re.compile(r"^## (.*)$", re.M)
_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")
_LICENCE = re.compile(r"^<!-- SPDX-[^\n]*-->\n", re.M)


class Refused(Exception):
    """The notes cannot ship: what is wrong, for the release manager."""


def sections(text: str) -> list[tuple[str, str]]:
    """Each `## ` section, in file order: its heading's text, and the section
    from its heading up to the next `## ` heading or the end."""
    marks = list(_HEADING.finditer(text))
    out = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out.append((m.group(1).strip(), text[m.start():end].rstrip("\n") + "\n"))
    return out


def _order(found: list[tuple[str, str]]) -> None:
    seen: list[tuple[int, int, int]] = []
    for title, _ in found:
        m = _VERSION.fullmatch(title)
        if not m:
            raise Refused(f"{NOTES}: `## {title}` is not a release version; each "
                          f"`## ` heading names one release, X.Y.Z")
        v = (int(m[1]), int(m[2]), int(m[3]))
        if v in seen:
            raise Refused(f"{NOTES}: {title} has two sections")
        if seen and v > seen[-1]:
            raise Refused(f"{NOTES}: {title} comes after "
                          f"{'.'.join(map(str, seen[-1]))}; the newest release is first")
        seen.append(v)


def section(text: str, version: str) -> str:
    """The section of `version`, heading included, once the whole file is
    held to one version per heading, newest first."""
    found = sections(text)
    _order(found)
    body = next((s for title, s in found if title == version), None)
    if body is None:
        raise Refused(f"{NOTES} has no `## {version}` section. A release ships "
                      f"its notes: write them before the cut")
    if not body.split("\n", 1)[1].strip():
        raise Refused(f"{NOTES}: `## {version}` holds nothing but its heading")
    return body


def asset(text: str, version: str) -> str:
    """The asset's text: the file's licence lines, then the section."""
    return "".join(_LICENCE.findall(text)) + section(text, version)


def main(argv: list[str]) -> int:
    args = argv[1:]
    root = REPO
    if "--root" in args:
        i = args.index("--root")
        root = Path(args[i + 1]).resolve()
        args = args[:i] + args[i + 2:]
    if len(args) != 1 or not _VERSION.fullmatch(args[0]):
        sys.exit("usage: release_notes.py <X.Y.Z> [--root DIR]")
    version = args[0]
    try:
        text = asset((root / NOTES).read_text(encoding="utf-8"), version)
    except Refused as e:
        sys.exit(f"release_notes: REFUSED: {e}")
    dist = Path(os.environ.get("DIST_DIR") or (root / "builds"))
    dist.mkdir(parents=True, exist_ok=True)
    out = dist / f"RELEASE_NOTES_{version}.md"
    out.write_text(text, encoding="utf-8")
    print(f"release_notes: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
