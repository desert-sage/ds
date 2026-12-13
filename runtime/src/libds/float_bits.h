/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * float_bits.h — a double's class, read from its 64 bits ([RDSC.9.10]).
 *
 * No floating-point operation takes the value as an operand, so a signalling
 * NaN a host hands over raises no flag and traps nowhere before it is refused
 * ([NDET.1.4]). Each refusal of a host's NaN or infinity tests here.
 */
#ifndef LIBDS2_INTERNAL_FLOAT_BITS_H
#define LIBDS2_INTERNAL_FLOAT_BITS_H

#include <stdbool.h>
#include <stdint.h>
#include <string.h>

/* The bits, copied: a move, not an arithmetic or comparison instruction. */
static inline uint64_t ds_float_bits(double d)
{
    uint64_t bits;
    memcpy(&bits, &d, sizeof bits);
    return bits;
}

/* [RDSC.9.10]: a NaN of any payload, quiet or signalling: the exponent field
 * all ones and the fraction not zero. */
static inline bool rdsc_9_10_nan_bits(uint64_t bits)
{
    return ((bits >> 52) & 0x7FFu) == 0x7FFu
        && (bits & 0xFFFFFFFFFFFFFull) != 0u;
}

static inline bool rdsc_9_10_nan(double d)
{
    return rdsc_9_10_nan_bits(ds_float_bits(d));
}

/* A NaN or an infinity: the exponent field all ones. */
static inline bool ds_float_nonfinite(double d)
{
    return ((ds_float_bits(d) >> 52) & 0x7FFu) == 0x7FFu;
}

#endif /* LIBDS2_INTERNAL_FLOAT_BITS_H */
