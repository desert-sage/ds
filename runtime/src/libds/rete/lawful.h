/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * rete/lawful.h — the step check: an engine judges the steps of its own pump
 * against the contract of formal/lean/ActivationTermination.lean, under which
 * a pump has no infinite run ([LCYC.1.1]). Two judges run side by side:
 *   `Lawful` (section 2)       over every step, with each step's footprint;
 *   `LawfulFiring` (section 4) over whole turns of the loop, with no footprint
 *                              and no `todo`.
 *
 * Compiled under DS_DEBUG alone, and off for an engine until
 * ds_rete_lawful_enable switches it on. A step either judge refuses is
 * reported to the engine's sink and counted. The pump goes on, so one run
 * reports every such step it reaches.
 *
 * The program data is derived from the network as loaded, and from nothing
 * else, over kinds refined by literal equality ([LCYC.6.1]). A pattern's
 * literal tests are its alpha's EQ tests, each `d == X`; a literal equality
 * left in a join test is not read, so the pattern reads more. A pattern reads
 * a fact that satisfies all its literal tests, under the equality the test
 * evaluates ([LCYC.6.1.2]), so a fact's kind is its schema and, for each slot
 * a pattern tests, the class of its value.
 *   reads(r)    r's patterns, positive and negated;
 *   the creation graph has an edge r -> r' when an `emit` of r can make a
 *               fact some pattern of r' reads: unless, for some literal test
 *               `d == X` of the pattern, the emit writes `d` with a literal
 *               that is not X. A value that is no literal, or a slot left to
 *               its default, may be any;
 *   stratum(r)  the length of the longest path ending at r in that graph;
 *   reads(j)    the union of reads(r) over the rules of stratum j.
 * A network whose creation graph has a cycle is not judged, and neither is one
 * with a rule whose right-hand side is native code, which states no emit.
 *
 * The counters of an engine state, for each stratum j:
 *   ext        the artefact's fault-fact site count ([LERR.9.10]) less the
 *              sites that have asserted a fault fact in the pump in progress.
 *              The check keeps that set itself and never reads the engine's
 *              latch, so [LERR.9.5]'s one assertion per site per pump is
 *              judged, not assumed;
 *   food j     the live facts some pattern of reads(j) reads;
 *   unfired j  the activations on the agenda whose rule has stratum j;
 *   todo j     while a firing of a rule of stratum j with n actions is in
 *              progress, n + 1 less the actions it has begun; otherwise 0.
 * The Lean `room` is 0 in every state: no stratum reads a kind it makes.
 * `onNew K j` and `onLoss K j` are both "a pattern of reads(j) reads K".
 *
 * A step of `Lawful` is one of:
 *   a fault-fact assertion with its propagation ([LERR.9.7]);
 *   a turn of ds_rete_run's loop that runs no right-hand side, from its
 *     agenda selection to its end;
 *   the selection of a firing, from the turn's start to its first action;
 *   one action of the firing, with its propagation and its cascade;
 *   the firing's end, through ds_engine_act_complete ([LSCP.3.1]).
 * Its footprint is the patterns that read a fact that entered working memory
 * during the step, and those that read a fact that left it, for any cause; a
 * fact that came and went is in both. A step of `LawfulFiring` is a fault-fact assertion, or
 * a whole turn.
 *
 * Steps are judged inside a host pump only, between
 * ds_rete_fault_fact_pump_begin and ds_rete_fault_fact_pump_end, and each is
 * judged from the state the step before it ended in. The check ends with the
 * tier when an EngineError halts it ([LERR.1.4.7]).
 */
#ifndef LIBDS_RETE_LAWFUL_H
#define LIBDS_RETE_LAWFUL_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "libds.h"
#include "ds_text.h"

#ifdef DS_DEBUG

struct ds_engine;
struct ds_rete_engine;
struct ds_rete_fact;
struct ds_rete_terminal;

/* ---- The judge ------------------------------------------------------ */

/* `food` and `unfired` hold one count per stratum. */
typedef struct {
    uint64_t        ext;
    const uint64_t *food;
    const uint64_t *unfired;
} ds_rete_lawful_state_t;

typedef enum {
    DS_RETE_LAWFUL_DRAIN   = 0,
    DS_RETE_LAWFUL_WORK    = 1,
    DS_RETE_LAWFUL_REFUSED = 2,
} ds_rete_lawful_kind_t;

/* `stratum` is, for WORK, the least stratum that pays; for REFUSED, the lowest
   stratum one of whose counters rose, or `strata` when none rose. `ext_rose`
   is read for REFUSED alone. */
typedef struct {
    ds_rete_lawful_kind_t kind;
    uint32_t              stratum;
    bool                  ext_rose;
} ds_rete_lawful_verdict_t;

/*
 * `LawfulFiring` over the step from `s` to `t`, with `room` 0 on both sides:
 *   drain    ext drops;
 *   work i   ext does not rise, no food or unfired below i rises, and stratum
 *            i pays: food i drops, or food i does not rise and unfired i
 *            drops.
 * The kind answered is the first that holds: drain, then work i for the least
 * i. A step is lawful when any holds.
 */
