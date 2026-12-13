/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * The step check (rete/lawful.h), tested as a check: its two judges on rows
 * that state what each finds lawful and what it refuses, its strata on small
 * networks, and an engine's own pump under it.
 *
 * Each refused row, the pump judged under a wrong stratum map and the second
 * fault-fact assertion at one site feed the check what it must refuse.
 */
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "libds.h"
#include "builtin_fn.h"
#include "ds_text.h"
#include "engine.h"
#include "rete/action.h"
#include "rete/beta.h"
#include "rete/engine.h"
#include "rete/expr.h"
#include "rete/fault_fact.h"
#include "rete/intern.h"
#include "rete/lawful.h"
#include "rete/loader.h"
#include "rete/schema_reg.h"
#include "rete/terminal.h"

static int g_fails;
#define CHECK(cond, msg)                                                     \
    do { if (!(cond)) {                                                      \
        fprintf(stderr, "FAIL [%s]: %s (%s:%d)\n",                           \
                __func__, (msg), __FILE__, __LINE__);                        \
        g_fails++;                                                           \
    } } while (0)

/* ---- The judge's rows ------------------------------------------------- */

/* A state of three strata: ext | food 0 unfired 0 | food 1 unfired 1 |
   food 2 unfired 2. */
typedef struct {
    uint64_t ext;
    uint64_t food[3];
    uint64_t unfired[3];
} row_state_t;

/* `stratum` is the verdict's: for WORK the stratum that pays, for REFUSED the
   lowest stratum with a counter that rose, 3 when none rose. */
typedef struct {
    const char           *name;
    row_state_t           before;
    row_state_t           after;
    ds_rete_lawful_kind_t kind;
    uint32_t              stratum;
    bool                  ext_rose;
} row_t;

static const row_t ROWS[] = {
    /* `unfired 1` drops; the stratum above may rise. */
    { "F1", { 2, {1, 1, 0}, {0, 2, 0} }, { 2, {1, 1, 3}, {0, 1, 3} },
      DS_RETE_LAWFUL_WORK, 1, false },
    /* `food 0` drops; everything after it may rise. */
    { "F2", { 2, {2, 1, 0}, {0, 1, 0} }, { 2, {1, 5, 5}, {4, 5, 5} },
      DS_RETE_LAWFUL_WORK, 0, false },
    /* `ext` drops, and nothing else is asked. */
    { "F3", { 2, {1, 1, 0}, {0, 0, 0} }, { 1, {5, 4, 9}, {3, 2, 9} },
      DS_RETE_LAWFUL_DRAIN, 0, false },
    /* F1 with `food 0` rising below the stratum that pays. */
    { "F4", { 2, {1, 1, 0}, {0, 2, 0} }, { 2, {2, 1, 3}, {0, 1, 3} },
      DS_RETE_LAWFUL_REFUSED, 0, false },
    /* No stratum pays: counters only rose. */
    { "F5", { 2, {1, 1, 0}, {0, 1, 0} }, { 2, {1, 1, 1}, {0, 1, 1} },
      DS_RETE_LAWFUL_REFUSED, 2, false },
    /* Nothing changed. */
    { "F6", { 2, {1, 1, 0}, {0, 1, 0} }, { 2, {1, 1, 0}, {0, 1, 0} },
      DS_RETE_LAWFUL_REFUSED, 3, false },
    /* F3 without the drop of `ext`. */
    { "F7", { 2, {1, 1, 0}, {0, 0, 0} }, { 2, {5, 4, 9}, {3, 2, 9} },
      DS_RETE_LAWFUL_REFUSED, 0, false },
    /* F1 with `ext` rising. */
    { "F8", { 1, {1, 1, 0}, {0, 2, 0} }, { 2, {1, 1, 0}, {0, 1, 0} },
      DS_RETE_LAWFUL_REFUSED, 3, true },
    /* A fault fact replaced at a site that has already asserted in this pump:
       `ext` does not drop and `unfired 2` rises. */
    { "F9", { 1, {0, 0, 1}, {0, 0, 0} }, { 1, {0, 0, 1}, {0, 0, 1} },
      DS_RETE_LAWFUL_REFUSED, 2, false },
    /* `unfired 1` drops while `food 1` rises: stratum 1 does not pay. */
    { "F10", { 2, {1, 1, 0}, {0, 2, 0} }, { 2, {1, 2, 0}, {0, 1, 0} },
      DS_RETE_LAWFUL_REFUSED, 1, false },
};

static void test_judge_rows(void)
{
    for (size_t i = 0; i < sizeof ROWS / sizeof ROWS[0]; i++) {
        const row_t *row = &ROWS[i];
        const ds_rete_lawful_state_t s = { row->before.ext, row->before.food,
                                           row->before.unfired };
        const ds_rete_lawful_state_t t = { row->after.ext, row->after.food,
                                           row->after.unfired };
        const ds_rete_lawful_verdict_t v = ds_rete_lawful_firing(&s, &t, 3);
        bool ok = v.kind == row->kind;
        if (ok && v.kind != DS_RETE_LAWFUL_DRAIN)
            ok = v.stratum == row->stratum;
        if (ok && v.kind == DS_RETE_LAWFUL_REFUSED)
            ok = v.ext_rose == row->ext_rose;
        printf("  %s: kind %d, stratum %u, ext rose %d\n", row->name,
               (int)v.kind, v.stratum, (int)v.ext_rose);
        if (!ok) {
            fprintf(stderr, "FAIL [%s]: row %s: want kind %d stratum %u "
                    "ext rose %d\n", __func__, row->name, (int)row->kind,
                    row->stratum, (int)row->ext_rose);
            g_fails++;
        }
    }
}

/* ---- Lawful's rows ---------------------------------------------------- */

/* Three strata with reads(0) = {A}, reads(1) = {B} and reads(2) = {C}; a set
   of schemas is a mask, A the low bit. */
enum { S_A = 1u, S_B = 2u, S_C = 4u };
static const uint64_t STEP_READS[3] = { S_A, S_B, S_C };

/* ext | food 0 unfired 0 todo 0 | food 1 unfired 1 todo 1 |
   food 2 unfired 2 todo 2. */
typedef struct {
    uint64_t ext;
    uint64_t food[3];
    uint64_t unfired[3];
    uint64_t todo[3];
} step_row_state_t;

/* `stratum` is read for FIRE, EAT and PASS; `ext_rose`, `reach`, `local` and
   `todo_rose` for REFUSED, each 3 when it names no stratum. */
typedef struct {
    const char                 *name;
    step_row_state_t            before;
    step_row_state_t            after;
    uint64_t                    cr;
    uint64_t                    rm;
    ds_rete_lawful_step_kind_t  kind;
    uint32_t                    stratum;
    bool                        ext_rose;
    uint32_t                    reach;
    uint32_t                    local;
    uint32_t                    todo_rose;
} step_row_t;

#define L1_BEFORE { 2, {1, 1, 0}, {0, 2, 0}, {0, 0, 0} }
#define L2_BEFORE { 2, {1, 1, 0}, {0, 1, 0}, {0, 3, 0} }
#define L3_BEFORE { 2, {1, 2, 0}, {0, 1, 0}, {0, 2, 0} }
#define L5_BEFORE { 2, {1, 1, 0}, {0, 1, 0}, {0, 1, 0} }
#define L6_BEFORE { 2, {1, 1, 0}, {0, 0, 0}, {0, 0, 0} }

