/-
  SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
  SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later

# Termination of an activation engine: a contract on steps

Lean is enabled in this repository, not adopted: no lane checks this file and no clause is
tied to it. It proves a statement about transition systems in general. That a particular
engine meets the contract is a separate proof, and none is given here.

The engine in view has instances with fresh identities, activations that fire at most once,
a justification relation with retraction cascades, and rules that may compute new values. No
finite universe of facts exists, so the potential is a tuple of unbounded counters.

## What is proved

`no_infinite_run_of_lawful` / `wellFounded_of_lawful`: take any transition system and observe
each state through a `View`. If every step is `Lawful` for some `Program` (a number of strata
and two sensitivity relations), there is no infinite run. Any firing order is covered.

## The parts

* §1  `LexLt`, `lexLt_wf`, `lexLt_of_le`: the lexicographic order on `k` natural-number
  counters is well-founded; a step is a descent as soon as one counter drops and no more
  significant counter rises.
* §2  `View`, `Program`, `Spares`, `Local`, `Upward`, `Lawful`: the contract.
  `meas`, `Lawful.lexLt`: the potential and the descent. `Lawful.pass_above`: the common
  special case of `pass`.
* §3  `Example`: an instance in which no counter is bounded.
* §4  Whole firings. `Chain`: one or more lawful steps. `Chain.lexLt_forget`: if the `todo`
  counters agree at the two ends of a chain, the potential without `todo` drops across it.
  `LawfulFiring`: a contract on a whole firing that mentions neither `todo` nor footprints,
  and `no_infinite_run_of_lawfulFiring`.

## What is not in this file

The proof that a particular engine satisfies the contract, a bound on the number of firings,
and programs that diverge.

Core Lean only: no Mathlib, no Lake. `lean formal/lean/ActivationTermination.lean` checks it.
-/

set_option autoImplicit false

namespace ActivationTermination

/-! ## 1. Lexicographic descent on a fixed number of unbounded counters -/

section Lex

/-- `LexLt k a b`: on the first `k` components, `a` is lexicographically below `b`. -/
def LexLt (k : Nat) (a b : Nat → Nat) : Prop :=
  ∃ i, i < k ∧ a i < b i ∧ ∀ j, j < i → a j = b j

/-- The lexicographic order on `k` natural-number counters is well-founded. No bound on the
counters is needed. -/
theorem lexLt_wf : ∀ k : Nat, WellFounded (LexLt k)
  | 0 => ⟨fun a => Acc.intro a (fun b h => by
      obtain ⟨i, hi, _⟩ := h
      exact absurd hi (Nat.not_lt_zero i))⟩
  | k + 1 => by
    have ih := lexLt_wf k
    have hprod : WellFounded (Prod.Lex Nat.lt (LexLt k)) :=
      ⟨fun p => Prod.lexAccessible (Nat.lt_wfRel.wf.apply p.1) (fun b => ih.apply b) p.2⟩
    refine Subrelation.wf (r := InvImage (Prod.Lex Nat.lt (LexLt k))
      (fun a : Nat → Nat => (a 0, fun j => a (j + 1)))) ?_ (InvImage.wf _ hprod)
    intro a b h
    obtain ⟨i, hi, hlt, heq⟩ := h
    show Prod.Lex Nat.lt (LexLt k) (a 0, fun j => a (j + 1)) (b 0, fun j => b (j + 1))
    cases i with
    | zero => exact Prod.Lex.left _ _ hlt
    | succ i =>
      have h0 : a 0 = b 0 := heq 0 (Nat.succ_pos i)
      rw [h0]
      exact Prod.Lex.right _
        ⟨i, Nat.lt_of_succ_lt_succ hi, hlt, fun j hj => heq (j + 1) (Nat.succ_lt_succ hj)⟩

/-- It is enough that one counter drops and no more significant counter rises. -/
theorem lexLt_of_le (k : Nat) (a b : Nat → Nat) :
    ∀ i, i < k → a i < b i → (∀ j, j < i → a j ≤ b j) → LexLt k a b := by
  intro i
  induction i using Nat.strongRecOn with
  | ind i ih =>
    intro hi hlt hle
    by_cases h : ∀ j, j < i → a j = b j
    · exact ⟨i, hi, hlt, h⟩
    · have hex : ∃ j, j < i ∧ a j ≠ b j := by
        apply Classical.byContradiction
        intro hne
        apply h
        intro j hj
        apply Classical.byContradiction
        intro hj'
        exact hne ⟨j, hj, hj'⟩
      obtain ⟨j, hj, hne⟩ := hex
      have hjle := hle j hj
      exact ih j hj (Nat.lt_trans hj hi) (by omega)
        (fun j' hj' => hle j' (Nat.lt_trans hj' hj))

