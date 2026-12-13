/*
 * SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
 * SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
 *
 * Where a Float operand comes from, and that none of them is a signalling NaN
 * ([NDET.1.4]'s admission scope; Alloy 6).
 *
 * NORMATIVE COMPANION, named and tagged as kleene_logic.als describes: every
 * element is <lowercased-clause-id>__<tag>, with the clause repeated above it.
 *
 * WHY. [NDET.1.4] has an admission judge each operation on every operand DS
 * can present to it, and names two kinds of operand DS cannot present: one
 * that no source the language admits produces, "as no source produces a
 * signalling NaN", and one the engine must refuse before the operation. The
 * release build leaves an operand out of an admission only where it shows
 * that no such operand reaches the operation, and it leaves the signalling
 * NaN out (libds's `fma` and glibc's `rint` return it unquieted). This model
 * is the first kind's claim, derived from the clauses that gate each source:
 * NO FLOAT VALUE EITHER RUNTIME COMPUTES ON IS A SIGNALLING NaN.
 *
 * THE SOURCES. A Float operand is a value a Float operation takes, and it
 * came into the runtime by one of the paths the spec names:
 *   - a value stored by a host assert, a call argument or a `FactExternal`
 *     ([LEXP.4.2]: NaN is refused on every path into a slot,
 *     `DS_ERR_NAN_REJECTED`; [RFCS.23.2]'s `Arg` reaches the same refusal);
 *   - a `Float` field of a recorded fact body ([RFCS.6.3]: a reader refuses
 *     with `DS_ERR_PARSE` a body in which such a field's 64 bits are a NaN,
 *     of any payload, and reads the field as no other value, so the body
 *     reaches no assert);
 *   - a number a host hands a slot's unit conversion, which computes on it
 *     and stores it nowhere ([NFCT.1.4.6]: `ds_schema_slot_to_stored` and
 *     `ds_schema_slot_from_stored` refuse a NaN with `DS_ERR_NAN_REJECTED`
 *     before the conversion is evaluated);
 *   - `String :: Float?` ([LCST.4.5.8]: a NaN spelling is `null`, and the
 *     accepted spellings denote a finite value or an infinity);
 *   - a float a `Json` value holds ([LGRA.5.8.10]: finite wherever the value
 *     comes into being -- JSON text, where a literal past the largest double
 *     is malformed and RFC 8259 has no NaN token; a host call that builds
 *     one, refused with `DS_ERR_JSON_NONFINITE`; a rule);
 *   - the result of a Float operation ([LDET.3.6.2]: an IEEE result, an
 *     infinity or a NaN included; IEEE 754 §6.2 gives such a result as a
 *     QUIET NaN whenever no operand is signalling, and a conversion from an
 *     Int, a Duration or a Time is finite);
 *   - a `double` field of the artefact: an `AlphaLiteral.float_val`, an
 *     `Expr.lit_float`, a slot's `tolerance`, a `TestSlotLiteral.f_val`
 *     ([RDSC.9.10]: a loader refuses an artefact that holds a NaN, of any
 *     payload, in any of them, with `DS_ERR_DSC_SEMANTIC`; an infinity is
 *     not refused. A conforming compiler writes none in any case, `nan`
 *     being `DS_VALIDATE_NAN_VALUE` in every value position, [LEXP.4.2]).
 *
 * WHAT IS CHECKED. That under those clauses no operand is a signalling NaN,
 * however it was derived (`ndet_1_4__no_signalling_operand`), and that
 * nothing stronger is claimed: a quiet NaN is a Float an expression may
 * compute and flow on ([LDET.3.6.2]), and the model admits it
 * (`probe__quiet_nan_flows`). And that each clause is needed: the TEETH.
 *
 * THE ARTEFACT'S FIELDS. [RDSC.9.10] has a loader refuse an artefact holding a
 * NaN in a `double` field, a cheap structural need of [RDSC.9.9]'s kind. The
 * refusal is a clause here like the others, and the claim holds on the spec
 * alone; `rdsc_9_10__dropped_admits_signalling` runs the model without it.
 * Whether each loader refuses is a fact about the code; this model is of the
 * spec.
 *
 * THE RECORDED BODY. [RFCS.6.3]'s refusal at the read is the one gate the
 * model draws for a recorded fact body. A reader that handed such a value on
 * would make the recorded assert again ([LFST.9.2]) and meet [LEXP.4.2]'s
 * refusal at the slot; the model draws one gate for each source and not that
 * second one. So `rfcs_6_3__dropped_admits_signalling` shows that the check
 * rests on the read's refusal, and not that the spec has no other.
 *
 * WHAT IT DOES NOT CHECK. [NDET.1.4]'s second kind of operand, one the engine
 * refuses before the operation, as it refuses a `Float` with no `Int` before
 * converting it ([LCST.4.5.4], [LEXP.3.2.1]): a refusal at an operation and
 * not a property of the sources, and float_to_int.als's. That the code has
 * no other entry for bits into a double: that is a census of the code,
 * mapping every such site of both runtimes to one of these sources and
 * failing on an unmapped one; this model reads no code. That CORE-MATH and
 * musl's `fma` build no NaN from a bit pattern: read, not checked (no `nans`
 * constructor and no signalling pattern in the pinned sources). That
 * negation, which IEEE 754 §5.5.1 treats as a copy and which keeps a
 * signalling NaN signalling, ever meets one: it cannot, by this model, since
 * no source hands it one.
 *
 * THE MODEL'S OWN PREMISE. A derivation is finite: an operand is computed
 * from operands that came before it (`ldet_3_6_2__derivations`). No clause
 * says so, and the claim needs it: every clause below holds of a ring of
 * operations, each a signalling NaN on the strength of the one before it.
 *
 * TEETH, run with the check. Each clause is a predicate, the check assumes
 * them all (`ndet_1_4__admitted_sources`), and for each clause a `run` assumes
 * the others and must find a signalling operand at every source that clause
 * gates:
 *   lexp_4_2__dropped_admits_signalling     a host assert, a call argument,
 *                                           a `FactExternal`;
 *   rfcs_6_3__dropped_admits_signalling     a recorded fact body's field;
 *   nfct_1_4_6__dropped_admits_signalling   a host's number at a conversion;
 *   lcst_4_5_8__dropped_admits_signalling   a parsed text;
 *   lgra_5_8_10__dropped_admits_signalling  a `Json` float;
 *   ldet_3_6_2__dropped_admits_signalling   the result of an operation none
 *                                           of whose operands is signalling;
 *   rdsc_9_10__dropped_admits_signalling    an artefact's `double` field.
 * RunAlloy fails a `run` that has no instance. So the check is not green for
 * want of a signalling NaN to find, and a clause that stops being needed --
 * another having come to gate its source, or the vocabulary to exclude the
 * class -- fails its run.
 */
