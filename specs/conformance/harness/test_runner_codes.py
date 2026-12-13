# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""The status matcher and the artefact edits in `runner.py`, pinned in both
directions.

A `ds_status_t` is a number ([LERR.8.1]), read from the exception's `status`,
never from its text.
"""
from __future__ import annotations

from pathlib import Path

import pytest

import pyds
import runner
from dsc_seal import (_field, _fields, add_compiled_code, add_slot_schema_ref,
                      atom_body_offset, capabilities_edited, seal,
                      sha256_offset)
from pyds import _pyds
from pyds.errors import _error_for
from runner import (LAWFUL_ENV, LawfulRecords, _late_start, _lawful_records,
                    _raised_status, _replay_cache_cap_misplaced, _tampered,
                    _timetag_offset, _timetag_offset_misplaced)
from stream_edit import (UNALLOCATED_CAPABILITY, UNCARRIED_ID, atoms,
                         first_fixed64, frames, mutate, offset_timetags,
                         string_span, varint_field_offset)


class TestRaisedStatus:

    def test_the_status_is_found(self) -> None:
        assert _raised_status(_error_for(-216, "NaN Float rejected"), "-216")

    def test_a_different_status_is_not_found(self) -> None:
        assert not _raised_status(_error_for(-216, "NaN Float rejected"), "-206")

    def test_a_strict_prefix_does_not_satisfy_the_longer_status(self) -> None:
        assert not _raised_status(_error_for(-216, "NaN Float rejected"), "-21")

    def test_a_number_in_the_text_is_not_the_status(self) -> None:
        # Neither a bracketed number nor a loose one in the message is the
        # status; only the attribute is.
        assert not _raised_status(_error_for(-206, "slot 216 is out of range"), "216")
        assert not _raised_status(RuntimeError("[-216] looks like a status"), "-216")

    def test_a_status_outside_the_dictionary_is_matched_by_number(self) -> None:
        assert _raised_status(_error_for(-10001, "the integrator's own"), "-10001")

    def test_an_exception_with_no_status_matches_nothing(self) -> None:
        assert not _raised_status(TypeError("slot `k`: expected int"), "-104")
        assert not _raised_status(_error_for(-1, "x").__class__(None, "x"), "-1")

    def test_a_named_code_is_not_a_status(self) -> None:
        assert not _raised_status(
            _error_for(-100, "DS_VALIDATE_NAME_COLLISION"),
            "DS_VALIDATE_NAME_COLLISION")


class TestLawfulOptIn:
    """The step check's opt-in (`LAWFUL_ENV`): where each record goes, and
    that an engine made under it hands its census over beside the fixture."""

    def test_a_record_goes_beside_its_fixture(self, tmp_path: Path) -> None:
        sink = LawfulRecords(tmp_path)
        fixture = runner._CONFORMANCE_ROOT / "runtime" / "some_fixture.json"
        assert sink.path_for(fixture) == tmp_path / "runtime" / "some_fixture.json.lawful"
        assert sink.path_for(None) == tmp_path / "(no fixture).lawful"
        sink.fixture = fixture
        sink("census", "lawful: one\n")
        sink("failure", "lawful: two\n")
        sink.fixture = None
        sink("census", "lawful: three\n")
        assert sink.path_for(fixture).read_text(encoding="utf-8") == (
            "=== census\nlawful: one\n=== failure\nlawful: two\n")
        assert sink.path_for(None).read_text(encoding="utf-8") == (
            "=== census\nlawful: three\n")

    def test_unset_it_is_off(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv(LAWFUL_ENV, raising=False)
        assert _lawful_records() is None

    def test_set_it_reaches_the_engines_a_run_makes(
            self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(LAWFUL_ENV, str(tmp_path))
        monkeypatch.setattr(runner, "_lawful", None)
        if not _pyds._DEBUG_CHECKS:
            # A pyds with no door refuses the opt-in rather than run unchecked.
            with pytest.raises(RuntimeError, match="no lawful_default"):
                _lawful_records()
            return
        try:
            sink = _lawful_records()
            assert sink is not None
            fixture = runner._CONFORMANCE_ROOT / "runtime" / "a_fixture.json"
            sink.fixture = fixture
            eng = pyds.from_source(runner.as_program(
                "schema A scope logical:\n    v: Int key\n\n"
                "rule r:\n    A a\n->\n    log info \"a {a.v}\"\n"))
            eng.assert_("A", v=1)
            eng.pump()
            eng.close()
            sink.fixture = None
            text = sink.path_for(fixture).read_text(encoding="utf-8")
            assert text.startswith("=== census\nlawful: program judged: rules 1"), text
        finally:
            _pyds.lawful_default(None)


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _atom(field: int, body: bytes) -> bytes:
    inner = _varint((field << 3) | 2) + _varint(len(body)) + body
    return b"\x0a" + _varint(len(inner)) + inner


# A sealed artefact of two atoms: a DscHeader (263) whose only field is the
# 32-byte `dsc_sha256` (field 7), then a Slot (257) whose body is one field.
_SLOT_BODY = b"\x0a\x01T"
_ART = seal(_atom(263, b"\x3a\x20" + bytes(32)) + _atom(257, _SLOT_BODY))


def _diff(a: bytes, b: bytes) -> list[int]:
    return [i for i, (x, y) in enumerate(zip(a, b)) if x != y]


# @spec [RCTS.1.2.21]
class TestTampered:
    """`runtime_error`'s `tamper` ([RCTS.1.2.21]; [RDSC.3.6], [RDSC.9.5],
    [RDSC.9.7])."""

    def test_the_fixture_is_sealed(self) -> None:
        assert sha256_offset(_ART) is not None and seal(_ART) == _ART

    def test_a_string_flips_one_byte_and_does_not_reseal(self) -> None:
        out = _tampered(_ART, "last_byte")
        assert _diff(_ART, out) == [len(_ART) - 1]
        assert seal(out) != out

    def test_truncate_tail_cuts_the_tail_and_reseals(self) -> None:
        # Fails on: a truncation left unsealed, which every runtime refuses
        # for the hash before it reaches the cut atom.
        out = _tampered(_ART, {"truncate_tail": 1})
        assert len(out) == len(_ART) - 1 and out == seal(_ART[:-1])
        assert out != _ART[:-1]                     # the hash was rewritten

    def test_truncate_tail_must_leave_bytes_and_cut_some(self) -> None:
        assert _tampered(_ART, {"truncate_tail": 0}) is None
        assert _tampered(_ART, {"truncate_tail": len(_ART)}) is None

    def test_bad_wire_type_breaks_the_first_tag_of_that_atom_and_reseals(self) -> None:
        # Fails on: an edit outside the body, which breaks the frame rather
        # than the body, or a missing re-seal.
        out = _tampered(_ART, {"bad_wire_type": 257})
        body = len(_ART) - len(_SLOT_BODY)
        hash_at = sha256_offset(_ART)
        changed = [i for i in _diff(_ART, out)
                   if not hash_at <= i < hash_at + 32]
        assert changed == [body]
        assert out[body] & 0x07 == 0x07 and out[body] >> 3 == _SLOT_BODY[0] >> 3
        assert seal(out) == out

    def test_bad_wire_type_on_an_absent_atom_has_no_site(self) -> None:
        assert _tampered(_ART, {"bad_wire_type": 258}) is None

    def test_truncate_to_keeps_the_first_n_bytes(self) -> None:
        # Fails on: the wrong end kept, an empty artefact taken as no site,
        # or a cut that leaves the header whole left unsealed.
        assert _tampered(_ART, {"truncate_to": 0}) == b""
        assert _tampered(_ART, {"truncate_to": 1}) == _ART[:1]
        cut = len(_ART) - 1
        assert _tampered(_ART, {"truncate_to": cut}) == seal(_ART[:cut])

    def test_truncate_to_must_cut_some(self) -> None:
        assert _tampered(_ART, {"truncate_to": len(_ART)}) is None
        assert _tampered(_ART, {"truncate_to": -1}) is None
        assert _tampered(_ART, {"truncate_to": True}) is None

    def test_drop_atom_removes_one_whole_frame(self) -> None:
        # Fails on: the header left in, a frame cut short, or the wrong atom
        # counted from.
        slot = _atom(257, _SLOT_BODY)
        assert _tampered(_ART, {"drop_atom": 0}) == slot
        assert _tampered(_ART, {"drop_atom": 1}) == seal(_ART[:-len(slot)])
        assert _tampered(_ART, {"drop_atom": 2}) is None
        assert _tampered(_ART, {"drop_atom": -1}) is None
        assert _tampered(_ART, {"drop_atom": "0"}) is None

    def test_insert_bytes_puts_octets_before_an_atom_and_reseals(self) -> None:
        # Fails on: the octets put after the atom rather than before it, or
        # a header the walk still reaches left unsealed, which every runtime
        # would refuse for its hash before it met the octets.
        slot = _atom(257, _SLOT_BODY)
        head = _ART[:-len(slot)]
        frame = _atom(2047, b"")
        before = _tampered(_ART, {"insert_bytes": {"at": 0, "hex": frame.hex()}})
        assert before == seal(frame + _ART) and before != frame + _ART
        middle = _tampered(_ART, {"insert_bytes": {"at": 1, "hex": "0a00"}})
        assert middle == seal(head + b"\x0a\x00" + slot)
        after = _tampered(_ART, {"insert_bytes": {"at": "end", "hex": "00ff"}})
        assert after == seal(_ART + b"\x00\xff") and after != _ART + b"\x00\xff"
        # `"end"` is after the last atom whatever their number: the same
        # octets after a longer artefact are still its trailing bytes.
        longer = _ART + _atom(257, _SLOT_BODY)
        assert _tampered(longer, {"insert_bytes": {"at": "end", "hex": "00ff"}}) \
            == seal(longer + b"\x00\xff")

    def test_octets_the_walk_cannot_pass_leave_nothing_to_seal(self) -> None:
        # [RCTS.1.2.21]: the hash is the first DscHeader's that the walk
        # reaches; a frame the walk stops at hides the header behind it.
        assert _tampered(_ART, {"insert_bytes": {"at": 0, "hex": "0b00"}}) \
            == b"\x0b\x00" + _ART

    def test_insert_bytes_without_a_site_or_off_its_shape(self) -> None:
        # The atom count names no site: a fixture says `"end"`, so its octets
        # stay trailing bytes when a compiler writes more atoms ([RCTS.1.2.21]).
        for arg in ({"at": 2, "hex": "00"}, {"at": 3, "hex": "00"},
                    {"at": -1, "hex": "00"}, {"at": "End", "hex": "00"},
                    {"at": "2", "hex": "00"}, {"at": None, "hex": "00"},
                    {"at": 0, "hex": ""}, {"at": 0, "hex": "0"},
                    {"at": 0, "hex": "0A"}, {"at": 0, "hex": "zz"},
                    {"at": True, "hex": "00"}, {"at": 0}, {"hex": "00"},
                    {"at": 0, "hex": "00", "x": 1}):
            assert _tampered(_ART, {"insert_bytes": arg}) is None, arg
        # Frames that do not walk to the end leave "after the last" unsaid.
        assert _tampered(_ART + b"\x00",
                         {"insert_bytes": {"at": "end", "hex": "00"}}) is None

    def test_the_seal_finds_the_header_wherever_the_walk_reaches_it(self) -> None:
        # Fails on: a seal that reads the first atom alone, which leaves a
        # displaced header's hash stale.
        frame = _atom(2047, b"")
        assert sha256_offset(frame + _ART) == sha256_offset(_ART) + len(frame)
        slot = _atom(257, _SLOT_BODY)
        assert sha256_offset(slot) is None
        assert seal(b"") == b"" and seal(slot) == slot

    def test_an_unknown_or_ambiguous_edit_has_no_site(self) -> None:
        assert _tampered(_ART, {"cut": 1}) is None
        assert _tampered(_ART, {"truncate_tail": 1, "bad_wire_type": 257}) is None
        assert _tampered(_ART, {"truncate_tail": True}) is None
        assert _tampered(_ART, "first_byte") is None
        assert _tampered(_ART, {"truncate_tail": "1"}) is None
        assert _tampered(_ART, {"drop_schema_group": 1}) is None


def _str(field: int, text: str) -> bytes:
    raw = text.encode()
    return _varint((field << 3) | 2) + _varint(len(raw)) + raw


def _int(field: int, value: int) -> bytes:
    return _varint(field << 3) + _varint(value)


_HEADER = _atom(263, b"\x3a\x20" + bytes(32))


def _group(name: str) -> bytes:
    """A schema group ([RDSC.8.1]): SchemaLogical (299), a Slot (257),
    SchemaSource (302), SchemaDef (256) naming `name`."""
    return (_atom(299, _str(1, name)) + _atom(257, _SLOT_BODY)
            + _atom(302, _str(1, name)) + _atom(256, _str(1, name)))


# @spec [RCTS.1.2.21]
class TestStructuralTampers:
    """`drop_schema_group` ([RDSC.8.7]) and `drop_terminal_parent`
    ([RDSC.11.1]): each removes whole atoms and re-seals ([RCTS.1.2.21])."""

    def test_drop_schema_group_removes_the_named_group_only(self) -> None:
        # Fails on: a cut that keeps the lifecycle atom, or takes the other
        # group's atoms with it.
        alpha = _atom(268, _str(2, "A"))
        art = seal(_HEADER + _group("A") + _group("B") + alpha)
        out = _tampered(art, {"drop_schema_group": "A"})
        assert out == seal(_HEADER + _group("B") + alpha)

    def test_drop_schema_group_of_an_undeclared_schema_has_no_site(self) -> None:
        art = seal(_HEADER + _group("A"))
        assert _tampered(art, {"drop_schema_group": "Z"}) is None

    def test_drop_terminal_parent_removes_the_beta_the_terminal_names(self) -> None:
        # Fails on: removing the first BetaNode rather than the named one.
        beta1 = _atom(269, _int(1, 1) + _int(2, 1))
        beta2 = _atom(269, _int(1, 2) + _int(2, 1) + _int(3, 1))
        term = _atom(270, _int(1, 3) + _int(2, 2) + _str(3, "r"))
        art = seal(_HEADER + beta1 + beta2 + term)
        out = _tampered(art, {"drop_terminal_parent": "r"})
        assert out == seal(_HEADER + beta1 + term)

    def test_drop_terminal_parent_without_a_site(self) -> None:
        beta = _atom(269, _int(1, 1))
        term = _atom(270, _int(1, 3) + _int(2, 1) + _str(3, "r"))
        orphan = _atom(270, _int(1, 4) + _str(3, "q"))     # no parent field
        art = seal(_HEADER + beta + term + orphan)
        assert _tampered(art, {"drop_terminal_parent": "x"}) is None
        assert _tampered(art, {"drop_terminal_parent": "q"}) is None
        gone = seal(_HEADER + term)                         # names beta 1, absent
        assert _tampered(gone, {"drop_terminal_parent": "r"}) is None


def _broken(field: int, body: bytes) -> bytes:
    """Atom `field` with its body's first byte given wire type 7, as
    `bad_wire_type` leaves it."""
    return _atom(field, bytes([(body[0] & 0xF8) | 0x07]) + body[1:])


# @spec [RCTS.1.2.21]
class TestTamperList:
    """A `tamper` list ([RCTS.1.2.21]): two or more structural edits,
    each made to the artefact the ones before it left, sealed once."""

    _ALPHA = _atom(268, _str(2, "A"))
    _BETA_BODY = _int(1, 1) + _int(2, 1)

    def test_a_list_makes_every_edit_and_seals_once(self) -> None:
        # Fails on: an edit skipped, or the result left unsealed.
        art = seal(_HEADER + _group("A") + _group("B") + self._ALPHA
                   + _atom(269, self._BETA_BODY))
        out = _tampered(art, [{"drop_schema_group": "A"},
                              {"bad_wire_type": 269}])
        assert out == seal(_HEADER + _group("B") + self._ALPHA
                           + _broken(269, self._BETA_BODY))

    def test_each_edit_is_made_to_what_the_ones_before_it_left(self) -> None:
        # Fails on: every member made to the compiled artefact. Dropped
        # first, A's group is gone and the first SchemaDef left is B's;
        # broken first, A's SchemaDef names nothing, so A has no group.
        art = seal(_HEADER + _group("A") + _group("B") + self._ALPHA)
        out = _tampered(art, [{"drop_schema_group": "A"},
                              {"bad_wire_type": 256}])
        b_group = _group("B")
        b_def = _atom(256, _str(1, "B"))
        assert b_group.endswith(b_def)
        assert out == seal(_HEADER + b_group[:-len(b_def)]
                           + _broken(256, _str(1, "B")) + self._ALPHA)
        assert _tampered(art, [{"bad_wire_type": 256},
                               {"drop_schema_group": "A"}]) is None

    def test_a_list_that_is_no_member_is_refused(self) -> None:
        # Fails on: a list of one taken for its object, a byte flip or
        # `drop_call_operand` accepted inside a list, or a member with no
        # site passed over.
        art = seal(_HEADER + _group("A") + _group("B") + self._ALPHA
                   + _atom(269, self._BETA_BODY))
        drop, wire = {"drop_schema_group": "A"}, {"bad_wire_type": 269}
        for tamper in ([], [drop], ["last_byte", wire], [drop, "last_byte"],
                       [[drop, wire], wire], [{"drop_call_operand": "r"}, wire],
                       [drop, {"drop_call_operand": "r"}],
                       [{"drop_schema_group": "Z"}, wire],
                       [drop, {"bad_wire_type": 258}],
                       [{"truncate_tail": 1, "bad_wire_type": 269}, drop]):
            assert _tampered(art, tamper) is None, tamper


def _msg(field: int, body: bytes) -> bytes:
    return _varint((field << 3) | 2) + _varint(len(body)) + body


def _call(*args: bytes) -> bytes:
    """An Action (term.proto) of kind ACTION_CALL, absent as proto3 writes a
    zero, whose `expr` (2) is a `call` (Expr 8): CallExpr `args` (2) then
    `op` (3) = 47, FN_LOG."""
    return _msg(2, _msg(8, b"".join(_msg(2, a) for a in args) + _int(3, 47)))


_LIT_INT = _int(1, 1)                       # Expr.lit_int = 1
_LIT_STR = _str(3, "x")                     # Expr.lit_str = "x"
_ASSERT = _int(1, 1) + _str(3, "Out")       # ACTION_ASSERT of `Out`


def _term(rule: str, *actions: bytes) -> bytes:
    return _atom(270, _int(1, 3) + _int(2, 1) + _str(3, rule)
                 + b"".join(_msg(6, a) for a in actions))


# @spec [RCTS.1.2.21]
class TestDropCallOperand:
    """`drop_call_operand` ([RDSC.4a.9.3]): rule R's first call action loses
    its last operand, the frames are rewritten, and the artefact re-sealed."""

    def test_the_first_call_loses_its_last_operand_only(self) -> None:
        # Fails on: the first operand dropped instead of the last, the assert
        # action or the second call edited, a frame length left stale, or a
        # missing re-seal.
        art = seal(_HEADER + _term("r", _ASSERT, _call(_LIT_INT, _LIT_STR),
                                   _call(_LIT_INT, _LIT_STR)))
        out = _tampered(art, {"drop_call_operand": "r"})
        assert out == seal(_HEADER + _term("r", _ASSERT, _call(_LIT_INT),
                                           _call(_LIT_INT, _LIT_STR)))
        assert seal(out) == out

    def test_only_the_named_rule_is_edited(self) -> None:
        other = _term("q", _call(_LIT_INT, _LIT_STR))
        art = seal(_HEADER + other + _term("r", _call(_LIT_INT, _LIT_STR)))
        out = _tampered(art, {"drop_call_operand": "r"})
        assert out == seal(_HEADER + other + _term("r", _call(_LIT_INT)))

    def test_without_a_site(self) -> None:
        # Fails on: a pass that edits nothing and reports success, which a
        # vector would read as the runtime admitting a short call.
        for art in (seal(_HEADER + _term("q", _call(_LIT_INT))),   # no `r`
                    seal(_HEADER + _term("r", _ASSERT)),           # no call
                    seal(_HEADER + _term("r", _call())),           # no operand
                    seal(_HEADER + _term("r", _call(_LIT_INT))
                         + _term("r", _call(_LIT_INT)))):          # two `r`s
            assert _tampered(art, {"drop_call_operand": "r"}) is None

    def test_the_argument_is_a_rule_name(self) -> None:
        art = seal(_HEADER + _term("r", _call(_LIT_INT)))
        assert _tampered(art, {"drop_call_operand": 1}) is None


def _wrap(expr: bytes) -> bytes:
    """`expr` as the operand of a `not`: Expr.unop (7), UnopExpr.operand (2),
    the op UNOP_NOT written absent."""
    return _msg(7, _msg(2, expr))


_CALL_EXPR = _msg(8, _msg(2, _LIT_INT) + _int(3, 47))   # the Expr `_call` holds
_ASSIGN = _int(1, 0) + _msg(2, _LIT_INT)                # SlotAssign 0 := 1
_ASSERT_ASSIGNING = _ASSERT + _msg(4, _ASSIGN) + _msg(4, _ASSIGN)


# @spec [RCTS.1.2.21]
class TestExpressionShapes:
    """[RDSC.11.3]'s four load refusals: each edits one action of rule
    R's terminal, re-frames it and re-seals ([RCTS.1.2.21])."""

    def test_drop_action_expr_empties_the_first_call_only(self) -> None:
        # Fails on: the assert or the second call edited, the `expr` left in
        # place, or a stale frame.
        art = seal(_HEADER + _term("r", _ASSERT, _call(_LIT_INT), _call(_LIT_INT)))
        out = _tampered(art, {"drop_action_expr": "r"})
        assert out == seal(_HEADER + _term("r", _ASSERT, b"", _call(_LIT_INT)))

    def test_clear_action_expr_leaves_an_expr_of_no_kind(self) -> None:
        # Fails on: the `expr` removed rather than emptied, which is the
        # third shape and not this one.
        art = seal(_HEADER + _term("r", _call(_LIT_INT)))
        out = _tampered(art, {"clear_action_expr": "r"})
        assert out == seal(_HEADER + _term("r", _msg(2, b"")))

    def test_drop_assign_expr_empties_the_first_assignment_only(self) -> None:
        # Fails on: the slot index dropped too, or the second assignment
        # edited.
        art = seal(_HEADER + _term("r", _call(_LIT_INT), _ASSERT_ASSIGNING))
        out = _tampered(art, {"drop_assign_expr": "r"})
        want = _ASSERT + _msg(4, _int(1, 0)) + _msg(4, _ASSIGN)
        assert out == seal(_HEADER + _term("r", _call(_LIT_INT), want))

    def test_nest_action_expr_wraps_the_whole_expr_levels_times(self) -> None:
        # Fails on: a level too few or too many, which moves the boundary
        # a vector sits on, or the wrap put inside the call.
        art = seal(_HEADER + _term("r", _call(_LIT_INT)))
        out = _tampered(art, {"nest_action_expr": {"rule": "r", "levels": 2}})
        assert out == seal(_HEADER + _term(
            "r", _msg(2, _wrap(_wrap(_CALL_EXPR)))))

    def test_without_a_site(self) -> None:
        # Fails on: a pass that edits nothing and reports success.
        no_call = seal(_HEADER + _term("r", _ASSERT_ASSIGNING))
        no_assign = seal(_HEADER + _term("r", _ASSERT, _call(_LIT_INT)))
        no_expr = seal(_HEADER + _term("r", b""))
        twice = seal(_HEADER + _term("r", _call(_LIT_INT))
                     + _term("r", _call(_LIT_INT)))
        for art, tamper in (
                (no_call, {"drop_action_expr": "r"}),
                (no_call, {"clear_action_expr": "r"}),
                (no_call, {"nest_action_expr": {"rule": "r", "levels": 1}}),
                (no_assign, {"drop_assign_expr": "r"}),
                (no_expr, {"drop_action_expr": "r"}),
                (no_expr, {"clear_action_expr": "r"}),
                (twice, {"drop_action_expr": "r"}),
                (no_assign, {"drop_action_expr": "q"})):
            assert _tampered(art, tamper) is None, tamper

    def test_an_argument_of_another_shape_is_refused(self) -> None:
        art = seal(_HEADER + _term("r", _call(_LIT_INT)))
        for tamper in ({"drop_action_expr": 1}, {"clear_action_expr": None},
                       {"drop_assign_expr": ["r"]},
                       {"nest_action_expr": "r"},
                       {"nest_action_expr": {"rule": "r"}},
                       {"nest_action_expr": {"rule": "r", "levels": 0}},
                       {"nest_action_expr": {"rule": "r", "levels": True}},
                       {"nest_action_expr": {"rule": "r", "levels": 1, "x": 1}},
                       {"drop_call_operand": {"rule": "r", "levels": 1}}):
            assert _tampered(art, tamper) is None, tamper


