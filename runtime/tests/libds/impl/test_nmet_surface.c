/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * The metric callback's surface ([NMET.1], [NMET.3], [NMET.6], [NMET.10.1]),
 * driven through the public API by events that emit [NMET.4.1]'s metrics:
 * ds_engine_clock_advance (ds.clock.advance_total, no labels), an assert
 * (ds.recorder.events_emitted_total{kind}), a NaN assert
 * (ds.facts.nan_rejected_total{schema,slot}) and a pump (the ds.intern.*
 * gauges, ds.clock.tick_total).
 *
 * PATHS: telemetry.c's ds_telemetry_emit_metric, reached from clock.c,
 * recorder.c, wm.c and the pump.
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "libds.h"

#include "engine.h"          /* ds_engine_register_schema */

static int failures = 0;

#define CHECK(cond, msg)                                                      \
    do {                                                                      \
        if (!(cond)) {                                                        \
            fprintf(stderr, "FAIL: %s (%s:%d)\n", (msg), __FILE__, __LINE__); \
            failures++;                                                       \
        }                                                                     \
    } while (0)

#define CHECK_OK(r, msg)                                                      \
    do {                                                                      \
        ds_result_t rr_ = (r);                                                \
        if (rr_.status != DS_OK) {                                            \
            fprintf(stderr, "FAIL: %s: status=%d detail=%s (%s:%d)\n", (msg), \
                    rr_.status, rr_.detail ? rr_.detail : "(null)",           \
                    __FILE__, __LINE__);                                      \
            failures++;                                                       \
        }                                                                     \
    } while (0)

static const ds_slot_desc_t SLOTS[2] = {
    { .name = "id", .type = DS_SLOT_TYPE_INT,
      .identity_role = DS_IDENTITY_KEY },
    { .name = "x",  .type = DS_SLOT_TYPE_FLOAT,
      .identity_role = DS_IDENTITY_MUTABLE },
};

static ds_engine_t *open_engine(const ds_schema_t **out)
{
    ds_engine_config_t cfg = {0};
    ds_engine_t *e = NULL;
    CHECK_OK(ds_engine_new(&cfg, &e), "engine_new");
    if (e == NULL) return NULL;
    CHECK_OK(ds_engine_register_schema(e, "Meter", DS_SCHEMA_LIFECYCLE_LOGICAL,
                                       0, SLOTS, 2, out),
             "register Meter");
    CHECK_OK(ds_engine_clock_set_mode(e, DS_CLOCK_MOCK), "mock clock");
    return e;
}

static ds_result_t assert_meter(ds_engine_t *e, const ds_schema_t *s,
                                int64_t id, double x)
{
    ds_slot_value_t v[2];
    memset(v, 0, sizeof v);
    v[0].kind = DS_SLOT_INT;   v[0].v.i = id;
    v[1].kind = DS_SLOT_FLOAT; v[1].v.f = x;
    ds_fact_t *f = NULL;
    return ds_engine_assert(e, s, v, 2, &f);
}

/* ---- a count of one metric, and what its last emission carried ---- */

typedef struct {
    const char *watch;
    int         n;
    bool        labels_null_when_none;   /* every emission with n_labels 0 */
    ds_status_t answer;                  /* what the callback returns */
} count_t;

static ds_result_t on_count(ds_engine_t *e, const ds_metric_t *m, void *user)
{
    (void)e;
    count_t *c = user;
    if (strcmp(m->name, c->watch) == 0) {
        c->n++;
        if (m->n_labels == 0 && m->labels != NULL)
            c->labels_null_when_none = false;
    }
    return (ds_result_t){ c->answer, c->answer == DS_OK ? NULL : "refused" };
}

/* No callback, and a NULL callback, drop each emission at its site: the
   operation succeeds, and a callback registered afterwards receives nothing
   that was emitted before it. */
static void test_nmet_1_3__a_dropped_emission_is_not_buffered(void)
{
    const ds_schema_t *s = NULL;
    ds_engine_t *e = open_engine(&s);
    if (e == NULL) return;
    count_t c = { .watch = "ds.clock.advance_total", .answer = DS_OK,
                  .labels_null_when_none = true };

    CHECK_OK(ds_engine_clock_advance(e, 10), "advance with no callback");
    CHECK_OK(ds_engine_set_metric_callback(e, on_count, &c), "register");
    CHECK(c.n == 0, "an emission before registration is not delivered later");
    CHECK_OK(ds_engine_clock_advance(e, 10), "advance with a callback");
    CHECK(c.n == 1, "an emission after registration is delivered -- control");

    CHECK_OK(ds_engine_set_metric_callback(e, NULL, NULL), "unregister");
    CHECK_OK(ds_engine_clock_advance(e, 10), "advance with a NULL callback");
    CHECK_OK(ds_engine_set_metric_callback(e, on_count, &c), "register again");
    CHECK(c.n == 1, "an emission under a NULL callback is not delivered later");
    ds_engine_free(e);
}

