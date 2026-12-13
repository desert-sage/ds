/*
 * SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
 * SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
 *
 * DS rule-graph cycle detection — compile-time acyclicity model (Alloy 6).
 *
 * NORMATIVE COMPANION. Two traceability mechanisms, both machine-checked by
 * the spec gate's crossref:
 *
 *   1. NAME. Every element is named after the spec paragraph it formalizes,
 *      exactly as the conformance suite names its tests (test_lcyc_3_2_1__<tag>):
 *      <lowercased-clause-id>__<snake_tag>. A satisfiability probe carries the
 *      `probe__` marker; enumeration members inherit their parent's clause.
 *   2. TAG. The line above each element repeats the clause in bracket form so the
 *      checker can confirm the id exists in the normative tree AND matches the name.
 *
 * THE INVARIANT. The compiler builds a rule graph — nodes are rules ([LCYC.3.2.1]),
 * an edge A->B exists when A's RHS can trigger or disable B's LHS ([LCYC.3.2.2]) —
 * and refuses every cycle inside an SCC that [LCYC.3.1.1] does not admit. This
 * model draws the EMIT edges, into positive and `no` patterns alike, at literal
 * precision; the admission, and the withdraw edges of [LCYC.3.2.2]'s fourth and
 * fifth forms, which no literal breaks, are derivation_graph.als's.
 *
 * THE BREAK IS PER PATTERN ([LCYC.6.1]). A rule carries any number of positive
 * patterns, `no` patterns and emits, so one rule may read a schema both ways. A
 * pattern is REFUTED by an emit when it tests `binding.slot == X` and the emit
 * writes the slot with a literal `Y` that `==` tells from `X`. The edge drops
 * only when the target has a positive pattern for the schema, the emit refutes
 * every one, and the target has no `no` pattern for it. `lcyc_3_3_1__graph` is
 * the edges the break keeps; the defeat edges of [LCYC.3.4.1] are among them.
 *
 * WHAT THE GRAPH MUST HOLD, read off the facts rather than the break.
 * `lcyc_6_1__can_activate` is every way a firing of A can create an activation
 * of B: the fact A emits can satisfy a positive pattern of B; it can satisfy a
 * `no` pattern of B, which then releases when the fact goes (the defeat); or it
 * can replace a fact of the same key that satisfies a `no` pattern of B with one
 * that does not ([LFAC.2.5.3]), which needs the compared slot not to be a key
 * slot. A replacement that removes a fact a positive pattern of B matched ends an
 * activation and creates none, so it is not drawn. A rule that fires without end
 * has activations created without end, each across one of these edges from a rule
 * that also fires without end, so those rules span a cycle of them; check 2 puts
 * every such edge in the graph. That argument is prose here: the model checks the
 * edges, and nothing in the lane proves the run.
 *
 * THE CHECKS.
 *   1. `lcyc_6_1__refuted_is_unsatisfiable`: refuted is exactly "no value the emit
 *      can write satisfies the pattern", the clause's "provably cannot satisfy".
 *   2. `lcyc_6_1__graph_keeps_every_activation`: every edge of
 *      `lcyc_6_1__can_activate` is in the graph. The break never drops an edge a
 *      loop can run through.
 *   3. `lcyc_6_1__spare_edges_are_key_slot`: an edge the graph keeps that no
 *      firing can activate across is an emit into a `no` pattern it refutes, on a
 *      key slot. That is what keeping the edge for a key slot costs, and all it
 *      costs; `probe__key_slot_edge_kept` shows the cost is paid.
 *   4. `lcyc_6_1__kept_iff_no_or_unrefuted`: the drop rule in its second
 *      spelling, the clause's "must keep" sentence. Transcription.
 *   5. `lcyc_3_4_1__defeat_is_a_cycle`: a defeat edge whose target reaches back to
 *      its source closes a cycle of the graph, so [LCYC.3.4.1] has a cycle to
 *      refuse. `probe__defeat_past_refuted_positive` is the case it is for: a rule
 *      reading a schema positively, refuted, and under `no`, defeated.
 *
 * BOUNDS. Scope 6 for checks 1, 2 and 4, which take no closure; 5 for checks 3
 * and 5; 4 and 3 for the probes. What the drawing leaves out, at every scope: one
 * compared slot per kind, and at most one literal test per pattern (a pattern
 * with several tests is refuted when any one is violated, which a second slot
 * draws the same way); every other conjunct of a pattern's `where`, read as
 * satisfiable; the `call`, `cache`, `latest` and `then` forms; the withdraw edges
 * (derivation_graph.als). An atom of `lcyc_6_1__literal` is a class of literals
 * `==` equates ([LCYC.6.1.2]), so the model takes that comparison as given.
 *
 * TEETH, each measured:
 *   - drop the `no` conjunct from `lcyc_6_1__dropped` (drop the edge whenever
 *     every positive pattern is refuted): checks 2, 4 and 5 fail, check 5 with
 *     the probe's shape on one rule, `A a where a.kind == "x"`,
 *     `no A b where b.kind == "y"` and an emit of `A kind: "y"`;
 *   - drop `some e.writes_lit` from `lcyc_6_1__refutes` (a value that is not a
 *     literal refutes): checks 1 and 2 fail;
 *   - drop the replacement arm from `lcyc_6_1__can_activate`: check 3 fails with
 *     an emit into a `no` pattern it refutes on a slot that is not a key slot.
 *
 * The Idris termination certificate is kind-level and keeps the edges this model
 * drops.
 */