variable {σ : Type}

/-- A well-founded step relation has no infinite run. -/
theorem no_infinite_run_of_wf {step : σ → σ → Prop}
    (h : WellFounded (fun t s => step s t)) :
    ¬ ∃ run : Nat → σ, ∀ i, step (run i) (run (i + 1)) := by
  rintro ⟨f, hf⟩
  have key : ∀ s, ∀ n, f n = s → False := by
    intro s
    refine h.induction (C := fun s => ∀ n, f n = s → False) s ?_
    intro x ih n hn
    exact ih (f (n + 1)) (by rw [← hn]; exact hf n) (n + 1) rfl
  exact key (f 0) 0 rfl

end Lex

/-! ## 2. The contract -/

/-- Static data of a program: its strata and two sensitivity relations between kinds and
strata. The coarse choice sets both relations to "some rule of stratum `j` has a pattern on
`K`". -/
structure Program (Kind : Type) where
  /-- number of strata, numbered `0 … strata - 1` -/
  strata : Nat
  /-- `onNew K j`: creating an instance of kind `K` can raise a counter of stratum `j` -/
  onNew : Kind → Nat → Prop
  /-- `onLoss K j`: removing an instance of kind `K` can raise a counter of stratum `j` -/
  onLoss : Kind → Nat → Prop

/-- What the proof observes of an engine state: five counters, four of them per stratum. The
comments say what each one counts in the engine in view; the theorem uses only the
hypotheses of `Lawful`. -/
structure View (σ : Type) where
  /-- live instances of kinds that no step creates -/
  ext : σ → Nat
  /-- what stratum `j` can use up: live instances of the kinds its rules consume and, with
  recursion, live instances of its recursive kinds that carry no justification -/
  food : σ → Nat → Nat
  /-- tuples of the recursive relation kinds of stratum `j`, over the values available to it,
  that are not live; `0` for a stratum without recursion -/
  room : σ → Nat → Nat
  /-- unfired activations of the rules of stratum `j` -/
  unfired : σ → Nat → Nat
  /-- work left in the firing in progress, if it belongs to stratum `j`; otherwise `0` -/
  todo : σ → Nat → Nat

section Contract

variable {σ Kind : Type}

/-- A step that creates instances only in the kinds `cr` and removes instances only from the
kinds `rm` spares stratum `j` when none of those creations or removals can reach `j`. -/
def Spares (P : Program Kind) (cr rm : Kind → Prop) (j : Nat) : Prop :=
  (∀ K, cr K → ¬ P.onNew K j) ∧ (∀ K, rm K → ¬ P.onLoss K j)

/-- Locality of the step `s → t` with footprint `cr`, `rm`: no counter of a spared stratum rises. -/
def Local (V : View σ) (P : Program Kind) (s t : σ) (cr rm : Kind → Prop) : Prop :=
  ∀ j, Spares P cr rm j →
    V.food t j ≤ V.food s j ∧ V.room t j ≤ V.room s j ∧ V.unfired t j ≤ V.unfired s j

/-- The footprint `cr`, `rm` of a step at stratum `i` points upward: its creations and removals
can reach stratum `i` and the strata above it, and nothing below. -/
def Upward (P : Program Kind) (cr rm : Kind → Prop) (i : Nat) : Prop :=
  (∀ K, cr K → ∀ j, P.onNew K j → i ≤ j) ∧ (∀ K, rm K → ∀ j, P.onLoss K j → i ≤ j)

/-- **The contract.** The five things a step may be. `i` is the stratum of the rule being fired.
`cr` and `rm` are a footprint: read off an engine, the kinds in which the step created and
removed instances, counting an instance that was created and removed again within the step.

In the proposition the footprint is an argument of the constructor and nothing ties it to
`s → t`: a step is `Lawful` when some footprint meets the conditions. `Upward` lets that
footprint reach any stratum from `i` up, and `Local` binds only the strata it spares. So a
lawful step may raise a counter above `i` that nothing it created or removed reaches, and
`Lawful.lexLt` does not need otherwise: the order allows any rise after the counter that
drops. Locality above `i` is a property of an engine, stated and checked apart from this
file. A check that fixes the footprint to what the step did
(`runtime/src/libds/rete/lawful.c`) judges more than `Lawful` states. A refusal there in which
only a stratum above `i` rose is a locality finding, and no step that breaks the descent.