ds_rete_lawful_verdict_t ds_rete_lawful_firing(const ds_rete_lawful_state_t *s,
                                               const ds_rete_lawful_state_t *t,
                                               uint32_t                      strata);

/* `food`, `unfired` and `todo` hold one count per stratum. */
typedef struct {
    uint64_t        ext;
    const uint64_t *food;
    const uint64_t *unfired;
    const uint64_t *todo;
} ds_rete_lawful_step_state_t;

/* `grow` is absent: `room` is 0 in every state, so it never drops. */
typedef enum {
    DS_RETE_LAWFUL_STEP_DRAIN   = 0,
    DS_RETE_LAWFUL_STEP_FIRE    = 1,
    DS_RETE_LAWFUL_STEP_EAT     = 2,
    DS_RETE_LAWFUL_STEP_PASS    = 3,
    DS_RETE_LAWFUL_STEP_REFUSED = 4,
} ds_rete_lawful_step_kind_t;

/* `stratum` is the kind's `i`, for FIRE, EAT and PASS. The rest are read for
   REFUSED, each `strata` when it names no stratum:
     reach      the lowest stratum whose reads meet the footprint;
     local      the lowest stratum the footprint spares in which `food` or
                `unfired` rose, which no kind but `drain` admits;
     todo_rose  the lowest stratum whose `todo` rose, which admits no kind at
                any stratum above it. */
typedef struct {
    ds_rete_lawful_step_kind_t kind;
    uint32_t                   stratum;
    bool                       ext_rose;
    uint32_t                   reach;
    uint32_t                   local;
    uint32_t                   todo_rose;
} ds_rete_lawful_step_verdict_t;

/*
 * `Lawful` over the step from `s` to `t`, whose footprint is `cr` (what a
 * created fact is) and `rm` (what a removed fact is), each `words` 64-bit
 * words of a bit per member; `reads` is `strata` such sets, reads(j) for each
 * stratum j. The check's members are patterns. With `room` 0:
 *   drain   ext drops;
 *   fire i  no food or unfired rises anywhere, and unfired i drops;
 *   eat i   the step is Local and its footprint Upward from i, and food i
 *           drops;
 *   pass i  the same, with food i and unfired i not rising and todo i
 *           dropping;
 * and fire, eat and pass also ask that ext does not rise and no todo below i
 * rises. Local: no food or unfired rises in a stratum whose reads meet
 * neither cr nor rm. Upward from i: no stratum below i reads a member of cr
 * or rm. The kind answered is the first that holds: drain, then for i from 0
 * upward eat i, fire i, pass i. A step is lawful when any holds.
 */
ds_rete_lawful_step_verdict_t ds_rete_lawful_step(
    const ds_rete_lawful_step_state_t *s,
    const ds_rete_lawful_step_state_t *t,
    const uint64_t                    *cr,
    const uint64_t                    *rm,
    const uint64_t                    *reads,
    uint32_t                           words,
    uint32_t                           strata);

/* ---- The switch, and what a run collects ---------------------------- */

typedef enum {
    /* A step that is not lawful, where it happens: the step, its rule and the
       rule's stratum, each stratum's reads, and every counter at both ends. */
    DS_RETE_LAWFUL_RECORD_FAILURE = 0,
    /* What the engine judged, when its check is freed. */
    DS_RETE_LAWFUL_RECORD_CENSUS  = 1,
} ds_rete_lawful_record_t;

/* `text` is `len` bytes of lines, each ended by a newline, and is the
   caller's only until the sink returns. */
typedef void (*ds_rete_lawful_sink_fn)(void                    *ctx,
                                       ds_rete_lawful_record_t  kind,
                                       const char              *text,
                                       size_t                   len);

/* Switch the check on for `engine`, or give a check already on another sink.
   A NULL sink counts and reports to nobody. The program data is derived here
   when a network is loaded, and again at each ds_rete_load_network. */
ds_result_t ds_rete_lawful_enable(struct ds_rete_engine  *engine,
                                  ds_rete_lawful_sink_fn  sink,
                                  void                   *ctx);

/* The same switch for a caller that holds the DS engine. */
ds_result_t ds_engine_lawful_enable(struct ds_engine       *engine,
                                    ds_rete_lawful_sink_fn  sink,
                                    void                   *ctx);

/* The process-wide default. While it is on, every engine made starts with the
   check on, reporting to `sink` with `ctx`, as if ds_rete_lawful_enable had
   been called on it as it was made; `on` false turns the default off. An
   engine made before the call keeps the switch it has. A clone is an engine
   made, so it takes the default in force when it is made, not its source's
   switch. The default is read without a lock: set it while no other thread
   makes an engine. */
void ds_rete_lawful_set_default(bool                    on,
                                ds_rete_lawful_sink_fn  sink,
                                void                   *ctx);

/* For ds_rete_engine_create: switch the check on for `engine` when the default
   is on. */
ds_result_t ds_rete_lawful_take_default(struct ds_rete_engine *engine);