static const step_row_t STEP_ROWS[] = {
    /* A rule of two actions is selected. */
    { "L1", L1_BEFORE, { 2, {1, 1, 0}, {0, 1, 0}, {0, 3, 0} }, 0, 0,
      DS_RETE_LAWFUL_STEP_FIRE, 1, false, 3, 3, 3 },
    /* An emit read above. */
    { "L2", L2_BEFORE, { 2, {1, 1, 1}, {0, 1, 1}, {0, 2, 0} }, S_C, 0,
      DS_RETE_LAWFUL_STEP_PASS, 1, false, 3, 3, 3 },
    /* A withdrawal that releases a negation: `unfired 1` may rise. */
    { "L3", L3_BEFORE, { 2, {1, 1, 0}, {0, 2, 0}, {0, 1, 0} }, 0, S_B,
      DS_RETE_LAWFUL_STEP_EAT, 1, false, 3, 3, 3 },
    /* A removal read below the firing stratum is charged there. */
    { "L4", { 2, {2, 1, 0}, {0, 1, 0}, {0, 2, 0} },
            { 2, {1, 1, 0}, {1, 1, 0}, {0, 1, 0} }, 0, S_A,
      DS_RETE_LAWFUL_STEP_EAT, 0, false, 3, 3, 3 },
    /* The firing's end. */
    { "L5", L5_BEFORE, { 2, {1, 1, 0}, {0, 1, 0}, {0, 0, 0} }, 0, 0,
      DS_RETE_LAWFUL_STEP_PASS, 1, false, 3, 3, 3 },
    /* A fault-fact assertion. */
    { "L6", L6_BEFORE, { 1, {5, 4, 9}, {3, 2, 9}, {0, 0, 0} },
      S_A | S_B | S_C, 0, DS_RETE_LAWFUL_STEP_DRAIN, 0, false, 3, 3, 3 },
    /* An activation appeared and no fact changed: stratum 2 is spared, and
       its `unfired` rose. */
    { "L7", L1_BEFORE, { 2, {1, 1, 0}, {0, 1, 1}, {0, 3, 0} }, 0, 0,
      DS_RETE_LAWFUL_STEP_REFUSED, 0, false, 3, 2, 1 },
    /* An emit read at the firing stratum: `food 1` rises. */
    { "L8", L2_BEFORE, { 2, {1, 2, 0}, {0, 2, 0}, {0, 2, 0} }, S_B, 0,
      DS_RETE_LAWFUL_STEP_REFUSED, 0, false, 1, 3, 3 },
    /* An emit read below: the footprint reaches stratum 0, below the
       stratum whose `todo` drops. */
    { "L9", L2_BEFORE, { 2, {2, 1, 0}, {1, 1, 0}, {0, 2, 0} }, S_A, 0,
      DS_RETE_LAWFUL_STEP_REFUSED, 0, false, 0, 3, 3 },
    /* L2 with `unfired 0` rising in a spared stratum. */
    { "L10", L2_BEFORE, { 2, {1, 1, 1}, {1, 1, 1}, {0, 2, 0} }, S_C, 0,
      DS_RETE_LAWFUL_STEP_REFUSED, 0, false, 2, 0, 3 },
    /* A removal together with a creation read below. */
    { "L11", L3_BEFORE, { 2, {2, 1, 0}, {0, 1, 0}, {0, 1, 0} }, S_A, S_B,
      DS_RETE_LAWFUL_STEP_REFUSED, 0, false, 0, 3, 3 },
    /* An action with no firing in progress: no `todo` can drop. */
    { "L12", { 2, {1, 1, 0}, {0, 1, 0}, {0, 0, 0} },
             { 2, {1, 1, 1}, {0, 1, 0}, {0, 0, 0} }, S_C, 0,
      DS_RETE_LAWFUL_STEP_REFUSED, 0, false, 2, 3, 3 },
    /* L5 with `todo 0` rising below. */
    { "L13", L5_BEFORE, { 2, {1, 1, 0}, {0, 1, 0}, {2, 0, 0} }, 0, 0,
      DS_RETE_LAWFUL_STEP_REFUSED, 0, false, 3, 3, 0 },
    /* L6 without the drop of `ext`. */
    { "L14", L6_BEFORE, { 2, {5, 4, 9}, {3, 2, 9}, {0, 0, 0} },
      S_A | S_B | S_C, 0, DS_RETE_LAWFUL_STEP_REFUSED, 0, false, 0, 3, 3 },
    /* L5 with `ext` rising. */
    { "L15", { 1, {1, 1, 0}, {0, 1, 0}, {0, 1, 0} },
             { 2, {1, 1, 0}, {0, 1, 0}, {0, 0, 0} }, 0, 0,
      DS_RETE_LAWFUL_STEP_REFUSED, 0, true, 3, 3, 3 },
    /* L2 with no footprint and `unfired 2` rising: stratum 2 is spared, above
       the stratum whose `todo` drops, and a counter of it rose. */
    { "L16", L2_BEFORE, { 2, {1, 1, 0}, {0, 1, 1}, {0, 2, 0} }, 0, 0,
      DS_RETE_LAWFUL_STEP_REFUSED, 0, false, 3, 2, 3 },
};

static void test_step_rows(void)
{
    for (size_t i = 0; i < sizeof STEP_ROWS / sizeof STEP_ROWS[0]; i++) {
        const step_row_t *row = &STEP_ROWS[i];
        const ds_rete_lawful_step_state_t s = {
            row->before.ext, row->before.food, row->before.unfired,
            row->before.todo };
        const ds_rete_lawful_step_state_t t = {
            row->after.ext, row->after.food, row->after.unfired,
            row->after.todo };
        const uint64_t cr = row->cr, rm = row->rm;
        const ds_rete_lawful_step_verdict_t v =
            ds_rete_lawful_step(&s, &t, &cr, &rm, STEP_READS, 1, 3);
        bool ok = v.kind == row->kind;
        if (ok && v.kind != DS_RETE_LAWFUL_STEP_DRAIN
                && v.kind != DS_RETE_LAWFUL_STEP_REFUSED)
            ok = v.stratum == row->stratum;
        if (ok && v.kind == DS_RETE_LAWFUL_STEP_REFUSED)
            ok = v.ext_rose == row->ext_rose && v.reach == row->reach
              && v.local == row->local && v.todo_rose == row->todo_rose;
        printf("  %s: kind %d, stratum %u, ext rose %d, reach %u, local %u, "
               "todo rose %u\n", row->name, (int)v.kind, v.stratum,
               (int)v.ext_rose, v.reach, v.local, v.todo_rose);
        if (!ok) {
            fprintf(stderr, "FAIL [%s]: row %s: want kind %d stratum %u ext "
                    "rose %d reach %u local %u todo rose %u\n", __func__,
                    row->name, (int)row->kind, row->stratum,
                    (int)row->ext_rose, row->reach, row->local,
                    row->todo_rose);
            g_fails++;
        }
    }
}

/* ---- Small networks --------------------------------------------------- */

#define MAX_RULES 3
#define MAX_EACH  2

/* A rule: the schemas of its patterns in order, a leading `!` marking a
   negated one, and the schemas it emits into. */
typedef struct {
    const char *name;
    const char *reads[MAX_EACH + 1];
    const char *makes[MAX_EACH + 1];
    bool        logs;
} rule_spec_t;

static ds_rete_expr_t *lit_int(int64_t i)
{
    ds_rete_expr_t *x = ds_rete_expr_alloc(DS_RETE_EXPR_LIT_INT);
    x->lit_int = i;
    return x;
}

static ds_rete_expr_t *lit_str(ds_engine_t *e, const char *s)
{
    ds_rete_expr_t *x = ds_rete_expr_alloc(DS_RETE_EXPR_LIT_STR);
    const char *p = NULL;
    ds_rete_intern_cstr(e->rete_engine->intern, s, &p);
    x->lit_str = p;
    return x;
}

/* A `log` action: level, category, message. */
static ds_rete_expr_t *log_call(ds_engine_t *e)
{
    ds_rete_expr_t *x = ds_rete_expr_alloc(DS_RETE_EXPR_CALL);
    x->call.op        = DS_FN_LOG;
    x->call.args      = calloc(3, sizeof(*x->call.args));
    x->call.args[0]   = lit_int(DS_LOG_INFO);
    x->call.args[1]   = lit_str(e, "lawful");
    x->call.args[2]   = lit_str(e, "a line");
    x->call.arg_count = 3;
    return x;
}

static const ds_schema_t *reg(ds_engine_t *e, const char *name)
{
    ds_slot_desc_t sd = { .name = "v", .type = DS_SLOT_TYPE_INT,
                          .identity_role = DS_IDENTITY_KEY };
    const ds_schema_t *s = NULL;
    if (ds_engine_register_schema(e, name, DS_SCHEMA_LIFECYCLE_LOGICAL, 0,
                                  &sd, 1, &s).status != DS_OK)
        return NULL;
    return s;
}

static ds_engine_t *engine_with(const char *const *schemas, uint32_t n)
{
    ds_engine_config_t cfg = {0};
    ds_engine_t *e = NULL;
    if (ds_engine_new(&cfg, &e).status != DS_OK || e == NULL) return NULL;
    if (ds_engine_clock_set_mode(e, DS_CLOCK_MOCK).status != DS_OK
            || ds_engine_clock_set(e, 0).status != DS_OK) {
        ds_engine_free(e);
        return NULL;
    }
    for (uint32_t i = 0; i < n; i++)
        if (reg(e, schemas[i]) == NULL) { ds_engine_free(e); return NULL; }
    return e;
}

