/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * rete/lawful.c — the step check (rete/lawful.h).
 */
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "libds.h"
#include "ds_alloc.h"
#include "ds_text.h"

#include "rete/action.h"
#include "rete/agenda.h"
#include "rete/alpha.h"
#include "rete/beta.h"
#include "rete/engine.h"
#include "rete/fact.h"
#include "rete/lawful.h"
#include "rete/schema.h"
#include "rete/terminal.h"

#ifdef DS_DEBUG

#define NO_INDEX UINT32_MAX

typedef struct {
    const ds_rete_terminal_t *terminal;
    uint32_t                  stratum;
} lawful_rule_t;

typedef struct {
    const ds_rete_terminal_t *terminal;
    uint32_t                  rule;
} lawful_addr_t;

/* A pattern of a rule: a node of its join chain, positive or negated. Its
   literal tests are its alpha's EQ tests, each `slot == literal`; a literal
   equality left in a join test is not read, so the pattern reads more. */
typedef struct {
    uint32_t                    rule;
    uint32_t                    schema;
    const ds_rete_alpha_node_t *alpha;
} lawful_pattern_t;

/* One edge of the creation graph: an emit of `from` makes a fact `pattern`, a
   pattern of `to`, reads. */
typedef struct {
    uint32_t from;
    uint32_t pattern;
    uint32_t to;
} lawful_edge_t;

/* A fault site ([LERR.9.5]). The rule text is a copy: the fault fact's own is
   freed when a handler withdraws the fact. */
typedef struct {
    bool     type_error;
    uint32_t node;
    char    *rule;
} lawful_site_t;

/* Where a step ends. */
typedef enum {
    LAWFUL_AT_FAULT      = 0,  /* a fault-fact assertion */
    LAWFUL_AT_TURN       = 1,  /* the end of a turn */
    LAWFUL_AT_SELECTION  = 2,  /* a firing's selection */
    LAWFUL_AT_ACTION     = 3,  /* one action of a firing */
    LAWFUL_AT_FIRING_END = 4,  /* a firing's end, which ends its turn */
} lawful_at_t;

/* The step under judgment. `action` is the action that ended, counted from 1,
   of `actions`. */
typedef struct {
    lawful_at_t           at;
    ds_rete_lawful_turn_t how;
    const char           *rule;
    uint32_t              node;
    uint32_t              action;
    uint32_t              actions;
} lawful_step_t;

struct ds_rete_lawful {
    ds_rete_lawful_sink_fn sink;
    void                  *sink_ctx;

    /* The program data, over kinds refined by literal equality: a fact's kind
       is its schema and, for each slot a pattern tests against a literal, the
       literal's class. A set of patterns is `words` 64-bit words, a bit per
       pattern, and a set of rules is `rwords`, a bit per rule. */
    ds_rete_lawful_program_t program;
    uint32_t       rule_n;
    lawful_rule_t *rules;          /* in the order the engine owns its terminals */
    lawful_addr_t *by_address;     /* the same rules, ascending by terminal address */
    uint32_t       schema_n;
    uint32_t       pattern_n;
    lawful_pattern_t *patterns;
    /* Schema s's patterns are schema_patterns[schema_first[s] ..
       schema_first[s + 1]). */
    uint32_t      *schema_first;
    uint32_t      *schema_patterns;
    uint32_t       words;
    uint64_t      *reads;          /* a set of patterns per rule */
    uint32_t       rwords;
    uint64_t      *succ;           /* a set of rules per rule: the creation edges */
    uint32_t       strata;
    uint64_t      *stratum_reads;  /* a set of patterns per stratum */
    uint32_t       native_rule;    /* NATIVE_RHS: the first such rule */
    lawful_edge_t *cycle;          /* CREATION_CYCLE: one cycle, in creation order */
    uint32_t       cycle_n;

    /* The sites that have asserted a fault fact in the pump in progress. */
    lawful_site_t *sites;
    uint32_t       site_n;
    uint32_t       site_cap;

    /* The firing in progress: its rule, its actions, the actions it has begun,
       and whether the last begun is yet to be judged. */
    bool      firing;
    uint32_t  firing_rule;
    uint32_t  firing_actions;
    uint32_t  firing_begun;
    bool      action_open;

    /* `turn` is the state LawfulFiring judges the next step from, and `step`
       the state Lawful does, while `cur_valid`; `next` is the state a step
       ends in. `cr` and `rm` are the footprint since `step`. */
    bool      in_pump;
    bool      cur_valid;
    bool      halted;
    uint64_t  turn_ext;
    uint64_t *turn_food;
    uint64_t *turn_unfired;
    uint64_t  step_ext;
    uint64_t *step_food;
    uint64_t *step_unfired;
    uint64_t *step_todo;
    uint64_t  next_ext;
    uint64_t *next_food;
    uint64_t *next_unfired;
    uint64_t *next_todo;
    uint64_t *cr;
    uint64_t *rm;
    uint64_t *seen;                /* scratch: per stratum, the fact last counted */

    uint64_t  drain;
    uint64_t  work_total;
    uint64_t *work;                /* per stratum of the program in hand */
    uint64_t  step_drain;
    uint64_t  step_fire;
    uint64_t  step_eat;
    uint64_t  step_pass;
    uint64_t  failures;
};

/* ---- Sets of patterns and of rules ----------------------------------- */

static uint64_t *set_at(uint64_t *sets, uint32_t words, uint32_t i)
{
    return sets + (size_t)i * words;
}

static const uint64_t *cset_at(const uint64_t *sets, uint32_t words, uint32_t i)
{
    return sets + (size_t)i * words;
}

static bool set_has(const uint64_t *set, uint32_t id)
{
    return ((set[id >> 6] >> (id & 63u)) & 1u) != 0;
}

static void set_add(uint64_t *set, uint32_t id)
{
    set[id >> 6] |= (uint64_t)1 << (id & 63u);
}

/* ---- The judges ------------------------------------------------------- */

ds_rete_lawful_verdict_t ds_rete_lawful_firing(const ds_rete_lawful_state_t *s,
                                               const ds_rete_lawful_state_t *t,
                                               uint32_t                      strata)
{
    ds_rete_lawful_verdict_t v = { DS_RETE_LAWFUL_REFUSED, strata, false };
    if (t->ext < s->ext) {
        v.kind    = DS_RETE_LAWFUL_DRAIN;
        v.stratum = 0;
        return v;
    }
    v.ext_rose = t->ext > s->ext;
    for (uint32_t i = 0; i < strata; i++) {
        /* No food or unfired below i has risen: the loop left at the first
           that did. */
        const bool food_drops    = t->food[i] < s->food[i];
        const bool food_rises    = t->food[i] > s->food[i];
        const bool unfired_drops = t->unfired[i] < s->unfired[i];
        const bool unfired_rises = t->unfired[i] > s->unfired[i];
        if (!v.ext_rose && (food_drops || (!food_rises && unfired_drops))) {
            v.kind    = DS_RETE_LAWFUL_WORK;
            v.stratum = i;
            return v;
        }
        if (food_rises || unfired_rises) {
            v.stratum = i;
            return v;
        }
    }
    return v;
}

