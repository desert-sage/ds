/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * test_float_bits — float_bits.h's tests over every class of double
 * ([RDSC.9.10], [NDET.1.4]): a quiet and a signalling NaN of each sign, both
 * infinities, the largest finite, the least subnormal, both zeros and a
 * normal. rdsc_9_10_nan holds for the NaNs alone, ds_float_nonfinite for the
 * NaNs and the infinities.
 *
 * Where the platform has a floating-point environment, both tests of a
 * signalling NaN leave FE_INVALID clear, which a comparison of the value
 * would set: that is why the refusals test the bits.
 *
 * vg "no": valgrind does not track the exception flags, which the second half
 * reads.
 */
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "engine.h"       /* DS_FP_ENV, and <fenv.h> where it is 1 */
#include "float_bits.h"

static int g_fails;
#define CHECK(cond, msg)                                                     \
    do { if (!(cond)) {                                                      \
        fprintf(stderr, "FAIL: %s (%s:%d)\n", (msg), __FILE__, __LINE__);    \
        g_fails++;                                                           \
    } } while (0)

static double from_bits(uint64_t bits)
{
    double d;
    memcpy(&d, &bits, sizeof d);
    return d;
}

typedef struct {
    const char *name;
    uint64_t    bits;
    int         nan;
    int         nonfinite;
} class_t;

static const class_t CLASSES[] = {
    { "+quiet NaN",          0x7FF8000000000000ull, 1, 1 },
    { "-quiet NaN",          0xFFF8000000000000ull, 1, 1 },
    { "+signalling NaN",     0x7FF0000000000001ull, 1, 1 },
    { "-signalling NaN",     0xFFF0000000000001ull, 1, 1 },
    { "+NaN, full payload",  0x7FFFFFFFFFFFFFFFull, 1, 1 },
    { "+infinity",           0x7FF0000000000000ull, 0, 1 },
    { "-infinity",           0xFFF0000000000000ull, 0, 1 },
    { "largest finite",      0x7FEFFFFFFFFFFFFFull, 0, 0 },
    { "-largest finite",     0xFFEFFFFFFFFFFFFFull, 0, 0 },
    { "least subnormal",     0x0000000000000001ull, 0, 0 },
    { "+0",                  0x0000000000000000ull, 0, 0 },
    { "-0",                  0x8000000000000000ull, 0, 0 },
    { "1.0",                 0x3FF0000000000000ull, 0, 0 },
};

int main(void)
{
    const size_t n = sizeof CLASSES / sizeof CLASSES[0];
    for (size_t i = 0; i < n; i++) {
        const class_t *c = &CLASSES[i];
        const double d = from_bits(c->bits);
        if (ds_float_bits(d) != c->bits) {
            fprintf(stderr, "  %s\n", c->name);
            CHECK(0, "ds_float_bits gives the bits back");
        }
        if (rdsc_9_10_nan_bits(c->bits) != (c->nan != 0)
            || rdsc_9_10_nan(d) != (c->nan != 0)) {
            fprintf(stderr, "  %s\n", c->name);
            CHECK(0, "rdsc_9_10_nan holds for a NaN and for nothing else");
        }
        if (ds_float_nonfinite(d) != (c->nonfinite != 0)) {
            fprintf(stderr, "  %s\n", c->name);
            CHECK(0, "ds_float_nonfinite holds for a NaN or an infinity");
        }
    }

#if DS_FP_ENV && defined(FE_INVALID)
    {
        const double snan = from_bits(0x7FF0000000000001ull);
        (void) feclearexcept(FE_ALL_EXCEPT);
        const int is_nan = rdsc_9_10_nan(snan);
        const int nonfinite = ds_float_nonfinite(snan);
        CHECK(is_nan && nonfinite, "a signalling NaN is a NaN and not finite");
        CHECK(fetestexcept(FE_INVALID) == 0,
              "testing a signalling NaN's bits raises no invalid flag");
    }
#else
    printf("test_float_bits: no floating-point environment; the flag half is "
           "not run\n");
#endif

    if (g_fails) {
        fprintf(stderr, "test_float_bits: %d failure(s)\n", g_fails);
        return 1;
    }
    printf("test_float_bits: OK\n");
    return 0;
}