/* Each pattern is an alpha and a join node of its own, each rule a chain. */
static bool load_rules(ds_engine_t *e, const rule_spec_t *specs, uint32_t n)
{
    ds_alfa_atom_t        alfas[MAX_RULES * MAX_EACH];
    ds_beta_atom_t        betas[MAX_RULES * MAX_EACH];
    ds_term_atom_t        terms[MAX_RULES];
    ds_rete_action_t      actions[MAX_RULES][MAX_EACH + 1];
    ds_rete_slot_assign_t assigns[MAX_RULES][MAX_EACH];
    memset(alfas, 0, sizeof alfas);
    memset(betas, 0, sizeof betas);
    memset(terms, 0, sizeof terms);
    memset(actions, 0, sizeof actions);
    memset(assigns, 0, sizeof assigns);

    uint32_t nodes = 0, id = 1;
    for (uint32_t r = 0; r < n; r++) {
        uint32_t parent = 0;
        for (uint32_t p = 0; specs[r].reads[p] != NULL; p++) {
            const char *name     = specs[r].reads[p];
            const bool  negative = name[0] == '!';
            alfas[nodes].node_id     = id++;
            alfas[nodes].schema_name = negative ? name + 1 : name;
            betas[nodes].node_id        = id++;
            betas[nodes].right_alpha_id = alfas[nodes].node_id;
            betas[nodes].left_parent_id = parent;
            betas[nodes].is_negative    = negative;
            parent = betas[nodes].node_id;
            nodes++;
        }
        uint32_t nact = 0;
        for (uint32_t m = 0; specs[r].makes[m] != NULL; m++) {
            const ds_rete_schema_t *rs =
                ds_rete_schema_by_name(e->rete_engine, specs[r].makes[m]);
            if (rs == NULL) return false;
            assigns[r][m].slot_index   = 0;
            assigns[r][m].expr         = lit_int(1);
            actions[r][nact].kind      = DS_RETE_ACTION_ASSERT;
            actions[r][nact].schema_id = rs->id;
            actions[r][nact].assigns   = &assigns[r][m];
            actions[r][nact].assign_count = 1;
            nact++;
        }
        if (specs[r].logs) {
            actions[r][nact].kind = DS_RETE_ACTION_CALL;
            actions[r][nact].expr = log_call(e);
            nact++;
        }
        terms[r].node_id        = id++;
        terms[r].parent_beta_id = parent;
        terms[r].rule_name      = specs[r].name;
        terms[r].actions        = actions[r];
        terms[r].action_count   = nact;
    }
    const ds_rete_network_t net = {
        .alfas = alfas, .alfa_count = nodes,
        .betas = betas, .beta_count = nodes,
        .terms = terms, .term_count = n,
    };
    return ds_rete_load_network(e->rete_engine, &net).status == DS_OK;
}

static uint32_t stratum_of(ds_engine_t *e, const char *rule)
{
    uint32_t s = UINT32_MAX;
    if (!ds_rete_lawful_stratum(e->rete_engine, rule, &s)) return UINT32_MAX;
    return s;
}

static ds_rete_lawful_census_t census_of(ds_engine_t *e)
{
    ds_rete_lawful_census_t c;
    memset(&c, 0, sizeof c);
    if (!ds_rete_lawful_census(e->rete_engine, &c))
        c.program = DS_RETE_LAWFUL_NO_MEMORY;
    return c;
}

/* What the sink was handed: the first failure, and the last record of each
   kind. */
typedef struct {
    int  failures;
    int  censuses;
    char first_failure[1024];
    char failure[1024];
    char census[512];
} heard_t;

static void keep(char *to, size_t cap, const char *text, size_t len)
{
    const size_t n = len < cap - 1u ? len : cap - 1u;
    memcpy(to, text, n);
    to[n] = '\0';
}

static void hear(void *ctx, ds_rete_lawful_record_t kind, const char *text,
                 size_t len)
{
    heard_t *h = (heard_t *)ctx;
    if (kind == DS_RETE_LAWFUL_RECORD_FAILURE) {
        if (h->failures == 0)
            keep(h->first_failure, sizeof h->first_failure, text, len);
        h->failures++;
        keep(h->failure, sizeof h->failure, text, len);
    } else {
        h->censuses++;
        keep(h->census, sizeof h->census, text, len);
    }
}

static uint64_t every_step(const ds_rete_lawful_census_t *c)
{
    return c->step_drain + c->step_fire + c->step_eat + c->step_pass;
}

static const char *const ABCD[] = { "A", "B", "C", "D" };

/* r1 reads A and makes B, r2 reads B and makes C, r3 reads C: 0, 1, 2. */
static void test_strata_of_a_chain(void)
{
    static const rule_spec_t RULES[] = {
        { "r1", { "A" }, { "B" }, false },
        { "r2", { "B" }, { "C" }, false },
        { "r3", { "C" }, { NULL }, false },
    };
    ds_engine_t *e = engine_with(ABCD, 3);
    if (e == NULL || !load_rules(e, RULES, 3)) {
        CHECK(false, "set up the chain");
        if (e) ds_engine_free(e);
        return;
    }
    CHECK(ds_rete_lawful_enable(e->rete_engine, NULL, NULL).status == DS_OK,
          "enable");
    const ds_rete_lawful_census_t c = census_of(e);
    CHECK(c.program == DS_RETE_LAWFUL_JUDGED && c.rules == 3 && c.strata == 3,
          "the chain is judged, with three strata");
    CHECK(stratum_of(e, "r1") == 0, "r1 is stratum 0");
    CHECK(stratum_of(e, "r2") == 1, "r2 is stratum 1");
    CHECK(stratum_of(e, "r3") == 2, "r3 is stratum 2");
    ds_engine_free(e);
}

/* r1 reads A and makes B and C, r2 reads B and makes D, r3 reads C and D:
   r3 is 2, by the longer path. */
static void test_strata_take_the_longer_path(void)
{
    static const rule_spec_t RULES[] = {
        { "r1", { "A" }, { "B", "C" }, false },
        { "r2", { "B" }, { "D" }, false },
        { "r3", { "C", "D" }, { NULL }, false },
    };
    ds_engine_t *e = engine_with(ABCD, 4);
    if (e == NULL || !load_rules(e, RULES, 3)) {
        CHECK(false, "set up the diamond");
        if (e) ds_engine_free(e);
        return;
    }
    CHECK(ds_rete_lawful_enable(e->rete_engine, NULL, NULL).status == DS_OK,
          "enable");
    CHECK(stratum_of(e, "r1") == 0, "r1 is stratum 0");
    CHECK(stratum_of(e, "r2") == 1, "r2 is stratum 1");
    CHECK(stratum_of(e, "r3") == 2, "r3 is stratum 2, by r1 -> r2 -> r3");
    ds_engine_free(e);
}

/* Two rules, neither making what the other reads: both 0. */
static void test_strata_of_unrelated_rules(void)
{
    static const rule_spec_t RULES[] = {
        { "r1", { "A" }, { "B" }, false },
        { "r2", { "C" }, { "D" }, false },
    };
    ds_engine_t *e = engine_with(ABCD, 4);
    if (e == NULL || !load_rules(e, RULES, 2)) {
        CHECK(false, "set up the pair");
        if (e) ds_engine_free(e);
        return;
    }
    CHECK(ds_rete_lawful_enable(e->rete_engine, NULL, NULL).status == DS_OK,
          "enable");
    CHECK(census_of(e).strata == 1, "one stratum");
    CHECK(stratum_of(e, "r1") == 0 && stratum_of(e, "r2") == 0,
          "both rules are stratum 0");
    ds_engine_free(e);
}

/* A negated pattern is a read: r2, on A and no B, is above r1, which makes B. */
static void test_a_negated_pattern_is_a_read(void)
{
    static const rule_spec_t RULES[] = {
        { "r1", { "A" }, { "B" }, false },
        { "r2", { "A", "!B" }, { NULL }, false },
    };
    ds_engine_t *e = engine_with(ABCD, 2);
    if (e == NULL || !load_rules(e, RULES, 2)) {
        CHECK(false, "set up the negation");
        if (e) ds_engine_free(e);
        return;
    }
    CHECK(ds_rete_lawful_enable(e->rete_engine, NULL, NULL).status == DS_OK,
          "enable");
    CHECK(stratum_of(e, "r1") == 0, "r1 is stratum 0");
    CHECK(stratum_of(e, "r2") == 1, "r2 is stratum 1");
    ds_engine_free(e);
}