ds_rete_lawful_step_verdict_t ds_rete_lawful_step(
    const ds_rete_lawful_step_state_t *s,
    const ds_rete_lawful_step_state_t *t,
    const uint64_t                    *cr,
    const uint64_t                    *rm,
    const uint64_t                    *reads,
    uint32_t                           words,
    uint32_t                           strata)
{
    ds_rete_lawful_step_verdict_t v = {
        DS_RETE_LAWFUL_STEP_REFUSED, strata, false, strata, strata, strata,
    };
    if (t->ext < s->ext) {
        v.kind    = DS_RETE_LAWFUL_STEP_DRAIN;
        v.stratum = 0;
        return v;
    }
    v.ext_rose = t->ext > s->ext;

    /* A stratum is reached when its reads meet the footprint, and spared
       otherwise. `rises` is a food or unfired rise anywhere. */
    bool rises = false;
    for (uint32_t j = 0; j < strata; j++) {
        const uint64_t *rj      = cset_at(reads, words, j);
        bool            reached = false;
        for (uint32_t w = 0; w < words && !reached; w++)
            reached = ((cr[w] | rm[w]) & rj[w]) != 0;
        const bool up = t->food[j] > s->food[j] || t->unfired[j] > s->unfired[j];
        if (reached && v.reach == strata) v.reach = j;
        if (!reached && up && v.local == strata) v.local = j;
        if (t->todo[j] > s->todo[j] && v.todo_rose == strata) v.todo_rose = j;
        rises = rises || up;
    }
    if (v.ext_rose) return v;

    const bool local = v.local == strata;
    /* No todo below i rises while i <= todo_rose. */
    for (uint32_t i = 0; i < strata && i <= v.todo_rose; i++) {
        const bool upward = i <= v.reach;
        if (local && upward && t->food[i] < s->food[i]) {
            v.kind    = DS_RETE_LAWFUL_STEP_EAT;
            v.stratum = i;
            return v;
        }
        if (!rises && t->unfired[i] < s->unfired[i]) {
            v.kind    = DS_RETE_LAWFUL_STEP_FIRE;
            v.stratum = i;
            return v;
        }
        if (local && upward && t->food[i] <= s->food[i]
                && t->unfired[i] <= s->unfired[i] && t->todo[i] < s->todo[i]) {
            v.kind    = DS_RETE_LAWFUL_STEP_PASS;
            v.stratum = i;
            return v;
        }
    }
    return v;
}

/* ---- The program data ------------------------------------------------- */

static void program_free(struct ds_rete_lawful *L)
{
    DS_FREE(L->rules);
    DS_FREE(L->by_address);
    DS_FREE(L->patterns);
    DS_FREE(L->schema_first);
    DS_FREE(L->schema_patterns);
    DS_FREE(L->reads);
    DS_FREE(L->succ);
    DS_FREE(L->stratum_reads);
    DS_FREE(L->cycle);
    DS_FREE(L->turn_food);
    DS_FREE(L->turn_unfired);
    DS_FREE(L->step_food);
    DS_FREE(L->step_unfired);
    DS_FREE(L->step_todo);
    DS_FREE(L->next_food);
    DS_FREE(L->next_unfired);
    DS_FREE(L->next_todo);
    DS_FREE(L->cr);
    DS_FREE(L->rm);
    DS_FREE(L->seen);
    DS_FREE(L->work);
    L->rules           = NULL;
    L->by_address      = NULL;
    L->patterns        = NULL;
    L->schema_first    = NULL;
    L->schema_patterns = NULL;
    L->reads           = NULL;
    L->succ            = NULL;
    L->stratum_reads   = NULL;
    L->cycle         = NULL;
    L->turn_food     = NULL;
    L->turn_unfired  = NULL;
    L->step_food     = NULL;
    L->step_unfired  = NULL;
    L->step_todo     = NULL;
    L->next_food     = NULL;
    L->next_unfired  = NULL;
    L->next_todo     = NULL;
    L->cr            = NULL;
    L->rm            = NULL;
    L->seen          = NULL;
    L->work          = NULL;
    L->rule_n        = 0;
    L->schema_n      = 0;
    L->pattern_n     = 0;
    L->words         = 0;
    L->rwords        = 0;
    L->strata        = 0;
    L->cycle_n       = 0;
    L->native_rule   = NO_INDEX;
    L->cur_valid     = false;
    L->firing        = false;
    L->action_open   = false;
}

static int addr_cmp(const void *a, const void *b)
{
    const uintptr_t x = (uintptr_t)((const lawful_addr_t *)a)->terminal;
    const uintptr_t y = (uintptr_t)((const lawful_addr_t *)b)->terminal;
    return x < y ? -1 : x > y;
}

static uint32_t rule_of(const struct ds_rete_lawful *L,
                        const ds_rete_terminal_t    *terminal)
{
    const uintptr_t key = (uintptr_t)terminal;
    uint32_t lo = 0, hi = L->rule_n;
    while (lo < hi) {
        const uint32_t  mid = lo + (hi - lo) / 2u;
        const uintptr_t at  = (uintptr_t)L->by_address[mid].terminal;
        if (at == key) return L->by_address[mid].rule;
        if (at < key) lo = mid + 1u;
        else          hi = mid;
    }
    return NO_INDEX;
}

static const char *rule_name(const struct ds_rete_lawful *L, uint32_t rule)
{
    const ds_rete_terminal_t *t = L->rules[rule].terminal;
    return t != NULL && t->rule_name != NULL ? t->rule_name : "";
}

static uint32_t rule_named(const struct ds_rete_lawful *L, const char *name)
{
    if (name == NULL) return NO_INDEX;
    for (uint32_t i = 0; i < L->rule_n; i++)
        if (strcmp(rule_name(L, i), name) == 0) return i;
    return NO_INDEX;
}

/* What ds_rete_run runs for the terminal is native code, not its actions. */
static bool terminal_is_native(const ds_rete_terminal_t *t)
{
    return t->rhs_fn != NULL || (t->action_count == 0 && t->fire_fn != NULL);
}

/* What a literal expression evaluates to. False for any other expression. */
static bool literal_of(const ds_rete_expr_t *x, ds_rete_val_t *out)
{
    switch (x->kind) {
    case DS_RETE_EXPR_LIT_INT:   *out = ds_rete_val_int(x->lit_int);     break;
    case DS_RETE_EXPR_LIT_FLOAT: *out = ds_rete_val_float(x->lit_float); break;
    case DS_RETE_EXPR_LIT_BOOL:  *out = ds_rete_val_bool(x->lit_bool);   break;
    case DS_RETE_EXPR_LIT_NULL:  *out = ds_rete_val_null();              break;
    case DS_RETE_EXPR_LIT_TIME:  *out = ds_rete_val_time(x->lit_time, 0); break;
    case DS_RETE_EXPR_LIT_STR:
        if (x->lit_str == NULL) return false;
        *out = ds_rete_val_str(x->lit_str, (uint32_t)strlen(x->lit_str));
        break;
    default:
        return false;
    }
    return true;
}

/* The expression an emit writes `slot` with, or NULL when it leaves the slot
   to its default. */
static const ds_rete_expr_t *assigned(const ds_rete_action_t *act, uint8_t slot)
{
    for (uint32_t a = 0; a < act->assign_count; a++)
        if (act->assigns[a].slot_index == slot) return act->assigns[a].expr;
    return NULL;
}

static bool is_emit(const ds_rete_action_t *act, uint32_t schema_n)
{
    return (act->kind == DS_RETE_ACTION_ASSERT
            || act->kind == DS_RETE_ACTION_LOGICAL_ASSERT)
        && act->schema_id < schema_n;
}

/* An emit of `p`'s schema can make a fact `p` reads unless, for some literal
   test `d == X` of `p`, it writes `d` with a literal that is not X: a literal
   in another class, or in none ([LCYC.6.1.2]). An expression, an interpolated
   value, a slot read or a default may have any class. */
static bool emit_meets(const ds_rete_action_t *act, const lawful_pattern_t *p)
{
    const ds_rete_alpha_node_t *a = p->alpha;
    for (uint32_t i = 0; i < a->test_count; i++) {
        const ds_rete_alpha_test_t *t = &a->tests[i];
        if (t->kind != DS_RETE_ALPHA_EQ) continue;
        const ds_rete_expr_t *x = assigned(act, t->slot_index);
        ds_rete_val_t         y;
        if (x != NULL && literal_of(x, &y)
                && !ds_rete_alpha_literal_eq(&y, &t->literal))
            return false;
    }
    return true;
}

/* Whether `p` reads the fact: the fact satisfies every literal test of `p`. */
static bool fact_meets(const ds_rete_fact_t *f, const lawful_pattern_t *p)
{
    const ds_rete_alpha_node_t *a = p->alpha;
    for (uint32_t i = 0; i < a->test_count; i++) {
        const ds_rete_alpha_test_t *t = &a->tests[i];
        if (t->kind != DS_RETE_ALPHA_EQ) continue;
        if (t->slot_index >= f->schema->slot_count
                || !ds_rete_alpha_literal_eq(&f->slots[t->slot_index],
                                             &t->literal))
            return false;
    }
    return true;
}