* `drain`: an instance of a kind that no step creates is removed. Nothing else is asked.
* `fire`: an unfired activation of stratum `i` is marked fired. No instance is created or
  removed, so no counter rises.
* `eat`: the step is local, its footprint points upward, and `food i` drops.
* `grow`: the same, with `food i` not rising and `room i` dropping.
* `pass`: the same, with `food i`, `room i` and `unfired i` not rising and `todo i` dropping.

Every kind but `drain` also asks that `ext` does not rise and that `todo` does not rise below
`i`. -/
inductive Lawful (V : View σ) (P : Program Kind) : σ → σ → Prop
  | drain (s t : σ) :
      V.ext t < V.ext s → Lawful V P s t
  | fire (s t : σ) (i : Nat) :
      i < P.strata → V.ext t ≤ V.ext s →
      (∀ j, V.food t j ≤ V.food s j ∧ V.room t j ≤ V.room s j ∧ V.unfired t j ≤ V.unfired s j) →
      V.unfired t i < V.unfired s i →
      (∀ j, j < i → V.todo t j ≤ V.todo s j) →
      Lawful V P s t
  | eat (s t : σ) (i : Nat) (cr rm : Kind → Prop) :
      i < P.strata → V.ext t ≤ V.ext s → Local V P s t cr rm → Upward P cr rm i →
      V.food t i < V.food s i →
      (∀ j, j < i → V.todo t j ≤ V.todo s j) →
      Lawful V P s t
  | grow (s t : σ) (i : Nat) (cr rm : Kind → Prop) :
      i < P.strata → V.ext t ≤ V.ext s → Local V P s t cr rm → Upward P cr rm i →
      V.food t i ≤ V.food s i →
      V.room t i < V.room s i →
      (∀ j, j < i → V.todo t j ≤ V.todo s j) →
      Lawful V P s t
  | pass (s t : σ) (i : Nat) (cr rm : Kind → Prop) :
      i < P.strata → V.ext t ≤ V.ext s → Local V P s t cr rm → Upward P cr rm i →
      V.food t i ≤ V.food s i →
      V.room t i ≤ V.room s i →
      V.unfired t i ≤ V.unfired s i →
      V.todo t i < V.todo s i →
      (∀ j, j < i → V.todo t j ≤ V.todo s j) →
      Lawful V P s t

/-- The usual way to obtain a `pass`: the footprint reaches only strata strictly above `i`.
Locality then gives the three "does not rise" clauses at `i`. -/
theorem Lawful.pass_above {V : View σ} {P : Program Kind} {s t : σ} (i : Nat)
    (cr rm : Kind → Prop) (hi : i < P.strata) (hext : V.ext t ≤ V.ext s)
    (hloc : Local V P s t cr rm)
    (hcr : ∀ K, cr K → ∀ j, P.onNew K j → i < j)
    (hrm : ∀ K, rm K → ∀ j, P.onLoss K j → i < j)
    (htodo : V.todo t i < V.todo s i)
    (hbelow : ∀ j, j < i → V.todo t j ≤ V.todo s j) : Lawful V P s t := by
  have hsp : Spares P cr rm i :=
    ⟨fun K hK hn => Nat.lt_irrefl i (hcr K hK i hn), fun K hK hn => Nat.lt_irrefl i (hrm K hK i hn)⟩
  have h := hloc i hsp
  exact Lawful.pass s t i cr rm hi hext hloc
    ⟨fun K hK j hj => Nat.le_of_lt (hcr K hK j hj), fun K hK j hj => Nat.le_of_lt (hrm K hK j hj)⟩
    h.1 h.2.1 h.2.2 htodo hbelow

/-! ### The potential -/

/-- The counters in order of significance: `ext`, then for each stratum `j` in turn
`food j`, `room j`, `unfired j`, `todo j`. -/
def meas (V : View σ) (s : σ) (n : Nat) : Nat :=
  if n = 0 then V.ext s
  else if (n - 1) % 4 = 0 then V.food s ((n - 1) / 4)
  else if (n - 1) % 4 = 1 then V.room s ((n - 1) / 4)
  else if (n - 1) % 4 = 2 then V.unfired s ((n - 1) / 4)
  else V.todo s ((n - 1) / 4)

theorem meas_ext (V : View σ) (s : σ) : meas V s 0 = V.ext s := by
  simp [meas]