static void census_text(ds_engine_t *e, char *buf, size_t cap)
{
    ds_text_t o = ds_text(buf, cap);
    ds_rete_lawful_census_text(e->rete_engine, &o);
}

/* r reads K and makes K: a cycle, r to itself on K. */
static void test_a_rule_that_reads_what_it_makes(void)
{
    static const char *const K[] = { "K" };
    static const rule_spec_t RULES[] = {
        { "r", { "K" }, { "K" }, false },
    };
    ds_engine_t *e = engine_with(K, 1);
    if (e == NULL || !load_rules(e, RULES, 1)) {
        CHECK(false, "set up the loop");
        if (e) ds_engine_free(e);
        return;
    }
    CHECK(ds_rete_lawful_enable(e->rete_engine, NULL, NULL).status == DS_OK,
          "enable");
    CHECK(census_of(e).program == DS_RETE_LAWFUL_CREATION_CYCLE,
          "not judged: creation-cycle");
    CHECK(stratum_of(e, "r") == UINT32_MAX, "and r has no stratum");
    char text[256];
    census_text(e, text, sizeof text);
    printf("  %s", text);
    CHECK(strstr(text, "creation-cycle: r -[K]-> r\n") != NULL,
          "the cycle is r to itself on K");
    ds_engine_free(e);
}

/* r1 reads A and makes B, r2 reads B and makes A: a cycle. */
static void test_two_rules_in_a_cycle(void)
{
    static const rule_spec_t RULES[] = {
        { "r1", { "A" }, { "B" }, false },
        { "r2", { "B" }, { "A" }, false },
    };
    ds_engine_t *e = engine_with(ABCD, 2);
    if (e == NULL || !load_rules(e, RULES, 2)) {
        CHECK(false, "set up the cycle");
        if (e) ds_engine_free(e);
        return;
    }
    CHECK(ds_rete_lawful_enable(e->rete_engine, NULL, NULL).status == DS_OK,
          "enable");
    CHECK(census_of(e).program == DS_RETE_LAWFUL_CREATION_CYCLE,
          "not judged: creation-cycle");
    char text[256];
    census_text(e, text, sizeof text);
    printf("  %s", text);
    CHECK(strstr(text, "creation-cycle: r1 -[B]-> r2 -[A]-> r1\n") != NULL,
          "the cycle names both rules and the schema on each edge");

    /* A pump of it judges no step. Both rules fire: r2's A is the A that is
       there already, so the pump ends. */
    const ds_schema_t *a = NULL;
    const ds_slot_value_t one = { .kind = DS_SLOT_INT, .v.i = 1 };
    CHECK(ds_engine_schema_find(e, "A", &a).status == DS_OK && a != NULL
              && ds_engine_assert(e, a, &one, 1, NULL).status == DS_OK
              && ds_engine_pump(e).status == DS_OK, "assert and pump");
    const ds_rete_lawful_census_t c = census_of(e);
    CHECK(c.drain == 0 && c.work == 0 && every_step(&c) == 0
              && c.failures == 0, "no step of it was judged");
    ds_engine_free(e);
}

/* ---- Kinds refined by literal equality ([LCYC.6.1]) ------------------- */

/* A literal a pattern tests a slot against, or an emit writes to it. LIT_SLOT
   writes the first pattern's slot, which is no literal; LIT_NONE tests or
   writes nothing. */
typedef enum { LIT_NONE, LIT_STR, LIT_INT, LIT_FLOAT, LIT_SLOT } lit_kind_t;
typedef struct {
    lit_kind_t  kind;
    const char *s;
    int64_t     i;
    double      f;
} lit_t;

#define NO_LIT    { LIT_NONE, NULL, 0, 0.0 }
#define STR(x)    { LIT_STR, (x), 0, 0.0 }
#define INT(x)    { LIT_INT, NULL, (x), 0.0 }
#define FLOAT(x)  { LIT_FLOAT, NULL, 0, (x) }
#define FROM_SLOT { LIT_SLOT, NULL, 0, 0.0 }

/* A rule over slot `slot`: each pattern's test on it, and what each emit
   writes there. `keep_id` also writes slot 0 from the first pattern's, the
   key of a keyed replacement. */
typedef struct {
    const char *name;
    const char *reads[MAX_EACH + 1];
    lit_t       tests[MAX_EACH];
    const char *makes[MAX_EACH + 1];
    lit_t       writes[MAX_EACH];
    uint8_t     slot;
    bool        keep_id;
} krule_t;

static ds_rete_val_t lit_val(ds_engine_t *e, const lit_t *l)
{
    switch (l->kind) {
    case LIT_STR: {
        const char *p = NULL;
        ds_rete_intern_cstr(e->rete_engine->intern, l->s, &p);
        return ds_rete_val_str(p, (uint32_t)strlen(l->s));
    }
    case LIT_FLOAT: return ds_rete_val_float(l->f);
    default:        return ds_rete_val_int(l->i);
    }
}

static ds_rete_expr_t *slot_read(uint8_t slot)
{
    ds_rete_expr_t *x = ds_rete_expr_alloc(DS_RETE_EXPR_VAR);
    x->var.pattern_index = 0;
    x->var.slot_index    = slot;
    return x;
}

static ds_rete_expr_t *lit_expr(ds_engine_t *e, const lit_t *l, uint8_t slot)
{
    switch (l->kind) {
    case LIT_STR:  return lit_str(e, l->s);
    case LIT_SLOT: return slot_read(slot);
    case LIT_FLOAT: {
        ds_rete_expr_t *x = ds_rete_expr_alloc(DS_RETE_EXPR_LIT_FLOAT);
        x->lit_float = l->f;
        return x;
    }
    default:       return lit_int(l->i);
    }
}

/* As load_rules, each pattern with its literal test and each emit with what
   it writes. */
static bool load_krules(ds_engine_t *e, const krule_t *specs, uint32_t n)
{
    ds_alfa_atom_t        alfas[MAX_RULES * MAX_EACH];
    ds_retp_alpha_test_t  tests[MAX_RULES * MAX_EACH];
    ds_beta_atom_t        betas[MAX_RULES * MAX_EACH];
    ds_term_atom_t        terms[MAX_RULES];
    ds_rete_action_t      actions[MAX_RULES][MAX_EACH];
    ds_rete_slot_assign_t assigns[MAX_RULES][MAX_EACH][2];
    memset(alfas, 0, sizeof alfas);
    memset(tests, 0, sizeof tests);
    memset(betas, 0, sizeof betas);
    memset(terms, 0, sizeof terms);
    memset(actions, 0, sizeof actions);
    memset(assigns, 0, sizeof assigns);

    uint32_t nodes = 0, id = 1;
    for (uint32_t r = 0; r < n; r++) {
        const krule_t *k = &specs[r];
        uint32_t parent = 0;
        for (uint32_t p = 0; k->reads[p] != NULL; p++) {
            const char *name     = k->reads[p];
            const bool  negative = name[0] == '!';
            alfas[nodes].node_id     = id++;
            alfas[nodes].schema_name = negative ? name + 1 : name;
            if (k->tests[p].kind != LIT_NONE) {
                tests[nodes].kind       = DS_RETE_ALPHA_EQ;
                tests[nodes].slot_index = k->slot;
                tests[nodes].op         = DS_RETE_CMP_EQ;
                tests[nodes].literal    = lit_val(e, &k->tests[p]);
                alfas[nodes].tests      = &tests[nodes];
                alfas[nodes].test_count = 1;
            }
            betas[nodes].node_id        = id++;
            betas[nodes].right_alpha_id = alfas[nodes].node_id;
            betas[nodes].left_parent_id = parent;
            betas[nodes].is_negative    = negative;
            parent = betas[nodes].node_id;
            nodes++;
        }
        uint32_t nact = 0;
        for (uint32_t m = 0; k->makes[m] != NULL; m++) {
            const ds_rete_schema_t *rs =
                ds_rete_schema_by_name(e->rete_engine, k->makes[m]);
            if (rs == NULL) return false;
            uint32_t na = 0;
            if (k->keep_id) {
                assigns[r][m][na].slot_index = 0;
                assigns[r][m][na].expr       = slot_read(0);
                na++;
            }
            if (k->writes[m].kind != LIT_NONE) {
                assigns[r][m][na].slot_index = k->slot;
                assigns[r][m][na].expr       = lit_expr(e, &k->writes[m], k->slot);
                na++;
            }
            actions[r][nact].kind         = DS_RETE_ACTION_ASSERT;
            actions[r][nact].schema_id    = rs->id;
            actions[r][nact].assigns      = assigns[r][m];
            actions[r][nact].assign_count = na;
            nact++;
        }
        terms[r].node_id        = id++;
        terms[r].parent_beta_id = parent;
        terms[r].rule_name      = k->name;
        terms[r].actions        = actions[r];
        terms[r].action_count   = nact;
    }
    const ds_rete_network_t net = {
        .alfas = alfas, .alfa_count = nodes,
        .betas = betas, .beta_count = nodes,
        .terms = terms, .term_count = n,
    };
    return ds_rete_load_network(e->rete_engine, &net).status == DS_OK;
}