static bool succ_has(const struct ds_rete_lawful *L, uint32_t from, uint32_t to)
{
    return set_has(cset_at(L->succ, L->rwords, from), to);
}

/* The patterns of the rules: the nodes of each rule's join chain, leaf to
   root, a negated pattern being a node over the same kind of alpha as a
   positive one. Written into `into` unless it is NULL; their number. */
static uint32_t collect_patterns(const ds_rete_engine_t      *engine,
                                 const struct ds_rete_lawful *L,
                                 lawful_pattern_t            *into)
{
    uint32_t n = 0;
    for (uint32_t b = 0; b < engine->owned_beta_count; b++) {
        const ds_rete_beta_node_t *leaf = engine->owned_betas[b];
        if (leaf == NULL) continue;
        for (uint32_t c = 0; c < leaf->terminal_child_count; c++) {
            const uint32_t r = leaf->terminal_children[c] != NULL
                ? rule_of(L, leaf->terminal_children[c]) : NO_INDEX;
            if (r == NO_INDEX) continue;
            for (const ds_rete_beta_node_t *node = leaf; node != NULL;
                    node = node->left_parent) {
                const ds_rete_alpha_node_t *a = node->right_alpha;
                if (a == NULL || a->schema_id >= L->schema_n) continue;
                if (into != NULL) {
                    into[n].rule   = r;
                    into[n].schema = a->schema_id;
                    into[n].alpha  = a;
                }
                n++;
            }
        }
    }
    return n;
}

/* The rules, their patterns, what each reads, and the creation edges. False
   when memory ran out. */
static bool derive_rules(const ds_rete_engine_t *engine,
                         struct ds_rete_lawful  *L)
{
    L->rule_n   = engine->owned_terminal_count;
    L->schema_n = (uint32_t)engine->schema_count;

    const size_t rn = L->rule_n ? L->rule_n : 1u;
    L->rules      = DS_CALLOC(rn, sizeof(*L->rules));
    L->by_address = DS_CALLOC(rn, sizeof(*L->by_address));
    if (!L->rules || !L->by_address) return false;

    for (uint32_t i = 0; i < L->rule_n; i++) {
        const ds_rete_terminal_t *t = engine->owned_terminals[i];
        L->rules[i].terminal      = t;
        L->by_address[i].terminal = t;
        L->by_address[i].rule     = i;
        if (t != NULL && L->native_rule == NO_INDEX && terminal_is_native(t))
            L->native_rule = i;
    }
    qsort(L->by_address, L->rule_n, sizeof(*L->by_address), addr_cmp);

    /* The patterns, counted and then taken, and each schema's. */
    L->pattern_n = collect_patterns(engine, L, NULL);
    const size_t pn = L->pattern_n ? L->pattern_n : 1u;
    L->patterns        = DS_CALLOC(pn, sizeof(*L->patterns));
    L->schema_first    = DS_CALLOC((size_t)L->schema_n + 1u,
                                   sizeof(*L->schema_first));
    L->schema_patterns = DS_CALLOC(pn, sizeof(*L->schema_patterns));
    if (!L->patterns || !L->schema_first || !L->schema_patterns) return false;
    (void)collect_patterns(engine, L, L->patterns);

    for (uint32_t p = 0; p < L->pattern_n; p++)
        L->schema_first[L->patterns[p].schema + 1u]++;
    for (uint32_t s = 0; s < L->schema_n; s++)
        L->schema_first[s + 1u] += L->schema_first[s];
    uint32_t *fill = DS_CALLOC((size_t)L->schema_n + 1u, sizeof(*fill));
    if (fill == NULL) return false;
    for (uint32_t p = 0; p < L->pattern_n; p++) {
        const uint32_t s = L->patterns[p].schema;
        L->schema_patterns[L->schema_first[s] + fill[s]++] = p;
    }
    DS_FREE(fill);

    L->words  = (L->pattern_n + 63u) / 64u;
    if (L->words == 0) L->words = 1;
    L->rwords = (L->rule_n + 63u) / 64u;
    if (L->rwords == 0) L->rwords = 1;
    L->reads = DS_CALLOC(rn * L->words, sizeof(*L->reads));
    L->succ  = DS_CALLOC(rn * L->rwords, sizeof(*L->succ));
    if (!L->reads || !L->succ) return false;
    for (uint32_t p = 0; p < L->pattern_n; p++)
        set_add(set_at(L->reads, L->words, L->patterns[p].rule), p);

    /* r -> r' when some emit of r meets some pattern of r'. */
    for (uint32_t r = 0; r < L->rule_n; r++) {
        const ds_rete_terminal_t *t = L->rules[r].terminal;
        if (t == NULL) continue;
        uint64_t *succ = set_at(L->succ, L->rwords, r);
        for (uint32_t a = 0; a < t->action_count; a++) {
            const ds_rete_action_t *act = &t->actions[a];
            if (!is_emit(act, L->schema_n)) continue;
            for (uint32_t k = L->schema_first[act->schema_id];
                    k < L->schema_first[act->schema_id + 1u]; k++) {
                const lawful_pattern_t *p = &L->patterns[L->schema_patterns[k]];
                if (emit_meets(act, p)) set_add(succ, p->rule);
            }
        }
    }
    return true;
}

/* The pattern of `to` an emit of `from` meets, the first in emit and pattern
   order; NO_INDEX when there is no edge. */
static uint32_t edge_pattern(const struct ds_rete_lawful *L, uint32_t from,
                             uint32_t to)
{
    const ds_rete_terminal_t *t = L->rules[from].terminal;
    if (t == NULL) return NO_INDEX;
    for (uint32_t a = 0; a < t->action_count; a++) {
        const ds_rete_action_t *act = &t->actions[a];
        if (!is_emit(act, L->schema_n)) continue;
        for (uint32_t k = L->schema_first[act->schema_id];
                k < L->schema_first[act->schema_id + 1u]; k++) {
            const uint32_t p = L->schema_patterns[k];
            if (L->patterns[p].rule == to && emit_meets(act, &L->patterns[p]))
                return p;
        }
    }
    return NO_INDEX;
}

/* One cycle of the creation graph, through rules the ordering below could
   not finish: each such rule has an edge from another such rule, so the walk
   against the edges meets a rule twice. The lowest index is taken at every
   choice. False when memory ran out. */
static bool cycle_find(struct ds_rete_lawful *L, const bool *done)
{
    uint32_t      *seen = DS_MALLOC((size_t)L->rule_n * sizeof(*seen));
    lawful_edge_t *path = DS_MALLOC(((size_t)L->rule_n + 1u) * sizeof(*path));
    bool           ok   = false;
    if (seen == NULL || path == NULL) goto out;
    for (uint32_t r = 0; r < L->rule_n; r++) seen[r] = NO_INDEX;

    /* `seen` is each rule's place on the path. The walk stops at the rule it
       has met before, and the cycle is the path from that place on. */
    uint32_t cur = 0;
    while (done[cur]) cur++;
    uint32_t n = 0;
    while (seen[cur] == NO_INDEX) {
        seen[cur] = n;
        uint32_t maker = 0;
        while (done[maker] || !succ_has(L, maker, cur)) maker++;
        path[n].from    = maker;
        path[n].pattern = edge_pattern(L, maker, cur);
        path[n].to      = cur;
        n++;
        cur = maker;
    }
    const uint32_t start = seen[cur];

    L->cycle_n = n - start;
    L->cycle   = DS_MALLOC((size_t)L->cycle_n * sizeof(*L->cycle));
    if (L->cycle == NULL) { L->cycle_n = 0; goto out; }
    for (uint32_t k = 0; k < L->cycle_n; k++) L->cycle[k] = path[n - 1u - k];
    ok = true;

out:
    DS_FREE(seen);
    DS_FREE(path);
    return ok;
}

