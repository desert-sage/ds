# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""`Engine.slot_to_stored` and `Engine.slot_from_stored` (NFCT.1.4.6).

A slot whose declared type names a unit converts a host's number: to the
number the slot stores, as `x::<unit>` computes it, and back, as a kwarg of
that unit receives it. pyds finds the schema and the slot by name, hands the
number to libds by its Python kind, and returns libds's answer or raises its
status. Each case here drives one arm of that: a name the engine does not
have, each kind of number, each libds refusal, and a closed engine.
"""

import math

import pytest

import pyds

_PROGRAM = """
use default

unit celsius: temperature = x + 273.15

unit dimension area storage Float base plot
unit plot: area
unit sq: area:
    to_base:   x * x + 1.0
    from_base: (x - 1.0) ** 0.5

schema Reading scope logical:
    id: String key
    temp: celsius mutable
    span: millisecond mutable
    raw: Float mutable
    side: sq mutable
"""


@pytest.fixture
def eng() -> pyds.Engine:
    return pyds.from_source(_PROGRAM)


def _refused(call, status: pyds.Status) -> None:
    with pytest.raises(pyds.Error) as refused:
        call()
    assert refused.value.status is status, refused.value


def test_nfct_1_4_6__a_float_unit_converts_both_ways(eng: pyds.Engine) -> None:
    """`celsius` is `x + 273.15` to the slot and `x - 273.15` back."""
    stored = eng.slot_to_stored("Reading", "temp", 27.0)
    assert type(stored) is float and stored == 27.0 + 273.15
    back = eng.slot_from_stored("Reading", "temp", stored)
    assert type(back) is float and back == stored - 273.15


def test_nfct_1_4_6__an_integer_unit_converts_both_ways(eng: pyds.Engine) -> None:
    """A `millisecond` slot stores a Duration's nanoseconds, an int."""
    stored = eng.slot_to_stored("Reading", "span", 2)
    assert type(stored) is int and stored == 2_000_000
    back = eng.slot_from_stored("Reading", "span", 2_000_000)
    assert type(back) is int and back == 2


def test_nfct_1_4_6__a_tier_2_unit_converts_by_its_bodies(eng: pyds.Engine) -> None:
    """`sq`'s `to_base` and `from_base` (LUNI.4.3)."""
    assert eng.slot_to_stored("Reading", "side", 3.0) == 3.0 * 3.0 + 1.0
    assert eng.slot_from_stored("Reading", "side", 10.0) == 3.0


def test_nfct_1_4_6__no_whole_number_of_the_unit_is_not_representable(eng: pyds.Engine) -> None:
    """1500 ns is no whole number of milliseconds."""
    _refused(lambda: eng.slot_from_stored("Reading", "span", 1500), pyds.Status.NOT_REPRESENTABLE)


def test_nfct_1_4_6__past_the_duration_range_is_not_representable(eng: pyds.Engine) -> None:
    _refused(
        lambda: eng.slot_to_stored("Reading", "span", 2**63 - 1), pyds.Status.NOT_REPRESENTABLE
    )


def test_nfct_1_4_6__an_unknown_schema_or_slot_is_refused_by_name(eng: pyds.Engine) -> None:
    _refused(lambda: eng.slot_to_stored("Nope", "temp", 1.0), pyds.Status.SCHEMA_UNKNOWN)
    _refused(lambda: eng.slot_from_stored("Reading", "nope", 1.0), pyds.Status.SLOT_UNKNOWN)


def test_nfct_1_4_6__a_slot_that_names_no_unit_is_inval(eng: pyds.Engine) -> None:
    _refused(lambda: eng.slot_to_stored("Reading", "raw", 1.0), pyds.Status.INVAL)


def test_nfct_1_4_6__a_number_of_the_wrong_kind_is_a_type_mismatch(eng: pyds.Engine) -> None:
    """An int, a float and a bool, each on a slot stored as another kind.

    pyds hands a bool over as a Bool, for libds to refuse.
    """
    _refused(lambda: eng.slot_to_stored("Reading", "temp", 1), pyds.Status.SLOT_TYPE_MISMATCH)
    _refused(lambda: eng.slot_from_stored("Reading", "span", 1.0), pyds.Status.SLOT_TYPE_MISMATCH)
    _refused(lambda: eng.slot_to_stored("Reading", "span", True), pyds.Status.SLOT_TYPE_MISMATCH)


def test_nfct_1_4_6__a_nan_is_rejected(eng: pyds.Engine) -> None:
    _refused(lambda: eng.slot_to_stored("Reading", "temp", math.nan), pyds.Status.NAN_REJECTED)


def test_a_number_python_cannot_hand_over_never_reaches_libds(eng: pyds.Engine) -> None:
    """Not a number, or an int past int64, is Python's own error, raised before libds."""
    with pytest.raises(TypeError, match="an int or a float"):
        eng.slot_to_stored("Reading", "span", "2")  # type: ignore[arg-type]
    with pytest.raises(OverflowError):
        eng.slot_to_stored("Reading", "span", 2**63)


def test_a_closed_engine_refuses_a_conversion(eng: pyds.Engine) -> None:
    eng.close()
    with pytest.raises(ValueError, match="closed Engine"):
        eng.slot_to_stored("Reading", "temp", 1.0)
