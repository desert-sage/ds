/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/* cr_probe_core — see cr_probe_core.h. */
#define _GNU_SOURCE /* exp10 in glibc's <math.h> */
#include "cr_probe_core.h"

#include <math.h>
#include <string.h>

/* ---- the function table -------------------------------------------------
 *
 * A build declares which CORE-MATH functions it compiled with -DCR_HAVE_<fn>.
 * The drivers compile each function separately first and pass the flag only
 * for the ones that built, so a toolchain that cannot compile a function (on
 * a 32-bit target, gcc has no 128-bit integer type) costs that row, not the
 * run, and the driver reports which rows it lost.
 *
 * CR_NO_LIBM_<fn> drops the libm column for a function the target's libc
 * does not provide. A dropped column prints as absent, never as a pass.
 */
#define CR1(fn, dom, lo, hi) { #fn, 1, cr_##fn, 0, LM1(fn), 0, dom, lo, hi }
#define CR2(fn, dom, lo, hi) { #fn, 2, 0, cr_##fn, 0, LM2(fn), dom, lo, hi }

#define DECL1(fn) double cr_##fn(double);
#define DECL2(fn) double cr_##fn(double, double);
DECL1(exp) DECL1(exp2) DECL1(exp10) DECL1(expm1)
DECL1(log) DECL1(log2) DECL1(log10) DECL1(log1p)
DECL1(sin) DECL1(cos) DECL1(tan) DECL1(asin) DECL1(acos) DECL1(atan)
DECL1(sinh) DECL1(cosh) DECL1(tanh) DECL1(asinh) DECL1(acosh) DECL1(atanh)
DECL1(cbrt)
DECL2(atan2) DECL2(hypot) DECL2(pow)

#define LM1(fn) fn
#define LM2(fn) fn
#ifdef CR_NO_LIBM_exp10
#define LM_exp10 0
#else
#define LM_exp10 exp10
#endif

const struct cr_func cr_funcs[] = {
#ifdef CR_HAVE_exp
    CR1(exp, CR_D_ALL, -746, 710),
#endif
#ifdef CR_HAVE_exp2
    CR1(exp2, CR_D_ALL, -1076, 1024),
#endif
#ifdef CR_HAVE_exp10
    { "exp10", 1, cr_exp10, 0, LM_exp10, 0, CR_D_ALL, -324, 309 },
#endif
#ifdef CR_HAVE_expm1
    CR1(expm1, CR_D_ALL, -40, 710),
#endif
#ifdef CR_HAVE_log
    CR1(log, CR_D_POS, 0, 16),
#endif
#ifdef CR_HAVE_log2
    CR1(log2, CR_D_POS, 0, 16),
#endif
#ifdef CR_HAVE_log10
    CR1(log10, CR_D_POS, 0, 16),
#endif
#ifdef CR_HAVE_log1p
    CR1(log1p, CR_D_GTM1, -1, 16),
#endif
#ifdef CR_HAVE_sin
    CR1(sin, CR_D_ALL, -16, 16),
#endif
#ifdef CR_HAVE_cos
    CR1(cos, CR_D_ALL, -16, 16),
#endif
#ifdef CR_HAVE_tan
    CR1(tan, CR_D_ALL, -16, 16),
#endif
#ifdef CR_HAVE_asin
    CR1(asin, CR_D_OPEN1, -1, 1),
#endif
#ifdef CR_HAVE_acos
    CR1(acos, CR_D_OPEN1, -1, 1),
#endif
#ifdef CR_HAVE_atan
    CR1(atan, CR_D_ALL, -16, 16),
#endif
#ifdef CR_HAVE_sinh
    CR1(sinh, CR_D_ALL, -711, 711),
#endif
#ifdef CR_HAVE_cosh
    CR1(cosh, CR_D_ALL, -711, 711),
#endif
#ifdef CR_HAVE_tanh
    CR1(tanh, CR_D_ALL, -20, 20),
#endif
#ifdef CR_HAVE_asinh
    CR1(asinh, CR_D_ALL, -16, 16),
#endif
#ifdef CR_HAVE_acosh
    CR1(acosh, CR_D_GE1, 1, 16),
#endif
#ifdef CR_HAVE_atanh
    CR1(atanh, CR_D_OPEN1, -1, 1),
#endif
#ifdef CR_HAVE_cbrt
    CR1(cbrt, CR_D_ALL, -16, 16),
#endif
#ifdef CR_HAVE_atan2
    CR2(atan2, CR_D_ALL, -16, 16),
#endif
#ifdef CR_HAVE_hypot
    CR2(hypot, CR_D_ALL, -16, 16),
#endif
#ifdef CR_HAVE_pow
    CR2(pow, CR_D_POW, 0, 0),
#endif
    { 0, 0, 0, 0, 0, 0, CR_D_ALL, 0, 0 }
};
const int cr_nfuncs = (int)(sizeof cr_funcs / sizeof *cr_funcs) - 1;

