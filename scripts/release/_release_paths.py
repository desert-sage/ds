# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Puts the directories the release-building scripts import from on sys.path:
scripts/release itself and scripts/vendor.

Every script here imports its siblings by bare name. One run as a script has
its own directory on sys.path already; one imported from elsewhere reaches
this module by having scripts/release on sys.path, and importing it does the
rest. Everything it names is public: building a release needs nothing else.
"""
from __future__ import annotations

import sys
from pathlib import Path

_RELEASE = Path(__file__).resolve().parent

for _directory in (_RELEASE.parent / "vendor", _RELEASE):
    if str(_directory) not in sys.path:
        sys.path.insert(0, str(_directory))