module ds/cycle_detection

//@spec [LCYC.3.2.2]
// A fact schema/kind (the `emit X` / `X` pattern join key).
sig lcyc_3_2_2__fact_kind {}

//@spec [LCYC.6.1]
// The kinds whose compared slot is a key slot: an emit of such a kind never
// replaces a fact of its key that holds another value in the slot.
sig lcyc_6_1__key_slot in lcyc_3_2_2__fact_kind {}

//@spec [LCYC.6.1]
// A value of the compared slot: a class of literals `==` equates ([LCYC.6.1.2]).
sig lcyc_6_1__literal {}

//@spec [LCYC.6.1]
// The compared slot has a value to hold, so an emit with no literal writes one.
fact lcyc_6_1__slot_has_a_value {
  some lcyc_6_1__literal
}

//@spec [LCYC.3.2.2]
// An `X` pattern of an LHS: the kind it reads, and the literal of its
// `binding.slot == X` constraint, when it carries one.
sig lcyc_3_2_2__pattern {
  reads_kind: one lcyc_3_2_2__fact_kind,
  tests_lit:  lone lcyc_6_1__literal
}

//@spec [LCYC.3.2.2]
// An `emit X` of an RHS: the kind it writes, and the literal it writes to the
// compared slot, when it writes one. None is a value that is not a literal: an
// expression, a slot reference, an interpolated string, a default.
sig lcyc_3_2_2__emit {
  writes_kind: one lcyc_3_2_2__fact_kind,
  writes_lit:  lone lcyc_6_1__literal
}

//@spec [LCYC.3.2.1]
// A rule: its positive patterns, its `no` patterns and its emits.
sig lcyc_3_2_1__rule {
  pos:   set lcyc_3_2_2__pattern,
  neg:   set lcyc_3_2_2__pattern,
  emits: set lcyc_3_2_2__emit
}

//@spec [LCYC.6.1]
// REFUTED: the pattern tests `binding.slot == X`, and the emit writes the slot
// with a literal that `==` tells from `X`.
pred lcyc_6_1__refutes [e: lcyc_3_2_2__emit, p: lcyc_3_2_2__pattern] {
  e.writes_kind = p.reads_kind
  some e.writes_lit
  some p.tests_lit
  e.writes_lit != p.tests_lit
}

//@spec [LCYC.6.1]
// THE DROP: the target has a positive pattern for the emitted schema, the emit
// refutes every one, and the target has no `no` pattern for the schema.
pred lcyc_6_1__dropped [e: lcyc_3_2_2__emit, b: lcyc_3_2_1__rule] {
  some p: b.pos | p.reads_kind = e.writes_kind
  all p: b.pos | p.reads_kind = e.writes_kind implies lcyc_6_1__refutes[e, p]
  no p: b.neg | p.reads_kind = e.writes_kind
}

//@spec [LCYC.6.1]
// The emit edges of [LCYC.3.2.2] -- A emits a kind B has a pattern for,
// positive or under `no` -- less those the break drops.
fun lcyc_6_1__edges : lcyc_3_2_1__rule -> lcyc_3_2_1__rule {
  { a, b: lcyc_3_2_1__rule | some e: a.emits |
      e.writes_kind in (b.pos + b.neg).reads_kind and not lcyc_6_1__dropped[e, b] }
}

//@spec [LCYC.3.4.1]
// Defeat edges: A emits into a `no` pattern of B that the emit does not refute.
fun lcyc_3_4_1__disables : lcyc_3_2_1__rule -> lcyc_3_2_1__rule {
  { a, b: lcyc_3_2_1__rule | some e: a.emits, p: b.neg |
      p.reads_kind = e.writes_kind and not lcyc_6_1__refutes[e, p] }
}

//@spec [LCYC.3.3.1]
// The graph cycle detection runs over, as far as this model draws it: the emit
// edges the break keeps. The withdraw edges are derivation_graph.als's.
fun lcyc_3_3_1__graph : lcyc_3_2_1__rule -> lcyc_3_2_1__rule {
  lcyc_6_1__edges
}

//@spec [LCYC.6.1]
// A value the emit can write to the slot: its literal, or any value when it
// writes none.
pred lcyc_6_1__can_write [e: lcyc_3_2_2__emit, v: lcyc_6_1__literal] {
  some e.writes_lit implies v = e.writes_lit
}

//@spec [LCYC.6.1]
// A fact whose slot holds `v` meets the pattern's literal test; a pattern with
// none admits every value.
pred lcyc_6_1__admits [p: lcyc_3_2_2__pattern, v: lcyc_6_1__literal] {
  some p.tests_lit implies v = p.tests_lit
}