/* ---- bits ---------------------------------------------------------------- */
uint64_t cr_bits(double d)
{
    uint64_t u;
    memcpy(&u, &d, sizeof u);
    return u;
}

double cr_from_bits(uint64_t u)
{
    double d;
    memcpy(&d, &u, sizeof d);
    return d;
}

int cr_is_nan(double d) { return (cr_bits(d) << 1) > (0x7ffull << 53); }

/* the quiet bit is the top of the significand (IEEE 754-2019 §6.2.1) */
int cr_is_snan(double d) { return cr_is_nan(d) && !(cr_bits(d) & (1ull << 51)); }

static int is_finite(double d) { return (cr_bits(d) << 1) < (0x7ffull << 53); }
static double abs_bits(double d) { return cr_from_bits(cr_bits(d) & ~(1ull << 63)); }

int cr_same(double x, double y)
{
    if (cr_is_nan(x) || cr_is_nan(y)) return cr_is_nan(x) && cr_is_nan(y);
    return cr_bits(x) == cr_bits(y);
}

double cr_canonical(double d) { return cr_is_nan(d) ? cr_from_bits(0x7ff8000000000000ull) : d; }

/* one ulp away from zero, on a fixed 1/1024 of inputs chosen by their bits,
   so every target perturbs the same inputs */
double cr_perturbed(double a, double b, double r)
{
    uint64_t k = cr_bits(a) * 0x9e3779b97f4a7c15u ^ cr_bits(b);
    if (((k >> 40) & 1023u) != 0 || !is_finite(r)) return r;
    uint64_t u = cr_bits(r);
    /* away from zero is +1 on the magnitude; the largest finite goes to Inf,
       which is still one ulp and still a mismatch */
    return cr_from_bits(u + 1);
}

/* ---- the random population ------------------------------------------------ */
void cr_rng_init(struct cr_rng *r) { r->s = 0x9e3779b97f4a7c15u; }

static uint64_t next(struct cr_rng *r)
{
    r->s ^= r->s << 13;
    r->s ^= r->s >> 7;
    r->s ^= r->s << 17;
    return r->s;
}

static double uniform(struct cr_rng *r, double lo, double hi)
{
    double u = (double)(next(r) >> 11) * 0x1p-53;
    return lo + (hi - lo) * u;
}

/* 2^e for the small e the draws use: exact, with no libm */
static double pow2(int e) { return cr_from_bits((uint64_t)(1023 + e) << 52); }

static double draw_bits(struct cr_rng *r, enum cr_dom dom)
{
    for (;;) {
        double d = cr_from_bits(next(r));
        if (!is_finite(d)) continue;
        switch (dom) {
        case CR_D_ALL: return d;
        case CR_D_POS: d = abs_bits(d); if (d > 0) return d; break;
        case CR_D_GE1: d = abs_bits(d); if (d >= 1) return d; break;
        case CR_D_OPEN1: if (abs_bits(d) < 1) return d; break;
        case CR_D_GTM1: if (d > -1) return d; break;
        case CR_D_POW: return d;
        }
    }
}

/* ONE DRAW PER STATEMENT: C leaves argument evaluation order unspecified, and
   two draws in one call were once offered in different orders on two targets. */
