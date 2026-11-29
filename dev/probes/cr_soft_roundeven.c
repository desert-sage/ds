/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * cr_soft_roundeven.c — roundeven(), for a C library that has none.
 *
 * CORE-MATH's sin calls __builtin_roundeven unconditionally (sin/sin.c at the
 * pin), which on a target with no rounding instruction is a call to the C
 * library's `roundeven`. picolibc 1.8.10 has none -- no declaration and no
 * symbol -- so sin cannot link against it. cr_probe_emu.py links this object
 * only where a link test shows the target's libc lacks the function, and
 * reports it as a SHIM, as it does cr_compat.h's: a vendored CORE-MATH on
 * such a target needs the same.
 *
 * Round to the nearest integer, ties to even, from the bits: exact, and no
 * floating-point operation beyond `x + x` to quiet a NaN.
 */
#include <stdint.h>
#include <string.h>

double roundeven(double x)
{
    uint64_t u;
    memcpy(&u, &x, 8);
    int biased = (int)((u >> 52) & 0x7ff);
    if (biased == 0x7ff) return x + x;             /* NaN (quieted) or infinity */
    int e = biased - 1023;
    uint64_t sign = u & ((uint64_t)1 << 63);
    if (e >= 52) return x;                          /* already an integer */
    if (e < -1) {                                   /* |x| < 0.5, zero included */
        memcpy(&x, &sign, 8);
        return x;
    }
    if (e == -1) {                                  /* 0.5 <= |x| < 1 */
        uint64_t r = (u & ~((uint64_t)1 << 63)) == 0x3fe0000000000000ull
                         ? sign                          /* exactly 0.5: to 0 */
                         : sign | 0x3ff0000000000000ull; /* otherwise: to 1 */
        memcpy(&x, &r, 8);
        return x;
    }
    uint64_t unit = (uint64_t)1 << (52 - e);        /* the value 1 at this exponent */
    uint64_t frac = u & (unit - 1);
    if (frac == 0) return x;
    uint64_t half = unit >> 1;
    u &= ~(unit - 1);
    if (frac > half || (frac == half && (u & unit))) u += unit; /* carries into the exponent */
    memcpy(&x, &u, 8);
    return x;
}