def _call_op(op: int, *args: bytes) -> bytes:
    """`_call`'s action with its CallExpr's `op` written as `op`."""
    return _msg(2, _msg(8, b"".join(_msg(2, a) for a in args) + _int(3, op)))


def _assigning(op: int) -> bytes:
    """An ACTION_ASSERT whose first SlotAssign's `expr` is a call of `op` on
    one operand, then a second SlotAssign of a literal."""
    call = _msg(8, _msg(2, _LIT_INT) + _int(3, op))
    return (_ASSERT + _msg(4, _int(1, 0) + _msg(2, call))
            + _msg(4, _ASSIGN))


# @spec [RCTS.1.2.21]
class TestSetOp:
    """`set_action_op` and `set_assign_op` ([RDSC.4a.9.3]): one
    CallExpr's `op` (field 3) becomes N at an action's `expr` or inside an
    assignment's expression, re-framed and re-sealed ([RCTS.1.2.21])."""

    def test_set_action_op_rewrites_the_first_call_action_only(self) -> None:
        # Fails on: the assert or the second call edited, the operands moved,
        # a stale frame (109 is one byte, 1000 two), or a missing re-seal.
        art = seal(_HEADER + _term("r", _assigning(1), _call(_LIT_INT),
                                   _call(_LIT_INT)))
        for op in (109, 1000):
            out = _tampered(art, {"set_action_op": {"rule": "r", "op": op}})
            assert out == seal(_HEADER + _term(
                "r", _assigning(1), _call_op(op, _LIT_INT), _call(_LIT_INT))), op

    def test_set_assign_op_rewrites_the_first_assignment_s_call_only(self) -> None:
        # Fails on: the call action edited instead, or the second assignment.
        art = seal(_HEADER + _term("r", _call(_LIT_INT), _assigning(1)))
        out = _tampered(art, {"set_assign_op": {"rule": "r", "op": 109}})
        assert out == seal(_HEADER + _term("r", _call(_LIT_INT),
                                           _assigning(109)))

    def test_without_a_site(self) -> None:
        # Fails on: a pass that edits nothing and reports success, which a
        # vector would read as the runtime refusing an unedited artefact.
        literal = seal(_HEADER + _term("r", _msg(2, _LIT_INT)))   # expr no call
        no_op = seal(_HEADER + _term("r", _msg(2, _msg(8, _msg(2, _LIT_INT)))))
        plain = seal(_HEADER + _term("r", _ASSERT_ASSIGNING))      # literal assigns
        no_assign = seal(_HEADER + _term("r", _ASSERT, _call(_LIT_INT)))
        for art, tamper in (
                (literal, "set_action_op"), (no_op, "set_action_op"),
                (plain, "set_action_op"), (plain, "set_assign_op"),
                (no_assign, "set_assign_op")):
            assert _tampered(art, {tamper: {"rule": "r", "op": 109}}) is None, \
                (tamper, art)
        art = seal(_HEADER + _term("r", _call(_LIT_INT)))
        assert _tampered(art, {"set_action_op": {"rule": "q", "op": 109}}) is None

    def test_an_argument_of_another_shape_is_refused(self) -> None:
        art = seal(_HEADER + _term("r", _call(_LIT_INT), _assigning(1)))
        for name in ("set_action_op", "set_assign_op"):
            for arg in ({"rule": "r"}, {"op": 109}, {"rule": "r", "op": -1},
                        {"rule": "r", "op": True}, {"rule": "r", "op": "109"},
                        {"rule": 1, "op": 109},
                        {"rule": "r", "op": 109, "x": 1}, "r", 109):
                assert _tampered(art, {name: arg}) is None, (name, arg)