/* An engine whose schemas each have one key slot, `kind`, of `type`, with
   the rules loaded and the check on. */
static ds_engine_t *kind_engine(const char *const *schemas, uint32_t ns,
                                ds_slot_type_t type, const krule_t *rules,
                                uint32_t nr)
{
    ds_engine_t *e = engine_with(NULL, 0);
    if (e == NULL) return NULL;
    const ds_slot_desc_t sd = { .name = "kind", .type = type,
                                .identity_role = DS_IDENTITY_KEY };
    for (uint32_t i = 0; i < ns; i++) {
        const ds_schema_t *s = NULL;
        if (ds_engine_register_schema(e, schemas[i], DS_SCHEMA_LIFECYCLE_LOGICAL,
                                      0, &sd, 1, &s).status != DS_OK) {
            ds_engine_free(e);
            return NULL;
        }
    }
    if (!load_krules(e, rules, nr)
            || ds_rete_lawful_enable(e->rete_engine, NULL, NULL).status != DS_OK) {
        ds_engine_free(e);
        return NULL;
    }
    return e;
}

static const char *const KIND_A[]  = { "A" };
static const char *const KIND_AB[] = { "A", "B" };

/* flip reads `A where kind == "enter"` and emits `A kind: "leave"`: the kind
   it makes is not the kind it reads, so it is judged, at stratum 0. */
static void test_a_literal_flip_is_no_edge(void)
{
    static const krule_t RULES[] = {
        { "flip", { "A" }, { STR("enter") }, { "A" }, { STR("leave") }, 0, false },
    };
    ds_engine_t *e = kind_engine(KIND_A, 1, DS_SLOT_TYPE_STRING, RULES, 1);
    if (e == NULL) { CHECK(false, "set up the flip"); return; }
    const ds_rete_lawful_census_t c = census_of(e);
    CHECK(c.program == DS_RETE_LAWFUL_JUDGED && c.strata == 1,
          "judged, with one stratum");
    CHECK(stratum_of(e, "flip") == 0, "flip is stratum 0");
    ds_engine_free(e);
}

/* The same flip emitting `kind: "enter"` makes what it reads: a cycle, named
   with the pattern and the test the emit passed. */
static void test_the_same_literal_is_an_edge(void)
{
    static const krule_t RULES[] = {
        { "flip", { "A" }, { STR("enter") }, { "A" }, { STR("enter") }, 0, false },
    };
    ds_engine_t *e = kind_engine(KIND_A, 1, DS_SLOT_TYPE_STRING, RULES, 1);
    if (e == NULL) { CHECK(false, "set up the flip"); return; }
    CHECK(census_of(e).program == DS_RETE_LAWFUL_CREATION_CYCLE,
          "not judged: creation-cycle");
    char text[256];
    census_text(e, text, sizeof text);
    printf("  %s", text);
    CHECK(strstr(text, "creation-cycle: flip -[A where kind == \"enter\"]-> "
                       "flip\n") != NULL,
          "the cycle is flip to itself, through A's kind \"enter\"");
    ds_engine_free(e);
}

/* [LCYC.6.1.1]'s toggle: x reads "x" and makes "y", y reads "y" and makes
   "x". Each edge is refined, and the two make a cycle. */
static void test_the_toggle_is_a_cycle(void)
{
    static const krule_t RULES[] = {
        { "x", { "A" }, { STR("x") }, { "A" }, { STR("y") }, 0, false },
        { "y", { "A" }, { STR("y") }, { "A" }, { STR("x") }, 0, false },
    };
    ds_engine_t *e = kind_engine(KIND_A, 1, DS_SLOT_TYPE_STRING, RULES, 2);
    if (e == NULL) { CHECK(false, "set up the toggle"); return; }
    CHECK(census_of(e).program == DS_RETE_LAWFUL_CREATION_CYCLE,
          "not judged: creation-cycle");
    char text[256];
    census_text(e, text, sizeof text);
    printf("  %s", text);
    CHECK(strstr(text, "creation-cycle: x -[A where kind == \"y\"]-> y "
                       "-[A where kind == \"x\"]-> x\n") != NULL,
          "the cycle runs x to y to x");
    ds_engine_free(e);
}

/* Two rules reading `kind == "A"`, one emitting "B" and the other "D": no
   edge, both at stratum 0. */
static void test_rules_writing_other_literals_have_no_edge(void)
{
    static const krule_t RULES[] = {
        { "rule_a", { "A" }, { STR("A") }, { "A" }, { STR("B") }, 0, false },
        { "rule_d", { "A" }, { STR("A") }, { "A" }, { STR("D") }, 0, false },
    };
    ds_engine_t *e = kind_engine(KIND_A, 1, DS_SLOT_TYPE_STRING, RULES, 2);
    if (e == NULL) { CHECK(false, "set up the pair"); return; }
    CHECK(census_of(e).program == DS_RETE_LAWFUL_JUDGED
              && census_of(e).strata == 1, "judged, with one stratum");
    CHECK(stratum_of(e, "rule_a") == 0 && stratum_of(e, "rule_d") == 0,
          "both rules are stratum 0");
    ds_engine_free(e);
}

/* `kind == 1` against an emit of 2.0 is no edge; against 1.0 it is one,
   since == promotes the Int ([LCYC.6.1.2]). */
static void test_an_int_test_against_a_float_emit(void)
{
    static const krule_t DIFFER[] = {
        { "r", { "A" }, { INT(1) }, { "A" }, { FLOAT(2.0) }, 0, false },
    };
    static const krule_t SAME[] = {
        { "r", { "A" }, { INT(1) }, { "A" }, { FLOAT(1.0) }, 0, false },
    };
    ds_engine_t *e = kind_engine(KIND_A, 1, DS_SLOT_TYPE_INT, DIFFER, 1);
    if (e == NULL) { CHECK(false, "set up 1 against 2.0"); return; }
    CHECK(census_of(e).program == DS_RETE_LAWFUL_JUDGED,
          "1 against 2.0: no edge, judged");
    ds_engine_free(e);
    e = kind_engine(KIND_A, 1, DS_SLOT_TYPE_INT, SAME, 1);
    if (e == NULL) { CHECK(false, "set up 1 against 1.0"); return; }
    CHECK(census_of(e).program == DS_RETE_LAWFUL_CREATION_CYCLE,
          "1 against 1.0: one class, so an edge and a cycle");
    ds_engine_free(e);
}

/* An emit whose value is no literal may make any kind: the edge stays. */
static void test_a_value_that_is_no_literal_keeps_the_edge(void)
{
    static const krule_t RULES[] = {
        { "flip", { "A" }, { STR("enter") }, { "A" }, { FROM_SLOT }, 0, false },
    };
    ds_engine_t *e = kind_engine(KIND_A, 1, DS_SLOT_TYPE_STRING, RULES, 1);
    if (e == NULL) { CHECK(false, "set up the flip"); return; }
    CHECK(census_of(e).program == DS_RETE_LAWFUL_CREATION_CYCLE,
          "not judged: creation-cycle");
    ds_engine_free(e);
}

/* `no A where a.kind == "enter"` reads only A's kind "enter": an emit of
   `A kind: "leave"` is no edge into it, and one of "enter" is. */
