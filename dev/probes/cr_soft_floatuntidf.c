/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * cr_soft_floatuntidf.c — __floatuntidf, for a 32-bit target whose runtime has
 * none.
 *
 * CORE-MATH's sin converts a 128-bit unsigned integer to double
 * (`t.f = (u << 15) >> 75` in reduce_fast, sin/sin.c at the pin). Clang
 * compiles the 128-bit arithmetic inline on 32-bit targets but lowers that
 * conversion to a call to the runtime helper __floatuntidf -- and no 32-bit
 * runtime in the image has it: libgcc builds no TImode helpers on 32-bit
 * targets, and there is no bare-metal compiler-rt. So sin cannot link on any
 * 32-bit target without this. cr_probe_emu.py links it only where a link
 * test shows the symbol missing, and reports it as a SHIM.
 *
 * THE CALLING CONVENTION IS THE HAZARD, not the arithmetic. The call is a
 * compiler libcall on an i128, whose convention is the backend's and not
 * necessarily a C function's taking an unsigned _BitInt(128). So the argument
 * is received as the backend passes it, per architecture, and
 * cr_u128_selftest() (cr_probe_core.c) checks on every run, through the very
 * libcall path sin uses, that it was received right: a wrong guess fails that
 * test rather than giving wrong sin results quietly.
 *
 * Round to nearest, ties to even, from the bits: exact, and no floating-point
 * operation at all -- this target's double add is not to be trusted
 * (cr_dadd_check.c).
 */
#include <stdint.h>
#include <string.h>

static double u128_to_double(uint64_t hi, uint64_t lo)
{
    if (hi == 0 && lo == 0) return 0.0;
    int n = hi ? 128 - __builtin_clzll(hi) : 64 - __builtin_clzll(lo); /* bit length */
    uint64_t m;
    int e = n - 1;
    if (n <= 53) {
        m = lo << (53 - n);
    } else {
        int s = n - 53; /* bits dropped */
        /* m = the top 53 bits; rem = the dropped ones, compared with half */
        if (s >= 64) m = hi >> (s - 64);
        else m = (lo >> s) | (hi << (64 - s));
        uint64_t rem_hi, rem_lo, half_hi, half_lo;
        if (s > 64) { rem_hi = hi & ((1ull << (s - 64)) - 1); rem_lo = lo; }
        else if (s == 64) { rem_hi = 0; rem_lo = lo; }
        else { rem_hi = 0; rem_lo = lo & ((1ull << s) - 1); }
        if (s - 1 >= 64) { half_hi = 1ull << (s - 1 - 64); half_lo = 0; }
        else { half_hi = 0; half_lo = 1ull << (s - 1); }
        int above = rem_hi > half_hi || (rem_hi == half_hi && rem_lo > half_lo);
        int tie = rem_hi == half_hi && rem_lo == half_lo;
        if (above || (tie && (m & 1))) {
            m++;
            if (m >> 53) { m >>= 1; e++; }
        }
    }
    uint64_t bits = (uint64_t)(e + 1023) << 52 | (m & ((1ull << 52) - 1));
    double d;
    memcpy(&d, &bits, 8);
    return d;
}

#if defined(__riscv) && __riscv_xlen == 32
/* RISC-V ILP32: a scalar wider than 2*XLEN is passed by reference */
double __floatuntidf(const uint32_t *w)
{
    return u128_to_double((uint64_t)w[3] << 32 | w[2], (uint64_t)w[1] << 32 | w[0]);
}
#elif defined(__arm__) || defined(__XTENSA__)
/* AAPCS, and Xtensa's windowed ABI: four words in registers, least
   significant first */
double __floatuntidf(uint32_t w0, uint32_t w1, uint32_t w2, uint32_t w3)
{
    return u128_to_double((uint64_t)w3 << 32 | w2, (uint64_t)w1 << 32 | w0);
}
#else
#error "cr_soft_floatuntidf.c: no stated convention for this target"
#endif
