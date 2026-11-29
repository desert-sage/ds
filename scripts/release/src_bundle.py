#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Build builds/ds-src-<version>.tar.gz, the source bundle: the public tree
`release_coord.py` copied before the graph ran, packed. A release.build step.

    python3 scripts/release/src_bundle.py [version]
Env override: DIST_DIR (default: <repo>/builds).

The tree is named by $DS_PUBLIC_TREE, an absolute path: this step runs in a
build-unit slot, a clone of the ref, and the copy is in the release's workspace.

What may be in that tree is the driver's to hold: it refuses a copy holding a
path PUBLICATION.toml leaves out, or a match of its `refuse` patterns, before
the graph runs (public_tree.problems). This step reads no list, so a release
rebuilt from the public tree, which carries none, packs it the same way.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402
import buildlib  # noqa: E402
import public_tree  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


def main(argv: list[str]) -> int:
    version = argv[1] if len(argv) > 1 else "dev"
    tree = Path(os.environ.get(public_tree.TREE_ENV, ""))
    if not os.environ.get(public_tree.TREE_ENV) or not tree.is_dir():
        print(f"src_bundle: no public tree at ${public_tree.TREE_ENV}={tree}: "
              f"release_coord.py copies it before the graph runs", file=sys.stderr)
        return 1
    dist = Path(os.environ.get("DIST_DIR") or (REPO / "builds"))
    dist.mkdir(parents=True, exist_ok=True)
    out = dist / f"ds-src-{version}.tar.gz"
    buildlib.reproducible_tar(out, tree, f"ds-{version}")
    print(f"src bundle: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
