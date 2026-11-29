/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * cr_probe_core — the part of the CORE-MATH probe every target runs.
 *
 * The functions under test, their input populations, and the hashes. Nothing
 * here needs an operating system: no stdio, no malloc, no files, and no libm
 * beyond what the function table points at. So one core serves the host front
 * end (cr_probe.c, with MPFR as the reference), the Linux front end without
 * MPFR, and the bare-metal front end (cr_probe_mcu.c) the emulated
 * microcontrollers run.
 *
 * WHY A TARGET WITHOUT MPFR CAN STILL BE JUDGED. The x86_64 and aarch64 runs
 * compare every result with MPFR. A target that produces the same results over
 * the same inputs is therefore correctly rounded on those inputs too, and "the
 * same results" is what the hashes compare. So every front end hashes each
 * section the same way, and a target is compared hash by hash with a host run
 * of the same core.
 *
 * THE INPUTS MUST BE BIT-IDENTICAL ON EVERY TARGET, and that is why this file
 * does its own ldexp, fabs and isfinite from the bits. The draws use only
 * operations IEEE 754 defines exactly: an integer converted to double, a
 * multiply by a power of two, and one `lo + (hi - lo) * u`. Soft-float targets
 * compute those identically as long as nothing contracts them, so every front
 * end is built with -ffp-contract=off. The `inputs` hash checks this rather
 * than assuming it.
 *
 * BLOCKS. Each section also hashes every CR_BLOCK consecutive inputs on its
 * own, so a target that can hold only part of a hard-case file (the Xtensa
 * emulators embed it in flash) is compared on exactly the blocks it ran.
 */
#ifndef CR_PROBE_CORE_H
#define CR_PROBE_CORE_H

#include <stdint.h>

#define CR_BLOCK 65536

typedef double (*cr_fn1)(double);
typedef double (*cr_fn2)(double, double);

enum cr_dom { CR_D_ALL, CR_D_POS, CR_D_GE1, CR_D_OPEN1, CR_D_GTM1, CR_D_POW };

struct cr_func {
    const char *name;
    int arity;
    cr_fn1 cr1;     /* CORE-MATH */
    cr_fn2 cr2;
    cr_fn1 lm1;     /* the platform libm: the substitute */
    cr_fn2 lm2;
    enum cr_dom dom;
    double lo, hi;  /* the uniform half of the random population */
};

/* the functions this build compiled; see cr_probe_core.c on CR_HAVE_<fn> */
extern const struct cr_func cr_funcs[];
extern const int cr_nfuncs;

/* ---- bits ---- */
uint64_t cr_bits(double d);
double cr_from_bits(uint64_t u);
int cr_is_nan(double d);
int cr_is_snan(double d);
int cr_same(double x, double y);            /* NaN == NaN, else bit equality */
double cr_canonical(double d);              /* every NaN as 0x7ff8000000000000 */
double cr_perturbed(double a, double b, double r);  /* the 1-ulp negative fixture */

static inline double cr_call(const struct cr_func *f, double a, double b)
{
    return f->arity == 1 ? f->cr1(a) : f->cr2(a, b);
}

static inline double cr_call_libm(const struct cr_func *f, double a, double b)
{
    return f->arity == 1 ? f->lm1(a) : f->lm2(a, b);
}

/* ---- the random population ---- */
struct cr_rng { uint64_t s; };
void cr_rng_init(struct cr_rng *r);
void cr_draw(const struct cr_func *f, struct cr_rng *r, long i, double *a, double *b);

/* ---- hashing ---- */
#define CR_FNV_INIT 0xcbf29ce484222325u
void cr_fnv(uint64_t *h, double d);

struct cr_hashes {
    uint64_t in, cr, cr_canon, libm;
};

struct cr_section {
    long n;                      /* inputs offered, sNaN included */
    struct cr_hashes all;        /* the whole section */
    struct cr_hashes blk;        /* the current block */
};

void cr_section_init(struct cr_section *s);
/* hash one input and its results; returns 1 when it closed a block, and
   `closed` then holds that block's hashes */
int cr_section_add(struct cr_section *s, const struct cr_func *f, double a, double b,
                   double cr, double libm, struct cr_hashes *closed);
/* the trailing partial block, if any: returns 1 and fills `closed` */
int cr_section_flush(struct cr_section *s, struct cr_hashes *closed);

/* ---- the C library's fma ----
 * CORE-MATH calls __builtin_fma, which on a target without an FMA instruction
 * is a call to the C library's `fma` -- so a correctly-rounded CORE-MATH on
 * such a target is only as good as that fma. Every front end hashes the libc
 * fma over the same triples: half random, half a product and its own negated
 * rounding (`fma(a, b, -(a*b))`, the exact error of the product, which a
 * naive `x*y + z` gets as 0). The host's glibc fma is correctly rounded, so a
 * target whose hash differs has an fma that is not. */
void cr_fma_draw(struct cr_rng *r, long i, double *a, double *b, double *c);
#define CR_FMA_SAMPLES 1000000L

/* ---- the basic operations ----
 * On a target with no double FPU, `+ - * /` are the compiler runtime's
 * software routines, and CORE-MATH's error-free transformations (two-sum,
 * double-double products) are exact only if every one of them is correctly
 * rounded. Every front end hashes the four over the same pairs -- half random
 * over a wide exponent range, half nearly cancelling (b = -a scaled by 1 plus
 * a few ulps) -- and the host's are IEEE hardware. One hash per operation, so
 * a difference names the operation. */
void cr_arith_draw(struct cr_rng *r, long i, double *a, double *b);
#define CR_ARITH_SAMPLES 1000000L
/* + - * /, then the rest of the soft-float runtime CORE-MATH reaches:
   comparisons (< <= ==), double -> int64 truncation and int64 -> double */
#define CR_ARITH_OPS 7
void cr_arith_hash(uint64_t h[CR_ARITH_OPS], double a, double b);
extern const char *const cr_arith_names[CR_ARITH_OPS];

/* The 128-bit-unsigned-to-double conversion CORE-MATH's sin needs, through
   the same compiler path (a runtime libcall on 32-bit targets, where
   cr_soft_floatuntidf.c may supply it), over values whose rounding is known.
   Returns 0 when every case is right, -1 with no 128-bit type, else the first
   failing case's number (from 1) with its result and the right one. */
int cr_u128_selftest(uint64_t *got_bits, uint64_t *want_bits);

/* ---- the libm functions CORE-MATH itself calls ----
 * Besides fma: sqrt, round, roundeven, floor, ceil, trunc, fmin, fmax (a grep
 * of the 24 sources at the pin; fabs, copysign and the bit counts are
 * inline). All are exact operations, so every conforming libm gives one
 * answer; the host's is glibc. Hashed one per function over values that
 * stress them -- tiny magnitudes, exact halves, near 2^52, raw bit patterns. */
#define CR_LIBM_OPS 8
#define CR_LIBM_SAMPLES 1000000L
void cr_libm_draw(struct cr_rng *r, long i, double *a, double *b);
void cr_libm_hash(uint64_t h[CR_LIBM_OPS], double a, double b);
extern const char *const cr_libm_names[CR_LIBM_OPS];

/* ---- the special-value inputs ---- */
extern const uint64_t cr_special1[];
extern const int cr_nspecial1;
extern const uint64_t cr_special2[];
extern const int cr_nspecial2;

/* The `.wc` text files are parsed by the host front end only. It writes the
   parsed inputs as binary records (`--emit-bin`, little-endian binary64, one
   or two per input) and a target reads those, so no target's strtod is
   trusted to read a hard case. */

#endif
