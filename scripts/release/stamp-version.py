#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""stamp-version.py VERSION FILE... — stamp a release version into each FILE.

A DS build-driver helper (run as a build-unit Step by release.build's wheels section), not a build-unit
primitive: Python-package version stamping is DS's packaging concern, so it lives
here with the release build-driver (the release-assets.Dockerfile sed it mirrors).

In every named pyproject.toml, rewrite the `version = ...` line to VERSION. The
caller names the files to stamp, so the tool carries no package layout.
Idempotent; a file with no such line is left unchanged. pyds is not stamped: it
takes its version at build time (scripts/python/version.py).
"""
import re
import sys

PATTERNS = [
    (re.compile(r"^version = .*$", re.M), 'version = "{v}"'),
]


def main(argv):
    if len(argv) < 2:
        sys.exit("usage: stamp-version.py VERSION FILE...")
    ver, files = argv[0], argv[1:]
    for path in files:
        with open(path) as f:
            text = f.read()
        for rx, repl in PATTERNS:
            text = rx.sub(lambda _m: repl.format(v=ver), text)   # lambda: value is literal
        with open(path, "w") as f:
            f.write(text)


if __name__ == "__main__":
    main(sys.argv[1:])