theorem meas_food (V : View σ) (s : σ) (j : Nat) : meas V s (4 * j + 1) = V.food s j := by
  have h3 : (4 * j + 1 - 1) / 4 = j := by omega
  unfold meas
  split
  · omega
  · split
    · rw [h3]
    · omega

theorem meas_room (V : View σ) (s : σ) (j : Nat) : meas V s (4 * j + 2) = V.room s j := by
  have h3 : (4 * j + 2 - 1) / 4 = j := by omega
  unfold meas
  split
  · omega
  · split
    · omega
    · split
      · rw [h3]
      · omega

theorem meas_unfired (V : View σ) (s : σ) (j : Nat) :
    meas V s (4 * j + 3) = V.unfired s j := by
  have h3 : (4 * j + 3 - 1) / 4 = j := by omega
  unfold meas
  split
  · omega
  · split
    · omega
    · split
      · omega
      · split
        · rw [h3]
        · omega

theorem meas_todo (V : View σ) (s : σ) (j : Nat) : meas V s (4 * j + 4) = V.todo s j := by
  have h3 : (4 * j + 4 - 1) / 4 = j := by omega
  unfold meas
  split
  · omega
  · split
    · omega
    · split
      · omega
      · split
        · omega
        · rw [h3]

theorem idx_cases (n : Nat) :
    n = 0 ∨ ∃ j, n = 4 * j + 1 ∨ n = 4 * j + 2 ∨ n = 4 * j + 3 ∨ n = 4 * j + 4 := by
  rcases Nat.eq_zero_or_pos n with h | h
  · exact Or.inl h
  · refine Or.inr ⟨(n - 1) / 4, ?_⟩
    omega

/-- To show that no counter before position `c` rises, check `ext` and, for each stratum, those
of its four counters that lie before `c`. -/
theorem meas_le_before (V : View σ) (s t : σ) (c : Nat)
    (hext : 0 < c → V.ext t ≤ V.ext s)
    (hfood : ∀ j, 4 * j + 1 < c → V.food t j ≤ V.food s j)
    (hroom : ∀ j, 4 * j + 2 < c → V.room t j ≤ V.room s j)
    (hunf : ∀ j, 4 * j + 3 < c → V.unfired t j ≤ V.unfired s j)
    (htodo : ∀ j, 4 * j + 4 < c → V.todo t j ≤ V.todo s j) :
    ∀ n, n < c → meas V t n ≤ meas V s n := by
  intro n hn
  rcases idx_cases n with h | ⟨j, h | h | h | h⟩
  · rw [h, meas_ext, meas_ext]
    exact hext (by omega)
  · rw [h, meas_food, meas_food]
    exact hfood j (by omega)
  · rw [h, meas_room, meas_room]
    exact hroom j (by omega)
  · rw [h, meas_unfired, meas_unfired]
    exact hunf j (by omega)
  · rw [h, meas_todo, meas_todo]
    exact htodo j (by omega)

/-- A footprint that points upward from `i` spares every stratum below `i`. -/
theorem Upward.spares {P : Program Kind} {cr rm : Kind → Prop} {i : Nat}
    (h : Upward P cr rm i) : ∀ j, j < i → Spares P cr rm j := fun j hj =>
  ⟨fun K hK hn => by have := h.1 K hK j hn; omega,
   fun K hK hn => by have := h.2 K hK j hn; omega⟩