# An AlphaNode (268): node_id 5, schema_name "S", two AlphaTests, the first
# an EQ on slot 0 against literal int 1 (kind EQ and op EQ written absent),
# the second a CMP (kind 1) on slot 1, op GT (3), literal int 2.
_TEST_EQ = _int(2, 0) + _msg(4, _int(1, 1))
_TEST_CMP = _int(1, 1) + _int(2, 1) + _int(3, 3) + _msg(4, _int(1, 2))
_ALPHA = _int(1, 5) + _str(2, "S") + _msg(3, _TEST_EQ) + _msg(3, _TEST_CMP)


def _set(node, path, value) -> dict:
    return {"set_field": {"node": node, "path": path, "value": value}}


# @spec [RCTS.1.2.21]
class TestSetField:
    """`set_field`: one field of one RETE node atom, found by its
    `node_id`, set, removed or emptied, the messages on the way re-framed and
    the artefact re-sealed. The edits [RDSC.4a.3], [RDSC.4a.6],
    [RDSC.4a.6.1] and [RDSC.4a.9.1] need."""

    def _art(self) -> bytes:
        return seal(_HEADER + _atom(268, _ALPHA) + _term("r", _call(_LIT_INT)))

    def test_a_node_id_of_zero_is_written_after_the_other_fields(self) -> None:
        # Fails on: the terminal (node 3) edited, the id left in place beside
        # the new one, or a stale frame.
        out = _tampered(self._art(), _set(5, [1], 0))
        want = _str(2, "S") + _msg(3, _TEST_EQ) + _msg(3, _TEST_CMP) + _int(1, 0)
        assert out == seal(_HEADER + _atom(268, want) + _term("r", _call(_LIT_INT)))

    def test_an_empty_string_names_no_schema(self) -> None:
        out = _tampered(self._art(), _set(5, [2], ""))
        want = _int(1, 5) + _msg(3, _TEST_EQ) + _msg(3, _TEST_CMP) + _str(2, "")
        assert out == seal(_HEADER + _atom(268, want) + _term("r", _call(_LIT_INT)))

    def test_the_path_selects_one_occurrence_and_reframes_it(self) -> None:
        # Fails on: the first AlphaTest edited, both, or the second's frame
        # left stale (70000 is three varint bytes, 1 one).
        out = _tampered(self._art(), _set(5, [3, 1, 2], 70000))
        test = _int(1, 1) + _int(3, 3) + _msg(4, _int(1, 2)) + _int(2, 70000)
        want = _int(1, 5) + _str(2, "S") + _msg(3, _TEST_EQ) + _msg(3, test)
        assert out == seal(_HEADER + _atom(268, want) + _term("r", _call(_LIT_INT)))

    def test_null_removes_a_field_and_an_empty_string_empties_a_message(self) -> None:
        art = self._art()
        dropped = _tampered(art, _set(5, [3, 0, 4], None))
        assert dropped == seal(_HEADER + _atom(268, _int(1, 5) + _str(2, "S")
            + _msg(3, _int(2, 0)) + _msg(3, _TEST_CMP))
            + _term("r", _call(_LIT_INT)))
        emptied = _tampered(art, _set(5, [3, 0, 4], ""))
        assert emptied == seal(_HEADER + _atom(268, _int(1, 5) + _str(2, "S")
            + _msg(3, _int(2, 0) + _msg(4, b"")) + _msg(3, _TEST_CMP))
            + _term("r", _call(_LIT_INT)))

    def test_a_terminal_is_found_by_its_node_id_too(self) -> None:
        # _term's node_id is 3; its first action's expr (field 6, 0, 2) goes.
        out = _tampered(self._art(), _set(3, [6, 0, 2], None))
        assert out == seal(_HEADER + _atom(268, _ALPHA) + _term("r", b""))

    def test_without_a_site(self) -> None:
        # Fails on: a pass that edits nothing and reports success, which a
        # vector would read as the runtime refusing an unedited artefact.
        art = self._art()
        for tamper in (_set(99, [1], 0),           # no node 99
                       _set(5, [3, 2, 2], 0),      # no third AlphaTest
                       _set(5, [1, 0, 1], 0),      # node_id is no message
                       _set(5, [5], None)):        # no field 5 to remove
            assert _tampered(art, tamper) is None, tamper
        twice = seal(_HEADER + _atom(268, _ALPHA) + _atom(268, _ALPHA))
        assert _tampered(twice, _set(5, [1], 0)) is None   # two nodes 5

    def test_an_argument_of_another_shape_is_refused(self) -> None:
        art = self._art()
        for arg in ({"node": 0, "path": [1], "value": 0},
                    {"node": True, "path": [1], "value": 0},
                    {"node": 5, "path": [], "value": 0},
                    {"node": 5, "path": [3, 0], "value": 0},
                    {"node": 5, "path": [0], "value": 0},
                    {"node": 5, "path": [3, -1, 2], "value": 0},
                    {"node": 5, "path": "1", "value": 0},
                    {"node": 5, "path": [1], "value": -1},
                    {"node": 5, "path": [1], "value": True},
                    {"node": 5, "path": [1], "value": [0]},
                    {"node": 5, "path": [1]},
                    {"node": 5, "path": [1], "value": 0, "x": 1}):
            assert _tampered(art, {"set_field": arg}) is None, arg

    def test_an_atom_is_found_by_its_number_and_occurrence(self) -> None:
        # Fails on: the first occurrence edited for the second, or `atom`
        # read as a node id.
        art = seal(_HEADER + _atom(257, _SLOT_M) + _atom(257, _SLOT_N))
        out = _tampered(art, {"set_field": {"atom": [257, 1], "path": [2],
                                            "value": "k"}})
        want = b"\x0a\x01S" + b"\x18\x01" + b"\x58\x01" + _str(2, "k")
        assert out == seal(_HEADER + _atom(257, _SLOT_M) + _atom(257, want))
        for atom in ([257, 2], [258, 0], [0, 0], [257, -1], [257], [257, True]):
            arg = {"atom": atom, "path": [2], "value": "k"}
            assert _tampered(art, {"set_field": arg}) is None, atom
        both = {"atom": [257, 0], "node": 5, "path": [2], "value": "k"}
        assert _tampered(art, {"set_field": both}) is None

    def test_an_f64_is_written_as_a_double(self) -> None:
        # Fails on: the bits written most significant octet first, as a
        # varint, or with another wire type: a loader would then read some
        # value other than the NaN the fixture means ([RDSC.9.10]).
        art = seal(_HEADER + _atom(257, _SLOT_N))
        nan = {"f64": "7ff0000000000001"}
        out = _tampered(art, {"set_field": {"atom": [257, 0], "path": [7],
                                            "value": nan}})
        want = _SLOT_N + b"\x39" + bytes.fromhex("010000000000f07f")
        assert out == seal(_HEADER + _atom(257, want))
        for value in ({"f64": "7FF0000000000001"}, {"f64": "7ff00000000001"},
                      {"f64": 1}, {"f64": "7ff0000000000001", "x": 1},
                      {"g64": "7ff0000000000001"}):
            arg = {"atom": [257, 0], "path": [7], "value": value}
            assert _tampered(art, {"set_field": arg}) is None, value

    def test_repeat_field_writes_a_field_a_second_time(self) -> None:
        # Fails on: the copy written at the message's end rather than right
        # after the first, the field rewritten once as `set_field` does, or a
        # message on the path left with its old length ([RCTS.1.2.21]).
        art = seal(_HEADER + _atom(257, _SLOT_N))
        out = _tampered(art, {"repeat_field": {"atom": [257, 0], "path": [2]}})
        want = (b"\x0a\x01S" + b"\x12\x01n" + b"\x12\x01n" + b"\x18\x01"
                + b"\x58\x01")
        assert out == seal(_HEADER + _atom(257, want))
        def message(field: int, body: bytes) -> bytes:
            return _varint((field << 3) | 2) + _varint(len(body)) + body
        inner = b"\x08\x01" + _str(2, "x") + b"\x18\x02"
        nested = seal(_HEADER + _atom(300, message(4, inner)))
        out = _tampered(nested, {"repeat_field": {"atom": [300, 0],
                                                  "path": [4, 0, 2]}})
        twice = b"\x08\x01" + _str(2, "x") + _str(2, "x") + b"\x18\x02"
        assert out == seal(_HEADER + _atom(300, message(4, twice)))

    def test_repeat_field_puts_the_header_hash_twice_and_seals_the_first(
            self) -> None:
        # [RDSC.9.5]'s header shape: the seal writes the first `dsc_sha256`,
        # so the second keeps the bytes it was copied from.
        art = seal(_HEADER + _atom(257, _SLOT_N))
        out = _tampered(art, {"repeat_field": {"atom": [263, 0], "path": [7]}})
        # A frame's 0x0A and length, then the atom's two-byte key (263) and
        # its body's length: the header's body starts at byte 5.
        assert out is not None and seal(out) == out
        body = out[5:5 + 68]
        assert body[:2] == body[34:36] == b"\x3a\x20", body.hex()
        assert body[36:68] == art[7:39]
        assert len(out) == len(art) + 34

    def test_raw_writes_its_octets_as_the_field(self) -> None:
        # [RDSC.11.4]'s eleven-byte varint, and a field rewritten raw.
        # Fails on: the octets written as a string, behind a key and a
        # length of their own; written before the message's other fields;
        # or the field's old occurrence kept beside them.
        art = seal(_HEADER + _atom(257, _SLOT_N))
        overlong = "28ffffffffffffffffffff01"
        out = _tampered(art, {"set_field": {"atom": [257, 0], "path": [5],
                                            "value": {"raw": overlong}}})
        assert out == seal(_HEADER + _atom(257, _SLOT_N
                                           + bytes.fromhex(overlong)))
        out = _tampered(art, {"set_field": {"atom": [257, 0], "path": [2],
                                            "value": {"raw": "120178"}}})
        want = b"\x0a\x01S" + b"\x18\x01" + b"\x58\x01" + b"\x12\x01x"
        assert out == seal(_HEADER + _atom(257, want))
        for value in ({"raw": ""}, {"raw": "2"}, {"raw": "2G"},
                      {"raw": "2A"}, {"raw": 40}, {"raw": "28", "x": 1}):
            arg = {"atom": [257, 0], "path": [5], "value": value}
            assert _tampered(art, {"set_field": arg}) is None, value

    def test_repeat_field_without_a_site_or_off_its_shape(self) -> None:
        art = seal(_HEADER + _atom(257, _SLOT_N))
        for arg in ({"atom": [257, 0], "path": [9]},
                    {"atom": [257, 0], "path": [2, 0, 1]},
                    {"atom": [257, 1], "path": [2]},
                    {"atom": [257, 0], "path": [2], "value": 0},
                    {"atom": [257, 0], "node": 5, "path": [2]},
                    {"atom": [257, 0], "path": []},
                    {"atom": [257, 0]},
                    {"node": 0, "path": [2]},
                    {"node": 9, "path": [2]}):
            assert _tampered(art, {"repeat_field": arg}) is None, arg


