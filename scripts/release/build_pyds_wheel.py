#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""build_pyds_wheel.py — the pyds wheel, from a libds.a that already exists.

    python3 scripts/release/build_pyds_wheel.py [REPO_ROOT]

The arm64 row's script; `build_pyds_wheel_native.py` is the other rows'. Both
link their row's archive, which release.build builds from libds.build and the
step names in DS_LIBDS_ARCHIVE (`buildlib.take_row_archive`). The
version arrives as DS_BUILD_VERSION, set by the step, which meson.build takes
at configure time.

## Why this is a script and not a `pip wheel` argv

`pyds-wheel` WAS a bare `pip wheel --no-build-isolation --no-deps ...` in the
buildfile, which is the right shape for a step that needs no environment. This one
does: when DS_VENDORED is set the wheel has to see the vendored prefixes on
PKG_CONFIG_PATH and meson has to be told `-Dvendored=true`, and the vendored
prefix path is CONTENT-ADDRESSED — it contains a store key computed from the
sources, the toolchain and every dependency's key — so it cannot be written down
as a literal `Env` fact in a buildfile. Something has to compute it at step time.

`scripts/release/buildlib.py:pip_wheel_pyds()` is where that computation lives, so that this
row and the other wheel rows get the identical treatment. A row wired
otherwise would look the same from outside: it produces a wheel and exits 0,
and only `readelf -d` on `_pyds.so` shows which RE2 went in.
"""
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402
import buildlib  # noqa: E402


def main(argv: list[str]) -> int:
    os.chdir(Path(argv[1]) if len(argv) > 1 else REPO)
    buildlib.take_row_archive()
    # The glue takes the row's exploit mitigations, the ones its archive was
    # built with (release.build's table).
    harden, harden_cfi = buildlib.row_hardening()
    # And its shipped `_pyds` is held to its own row's table.
    buildlib.pip_wheel_pyds(harden=harden, harden_cfi=harden_cfi,
                            row=buildlib.wheel_row())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