module ds/float_sources

// ── vocabulary ───────────────────────────────────────────────────────────────

//@spec [LEXP.4.2]
// A Float value by its class: finite, an infinity, a quiet NaN, a signalling
// NaN. The clause keeps every NaN out of working memory and every payload;
// the two kinds are told apart here because only one of them is the
// TestFloat input class the check leaves out.
abstract sig lexp_4_2__class {}
one sig Finite, Infinite, QuietNaN, SignallingNaN extends lexp_4_2__class {}

//@spec [LEXP.4.2]
// The NaNs, of either kind.
fun lexp_4_2__nan: set lexp_4_2__class { QuietNaN + SignallingNaN }

//@spec [NDET.1.4]
// Where a Float operand came from: the paths by which bits or text become a
// Float in either runtime (the header). The stored-value paths of [LEXP.4.2]
// -- a host assert, a call argument, a `FactExternal` ([RFCS.23.2]); a `Float`
// field of a recorded fact body, read from its bits ([RFCS.6.3]); a number a
// host hands a slot's unit conversion ([NFCT.1.4.6]); `String :: Float?`
// ([LCST.4.5.8]); a float a `Json` value holds, however the value came into
// being ([LGRA.5.8.10]); the result of a Float operation, or of a conversion
// from an Int, a Duration or a Time, which has no Float operand
// ([LDET.3.6.2]); a `double` field of the artefact -- an alpha literal, an
// expression literal, a slot's tolerance, a test seed ([RDSC.9.10]).
abstract sig ndet_1_4__source {}
one sig HostAssert, CallArgument, ExternalFact, ReplayedFact, HostConversion, TextParse, JsonFloat, Operation, ArtefactLiteral extends ndet_1_4__source {}

