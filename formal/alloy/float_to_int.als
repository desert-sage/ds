/*
 * SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
 * SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
 *
 * Where the language turns a Float into an Int, and that no Float without an
 * Int is ever converted ([NDET.1.4]'s admission scope; Alloy 6).
 *
 * NORMATIVE COMPANION, named and tagged as kleene_logic.als describes: every
 * element is <lowercased-clause-id>__<tag>, with the clause repeated above it.
 *
 * WHY. [NDET.1.4] has an admission judge each operation on every operand DS
 * can present to it, and names two kinds of operand DS cannot present. The
 * first, one no source produces, is float_sources.als's. This model is the
 * second kind's claim, for the one operation the clause names it of: an
 * operand the engine must refuse before the operation, as it refuses a Float
 * with no Int before converting it to Int. The release build leaves the
 * conversion of such a value out of an admission (C leaves it undefined), and
 * may only where none reaches the operation. Derived from the clauses that
 * govern each place the language converts:
 * NO CONSTRUCT OF THE LANGUAGE CONVERTS A FLOAT THAT HAS NO INT.
 *
 * A FLOAT WITH AN INT. One vocabulary serves every construct, though the
 * cast and `math.trunc` truncate, `math.floor` and `math.ceil` round one
 * way, and `round`, the `Duration` rows and the cast into integer storage
 * round to nearest, ties to even. A binary64 value of magnitude 2^52 or more
 * is a whole number, so near either end of the Int range each of those
 * roundings is the identity, and the Floats with an Int are the same under
 * all of them: the finite values from -2^63 up to, and not including, 2^63. Every other Float has none: a finite one outside that
 * range, an infinity, a NaN. That is also the line the release's TestFloat
 * subject draws when it leaves an operand out of `f64_to_i64`.
 *
 * THE CONSTRUCTS. The places a rule, a declaration or a host's call has the
 * engine make an Int, or an Int-stored value, from a Float:
 *   - the `Float :: Int` cast ([LCST.4.5.2]: the truncation where it is an
 *     Int, a trap for every other value);
 *   - `round`, `math.floor`, `math.ceil` and `math.trunc` of a Float
 *     ([LEXP.3.2.1]: a trap where the result is outside Int or the argument
 *     is not finite), over a dimensioned value too, which lowers through
 *     the same builtin ([RLOW.6.1.9]);
 *   - a `Duration` scaled by a Float, the four rows of [LTIM.4.1.1]: the
 *     Float operation over the nanoseconds, rounded, and a fault where that
 *     result is not finite or is outside Int;
 *   - a `Duration?` series read, `mean`, `median`, `stdev`, `pstdev` and
 *     `pXX` over a slot of the `time` dimension ([LSER.17.2]: it rounds as
 *     a `Duration` scaled by a Float does);
 *   - a tier-2 unit of an integer-stored dimension, whose conversion is a
 *     Float expression cast into the storage: a number asserted into the
 *     unit ([RLOW.6.1.10]), a quantity delivered to a kwarg in it
 *     ([RLOW.7.3.9]), a rounding in it ([RLOW.6.1.9]). The cast is
 *     [LUNI.7.2]'s: a value that is not finite, or whose rounding lies
 *     outside Int, has no result, and the engine raises and stores nothing;
 *   - a `unit formula` whose result lands in integer storage ([LUNI.7.2]:
 *     the same cast at the formula's end, and the same refusal);
 *   - a Float that carries an integer-stored dimension landing in a field of
 *     that dimension, as a `data` quantity scaled by a Float does when a
 *     rule writes it to a slot ([LUNI.8.3], [LEXP.7.3]; [LUNI.7.2]: the same
 *     cast, and the same refusal). A `Duration` is rounded where it is
 *     scaled, by its own row;
 *   - a host's call on a slot's conversion ([NFCT.1.4.6]:
 *     `ds_schema_slot_to_stored` and `ds_schema_slot_from_stored` evaluate
 *     what a rule would, and report a fault of its evaluation as a status).
 *
 * WHAT IS CHECKED. That under those clauses no construct converts a Float
 * with no Int (`ndet_1_4__no_float_without_an_int_is_converted`), over every
 * engine the clauses admit: the model is finite and the check exhaustive.
 * Four of the clauses refuse where they stand, [LUNI.7.2] at three constructs.
 * Two constructs are refused by reference: the series read through
 * [LSER.17.2]'s to [LTIM.4.1.1], the host's call through [NFCT.1.4.6]'s to a
 * rule's evaluation. And that nothing stronger is claimed: every construct
 * may convert a Float that has an Int
 * (`probe__every_construct_converts_a_float_with_an_int`). And that each
 * clause is needed: the TEETH.
 *
 * WHAT IT DOES NOT CHECK. What a refusal is: a `ComputationError` that
 * abandons the activation, or for a host's call a status, is one answer
 * here. What becomes of a Float that has an Int: the rounding each construct
 * applies and a `Duration`'s saturation at zero ([LTIM.1.3.1]) are not
 * modelled, and the model lets every construct convert one. A tier-1 unit
 * of an integer-stored dimension, whose conversion is `Int` arithmetic and
 * makes no Int from a Float ([RLOW.6.1.10], [RLOW.7.3.9], [LADP.8.5.3]).
 * [LUNI.13.5]'s rounding of a currency intermediate, which is deferred and
 * binds nothing. That the code converts nowhere else: that is the release's
 * census of every floating-to-integer conversion an archive compiles, each
 * declared in range, and it reads C conversions, not this model.
 *
 * THE MODEL'S OWN PREMISE. The constructs above are the language's whole
 * set. No clause enumerates them; the list is read from the conversion
 * table ([LCST.4.5.2]), the builtins ([LEXP.3.2]), the `Duration` rows
 * ([LTIM.4.1.1]), the series matrix ([LSER.17.2]), the unit system's
 * storage cast ([LUNI.7.2]), which a Float landing in a field meets and in
 * which a tier-2 unit's conversion and a `unit formula` end, and the host's
 * conversion calls ([NFCT.1.4.6]). A construct added to the language without
 * a clause that refuses is added here, and the check then fails for it.
 *
 * TEETH, run with the check. Each clause is a predicate. The check assumes
 * all six (`ndet_1_4__refusals`), and for each a `run` assumes the other
 * five and must find every class of Float with no Int converted, at every
 * construct that clause gates:
 *   lcst_4_5_2__dropped_converts_without_an_int   the cast;
 *   lexp_3_2_1__dropped_converts_without_an_int   a rounding builtin;
 *   ltim_4_1_1__dropped_converts_without_an_int   a `Duration` scaled by a
 *                                                 Float, and the series
 *                                                 read that rounds as it;
 *   lser_17_2__dropped_converts_without_an_int    the series read alone;
 *   luni_7_2__dropped_converts_without_an_int     a tier-2 unit, a `unit
 *                                                 formula`, a Float landing
 *                                                 in a field, and the
 *                                                 host's call on a unit;
 *   nfct_1_4_6__dropped_converts_without_an_int   the host's call alone.
 * RunAlloy fails a `run` that has no instance. So the check is not green for
 * want of a conversion to find, and a clause that stops being needed --
 * another having come to gate its construct -- fails its run.
 */