/* A metric with no labels carries `labels` NULL. */
static void test_nmet_3_1__no_labels_is_a_null_array(void)
{
    const ds_schema_t *s = NULL;
    ds_engine_t *e = open_engine(&s);
    if (e == NULL) return;
    count_t c = { .watch = "ds.clock.advance_total", .answer = DS_OK,
                  .labels_null_when_none = true };
    CHECK_OK(ds_engine_set_metric_callback(e, on_count, &c), "register");
    CHECK_OK(ds_engine_clock_advance(e, 10), "advance");
    CHECK(c.n == 1, "ds.clock.advance_total emitted -- premise");
    CHECK(c.labels_null_when_none, "its labels are NULL");
    ds_engine_free(e);
}

/* A callback that returns non-OK fails nothing and is not reported: each
   operation returns its own status, and the metrics keep arriving. */
static void test_nmet_6_5__the_return_value_is_ignored(void)
{
    const ds_schema_t *s = NULL;
    ds_engine_t *e = open_engine(&s);
    if (e == NULL) return;
    count_t c = { .watch = "ds.recorder.events_emitted_total",
                  .answer = DS_ERR_INVAL, .labels_null_when_none = true };
    CHECK_OK(ds_engine_set_metric_callback(e, on_count, &c), "register");

    CHECK_OK(assert_meter(e, s, 1, 1.0), "an assert is DS_OK");
    CHECK_OK(ds_engine_clock_advance(e, 10), "an advance is DS_OK");
    CHECK_OK(ds_engine_pump(e), "a pump is DS_OK");
    CHECK(assert_meter(e, s, 2, NAN).status == DS_ERR_NAN_REJECTED,
          "a refused assert keeps its own status, not the callback's");
    int before = c.n;
    CHECK(before > 0, "the callback ran -- premise");
    CHECK_OK(assert_meter(e, s, 3, 3.0), "a later assert is DS_OK");
    CHECK(c.n > before, "and its metrics still arrive");
    ds_engine_free(e);
}

/* ---- the metric and the stream event of each event, in order ---- */

typedef struct {
    int  metrics;     /* ds.recorder.events_emitted_total, so far */
    int  events;      /* stream events, so far */
    bool late;        /* a stream event arrived before its metric */
} order_t;

static ds_result_t order_metric(ds_engine_t *e, const ds_metric_t *m, void *user)
{
    (void)e;
    order_t *o = user;
    if (strcmp(m->name, "ds.recorder.events_emitted_total") == 0) o->metrics++;
    return DS_OK_R;
}

static ds_result_t order_stream(ds_engine_t *e, const ds_stream_ev_t *ev,
                                void *user)
{
    (void)e; (void)ev;
    order_t *o = user;
    o->events++;
    if (o->metrics < o->events) o->late = true;
    return DS_OK_R;
}

/* Every event the stream carries is counted, once, and its count reaches the
   metric callback before the event reaches the stream callback. */
/* @spec [NGST.3.3] */
static void test_nmet_10_1_2__each_event_is_counted_before_it_is_streamed(void)
{
    const ds_schema_t *s = NULL;
    ds_engine_t *e = open_engine(&s);
    if (e == NULL) return;
    order_t o = {0};
    CHECK_OK(ds_engine_set_metric_callback(e, order_metric, &o), "metric cb");
    CHECK_OK(ds_engine_set_stream_callback(e, order_stream, &o), "stream cb");

    CHECK_OK(assert_meter(e, s, 1, 1.0), "assert");
    CHECK_OK(ds_engine_pump(e), "pump");
    CHECK_OK(ds_engine_clock_advance(e, 10), "advance");
    CHECK_OK(assert_meter(e, s, 1, 2.0), "upsert");
    CHECK_OK(ds_engine_pump(e), "pump again");

    CHECK(o.events > 0, "the session streamed events -- premise");
    CHECK(!o.late, "no event reached the stream before its count");
    CHECK(o.metrics == o.events, "each streamed event counted exactly once");
    ds_engine_free(e);
}

/* ---- every name emitted, against the inventory and its shape ---- */

/* [NMET.4.1]'s table and the two deferred tables, currency's ([NMET.4.5])
 * and the samples plane's ([NMET.4.9]). */
