/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * In realtime mode (rt_mode, pools ready, presz_rt_tables done) a pump makes
 * no malloc, calloc or realloc call, and the intern table, locked by
 * ds_rete_engine_presz_rt_tables, does not resize.
 *
 * The allocators are wrapped (libds.build's ImplTest `wrap` column) and count
 * calls while g_alloc_counting is set. The single-pattern rule has a fire_fn
 * and no join, so no index list fills; join rules are allocation-free while
 * each list fits its OA_LIST_INLINE slots.
 *
 * Once ds_rete_go_live has locked a beta, an index list that is full refuses
 * the next entry with DS_ERR_RT_UNSAFE and allocates nothing, where an
 * unlocked beta grows it: test_rt_locked_join_list_refuses_to_grow.
 */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>

#include "libds.h"
#include "rete/beta.h"
#include "rete/engine.h"
#include "rete/intern.h"
#include "rete/loader.h"
#include "rete/pool.h"
#include "rete/schema.h"
#include "rete/schema_reg.h"
#include "rete/terminal.h"
#include "rete/token.h"
#include "rete/val.h"
#include "rete/wm_rete.h"
#include "oa.h"

static volatile int  g_alloc_counting = 0;
static volatile long g_alloc_count    = 0;

void *__real_malloc(size_t sz);
void *__real_calloc(size_t n, size_t sz);
void *__real_realloc(void *p, size_t sz);

void *__wrap_malloc(size_t sz)
{
    if (g_alloc_counting) g_alloc_count++;
    return __real_malloc(sz);
}
void *__wrap_calloc(size_t n, size_t sz)
{
    if (g_alloc_counting) g_alloc_count++;
    return __real_calloc(n, sz);
}
void *__wrap_realloc(void *p, size_t sz)
{
    if (g_alloc_counting) g_alloc_count++;
    return __real_realloc(p, sz);
}

static int fail_msg(const char *msg)
{
    fprintf(stderr, "FAIL: %s\n", msg);
    return 1;
}

static int g_fired = 0;
static void fire_cb(const char *r, ds_rete_token_t *t, void *ctx)
{
    (void)r; (void)t; (void)ctx;
    g_fired++;
}

/* Schema Trig(val:Int); one single-pattern rule with fire_fn (no actions). */
static ds_rete_engine_t *build_rt_engine(uint32_t wm_max)
{
    ds_rete_engine_t *e = NULL;
    if (ds_rete_engine_create(&e).status != DS_OK) return NULL;

    ds_rete_slot_desc_t slots[] = {{ .name="val", .type=DS_RETE_VAL_INT }};
    ds_rete_schema_t *sc = NULL;
    if (ds_rete_schema_register(e, "Trig", DS_RETE_SCOPE_PLAIN, 0,
                                slots, 1, &sc).status != DS_OK) goto fail;

    ds_alfa_atom_t alfa = { .node_id=1, .schema_name="Trig",
                            .tests=NULL, .test_count=0 };
    ds_beta_atom_t beta = { .node_id=2, .right_alpha_id=1,
                            .left_parent_id=0, .join_tests=NULL,
                            .join_test_count=0, .is_negative=false };
    ds_term_atom_t term = { .node_id=3, .parent_beta_id=2,
                            .rule_name="trig_rule",
                            .bind_count=1,
                            .actions=NULL, .action_count=0 };
    ds_rete_network_t net = { .alfas=&alfa, .alfa_count=1,
                              .betas=&beta, .beta_count=1,
                              .terms=&term, .term_count=1 };
    if (ds_rete_load_network(e, &net).status != DS_OK) goto fail;

    if (e->owned_terminal_count > 0)
        e->owned_terminals[0]->fire_fn = fire_cb;

    if (ds_rete_engine_set_wm_max(e, wm_max).status != DS_OK) goto fail;
    if (ds_rete_engine_set_rt_mode(e, true).status != DS_OK) goto fail;
    if (ds_rete_engine_init_rt_pools(e).status != DS_OK) goto fail;
    if (ds_rete_engine_presz_rt_tables(e).status != DS_OK) goto fail;
    /* ds_rete_run resets token_budget at cycle start: one empty cycle primes
       it before callers assert facts. */
    ds_rete_run(e, e->max_fires_rt, NULL);
    return e;

fail:
    ds_rete_engine_destroy(e);
    return NULL;
}

static int test_intern_zero_resize_after_lock(void)
{
    ds_rete_engine_t *e = build_rt_engine(64);
    if (!e) return fail_msg("build_rt_engine failed (intern test)");

    size_t before = ds_rete_intern_resize_count(e->intern);

    e->cycle_generation++;
    ds_rete_schema_t *sc = e->schemas_by_id[0];
    for (int i = 0; i < 32; i++) {
        ds_rete_val_t v = ds_rete_val_int((int64_t)i);
        ds_rete_fact_t *f = NULL;
        ds_rete_wm_assert(e, sc->id, &v, &f);
    }
    uint32_t fired = 0;
    g_fired = 0;
    ds_rete_run(e, 64, &fired);

    size_t after = ds_rete_intern_resize_count(e->intern);
    ds_rete_engine_destroy(e);

    if (after != before) {
        fprintf(stderr,
                "FAIL: intern resize_count changed %zu→%zu during RT pump\n",
                before, after);
        return 1;
    }
    if (g_fired == 0) return fail_msg("intern: no rules fired (setup problem)");
    return 0;
}

static int test_zero_malloc_during_rt_pump(void)
{
    ds_rete_engine_t *e = build_rt_engine(64);
    if (!e) return fail_msg("build_rt_engine failed (malloc test)");

    ds_rete_schema_t *sc = e->schemas_by_id[0];

    e->cycle_generation++;
    for (int i = 0; i < 16; i++) {
        ds_rete_val_t v = ds_rete_val_int((int64_t)i);
        ds_rete_fact_t *f = NULL;
        ds_rete_wm_assert(e, sc->id, &v, &f);
    }

    g_alloc_count = 0;
    g_alloc_counting = 1;

    uint32_t fired = 0;
    g_fired = 0;
    ds_rete_run(e, 64, &fired);

    g_alloc_counting = 0;
    long allocs = g_alloc_count;
    ds_rete_engine_destroy(e);

    if (allocs != 0) {
        fprintf(stderr,
                "FAIL: %ld malloc/calloc/realloc during RT pump (pre-filled)\n",
                allocs);
        return 1;
    }
    if (g_fired == 0) return fail_msg("malloc: no rules fired (setup problem)");
    return 0;
}

static int test_zero_malloc_assert_and_pump(void)
{
    ds_rete_engine_t *e = build_rt_engine(64);
    if (!e) return fail_msg("build_rt_engine failed (assert+pump test)");

    e->cycle_generation++;

    g_alloc_count = 0;
    g_alloc_counting = 1;

    ds_rete_val_t v = ds_rete_val_int(42);
    ds_rete_schema_t *sc = e->schemas_by_id[0];
    ds_rete_fact_t *f = NULL;
    ds_rete_wm_assert(e, sc->id, &v, &f);

    uint32_t fired = 0;
    g_fired = 0;
    ds_rete_run(e, e->max_fires_rt, &fired);

    g_alloc_counting = 0;
    long allocs = g_alloc_count;
    ds_rete_engine_destroy(e);

    if (allocs != 0) {
        fprintf(stderr,
                "FAIL: %ld malloc calls during RT assert+pump\n", allocs);
        return 1;
    }
    return 0;
}

static int64_t mock_clock(void *ctx) { (void)ctx; return 1000000000LL; }

/* Schemas L(val:Int) and R(val:Int); one rule `L, R` with no join test, so
   every R fact joins every L token. Live: realtime mode, pools, presz and
   ds_rete_go_live, which locks every beta. Not live: none of that. */
static ds_rete_engine_t *build_join_engine(int live)
{
    ds_rete_engine_t *e = NULL;
    if (ds_rete_engine_create(&e).status != DS_OK) return NULL;

    ds_rete_slot_desc_t slots[] = {{ .name="val", .type=DS_RETE_VAL_INT }};
    ds_rete_schema_t *sc = NULL;
    if (ds_rete_schema_register(e, "L", DS_RETE_SCOPE_PLAIN, 0,
                                slots, 1, &sc).status != DS_OK) goto fail;
    if (ds_rete_schema_register(e, "R", DS_RETE_SCOPE_PLAIN, 0,
                                slots, 1, &sc).status != DS_OK) goto fail;

    ds_alfa_atom_t alfas[] = {
        { .node_id=1, .schema_name="L", .tests=NULL, .test_count=0 },
        { .node_id=2, .schema_name="R", .tests=NULL, .test_count=0 },
    };
    ds_beta_atom_t betas[] = {
        { .node_id=3, .right_alpha_id=1, .left_parent_id=0,
          .join_tests=NULL, .join_test_count=0, .is_negative=false },
        { .node_id=4, .right_alpha_id=2, .left_parent_id=3,
          .join_tests=NULL, .join_test_count=0, .is_negative=false },
    };
    ds_term_atom_t term = { .node_id=5, .parent_beta_id=4,
                            .rule_name="join_rule", .bind_count=2,
                            .actions=NULL, .action_count=0 };
    ds_rete_network_t net = { .alfas=alfas, .alfa_count=2,
                              .betas=betas, .beta_count=2,
                              .terms=&term, .term_count=1 };
    if (ds_rete_load_network(e, &net).status != DS_OK) goto fail;
    if (e->owned_terminal_count > 0)
        e->owned_terminals[0]->fire_fn = fire_cb;

    if (live) {
        ds_rete_set_clock(e, mock_clock, NULL);
        if (ds_rete_engine_set_wm_max(e, 64).status != DS_OK) goto fail;
        if (ds_rete_engine_set_rt_mode(e, true).status != DS_OK) goto fail;
        ds_rete_engine_set_max_fires_rt(e, 64);
        if (ds_rete_engine_init_rt_pools(e).status != DS_OK) goto fail;
        if (ds_rete_engine_presz_rt_tables(e).status != DS_OK) goto fail;
        if (ds_rete_go_live(e).status != DS_OK) goto fail;
        /* Primes the token budget, as build_rt_engine does. */
        ds_rete_run(e, e->max_fires_rt, NULL);
    }
    return e;

fail:
    ds_rete_engine_destroy(e);
    return NULL;
}

/* The beta of `L, R`'s second pattern: the one with a left parent. */
static ds_rete_beta_node_t *join_beta(ds_rete_engine_t *e)
{
    for (uint32_t i = 0; i < e->owned_beta_count; i++)
        if (e->owned_betas[i]->left_parent != NULL) return e->owned_betas[i];
    return NULL;
}

/* How many R facts the one L token in `b`'s left memory has joined: its
   entry in the left-token index. -1 when there is no such token or entry. */
static int joined_facts(ds_rete_beta_node_t *b)
{
    if (b == NULL || b->left_head == NULL || b->left_head->next != NULL)
        return -1;
    ds_rete_token_t *tok = b->left_head;
    const oa_list *l = (const oa_list *)ds_oa_get(&b->ltok_idx_map, &tok);
    return l ? (int)ds_oa_list_len(l) : -1;
}

/* One L fact, then OA_LIST_INLINE R facts, then one more. Each R joins the L
   token, so the token's ltok list takes one entry per R and the last does not
   fit the inline slots. Returns the last assert's status, the allocations
   counted during it, and the list's length after it. */
static int drive_join_overflow(int live, ds_status_t *last, long *allocs,
                               int *len)
{
    ds_rete_engine_t *e = build_join_engine(live);
    if (!e) return fail_msg(live ? "build_join_engine(live) failed"
                                 : "build_join_engine(not live) failed");
    e->cycle_generation++;
    ds_rete_schema_t *ls = e->schemas_by_id[0];
    ds_rete_schema_t *rs = e->schemas_by_id[1];
    ds_rete_val_t v = ds_rete_val_int(0);
    ds_rete_fact_t *f = NULL;
    if (ds_rete_wm_assert(e, ls->id, &v, &f).status != DS_OK) {
        ds_rete_engine_destroy(e);
        return fail_msg("assert of the L fact refused");
    }
    for (int i = 0; i < OA_LIST_INLINE; i++) {
        v = ds_rete_val_int((int64_t)i + 1);
        ds_result_t r = ds_rete_wm_assert(e, rs->id, &v, &f);
        if (r.status != DS_OK) {
            fprintf(stderr, "FAIL: R fact %d of %d refused (status %d): the "
                    "inline slots should hold it\n", i + 1, OA_LIST_INLINE,
                    r.status);
            ds_rete_engine_destroy(e);
            return 1;
        }
    }
    v = ds_rete_val_int((int64_t)OA_LIST_INLINE + 1);
    g_alloc_count = 0;
    g_alloc_counting = 1;
    ds_result_t r = ds_rete_wm_assert(e, rs->id, &v, &f);
    g_alloc_counting = 0;
    *last   = r.status;
    *allocs = g_alloc_count;
    *len    = joined_facts(join_beta(e));
    ds_rete_engine_destroy(e);
    return 0;
}

static int test_rt_locked_join_list_refuses_to_grow(void)
{
    int fails = 0;
    ds_status_t last = DS_OK;
    long allocs = 0;
    int  len = 0;

    /* Live: go_live locked the beta. The list is full, so the assert is
       refused, allocates nothing, and is unwound. */
    if (drive_join_overflow(1, &last, &allocs, &len)) return 1;
    if (last != DS_ERR_RT_UNSAFE) {
        fprintf(stderr, "FAIL: locked: R fact %d gave status %d, want "
                "DS_ERR_RT_UNSAFE (%d)\n", OA_LIST_INLINE + 1, last,
                DS_ERR_RT_UNSAFE);
        fails++;
    }
    if (allocs != 0) {
        fprintf(stderr, "FAIL: locked: %ld malloc/calloc/realloc during the "
                "refused assert\n", allocs);
        fails++;
    }
    if (len != OA_LIST_INLINE) {
        fprintf(stderr, "FAIL: locked: the L token has joined %d R facts after "
                "the refusal, want %d\n", len, OA_LIST_INLINE);
        fails++;
    }

    /* Not live: the same asserts grow the list. A guard that refused
       regardless of the lock fails here. */
    if (drive_join_overflow(0, &last, &allocs, &len)) return fails + 1;
    if (last != DS_OK) {
        fprintf(stderr, "FAIL: unlocked: R fact %d gave status %d, want DS_OK\n",
                OA_LIST_INLINE + 1, last);
        fails++;
    }
    if (len != OA_LIST_INLINE + 1) {
        fprintf(stderr, "FAIL: unlocked: the L token has joined %d R facts, "
                "want %d\n", len, OA_LIST_INLINE + 1);
        fails++;
    }
    if (allocs == 0) {
        fprintf(stderr, "FAIL: unlocked: the list grew with no allocation, so "
                "the locked case's zero counts nothing\n");
        fails++;
    }
    return fails ? 1 : 0;
}

int main(void)
{
    int fail = 0;

    printf("--- a locked join list refuses to grow ---\n");
    fail |= test_rt_locked_join_list_refuses_to_grow();

    printf("--- intern zero resize ---\n");
    fail |= test_intern_zero_resize_after_lock();

    printf("--- zero malloc during pump (pre-filled WM) ---\n");
    fail |= test_zero_malloc_during_rt_pump();

    printf("--- zero malloc during assert+pump ---\n");
    fail |= test_zero_malloc_assert_and_pump();

    if (!fail) printf("PASS: test_rete4_alloc\n");
    return fail;
}
