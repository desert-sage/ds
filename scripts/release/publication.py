# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Which paths the public tree carries: PUBLICATION.toml, read.

A path is public unless an `exclude` entry names it or a directory holding it,
and a `keep` entry puts a file back from inside an excluded directory. The
release driver reads it to copy the public tree (public_tree.py); no step of
the release graph reads it.
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILE = ROOT / "PUBLICATION.toml"


@dataclass(frozen=True)
class Lists:
    exclude: tuple[str, ...]
    keep: tuple[str, ...]
    refuse: tuple[tuple[str, str], ...] = ()


def load(text: str | None = None, root: Path = ROOT) -> Lists:
    """The lists in `text`, or in `root`'s PUBLICATION.toml.

    A PUBLIC TREE CARRIES NO LIST: the file is private, and the public tree
    is what it left. There every path is public and nothing is refused, so a
    release rebuilt from the public tree packs that tree as it stands. A tree
    with a `scripts/private/` and no list is the private tree with its list
    lost, and is refused rather than read as public."""
    if text is None:
        file = root / "PUBLICATION.toml"
        if not file.is_file():
            if (root / "scripts" / "private").is_dir():
                raise SystemExit(f"publication: {root} has scripts/private/ and no "
                                 f"PUBLICATION.toml: the private tree's list is "
                                 f"missing, and every path would be published")
            return Lists((), ())
        text = file.read_text(encoding="utf-8")
    data = tomllib.loads(text)
    return Lists(tuple(data["exclude"]), tuple(data["keep"]),
                 tuple(data.get("refuse", {}).items()))


def covers(parent: str, child: str) -> bool:
    """`parent` names `child` or a directory holding it."""
    return child == parent or child.startswith(parent.rstrip("/") + "/")


def is_public(path: str, lists: Lists | None = None) -> bool:
    lists = lists or load()
    if any(covers(k, path) for k in lists.keep):
        return True
    return not any(covers(e, path) for e in lists.exclude)


