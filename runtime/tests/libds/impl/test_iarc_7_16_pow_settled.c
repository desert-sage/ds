/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * [IARC.7.16]: ds_pow settles a finite x with a finite y, |y| >= 2^1014, and
 * hands every other pair to CORE-MATH unchanged.
 *
 * Which way a pair goes is read from ds_pow_way, the decision ds_pow takes. The
 * values alone could not show it: CORE-MATH returns the same 1, +Inf and +0
 * whenever its rounding test passes, so a guard that never ran would pass a
 * value check. Each settled value is then checked to the bit, a zero's sign
 * included, against the clause's three cases.
 *
 * The values are built from their bits, so nothing here is folded or calls
 * libm.
 */
#include <stdio.h>
#include <string.h>
#include <stdint.h>

#include "core_math.h"

static int fails = 0;
static int checked = 0;   /* rows compared, printed so a short run is visible */

static double d_of(uint64_t u)
{
    double d;
    memcpy(&d, &u, sizeof d);
    return d;
}

static uint64_t bits(double d)
{
    uint64_t u;
    memcpy(&u, &d, sizeof u);
    return u;
}

#define POS_INF   0x7ff0000000000000ULL
#define NEG_INF   0xfff0000000000000ULL
#define QNAN      0x7ff8000000000000ULL
#define POS_ZERO  0x0000000000000000ULL
#define NEG_ZERO  0x8000000000000000ULL
#define ONE       0x3ff0000000000000ULL
#define TWO       0x4000000000000000ULL
#define HALF      0x3fe0000000000000ULL
#define Y_MIN     0x7f50000000000000ULL   /* 2^1014 */
#define Y_BELOW   0x7f4fffffffffffffULL   /* nextbelow(2^1014) */
#define Y_MAX     0x7fefffffffffffffULL   /* 0x1.fffffffffffffp1023 */
#define NEG       0x8000000000000000ULL

static const char *way_name(ds_pow_way_t w)
{
    switch (w) {
    case DS_POW_CORE_MATH:    return "core-math";
    case DS_POW_SETTLED_ONE:  return "one";
    case DS_POW_SETTLED_INF:  return "+inf";
    case DS_POW_SETTLED_ZERO: return "+0";
    }
    return "?";
}

static int way_differs(uint64_t x, uint64_t y, ds_pow_way_t want, ds_pow_way_t *got)
{
    *got = ds_pow_way(d_of(x), d_of(y));
    return *got != want;
}

static int val_differs(uint64_t x, uint64_t y, uint64_t want, uint64_t *got)
{
    *got = bits(ds_pow(d_of(x), d_of(y)));
    return *got != want;
}

static void way(const char *what, uint64_t x, uint64_t y, ds_pow_way_t want)
{
    ds_pow_way_t got;
    checked++;
    if (way_differs(x, y, want, &got)) {
        fprintf(stderr, "FAIL way    %-34s got %s  want %s\n",
                what, way_name(got), way_name(want));
        fails++;
    }
}

static void val(const char *what, uint64_t x, uint64_t y, uint64_t want)
{
    uint64_t got;
    checked++;
    if (val_differs(x, y, want, &got)) {
        fprintf(stderr, "FAIL value  %-34s got %016llx  want %016llx\n",
                what, (unsigned long long)got, (unsigned long long)want);
        fails++;
    }
}

/* The comparisons detect a mismatch, and agree on a match, before any row is
   trusted ([STYL.5.10.5]). */
static void selftest(void)
{
    ds_pow_way_t w;
    uint64_t v;
    if (!way_differs(TWO, Y_MIN, DS_POW_CORE_MATH, &w) ||
        way_differs(TWO, Y_MIN, DS_POW_SETTLED_INF, &w) ||
        !val_differs(TWO, Y_MIN, POS_ZERO, &v) ||
        val_differs(TWO, Y_MIN, POS_INF, &v)) {
        fprintf(stderr, "FAIL selftest: the comparisons do not tell a match from "
                        "a mismatch -- every row below would pass vacuously\n");
        fails++;
    }
}

/* The bound: 2^1014 and the largest finite y are settled, both signs. */
static void test_iarc_7_16__settled_from_the_bound(void)
{
    way("2 ** 2^1014",              TWO, Y_MIN,         DS_POW_SETTLED_INF);
    way("2 ** -2^1014",             TWO, Y_MIN | NEG,   DS_POW_SETTLED_ZERO);
    way("2 ** max",                 TWO, Y_MAX,         DS_POW_SETTLED_INF);
    way("2 ** -max",                TWO, Y_MAX | NEG,   DS_POW_SETTLED_ZERO);
}