//@spec [NDET.1.4]
// A Float operand: a value a Float operation computes on, with its source,
// its class, and, for the result of an operation, the operands it was
// computed from.
sig ndet_1_4__operand {
  source: one ndet_1_4__source,
  class: one lexp_4_2__class,
  inputs: set ndet_1_4__operand
}

//@spec [LDET.3.6.2]
// Only an operation's result has inputs, and a derivation is finite: no
// operand is among its own inputs' inputs.
fact ldet_3_6_2__derivations {
  all o: ndet_1_4__operand | o.source != Operation implies no o.inputs
  no o: ndet_1_4__operand | o in o.^inputs
}

// ── the clauses, one predicate each ──────────────────────────────────────────
// Predicates and not facts, so that each can be left out: the teeth at the
// foot run the model without each in turn.

//@spec [LEXP.4.2]
// The sources the clause's refusal gates: the paths into a slot, and the call
// argument.
fun lexp_4_2__slot_paths: set ndet_1_4__source {
  HostAssert + CallArgument + ExternalFact
}

//@spec [LEXP.4.2]
// "NaN must never enter working memory ... what is refused is storing one in
// a slot, on every path into one": a host assert (`DS_ERR_NAN_REJECTED`), a
// call argument ("refuses the call with `DS_ERR_NAN_REJECTED`"), and a
// `FactExternal`, which reaches the same refusal.
pred lexp_4_2__slot_paths_refuse_nan {
  all o: ndet_1_4__operand |
    o.source in lexp_4_2__slot_paths implies o.class not in lexp_4_2__nan
}

//@spec [RFCS.6.3]
// "A `Float` field holds no NaN. A reader must refuse with `DS_ERR_PARSE` a
// body in which a `Float` field's 64 bits are a NaN, of any payload, quiet or
// signalling ... It must not read such a field as another value. An infinity
// is not refused": an operand from a recorded fact body's field is finite or
// an infinity. The body is refused at the read and reaches no assert, so the
// gate of this source is the read and not [LEXP.4.2]'s slot. The refusal's
// code is not modelled.
pred rfcs_6_3__reader_refuses_nan {
  all o: ndet_1_4__operand | o.source = ReplayedFact implies o.class not in lexp_4_2__nan
}

//@spec [NFCT.1.4.6]
// "the value is a NaN" is `DS_ERR_NAN_REJECTED`, a row before the
// conversion's own, and each call "must return the status of the first of
// these that holds": a NaN a host hands `ds_schema_slot_to_stored` or
// `ds_schema_slot_from_stored` is refused before the slot's conversion
// computes on it. The number is stored in no slot, which is why [LEXP.4.2]'s
// refusal does not reach it.
pred nfct_1_4_6__conversion_refuses_nan {
  all o: ndet_1_4__operand | o.source = HostConversion implies o.class not in lexp_4_2__nan
}

//@spec [LCST.4.5.8]
// The accepted spellings denote a finite value or `inf`; "a NaN spelling" is
// among the strings that yield `null`, which is no Float operand.
pred lcst_4_5_8__parse_yields_no_nan {
  all o: ndet_1_4__operand | o.source = TextParse implies o.class not in lexp_4_2__nan
}

//@spec [LGRA.5.8.10]
// "A `Json` float is finite", "wherever a `Json` value comes into being": in
// JSON text a literal past the largest double is malformed and RFC 8259
// spells no NaN, a host call that would build a non-finite one is refused,
// and a rule builds none.
pred lgra_5_8_10__json_float_is_finite {
  all o: ndet_1_4__operand | o.source = JsonFloat implies o.class = Finite
}