/-- Every lawful step lowers the potential lexicographically. -/
theorem Lawful.lexLt {V : View σ} {P : Program Kind} {s t : σ} (h : Lawful V P s t) :
    LexLt (4 * P.strata + 1) (meas V t) (meas V s) := by
  cases h with
  | drain hd =>
    refine lexLt_of_le _ _ _ 0 (by omega) ?_ (fun j hj => absurd hj (Nat.not_lt_zero j))
    rw [meas_ext, meas_ext]
    exact hd
  | fire i hi hext hall hlt htodo =>
    refine lexLt_of_le _ _ _ (4 * i + 3) (by omega) ?_ ?_
    · rw [meas_unfired, meas_unfired]
      exact hlt
    · exact meas_le_before V s t (4 * i + 3) (fun _ => hext)
        (fun j _ => (hall j).1) (fun j _ => (hall j).2.1) (fun j _ => (hall j).2.2)
        (fun j hj => htodo j (by omega))
  | eat i cr rm hi hext hloc hup hfood htodo =>
    have hsp := hup.spares
    refine lexLt_of_le _ _ _ (4 * i + 1) (by omega) ?_ ?_
    · rw [meas_food, meas_food]
      exact hfood
    · exact meas_le_before V s t (4 * i + 1) (fun _ => hext)
        (fun j hj => (hloc j (hsp j (by omega))).1)
        (fun j hj => (hloc j (hsp j (by omega))).2.1)
        (fun j hj => (hloc j (hsp j (by omega))).2.2)
        (fun j hj => htodo j (by omega))
  | grow i cr rm hi hext hloc hup hfood hroom htodo =>
    have hsp := hup.spares
    refine lexLt_of_le _ _ _ (4 * i + 2) (by omega) ?_ ?_
    · rw [meas_room, meas_room]
      exact hroom
    · exact meas_le_before V s t (4 * i + 2) (fun _ => hext)
        (fun j hj => by
          by_cases hji : j = i
          · rw [hji]; exact hfood
          · exact (hloc j (hsp j (by omega))).1)
        (fun j hj => (hloc j (hsp j (by omega))).2.1)
        (fun j hj => (hloc j (hsp j (by omega))).2.2)
        (fun j hj => htodo j (by omega))
  | pass i cr rm hi hext hloc hup hfood hroom hunf hlt htodo =>
    have hsp := hup.spares
    refine lexLt_of_le _ _ _ (4 * i + 4) (by omega) ?_ ?_
    · rw [meas_todo, meas_todo]
      exact hlt
    · exact meas_le_before V s t (4 * i + 4) (fun _ => hext)
        (fun j hj => by
          by_cases hji : j = i
          · rw [hji]; exact hfood
          · exact (hloc j (hsp j (by omega))).1)
        (fun j hj => by
          by_cases hji : j = i
          · rw [hji]; exact hroom
          · exact (hloc j (hsp j (by omega))).2.1)
        (fun j hj => by
          by_cases hji : j = i
          · rw [hji]; exact hunf
          · exact (hloc j (hsp j (by omega))).2.2)
        (fun j hj => htodo j (by omega))

/-- **Contract theorem.** If every step of a transition system is lawful, its step relation is
well-founded. -/
theorem wellFounded_of_lawful {V : View σ} {P : Program Kind} {step : σ → σ → Prop}
    (hstep : ∀ s t, step s t → Lawful V P s t) :
    WellFounded (fun t s => step s t) :=
  Subrelation.wf (r := InvImage (LexLt (4 * P.strata + 1)) (meas V))
    (fun {t s} h => (hstep s t h).lexLt) (InvImage.wf _ (lexLt_wf _))

/-- **Contract theorem, run form.** If every step is lawful, there is no infinite run. -/
theorem no_infinite_run_of_lawful {V : View σ} {P : Program Kind} {step : σ → σ → Prop}
    (hstep : ∀ s t, step s t → Lawful V P s t) :
    ¬ ∃ run : Nat → σ, ∀ i, step (run i) (run (i + 1)) :=
  no_infinite_run_of_wf (wellFounded_of_lawful hstep)

end Contract

/-! ## 3. A small instance

Two strata and two counters, neither bounded. A step of stratum 0 eats one unit of `a` and may
set `b` to any value at all; a step of stratum 1 fires one of its `b` activations. From a given
state runs can be arbitrarily long, so no bound on their length exists; none is infinite. -/

namespace Example

inductive Step : Nat × Nat → Nat × Nat → Prop
  | eat (a b b' : Nat) : Step (a + 1, b) (a, b')
  | fire (a b : Nat) : Step (a, b + 1) (a, b)

def view : View (Nat × Nat) where
  ext := fun _ => 0
  food := fun s j => if j = 0 then s.1 else 0
  room := fun _ _ => 0
  unfired := fun s j => if j = 1 then s.2 else 0
  todo := fun _ _ => 0

/-- One kind, `()`. A new instance of it can raise a counter of stratum 1 only. -/
def prog : Program Unit where
  strata := 2
  onNew := fun _ j => j = 1
  onLoss := fun _ _ => False