/*
 * Each rule's stratum, the length of the longest creation path ending at it,
 * by a topological order of the creation graph: 0 for a rule no edge enters,
 * and otherwise one more than the highest stratum with an edge into it.
 * *acyclic is false when the order cannot finish, and L->cycle then holds one
 * cycle. False when memory ran out.
 */
static bool derive_strata(struct ds_rete_lawful *L, bool *acyclic)
{
    const size_t rn = L->rule_n ? L->rule_n : 1u;
    uint32_t *wait  = DS_CALLOC(rn, sizeof(*wait));
    bool     *done  = DS_CALLOC(rn, sizeof(*done));
    uint32_t *queue = DS_CALLOC(rn, sizeof(*queue));
    bool      ok    = false;
    if (!wait || !done || !queue) goto out;

    /* A rule waits on each rule with an edge into it, itself included. */
    for (uint32_t from = 0; from < L->rule_n; from++)
        for (uint32_t to = 0; to < L->rule_n; to++)
            if (succ_has(L, from, to)) wait[to]++;

    uint32_t head = 0, tail = 0;
    for (uint32_t r = 0; r < L->rule_n; r++)
        if (wait[r] == 0) queue[tail++] = r;
    while (head < tail) {
        const uint32_t r = queue[head++];
        done[r] = true;
        for (uint32_t to = 0; to < L->rule_n; to++) {
            if (!succ_has(L, r, to)) continue;
            if (L->rules[to].stratum < L->rules[r].stratum + 1u)
                L->rules[to].stratum = L->rules[r].stratum + 1u;
            if (--wait[to] == 0) queue[tail++] = to;
        }
    }

    *acyclic = head == L->rule_n;
    ok = *acyclic || cycle_find(L, done);

out:
    DS_FREE(wait);
    DS_FREE(done);
    DS_FREE(queue);
    return ok;
}

/* Everything sized by the strata or the patterns, from each rule's stratum as
   it stands. False when memory ran out. */
static bool strata_bind(struct ds_rete_lawful *L)
{
    DS_FREE(L->stratum_reads);
    DS_FREE(L->turn_food);
    DS_FREE(L->turn_unfired);
    DS_FREE(L->step_food);
    DS_FREE(L->step_unfired);
    DS_FREE(L->step_todo);
    DS_FREE(L->next_food);
    DS_FREE(L->next_unfired);
    DS_FREE(L->next_todo);
    DS_FREE(L->cr);
    DS_FREE(L->rm);
    DS_FREE(L->seen);
    DS_FREE(L->work);

    L->strata = 0;
    for (uint32_t r = 0; r < L->rule_n; r++)
        if (L->rules[r].stratum + 1u > L->strata)
            L->strata = L->rules[r].stratum + 1u;

    const size_t jn = L->strata ? L->strata : 1u;
    L->stratum_reads = DS_CALLOC(jn * L->words, sizeof(*L->stratum_reads));
    L->turn_food     = DS_CALLOC(jn, sizeof(*L->turn_food));
    L->turn_unfired  = DS_CALLOC(jn, sizeof(*L->turn_unfired));
    L->step_food     = DS_CALLOC(jn, sizeof(*L->step_food));
    L->step_unfired  = DS_CALLOC(jn, sizeof(*L->step_unfired));
    L->step_todo     = DS_CALLOC(jn, sizeof(*L->step_todo));
    L->next_food     = DS_CALLOC(jn, sizeof(*L->next_food));
    L->next_unfired  = DS_CALLOC(jn, sizeof(*L->next_unfired));
    L->next_todo     = DS_CALLOC(jn, sizeof(*L->next_todo));
    L->cr            = DS_CALLOC(L->words, sizeof(*L->cr));
    L->rm            = DS_CALLOC(L->words, sizeof(*L->rm));
    L->seen          = DS_CALLOC(jn, sizeof(*L->seen));
    L->work          = DS_CALLOC(jn, sizeof(*L->work));
    L->cur_valid     = false;
    L->firing        = false;
    L->action_open   = false;
    if (!L->stratum_reads || !L->turn_food || !L->turn_unfired
            || !L->step_food || !L->step_unfired || !L->step_todo
            || !L->next_food || !L->next_unfired || !L->next_todo
            || !L->cr || !L->rm || !L->seen || !L->work)
        return false;

    for (uint32_t r = 0; r < L->rule_n; r++) {
        uint64_t       *into = set_at(L->stratum_reads, L->words,
                                      L->rules[r].stratum);
        const uint64_t *from = set_at(L->reads, L->words, r);
        for (uint32_t w = 0; w < L->words; w++) into[w] |= from[w];
    }
    return true;
}

static void derive(const ds_rete_engine_t *engine, struct ds_rete_lawful *L)
{
    program_free(L);
    if (engine->owned_alpha_count == 0 && engine->owned_beta_count == 0
            && engine->owned_terminal_count == 0) {
        L->program = DS_RETE_LAWFUL_NO_NETWORK;
        return;
    }
    if (!derive_rules(engine, L)) goto no_memory;
    if (L->native_rule != NO_INDEX) {
        L->program = DS_RETE_LAWFUL_NATIVE_RHS;
        return;
    }
    bool acyclic = false;
    if (!derive_strata(L, &acyclic)) goto no_memory;
    if (!acyclic) {
        L->program = DS_RETE_LAWFUL_CREATION_CYCLE;
        return;
    }
    if (!strata_bind(L)) goto no_memory;
    L->program = DS_RETE_LAWFUL_JUDGED;
    return;

no_memory:
    program_free(L);
    L->program = DS_RETE_LAWFUL_NO_MEMORY;
}

/* ---- The sites -------------------------------------------------------- */

static void sites_clear(struct ds_rete_lawful *L)
{
    for (uint32_t i = 0; i < L->site_n; i++) DS_FREE(L->sites[i].rule);
    L->site_n = 0;
}

static bool site_held(const struct ds_rete_lawful *L, bool type_error,
                      uint32_t node, const char *rule)
{
    for (uint32_t i = 0; i < L->site_n; i++) {
        const lawful_site_t *s = &L->sites[i];
        if (s->type_error == type_error && s->node == node
                && strcmp(s->rule, rule) == 0)
            return true;
    }
    return false;
}

/* False when memory ran out. */
static bool site_add(struct ds_rete_lawful *L, bool type_error, uint32_t node,
                     const char *rule)
{
    if (L->site_n == L->site_cap) {
        const uint32_t ncap = L->site_cap ? L->site_cap * 2u : 8u;
        lawful_site_t *ns = DS_REALLOC(L->sites, (size_t)ncap * sizeof(*ns));
        if (ns == NULL) return false;
        L->sites    = ns;
        L->site_cap = ncap;
    }
    const size_t n   = strlen(rule) + 1u;
    char        *own = DS_MALLOC(n);
    if (own == NULL) return false;
    memcpy(own, rule, n);
    L->sites[L->site_n].type_error = type_error;
    L->sites[L->site_n].node       = node;
    L->sites[L->site_n].rule       = own;
    L->site_n++;
    return true;
}

/* ---- The counters ----------------------------------------------------- */

/* The engine's state into `next`. False when an activation's terminal is none
   of the program's rules. */
static bool count_next(const ds_rete_engine_t *engine,
                       struct ds_rete_lawful  *L)
{
    L->next_ext = engine->fault_fact_sites > L->site_n
                ? (uint64_t)(engine->fault_fact_sites - L->site_n) : 0u;