//@spec [LDET.3.6.2]
// An IEEE result, "an infinity or a NaN" included, "returns it, and none
// traps": IEEE 754 §6.2 delivers a QUIET NaN from an operation whose operands
// are not signalling, and a conversion from an integer is finite. Negation,
// a copy operation, keeps a signalling NaN; with no signalling input it
// keeps none.
pred ldet_3_6_2__results_are_quiet {
  all o: ndet_1_4__operand |
    (o.source = Operation and SignallingNaN not in o.inputs.class)
      implies o.class != SignallingNaN
}

//@spec [RDSC.9.10]
// "A loader must refuse with `DS_ERR_DSC_SEMANTIC` an artefact that holds a
// NaN, of any payload, quiet or signalling, in a `double` field of an atom it
// decodes ... An infinity is not refused": an operand from an artefact's
// `double` field is finite or an infinity. The four fields are one source
// here; which field, and the refusal's code, are not modelled.
pred rdsc_9_10__loader_refuses_nan {
  all o: ndet_1_4__operand | o.source = ArtefactLiteral implies o.class not in lexp_4_2__nan
}

//@spec [NDET.1.4]
// "No source the language admits produces" one: the sources as the language
// admits them, each under its own clause. A clause added here is added to
// every `__dropped_admits_signalling` run but its own.
pred ndet_1_4__admitted_sources {
  lexp_4_2__slot_paths_refuse_nan and rfcs_6_3__reader_refuses_nan
    and nfct_1_4_6__conversion_refuses_nan
    and lcst_4_5_8__parse_yields_no_nan and lgra_5_8_10__json_float_is_finite
    and ldet_3_6_2__results_are_quiet and rdsc_9_10__loader_refuses_nan
}

// ── consistency ──────────────────────────────────────────────────────────────

//@probe
// The clauses admit an instance in which every source hands over an operand
// and an operation derives from two of them.
run probe__every_source {
  ndet_1_4__admitted_sources
  ndet_1_4__source in ndet_1_4__operand.source
  some o: ndet_1_4__operand | o.source = Operation and #o.inputs = 2
} for 10

//@probe
// A quiet NaN is a Float an expression may compute and flow on: an operation
// on finite operands yields one, and a later operation takes it.
run probe__quiet_nan_flows {
  ndet_1_4__admitted_sources
  some disj a, b: ndet_1_4__operand |
    a.source = Operation and a.class = QuietNaN and a.inputs.class = Finite
    and b.source = Operation and a in b.inputs
} for 8

// ── the claim ────────────────────────────────────────────────────────────────

// Every source under its own clause, and no hypothesis beside them.
assert ndet_1_4__no_signalling_operand {
  ndet_1_4__admitted_sources implies no o: ndet_1_4__operand | o.class = SignallingNaN
}
//@derives [NDET.1.4]
//@derives [LEXP.4.2]
//@derives [LDET.3.6.2]
//@derives [RDSC.9.10]
check ndet_1_4__no_signalling_operand for 10

// ── teeth: each clause is needed ─────────────────────────────────────────────
// One run per clause: the others hold, and every source that clause gates
// hands over a signalling NaN. At the check's scope.

//@derives [LEXP.4.2]
// WITHOUT THE REFUSAL AT THE SLOT each stored path hands over a signalling
// NaN: "the refusal at the slot is what keeps it out", and no other clause
// gates these sources.
run lexp_4_2__dropped_admits_signalling {
  rfcs_6_3__reader_refuses_nan and nfct_1_4_6__conversion_refuses_nan
    and lcst_4_5_8__parse_yields_no_nan and lgra_5_8_10__json_float_is_finite
    and ldet_3_6_2__results_are_quiet and rdsc_9_10__loader_refuses_nan
  all s: lexp_4_2__slot_paths |
    some o: ndet_1_4__operand | o.source = s and o.class = SignallingNaN
} for 10

