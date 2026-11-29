/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * cr_u128_saw.cpp -- the SAW harness for cr_u128.hpp. DS-authored glue.
 *
 * Each function below applies ONE operation of the real class -- the header is
 * included, not restated -- to operands passed as 64-bit halves, and writes
 * the result's halves through pointers. That shape is what SAW verifies
 * cleanly: no struct crosses the LLVM function boundary, so there is no
 * aggregate return for clang to build out of `poison` (the SAW limitation
 * recorded in formal/FORMAL_METHODS_ARCHITECTURE.md §10.5), and the operand
 * and result are plain 64-bit words the spec can concatenate.
 *
 * The spec each is held to is in cr_u128.saw: Cryptol's own [128]
 * arithmetic, which is the reference the header's WHAT EACH OPERATION MUST BE
 * names. The reference is a primitive of the tool, so this is a check the
 * implementer writes whole (formal/FORMAL_METHODS_ARCHITECTURE.md §12.3).
 *
 * What a proof here covers: the class's source, as clang compiles it for the
 * host at -O1. It says nothing about how another compiler compiles it for
 * another target -- that is cr_u128_ops_test.cpp's job, run on each target.
 */
#include <stdint.h>

#include "cr_u128.hpp"

#define CR_RESULT(r) (*rlo = (r).lo, *rhi = (r).hi)

/* two 128-bit operands, a 128-bit result */
#define BIN(NAME, EXPR)                                                                   \
    extern "C" void NAME(uint64_t alo, uint64_t ahi, uint64_t blo, uint64_t bhi,          \
                         uint64_t *rlo, uint64_t *rhi)                                    \
    {                                                                                     \
        cr_u128 a(alo, ahi, 0), b(blo, bhi, 0);                                           \
        cr_u128 r = (EXPR);                                                               \
        CR_RESULT(r);                                                                     \
    }
BIN(cr_add, a + b)
BIN(cr_sub, a - b)
BIN(cr_mul, a * b)
BIN(cr_and, a & b)
BIN(cr_or, a | b)
BIN(cr_xor, a ^ b)

/* two 128-bit operands, a truth value */
#define CMP(NAME, EXPR)                                                                   \
    extern "C" int NAME(uint64_t alo, uint64_t ahi, uint64_t blo, uint64_t bhi)           \
    {                                                                                     \
        cr_u128 a(alo, ahi, 0), b(blo, bhi, 0);                                           \
        return (EXPR) ? 1 : 0;                                                            \
    }
CMP(cr_lt, a < b)
CMP(cr_gt, a > b)
CMP(cr_le, a <= b)
CMP(cr_ge, a >= b)
CMP(cr_eq, a == b)
CMP(cr_ne, a != b)

/* one 128-bit operand */
#define UN(NAME, EXPR)                                                                    \
    extern "C" void NAME(uint64_t alo, uint64_t ahi, uint64_t *rlo, uint64_t *rhi)        \
    {                                                                                     \
        cr_u128 a(alo, ahi, 0);                                                           \
        cr_u128 r = (EXPR);                                                               \
        CR_RESULT(r);                                                                     \
    }
UN(cr_neg, -a)
UN(cr_not, ~a)

extern "C" int cr_bool(uint64_t alo, uint64_t ahi)
{
    cr_u128 a(alo, ahi, 0);
    return a ? 1 : 0;
}

extern "C" uint64_t cr_to_u64(uint64_t alo, uint64_t ahi)
{
    cr_u128 a(alo, ahi, 0);
    return a;
}

/* shifts: the amount in two of the types the class overloads -- `int`, which
   every overload reduces to, and `unsigned long long`, the widest */
#define SH(NAME, T, OP)                                                                   \
    extern "C" void NAME(uint64_t alo, uint64_t ahi, T n, uint64_t *rlo, uint64_t *rhi)   \
    {                                                                                     \
        cr_u128 a(alo, ahi, 0);                                                           \
        cr_u128 r = a OP n;                                                               \
        CR_RESULT(r);                                                                     \
    }
SH(cr_shl_int, int, <<)
SH(cr_shr_int, int, >>)
SH(cr_shl_ull, unsigned long long, <<)
SH(cr_shr_ull, unsigned long long, >>)

/* construction from each integer type the class has a constructor for */
#define FROM(NAME, T)                                                                     \
    extern "C" void NAME(T v, uint64_t *rlo, uint64_t *rhi)                               \
    {                                                                                     \
        cr_u128 r = v;                                                                    \
        CR_RESULT(r);                                                                     \
    }
FROM(cr_from_int, int)
FROM(cr_from_long, long)
FROM(cr_from_llong, long long)
FROM(cr_from_unsigned, unsigned)
FROM(cr_from_ulong, unsigned long)
FROM(cr_from_ullong, unsigned long long)

/* the 64x64 -> 128 product every 128-bit multiply is built on */
extern "C" void cr_mul64(uint64_t a, uint64_t b, uint64_t *rlo, uint64_t *rhi)
{
    cr_u128 r = cr_u128_mul64(a, b);
    CR_RESULT(r);
}