    for (uint32_t j = 0; j < L->strata; j++) {
        L->next_food[j]    = 0;
        L->next_unfired[j] = 0;
        L->next_todo[j]    = 0;
        L->seen[j]         = 0;
    }
    /* food j: the live facts some pattern of a stratum-j rule reads, each
       once. seen[j] is the fact, counted from 1, that stratum j last took. */
    const uint32_t wm_n = oa_len(&engine->wm_map);
    for (uint32_t i = 0; i < wm_n; i++) {
        const ds_rete_fact_t *f =
            *(ds_rete_fact_t **)ds_oa_val_at(&engine->wm_map, i);
        if (f == NULL || f->schema == NULL || f->schema->id >= L->schema_n)
            continue;
        const uint32_t sid = f->schema->id;
        for (uint32_t k = L->schema_first[sid]; k < L->schema_first[sid + 1u];
                k++) {
            const lawful_pattern_t *p = &L->patterns[L->schema_patterns[k]];
            const uint32_t          j = L->rules[p->rule].stratum;
            if (L->seen[j] == (uint64_t)i + 1u || !fact_meets(f, p)) continue;
            L->seen[j] = (uint64_t)i + 1u;
            L->next_food[j]++;
        }
    }
    for (uint32_t i = 0; i < engine->agenda.count; i++) {
        const uint32_t r = rule_of(L, engine->agenda.items[i]->terminal);
        if (r == NO_INDEX) return false;
        L->next_unfired[L->rules[r].stratum]++;
    }
    if (L->firing)
        L->next_todo[L->rules[L->firing_rule].stratum] =
            (uint64_t)L->firing_actions + 1u - L->firing_begun;
    return true;
}

static void footprint_clear(struct ds_rete_lawful *L)
{
    memset(L->cr, 0, (size_t)L->words * sizeof(*L->cr));
    memset(L->rm, 0, (size_t)L->words * sizeof(*L->rm));
}

static void take_step(struct ds_rete_lawful *L)
{
    const size_t bytes = (size_t)L->strata * sizeof(uint64_t);
    L->step_ext = L->next_ext;
    memcpy(L->step_food, L->next_food, bytes);
    memcpy(L->step_unfired, L->next_unfired, bytes);
    memcpy(L->step_todo, L->next_todo, bytes);
    footprint_clear(L);
}

static void take_turn(struct ds_rete_lawful *L)
{
    const size_t bytes = (size_t)L->strata * sizeof(uint64_t);
    L->turn_ext = L->next_ext;
    memcpy(L->turn_food, L->next_food, bytes);
    memcpy(L->turn_unfired, L->next_unfired, bytes);
}

/* ---- The reports ------------------------------------------------------ */

static const char *schema_name(const ds_rete_engine_t *engine, uint32_t sid)
{
    const ds_rete_schema_t *s = sid < engine->schema_count
        ? engine->schemas_by_id[sid] : NULL;
    return s != NULL && s->name != NULL ? s->name : "";
}

static void text_literal(ds_text_t *o, const ds_rete_val_t *v)
{
    switch (v->kind) {
    case DS_RETE_VAL_INT:   ds_text_i64(o, v->i);                break;
    case DS_RETE_VAL_FLOAT: ds_text_float(o, v->f);              break;
    case DS_RETE_VAL_BOOL:  ds_text_str(o, v->b ? "true" : "false"); break;
    case DS_RETE_VAL_TIME:  ds_text_i64(o, v->time.utc_ns);      break;
    case DS_RETE_VAL_NULL:  ds_text_str(o, "null");              break;
    case DS_RETE_VAL_STR:
        ds_text_char(o, '"');
        if (v->s.ptr != NULL) ds_text_strn(o, v->s.ptr, v->s.len);
        ds_text_char(o, '"');
        break;
    default:                ds_text_char(o, '?');                break;
    }
}

/* A pattern as the kinds it reads: its schema, then each literal test. */
static void text_pattern(ds_text_t *o, const ds_rete_engine_t *engine,
                         const struct ds_rete_lawful *L, uint32_t p)
{
    const lawful_pattern_t *pat = &L->patterns[p];
    ds_text_str(o, schema_name(engine, pat->schema));
    const ds_rete_schema_t *s = engine->schemas_by_id[pat->schema];
    bool first = true;
    for (uint32_t i = 0; i < pat->alpha->test_count; i++) {
        const ds_rete_alpha_test_t *t = &pat->alpha->tests[i];
        if (t->kind != DS_RETE_ALPHA_EQ) continue;
        ds_text_str(o, first ? " where " : " and ");
        ds_text_str(o, s != NULL && t->slot_index < s->slot_count
                       ? s->slots[t->slot_index].name : "?");
        ds_text_str(o, " == ");
        text_literal(o, &t->literal);
        first = false;
    }
}

/* The index of the first EQ test of `a` at or after `i`, or its test count. */
static uint32_t next_eq(const ds_rete_alpha_node_t *a, uint32_t i)
{
    while (i < a->test_count && a->tests[i].kind != DS_RETE_ALPHA_EQ) i++;
    return i;
}

/* Whether two patterns read the same kinds: one schema, and the same literal
   tests in the same order. */
static bool same_reads(const struct ds_rete_lawful *L, uint32_t p, uint32_t q)
{
    const ds_rete_alpha_node_t *a = L->patterns[p].alpha;
    const ds_rete_alpha_node_t *b = L->patterns[q].alpha;
    if (L->patterns[p].schema != L->patterns[q].schema) return false;
    for (uint32_t i = next_eq(a, 0), k = next_eq(b, 0);;
            i = next_eq(a, i + 1u), k = next_eq(b, k + 1u)) {
        if (i == a->test_count || k == b->test_count)
            return i == a->test_count && k == b->test_count;
        const ds_rete_alpha_test_t *x = &a->tests[i];
        const ds_rete_alpha_test_t *y = &b->tests[k];
        if (x->slot_index != y->slot_index || x->literal.kind != y->literal.kind
                || !ds_rete_alpha_literal_eq(&x->literal, &y->literal))
            return false;
    }
}

/* A set of patterns, each kind it reads named once. */
static void text_set(ds_text_t *o, const ds_rete_engine_t *engine,
                     const struct ds_rete_lawful *L, const uint64_t *set)
{
    bool first = true;
    ds_text_char(o, '{');
    for (uint32_t p = 0; p < L->pattern_n; p++) {
        if (!set_has(set, p)) continue;
        bool named = false;
        for (uint32_t q = 0; q < p && !named; q++)
            named = set_has(set, q) && same_reads(L, q, p);
        if (named) continue;
        if (!first) ds_text_str(o, ", ");
        text_pattern(o, engine, L, p);
        first = false;
    }
    ds_text_char(o, '}');
}

static void text_turn_state(ds_text_t *o, const char *label, uint32_t strata,
                            const ds_rete_lawful_state_t *st)
{
    ds_text_str(o, label);
    ds_text_str(o, "ext ");
    ds_text_u64(o, st->ext);
    for (uint32_t j = 0; j < strata; j++) {
        ds_text_str(o, " | food ");
        ds_text_u64(o, st->food[j]);
        ds_text_str(o, " unfired ");
        ds_text_u64(o, st->unfired[j]);
    }
    ds_text_char(o, '\n');
}

static void text_step_state(ds_text_t *o, const char *label, uint32_t strata,
                            const ds_rete_lawful_step_state_t *st)
{
    ds_text_str(o, label);
    ds_text_str(o, "ext ");
    ds_text_u64(o, st->ext);
    for (uint32_t j = 0; j < strata; j++) {
        ds_text_str(o, " | food ");
        ds_text_u64(o, st->food[j]);
        ds_text_str(o, " unfired ");
        ds_text_u64(o, st->unfired[j]);
        ds_text_str(o, " todo ");
        ds_text_u64(o, st->todo[j]);
    }
    ds_text_char(o, '\n');
}

