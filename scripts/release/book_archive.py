# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Read a rendered book's archive, and refuse one that lacks a page it names.

A book's render reaches the docs pack and the link gate as one archive
(scripts/docs/render_book.py): `html/`, the render, and `PAGES`, the pages
its `_toc.yml` names, one path per line relative to `html/`. `unpack` writes
`html/` to a directory and holds it to `PAGES`.

A reader that took a book's `index.html` alone would pass a render whose other
pages are in another tree, as they can be on a host running several steps at
once. So an archive with no `PAGES`, a `PAGES` naming nothing, or a page
`PAGES` names and `html/` does not hold, is refused by name.
"""
from __future__ import annotations

import shutil
import sys
import tarfile
import tempfile
from pathlib import Path


def unpack(archive: str | Path, dest: str | Path) -> int:
    """Write `archive`'s `html/` to `dest`, which must not exist, and return
    how many pages its `PAGES` names. Exits naming the archive if it lacks
    `PAGES`, names no page, or lacks a page `PAGES` names."""
    archive, dest = Path(archive), Path(dest)
    if not archive.is_file():
        sys.exit(f"book_archive: no such archive: {archive}")
    work = Path(tempfile.mkdtemp(dir=dest.parent, prefix=".book-"))
    try:
        with tarfile.open(archive) as tar:
            tar.extractall(work, filter="data")
        listing = work / "PAGES"
        if not listing.is_file():
            sys.exit(f"book_archive: {archive} carries no PAGES, so nothing says "
                     f"which pages the book has")
        pages = [p for p in listing.read_text(encoding="utf-8").splitlines() if p]
        if not pages:
            sys.exit(f"book_archive: {archive}'s PAGES names no page")
        html = work / "html"
        lost = [p for p in pages if not (html / p).is_file()]
        if lost:
            sys.exit(f"book_archive: {archive} lacks {len(lost)} of the {len(pages)} "
                     f"pages its PAGES names: " + ", ".join(lost))
        html.rename(dest)
        return len(pages)
    finally:
        shutil.rmtree(work, ignore_errors=True)