theorem lawful {s t : Nat × Nat} (h : Step s t) : Lawful view prog s t := by
  cases h with
  | eat a b b' =>
    refine Lawful.eat _ _ 0 (fun _ => True) (fun _ => False) (by decide) (Nat.le_refl _)
      ?_ ?_ ?_ ?_
    · intro j hj
      have hj1 : j ≠ 1 := fun e => hj.1 () trivial e
      refine ⟨?_, Nat.le_refl _, ?_⟩
      · by_cases h0 : j = 0 <;> simp [view, h0]
      · simp [view, hj1]
    · exact ⟨fun _ _ j _ => Nat.zero_le j, fun _ h => absurd h id⟩
    · simp [view]
    · intro j hj
      exact absurd hj (Nat.not_lt_zero j)
  | fire a b =>
    refine Lawful.fire _ _ 1 (by decide) (Nat.le_refl _) ?_ ?_ ?_
    · intro j
      refine ⟨Nat.le_refl _, Nat.le_refl _, ?_⟩
      by_cases h1 : j = 1 <;> simp [view, h1]
    · simp [view]
    · intro j _
      exact Nat.le_refl _

theorem no_infinite_run :
    ¬ ∃ run : Nat → Nat × Nat, ∀ i, Step (run i) (run (i + 1)) :=
  no_infinite_run_of_lawful (fun _ _ h => lawful h)

end Example

/-! ## 4. Whole firings

Nothing in §2 fixes what a step is: `Lawful` relates the two ends of a step and never looks
inside it. This section serves a proof carried out at the granularity of whole firings.

* A firing that is one or more lawful steps lowers the potential (`Chain.lexLt`).
* If, in addition, the `todo` counters are the same at both ends of the firing, for instance
  because they are zero between firings, the potential without `todo` drops as well
  (`Chain.lexLt_forget`). So a proof about whole firings can leave `todo` out of its measure.
* `LawfulFiring` is a contract stated directly on a whole firing. It mentions neither `todo`
  nor footprints: no counter of a stratum below `i` rises, and stratum `i` pays.

A whole firing is in general not one of the five `Lawful` kinds. Take a firing at stratum `i`
whose actions only assert into kinds matched above `i`. It raises counters above `i`, which
`fire` forbids, and it leaves `todo i` at zero, which `pass` forbids. For whole firings, prove
`LawfulFiring`, or exhibit a chain.
-/

section Firings

variable {σ Kind : Type}

/-- The lexicographic order is transitive. -/
theorem LexLt.trans {k : Nat} {a b c : Nat → Nat} (h₁ : LexLt k a b) (h₂ : LexLt k b c) :
    LexLt k a c := by
  obtain ⟨i, hi, hlt₁, heq₁⟩ := h₁
  obtain ⟨j, hj, hlt₂, heq₂⟩ := h₂
  rcases Nat.lt_trichotomy i j with hij | hij | hij
  · refine ⟨i, hi, ?_, ?_⟩
    · rw [← heq₂ i hij]
      exact hlt₁
    · intro l hl
      rw [heq₁ l hl, heq₂ l (Nat.lt_trans hl hij)]
  · subst hij
    exact ⟨i, hi, Nat.lt_trans hlt₁ hlt₂, fun l hl => by rw [heq₁ l hl, heq₂ l hl]⟩
  · refine ⟨j, hj, ?_, ?_⟩
    · rw [heq₁ j hij]
      exact hlt₂
    · intro l hl
      rw [heq₁ l (Nat.lt_trans hl hij), heq₂ l hl]

/-- The same view with every `todo` counter read as zero. `meas V.forget` is the potential
without the `todo` counters: `ext`, then `food j`, `room j`, `unfired j` for each stratum. -/
def View.forget (V : View σ) : View σ :=
  { V with todo := fun _ _ => 0 }

theorem View.forget_ext (V : View σ) (s : σ) : V.forget.ext s = V.ext s := rfl
theorem View.forget_food (V : View σ) (s : σ) (j : Nat) : V.forget.food s j = V.food s j := rfl
theorem View.forget_room (V : View σ) (s : σ) (j : Nat) : V.forget.room s j = V.room s j := rfl
theorem View.forget_unfired (V : View σ) (s : σ) (j : Nat) :
    V.forget.unfired s j = V.unfired s j := rfl
theorem View.forget_todo (V : View σ) (s : σ) (j : Nat) : V.forget.todo s j = 0 := rfl