# A BetaNode (269): node_id 2, one join test (field 4), then right_alpha_id
# 1, so an edit made in place is told from one made at the end.
_LIT_TRUE = _int(4, 1)                      # Expr.lit_bool = true
_BINOP = _msg(6, _int(1, 6) + _msg(2, _LIT_TRUE) + _msg(3, _LIT_INT))


def _beta(test: bytes) -> bytes:
    return _atom(269, _int(1, 2) + _msg(4, test) + _int(2, 1))


def _nest(levels, path=None, **more) -> dict:
    return {"nest_expr": {"atom": [269, 0], "path": path or [4],
                          "levels": levels, **more}}


def _unwrap(expr: bytes, levels: int) -> bytes:
    """The `Expr` body `levels` `not`s down `expr`, each frame's length read
    and held to the bytes that remain: an assertion fails on a frame that
    does not end where its parent does."""
    pos = 0
    for _ in range(levels):
        for key in (0x3A, 0x12):          # Expr.unop, UnopExpr.operand
            assert expr[pos] == key, (pos, expr[pos])
            n, pos = _read_varint(expr, pos + 1)
            assert pos + n == len(expr), (pos, n, len(expr))
    return expr[pos:]


def _read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    n = shift = 0
    while True:
        b = buf[pos]
        n |= (b & 0x7F) << shift
        pos += 1
        if not b & 0x80:
            return n, pos
        shift += 7


# @spec [RCTS.1.2.21]
class TestNestExpr:
    """`nest_expr` ([RDSC.11.4]): the first occurrence of an `Expr` field,
    in any message a `set_field` path reaches, wrapped L times in `not` in
    its place, with an optional innermost body, re-framed and re-sealed."""

    def test_the_join_test_is_wrapped_levels_times_in_place(self) -> None:
        # Fails on: a level too few or too many, which moves the depth a
        # vector sits on; the nested test written after right_alpha_id; or
        # the second join test wrapped.
        art = seal(_HEADER + _beta(_LIT_TRUE))
        out = _tampered(art, _nest(2))
        assert out == seal(_HEADER + _beta(_wrap(_wrap(_LIT_TRUE))))
        two = seal(_HEADER + _atom(269, _int(1, 2) + _msg(4, _LIT_TRUE)
                                   + _msg(4, _LIT_INT)))
        assert _tampered(two, _nest(1)) == seal(_HEADER + _atom(
            269, _int(1, 2) + _msg(4, _wrap(_LIT_TRUE)) + _msg(4, _LIT_INT)))

    def test_inner_replaces_the_innermost_body(self) -> None:
        # [RDSC.11.4]'s unread bytes: a body opening with tag 0x0F. Fails
        # on: `inner` wrapped in a frame of its own, or the field's own body
        # kept beneath it.
        art = seal(_HEADER + _beta(_LIT_TRUE))
        out = _tampered(art, _nest(1, inner="0f2001"))
        assert out == seal(_HEADER + _beta(_wrap(b"\x0f\x20\x01")))

    def test_an_operand_inside_the_test_is_wrapped_by_its_path(self) -> None:
        # The binop's left operand (Expr 6, BinopExpr 2). Fails on: the
        # binop or its right operand wrapped instead.
        art = seal(_HEADER + _beta(_BINOP))
        out = _tampered(art, _nest(1, path=[4, 0, 6, 0, 2]))
        binop = _msg(6, _int(1, 6) + _msg(2, _wrap(_LIT_TRUE))
                     + _msg(3, _LIT_INT))
        assert out == seal(_HEADER + _beta(binop))

    def test_each_frame_length_holds_across_varint_widths(self) -> None:
        # Lengths cross one, two and three varint bytes. Fails on: a length
        # computed for one width and written in another, so a frame claims
        # bytes it does not hold. 100 000 levels is [RDSC.11.4]'s chain, in
        # one pass.
        from dsc_seal import not_chain
        for levels in (0, 1, 2, 31, 32, 1000):
            want = _LIT_TRUE
            for _ in range(levels):
                want = _wrap(want)
            assert not_chain(levels, _LIT_TRUE) == want, levels
        deep = not_chain(100000, _LIT_TRUE)
        assert _unwrap(deep, 100000) == _LIT_TRUE

    def test_without_a_site_or_off_its_shape(self) -> None:
        # Fails on: a pass that edits nothing and reports success, or an
        # argument of another shape taken.
        art = seal(_HEADER + _beta(_LIT_TRUE))
        varint4 = seal(_HEADER + _atom(269, _int(1, 2) + _int(4, 1)))
        assert _tampered(varint4, _nest(1)) is None    # field 4 not a message
        for tamper in (_nest(1, path=[5]),              # no field 5
                       _nest(1, path=[4, 1, 6]),        # no second test
                       {"nest_expr": {"atom": [269, 1], "path": [4],
                                      "levels": 1}},   # no second BetaNode
                       {"nest_expr": {"node": 9, "path": [4], "levels": 1}},
                       _nest(0), _nest(-1), _nest(True), _nest("1"),
                       _nest(1, inner=""), _nest(1, inner="0F"),
                       _nest(1, inner="0"), _nest(1, inner=None),
                       _nest(1, x=1),
                       {"nest_expr": {"atom": [269, 0], "path": [4]}},
                       {"nest_expr": {"atom": [269, 0], "node": 2,
                                      "path": [4], "levels": 1}},
                       {"nest_expr": {"atom": [269, 0], "path": [],
                                      "levels": 1}},
                       {"nest_expr": [269, 0]}):
            assert _tampered(art, tamper) is None, tamper


_HEADER =_atom(263, b"\x3a\x20" + bytes(32))
# Slot S.n: schema_name 1, slot_name 2, kind 3 (INT), nullable 11.
_SLOT_N = b"\x0a\x01S" + b"\x12\x01n" + b"\x18\x01" + b"\x58\x01"
_SLOT_M = b"\x0a\x01S" + b"\x12\x01m" + b"\x18\x01"


class TestAddSlotSchemaRef:
    """`introspection_assert`'s `add_schema_ref` ([RDSC.5.5.5])."""

    def test_field_4_goes_in_ascending_order_and_the_artefact_is_resealed(self) -> None:
        # Fails on: field 4 appended after field 11, a frame length left
        # stale, an edit to the other Slot, or a missing re-seal.
        art = seal(_HEADER + _atom(257, _SLOT_M) + _atom(257, _SLOT_N))
        out = add_slot_schema_ref(art, "S", "n", "S")
        want_body = _SLOT_N[:8] + b"\x22\x01S" + _SLOT_N[8:]
        assert out == seal(_HEADER + _atom(257, _SLOT_M) + _atom(257, want_body))
        assert out != art and seal(out) == out

    def test_a_slot_that_is_not_there_has_no_site(self) -> None:
        art = seal(_HEADER + _atom(257, _SLOT_M))
        assert add_slot_schema_ref(art, "S", "n", "S") is None
        assert add_slot_schema_ref(art, "T", "m", "S") is None

    def test_two_slots_of_one_name_or_one_already_referring_have_no_site(self) -> None:
        twice = seal(_HEADER + _atom(257, _SLOT_N) + _atom(257, _SLOT_N))
        assert add_slot_schema_ref(twice, "S", "n", "S") is None
        has_ref = _SLOT_N[:8] + b"\x22\x01S" + _SLOT_N[8:]
        assert add_slot_schema_ref(seal(_HEADER + _atom(257, has_ref)),
                                   "S", "n", "S") is None


def _code_body(arch: bytes, node: int) -> bytes:
    """A `CompiledCode` body as [RCTS.1.2.31] states it, written out by hand:
    arch (1), node_id (2), kind CODE_KIND_RHS (3) and 64 zero octets of body
    (4), in ascending field order."""
    return (b"\x0a" + bytes([len(arch)]) + arch + b"\x10" + bytes([node])
            + b"\x18\x03" + b"\x22\x40" + bytes(64))