static const char *const INVENTORY[] = {
    "ds.calls.arg_error_total",
    "ds.clock.advance_total",
    "ds.clock.tick_total",
    "ds.errors.code_invariant_total",
    "ds.facts.nan_rejected_total",
    "ds.facts.noop_reassert_suppressed_total",
    "ds.intern.arena_high_water_bytes",
    "ds.intern.bytes",
    "ds.intern.entries",
    "ds.intern.pinned_entries",
    "ds.json.nonfinite_total",
    "ds.recorder.events_emitted_total",
    "ds.samples.dropped_total",
    "ds.samples.emitted_total",
    "ds.currency.fx_rate_ambiguous_total",
    "ds.currency.fx_rate_missing_total",
};

typedef struct {
    int  seen;
    int  outside;     /* names neither table lists */
    int  misshapen;   /* not ds.<component>.<name> */
    int  bad_suffix;  /* a counter without `_total`, or a gauge with it */
    char first_bad[96];
} names_t;

static bool ends_with(const char *s, const char *tail)
{
    size_t n = strlen(s), t = strlen(tail);
    return n >= t && strcmp(s + n - t, tail) == 0;
}

static void note_bad(names_t *c, const char *name)
{
    if (c->first_bad[0] == '\0') {
        strncpy(c->first_bad, name, sizeof c->first_bad - 1);
        c->first_bad[sizeof c->first_bad - 1] = '\0';
    }
}

static ds_result_t on_name(ds_engine_t *e, const ds_metric_t *m, void *user)
{
    (void)e;
    names_t *c = user;
    c->seen++;
    bool listed = false;
    for (size_t i = 0; i < sizeof INVENTORY / sizeof INVENTORY[0]; i++)
        if (strcmp(m->name, INVENTORY[i]) == 0) listed = true;
    if (!listed) { c->outside++; note_bad(c, m->name); }

    /* `ds`, a component and a name: two dots, no empty part. */
    const char *d1 = strchr(m->name, '.');
    const char *d2 = d1 ? strchr(d1 + 1, '.') : NULL;
    if (strncmp(m->name, "ds.", 3) != 0 || d2 == NULL || d2 == d1 + 1
            || d2[1] == '\0' || strchr(d2 + 1, '.') != NULL) {
        c->misshapen++; note_bad(c, m->name);
    }
    if ((m->kind == DS_METRIC_COUNTER && !ends_with(m->name, "_total"))
            || (m->kind == DS_METRIC_GAUGE && ends_with(m->name, "_total"))) {
        c->bad_suffix++; note_bad(c, m->name);
    }
    return DS_OK_R;
}

/* Every metric a session of asserts, refusals, advances and pumps emits is a
   row of the inventory, named ds.<component>.<name>, a counter ending in
   `_total` and a gauge not. */
/* @spec [NMET.1.4] [NMET.1.5] [NMET.2.2.2] [NMET.2.3.2] */
static void test_nmet_4_2__every_emitted_name_is_in_the_inventory(void)
{
    const ds_schema_t *s = NULL;
    ds_engine_t *e = open_engine(&s);
    if (e == NULL) return;
    names_t c = {0};
    CHECK_OK(ds_engine_set_metric_callback(e, on_name, &c), "register");

    CHECK_OK(assert_meter(e, s, 1, 1.0), "assert");
    CHECK_OK(assert_meter(e, s, 1, 1.0), "a no-op reassertion");
    CHECK(assert_meter(e, s, 2, NAN).status == DS_ERR_NAN_REJECTED, "a NaN");
    CHECK_OK(ds_engine_clock_advance(e, 10), "advance");
    CHECK_OK(ds_engine_pump(e), "pump");
    CHECK_OK(assert_meter(e, s, 1, 2.0), "an upsert");
    CHECK_OK(ds_engine_pump(e), "pump again");

    CHECK(c.seen >= 6, "the session emitted metrics -- premise");
    if (c.first_bad[0] != '\0')
        fprintf(stderr, "  first offending name: %s\n", c.first_bad);
    CHECK(c.outside == 0, "every name is a row of the inventory");
    CHECK(c.misshapen == 0, "every name is ds.<component>.<name>");
    CHECK(c.bad_suffix == 0, "counters end in _total and gauges do not");
    ds_engine_free(e);
}

int main(void)
{
    test_nmet_1_3__a_dropped_emission_is_not_buffered();
    test_nmet_3_1__no_labels_is_a_null_array();
    test_nmet_6_5__the_return_value_is_ignored();
    test_nmet_10_1_2__each_event_is_counted_before_it_is_streamed();
    test_nmet_4_2__every_emitted_name_is_in_the_inventory();
    if (failures) {
        fprintf(stderr, "test_nmet_surface: %d failure(s)\n", failures);
        return 1;
    }
    printf("test_nmet_surface: OK\n");
    return 0;
}