/-- At every position, the potential without `todo` either agrees with the potential, or is
zero in both states at a position where the potential holds a `todo` counter. -/
theorem meas_forget (V : View σ) (s t : σ) (n : Nat) :
    (meas V.forget t n = meas V t n ∧ meas V.forget s n = meas V s n) ∨
    (∃ j, meas V.forget t n = 0 ∧ meas V.forget s n = 0 ∧
      meas V t n = V.todo t j ∧ meas V s n = V.todo s j) := by
  rcases idx_cases n with h | ⟨j, h | h | h | h⟩
  · refine Or.inl ⟨?_, ?_⟩ <;> rw [h, meas_ext, meas_ext, View.forget_ext]
  · refine Or.inl ⟨?_, ?_⟩ <;> rw [h, meas_food, meas_food, View.forget_food]
  · refine Or.inl ⟨?_, ?_⟩ <;> rw [h, meas_room, meas_room, View.forget_room]
  · refine Or.inl ⟨?_, ?_⟩ <;> rw [h, meas_unfired, meas_unfired, View.forget_unfired]
  · refine Or.inr ⟨j, ?_, ?_, ?_, ?_⟩
    · rw [h, meas_todo, View.forget_todo]
    · rw [h, meas_todo, View.forget_todo]
    · rw [h, meas_todo]
    · rw [h, meas_todo]

/-- A descent of the potential between two states with the same `todo` counters is a descent
of the potential without `todo`. -/
theorem lexLt_forget_of_todo_eq {V : View σ} {s t : σ} {k : Nat}
    (h : LexLt k (meas V t) (meas V s)) (htodo : ∀ j, V.todo t j = V.todo s j) :
    LexLt k (meas V.forget t) (meas V.forget s) := by
  obtain ⟨i, hik, hlt, heq⟩ := h
  refine ⟨i, hik, ?_, ?_⟩
  · rcases meas_forget V s t i with ⟨ht, hs⟩ | ⟨j, _, _, ht, hs⟩
    · rw [ht, hs]
      exact hlt
    · rw [ht, hs, htodo j] at hlt
      exact absurd hlt (Nat.lt_irrefl _)
  · intro l hl
    rcases meas_forget V s t l with ⟨ht, hs⟩ | ⟨j, ht, hs, _, _⟩
    · rw [ht, hs]
      exact heq l hl
    · rw [ht, hs]

/-- One or more lawful steps in a row. -/
inductive Chain (V : View σ) (P : Program Kind) : σ → σ → Prop
  | one (s t : σ) : Lawful V P s t → Chain V P s t
  | cons (s m t : σ) : Lawful V P s m → Chain V P m t → Chain V P s t

/-- The potential drops across a chain of lawful steps. -/
theorem Chain.lexLt {V : View σ} {P : Program Kind} {s t : σ} (h : Chain V P s t) :
    LexLt (4 * P.strata + 1) (meas V t) (meas V s) := by
  induction h with
  | one s t h => exact h.lexLt
  | cons s m t h _ ih => exact LexLt.trans ih h.lexLt

/-- **Firing granularity.** Across one or more lawful steps that leave every `todo` counter as
they found it, the potential without the `todo` counters drops. -/
theorem Chain.lexLt_forget {V : View σ} {P : Program Kind} {s t : σ} (h : Chain V P s t)
    (htodo : ∀ j, V.todo t j = V.todo s j) :
    LexLt (4 * P.strata + 1) (meas V.forget t) (meas V.forget s) :=
  lexLt_forget_of_todo_eq h.lexLt htodo

/-- If every firing is one or more lawful steps and leaves the `todo` counters as it found
them, the firing relation is well-founded, with the potential without `todo` as its measure. -/
theorem wellFounded_of_firings {V : View σ} {P : Program Kind} {firing : σ → σ → Prop}
    (hfiring : ∀ s t, firing s t → Chain V P s t ∧ ∀ j, V.todo t j = V.todo s j) :
    WellFounded (fun t s => firing s t) :=
  Subrelation.wf (r := InvImage (LexLt (4 * P.strata + 1)) (meas V.forget))
    (fun {t s} h => (hfiring s t h).1.lexLt_forget (hfiring s t h).2)
    (InvImage.wf _ (lexLt_wf _))

/-- Run form: there is no infinite sequence of such firings. -/
theorem no_infinite_run_of_firings {V : View σ} {P : Program Kind} {firing : σ → σ → Prop}
    (hfiring : ∀ s t, firing s t → Chain V P s t ∧ ∀ j, V.todo t j = V.todo s j) :
    ¬ ∃ run : Nat → σ, ∀ i, firing (run i) (run (i + 1)) :=
  no_infinite_run_of_wf (wellFounded_of_firings hfiring)

/-- A whole firing, judged by the counters at its two ends. The `todo` counters and the
footprints do not appear.

