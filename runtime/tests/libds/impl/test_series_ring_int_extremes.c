/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * The ring buffer's `min` and `max` over an Int element type are an observed
 * sample, exactly ([LSER.17.2]): taken in int64, never through a double.
 *
 * Through a double, every Int in [2^63 - 512, 2^63 - 1] becomes 2^63, which has
 * no int64; above 2^53 neighbouring samples become one value. So each case
 * below holds samples a double cannot tell apart and requires the exact one,
 * and the first holds a sample whose double would have no Int at all. The
 * double helpers, `ds_series_ring_buffer_min` and `_max`, are shown to lose the
 * distinction on the same samples: the control that the cases need int64.
 */
#include <stdint.h>
#include <stdio.h>

#include "series/ring_buffer.h"

static int fails = 0;

static void expect_i64(const char *what, int64_t got, int64_t want)
{
    if (got != want) {
        fprintf(stderr, "FAIL: %s: got %lld, want %lld\n", what,
                (long long) got, (long long) want);
        fails++;
    }
}

static ds_series_ring_buffer_t *ring_of(const int64_t *xs, size_t n)
{
    ds_series_ring_buffer_t *rb =
        ds_series_ring_buffer_new(DS_SERIES_RING_ELEM_INT, 0, 0);
    if (rb == NULL) return NULL;
    for (size_t i = 0; i < n; i++)
        ds_series_ring_buffer_update_int(rb, xs[i], (uint64_t) (i + 1));
    return rb;
}

/* INT64_MAX and its neighbour, which a double rounds to 2^63. */
static void test_top_of_the_range(void)
{
    const int64_t xs[] = { INT64_MAX - 1, INT64_MAX, INT64_MAX - 511 };
    ds_series_ring_buffer_t *rb = ring_of(xs, 3);
    if (rb == NULL) { fprintf(stderr, "FAIL: ring alloc\n"); fails++; return; }
    expect_i64("max at the top of the range", ds_series_ring_buffer_max_int(rb),
               INT64_MAX);
    expect_i64("min at the top of the range", ds_series_ring_buffer_min_int(rb),
               INT64_MAX - 511);
    /* The control: through a double all three are 2^63. */
    if (ds_series_ring_buffer_max(rb) != ds_series_ring_buffer_min(rb)) {
        fprintf(stderr, "FAIL: the double helpers tell these samples apart, so "
                "this case shows nothing about int64\n");
        fails++;
    }
    ds_series_ring_buffer_free(rb);
}

/* 2^53 + 1 and 2^53 are one double. */
static void test_past_double_precision(void)
{
    const int64_t two53 = (int64_t) 1 << 53;
    const int64_t xs[] = { two53 + 1, two53, -two53 - 1, -two53 };
    ds_series_ring_buffer_t *rb = ring_of(xs, 4);
    if (rb == NULL) { fprintf(stderr, "FAIL: ring alloc\n"); fails++; return; }
    expect_i64("max past 2^53", ds_series_ring_buffer_max_int(rb), two53 + 1);
    expect_i64("min past -2^53", ds_series_ring_buffer_min_int(rb), -two53 - 1);
    ds_series_ring_buffer_free(rb);
}

/* The bottom of the range, which a double holds exactly: the int64 path still
   answers it. */
static void test_bottom_of_the_range(void)
{
    const int64_t xs[] = { 0, INT64_MIN, -1 };
    ds_series_ring_buffer_t *rb = ring_of(xs, 3);
    if (rb == NULL) { fprintf(stderr, "FAIL: ring alloc\n"); fails++; return; }
    expect_i64("min at the bottom of the range",
               ds_series_ring_buffer_min_int(rb), INT64_MIN);
    expect_i64("max beside it", ds_series_ring_buffer_max_int(rb), 0);
    ds_series_ring_buffer_free(rb);
}

/* An empty window, and a Float element type, answer 0: the Int helpers read
   only Int samples. */
static void test_empty_and_wrong_type(void)
{
    ds_series_ring_buffer_t *rb =
        ds_series_ring_buffer_new(DS_SERIES_RING_ELEM_INT, 0, 0);
    if (rb == NULL) { fprintf(stderr, "FAIL: ring alloc\n"); fails++; return; }
    expect_i64("min of an empty window", ds_series_ring_buffer_min_int(rb), 0);
    expect_i64("max of an empty window", ds_series_ring_buffer_max_int(rb), 0);
    ds_series_ring_buffer_free(rb);

    rb = ds_series_ring_buffer_new(DS_SERIES_RING_ELEM_FLOAT, 0, 0);
    if (rb == NULL) { fprintf(stderr, "FAIL: ring alloc\n"); fails++; return; }
    ds_series_ring_buffer_update_float(rb, 5.0, 1);
    expect_i64("min_int of a Float ring", ds_series_ring_buffer_min_int(rb), 0);
    expect_i64("max_int of a Float ring", ds_series_ring_buffer_max_int(rb), 0);
    ds_series_ring_buffer_free(rb);
}

int main(void)
{
    test_top_of_the_range();
    test_past_double_precision();
    test_bottom_of_the_range();
    test_empty_and_wrong_type();
    if (fails) {
        fprintf(stderr, "test_series_ring_int_extremes: %d FAILED\n", fails);
        return 1;
    }
    printf("test_series_ring_int_extremes: OK\n");
    return 0;
}