typedef enum {
    DS_RETE_LAWFUL_NO_NETWORK     = 0,  /* nothing is loaded */
    DS_RETE_LAWFUL_JUDGED         = 1,
    DS_RETE_LAWFUL_CREATION_CYCLE = 2,  /* not judged */
    DS_RETE_LAWFUL_NATIVE_RHS     = 3,  /* not judged */
    /* Not judged: an activation's terminal is none the engine owns, so the
       network was wired by hand past the loader. */
    DS_RETE_LAWFUL_UNOWNED_RULE   = 4,
    /* Not judged: the check could not allocate its own tables. */
    DS_RETE_LAWFUL_NO_MEMORY      = 5,
} ds_rete_lawful_program_t;

typedef struct {
    ds_rete_lawful_program_t program;
    uint32_t rules;
    uint32_t strata;
    /* LawfulFiring, over whole turns. */
    uint64_t drain;      /* steps found `drain` */
    uint64_t work;       /* steps found `work i`, over every i */
    /* Lawful, over every step: each kind, over every i. */
    uint64_t step_drain;
    uint64_t step_fire;
    uint64_t step_eat;
    uint64_t step_pass;
    uint64_t failures;   /* steps refused, by either judge */
    bool     halted;     /* the tier halted, and the check ended with it */
} ds_rete_lawful_census_t;

/* False when the check is off for `engine`. */
bool ds_rete_lawful_census(const struct ds_rete_engine *engine,
                           ds_rete_lawful_census_t     *out);

/* The census as the sink receives it: the program's verdict with its reason
   and, for a creation cycle, the rules of one cycle and, on each edge, the
   pattern the emit meets, its schema and its literal tests; then the steps of
   each judge by the kind found, and the failures. */
void ds_rete_lawful_census_text(const struct ds_rete_engine *engine,
                                ds_text_t                   *out);

/* The stratum of the rule named `rule`. False when the check is off, the
   program is not judged, or no rule has the name. */
bool ds_rete_lawful_stratum(const struct ds_rete_engine *engine,
                            const char                  *rule,
                            uint32_t                    *out);

/* For the check's own fixture, which shows that a wrong stratum map is
   caught: give each of the `n` named rules the stratum beside it, in place of
   the derived one. Nothing else calls it. */
ds_result_t ds_rete_lawful_fixture_strata(struct ds_rete_engine *engine,
                                          const char *const     *rules,
                                          const uint32_t        *strata,
                                          uint32_t               n);

/* ---- The engine's calls --------------------------------------------- */

/* How a turn of ds_rete_run's loop ended. */
typedef enum {
    DS_RETE_LAWFUL_TURN_FIRED      = 0,
    DS_RETE_LAWFUL_TURN_REFRACTED  = 1,  /* discarded ([IRET.11.3]) */
    DS_RETE_LAWFUL_TURN_WITHHELD   = 2,  /* the guard's condition ([LLOG.3.11.1]) */
    DS_RETE_LAWFUL_TURN_SUPPRESSED = 3,  /* edge-once ([LTIM.2.5.1]) */
    DS_RETE_LAWFUL_TURN_UNFIRED    = 4,  /* no memory, or no token, to fire with */
} ds_rete_lawful_turn_t;

void ds_rete_lawful_network_loaded(struct ds_rete_engine *engine);
void ds_rete_lawful_pump_begin(struct ds_rete_engine *engine);
void ds_rete_lawful_pump_end(struct ds_rete_engine *engine);
void ds_rete_lawful_run_begin(struct ds_rete_engine *engine);
/* Before ds_rete_run's drain: the state the turn's steps are judged from,
   counted when no step of this run has left one. */
void ds_rete_lawful_before_drain(struct ds_rete_engine *engine);
/* After each fault-fact assertion, its propagation complete. */
void ds_rete_lawful_fault_asserted(struct ds_rete_engine *engine,
                                   bool type_error, uint32_t node,
                                   const char *rule);
/* A fact entered working memory, or left it, its slots still its own. */
void ds_rete_lawful_wm_created(struct ds_rete_engine     *engine,
                               const struct ds_rete_fact *fact);
void ds_rete_lawful_wm_removed(struct ds_rete_engine     *engine,
                               const struct ds_rete_fact *fact);
/* After a turn's selection, before what its terminal runs. */
void ds_rete_lawful_selected(struct ds_rete_engine         *engine,
                             const struct ds_rete_terminal *terminal);
/* Before each action of a firing begins. */
void ds_rete_lawful_action_begin(struct ds_rete_engine *engine);
/* After a firing's last action, whichever way its actions ended. */
void ds_rete_lawful_actions_end(struct ds_rete_engine *engine);
/* At the end of a turn, whichever way it ends: for a turn that fired, after
   the firing's end. */
void ds_rete_lawful_turn_end(struct ds_rete_engine         *engine,
                             const struct ds_rete_terminal *terminal,
                             ds_rete_lawful_turn_t          how);
/* Hands the census to the sink, then frees the check. */
void ds_rete_lawful_free(struct ds_rete_engine *engine);

#  define DS_RETE_LAWFUL(call) call
#else
#  define DS_RETE_LAWFUL(call) ((void)0)
#endif /* DS_DEBUG */

#endif /* LIBDS_RETE_LAWFUL_H */