/* Below the bound, and every non-finite operand, is CORE-MATH's. */
static void test_iarc_7_16__everything_else_to_core_math(void)
{
    way("2 ** nextbelow(2^1014)",   TWO, Y_BELOW,       DS_POW_CORE_MATH);
    way("2 ** -nextbelow(2^1014)",  TWO, Y_BELOW | NEG, DS_POW_CORE_MATH);
    way("2 ** NaN",                 TWO, QNAN,          DS_POW_CORE_MATH);
    way("2 ** +Inf",                TWO, POS_INF,       DS_POW_CORE_MATH);
    way("2 ** -Inf",                TWO, NEG_INF,       DS_POW_CORE_MATH);
    way("+Inf ** 2^1014",           POS_INF, Y_MIN,     DS_POW_CORE_MATH);
    way("-Inf ** 2^1014",           NEG_INF, Y_MIN,     DS_POW_CORE_MATH);
    way("NaN ** 2^1014",            QNAN, Y_MIN,        DS_POW_CORE_MATH);
    way("1 ** NaN",                 ONE, QNAN,          DS_POW_CORE_MATH);
    /* and what CORE-MATH answers comes back unchanged */
    val("2 ** nextbelow(2^1014)",   TWO, Y_BELOW,       POS_INF);
    val("0.5 ** 2",                 HALF, TWO,          0x3fd0000000000000ULL);
    val("1 ** NaN",                 ONE, QNAN,          ONE);
}

/* `1` where |x| = 1. */
static void test_iarc_7_16__one_where_x_is_one(void)
{
    way("1 ** 2^1014",              ONE, Y_MIN,         DS_POW_SETTLED_ONE);
    way("-1 ** 2^1014",             ONE | NEG, Y_MIN,   DS_POW_SETTLED_ONE);
    way("-1 ** -2^1014",            ONE | NEG, Y_MIN | NEG, DS_POW_SETTLED_ONE);
    val("1 ** 2^1014",              ONE, Y_MIN,         ONE);
    val("-1 ** 2^1014",             ONE | NEG, Y_MIN,   ONE);
    val("-1 ** -2^1014",            ONE | NEG, Y_MIN | NEG, ONE);
}

/* `+Inf` where |x| > 1 and y > 0, or |x| < 1 and y < 0, a zero x included. */
static void test_iarc_7_16__inf(void)
{
    way("2 ** 2^1014",              TWO, Y_MIN,         DS_POW_SETTLED_INF);
    way("-2 ** 2^1014",             TWO | NEG, Y_MIN,   DS_POW_SETTLED_INF);
    way("0.5 ** -2^1014",           HALF, Y_MIN | NEG,  DS_POW_SETTLED_INF);
    way("+0 ** -2^1014",            POS_ZERO, Y_MIN | NEG, DS_POW_SETTLED_INF);
    way("-0 ** -2^1014",            NEG_ZERO, Y_MIN | NEG, DS_POW_SETTLED_INF);
    val("2 ** 2^1014",              TWO, Y_MIN,         POS_INF);
    val("-2 ** 2^1014",             TWO | NEG, Y_MIN,   POS_INF);
    val("0.5 ** -2^1014",           HALF, Y_MIN | NEG,  POS_INF);
    val("+0 ** -2^1014",            POS_ZERO, Y_MIN | NEG, POS_INF);
    val("-0 ** -2^1014",            NEG_ZERO, Y_MIN | NEG, POS_INF);
}

/* `+0` where |x| > 1 and y < 0, or |x| < 1 and y > 0, a zero x included. */
static void test_iarc_7_16__zero(void)
{
    way("2 ** -2^1014",             TWO, Y_MIN | NEG,   DS_POW_SETTLED_ZERO);
    way("-2 ** -2^1014",            TWO | NEG, Y_MIN | NEG, DS_POW_SETTLED_ZERO);
    way("0.5 ** 2^1014",            HALF, Y_MIN,        DS_POW_SETTLED_ZERO);
    way("-0.5 ** 2^1014",           HALF | NEG, Y_MIN,  DS_POW_SETTLED_ZERO);
    way("+0 ** 2^1014",             POS_ZERO, Y_MIN,    DS_POW_SETTLED_ZERO);
    way("-0 ** 2^1014",             NEG_ZERO, Y_MIN,    DS_POW_SETTLED_ZERO);
    val("2 ** -2^1014",             TWO, Y_MIN | NEG,   POS_ZERO);
    val("-2 ** -2^1014",            TWO | NEG, Y_MIN | NEG, POS_ZERO);
    val("0.5 ** 2^1014",            HALF, Y_MIN,        POS_ZERO);
    val("-0.5 ** 2^1014",           HALF | NEG, Y_MIN,  POS_ZERO);
    val("+0 ** 2^1014",             POS_ZERO, Y_MIN,    POS_ZERO);
    val("-0 ** 2^1014",             NEG_ZERO, Y_MIN,    POS_ZERO);
}

int main(void)
{
    selftest();
    test_iarc_7_16__settled_from_the_bound();
    test_iarc_7_16__everything_else_to_core_math();
    test_iarc_7_16__one_where_x_is_one();
    test_iarc_7_16__inf();
    test_iarc_7_16__zero();

    if (fails) {
        fprintf(stderr, "\ntest_iarc_7_16_pow_settled: %d row(s) FAILED\n", fails);
        return 1;
    }
    printf("test_iarc_7_16_pow_settled: OK (%d rows)\n", checked);
    return 0;
}