class TestAddCompiledCode:
    """`runtime_fact_count`'s `add_compiled_code` ([RCTS.1.2.31], [RDSC.4c.3])."""

    _TERM_3 = _atom(270, b"\x08\x03" + b"\x1a\x01r")    # node_id 3, rule "r"
    _TERM_4 = _atom(270, b"\x08\x04" + b"\x1a\x01q")

    def test_one_atom_per_well_known_arch_goes_after_the_last_atom(self) -> None:
        # Fails on: an atom inserted anywhere but the end, an arch left out or
        # out of order, a field out of ascending order, the wrong node or
        # kind, or a missing re-seal.
        art = seal(_HEADER + self._TERM_3 + self._TERM_4)
        out = add_compiled_code(art, 3)
        tail = b"".join(_atom(298, _code_body(a, 3))
                        for a in (b"amd64", b"arm64", b"rv64g", b"rv64gc"))
        assert out == seal(_HEADER + self._TERM_3 + self._TERM_4 + tail)
        assert out != art and seal(out) == out

    def test_a_node_no_terminal_carries_or_two_carry_has_no_site(self) -> None:
        art = seal(_HEADER + self._TERM_3)
        assert add_compiled_code(art, 4) is None
        twice = seal(_HEADER + self._TERM_3 + self._TERM_3)
        assert add_compiled_code(twice, 3) is None
        # An AlphaNode (268) with the id is no terminal.
        alpha = seal(_HEADER + _atom(268, b"\x08\x03"))
        assert add_compiled_code(alpha, 3) is None

    def test_an_artefact_whose_frames_do_not_walk_to_its_end_has_no_site(self) -> None:
        art = seal(_HEADER + self._TERM_3)
        assert add_compiled_code(art + b"\x0a", 3) is None


# A recording of three atoms: a FactAssert (1) of fact 1 for `Trig`, a
# PumpBoundary (4), and a FactRetract (2) of fact 1.
_FACT_ASSERT = _atom(1, b"\x08\x01" + b"\x12\x04Trig")
_RETRACT_BODY = b"\x08\x01\x10\x02"
_STREAM = _FACT_ASSERT + _atom(4, b"\x08\x01") + _atom(2, _RETRACT_BODY)