//@derives [RFCS.6.3]
// WITHOUT THE READER'S REFUSAL a recorded fact body's `Float` field hands over
// a signalling NaN: a reader that takes the bits as they are holds one. The
// one gate the model draws for this source (the header, THE RECORDED BODY).
run rfcs_6_3__dropped_admits_signalling {
  lexp_4_2__slot_paths_refuse_nan and nfct_1_4_6__conversion_refuses_nan
    and lcst_4_5_8__parse_yields_no_nan and lgra_5_8_10__json_float_is_finite
    and ldet_3_6_2__results_are_quiet and rdsc_9_10__loader_refuses_nan
  some o: ndet_1_4__operand | o.source = ReplayedFact and o.class = SignallingNaN
} for 10

//@derives [NFCT.1.4.6]
// WITHOUT THE CONVERSION'S NaN ROW a host's number reaches the slot's
// conversion as a signalling NaN: [LEXP.4.2] gates what is stored, and this
// number is not.
run nfct_1_4_6__dropped_admits_signalling {
  lexp_4_2__slot_paths_refuse_nan and rfcs_6_3__reader_refuses_nan
    and lcst_4_5_8__parse_yields_no_nan and lgra_5_8_10__json_float_is_finite
    and ldet_3_6_2__results_are_quiet and rdsc_9_10__loader_refuses_nan
  some o: ndet_1_4__operand | o.source = HostConversion and o.class = SignallingNaN
} for 10

//@derives [LCST.4.5.8]
// WITHOUT `null` FOR A NaN SPELLING nothing keeps the parse from handing over
// a signalling NaN.
run lcst_4_5_8__dropped_admits_signalling {
  lexp_4_2__slot_paths_refuse_nan and rfcs_6_3__reader_refuses_nan
    and nfct_1_4_6__conversion_refuses_nan and lgra_5_8_10__json_float_is_finite
    and ldet_3_6_2__results_are_quiet and rdsc_9_10__loader_refuses_nan
  some o: ndet_1_4__operand | o.source = TextParse and o.class = SignallingNaN
} for 10

//@derives [LGRA.5.8.10]
// WITHOUT THE FINITE `Json` FLOAT nothing keeps a `Json` value from handing
// over a signalling NaN.
run lgra_5_8_10__dropped_admits_signalling {
  lexp_4_2__slot_paths_refuse_nan and rfcs_6_3__reader_refuses_nan
    and nfct_1_4_6__conversion_refuses_nan and lcst_4_5_8__parse_yields_no_nan
    and ldet_3_6_2__results_are_quiet and rdsc_9_10__loader_refuses_nan
  some o: ndet_1_4__operand | o.source = JsonFloat and o.class = SignallingNaN
} for 10

//@derives [LDET.3.6.2]
// WITHOUT THE QUIET RESULT an operation none of whose operands is signalling
// yields a signalling NaN: the sources' clauses do not keep an operation from
// making one.
run ldet_3_6_2__dropped_admits_signalling {
  lexp_4_2__slot_paths_refuse_nan and rfcs_6_3__reader_refuses_nan
    and nfct_1_4_6__conversion_refuses_nan and lcst_4_5_8__parse_yields_no_nan
    and lgra_5_8_10__json_float_is_finite and rdsc_9_10__loader_refuses_nan
  some o: ndet_1_4__operand |
    o.source = Operation and o.class = SignallingNaN and SignallingNaN not in o.inputs.class
} for 10

//@derives [RDSC.9.10]
// WITHOUT THE LOADER'S REFUSAL an artefact's `double` field hands over a
// signalling NaN: a runtime that takes the bits as they are computes on one.
run rdsc_9_10__dropped_admits_signalling {
  lexp_4_2__slot_paths_refuse_nan and rfcs_6_3__reader_refuses_nan
    and nfct_1_4_6__conversion_refuses_nan and lcst_4_5_8__parse_yields_no_nan
    and lgra_5_8_10__json_float_is_finite and ldet_3_6_2__results_are_quiet
  some o: ndet_1_4__operand | o.source = ArtefactLiteral and o.class = SignallingNaN
} for 10