module ds/float_to_int

// ── vocabulary ───────────────────────────────────────────────────────────────

//@spec [LCST.4.5.2]
// A Float as a conversion to Int sees it. The `Float -> Int` row's two arms:
// a value whose integral part is an Int, and any other -- finite and outside
// Int, an infinity, a NaN an expression computed.
abstract sig lcst_4_5_2__class {}
one sig WithInt, OutsideInt, Infinite, NaN extends lcst_4_5_2__class {}

//@spec [LCST.4.5.2]
// The row's "any other": the Floats with no Int.
fun lcst_4_5_2__without_int: set lcst_4_5_2__class { OutsideInt + Infinite + NaN }

//@spec [NDET.1.4]
// Where the language turns a Float into an Int or an Int-stored value (the
// header): the cast; a rounding builtin; a `Duration` scaled by a Float; a
// `Duration?` series read; a tier-2 unit of an integer-stored dimension; a
// `unit formula` into integer storage; a Float of an integer-stored
// dimension landing in a field; a host's call on a slot's conversion.
abstract sig ndet_1_4__construct {}
one sig CastToInt, RoundingBuiltin, DurationByFloat, DurationRead, IntegerStoredUnit, FormulaIntoIntegerStorage, FloatIntoIntegerStoredField, HostConversion extends ndet_1_4__construct {}

//@spec [NDET.1.4]
// What the engine does with a Float at such a construct: the operation, or
// the refusal before it.
abstract sig ndet_1_4__answer {}
one sig Converted, Refused extends ndet_1_4__answer {}

//@spec [NDET.1.4]
// An engine: its answer at each construct for each class of Float.
one sig ndet_1_4__engine {
  answers: ndet_1_4__construct -> lcst_4_5_2__class -> ndet_1_4__answer
}

//@spec [NDET.1.4]
// The refusal comes before the operation and in place of it: at a construct,
// a Float is converted or refused, and never both.
fact ndet_1_4__one_answer {
  all k: ndet_1_4__construct, c: lcst_4_5_2__class | one ndet_1_4__engine.answers[k][c]
}