class TestStreamEdit:
    """`replay_refused`'s alterations ([RCTS.1.2.18])."""

    def test_rename_schema_replaces_every_occurrence_in_place(self) -> None:
        stream = _STREAM + _atom(256, b"\x0a\x04Trig")
        out = mutate(stream,
                     {"op": "rename_schema", "from": "Trig", "to": "Trih"})
        assert out is not None and b"Trig" not in out
        assert out.count(b"Trih") == 2 and len(out) == len(stream)

    def test_rename_schema_needs_two_names_of_one_length_and_a_site(self) -> None:
        # Fails on: a rename that moves a length, which breaks the frame.
        for frm, to in (("Trig", "Trigs"), ("Trig", "Trig"), ("", ""),
                        ("Gone", "Gona")):
            assert mutate(_STREAM, {"op": "rename_schema", "from": frm,
                                    "to": to}) is None

    def test_retract_unknown_fact_id_edits_the_retract_alone(self) -> None:
        out = mutate(_STREAM, {"op": "retract_unknown_fact_id"})
        retract_id = len(_STREAM) - len(_RETRACT_BODY) + 1
        assert out is not None and len(out) == len(_STREAM)
        assert [i for i, (a, b) in enumerate(zip(_STREAM, out)) if a != b] \
            == [retract_id]
        assert out[retract_id] == UNCARRIED_ID

    def test_retract_unknown_fact_id_needs_a_one_byte_id_nothing_carries(self) -> None:
        # Fails on: an id the recording does carry, which the reader accepts.
        no_retract = _FACT_ASSERT + _atom(4, b"\x08\x01")
        carried = _STREAM + _atom(1, b"\x08\x7f" + b"\x12\x04Trig")
        wide = _FACT_ASSERT + _atom(2, b"\x08\x80\x01")
        external = _STREAM + _atom(5, b"\x08\x03")
        for stream in (no_retract, carried, wide, external):
            assert mutate(stream, {"op": "retract_unknown_fact_id"}) is None

    def test_drop_schema_def_removes_the_announcement_whole(self) -> None:
        # Fails on: a Slot of the schema left behind, another schema's atoms
        # removed, the FactAssert dropped, or a byte of the rest moved.
        trig_def = _atom(256, b"\x0a\x04Trig")
        trig_slot = _atom(257, b"\x0a\x04Trig" + b"\x12\x01v")
        tick_def = _atom(256, b"\x0a\x04Tick")
        tick_slot = _atom(257, b"\x0a\x04Tick" + b"\x12\x01v")
        head = _atom(258, b"\x08\x01")
        stream = head + trig_def + trig_slot + tick_def + tick_slot + _STREAM
        out = mutate(stream, {"op": "drop_schema_def", "schema": "Trig"})
        assert out == head + tick_def + tick_slot + _STREAM

    def test_drop_schema_def_needs_an_announcement_and_an_assert(self) -> None:
        # Fails on: a recording that never asserted the schema, where the
        # replay has nothing to refuse, and a stream whose frames do not walk.
        announced = _atom(256, b"\x0a\x04Trig") + _STREAM
        unasserted = _atom(256, b"\x0a\x04Trig") + _atom(4, b"\x08\x01")
        for stream, schema in ((_STREAM, "Trig"), (announced, "Tick"),
                               (unasserted, "Trig"), (announced, ""),
                               (announced + b"\x0a", "Trig")):
            assert mutate(stream, {"op": "drop_schema_def",
                                   "schema": schema}) is None, schema
        for mutation in ({"op": "drop_schema_def"},
                         {"op": "drop_schema_def", "schema": 1},
                         {"op": "drop_schema_def", "schema": "Trig",
                          "slot": "v"}):
            assert mutate(announced, mutation) is None

    def test_a_mutation_outside_the_closed_set_has_no_site(self) -> None:
        for mutation in ({"op": "repeat_schema_def"}, {"op": "drop_atom"},
                         {"op": "retract_unknown_fact_id", "id": 9},
                         {"op": "unknown_capability", "value": 9},
                         {"op": "rename_schema", "from": "Trig"}, None, "x"):
            assert mutate(_STREAM, mutation) is None

    def test_unknown_capability_edits_the_header_list_alone(self) -> None:
        # Fails on: an entry other than the first edited, a number Capability
        # allocates written, or a length moved.
        header = _atom(258, _str(10, "0.19") + _msg(16, bytes([4, 6])))
        stream = header + _STREAM
        out = mutate(stream, {"op": "unknown_capability"})
        first = len(header) - 2
        assert out is not None and len(out) == len(stream)
        assert _diff(stream, out) == [first]
        assert out[first] == UNALLOCATED_CAPABILITY

    def test_unknown_capability_needs_a_packed_list_of_one_byte_entries(self) -> None:
        none = _atom(258, _str(10, "0.19"))
        unpacked = _atom(258, _int(16, 4) + _int(16, 6))
        wide = _atom(258, _msg(16, b"\xc8\x01\x04"))
        for stream in (_STREAM, none + _STREAM, unpacked + _STREAM,
                       wide + _STREAM):
            assert mutate(stream, {"op": "unknown_capability"}) is None

    def test_withdraw_cause_edits_the_index_th_withdrawal_alone(self) -> None:
        # Fails on: the wrong FactWithdraw edited (the first, whatever the
        # index), another field of it, or a length moved.
        first = _atom(327, _int(1, 1) + _int(2, 2))
        second = _atom(327, _int(1, 2) + _int(2, 2))
        stream = _STREAM + first + second
        out = mutate(stream, {"op": "withdraw_cause", "index": 1, "cause": 4})
        cause_at = len(stream) - 1
        assert out is not None and len(out) == len(stream)
        assert _diff(stream, out) == [cause_at]
        assert out[cause_at] == 4

    def test_withdraw_cause_without_a_site(self) -> None:
        # Fails on: an index past the withdrawals, a cause proto3 did
        # not write, a cause wider than one byte, the cause it already is,
        # and an index or cause out of range or of the wrong type -- each of
        # which a harness must fail rather than replay unaltered.
        one = _STREAM + _atom(327, _int(1, 1) + _int(2, 2))
        unwritten = _STREAM + _atom(327, _int(1, 1))
        wide = _STREAM + _atom(327, _int(1, 1) + b"\x10\x80\x01")
        for stream, mutation in (
                (_STREAM, {"index": 0, "cause": 4}),
                (one, {"index": 1, "cause": 4}),
                (unwritten, {"index": 0, "cause": 4}),
                (wide, {"index": 0, "cause": 4}),
                (one, {"index": 0, "cause": 2}),
                (one, {"index": -1, "cause": 4}),
                (one, {"index": True, "cause": 4}),
                (one, {"index": "0", "cause": 4}),
                (one, {"index": 0, "cause": 0}),
                (one, {"index": 0, "cause": 128}),
                (one, {"index": 0, "cause": True}),
                (one, {"index": 0, "cause": 4.0}),
                (one, {"index": 0}),
                (one, {"index": 0, "cause": 4, "extra": 1})):
            assert mutate(stream, {"op": "withdraw_cause", **mutation}) is None, \
                mutation

    @staticmethod
    def _publish(schema: str, rule: str, clock: int) -> bytes:
        return _atom(331, _str(1, schema) + _str(2, rule) + _int(3, clock))

    def test_publish_name_edits_the_index_th_publish_s_name_alone(self) -> None:
        # Fails on: the first FactPublish edited whatever the index, the other
        # name or another field edited, or a length moved.
        first, second = self._publish("Pub", "r", 5), self._publish("Pub", "r", 6)
        stream = _STREAM + first + second
        out = mutate(stream, {"op": "publish_name", "index": 1,
                              "field": "schema_name", "to": "Puc"})
        assert out == _STREAM + first + self._publish("Puc", "r", 6)
        out = mutate(stream, {"op": "publish_name", "index": 0,
                              "field": "rule_name", "to": "s"})
        assert out == _STREAM + self._publish("Pub", "s", 5) + second
        # UTF-8 octets, not code points: two octets for two.
        out = mutate(_STREAM + self._publish("Pub", "ré", 5),
                     {"op": "publish_name", "index": 0,
                      "field": "rule_name", "to": "rf"})
        assert out is None
        out = mutate(_STREAM + self._publish("Pub", "ab", 5),
                     {"op": "publish_name", "index": 0,
                      "field": "rule_name", "to": "é"})
        assert out == _STREAM + self._publish("Pub", "é", 5)

    def test_publish_name_without_a_site(self) -> None:
        # Fails on: no index-th FactPublish, a name proto3 did not write, a
        # `to` of another length or equal to what it replaces, a field that
        # is neither name, and members out of range, of the wrong type, missing
        # or extra -- each of which a harness must fail rather than replay
        # unaltered.
        one = _STREAM + self._publish("Pub", "r", 5)
        unwritten = _STREAM + _atom(331, _str(1, "Pub"))
        for stream, mutation in (
                (_STREAM, {"index": 0, "field": "schema_name", "to": "Puc"}),
                (one, {"index": 1, "field": "schema_name", "to": "Puc"}),
                (unwritten, {"index": 0, "field": "rule_name", "to": "s"}),
                (one, {"index": 0, "field": "schema_name", "to": "Pu"}),
                (one, {"index": 0, "field": "schema_name", "to": "Pubs"}),
                (one, {"index": 0, "field": "schema_name", "to": "Pub"}),
                (one, {"index": 0, "field": "clock_ns", "to": "Puc"}),
                (one, {"index": -1, "field": "schema_name", "to": "Puc"}),
                (one, {"index": True, "field": "schema_name", "to": "Puc"}),
                (one, {"index": 0, "field": 1, "to": "Puc"}),
                (one, {"index": 0, "field": "schema_name", "to": 5}),
                (one, {"index": 0, "field": "schema_name"}),
                (one, {"index": 0, "field": "schema_name", "to": "Puc",
                       "extra": 1})):
            assert mutate(stream, {"op": "publish_name", **mutation}) is None, \
                mutation

    # A fact body of an Int (field 1), then two Floats (fields 2 and 3), the
    # first 1.5 and the second 2.0, each written as a `double` is: key, then
    # eight octets least significant first ([RDSC.5.8.7]).
    _ONE_AND_A_HALF = bytes.fromhex("000000000000f83f")
    _TWO = bytes.fromhex("0000000000000040")
    _QUIET_NAN = bytes.fromhex("000000000000f87f")

    @classmethod
    def _fact(cls, first: bytes) -> bytes:
        return _int(1, 7) + b"\x11" + first + b"\x19" + cls._TWO

    @staticmethod
    def _asserting(fact_id: int, fact: bytes) -> bytes:
        return _atom(1, _int(1, fact_id) + _str(2, "T") + _msg(3, fact))

    def test_float_nan_writes_the_index_th_assert_s_first_float(self) -> None:
        # Fails on: the first FactAssert edited whatever the index, the second
        # Float or the Int edited, the bits written most significant first,
        # or a length moved.
        first = self._asserting(1, self._fact(self._ONE_AND_A_HALF))
        stream = first + self._asserting(2, self._fact(self._ONE_AND_A_HALF))
        out = mutate(stream, {"op": "float_nan", "index": 1,
                              "bits": "7ff8000000000000"})
        assert out == first + self._asserting(2, self._fact(self._QUIET_NAN))
        out = mutate(stream, {"op": "float_nan", "index": 0,
                              "bits": "7ff0000000000001"})
        assert out is not None and len(out) == len(stream)
        assert out[:len(first)] == self._asserting(
            1, self._fact(bytes.fromhex("010000000000f07f")))
        # Any bits, an infinity's too, so a fixture can hold a control. 1.5 and
        # +Inf differ in the double's two most significant octets, which end
        # nine octets (the second Float's key and value) before the atom does.
        out = mutate(stream, {"op": "float_nan", "index": 0,
                              "bits": "7ff0000000000000"})
        assert out is not None and _diff(stream, out) == [
            len(first) - 11, len(first) - 10]

    def test_float_nan_edits_no_other_atom(self) -> None:
        # Fails on: a FactEmit's Float taken for a FactAssert's, or the
        # FactAssert's own fixed64 outside `fact` taken for a slot's.
        emit = _atom(326, _int(1, 1) + _str(2, "T")
                     + _msg(3, self._fact(self._ONE_AND_A_HALF)))
        no_float = self._asserting(1, _int(1, 7))
        assert mutate(emit + no_float, {"op": "float_nan", "index": 0,
                                        "bits": "7ff8000000000000"}) is None
        outside = _atom(1, _int(1, 1) + b"\x31" + self._ONE_AND_A_HALF
                        + _msg(3, _int(1, 7)))
        assert mutate(outside, {"op": "float_nan", "index": 0,
                                "bits": "7ff8000000000000"}) is None

    def test_float_nan_without_a_site(self) -> None:
        # Fails on: no index-th FactAssert, no `fact`, a `fact` with no Float
        # or that stops walking before one, the bits it already holds, and
        # members of the wrong shape, missing or extra -- each of which a
        # harness must fail rather than replay unaltered.
        one = self._asserting(1, self._fact(self._ONE_AND_A_HALF))
        no_fact = _atom(1, _int(1, 1) + _str(2, "T"))
        broken = self._asserting(1, b"\x08\x80")
        nan = "7ff8000000000000"
        for stream, mutation in (
                (_STREAM, {"index": 0, "bits": nan}),
                (one, {"index": 1, "bits": nan}),
                (no_fact, {"index": 0, "bits": nan}),
                (self._asserting(1, _int(1, 7)), {"index": 0, "bits": nan}),
                (broken, {"index": 0, "bits": nan}),
                (one, {"index": 0, "bits": "3ff8000000000000"}),
                (one, {"index": 0, "bits": "7FF8000000000000"}),
                (one, {"index": 0, "bits": "7ff800000000000"}),
                (one, {"index": 0, "bits": "7ff80000000000000"}),
                (one, {"index": 0, "bits": "7ff800000000000g"}),
                (one, {"index": 0, "bits": 0x7ff8000000000000}),
                (one, {"index": -1, "bits": nan}),
                (one, {"index": True, "bits": nan}),
                (one, {"index": 0}),
                (one, {"bits": nan}),
                (one, {"index": 0, "bits": nan, "extra": 1})):
            assert mutate(stream, {"op": "float_nan", **mutation}) is None, \
                mutation

    # A fact body of three Int fields: 1, 7 (one octet) and 2**21 (four
    # octets: 80 80 80 01).
    _THREE_INTS = _int(1, 1) + _int(2, 7) + _int(3, 1 << 21)

    def test_field_wire_rewrites_the_first_varint_with_its_length_kept(
            self) -> None:
        # Fails on: the first FactAssert edited whatever the index, another
        # field edited, the key's field number moved, the value kept under
        # the new wire type, or a length moved.
        first = self._asserting(1, self._THREE_INTS)
        stream = first + self._asserting(2, self._THREE_INTS)
        out = mutate(stream, {"op": "field_wire", "index": 1, "field": 2,
                              "wire": 2})
        assert out == first + self._asserting(
            2, _int(1, 1) + b"\x12\x00" + _int(3, 1 << 21))
        out = mutate(stream, {"op": "field_wire", "index": 0, "field": 3,
                              "wire": 5})
        assert out == self._asserting(
            1, _int(1, 1) + _int(2, 7) + b"\x1d" + bytes(4)) + stream[len(first):]

    def test_field_wire_without_a_site(self) -> None:
        # Fails on: a field the fact does not carry, a varint of the wrong
        # width for the wire type, a field that is no varint, no index-th
        # FactAssert, no `fact`, a `fact` that does not walk; and members of
        # the wrong shape, missing or extra.
        one = self._asserting(1, self._THREE_INTS + _str(4, "x"))
        for stream, mutation in (
                (one, {"index": 0, "field": 5, "wire": 2}),
                (one, {"index": 0, "field": 2, "wire": 5}),
                (one, {"index": 0, "field": 3, "wire": 2}),
                (one, {"index": 0, "field": 4, "wire": 2}),
                (one, {"index": 1, "field": 2, "wire": 2}),
                (_atom(1, _int(1, 1) + _str(2, "T")),
                 {"index": 0, "field": 2, "wire": 2}),
                (self._asserting(1, b"\x10\x07\x18\x80"),
                 {"index": 0, "field": 2, "wire": 2}),
                (one, {"index": 0, "field": 2, "wire": 1}),
                (one, {"index": 0, "field": 2, "wire": 3}),
                (one, {"index": 0, "field": 2, "wire": True}),
                (one, {"index": 0, "field": 16, "wire": 2}),
                (one, {"index": 0, "field": 0, "wire": 2}),
                (one, {"index": -1, "field": 2, "wire": 2}),
                (one, {"index": 0, "field": 2}),
                (one, {"index": 0, "field": 2, "wire": 2, "extra": 1})):
            assert mutate(stream, {"op": "field_wire", **mutation}) is None, \
                mutation

    def test_renumber_field_writes_a_field_twice(self) -> None:
        # Fails on: the first FactAssert edited whatever the index, the value
        # or wire type changed with the number, or a length moved.
        fact = _int(1, 1) + _int(2, 7) + _int(3, 9)
        first = self._asserting(1, fact)
        stream = first + self._asserting(2, fact)
        out = mutate(stream, {"op": "renumber_field", "index": 1, "field": 3,
                              "to": 2})
        assert out == first + self._asserting(
            2, _int(1, 1) + _int(2, 7) + _int(2, 9))
        with_float = self._asserting(1, _int(1, 1) + b"\x11" + self._TWO)
        assert mutate(with_float, {"op": "renumber_field", "index": 0,
                                   "field": 2, "to": 1}) == self._asserting(
            1, _int(1, 1) + b"\x09" + self._TWO)

    def test_renumber_field_without_a_site(self) -> None:
        # Fails on: a `to` the fact does not carry, so nothing is written
        # twice; a `field` it does not carry; no index-th FactAssert; a `fact`
        # that does not walk; and members of the wrong shape.
        one = self._asserting(1, _int(1, 1) + _int(2, 7) + _int(3, 9))
        for stream, mutation in (
                (one, {"index": 0, "field": 3, "to": 4}),
                (one, {"index": 0, "field": 4, "to": 2}),
                (one, {"index": 1, "field": 3, "to": 2}),
                (self._asserting(1, b"\x10\x07\x18\x80"),
                 {"index": 0, "field": 2, "to": 3}),
                (one, {"index": 0, "field": 2, "to": 2}),
                (one, {"index": 0, "field": 16, "to": 2}),
                (one, {"index": 0, "field": 3, "to": 0}),
                (one, {"index": 0, "field": 3, "to": True}),
                (one, {"index": 0, "field": 3}),
                (one, {"index": 0, "field": 3, "to": 2, "extra": 1})):
            assert mutate(stream, {"op": "renumber_field", **mutation}) is None, \
                mutation

    def test_fault_node_raises_the_first_fault_s_node_id_alone(self) -> None:
        # Fails on: another atom edited, the second of the kind, another
        # field, or a length moved.
        first = _atom(328, _int(1, 5) + _int(6, 9))
        stream = _STREAM + first + _atom(328, _int(1, 6))
        out = mutate(stream, {"op": "fault_node", "atom": "TypeError"})
        at = len(_STREAM) + len(first) - 3
        assert out is not None and _diff(stream, out) == [at]
        assert out[at] == 6

    def test_fault_node_without_a_site(self) -> None:
        unwritten = _STREAM + _atom(325, _int(6, 1))
        top = _STREAM + _atom(328, _int(1, 127))
        wide = _STREAM + _atom(328, b"\x08\x80\x01")
        for stream, atom in ((_STREAM, "TypeError"), (unwritten, "ComputationError"),
                             (top, "TypeError"), (wide, "TypeError"),
                             (top, "EngineError"), (top, 328)):
            assert mutate(stream, {"op": "fault_node", "atom": atom}) is None, atom

    def test_drop_fault_removes_the_first_fault_s_frame_alone(self) -> None:
        # Fails on: the second removed, another atom removed, or a byte
        # of the rest changed.
        first, second = _atom(325, _int(7, 1)), _atom(325, _int(7, 2))
        out = mutate(_STREAM + first + second,
                     {"op": "drop_fault", "atom": "ComputationError"})
        assert out == _STREAM + second

    def test_drop_fault_without_a_site(self) -> None:
        one = _STREAM + _atom(325, _int(7, 1))
        for stream, atom in ((_STREAM, "ComputationError"), (one, "TypeError"),
                             (one + b"\xff", "ComputationError"),
                             (one, "EngineError")):
            assert mutate(stream, {"op": "drop_fault", "atom": atom}) is None, atom

    def test_append_engine_error_adds_one_frame_after_the_rest(self) -> None:
        # Fails on: a byte of the rest changed, or another field written.
        out = mutate(_STREAM, {"op": "append_engine_error"})
        want = _atom(330, _int(1, 1) + _int(4, 999) + _str(5, "r"))
        assert out == _STREAM + want

    def test_append_engine_error_without_a_site(self) -> None:
        held = _STREAM + _atom(330, _int(1, 1))
        for stream in (held, _STREAM + b"\xff", b""):
            assert mutate(stream, {"op": "append_engine_error"}) is None

    def test_seed_after_event_moves_the_first_seed_past_the_first_event(self) -> None:
        # Fails on: the seed moved past a SchemaDef, a Slot or another
        # CacheSeed, which is still the prelude; the second seed moved instead
        # of the first; or a frame's bytes changed rather than its place.
        header, sdef, slot = (_atom(258, _str(10, "0.19")),
                              _atom(256, _str(1, "Trig")),
                              _atom(257, _str(1, "Trig")))
        seed_a, seed_b = _atom(6, _str(1, "a")), _atom(6, _str(1, "b"))
        clock, fact = _atom(3, _int(1, 5)), _atom(1, _int(1, 1))
        stream = header + sdef + slot + seed_a + seed_b + clock + fact
        out = mutate(stream, {"op": "seed_after_event"})
        assert out == header + sdef + slot + seed_b + clock + seed_a + fact

    def test_seed_after_event_without_a_site(self) -> None:
        # Fails on: a recording with no seed, or with no event after it, that
        # a harness would replay unaltered; or a member it does not take.
        header, seed = _atom(258, _str(10, "0.19")), _atom(6, _str(1, "a"))
        clock = _atom(3, _int(1, 5))
        for stream, mutation in ((header + clock, {"op": "seed_after_event"}),
                                 (header + seed, {"op": "seed_after_event"}),
                                 (header + seed + clock,
                                  {"op": "seed_after_event", "index": 0})):
            assert mutate(stream, mutation) is None