* `drain`: an external instance is used up; nothing else is asked.
* `work i`: `ext` does not rise, no counter of a stratum below `i` rises, and stratum `i`
  pays: its `food` drops; or its `food` does not rise and its `room` drops; or neither rises
  and its `unfired` drops. Strata above `i` are unconstrained. -/
inductive LawfulFiring (V : View σ) (strata : Nat) : σ → σ → Prop
  | drain (s t : σ) : V.ext t < V.ext s → LawfulFiring V strata s t
  | work (s t : σ) (i : Nat) :
      i < strata →
      V.ext t ≤ V.ext s →
      (∀ j, j < i →
        V.food t j ≤ V.food s j ∧ V.room t j ≤ V.room s j ∧ V.unfired t j ≤ V.unfired s j) →
      (V.food t i < V.food s i ∨
        (V.food t i ≤ V.food s i ∧ V.room t i < V.room s i) ∨
        (V.food t i ≤ V.food s i ∧ V.room t i ≤ V.room s i ∧ V.unfired t i < V.unfired s i)) →
      LawfulFiring V strata s t

/-- Every lawful firing lowers the potential without `todo`. -/
theorem LawfulFiring.lexLt {V : View σ} {strata : Nat} {s t : σ}
    (h : LawfulFiring V strata s t) :
    LexLt (4 * strata + 1) (meas V.forget t) (meas V.forget s) := by
  cases h with
  | drain hd =>
    refine lexLt_of_le _ _ _ 0 (by omega) ?_ (fun j hj => absurd hj (Nat.not_lt_zero j))
    rw [meas_ext, meas_ext]
    exact hd
  | work i hi hext hbelow hpay =>
    rcases hpay with hfood | ⟨hfood, hroom⟩ | ⟨hfood, hroom, hunf⟩
    · refine lexLt_of_le _ _ _ (4 * i + 1) (by omega) ?_ ?_
      · rw [meas_food, meas_food]
        exact hfood
      · exact meas_le_before V.forget s t (4 * i + 1) (fun _ => hext)
          (fun j hj => (hbelow j (by omega)).1)
          (fun j hj => (hbelow j (by omega)).2.1)
          (fun j hj => (hbelow j (by omega)).2.2)
          (fun j _ => Nat.le_refl 0)
    · refine lexLt_of_le _ _ _ (4 * i + 2) (by omega) ?_ ?_
      · rw [meas_room, meas_room]
        exact hroom
      · exact meas_le_before V.forget s t (4 * i + 2) (fun _ => hext)
          (fun j hj => by
            by_cases hji : j = i
            · rw [hji]; exact hfood
            · exact (hbelow j (by omega)).1)
          (fun j hj => (hbelow j (by omega)).2.1)
          (fun j hj => (hbelow j (by omega)).2.2)
          (fun j _ => Nat.le_refl 0)
    · refine lexLt_of_le _ _ _ (4 * i + 3) (by omega) ?_ ?_
      · rw [meas_unfired, meas_unfired]
        exact hunf
      · exact meas_le_before V.forget s t (4 * i + 3) (fun _ => hext)
          (fun j hj => by
            by_cases hji : j = i
            · rw [hji]; exact hfood
            · exact (hbelow j (by omega)).1)
          (fun j hj => by
            by_cases hji : j = i
            · rw [hji]; exact hroom
            · exact (hbelow j (by omega)).2.1)
          (fun j hj => (hbelow j (by omega)).2.2)
          (fun j _ => Nat.le_refl 0)

/-- **Contract theorem for whole firings.** If every firing is lawful, the firing relation is
well-founded. -/
theorem wellFounded_of_lawfulFiring {V : View σ} {strata : Nat} {firing : σ → σ → Prop}
    (hfiring : ∀ s t, firing s t → LawfulFiring V strata s t) :
    WellFounded (fun t s => firing s t) :=
  Subrelation.wf (r := InvImage (LexLt (4 * strata + 1)) (meas V.forget))
    (fun {t s} h => (hfiring s t h).lexLt) (InvImage.wf _ (lexLt_wf _))

/-- Run form: if every firing is lawful, there is no infinite sequence of firings. -/
theorem no_infinite_run_of_lawfulFiring {V : View σ} {strata : Nat} {firing : σ → σ → Prop}
    (hfiring : ∀ s t, firing s t → LawfulFiring V strata s t) :
    ¬ ∃ run : Nat → σ, ∀ i, firing (run i) (run (i + 1)) :=
  no_infinite_run_of_wf (wellFounded_of_lawfulFiring hfiring)

end Firings

end ActivationTermination