//@spec [LCYC.6.1]
// A firing of A can create an activation of B: the fact A emits can satisfy a
// pattern of B, positive or `no` (the `no` releases when the fact goes); or it
// can replace a fact of its key that satisfies a `no` pattern of B with one
// that does not ([LFAC.2.5.3]), which a key slot never allows.
fun lcyc_6_1__can_activate : lcyc_3_2_1__rule -> lcyc_3_2_1__rule {
  { a, b: lcyc_3_2_1__rule | some e: a.emits, v: lcyc_6_1__literal |
      lcyc_6_1__can_write[e, v] and (
        (some p: b.pos + b.neg |
           p.reads_kind = e.writes_kind and lcyc_6_1__admits[p, v])
        or
        (e.writes_kind not in lcyc_6_1__key_slot and
           some p: b.neg, w: lcyc_6_1__literal |
             p.reads_kind = e.writes_kind and lcyc_6_1__admits[p, w]
               and not lcyc_6_1__admits[p, v])) }
}

//@probe
// A graph with a defeat edge and an edge that is not one is satisfiable.
run probe__consistent {
  some lcyc_3_4_1__disables and some lcyc_3_3_1__graph - lcyc_3_4_1__disables
} for 4

//@probe
// THE CASE THE BREAK MUST NOT TAKE: a rule `t` reads a schema positively and
// under `no`; `s` emits into it a literal that refutes every positive pattern
// and meets the `no`; `t` can activate `s`. Checks 2 and 5 hold of it.
run probe__defeat_past_refuted_positive {
  some disj t, s: lcyc_3_2_1__rule | some e: s.emits {
    some p: t.pos | p.reads_kind = e.writes_kind
    all p: t.pos | p.reads_kind = e.writes_kind implies lcyc_6_1__refutes[e, p]
    some p: t.neg | p.reads_kind = e.writes_kind and not lcyc_6_1__refutes[e, p]
    t -> s in lcyc_6_1__can_activate
  }
} for 4

//@probe
// THE COST OF KEEPING THE EDGE ON A KEY SLOT: an edge no firing activates
// across is in the graph.
run probe__key_slot_edge_kept {
  some lcyc_3_3_1__graph - lcyc_6_1__can_activate
} for 3

// 1. REFUTED IS UNSATISFIABLE: an emit refutes a pattern of its kind exactly
// when no value it can write meets the pattern's test. NO counterexample.
assert lcyc_6_1__refuted_is_unsatisfiable {
  all e: lcyc_3_2_2__emit, p: lcyc_3_2_2__pattern |
    e.writes_kind = p.reads_kind implies
      (lcyc_6_1__refutes[e, p] iff
         no v: lcyc_6_1__literal | lcyc_6_1__can_write[e, v] and lcyc_6_1__admits[p, v])
}
//@derives [LCYC.6.1]
check lcyc_6_1__refuted_is_unsatisfiable for 6

// 2. THE GRAPH KEEPS EVERY EDGE A FIRING CAN ACTIVATE ACROSS. NO counterexample.
assert lcyc_6_1__graph_keeps_every_activation {
  lcyc_6_1__can_activate in lcyc_3_3_1__graph
}
//@derives [LCYC.6.1]
check lcyc_6_1__graph_keeps_every_activation for 6

// 3. THE SPARE EDGES ARE KEY-SLOT EDGES: a kept edge no firing activates across
// is an emit into a `no` pattern it refutes, on a key slot. NO counterexample.
assert lcyc_6_1__spare_edges_are_key_slot {
  all a, b: lcyc_3_2_1__rule |
    a -> b in lcyc_3_3_1__graph - lcyc_6_1__can_activate implies
      some e: a.emits, p: b.neg |
        lcyc_6_1__refutes[e, p] and e.writes_kind in lcyc_6_1__key_slot
}
//@derives [LCYC.6.1]
check lcyc_6_1__spare_edges_are_key_slot for 5

// 4. THE DROP RULE, SECOND SPELLING: A -> B is kept exactly when some emit of A
// meets a `no` pattern of B for its schema, or a positive one it does not
// refute. NO counterexample.
assert lcyc_6_1__kept_iff_no_or_unrefuted {
  all a, b: lcyc_3_2_1__rule |
    a -> b in lcyc_6_1__edges iff
      some e: a.emits |
        (some p: b.neg | p.reads_kind = e.writes_kind) or
        (some p: b.pos | p.reads_kind = e.writes_kind and not lcyc_6_1__refutes[e, p])
}
//@spec [LCYC.6.1]
check lcyc_6_1__kept_iff_no_or_unrefuted for 6

// 5. A DEFEAT ON A PATH BACK IS A CYCLE: a defeat edge whose target reaches its
// source lies on a cycle of the graph, mutual defeat included. NO
// counterexample.
assert lcyc_3_4_1__defeat_is_a_cycle {
  all a, b: lcyc_3_2_1__rule |
    (a -> b in lcyc_3_4_1__disables and a in b.*lcyc_3_3_1__graph)
      implies a in a.^lcyc_3_3_1__graph
}
//@derives [LCYC.3.4.1]
check lcyc_3_4_1__defeat_is_a_cycle for 5
