# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""The public tree: a copy of the tree on disk, minus what PUBLICATION.toml
leaves out, and the scan that refuses it.

Nothing here runs git. `release_coord.py` calls `snapshot` once
`_check_tree_untouched` has held every file to the commit, before any step can
write beside them, refuses the copy if `problems` names anything, and
`src_bundle.py` packs what it copied. The graph never reads PUBLICATION.toml,
which the public tree does not carry: a release rebuilt from the public tree
copies that tree whole.

`offenders` is the same scan over a list of tracked files, so a check can run
it on a change before a release packs it.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402
import publication  # noqa: E402

SNAPSHOT = Path(".build") / "public-tree"
TREE_ENV = "DS_PUBLIC_TREE"


def snapshot(root: Path, dest: Path, skip: Callable[[str], bool],
             lists: publication.Lists | None = None) -> int:
    """Copy every public file under `root` to `dest`, replacing it, and return
    how many. `skip` says which repository-relative paths are not the commit's.
    A symlink stays a symlink, and a file keeps its mode."""
    lists = lists or publication.load()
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
            if skip(rel) or not publication.is_public(rel, lists):
                continue
            out = dest / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(top) / name, out, follow_symlinks=False)
            count += 1
    return count


def not_public(tree: Path, lists: publication.Lists | None = None) -> list[str]:
    """Every path under `tree` that PUBLICATION.toml leaves out. The snapshot
    leaves them out; this is what holds a tree to that, whatever made it."""
    lists = lists or publication.load()
    out = []
    for top, dirs, names in os.walk(tree):
        links = [d for d in dirs if (Path(top) / d).is_symlink()]
        dirs[:] = sorted(d for d in dirs if d not in links)
        for name in sorted(names + links):
            rel = (Path(top) / name).relative_to(tree).as_posix()
            if not publication.is_public(rel, lists):
                out.append(rel)
    return out


def problems(tree: Path, lists: publication.Lists | None = None) -> list[str]:
    """What stops `tree` being the public tree, one line each: a path the
    list leaves out, then a match of a `refuse` pattern. Empty when it is."""
    lists = lists or publication.load()
    out = [f"{p}: PUBLICATION.toml leaves it out" for p in not_public(tree, lists)]
    out += [f"{path}:{line}: {label}: {text}"
            for label, path, line, text in refused(tree, lists.refuse)]
    return out


def refused(tree: Path, patterns: tuple[tuple[str, str], ...]) -> list[tuple[str, str, int, str]]:
    """Every match of `patterns` in the files under `tree`, as (label, path,
    line, text). Binary files are scanned too: a host name in a binary is a host
    name. A symlink is its target's text, and is scanned as that."""
    compiled = _compiled(patterns)
    hits = []
    for top, dirs, names in os.walk(tree):
        links = [d for d in dirs if (Path(top) / d).is_symlink()]
        dirs[:] = sorted(d for d in dirs if d not in links)
        for name in sorted(names + links):
            path = Path(top) / name
            rel = path.relative_to(tree).as_posix()
            for label, line, text in _matches(path, compiled):
                hits.append((label, rel, line, text))
    return hits


def _compiled(patterns: tuple[tuple[str, str], ...]) -> list[tuple[str, re.Pattern[bytes]]]:
    return [(label, re.compile(rx.encode())) for label, rx in patterns]


def _matches(path: Path, compiled: list[tuple[str, re.Pattern[bytes]]]
             ) -> Iterator[tuple[str, int, str]]:
    """(label, line, text) for each match in one file. Binary files are scanned
    too: a host name in a binary is a host name. A symlink is its target's
    text."""
    data = os.readlink(path).encode() if path.is_symlink() else path.read_bytes()
    for label, rx in compiled:
        for m in rx.finditer(data):
            yield (label, data.count(b"\n", 0, m.start()) + 1,
                   m.group(0)[:80].decode("utf-8", errors="replace"))