void cr_draw(const struct cr_func *f, struct cr_rng *r, long i, double *a, double *b)
{
    *b = 0.0;
    if (f->dom == CR_D_POW) {
        double m = uniform(r, 1.0, 2.0);
        int e = (int)(next(r) % 32) - 16;
        *a = m * pow2(e);
        switch (i % 3) {
        case 0: *b = uniform(r, -32.0, 32.0); break;
        case 1: *b = (double)((int)(next(r) % 129) - 64); break;
        default: *a = -*a; *b = (double)((int)(next(r) % 129) - 64); break;
        }
        return;
    }
    if (i % 2 == 0) {
        *a = draw_bits(r, f->dom);
        if (f->arity == 2) *b = draw_bits(r, f->dom);
    } else {
        *a = uniform(r, f->lo, f->hi);
        if (f->arity == 2) *b = uniform(r, f->lo, f->hi);
    }
}

/* ---- the libc fma triples ------------------------------------------------ */
void cr_fma_draw(struct cr_rng *r, long i, double *a, double *b, double *c)
{
    double ma = uniform(r, 1.0, 2.0);
    int ea = (int)(next(r) % 121) - 60;
    double mb = uniform(r, 1.0, 2.0);
    int eb = (int)(next(r) % 121) - 60;
    *a = ma * pow2(ea);
    *b = mb * pow2(eb);
    if (next(r) & 1) *a = -*a;
    if (i % 2 == 0) {
        *c = -(*a * *b); /* fma returns the product's exact rounding error */
    } else {
        double mc = uniform(r, 1.0, 2.0);
        int ec = (int)(next(r) % 241) - 120;
        *c = mc * pow2(ec);
        if (next(r) & 1) *c = -*c;
    }
}

/* ---- the basic operations ------------------------------------------------- */
void cr_arith_draw(struct cr_rng *r, long i, double *a, double *b)
{
    double ma = uniform(r, 1.0, 2.0);
    int ea = (int)(next(r) % 121) - 60;
    *a = ma * pow2(ea);
    if (next(r) & 1) *a = -*a;
    if (i % 2 == 0) {
        /* -a, moved by a few ulps: the cancellations two-sum lives on */
        uint64_t u = cr_bits(-*a) + (next(r) % 9) - 4;
        *b = cr_from_bits(u);
    } else if (i % 4 == 3) {
        /* an effective subtraction whose result leaves a's binade: a is a
           power of two plus a few low bits, b of the other sign and 1 to 62
           binades smaller. libgcc's Thumb-2 __aeabi_dadd rounds about half of
           the exponent-difference-33 cases one ulp low (cr_dadd_check.c), and
           uniform draws almost never reach the shape */
        int d = 1 + (int)(next(r) % 62);
        uint64_t low = next(r) & ((1ull << (next(r) % 20)) - 1);
        *a = cr_from_bits(cr_bits(pow2(ea)) | low);
        if (next(r) & 1) *a = -*a;
        *b = -uniform(r, 1.0, 2.0) * pow2(ea - d);
        if (*a < 0) *b = -*b;
    } else {
        double mb = uniform(r, 1.0, 2.0);
        int eb = (int)(next(r) % 121) - 60;
        *b = mb * pow2(eb);
        if (next(r) & 1) *b = -*b;
    }
}

/* ---- 128-bit unsigned to double ------------------------------------------- */
/* a 128-bit unsigned type, so the conversion below takes the path sin's does:
   both of CORE-MATH's spellings (sin/sin.c at the pin) lower to the same i128
   conversion. Not sin's own test, "clang 14 or later", which esp-clang for
   Xtensa passes while rejecting _BitInt -- and it also defines
   __BITINT_MAXWIDTH__ >= 128 there, so that cannot be asked either. Where
   neither type exists, sin does not compile and there is nothing to test */
#if defined(__SIZEOF_INT128__)
typedef unsigned __int128 cr_u128;
#define CR_HAVE_U128 1
#elif defined(__BITINT_MAXWIDTH__) && __BITINT_MAXWIDTH__ >= 128 && !defined(__XTENSA__)
typedef unsigned _BitInt(128) cr_u128;
#define CR_HAVE_U128 1
#endif