static void test_a_negated_pattern_reads_only_its_kind(void)
{
    static const krule_t LEAVE[] = {
        { "r1", { "B" }, { NO_LIT }, { "A" }, { STR("leave") }, 0, false },
        { "r2", { "B", "!A" }, { NO_LIT, STR("enter") }, { NULL }, { NO_LIT },
          0, false },
    };
    static const krule_t ENTER[] = {
        { "r1", { "B" }, { NO_LIT }, { "A" }, { STR("enter") }, 0, false },
        { "r2", { "B", "!A" }, { NO_LIT, STR("enter") }, { NULL }, { NO_LIT },
          0, false },
    };
    ds_engine_t *e = kind_engine(KIND_AB, 2, DS_SLOT_TYPE_STRING, LEAVE, 2);
    if (e == NULL) { CHECK(false, "set up the leave"); return; }
    CHECK(stratum_of(e, "r1") == 0 && stratum_of(e, "r2") == 0,
          "emitting \"leave\": no edge, both stratum 0");
    ds_engine_free(e);
    e = kind_engine(KIND_AB, 2, DS_SLOT_TYPE_STRING, ENTER, 2);
    if (e == NULL) { CHECK(false, "set up the enter"); return; }
    CHECK(stratum_of(e, "r1") == 0 && stratum_of(e, "r2") == 1,
          "emitting \"enter\": an edge, r2 above r1");
    ds_engine_free(e);
}

/* A keyed replacement that moves a fact from A's kind "enter" to "leave":
   flip reads `A where kind == "enter"` and emits the same id with kind
   "leave". The pump is lawful, and the removal is an `eat` at flip's stratum,
   the one reading (A, "enter"). */
static void test_a_replacement_across_kinds_is_an_eat(void)
{
    static const ds_slot_desc_t SLOTS[2] = {
        { .name = "id",   .type = DS_SLOT_TYPE_INT,
          .identity_role = DS_IDENTITY_KEY },
        { .name = "kind", .type = DS_SLOT_TYPE_STRING,
          .identity_role = DS_IDENTITY_MUTABLE },
    };
    static const krule_t RULES[] = {
        { "flip", { "A" }, { STR("enter") }, { "A" }, { STR("leave") }, 1, true },
    };
    heard_t heard;
    memset(&heard, 0, sizeof heard);
    ds_engine_t *e = engine_with(NULL, 0);
    const ds_schema_t *a = NULL;
    const ds_slot_value_t enter[2] = {
        { .kind = DS_SLOT_INT, .v.i = 1 },
        { .kind = DS_SLOT_STRING, .v.s = "enter" },
    };
    if (e == NULL
            || ds_engine_register_schema(e, "A", DS_SCHEMA_LIFECYCLE_LOGICAL, 0,
                                         SLOTS, 2, &a).status != DS_OK
            || ds_engine_lawful_enable(e, hear, &heard).status != DS_OK
            || !load_krules(e, RULES, 1)
            || ds_engine_assert(e, a, enter, 2, NULL).status != DS_OK) {
        CHECK(false, "set up the replacement");
        if (e) ds_engine_free(e);
        return;
    }
    CHECK(stratum_of(e, "flip") == 0, "flip is stratum 0");
    CHECK(ds_engine_pump(e).status == DS_OK, "pump");
    const ds_rete_lawful_census_t c = census_of(e);
    printf("  work %llu; every step: drain %llu, fire %llu, eat %llu, "
           "pass %llu; failures %llu\n",
           (unsigned long long)c.work, (unsigned long long)c.step_drain,
           (unsigned long long)c.step_fire, (unsigned long long)c.step_eat,
           (unsigned long long)c.step_pass, (unsigned long long)c.failures);
    if (heard.failures > 0) printf("%s", heard.first_failure);
    CHECK(c.program == DS_RETE_LAWFUL_JUDGED, "judged");
    CHECK(c.step_eat == 1, "the replacement is an `eat`");
    CHECK(c.step_fire == 1 && c.step_pass == 1,
          "with the selection a `fire` and the end a `pass`");
    CHECK(c.work == 1, "the turn is lawful");
    CHECK(c.failures == 0 && heard.failures == 0, "and no step refused");
    ds_engine_free(e);
}

/* ---- A pump under the check ------------------------------------------- */

static const rule_spec_t EMIT_THEN_LOG[] = {
    { "r1", { "A" }, { "B" }, false },
    { "r2", { "B" }, { NULL }, true },
};

/* The engine with r1 and r2 loaded, the check on from before the load, and
   one A asserted. */
static ds_engine_t *emit_then_log(heard_t *heard)
{
    ds_engine_t *e = engine_with(ABCD, 2);
    if (e == NULL) return NULL;
    const ds_schema_t *a = NULL;
    const ds_slot_value_t one = { .kind = DS_SLOT_INT, .v.i = 1 };
    if (ds_engine_lawful_enable(e, hear, heard).status != DS_OK
            || !load_rules(e, EMIT_THEN_LOG, 2)
            || ds_engine_schema_find(e, "A", &a).status != DS_OK || a == NULL
            || ds_engine_assert(e, a, &one, 1, NULL).status != DS_OK) {
        ds_engine_free(e);
        return NULL;
    }
    return e;
}

/* r1 reads A and emits B; r2 reads B and logs. One A and a pump: both
   firings are lawful under the derived strata, r1 0 and r2 1, and so is
   every step of each: a selection is `fire`, and the action and the end of
   each firing are `pass`. */
static void test_a_pump_is_lawful_under_the_derived_strata(void)
{
    heard_t heard;
    memset(&heard, 0, sizeof heard);
    ds_engine_t *e = emit_then_log(&heard);
    if (e == NULL) { CHECK(false, "set up"); return; }
    CHECK(stratum_of(e, "r1") == 0 && stratum_of(e, "r2") == 1,
          "derived at the load: r1 0, r2 1");
    CHECK(ds_engine_pump(e).status == DS_OK, "pump");
    const ds_rete_lawful_census_t c = census_of(e);
    printf("  drain %llu, work %llu; every step: drain %llu, fire %llu, "
           "eat %llu, pass %llu; failures %llu\n",
           (unsigned long long)c.drain, (unsigned long long)c.work,
           (unsigned long long)c.step_drain, (unsigned long long)c.step_fire,
           (unsigned long long)c.step_eat, (unsigned long long)c.step_pass,
           (unsigned long long)c.failures);
    CHECK(c.program == DS_RETE_LAWFUL_JUDGED, "judged");
    CHECK(c.work == 2 && c.drain == 0, "two turns, each found `work`");
    CHECK(c.step_fire == 2 && c.step_pass == 4 && c.step_eat == 0
              && c.step_drain == 0,
          "six steps: two selections, two actions, two ends");
    CHECK(c.failures == 0 && heard.failures == 0, "and no step refused");

    ds_engine_free(e);
    printf("  %s", heard.census);
    CHECK(heard.censuses == 1, "freeing the engine hands over its census");
    CHECK(strstr(heard.census,
                 "lawful: program judged: rules 2, strata 2\n") != NULL,
          "the census says what was judged");
    CHECK(strstr(heard.census,
                 "lawful: steps: drain 0, work 2 (0: 1, 1: 1)\n") != NULL,
          "the turns by the kind found");
    CHECK(strstr(heard.census,
                 "lawful: every step: drain 0, fire 2, eat 0, pass 4\n")
              != NULL, "every step by the kind found");
    CHECK(strstr(heard.census, "lawful: failures: 0\n") != NULL,
          "and the failures");
}

/* The same pump under a map that swaps the two strata: r1's emit puts a B in
   a schema read at stratum 0, below r1's stratum 1. Lawful refuses the emit,
   and LawfulFiring the turn that holds it. */
