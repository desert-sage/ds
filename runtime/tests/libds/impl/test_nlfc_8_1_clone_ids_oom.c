/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * @spec [NLFC.8.1] [LFST.5.6]
 * ds_engine_clone when copying the run id or the tier id runs out of memory.
 * Every event_id derives from the two ids ([LFST.5.6]), so a clone without
 * them would write another stream than its source's. A clone that comes back
 * carries both; one that cannot copy them answers DS_ERR_OOM and hands out
 * nothing.
 *
 * strdup is wrapped (libds's ds_strdup is weak over it), and only a strdup of
 * one of the two id strings fails, so nothing else the clone allocates is
 * disturbed. Each such strdup made during a clone fails in its turn. The
 * control counts them, so the sweep reaches every one: the copies of the
 * clone's own ds_engine_new, and the copies the clone makes after it.
 */
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "libds.h"

static int failures = 0;

#define CHECK(cond, msg)                                                      \
    do {                                                                      \
        if (!(cond)) {                                                        \
            fprintf(stderr, "FAIL: %s (%s:%d)\n", (msg), __FILE__, __LINE__); \
            failures++;                                                       \
        }                                                                     \
    } while (0)

char *__real_strdup(const char *s);

#define RUN  "the-run"
#define TIER "the-tier"

static bool g_watching = false;
static int  g_id_dups  = 0;   /* strdups of an id string while watching */
static int  g_fail_at  = 0;   /* the one that fails; 0: none */

char *__wrap_strdup(const char *s)
{
    if (g_watching && s != NULL &&
        (strcmp(s, RUN) == 0 || strcmp(s, TIER) == 0) &&
        ++g_id_dups == g_fail_at)
        return NULL;
    return __real_strdup(s);
}

static bool same(const char *got, const char *want)
{
    return got != NULL && strcmp(got, want) == 0;
}

/* Whether `e` carries the source's run id and tier id. */
static bool has_ids(const ds_engine_t *e)
{
    const char *run = NULL, *tier = NULL;
    if (ds_engine_get_run_id(e, &run).status != DS_OK) return false;
    if (ds_engine_get_tier_id(e, &tier).status != DS_OK) return false;
    return same(run, RUN) && same(tier, TIER);
}

static ds_status_t clone_watched(const ds_engine_t *src, int fail_at,
                                 ds_engine_t **out)
{
    g_id_dups  = 0;
    g_fail_at  = fail_at;
    g_watching = true;
    ds_status_t st = ds_engine_clone(src, out).status;
    g_watching = false;
    return st;
}

int main(void)
{
    ds_engine_config_t cfg = { .run_id = RUN, .tier_id = TIER };
    ds_engine_t *src = NULL;
    if (ds_engine_new(&cfg, &src).status != DS_OK || src == NULL) {
        fprintf(stderr, "FAIL: engine_new\n");
        return 1;
    }
    CHECK(has_ids(src), "the source carries both ids");

    /* The control: with memory the clone carries both ids, and the count is
       every id copy the sweep below must reach. Without it, a clone that copied
       nothing would pass the sweep over nothing. */
    ds_engine_t *c = NULL;
    ds_status_t st = clone_watched(src, 0, &c);
    const int n = g_id_dups;
    CHECK(st == DS_OK && c != NULL && has_ids(c), "the control clone carries both ids");
    CHECK(n >= 2, "the control clone copies each id");
    if (c != NULL) ds_engine_free(c);

    for (int at = 1; at <= n; at++) {
        c = src;   /* to see it cleared */
        st = clone_watched(src, at, &c);
        if (g_id_dups < at) {
            fprintf(stderr, "FAIL: id copy %d of %d was never made\n", at, n);
            failures++;
        } else if (st == DS_OK) {
            if (c == NULL || !has_ids(c)) {
                fprintf(stderr, "FAIL: id copy %d of %d failed and the clone "
                        "answered DS_OK without its ids\n", at, n);
                failures++;
            }
        } else if (st != DS_ERR_OOM || c != NULL) {
            fprintf(stderr, "FAIL: id copy %d of %d failed: status %d, clone "
                    "%s\n", at, n, st, c == NULL ? "NULL" : "handed out");
            failures++;
        }
        if (st == DS_OK && c != NULL) ds_engine_free(c);
    }

    ds_engine_free(src);
    if (failures) {
        fprintf(stderr, "test_nlfc_8_1_clone_ids_oom: %d failure(s)\n", failures);
        return 1;
    }
    printf("test_nlfc_8_1_clone_ids_oom: OK (%d id copies failed in turn)\n", n);
    return 0;
}