def _caps_header(caps: bytes) -> bytes:
    """A DscHeader (263): its `dsc_sha256` (field 7), then `capabilities`
    (field 13) packed as `caps`."""
    return _atom(263, b"\x3a\x20" + bytes(32) + _msg(13, caps))


# @spec [RCTS.1.2.21]
class TestCapabilityTampers:
    """[RBND.1.3]'s malformed `capabilities` list: two tamper members
    that edit the header's list in place and re-seal ([RCTS.1.2.21])."""

    def test_duplicate_capability_copies_the_entry_forward_and_reseals(self) -> None:
        # Fails on: the wrong entry copied, the list re-sorted or cut, or
        # the hash left as it was.
        art = seal(_caps_header(bytes([4, 6, 8])) + _atom(257, _SLOT_BODY))
        out = _tampered(art, {"duplicate_capability": 1})
        assert out == seal(_caps_header(bytes([4, 6, 6]))
                           + _atom(257, _SLOT_BODY))

    def test_swap_capabilities_swaps_the_pair_and_reseals(self) -> None:
        art = seal(_caps_header(bytes([4, 6, 8])))
        out = _tampered(art, {"swap_capabilities": 0})
        assert out == seal(_caps_header(bytes([6, 4, 8])))
        assert len(out) == len(art)

    def test_the_two_members_without_a_site(self) -> None:
        # Fails on: an index past the list, a list that would need a length
        # moved, or a list written unpacked accepted as if it were packed.
        art = seal(_caps_header(bytes([4, 6])))
        one = seal(_caps_header(bytes([4])))
        wide = seal(_caps_header(b"\x04\xc8\x01"))
        unpacked = seal(_atom(263, b"\x3a\x20" + bytes(32)
                              + _int(13, 4) + _int(13, 6)))
        for op in ("duplicate_capability", "swap_capabilities"):
            assert _tampered(art, {op: 1}) is None
            assert _tampered(art, {op: -1}) is None
            assert _tampered(art, {op: True}) is None
            assert _tampered(art, {op: "0"}) is None
            assert _tampered(one, {op: 0}) is None
            assert _tampered(wide, {op: 0}) is None
            assert _tampered(unpacked, {op: 0}) is None
            assert _tampered(seal(_HEADER), {op: 0}) is None


_THREE_STEPS = [{"op": "pump"}, {"op": "pump"}, {"op": "pump"}]


# @spec [RCTS.1.2.18]
class TestLateStart:
    """`replay_refused`'s `late_start` ([RCTS.1.2.18], [LTIM.2.8.5])."""

    def test_a_count_inside_the_steps_is_taken(self) -> None:
        assert _late_start({"steps": _THREE_STEPS, "late_start": 1}) == 1
        assert _late_start({"steps": _THREE_STEPS, "late_start": 2}) == 2

    def test_a_mutation_alone_has_no_late_start(self) -> None:
        assert _late_start({"steps": _THREE_STEPS,
                            "mutation": {"op": "retract_unknown_fact_id"}}) is None

    def test_both_fields_or_neither_is_malformed(self) -> None:
        # Fails on: a harness that prefers one field and drops the other, so
        # the fixture's author never learns which alteration ran.
        both = {"steps": _THREE_STEPS, "late_start": 1,
                "mutation": {"op": "retract_unknown_fact_id"}}
        assert isinstance(_late_start(both), str)
        assert isinstance(_late_start({"steps": _THREE_STEPS}), str)

    def test_a_count_that_records_all_or_nothing_is_malformed(self) -> None:
        # Fails on: 0, which records the whole session and so is no
        # alteration, and the step count, which records nothing at all.
        for n in (0, 3, 4, -1, True, 1.0, "1", None):
            assert isinstance(
                _late_start({"steps": _THREE_STEPS, "late_start": n}), str), n

    def test_a_replay_cache_cap_alone_is_the_alteration(self) -> None:
        # Fails on: a cap beside another alteration, so the refusal
        # could be either's; or one of another shape, which bounds nothing.
        mutation = {"op": "retract_unknown_fact_id"}
        for cap in ({"keys": 1}, {"bytes": 8}, {"keys": 1, "bytes": 8}, {}):
            assert _late_start({"steps": _THREE_STEPS,
                                "replay_cache_cap": cap}) is None, cap
        for extra in ({"mutation": mutation}, {"late_start": 1}):
            assert isinstance(_late_start({"steps": _THREE_STEPS,
                                           "replay_cache_cap": {"keys": 1},
                                           **extra}), str), extra
        for cap in ({"keys": -1}, {"keys": True}, {"entries": 1}, [1], 1):
            assert isinstance(_late_start({"steps": _THREE_STEPS,
                                           "replay_cache_cap": cap}), str), cap

    def test_replay_cache_cap_is_replay_refused_s_alone(self) -> None:
        for kind in ("replay_determinism", "rfcs_roundtrip", "runtime_error"):
            why = _replay_cache_cap_misplaced(
                _Fixture({"kind": kind, "replay_cache_cap": {"keys": 1}}))
            assert why is not None and "RCTS.1.2.18" in why, kind
        assert _replay_cache_cap_misplaced(_Fixture(
            {"kind": "replay_refused", "replay_cache_cap": {"keys": 1}})) is None


def _note(tt: int) -> bytes:
    """A RuleFireAnnotation (261): a rule name (field 2) and `timetag` (6)."""
    return _atom(261, _str(2, "r") + _int(6, tt))


class _Fixture:
    def __init__(self, expect: dict) -> None:
        self.expect = expect


# @spec [RCTS.1.2.24]
class TestTimetagOffset:
    """`replay_determinism`'s `timetag_offset` ([RCTS.1.2.24])."""

    def test_every_nonzero_timetag_is_offset_and_each_changed_atom_reframed(self) -> None:
        # Fails on: an atom kind left out, a zero timetag offset (zero is no
        # timetag), another field touched, or a frame whose length was not
        # rewritten when the varint widened (100 + 200 needs two bytes).
        call = _atom(262, _str(1, "svc") + _int(8, 100))
        fault = _atom(325, _str(1, "r") + _int(3, 0))
        bounds = _atom(329, _int(5, 100))
        stream = _FACT_ASSERT + _note(100) + call + fault + bounds
        out = offset_timetags(stream, 200)
        assert out == (_FACT_ASSERT + _note(300)
                       + _atom(262, _str(1, "svc") + _int(8, 300))
                       + fault + _atom(329, _int(5, 300)))

    def test_a_recording_with_no_nonzero_timetag_has_nothing_to_offset(self) -> None:
        assert offset_timetags(_STREAM, 5) is None
        assert offset_timetags(_STREAM + _atom(325, _int(3, 0)), 5) is None

    def test_n_must_be_a_positive_integer(self) -> None:
        assert _timetag_offset({"timetag_offset": 1}) == 1
        assert _timetag_offset({}) is None
        for n in (0, -1, True, 1.0, "1", None):
            assert isinstance(_timetag_offset({"timetag_offset": n}), str), n

    def test_the_field_is_replay_determinisms_alone(self) -> None:
        # Fails on: a kind that would carry the field and never read it.
        assert _timetag_offset_misplaced(_Fixture(
            {"kind": "replay_determinism", "timetag_offset": 1})) is None
        for kind in ("replay_refused", "rfcs_roundtrip", "event_sequence"):
            assert isinstance(_timetag_offset_misplaced(_Fixture(
                {"kind": kind, "timetag_offset": 1})), str), kind


# @spec [RCTS.1.2.18]
class TestMergeTimetags:
    """`replay_refused`'s `merge_timetags` ([RCTS.1.2.18], [LFST.9.3.6])."""

    def test_the_j_th_timetag_becomes_the_i_th_wherever_it_is_carried(self) -> None:
        # Fails on: an atom carrying the j-th value left alone, the i-th's
        # own atom edited, or a length moved.
        stream = (_note(5) + _note(7) + _atom(262, _int(8, 7))
                  + _atom(329, _int(5, 7)) + _atom(262, _int(8, 9)))
        out = mutate(stream, {"op": "merge_timetags", "firings": [0, 1]})
        assert out == (_note(5) + _note(5) + _atom(262, _int(8, 5))
                       + _atom(329, _int(5, 5)) + _atom(262, _int(8, 9)))
        assert len(out) == len(stream)

    def test_merge_timetags_without_a_site(self) -> None:
        # Fails on: an index with no annotation, two that already share a
        # timetag, two whose varints differ in width (5 and 200), and
        # firings of the wrong shape or type.
        two = _note(5) + _note(7)
        for stream, firings in (
                (two, [1, 0]), (two, [0, 0]), (two, [0, 2]), (two, [-1, 1]),
                (_note(5) + _note(5), [0, 1]),
                (_note(5) + _note(200), [0, 1]),
                (two, [0, True]), (two, ["0", 1]), (two, [0]),
                (two, [0, 1, 1]), (two, "0,1")):
            assert mutate(stream, {"op": "merge_timetags",
                                   "firings": firings}) is None, firings
        assert mutate(two, {"op": "merge_timetags", "firings": [0, 1],
                            "extra": 1}) is None
        assert mutate(two, {"op": "merge_timetags"}) is None


def _issued(tt: int) -> bytes:
    """A CallIssued (262): a service (field 1) and `timetag` (8). Not
    `_call`, which is a DSC call action above."""
    return _atom(262, _str(1, "svc") + _int(8, tt))


# @spec [RCTS.1.2.18]
class TestSplitTimetag:
    """`replay_refused`'s `split_timetag` ([RCTS.1.2.18], [LFST.9.3.6]'s
    second direction)."""

    def test_the_call_takes_the_least_free_value_of_its_width(self) -> None:
        # Fails on: a value another atom carries (1 and 2 are taken), the
        # firing's annotations edited, the wrong call edited, or a length
        # moved.
        stream = (_note(5) + _issued(5) + _issued(5) + _note(5)
                  + _note(1) + _atom(329, _int(5, 2)))
        out = mutate(stream, {"op": "split_timetag", "atom": 1})
        assert out == (_note(5) + _issued(5) + _issued(3) + _note(5)
                       + _note(1) + _atom(329, _int(5, 2)))

    def test_a_two_byte_timetag_takes_a_two_byte_value(self) -> None:
        # Fails on: a value that narrows the varint (1), which moves a length.
        stream = _note(200) + _issued(200) + _note(200)
        out = mutate(stream, {"op": "split_timetag", "atom": 0})
        assert out == _note(200) + _issued(128) + _note(200)
        assert len(out) == len(stream)

    def test_split_timetag_without_a_site(self) -> None:
        # Fails on: an index past the calls, a call whose timetag is not
        # written, a width with no free value, and an `atom` of the wrong
        # type, each of which a harness must fail rather than replay
        # unaltered.
        one = _note(5) + _issued(5) + _note(5)
        unwritten = _note(5) + _atom(262, _str(1, "svc")) + _note(5)
        full = b"".join(_note(v) for v in range(1, 128)) + _issued(5)
        for stream, atom in ((_note(5), 0), (one, 1), (unwritten, 0),
                             (full, 0), (one, -1), (one, True), (one, "0"),
                             (one, 0.0)):
            assert mutate(stream, {"op": "split_timetag", "atom": atom}) \
                is None, atom
        assert mutate(one, {"op": "split_timetag"}) is None
        assert mutate(one, {"op": "split_timetag", "atom": 0,
                            "extra": 1}) is None