//@spec [NDET.1.4]
// The operands a construct presents to the conversion: the classes of Float
// it converts.
fun ndet_1_4__converts[k: ndet_1_4__construct]: set lcst_4_5_2__class {
  { c: lcst_4_5_2__class | ndet_1_4__engine.answers[k][c] = Converted }
}

// ── the clauses, one predicate each ──────────────────────────────────────────
// Predicates and not facts, so that each can be left out: the teeth at the
// foot run the model without each in turn.

//@spec [LCST.4.5.2]
// The `Float -> Int` row, both arms: a value whose truncation is an Int
// converts to it, and every other is a hard runtime trap.
pred lcst_4_5_2__cast_converts_what_has_an_int {
  ndet_1_4__converts[CastToInt] = WithInt
}

//@spec [LEXP.3.2.1]
// A rounding whose result is outside Int, or whose argument is not finite,
// raises; the engine does not wrap, saturate or answer what the host's
// conversion gives.
pred lexp_3_2_1__rounding_refuses_without_an_int {
  no ndet_1_4__converts[RoundingBuiltin] & lcst_4_5_2__without_int
}

//@spec [LTIM.4.1.1]
// A `Duration`-valued row with a Float operand rounds the Float operation's
// result to whole nanoseconds, and a result that is not finite, or is
// outside Int, raises.
pred ltim_4_1_1__float_row_refuses_without_an_int {
  no ndet_1_4__converts[DurationByFloat] & lcst_4_5_2__without_int
}

//@spec [LSER.17.2]
// A `Duration?` read computes a Float, and the result rounds as a `Duration`
// scaled by a Float does: the read answers as that row answers. The clause
// states no refusal of its own.
pred lser_17_2__read_rounds_as_a_float_row {
  ndet_1_4__engine.answers[DurationRead] = ndet_1_4__engine.answers[DurationByFloat]
}

//@spec [LUNI.7.2]
// The cast of a Float into integer storage is `round`'s, and a value that is
// not finite, or whose rounding lies outside Int, has no result: the engine
// raises and stores nothing. The clause states it of a Float landing in a
// field of an integer-stored dimension and of a `unit formula` whose result
// is destined for such storage, and a tier-2 unit's conversion ends in the
// same cast. How the engine raises is [LEXP.3.2.1]'s, and not modelled.
pred luni_7_2__storage_cast_refuses_without_an_int {
  no ndet_1_4__converts[IntegerStoredUnit] & lcst_4_5_2__without_int
    and no ndet_1_4__converts[FormulaIntoIntegerStorage] & lcst_4_5_2__without_int
    and no ndet_1_4__converts[FloatIntoIntegerStoredField] & lcst_4_5_2__without_int
}

//@spec [NFCT.1.4.6]
// Each call computes what the slot's conversion computes in a rule, writes
// its result only on success, and reports a fault a rule's evaluation would
// raise as a status: where the conversion reaches the storage cast, the call
// answers as the unit answers. The clause states no refusal of its own.
pred nfct_1_4_6__host_call_answers_as_a_rule_would {
  ndet_1_4__engine.answers[HostConversion] = ndet_1_4__engine.answers[IntegerStoredUnit]
}

//@spec [NDET.1.4]
// The engine refuses "before the operation" at every construct: each under
// its own clause. A clause added here is added to every
// `dropped_converts_without_an_int` run but its own.
pred ndet_1_4__refusals {
  lcst_4_5_2__cast_converts_what_has_an_int
    and lexp_3_2_1__rounding_refuses_without_an_int
    and ltim_4_1_1__float_row_refuses_without_an_int
    and lser_17_2__read_rounds_as_a_float_row
    and luni_7_2__storage_cast_refuses_without_an_int
    and nfct_1_4_6__host_call_answers_as_a_rule_would
}

// ── consistency ──────────────────────────────────────────────────────────────

//@probe
// The clauses admit an engine in which every construct converts a Float that
// has an Int, and nothing else: no clause here makes a construct refuse one.
run probe__every_construct_converts_a_float_with_an_int {
  ndet_1_4__refusals
  all k: ndet_1_4__construct | ndet_1_4__converts[k] = WithInt
} for 8

// ── the claim ────────────────────────────────────────────────────────────────

// Every construct under its own clause, and no hypothesis beside them.
assert ndet_1_4__no_float_without_an_int_is_converted {
  ndet_1_4__refusals implies
    no k: ndet_1_4__construct | some ndet_1_4__converts[k] & lcst_4_5_2__without_int
}
//@derives [NDET.1.4]
check ndet_1_4__no_float_without_an_int_is_converted for 8

