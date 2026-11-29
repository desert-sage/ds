/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/* core_math_pow — the one `pow` libds, the Mercury runtime and the compiler
 * evaluate ([IARC.7.16]).
 *
 * CORE-MATH's `pow` bounds its error for |y log|x|| < 745. An exponent with
 * |y| >= 2^1014 makes phase 1 give up and hands phase 2 a product outside that
 * range, whose rounding test can then fail and reach `exact_pow`'s int64
 * conversion of E*y or phase 3's shifts, neither of which is defined there.
 * Such a y is an even integer, and |y log|x|| >= 2^961 wherever |x| != 1, so
 * the correctly rounded result is 1, +Inf or +0, decided here from |x| and the
 * sign of y alone. Every other pair, NaN and the infinities included, goes to
 * CORE-MATH unchanged, its files unmodified ([IARC.7.10]).
 *
 * Finiteness and magnitude are read from the bits: no isfinite or fabs, which
 * the microcontroller rows ([IARC.7.11]) would otherwise need from a libm. */
#include <stdint.h>
#include <string.h>

#include "core_math.h"

#define DS_POW_ABS_MASK   0x7fffffffffffffffULL
#define DS_POW_EXP_ALL    0x7ff0000000000000ULL   /* an infinity; above it NaN */
#define DS_POW_Y_SETTLED  0x7f50000000000000ULL   /* 2^1014 */
#define DS_POW_ONE_BITS   0x3ff0000000000000ULL   /* 1.0 */
#define DS_POW_SIGN       0x8000000000000000ULL

static uint64_t ds_pow_bits(double d)
{
    uint64_t u;
    memcpy(&u, &d, sizeof u);
    return u;
}

static double ds_pow_double(uint64_t u)
{
    double d;
    memcpy(&d, &u, sizeof d);
    return d;
}

ds_pow_way_t ds_pow_way(double x, double y)
{
    uint64_t ax = ds_pow_bits(x) & DS_POW_ABS_MASK;
    uint64_t uy = ds_pow_bits(y);
    uint64_t ay = uy & DS_POW_ABS_MASK;

    if (ax >= DS_POW_EXP_ALL || ay >= DS_POW_EXP_ALL)
        return DS_POW_CORE_MATH;          /* x or y is infinite or NaN */
    if (ay < DS_POW_Y_SETTLED)
        return DS_POW_CORE_MATH;          /* |y| < 2^1014 */
    if (ax == DS_POW_ONE_BITS)
        return DS_POW_SETTLED_ONE;        /* |x| = 1 */
    /* |x| > 1 with y > 0, or |x| < 1 (a zero included) with y < 0 */
    if ((ax > DS_POW_ONE_BITS) == ((uy & DS_POW_SIGN) == 0))
        return DS_POW_SETTLED_INF;
    return DS_POW_SETTLED_ZERO;
}

double ds_pow(double x, double y)
{
    switch (ds_pow_way(x, y)) {
    case DS_POW_SETTLED_ONE:  return 1.0;
    case DS_POW_SETTLED_INF:  return ds_pow_double(DS_POW_EXP_ALL);
    case DS_POW_SETTLED_ZERO: return 0.0;
    case DS_POW_CORE_MATH:    break;
    }
    return ds_cm_pow(x, y);
}