/* The step, its judge, and its rule with the rule's stratum. */
static void text_step_head(ds_text_t *o, const struct ds_rete_lawful *L,
                           const lawful_step_t *step, const char *judge)
{
    static const char *const TURN[] = {
        [DS_RETE_LAWFUL_TURN_FIRED]      = "a turn that fired",
        [DS_RETE_LAWFUL_TURN_REFRACTED]  =
            "a turn that discarded a refracted activation",
        [DS_RETE_LAWFUL_TURN_WITHHELD]   =
            "a turn whose guard withheld the firing",
        [DS_RETE_LAWFUL_TURN_SUPPRESSED] =
            "a turn that suppressed an edge already fired",
        [DS_RETE_LAWFUL_TURN_UNFIRED]    =
            "a turn that could not take what it fires with",
    };

    ds_text_str(o, "lawful: step refused: ");
    switch (step->at) {
    case LAWFUL_AT_FAULT:
        ds_text_str(o, "a fault-fact assertion at node ");
        ds_text_u64(o, step->node);
        break;
    case LAWFUL_AT_TURN:
        ds_text_str(o, TURN[step->how]);
        break;
    case LAWFUL_AT_SELECTION:
        ds_text_str(o, "the selection of a firing");
        break;
    case LAWFUL_AT_ACTION:
        ds_text_str(o, "action ");
        ds_text_u64(o, step->action);
        ds_text_str(o, " of ");
        ds_text_u64(o, step->actions);
        ds_text_str(o, " of a firing");
        break;
    case LAWFUL_AT_FIRING_END:
        ds_text_str(o, "the end of a firing");
        break;
    }
    ds_text_char(o, '\n');
    ds_text_str(o, "  judge: ");
    ds_text_str(o, judge);
    ds_text_char(o, '\n');

    ds_text_str(o, "  rule ");
    ds_text_str(o, step->rule != NULL ? step->rule : "");
    const uint32_t r = rule_named(L, step->rule);
    if (r != NO_INDEX) {
        ds_text_str(o, ", stratum ");
        ds_text_u64(o, L->rules[r].stratum);
    } else {
        ds_text_str(o, ", of no stratum");
    }
    ds_text_char(o, '\n');
}

static void text_reads(ds_text_t *o, const ds_rete_engine_t *engine,
                       const struct ds_rete_lawful *L)
{
    for (uint32_t j = 0; j < L->strata; j++) {
        ds_text_str(o, "  reads(");
        ds_text_u64(o, j);
        ds_text_str(o, ") = ");
        text_set(o, engine, L, set_at(L->stratum_reads, L->words, j));
        ds_text_char(o, '\n');
    }
}

static void text_turn_failure(ds_text_t *o, const ds_rete_engine_t *engine,
                              const struct ds_rete_lawful *L,
                              const lawful_step_t *step,
                              const ds_rete_lawful_state_t *s,
                              const ds_rete_lawful_state_t *t,
                              const ds_rete_lawful_verdict_t *v)
{
    text_step_head(o, L, step, "LawfulFiring, whole turns");
    if (v->ext_rose) {
        ds_text_str(o, "  ext rose\n");
    } else if (v->stratum < L->strata) {
        ds_text_str(o, "  no stratum pays at or below stratum ");
        ds_text_u64(o, v->stratum);
        ds_text_str(o, ", where a counter rose\n");
    } else {
        ds_text_str(o, "  no stratum pays, and no counter rose\n");
    }
    text_reads(o, engine, L);
    text_turn_state(o, "  before: ", L->strata, s);
    text_turn_state(o, "  after:  ", L->strata, t);
}

static void text_step_failure(ds_text_t *o, const ds_rete_engine_t *engine,
                              const struct ds_rete_lawful *L,
                              const lawful_step_t *step,
                              const ds_rete_lawful_step_state_t *s,
                              const ds_rete_lawful_step_state_t *t,
                              const ds_rete_lawful_step_verdict_t *v)
{
    text_step_head(o, L, step, "Lawful, every step");
    ds_text_str(o, "  created ");
    text_set(o, engine, L, L->cr);
    ds_text_str(o, ", removed ");
    text_set(o, engine, L, L->rm);
    ds_text_char(o, '\n');
    if (v->reach < L->strata) {
        ds_text_str(o, "  the footprint reaches stratum ");
        ds_text_u64(o, v->reach);
        ds_text_char(o, '\n');
    } else {
        ds_text_str(o, "  the footprint reaches no stratum\n");
    }
    if (v->ext_rose) ds_text_str(o, "  ext rose\n");
    if (v->local < L->strata) {
        ds_text_str(o, "  a counter of stratum ");
        ds_text_u64(o, v->local);
        ds_text_str(o, " rose, and the footprint spares it\n");
    }
    if (v->todo_rose < L->strata) {
        ds_text_str(o, "  todo rose at stratum ");
        ds_text_u64(o, v->todo_rose);
        ds_text_char(o, '\n');
    }
    if (!v->ext_rose && v->local == L->strata && v->todo_rose == L->strata)
        ds_text_str(o, "  no stratum pays\n");
    text_reads(o, engine, L);
    text_step_state(o, "  before: ", L->strata, s);
    text_step_state(o, "  after:  ", L->strata, t);
}

void ds_rete_lawful_census_text(const ds_rete_engine_t *engine, ds_text_t *out)
{
    const struct ds_rete_lawful *L = engine != NULL ? engine->lawful : NULL;
    if (L == NULL || out == NULL) return;

    switch (L->program) {
    case DS_RETE_LAWFUL_NO_NETWORK:
        ds_text_str(out, "lawful: no program\n");
        break;
    case DS_RETE_LAWFUL_JUDGED:
        ds_text_str(out, "lawful: program judged: rules ");
        ds_text_u64(out, L->rule_n);
        ds_text_str(out, ", strata ");
        ds_text_u64(out, L->strata);
        ds_text_char(out, '\n');
        break;
    case DS_RETE_LAWFUL_CREATION_CYCLE:
        ds_text_str(out, "lawful: program not judged: creation-cycle: ");
        for (uint32_t k = 0; k < L->cycle_n; k++) {
            ds_text_str(out, rule_name(L, L->cycle[k].from));
            ds_text_str(out, " -[");
            if (L->cycle[k].pattern != NO_INDEX)
                text_pattern(out, engine, L, L->cycle[k].pattern);
            ds_text_str(out, "]-> ");
        }
        if (L->cycle_n > 0) ds_text_str(out, rule_name(L, L->cycle[0].from));
        ds_text_char(out, '\n');
        break;
    case DS_RETE_LAWFUL_NATIVE_RHS:
        ds_text_str(out, "lawful: program not judged: native-rhs: rule ");
        ds_text_str(out, rule_name(L, L->native_rule));
        ds_text_char(out, '\n');
        break;
    case DS_RETE_LAWFUL_UNOWNED_RULE:
        ds_text_str(out, "lawful: program not judged: unowned-rule\n");
        break;
    case DS_RETE_LAWFUL_NO_MEMORY:
        ds_text_str(out, "lawful: program not judged: no-memory\n");
        break;
    }

    ds_text_str(out, "lawful: steps: drain ");
    ds_text_u64(out, L->drain);
    ds_text_str(out, ", work ");
    ds_text_u64(out, L->work_total);
    if (L->program == DS_RETE_LAWFUL_JUDGED && L->strata > 0) {
        ds_text_str(out, " (");
        for (uint32_t j = 0; j < L->strata; j++) {
            if (j > 0) ds_text_str(out, ", ");
            ds_text_u64(out, j);
            ds_text_str(out, ": ");
            ds_text_u64(out, L->work[j]);
        }
        ds_text_char(out, ')');
    }
    ds_text_char(out, '\n');
    ds_text_str(out, "lawful: every step: drain ");
    ds_text_u64(out, L->step_drain);
    ds_text_str(out, ", fire ");
    ds_text_u64(out, L->step_fire);
    ds_text_str(out, ", eat ");
    ds_text_u64(out, L->step_eat);
    ds_text_str(out, ", pass ");
    ds_text_u64(out, L->step_pass);
    ds_text_char(out, '\n');
    ds_text_str(out, "lawful: failures: ");
    ds_text_u64(out, L->failures);
    ds_text_char(out, '\n');
    if (L->halted) ds_text_str(out, "lawful: the tier halted\n");
}

/* Hands one report to the sink: `write` is called twice, once to measure and
   once into a buffer of that length. */
typedef void (*lawful_writer_fn)(ds_text_t *o, const void *ctx);

static void sink_failure(const struct ds_rete_lawful *L,
                         lawful_writer_fn write, const void *ctx)
{
    static const char SHORT[] =
        "lawful: step refused: no memory for its report\n";
    if (L->sink == NULL) return;
    ds_text_t measure = ds_text(NULL, 0);
    write(&measure, ctx);
    char *buf = DS_MALLOC(measure.len + 1u);
    if (buf == NULL) {
        L->sink(L->sink_ctx, DS_RETE_LAWFUL_RECORD_FAILURE, SHORT,
                sizeof(SHORT) - 1u);
        return;
    }
    ds_text_t o = ds_text(buf, measure.len + 1u);
    write(&o, ctx);
    L->sink(L->sink_ctx, DS_RETE_LAWFUL_RECORD_FAILURE, buf, measure.len);
    DS_FREE(buf);
}