// ── teeth: each clause is needed ─────────────────────────────────────────────
// One run per clause: the other five hold, and every construct that clause
// gates converts every class of Float with no Int.

//@derives [LCST.4.5.2]
// WITHOUT THE ROW'S TRAP the cast converts a value with no Int: no other
// clause speaks of the cast.
run lcst_4_5_2__dropped_converts_without_an_int {
  lexp_3_2_1__rounding_refuses_without_an_int
    and ltim_4_1_1__float_row_refuses_without_an_int
    and lser_17_2__read_rounds_as_a_float_row
    and luni_7_2__storage_cast_refuses_without_an_int
    and nfct_1_4_6__host_call_answers_as_a_rule_would
  lcst_4_5_2__without_int in ndet_1_4__converts[CastToInt]
} for 8

//@derives [LEXP.3.2.1]
// WITHOUT THE ROUNDING'S TRAP a builtin converts a value with no Int: the
// cast's row is the cast's alone.
run lexp_3_2_1__dropped_converts_without_an_int {
  lcst_4_5_2__cast_converts_what_has_an_int
    and ltim_4_1_1__float_row_refuses_without_an_int
    and lser_17_2__read_rounds_as_a_float_row
    and luni_7_2__storage_cast_refuses_without_an_int
    and nfct_1_4_6__host_call_answers_as_a_rule_would
  lcst_4_5_2__without_int in ndet_1_4__converts[RoundingBuiltin]
} for 8

//@derives [LTIM.4.1.1]
// WITHOUT THE FLOAT ROW'S FAULT a `Duration` scaled by a Float converts a
// result with no Int, and so does the series read, whose only refusal is
// that row's.
run ltim_4_1_1__dropped_converts_without_an_int {
  lcst_4_5_2__cast_converts_what_has_an_int
    and lexp_3_2_1__rounding_refuses_without_an_int
    and lser_17_2__read_rounds_as_a_float_row
    and luni_7_2__storage_cast_refuses_without_an_int
    and nfct_1_4_6__host_call_answers_as_a_rule_would
  lcst_4_5_2__without_int in ndet_1_4__converts[DurationByFloat]
  lcst_4_5_2__without_int in ndet_1_4__converts[DurationRead]
} for 8

//@derives [LSER.17.2]
// WITHOUT THE READ ROUNDING AS THE ROW DOES the row still refuses, and
// nothing says what the read does with a statistic that has no Int.
run lser_17_2__dropped_converts_without_an_int {
  lcst_4_5_2__cast_converts_what_has_an_int
    and lexp_3_2_1__rounding_refuses_without_an_int
    and ltim_4_1_1__float_row_refuses_without_an_int
    and luni_7_2__storage_cast_refuses_without_an_int
    and nfct_1_4_6__host_call_answers_as_a_rule_would
  lcst_4_5_2__without_int in ndet_1_4__converts[DurationRead]
} for 8

//@derives [LUNI.7.2]
// WITHOUT THE CAST'S REFUSAL a tier-2 unit of an integer-stored dimension
// casts a Float with no Int into its storage, in a rule and in a host's call
// alike, a `unit formula` casts such a result, and so does a field that a
// Float of its dimension lands in: the rounding builtin's trap is the
// builtin's alone, and no other clause here gates the cast.
run luni_7_2__dropped_converts_without_an_int {
  lcst_4_5_2__cast_converts_what_has_an_int
    and lexp_3_2_1__rounding_refuses_without_an_int
    and ltim_4_1_1__float_row_refuses_without_an_int
    and lser_17_2__read_rounds_as_a_float_row
    and nfct_1_4_6__host_call_answers_as_a_rule_would
  lcst_4_5_2__without_int in ndet_1_4__converts[IntegerStoredUnit]
  lcst_4_5_2__without_int in ndet_1_4__converts[FormulaIntoIntegerStorage]
  lcst_4_5_2__without_int in ndet_1_4__converts[FloatIntoIntegerStoredField]
  lcst_4_5_2__without_int in ndet_1_4__converts[HostConversion]
} for 8

//@derives [NFCT.1.4.6]
// WITHOUT THE CALL ANSWERING AS A RULE WOULD the unit still refuses in a
// rule, and nothing says what the host's call does with the same value.
run nfct_1_4_6__dropped_converts_without_an_int {
  lcst_4_5_2__cast_converts_what_has_an_int
    and lexp_3_2_1__rounding_refuses_without_an_int
    and ltim_4_1_1__float_row_refuses_without_an_int
    and lser_17_2__read_rounds_as_a_float_row
    and luni_7_2__storage_cast_refuses_without_an_int
  lcst_4_5_2__without_int in ndet_1_4__converts[HostConversion]
} for 8