# Octets each of `dsc_seal`'s walks must stop at: a key or a value whose
# varint runs off the end, a length that does, a wire type protobuf has no
# use for (3, 4, 6 and 7 are the group and unassigned types), and a length
# past the body. A walk that read past one would seal, find or edit bytes
# the artefact does not frame, and a tamper vector would then hand a runtime
# something other than the edit it names.
_KEY_RUNS_OFF = b"\x80"
_VALUE_RUNS_OFF = b"\x08\x80"
_LENGTH_RUNS_OFF = b"\x0a\x80"
_GROUP_WIRE = b"\x0b"


class TestWalksStopWhereTheBytesDoNot:

    def test_the_seal_skips_each_wire_type_before_the_hash(self) -> None:
        # Fails on: a fixed64 or fixed32 read as a varint, or a varint's
        # value read as the next key, any of which loses field 7.
        for before in (_int(1, 300), b"\x09" + bytes(8), b"\x0d" + bytes(4)):
            art = _atom(263, before + b"\x3a\x20" + bytes(32))
            assert sha256_offset(art) == len(art) - 32, before

    def test_the_seal_finds_nothing_in_a_header_that_does_not_walk(self) -> None:
        hash_field = b"\x3a\x20" + bytes(32)
        for body in (_KEY_RUNS_OFF, _VALUE_RUNS_OFF, _LENGTH_RUNS_OFF,
                     _GROUP_WIRE + hash_field,
                     b"\x3a\x10" + bytes(16)):          # field 7, not 32 long
            art = _atom(263, body)
            assert sha256_offset(art) is None, body
            assert seal(art) == art, body

    def test_an_atom_body_is_found_only_through_frames_that_walk(self) -> None:
        slot = _atom(257, _SLOT_BODY)
        assert atom_body_offset(slot, 257) == len(slot) - len(_SLOT_BODY)
        for dsc in (b"\x0b" + slot,                 # no frame
                    b"\x0a\x80",                    # its length runs off
                    b"\x0a\x01\x80",                # the atom's key does
                    b"\x0a\x02\x0a\x80"):           # the body's length does
            assert atom_body_offset(dsc, 257) is None, dsc

    def test_a_field_is_read_past_each_wire_type_and_not_past_a_broken_one(self) -> None:
        want = _int(2, 5)
        for before in (b"\x09" + bytes(8), b"\x0d" + bytes(4), _int(1, 300),
                       _str(1, "x")):
            body = before + want
            assert _field(body, 0, len(body), 2, 0) == 5, before
        for body in (_KEY_RUNS_OFF, _VALUE_RUNS_OFF, _LENGTH_RUNS_OFF,
                     _GROUP_WIRE + want):
            assert _field(body, 0, len(body), 2, 0) is None, body

    def test_fields_walks_a_whole_body_or_gives_none(self) -> None:
        assert _fields(b"\x0d" + bytes(4) + _str(2, "ab")) == [
            (1, 0, b""), (2, 5, b"ab")]
        for body in (_KEY_RUNS_OFF, _VALUE_RUNS_OFF, _LENGTH_RUNS_OFF,
                     _GROUP_WIRE, b"\x0a\x05ab",    # a length past the body
                     b"\x09" + bytes(3)):           # a fixed64 cut short
            assert _fields(body) is None, body

    def test_a_schema_ref_has_no_site_in_frames_that_do_not_walk(self) -> None:
        inner = _varint((257 << 3) | 2) + _varint(len(_SLOT_N)) + _SLOT_N
        loose = b"\x0a" + _varint(len(inner) + 1) + inner + b"\x00"
        for dsc in (b"\x0b", b"\x0a\x80", b"\x0a\x01\x80", b"\x0a\x02\x0a\x80",
                    loose,                          # the body does not fill it
                    _atom(257, _GROUP_WIRE)):       # a Slot that does not walk
            assert add_slot_schema_ref(_HEADER + dsc, "S", "n", "S") is None, dsc

    def test_each_action_edit_without_its_site(self) -> None:
        # Fails on: an edit that reports success on what it could not edit: a
        # call action whose `expr` is no call, a nest with no `expr`, a node
        # whose body does not walk, a path whose last field is absent, and a
        # SchemaDef with no lifecycle atom before it to start its group.
        literal = seal(_HEADER + _term("r", _msg(2, _LIT_INT)))
        assert _tampered(literal, {"drop_call_operand": "r"}) is None
        no_expr = seal(_HEADER + _term("r", b""))
        assert _tampered(no_expr, {"nest_action_expr":
                                   {"rule": "r", "levels": 1}}) is None
        broken = seal(_HEADER + _atom(268, _int(1, 5) + _GROUP_WIRE))
        assert _tampered(broken, _set(5, [2], "x")) is None
        art = seal(_HEADER + _atom(268, _ALPHA))
        assert _tampered(art, _set(5, [3, 0, 9], None)) is None
        no_lifecycle = seal(_HEADER + _atom(256, _str(1, "A")))
        assert _tampered(no_lifecycle, {"drop_schema_group": "A"}) is None

    def test_the_capability_edits_need_a_header_that_walks_and_a_known_op(self) -> None:
        caps = _caps_header(bytes([4, 6, 8]))
        assert capabilities_edited(_atom(257, _SLOT_BODY) + caps,
                                   "duplicate_capability", 0) is None
        broken = _atom(263, b"\x3a\x20" + bytes(32) + _GROUP_WIRE)
        assert capabilities_edited(broken, "swap_capabilities", 0) is None
        assert capabilities_edited(caps, "reverse_capabilities", 0) is None
        assert capabilities_edited(caps, "swap_capabilities", 0) is not None


# @spec [RCTS.1.2.18]
class TestStreamWalksStopWhereTheBytesDoNot:
    """`stream_edit`'s walks on the same octets ([RCTS.1.2.18]): a
    `replay_refused` mutation made through a frame or a field its walk could
    not read would hand the replayer something other than the alteration it
    names, and a refusal of that would pass for the runtime's."""

    _SLOT = _atom(257, _SLOT_BODY)

    def test_atoms_keeps_what_came_before_a_frame_that_does_not_walk(self) -> None:
        good = atoms(self._SLOT)
        assert len(good) == 1
        for bad in (b"\x0a\x80",                    # its length runs off
                    b"\x0a\x01\x80",                # the atom's key does
                    b"\x0a\x01\x08",                # the key is no wire type 2
                    b"\x0a\x02\x0a\x80",            # the body's length runs off
                    b"\x0a\x03\x0a\x05a"):          # the body overruns the frame
            assert atoms(self._SLOT + bad) == good, bad

    def test_frames_is_none_unless_every_frame_walks_to_the_end(self) -> None:
        assert frames(self._SLOT) is not None
        inner = _varint((257 << 3) | 2) + _varint(len(_SLOT_BODY)) + _SLOT_BODY
        loose = b"\x0a" + _varint(len(inner) + 1) + inner + b"\x00"
        for bad in (b"\x0b", b"\x0a\x80", b"\x0a\x01\x80", b"\x0a\x01\x08",
                    b"\x0a\x02\x0a\x80", loose):
            assert frames(self._SLOT + bad) is None, bad

    def test_a_varint_field_is_found_past_each_wire_type_and_no_broken_one(self) -> None:
        want = _int(2, 5)
        for before in (b"\x09" + bytes(8), b"\x0d" + bytes(4), _int(1, 300),
                       _str(1, "x")):
            body = before + want
            assert varint_field_offset(body, 0, len(body), 2) == len(body) - 1, \
                before
        for body in (_KEY_RUNS_OFF, _VALUE_RUNS_OFF, _LENGTH_RUNS_OFF,
                     _GROUP_WIRE + want):
            assert varint_field_offset(body, 0, len(body), 2) is None, body

    def test_a_string_field_is_found_past_each_wire_type_and_no_broken_one(self) -> None:
        want = _str(2, "ab")
        for before in (b"\x09" + bytes(8), b"\x0d" + bytes(4), _int(1, 300)):
            body = before + want
            assert string_span(body, 0, len(body), 2) == (len(body) - 2,
                                                          len(body)), before
        for body in (_KEY_RUNS_OFF, _VALUE_RUNS_OFF, _LENGTH_RUNS_OFF,
                     _GROUP_WIRE + want):
            assert string_span(body, 0, len(body), 2) is None, body

    def test_a_fixed64_field_is_found_past_each_wire_type_and_no_broken_one(self) -> None:
        # `float_nan` writes its bits where `first_fixed64` points. Each field
        # before the double carries an octet 0x09, the key of a fixed64, in
        # its value. Fails on: a walk that reads a varint's, a string's or a
        # fixed32's value as a key, so it points inside that field; or one
        # that walks on past a key or a value that runs off, or a wire type
        # it cannot step over.
        want = b"\x11" + bytes(range(1, 9))
        for before in (_int(1, 9), _str(1, "\t"), b"\x0d\x09\x00\x00\x00"):
            body = before + want
            assert first_fixed64(body, 0, len(body)) == len(body) - 8, before
        for body in (_KEY_RUNS_OFF, _VALUE_RUNS_OFF, _LENGTH_RUNS_OFF,
                     _GROUP_WIRE + want, b"\x0c" + want, b"\x0e" + want,
                     b"\x0f" + want):
            assert first_fixed64(body, 0, len(body)) is None, body

    def test_a_fixed64_is_found_within_its_body_only(self) -> None:
        # Fails on: a walk that reads past `end` or starts before `start`,
        # so it takes octets of a neighbouring message for the double; or
        # one that answers for a body with no fixed64.
        want = b"\x11" + bytes(range(1, 9))
        assert first_fixed64(want, 0, len(want)) == 1
        assert first_fixed64(want + b"\x00", 0, len(want) - 1) is None
        lead = b"\x11" + bytes(8)
        assert first_fixed64(lead + want, len(lead), len(lead) + len(want)) \
            == len(lead) + 1
        body = _int(1, 5) + _str(2, "ab")
        assert first_fixed64(body + want, 0, len(body)) is None

    def test_unknown_capability_walks_the_header_or_has_no_site(self) -> None:
        caps = _msg(16, bytes([4, 6]))
        for before in (b"\x09" + bytes(8), b"\x0d" + bytes(4)):
            header = _atom(258, before + caps)
            out = mutate(header, {"op": "unknown_capability"})
            assert out is not None and _diff(header, out) == [len(header) - 2], \
                before
        for body in (_KEY_RUNS_OFF, _VALUE_RUNS_OFF, _LENGTH_RUNS_OFF,
                     _GROUP_WIRE + caps):
            assert mutate(_atom(258, body), {"op": "unknown_capability"}) is None, \
                body

    def test_offset_timetags_walks_past_each_wire_type_or_gives_none(self) -> None:
        # A RuleFireAnnotation (261) whose `timetag` (field 6) follows a
        # fixed64 or a fixed32; then bodies that do not walk.
        for before in (b"\x09" + bytes(8), b"\x0d" + bytes(4)):
            stream = _atom(261, before + _int(6, 5))
            assert offset_timetags(stream, 1) == _atom(261, before + _int(6, 6))
        for body in (_KEY_RUNS_OFF, b"\x30\x80", _LENGTH_RUNS_OFF,
                     _GROUP_WIRE + _int(6, 5), b"\x12\x05ab" + _int(6, 5)):
            assert offset_timetags(_atom(261, body), 1) is None, body

    def test_each_mutation_without_its_site(self) -> None:
        # Fails on: a mutation that reports an edit it did not make: firings
        # whose second annotation writes no `timetag`, a seed moved in a
        # recording that does not walk to its end, and a name or an atom
        # that is not a string.
        unwritten = _note(5) + _atom(261, _str(2, "r"))
        assert mutate(unwritten, {"op": "merge_timetags",
                                  "firings": [0, 1]}) is None
        tail = _atom(6, _str(1, "a")) + _atom(3, _int(1, 5)) + b"\x00"
        assert mutate(tail, {"op": "seed_after_event"}) is None
        assert mutate(_STREAM, {"op": "rename_schema", "from": 1,
                                "to": "Trih"}) is None
        assert mutate(_STREAM + _atom(325, _int(7, 1)),
                      {"op": "drop_fault", "atom": 325}) is None