int cr_u128_selftest(uint64_t *got_bits, uint64_t *want_bits)
{
#ifdef CR_HAVE_U128
    /* (high word, low word, the correctly rounded double) */
    static const struct { uint64_t hi, lo; double want; } c[] = {
        { 0, 0, 0.0 },
        { 0, 1, 1.0 },
        { 0, 0x001fffffffffffffull, 0x1.fffffffffffffp52 },   /* 2^53 - 1: exact */
        { 0, 0x0010000000003039ull, 0x1.0000000003039p52 },   /* exact */
        { 0, 0x0020000000000001ull, 0x1p53 },                 /* tie, to even: down */
        { 0, 0x0020000000000003ull, 0x1.0000000000002p53 },   /* tie, to even: up */
        { 1, 0x0000000000000800ull, 0x1p64 },                 /* 2^64 + half ulp: down */
        { 1, 0x0000000000000801ull, 0x1.0000000000001p64 },   /* above half: up */
        { 0x8000000000000c00ull, 0, 0x1.0000000000002p127 },  /* 2^127 + 3*2^74: tie up */
        { 0xffffffffffffffffull, 0xffffffffffffffffull, 0x1p128 }, /* 2^128 - 1 */
        { 0x0000000000123456ull, 0x789abcdef0123456ull, 0x1.23456789abcdfp84 },
    };
    for (unsigned k = 0; k < sizeof c / sizeof *c; k++) {
        volatile cr_u128 v = (cr_u128)c[k].hi << 64 | c[k].lo;
        double got = v; /* the conversion under test */
        if (cr_bits(got) != cr_bits(c[k].want)) {
            *got_bits = cr_bits(got);
            *want_bits = cr_bits(c[k].want);
            return (int)k + 1;
        }
    }
    return 0;
#else
    (void)got_bits;
    (void)want_bits;
    return -1;
#endif
}

const char *const cr_arith_names[CR_ARITH_OPS] = { "add", "sub", "mul", "div", "cmp", "d2l",
                                                   "l2d" };

void cr_arith_hash(uint64_t h[CR_ARITH_OPS], double a, double b)
{
    /* volatile: each operation is the runtime's, never folded or fused */
    volatile double va = a, vb = b;
    cr_fnv(&h[0], va + vb);
    cr_fnv(&h[1], va - vb);
    cr_fnv(&h[2], va * vb);
    cr_fnv(&h[3], va / vb);
    int c = (va < vb) | (va <= vb) << 1 | (va == vb) << 2 | (va > vb) << 3;
    cr_fnv(&h[4], (double)c);
    /* a scaled into int64 range, so the truncation is defined */
    volatile double s = va * 0x1p+2;
    volatile int64_t n = (int64_t)s;
    cr_fnv(&h[5], cr_from_bits((uint64_t)n));
    /* an int64 of up to 64 significant bits, which rounds on conversion */
    volatile int64_t m = (int64_t)(cr_bits(va) ^ cr_bits(vb));
    cr_fnv(&h[6], (double)m);
}

/* ---- the libm functions CORE-MATH calls ----------------------------------- */
/* C23's, which glibc declares under _GNU_SOURCE and picolibc 1.8.10 lacks
   altogether; declared here so every target compiles, and supplied by
   cr_soft_roundeven.c where the libc has none */
double roundeven(double);

const char *const cr_libm_names[CR_LIBM_OPS] = { "sqrt", "round", "roundeven", "floor",
                                                 "ceil", "trunc", "fmin", "fmax" };

void cr_libm_draw(struct cr_rng *r, long i, double *a, double *b)
{
    switch (i % 4) {
    case 0: /* tiny: where a rounding function must return a signed zero */
        *a = uniform(r, 1.0, 2.0) * pow2(-(int)(next(r) % 60) - 1);
        break;
    case 1: /* exact halves and their neighbours */
        *a = (double)((int)(next(r) % 2001) - 1000) + 0.5;
        *a = cr_from_bits(cr_bits(*a) + (next(r) % 3) - 1);
        break;
    case 2: /* around 2^52, where the fraction runs out */
        *a = uniform(r, 1.0, 2.0) * pow2(51 + (int)(next(r) % 3));
        break;
    default: /* anything finite */
        do *a = cr_from_bits(next(r)); while (!is_finite(*a));
        break;
    }
    if (next(r) & 1) *a = -*a;
    *b = uniform(r, -4.0, 4.0);
}

