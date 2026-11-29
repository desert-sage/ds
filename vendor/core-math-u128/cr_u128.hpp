/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * cr_u128.hpp -- a portable unsigned 128-bit integer for CORE-MATH, where the
 * compiler has none.
 *
 * DS-authored; not part of CORE-MATH. No Xtensa compiler has a 128-bit
 * integer type: esp-gcc has no __int128, and esp-clang rejects
 * unsigned _BitInt(128) (while defining __BITINT_MAXWIDTH__ >= 128). Eight
 * CORE-MATH binary64 functions compute in 128 bits -- log, log10, sin, cos,
 * tan, atan2, hypot, pow -- so on Xtensa they have no build. This class is
 * the replacement type for the seven of them libds compiles, all but hypot:
 * the copied CORE-MATH files are compiled as C++ with
 * `u128` naming it (cr_u128_prelude.h), and every one of their 128-bit
 * expressions is then an operator below. The expressions themselves are
 * upstream's, unchanged.
 *
 * WHAT EACH OPERATION MUST BE. The value of a cr_u128 is
 * v = hi * 2^64 + lo, an integer in [0, 2^128), and every operation is the
 * C operation on `unsigned __int128` / `unsigned _BitInt(128)`, which is to
 * say arithmetic mod 2^128:
 *
 *   from an integer x      x mod 2^128 (a negative x sign-extends)
 *   to an integer T        v mod 2^N for an N-bit unsigned T; the same bits
 *                          for a signed T (the two's-complement reading)
 *   + - * unary-           mod 2^128
 *   & | ^ ~                bitwise
 *   << n, >> n             v * 2^n mod 2^128, floor(v / 2^n); 0 <= n < 128,
 *                          the only amounts C defines
 *   < > <= >= == !=        on the integers
 *   bool (contexts)        v != 0
 *
 * cr_u128_inventory.py lists, from clang's syntax tree, every 128-bit
 * operation the seven functions perform; each has an operator here.
 * Division, remainder and floating-point conversion do not occur and are not
 * provided, so an occurrence is a compile error, never a silent fallback.
 *
 * WHY THE CONVERSIONS ARE SHAPED AS THEY ARE. The only implicit conversion
 * out is to uint64_t (truncating, as C does), because a single conversion
 * function keeps C++'s overload resolution unambiguous for mixed expressions
 * such as `u64 += u128` -- and gives C's result for them, since truncation
 * mod 2^64 commutes with + and *. Conversion to bool is explicit, so
 * `if (v)` and `!v` test all 128 bits rather than the low 64. The one
 * 128-bit-to-double conversion in the seven functions (sin.c's reduce_fast,
 * `t.f = (u << 15) >> 75`) therefore goes through uint64_t: its value is
 * below 2^53 by construction, so the result is exact and equal to C's. That
 * is a claim about that site, not about the class: a new 128-bit-to-double
 * conversion elsewhere would compile and truncate, so an upstream update
 * reruns cr_u128_inventory.py, whose `IntegralToFloating u128 -> f64` count
 * must stay 1, and the bit-identity comparison against the upstream build
 * covers this site's result on every input.
 *
 * CHECKING. Built with CR_U128_CHECK where the compiler also has a native
 * 128-bit type (any 64-bit host), every arithmetic operation and shift
 * recomputes its result natively and aborts on disagreement, and every shift
 * amount is range-checked. That runs the whole
 * probe corpus with each executed operation compared, which is the
 * empirical half of the plan; the formal half is a proof of each operation
 * against the definitions above.
 */
#ifndef CR_U128_HPP
#define CR_U128_HPP

#include <stdint.h>

#if defined(CR_U128_CHECK)
#if !defined(__SIZEOF_INT128__)
#error "CR_U128_CHECK needs a native 128-bit type to compare against"
#endif
#include <stdio.h>
#include <stdlib.h>
#endif

struct cr_u128 {
    uint64_t lo, hi;

    /* uninitialised, as a C local of integer type is */
    cr_u128() = default;
    constexpr cr_u128(uint64_t l, uint64_t h, int) : lo(l), hi(h) {}

    /* from an integer: its value mod 2^128, a negative one sign-extending */
    constexpr cr_u128(bool v) : lo(v), hi(0) {}
    constexpr cr_u128(int v) : lo((uint64_t)(int64_t)v), hi(v < 0 ? ~(uint64_t)0 : 0) {}
    constexpr cr_u128(long v) : lo((uint64_t)(int64_t)v), hi(v < 0 ? ~(uint64_t)0 : 0) {}
    constexpr cr_u128(long long v) : lo((uint64_t)v), hi(v < 0 ? ~(uint64_t)0 : 0) {}
    constexpr cr_u128(unsigned v) : lo(v), hi(0) {}
    constexpr cr_u128(unsigned long v) : lo(v), hi(0) {}
    constexpr cr_u128(unsigned long long v) : lo(v), hi(0) {}

    /* to an integer: truncating; see the header on why only uint64_t */
    constexpr operator uint64_t() const { return lo; }
    explicit constexpr operator bool() const { return (lo | hi) != 0; }

#if defined(CR_U128_CHECK)
    unsigned __int128 native() const { return (unsigned __int128)hi << 64 | lo; }
#endif
};

#if defined(CR_U128_CHECK)
static inline cr_u128 cr_u128_checked(cr_u128 got, unsigned __int128 want, const char *op)
{
    if (got.native() != want) {
        printf("cr_u128: %s disagrees with the native 128-bit result\n", op);
        abort();
    }
    return got;
}
static inline void cr_u128_shift_ok(long long n, const char *op)
{
    if (n < 0 || n >= 128) {
        printf("cr_u128: %s by %lld, outside [0, 128)\n", op, n);
        abort();
    }
}
#define CR_U128_CHECKED(expr, native_expr, op)                                        \
    (__builtin_is_constant_evaluated() ? (expr) : cr_u128_checked((expr), (native_expr), op))
#else
#define CR_U128_CHECKED(expr, native_expr, op) (expr)
#endif

/* ---- the operations, on the value hi * 2^64 + lo ------------------------ */

/* the full 128-bit product of two 64-bit values, from 32-bit halves: no
   128-bit type is available to form it */
static constexpr cr_u128 cr_u128_mul64(uint64_t a, uint64_t b)
{
    uint64_t a0 = (uint32_t)a, a1 = a >> 32, b0 = (uint32_t)b, b1 = b >> 32;
    uint64_t p00 = a0 * b0, p01 = a0 * b1, p10 = a1 * b0, p11 = a1 * b1;
    uint64_t mid = (p00 >> 32) + (uint32_t)p01 + (uint32_t)p10;
    return cr_u128((mid << 32) | (uint32_t)p00, p11 + (p01 >> 32) + (p10 >> 32) + (mid >> 32), 0);
}

static constexpr cr_u128 cr_u128_add(cr_u128 a, cr_u128 b)
{
    uint64_t lo = a.lo + b.lo;
    return cr_u128(lo, a.hi + b.hi + (lo < a.lo), 0);
}

static constexpr cr_u128 cr_u128_sub(cr_u128 a, cr_u128 b)
{
    return cr_u128(a.lo - b.lo, a.hi - b.hi - (a.lo < b.lo), 0);
}

static constexpr cr_u128 cr_u128_mul(cr_u128 a, cr_u128 b)
{
    cr_u128 p = cr_u128_mul64(a.lo, b.lo);
    return cr_u128(p.lo, p.hi + a.lo * b.hi + a.hi * b.lo, 0);
}

static constexpr cr_u128 cr_u128_shl(cr_u128 a, int n)
{
    if (n == 0) return a;
    if (n >= 64) return cr_u128(0, a.lo << (n - 64), 0);
    return cr_u128(a.lo << n, (a.hi << n) | (a.lo >> (64 - n)), 0);
}

static constexpr cr_u128 cr_u128_shr(cr_u128 a, int n)
{
    if (n == 0) return a;
    if (n >= 64) return cr_u128(a.hi >> (n - 64), 0, 0);
    return cr_u128((a.lo >> n) | (a.hi << (64 - n)), a.hi >> n, 0);
}

static constexpr bool cr_u128_lt(cr_u128 a, cr_u128 b)
{
    return a.hi < b.hi || (a.hi == b.hi && a.lo < b.lo);
}

/* ---- operators ------------------------------------------------------------ */

#define CR_N(x) ((x).native())

constexpr cr_u128 operator+(cr_u128 a, cr_u128 b)
{ return CR_U128_CHECKED(cr_u128_add(a, b), CR_N(a) + CR_N(b), "+"); }
constexpr cr_u128 operator-(cr_u128 a, cr_u128 b)
{ return CR_U128_CHECKED(cr_u128_sub(a, b), CR_N(a) - CR_N(b), "-"); }
constexpr cr_u128 operator*(cr_u128 a, cr_u128 b)
{ return CR_U128_CHECKED(cr_u128_mul(a, b), CR_N(a) * CR_N(b), "*"); }
constexpr cr_u128 operator&(cr_u128 a, cr_u128 b)
{ return cr_u128(a.lo & b.lo, a.hi & b.hi, 0); }
constexpr cr_u128 operator|(cr_u128 a, cr_u128 b)
{ return cr_u128(a.lo | b.lo, a.hi | b.hi, 0); }
constexpr cr_u128 operator^(cr_u128 a, cr_u128 b)
{ return cr_u128(a.lo ^ b.lo, a.hi ^ b.hi, 0); }
constexpr cr_u128 operator~(cr_u128 a) { return cr_u128(~a.lo, ~a.hi, 0); }
constexpr cr_u128 operator-(cr_u128 a)
{ return CR_U128_CHECKED(cr_u128_sub(cr_u128(0u), a), -CR_N(a), "unary -"); }

constexpr bool operator<(cr_u128 a, cr_u128 b) { return cr_u128_lt(a, b); }
constexpr bool operator>(cr_u128 a, cr_u128 b) { return cr_u128_lt(b, a); }
constexpr bool operator<=(cr_u128 a, cr_u128 b) { return !cr_u128_lt(b, a); }
constexpr bool operator>=(cr_u128 a, cr_u128 b) { return !cr_u128_lt(a, b); }
constexpr bool operator==(cr_u128 a, cr_u128 b) { return a.lo == b.lo && a.hi == b.hi; }
constexpr bool operator!=(cr_u128 a, cr_u128 b) { return !(a == b); }

/* shifts, by any integer type of amount; C defines 0 <= n < 128 only */
#if defined(CR_U128_CHECK)
#define CR_SHIFT_OK(n, op) (__builtin_is_constant_evaluated() ? (void)0 : cr_u128_shift_ok((long long)(n), op))
#else
#define CR_SHIFT_OK(n, op) ((void)0)
#endif
#define CR_U128_SHIFTS(T)                                                              \
    constexpr cr_u128 operator<<(cr_u128 a, T n)                                       \
    { CR_SHIFT_OK(n, "<<"); return CR_U128_CHECKED(cr_u128_shl(a, (int)n), CR_N(a) << n, "<<"); } \
    constexpr cr_u128 operator>>(cr_u128 a, T n)                                       \
    { CR_SHIFT_OK(n, ">>"); return CR_U128_CHECKED(cr_u128_shr(a, (int)n), CR_N(a) >> n, ">>"); } \
    constexpr cr_u128 &operator<<=(cr_u128 &a, T n) { return a = a << n; }             \
    constexpr cr_u128 &operator>>=(cr_u128 &a, T n) { return a = a >> n; }
CR_U128_SHIFTS(int)
CR_U128_SHIFTS(unsigned)
CR_U128_SHIFTS(long)
CR_U128_SHIFTS(unsigned long)
CR_U128_SHIFTS(long long)
CR_U128_SHIFTS(unsigned long long)

/* mixed with an ordinary integer: C converts the integer to 128 bits first.
   Exact-match overloads, so C++ never reaches for a built-in operator through
   the uint64_t conversion instead */
#define CR_U128_MIXED(T)                                                               \
    constexpr cr_u128 operator+(cr_u128 a, T b) { return a + cr_u128(b); }            \
    constexpr cr_u128 operator+(T a, cr_u128 b) { return cr_u128(a) + b; }            \
    constexpr cr_u128 operator-(cr_u128 a, T b) { return a - cr_u128(b); }            \
    constexpr cr_u128 operator-(T a, cr_u128 b) { return cr_u128(a) - b; }            \
    constexpr cr_u128 operator*(cr_u128 a, T b) { return a * cr_u128(b); }            \
    constexpr cr_u128 operator*(T a, cr_u128 b) { return cr_u128(a) * b; }            \
    constexpr cr_u128 operator&(cr_u128 a, T b) { return a & cr_u128(b); }            \
    constexpr cr_u128 operator&(T a, cr_u128 b) { return cr_u128(a) & b; }            \
    constexpr cr_u128 operator|(cr_u128 a, T b) { return a | cr_u128(b); }            \
    constexpr cr_u128 operator|(T a, cr_u128 b) { return cr_u128(a) | b; }            \
    constexpr cr_u128 operator^(cr_u128 a, T b) { return a ^ cr_u128(b); }            \
    constexpr cr_u128 operator^(T a, cr_u128 b) { return cr_u128(a) ^ b; }            \
    constexpr bool operator<(cr_u128 a, T b) { return a < cr_u128(b); }               \
    constexpr bool operator<(T a, cr_u128 b) { return cr_u128(a) < b; }               \
    constexpr bool operator>(cr_u128 a, T b) { return a > cr_u128(b); }               \
    constexpr bool operator>(T a, cr_u128 b) { return cr_u128(a) > b; }               \
    constexpr bool operator<=(cr_u128 a, T b) { return a <= cr_u128(b); }             \
    constexpr bool operator<=(T a, cr_u128 b) { return cr_u128(a) <= b; }             \
    constexpr bool operator>=(cr_u128 a, T b) { return a >= cr_u128(b); }             \
    constexpr bool operator>=(T a, cr_u128 b) { return cr_u128(a) >= b; }             \
    constexpr bool operator==(cr_u128 a, T b) { return a == cr_u128(b); }             \
    constexpr bool operator==(T a, cr_u128 b) { return cr_u128(a) == b; }             \
    constexpr bool operator!=(cr_u128 a, T b) { return a != cr_u128(b); }             \
    constexpr bool operator!=(T a, cr_u128 b) { return cr_u128(a) != b; }
CR_U128_MIXED(int)
CR_U128_MIXED(unsigned)
CR_U128_MIXED(long)
CR_U128_MIXED(unsigned long)
CR_U128_MIXED(long long)
CR_U128_MIXED(unsigned long long)

/* compound assignment and increment, as C's: the arithmetic above, stored */
constexpr cr_u128 &operator+=(cr_u128 &a, cr_u128 b) { return a = a + b; }
constexpr cr_u128 &operator-=(cr_u128 &a, cr_u128 b) { return a = a - b; }
constexpr cr_u128 &operator*=(cr_u128 &a, cr_u128 b) { return a = a * b; }
constexpr cr_u128 &operator&=(cr_u128 &a, cr_u128 b) { return a = a & b; }
constexpr cr_u128 &operator|=(cr_u128 &a, cr_u128 b) { return a = a | b; }
constexpr cr_u128 &operator^=(cr_u128 &a, cr_u128 b) { return a = a ^ b; }
constexpr cr_u128 &operator++(cr_u128 &a) { return a = a + cr_u128(1u); }
constexpr cr_u128 &operator--(cr_u128 &a) { return a = a - cr_u128(1u); }
constexpr cr_u128 operator++(cr_u128 &a, int) { cr_u128 t = a; ++a; return t; }
constexpr cr_u128 operator--(cr_u128 &a, int) { cr_u128 t = a; --a; return t; }

#undef CR_N
#endif