static void test_a_wrong_stratum_map_is_reported(void)
{
    static const char *const RULES[]  = { "r1", "r2" };
    static const uint32_t    STRATA[] = { 1, 0 };
    heard_t heard;
    memset(&heard, 0, sizeof heard);
    ds_engine_t *e = emit_then_log(&heard);
    if (e == NULL) { CHECK(false, "set up"); return; }
    CHECK(ds_rete_lawful_fixture_strata(e->rete_engine, RULES, STRATA, 2)
              .status == DS_OK, "hand the check the swapped map");
    CHECK(stratum_of(e, "r1") == 1 && stratum_of(e, "r2") == 0,
          "the map is the check's: r1 1, r2 0");
    CHECK(ds_engine_pump(e).status == DS_OK,
          "the pump runs to its end whatever the check finds");
    const ds_rete_lawful_census_t c = census_of(e);
    CHECK(c.failures == 2 && heard.failures == 2,
          "one step of each judge is refused, and reported where it happens");
    CHECK(c.work == 1, "r2's turn is still lawful");
    CHECK(c.step_fire == 2 && c.step_pass == 3,
          "and so is every other step");

    printf("%s", heard.first_failure);
    CHECK(strstr(heard.first_failure,
                 "lawful: step refused: action 1 of 1 of a firing\n") != NULL,
          "Lawful's report names the step");
    CHECK(strstr(heard.first_failure, "  judge: Lawful, every step\n") != NULL,
          "and the judge");
    CHECK(strstr(heard.first_failure, "  rule r1, stratum 1\n") != NULL,
          "the rule and its stratum");
    CHECK(strstr(heard.first_failure, "  created {B}, removed {}\n") != NULL,
          "the footprint");
    CHECK(strstr(heard.first_failure,
                 "  the footprint reaches stratum 0\n") != NULL
              && strstr(heard.first_failure, "  no stratum pays\n") != NULL,
          "why it is refused");
    CHECK(strstr(heard.first_failure, "  before: ext 0 | food 0 unfired 0 "
                                      "todo 0 | food 1 unfired 0 todo 2\n")
              != NULL, "every counter before");
    CHECK(strstr(heard.first_failure, "  after:  ext 0 | food 1 unfired 1 "
                                      "todo 0 | food 1 unfired 0 todo 1\n")
              != NULL, "and after");

    printf("%s", heard.failure);
    CHECK(strstr(heard.failure,
                 "lawful: step refused: a turn that fired\n") != NULL,
          "LawfulFiring's report names the step");
    CHECK(strstr(heard.failure,
                 "  judge: LawfulFiring, whole turns\n") != NULL,
          "and the judge");
    CHECK(strstr(heard.failure, "  rule r1, stratum 1\n") != NULL,
          "the rule and its stratum");
    CHECK(strstr(heard.failure, "  no stratum pays at or below stratum 0, "
                                "where a counter rose\n") != NULL,
          "why it is refused");
    CHECK(strstr(heard.failure, "  reads(0) = {B}\n") != NULL
              && strstr(heard.failure, "  reads(1) = {A}\n") != NULL,
          "each stratum's reads");
    CHECK(strstr(heard.failure, "  before: ext 0 | food 0 unfired 0 | "
                                "food 1 unfired 1\n") != NULL,
          "every counter before");
    CHECK(strstr(heard.failure, "  after:  ext 0 | food 1 unfired 1 | "
                                "food 1 unfired 0\n") != NULL,
          "and after");
    ds_engine_free(e);
}

/* ---- A second assertion at one site ----------------------------------- */

/* ComputationError's slots, in [LERR.9.2]'s order. */
static const ds_slot_desc_t CE_SLOTS[5] = {
    { .name = "kind",   .type = DS_SLOT_TYPE_STRING,
      .identity_role = DS_IDENTITY_MUTABLE },
    { .name = "rule",   .type = DS_SLOT_TYPE_STRING,
      .identity_role = DS_IDENTITY_MUTABLE },
    { .name = "schema", .type = DS_SLOT_TYPE_STRING,
      .identity_role = DS_IDENTITY_MUTABLE },
    { .name = "slot",   .type = DS_SLOT_TYPE_STRING,
      .identity_role = DS_IDENTITY_MUTABLE },
    { .name = "node",   .type = DS_SLOT_TYPE_INT,
      .identity_role = DS_IDENTITY_MUTABLE },
};

/* A fault at the site (node 4, rule `$beta_4`), queued for the next drain. */
static void queue_fault(ds_engine_t *e, const char *kind)
{
    static char rule[16];
    strcpy(rule, "$beta_4");
    const ds_rete_fault_fact_t f = {
        .type_error = false, .what = kind, .rule = rule,
        .schema = "Q", .slot = "d", .node = 4u,
    };
    ds_rete_fault_fact_enqueue(e->rete_engine, &f);
}

static bool g_broke_the_cap;

/* At the handler's first firing: forget that the site has asserted in this
   pump, which is the state a broken cap leaves, and raise a second fault of
   another kind there. */
static ds_result_t break_the_cap(ds_engine_t *e, const ds_stream_ev_t *ev,
                                 void *user)
{
    (void)user;
    if (ev->kind != DS_EV_RULE_FIRE_BEGIN || g_broke_the_cap) return DS_OK_R;
    g_broke_the_cap = true;
    if (e->rete_engine->fault_latch_n == 1)
        e->rete_engine->fault_latch[0].pump = 0;
    queue_fault(e, "NOT_REPRESENTABLE");
    return DS_OK_R;
}

/* A handler on ComputationError, and a site that asserts twice in one pump.
   The first assertion uses the site up and is a `drain`. The second replaces
   the live fact: `ext` stays, the handler has a new activation, and each
   judge reports the step, though the engine's own latch was made to allow
   it. */
static void test_a_second_assertion_at_a_site_is_reported(void)
{
    static const rule_spec_t HANDLER[] = {
        { "h", { "ComputationError" }, { NULL }, false },
    };
    heard_t heard;
    memset(&heard, 0, sizeof heard);
    ds_engine_t *e = engine_with(NULL, 0);
    if (e == NULL) { CHECK(false, "engine"); return; }
    const ds_schema_t *ce = NULL;
    if (ds_engine_register_schema(e, "ComputationError",
                                  DS_SCHEMA_LIFECYCLE_LOGICAL, 0, CE_SLOTS, 5,
                                  &ce).status != DS_OK
            || ds_engine_lawful_enable(e, hear, &heard).status != DS_OK
            || !load_rules(e, HANDLER, 1)) {
        CHECK(false, "set up the handler");
        ds_engine_free(e);
        return;
    }
    /* The artefact's count of fault sites, which a network loaded by hand
       does not carry. */
    e->rete_engine->fault_fact_sites = 2;
    g_broke_the_cap = false;
    CHECK(ds_engine_set_stream_callback(e, break_the_cap, NULL).status == DS_OK,
          "stream callback");

    queue_fault(e, "DIVIDE_BY_ZERO");
    CHECK(ds_engine_pump(e).status == DS_OK, "pump");
    CHECK(g_broke_the_cap, "premise: the handler fired, and the cap was broken");

    const ds_rete_lawful_census_t c = census_of(e);
    printf("  drain %llu, work %llu, failures %llu\n",
           (unsigned long long)c.drain, (unsigned long long)c.work,
           (unsigned long long)c.failures);
    CHECK(c.drain == 1 && c.step_drain == 1,
          "the first assertion at the site is a `drain`");
    CHECK(c.work == 2, "the handler's two firings are lawful");
    CHECK(c.step_fire == 2 && c.step_pass == 2,
          "and so is each one's selection and end");
    CHECK(c.failures == 2 && heard.failures == 2,
          "the second assertion at the site is refused by each judge, and "
          "reported");

    printf("%s", heard.first_failure);
    CHECK(strstr(heard.first_failure, "lawful: step refused: a fault-fact "
                                      "assertion at node 4\n") != NULL
              && strstr(heard.first_failure,
                        "  judge: Lawful, every step\n") != NULL,
          "Lawful's report names the step and the judge");
    CHECK(strstr(heard.first_failure, "  created {ComputationError}, "
                                      "removed {ComputationError}\n") != NULL,
          "the replacement is in both halves of the footprint");
    CHECK(strstr(heard.first_failure, "  before: ext 1 | food 1 unfired 0 "
                                      "todo 0\n") != NULL
              && strstr(heard.first_failure, "  after:  ext 1 | food 1 "
                                             "unfired 1 todo 0\n") != NULL,
          "`ext` did not drop, and `unfired` rose");

    printf("%s", heard.failure);
    CHECK(strstr(heard.failure, "lawful: step refused: a fault-fact assertion "
                                "at node 4\n") != NULL,
          "the report names the step");
    CHECK(strstr(heard.failure, "  rule $beta_4, of no stratum\n") != NULL,
          "and the site's rule, which is no rule of the program");
    CHECK(strstr(heard.failure,
                 "  reads(0) = {ComputationError}\n") != NULL,
          "the handler's stratum reads the fault schema");
    CHECK(strstr(heard.failure,
                 "  before: ext 1 | food 1 unfired 0\n") != NULL,
          "`ext` was 1: one of the two sites had asserted");
    CHECK(strstr(heard.failure,
                 "  after:  ext 1 | food 1 unfired 1\n") != NULL,
          "`ext` did not drop, and `unfired` rose");

    CHECK(ds_engine_set_stream_callback(e, NULL, NULL).status == DS_OK,
          "stream callback off");
    ds_engine_free(e);
}