void cr_libm_hash(uint64_t h[CR_LIBM_OPS], double a, double b)
{
    volatile double va = a, vb = b;
    cr_fnv(&h[0], sqrt(abs_bits(va)));
    cr_fnv(&h[1], round(va));
    cr_fnv(&h[2], roundeven(va));
    cr_fnv(&h[3], floor(va));
    cr_fnv(&h[4], ceil(va));
    cr_fnv(&h[5], trunc(va));
    cr_fnv(&h[6], fmin(va, vb));
    cr_fnv(&h[7], fmax(va, vb));
}

/* ---- hashing ------------------------------------------------------------- */
void cr_fnv(uint64_t *h, double d)
{
    uint64_t u = cr_bits(d);
    for (int i = 0; i < 8; i++) {
        *h ^= (u >> (8 * i)) & 0xffu;
        *h *= 0x100000001b3u;
    }
}

static void hashes_init(struct cr_hashes *h)
{
    h->in = h->cr = h->cr_canon = h->libm = CR_FNV_INIT;
}

static void hashes_add(struct cr_hashes *h, const struct cr_func *f, double a, double b,
                       double cr, double libm)
{
    cr_fnv(&h->in, a);
    if (f->arity == 2) cr_fnv(&h->in, b);
    cr_fnv(&h->cr, cr);
    cr_fnv(&h->cr_canon, cr_canonical(cr));
    cr_fnv(&h->libm, libm);
}

void cr_section_init(struct cr_section *s)
{
    s->n = 0;
    hashes_init(&s->all);
    hashes_init(&s->blk);
}

int cr_section_add(struct cr_section *s, const struct cr_func *f, double a, double b,
                   double cr, double libm, struct cr_hashes *closed)
{
    hashes_add(&s->all, f, a, b, cr, libm);
    hashes_add(&s->blk, f, a, b, cr, libm);
    s->n++;
    if (s->n % CR_BLOCK != 0) return 0;
    *closed = s->blk;
    hashes_init(&s->blk);
    return 1;
}

int cr_section_flush(struct cr_section *s, struct cr_hashes *closed)
{
    if (s->n % CR_BLOCK == 0) return 0;
    *closed = s->blk;
    hashes_init(&s->blk);
    return 1;
}

/* ---- the special-value inputs -------------------------------------------- */
const uint64_t cr_special1[] = {
    0x0000000000000000ull, 0x8000000000000000ull, /* +0 -0 */
    0x0000000000000001ull, 0x8000000000000001ull, /* +-min subnormal */
    0x0010000000000000ull,                        /* min normal */
    0x3fe0000000000000ull,                        /* 0.5 */
    0x3fefffffffffffffull, 0x3ff0000000000000ull, 0x3ff0000000000001ull, /* 1-, 1, 1+ */
    0xbfefffffffffffffull, 0xbff0000000000000ull, 0xbff0000000000001ull, /* -1+, -1, -1- */
    0x4000000000000000ull, 0xc000000000000000ull, /* +-2 */
    0x7fefffffffffffffull, 0xffefffffffffffffull, /* +-max */
    0x7ff0000000000000ull, 0xfff0000000000000ull, /* +-inf */
    0x7ff8000000000000ull, 0xfff8000000000000ull, /* +-qNaN */
    0x7ff8000000000001ull,                        /* qNaN with a payload */
    0x7ff4000000000000ull,                        /* sNaN */
};
const int cr_nspecial1 = (int)(sizeof cr_special1 / sizeof *cr_special1);

const uint64_t cr_special2[] = {
    0x0000000000000000ull, 0x8000000000000000ull, /* +0 -0 */
    0x0000000000000001ull,                        /* min subnormal */
    0x3fe0000000000000ull, 0xbfe0000000000000ull, /* +-0.5 */
    0x3ff0000000000000ull, 0xbff0000000000000ull, /* +-1 */
    0x4000000000000000ull, 0xc000000000000000ull, /* +-2: even */
    0x4008000000000000ull, 0xc008000000000000ull, /* +-3: odd */
    0x7fefffffffffffffull, 0xffefffffffffffffull, /* +-max */
    0x7ff0000000000000ull, 0xfff0000000000000ull, /* +-inf */
    0x7ff8000000000000ull, 0xfff8000000000000ull, /* +-qNaN */
    0x7ff4000000000000ull,                        /* sNaN */
};
const int cr_nspecial2 = (int)(sizeof cr_special2 / sizeof *cr_special2);
