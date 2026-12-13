# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""`_pyds.lawful_default`, the door to libds's step check (rete/lawful.h).

A driver that makes its engines through pyds reaches the check by it. It
exists exactly in a build with DS_DEBUG (meson.options' `debug_checks`),
which `_pyds._DEBUG_CHECKS` reports. The gates build with it
(scripts/private/gate/setup_env.py) and no release row does, which
scripts/private/tests/release/test_debug_checks.py holds.
"""

from __future__ import annotations

import pytest

import pyds
from pyds import _pyds

_SRC = """
schema A scope logical:
    v: Int key

schema B scope logical:
    v: Int key

rule r1:
    A a
->
    emit B logical v: a.v

rule r2:
    B b
->
    log info "b {b.v}"
"""


def test_the_door_exists_exactly_in_a_debug_checks_build() -> None:
    assert isinstance(_pyds._DEBUG_CHECKS, bool)
    assert hasattr(_pyds, "lawful_default") is _pyds._DEBUG_CHECKS


def test_the_default_reaches_the_engines_made_under_it() -> None:
    if not _pyds._DEBUG_CHECKS:
        with pytest.raises(AttributeError):
            _pyds.lawful_default  # noqa: B018
        return

    heard: list[tuple[str, str]] = []
    before = pyds.from_source(_SRC)
    _pyds.lawful_default(lambda kind, text: heard.append((kind, text)))
    try:
        under = pyds.from_source(_SRC)
    finally:
        _pyds.lawful_default(None)
    after = pyds.from_source(_SRC)

    for eng in (before, under, after):
        eng.assert_("A", v=1)
        eng.pump()
    before.close()
    after.close()
    assert heard == [], "an engine made before or after the default has no check"

    # The default is off by now: the engine made under it keeps its check, and
    # its records reach no callable.
    under.close()
    assert heard == []


def test_an_engine_made_under_the_default_hands_its_census_to_the_callable() -> None:
    if not _pyds._DEBUG_CHECKS:
        return
    heard: list[tuple[str, str]] = []
    _pyds.lawful_default(lambda kind, text: heard.append((kind, text)))
    try:
        eng = pyds.from_source(_SRC)
        eng.assert_("A", v=1)
        eng.pump()
        eng.close()
    finally:
        _pyds.lawful_default(None)
    kinds = [k for k, _ in heard]
    assert kinds == ["census"], heard
    text = heard[0][1]
    assert "lawful: program judged: rules 2, strata 2\n" in text, text
    assert "lawful: failures: 0\n" in text, text


def test_the_door_refuses_what_is_not_callable() -> None:
    if not _pyds._DEBUG_CHECKS:
        return
    with pytest.raises(TypeError):
        _pyds.lawful_default(3)  # type: ignore[arg-type]