typedef struct {
    const ds_rete_engine_t         *engine;
    const struct ds_rete_lawful    *L;
    const lawful_step_t            *step;
    const ds_rete_lawful_state_t   *s;
    const ds_rete_lawful_state_t   *t;
    const ds_rete_lawful_verdict_t *v;
} turn_report_t;

static void write_turn(ds_text_t *o, const void *ctx)
{
    const turn_report_t *r = ctx;
    text_turn_failure(o, r->engine, r->L, r->step, r->s, r->t, r->v);
}

typedef struct {
    const ds_rete_engine_t              *engine;
    const struct ds_rete_lawful         *L;
    const lawful_step_t                 *step;
    const ds_rete_lawful_step_state_t   *s;
    const ds_rete_lawful_step_state_t   *t;
    const ds_rete_lawful_step_verdict_t *v;
} step_report_t;

static void write_step(ds_text_t *o, const void *ctx)
{
    const step_report_t *r = ctx;
    text_step_failure(o, r->engine, r->L, r->step, r->s, r->t, r->v);
}

/* ---- A step ----------------------------------------------------------- */

/* The check for `engine`, while it judges: on, inside a pump, over a program
   it can judge, in a tier that has not halted. */
static struct ds_rete_lawful *judging(const ds_rete_engine_t *engine)
{
    struct ds_rete_lawful *L = engine != NULL ? engine->lawful : NULL;
    if (L == NULL || !L->in_pump || L->halted
            || L->program != DS_RETE_LAWFUL_JUDGED)
        return NULL;
    return L;
}

/* [LERR.1.4.7]: a halted tier's state may be a cascade cut short, so nothing
   more of it is judged. */
static bool tier_halted(const ds_rete_engine_t *engine,
                        struct ds_rete_lawful  *L)
{
    if (!engine->halted) return false;
    L->halted    = true;
    L->cur_valid = false;
    return true;
}

/* The engine's state into `next`, or the program marked unowned-rule when it
   cannot be counted. */
static bool count(const ds_rete_engine_t *engine, struct ds_rete_lawful *L)
{
    if (count_next(engine, L)) return true;
    L->program   = DS_RETE_LAWFUL_UNOWNED_RULE;
    L->cur_valid = false;
    return false;
}

/* Lawful over the step from `step` to `next`, then `step` moves to `next`. */
static void judge_step(const ds_rete_engine_t *engine, struct ds_rete_lawful *L,
                       const lawful_step_t *step)
{
    const ds_rete_lawful_step_state_t s = { L->step_ext, L->step_food,
                                            L->step_unfired, L->step_todo };
    const ds_rete_lawful_step_state_t t = { L->next_ext, L->next_food,
                                            L->next_unfired, L->next_todo };
    const ds_rete_lawful_step_verdict_t v = ds_rete_lawful_step(
        &s, &t, L->cr, L->rm, L->stratum_reads, L->words, L->strata);
    switch (v.kind) {
    case DS_RETE_LAWFUL_STEP_DRAIN: L->step_drain++; break;
    case DS_RETE_LAWFUL_STEP_FIRE:  L->step_fire++;  break;
    case DS_RETE_LAWFUL_STEP_EAT:   L->step_eat++;   break;
    case DS_RETE_LAWFUL_STEP_PASS:  L->step_pass++;  break;
    case DS_RETE_LAWFUL_STEP_REFUSED: {
        L->failures++;
        const step_report_t r = { engine, L, step, &s, &t, &v };
        sink_failure(L, write_step, &r);
        break;
    }
    }
    take_step(L);
}

/* LawfulFiring over the step from `turn` to `next`, then `turn` moves to
   `next`. */
static void judge_turn(const ds_rete_engine_t *engine, struct ds_rete_lawful *L,
                       const lawful_step_t *step)
{
    const ds_rete_lawful_state_t s = { L->turn_ext, L->turn_food,
                                       L->turn_unfired };
    const ds_rete_lawful_state_t t = { L->next_ext, L->next_food,
                                       L->next_unfired };
    const ds_rete_lawful_verdict_t v = ds_rete_lawful_firing(&s, &t, L->strata);
    switch (v.kind) {
    case DS_RETE_LAWFUL_DRAIN:
        L->drain++;
        break;
    case DS_RETE_LAWFUL_WORK:
        L->work[v.stratum]++;
        L->work_total++;
        break;
    case DS_RETE_LAWFUL_REFUSED: {
        L->failures++;
        const turn_report_t r = { engine, L, step, &s, &t, &v };
        sink_failure(L, write_turn, &r);
        break;
    }
    }
    take_turn(L);
}

/* ---- The switch ------------------------------------------------------- */

ds_result_t ds_rete_lawful_enable(ds_rete_engine_t       *engine,
                                  ds_rete_lawful_sink_fn  sink,
                                  void                   *ctx)
{
    if (engine == NULL)
        return DS_ERR_R(DS_ERR_INVAL, "lawful_enable: NULL engine");
    struct ds_rete_lawful *L = engine->lawful;
    if (L == NULL) {
        L = DS_CALLOC(1, sizeof(*L));
        if (L == NULL) return DS_ERR_R(DS_ERR_OOM, "lawful_enable: the check");
        L->native_rule = NO_INDEX;
        engine->lawful = L;
        derive(engine, L);
    }
    L->sink     = sink;
    L->sink_ctx = ctx;
    return DS_OK_R;
}

static struct {
    bool                   on;
    ds_rete_lawful_sink_fn sink;
    void                  *ctx;
} lawful_default;

void ds_rete_lawful_set_default(bool on, ds_rete_lawful_sink_fn sink, void *ctx)
{
    lawful_default.on   = on;
    lawful_default.sink = on ? sink : NULL;
    lawful_default.ctx  = on ? ctx : NULL;
}

ds_result_t ds_rete_lawful_take_default(ds_rete_engine_t *engine)
{
    if (!lawful_default.on) return DS_OK_R;
    return ds_rete_lawful_enable(engine, lawful_default.sink,
                                 lawful_default.ctx);
}

bool ds_rete_lawful_census(const ds_rete_engine_t  *engine,
                           ds_rete_lawful_census_t *out)
{
    const struct ds_rete_lawful *L = engine != NULL ? engine->lawful : NULL;
    if (L == NULL || out == NULL) return false;
    out->program    = L->program;
    out->rules      = L->rule_n;
    out->strata     = L->strata;
    out->drain      = L->drain;
    out->work       = L->work_total;
    out->step_drain = L->step_drain;
    out->step_fire  = L->step_fire;
    out->step_eat   = L->step_eat;
    out->step_pass  = L->step_pass;
    out->failures   = L->failures;
    out->halted     = L->halted;
    return true;
}

bool ds_rete_lawful_stratum(const ds_rete_engine_t *engine, const char *rule,
                            uint32_t *out)
{
    const struct ds_rete_lawful *L = engine != NULL ? engine->lawful : NULL;
    if (L == NULL || out == NULL || L->program != DS_RETE_LAWFUL_JUDGED)
        return false;
    const uint32_t r = rule_named(L, rule);
    if (r == NO_INDEX) return false;
    *out = L->rules[r].stratum;
    return true;
}