/* ---- Programs the check does not judge, and engines it is off for ------ */

static int g_native_fires;

static void native_fire(const char *rule_name, ds_rete_token_t *token,
                        void *ctx)
{
    (void)rule_name; (void)token; (void)ctx;
    g_native_fires++;
}

/* A rule whose right-hand side is native code states no `makes`. */
static void test_a_native_right_hand_side_is_not_judged(void)
{
    static const rule_spec_t RULES[] = {
        { "r", { "A" }, { NULL }, false },
    };
    ds_engine_t *e = engine_with(ABCD, 1);
    if (e == NULL || !load_rules(e, RULES, 1)
            || e->rete_engine->owned_terminal_count != 1) {
        CHECK(false, "set up");
        if (e) ds_engine_free(e);
        return;
    }
    e->rete_engine->owned_terminals[0]->fire_fn = native_fire;
    CHECK(ds_rete_lawful_enable(e->rete_engine, NULL, NULL).status == DS_OK,
          "enable");
    CHECK(census_of(e).program == DS_RETE_LAWFUL_NATIVE_RHS,
          "not judged: native-rhs");
    char text[256];
    census_text(e, text, sizeof text);
    printf("  %s", text);
    CHECK(strstr(text, "native-rhs: rule r\n") != NULL, "the rule is named");

    const ds_schema_t *a = NULL;
    const ds_slot_value_t one = { .kind = DS_SLOT_INT, .v.i = 1 };
    g_native_fires = 0;
    CHECK(ds_engine_schema_find(e, "A", &a).status == DS_OK && a != NULL
              && ds_engine_assert(e, a, &one, 1, NULL).status == DS_OK
              && ds_engine_pump(e).status == DS_OK, "assert and pump");
    const ds_rete_lawful_census_t c = census_of(e);
    CHECK(g_native_fires == 1, "premise: the rule fired");
    CHECK(c.drain == 0 && c.work == 0 && every_step(&c) == 0
              && c.failures == 0, "and no step of it was judged");
    ds_engine_free(e);
}

/* The check is off until it is switched on. */
static void test_the_check_is_off_until_enabled(void)
{
    heard_t heard;
    memset(&heard, 0, sizeof heard);
    ds_engine_t *e = engine_with(ABCD, 2);
    const ds_schema_t *a = NULL;
    const ds_slot_value_t one = { .kind = DS_SLOT_INT, .v.i = 1 };
    if (e == NULL || !load_rules(e, EMIT_THEN_LOG, 2)
            || ds_engine_schema_find(e, "A", &a).status != DS_OK || a == NULL
            || ds_engine_assert(e, a, &one, 1, NULL).status != DS_OK) {
        CHECK(false, "set up");
        if (e) ds_engine_free(e);
        return;
    }
    ds_rete_lawful_census_t c;
    CHECK(!ds_rete_lawful_census(e->rete_engine, &c),
          "an engine nobody switched it on for has no census");
    CHECK(ds_engine_pump(e).status == DS_OK, "pump");
    CHECK(!ds_rete_lawful_census(e->rete_engine, &c), "and has none after");

    /* Switched on after the load and a pump: the program data is derived at
       the switch, and nothing before it was judged. */
    CHECK(ds_engine_lawful_enable(e, hear, &heard).status == DS_OK, "enable");
    c = census_of(e);
    CHECK(c.program == DS_RETE_LAWFUL_JUDGED && c.strata == 2
              && c.work == 0 && c.drain == 0, "judged, with no step yet");
    ds_engine_free(e);
    CHECK(heard.censuses == 1 && heard.failures == 0,
          "its census is handed over at the free");
}

/* The process-wide default: an engine made while it is on has the check on,
   with the default's sink, from its making; one made before it keeps its
   switch; a clone made while it is on takes it, whatever its source's switch;
   and one made after it is turned off has none. */
static void test_the_default_switches_on_the_engines_made_under_it(void)
{
    heard_t heard;
    memset(&heard, 0, sizeof heard);
    ds_rete_lawful_census_t c;

    ds_engine_t *before = engine_with(ABCD, 2);
    const bool loaded = before != NULL && load_rules(before, EMIT_THEN_LOG, 2);
    ds_rete_lawful_set_default(true, hear, &heard);
    ds_engine_t *after = engine_with(ABCD, 2);
    ds_engine_t *clone = NULL;
    if (loaded)
        CHECK(ds_engine_clone(before, &clone).status == DS_OK && clone != NULL,
              "clone the engine made before the default");
    ds_rete_lawful_set_default(false, hear, &heard);
    ds_engine_t *later = engine_with(ABCD, 2);

    const ds_schema_t *a = NULL;
    const ds_slot_value_t one = { .kind = DS_SLOT_INT, .v.i = 1 };
    if (before == NULL || after == NULL || clone == NULL || later == NULL
            || !load_rules(after, EMIT_THEN_LOG, 2)
            || ds_engine_schema_find(after, "A", &a).status != DS_OK || a == NULL
            || ds_engine_assert(after, a, &one, 1, NULL).status != DS_OK) {
        CHECK(false, "set up");
        if (before) ds_engine_free(before);
        if (after) ds_engine_free(after);
        if (clone) ds_engine_free(clone);
        if (later) ds_engine_free(later);
        return;
    }

    CHECK(!ds_rete_lawful_census(before->rete_engine, &c),
          "an engine made before the default keeps the check off");
    CHECK(!ds_rete_lawful_census(later->rete_engine, &c),
          "an engine made after the default is off has the check off");
    c = census_of(clone);
    CHECK(c.program == DS_RETE_LAWFUL_JUDGED && c.strata == 2,
          "a clone made under the default has the check on, over the network "
          "it was cloned with");

    CHECK(ds_engine_pump(after).status == DS_OK, "pump");
    c = census_of(after);
    CHECK(c.program == DS_RETE_LAWFUL_JUDGED && c.strata == 2 && c.work == 2
              && every_step(&c) == 6 && c.failures == 0,
          "an engine made under the default judges its pump from its load");

    ds_engine_free(after);
    CHECK(heard.censuses == 1, "its census goes to the default's sink");
    CHECK(strstr(heard.census, "lawful: steps: drain 0, work 2") != NULL,
          "the census it handed over is its own");
    ds_engine_free(clone);
    CHECK(heard.censuses == 2, "and the clone's too");
    ds_engine_free(before);
    ds_engine_free(later);
    CHECK(heard.censuses == 2 && heard.failures == 0,
          "the engines the default did not reach hand over nothing");
}

int main(void)
{
    printf("=== test_rete_lawful ===\n");
#define RUN(t) do { printf("%s\n", #t); t(); } while (0)
    RUN(test_judge_rows);
    RUN(test_step_rows);
    RUN(test_strata_of_a_chain);
    RUN(test_strata_take_the_longer_path);
    RUN(test_strata_of_unrelated_rules);
    RUN(test_a_negated_pattern_is_a_read);
    RUN(test_a_rule_that_reads_what_it_makes);
    RUN(test_two_rules_in_a_cycle);
    RUN(test_a_literal_flip_is_no_edge);
    RUN(test_the_same_literal_is_an_edge);
    RUN(test_the_toggle_is_a_cycle);
    RUN(test_rules_writing_other_literals_have_no_edge);
    RUN(test_an_int_test_against_a_float_emit);
    RUN(test_a_value_that_is_no_literal_keeps_the_edge);
    RUN(test_a_negated_pattern_reads_only_its_kind);
    RUN(test_a_replacement_across_kinds_is_an_eat);
    RUN(test_a_pump_is_lawful_under_the_derived_strata);
    RUN(test_a_wrong_stratum_map_is_reported);
    RUN(test_a_second_assertion_at_a_site_is_reported);
    RUN(test_a_native_right_hand_side_is_not_judged);
    RUN(test_the_check_is_off_until_enabled);
    RUN(test_the_default_switches_on_the_engines_made_under_it);
#undef RUN
    if (g_fails) {
        fprintf(stderr, "test_rete_lawful: %d FAILURE(S)\n", g_fails);
        return 1;
    }
    printf("=== test_rete_lawful: ALL PASSED ===\n");
    return 0;
}
