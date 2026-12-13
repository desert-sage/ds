# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""The release's tree, copied for the source bundle.

A release is cut from the public repository, whose tree is the public tree.
Nothing here runs git. `release_coord.py` calls `snapshot` once
`_check_tree_untouched` has held every file to the commit, before any step can
write beside them, and `src_bundle.py` packs what it copied.
"""
from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from pathlib import Path

SNAPSHOT = Path(".build") / "public-tree"
TREE_ENV = "DS_PUBLIC_TREE"


def snapshot(root: Path, dest: Path, skip: Callable[[str], bool]) -> int:
    """Copy every file under `root` to `dest`, replacing it, and return how
    many. `skip` says which repository-relative paths are not the commit's.
    A symlink stays a symlink, and a file keeps its mode."""
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    count = 0
    for top, dirs, names in os.walk(root):
        rel_top = Path(top).relative_to(root).as_posix()
        rel_top = "" if rel_top == "." else rel_top + "/"
        links = [d for d in dirs if (Path(top) / d).is_symlink()]
        dirs[:] = sorted(d for d in dirs
                         if d not in links and d != ".git"
                         and not skip(f"{rel_top}{d}/"))
        for name in sorted(names + links):
            rel = rel_top + name
            if skip(rel):
                continue
            out = dest / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(top) / name, out, follow_symlinks=False)
            count += 1
    return count