ds_result_t ds_rete_lawful_fixture_strata(ds_rete_engine_t  *engine,
                                          const char *const *rules,
                                          const uint32_t    *strata,
                                          uint32_t           n)
{
    struct ds_rete_lawful *L = engine != NULL ? engine->lawful : NULL;
    if (L == NULL || (n > 0 && (rules == NULL || strata == NULL)))
        return DS_ERR_R(DS_ERR_INVAL, "lawful_fixture_strata: NULL arg");
    if (L->program != DS_RETE_LAWFUL_JUDGED)
        return DS_ERR_R(DS_ERR_STATE,
                        "lawful_fixture_strata: the program is not judged");
    for (uint32_t i = 0; i < n; i++)
        if (rule_named(L, rules[i]) == NO_INDEX)
            return DS_ERR_R(DS_ERR_NOT_FOUND,
                            "lawful_fixture_strata: no rule of that name");
    for (uint32_t i = 0; i < n; i++)
        L->rules[rule_named(L, rules[i])].stratum = strata[i];
    if (!strata_bind(L)) {
        program_free(L);
        L->program = DS_RETE_LAWFUL_NO_MEMORY;
        return DS_ERR_R(DS_ERR_OOM, "lawful_fixture_strata: the strata");
    }
    return DS_OK_R;
}

/* ---- The engine's calls ----------------------------------------------- */

void ds_rete_lawful_network_loaded(ds_rete_engine_t *engine)
{
    if (engine != NULL && engine->lawful != NULL)
        derive(engine, engine->lawful);
}

void ds_rete_lawful_pump_begin(ds_rete_engine_t *engine)
{
    struct ds_rete_lawful *L = engine != NULL ? engine->lawful : NULL;
    if (L == NULL) return;
    sites_clear(L);
    L->in_pump     = true;
    L->cur_valid   = false;
    L->firing      = false;
    L->action_open = false;
}

void ds_rete_lawful_pump_end(ds_rete_engine_t *engine)
{
    struct ds_rete_lawful *L = engine != NULL ? engine->lawful : NULL;
    if (L == NULL) return;
    L->in_pump     = false;
    L->cur_valid   = false;
    L->firing      = false;
    L->action_open = false;
}

void ds_rete_lawful_run_begin(ds_rete_engine_t *engine)
{
    /* What ran since the last step was no step of this run. */
    if (engine != NULL && engine->lawful != NULL) {
        engine->lawful->cur_valid   = false;
        engine->lawful->firing      = false;
        engine->lawful->action_open = false;
    }
}

void ds_rete_lawful_before_drain(ds_rete_engine_t *engine)
{
    struct ds_rete_lawful *L = judging(engine);
    if (L == NULL || L->cur_valid || tier_halted(engine, L)) return;
    if (!count(engine, L)) return;
    take_step(L);
    take_turn(L);
    L->cur_valid = true;
}

void ds_rete_lawful_fault_asserted(ds_rete_engine_t *engine, bool type_error,
                                   uint32_t node, const char *rule)
{
    struct ds_rete_lawful *L = judging(engine);
    if (L == NULL || rule == NULL) return;
    /* A site the set holds already leaves `ext` where it was, and the step is
       judged on its other counters. */
    if (!site_held(L, type_error, node, rule)
            && !site_add(L, type_error, node, rule)) {
        program_free(L);
        L->program = DS_RETE_LAWFUL_NO_MEMORY;
        return;
    }
    if (tier_halted(engine, L) || !L->cur_valid || !count(engine, L)) return;
    const lawful_step_t step = { .at = LAWFUL_AT_FAULT, .rule = rule,
                                 .node = node };
    judge_step(engine, L, &step);
    judge_turn(engine, L, &step);
}

/* The patterns that read the fact, into the footprint: a stratum is reached
   when a fact the step created or removed is one a pattern of its reads. */
static void footprint_add(ds_rete_engine_t *engine, const ds_rete_fact_t *f,
                          bool created)
{
    struct ds_rete_lawful *L = judging(engine);
    if (L == NULL || !L->cur_valid || f == NULL || f->schema == NULL
            || f->schema->id >= L->schema_n)
        return;
    uint64_t      *into = created ? L->cr : L->rm;
    const uint32_t sid  = f->schema->id;
    for (uint32_t k = L->schema_first[sid]; k < L->schema_first[sid + 1u]; k++)
        if (fact_meets(f, &L->patterns[L->schema_patterns[k]]))
            set_add(into, L->schema_patterns[k]);
}

void ds_rete_lawful_wm_created(ds_rete_engine_t *engine, const ds_rete_fact_t *f)
{
    footprint_add(engine, f, true);
}

void ds_rete_lawful_wm_removed(ds_rete_engine_t *engine, const ds_rete_fact_t *f)
{
    footprint_add(engine, f, false);
}

void ds_rete_lawful_selected(ds_rete_engine_t         *engine,
                             const ds_rete_terminal_t *terminal)
{
    struct ds_rete_lawful *L = judging(engine);
    if (L == NULL || tier_halted(engine, L) || !L->cur_valid) return;
    const uint32_t r = rule_of(L, terminal);
    if (r == NO_INDEX) {
        L->program   = DS_RETE_LAWFUL_UNOWNED_RULE;
        L->cur_valid = false;
        return;
    }
    L->firing         = true;
    L->firing_rule    = r;
    L->firing_actions = terminal->action_count;
    L->firing_begun   = 0;
    L->action_open    = false;
    if (!count(engine, L)) return;
    const lawful_step_t step = { .at = LAWFUL_AT_SELECTION,
                                 .rule = terminal->rule_name };
    judge_step(engine, L, &step);
}

/* The action that began last has ended: Lawful over it. */
static void action_ended(ds_rete_engine_t *engine, struct ds_rete_lawful *L)
{
    L->action_open = false;
    if (tier_halted(engine, L) || !L->cur_valid || !count(engine, L)) return;
    const lawful_step_t step = {
        .at      = LAWFUL_AT_ACTION,
        .rule    = rule_name(L, L->firing_rule),
        .action  = L->firing_begun,
        .actions = L->firing_actions,
    };
    judge_step(engine, L, &step);
}

void ds_rete_lawful_action_begin(ds_rete_engine_t *engine)
{
    struct ds_rete_lawful *L = judging(engine);
    if (L == NULL || !L->firing) return;
    if (L->action_open) action_ended(engine, L);
    L->firing_begun++;
    L->action_open = true;
}

void ds_rete_lawful_actions_end(ds_rete_engine_t *engine)
{
    struct ds_rete_lawful *L = judging(engine);
    if (L == NULL || !L->firing || !L->action_open) return;
    action_ended(engine, L);
}

void ds_rete_lawful_turn_end(ds_rete_engine_t         *engine,
                             const ds_rete_terminal_t *terminal,
                             ds_rete_lawful_turn_t     how)
{
    struct ds_rete_lawful *L = judging(engine);
    if (L == NULL) return;
    L->firing      = false;
    L->action_open = false;
    if (tier_halted(engine, L) || !L->cur_valid || !count(engine, L)) return;
    const char *rule = terminal != NULL ? terminal->rule_name : NULL;
    /* For Lawful a turn that fired ends with its firing's end; for
       LawfulFiring the whole turn is the step. */
    const lawful_step_t last = {
        .at = how == DS_RETE_LAWFUL_TURN_FIRED ? LAWFUL_AT_FIRING_END
                                               : LAWFUL_AT_TURN,
        .how = how, .rule = rule,
    };
    const lawful_step_t turn = { .at = LAWFUL_AT_TURN, .how = how,
                                 .rule = rule };
    judge_step(engine, L, &last);
    judge_turn(engine, L, &turn);
}

void ds_rete_lawful_free(ds_rete_engine_t *engine)
{
    struct ds_rete_lawful *L = engine != NULL ? engine->lawful : NULL;
    if (L == NULL) return;
    if (L->sink != NULL) {
        ds_text_t measure = ds_text(NULL, 0);
        ds_rete_lawful_census_text(engine, &measure);
        char *buf = DS_MALLOC(measure.len + 1u);
        if (buf != NULL) {
            ds_text_t o = ds_text(buf, measure.len + 1u);
            ds_rete_lawful_census_text(engine, &o);
            L->sink(L->sink_ctx, DS_RETE_LAWFUL_RECORD_CENSUS, buf,
                    measure.len);
            DS_FREE(buf);
        }
    }
    sites_clear(L);
    DS_FREE(L->sites);
    program_free(L);
    DS_FREE(L);
    engine->lawful = NULL;
}

#endif /* DS_DEBUG */
