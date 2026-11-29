/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * cr_probe — eligibility evidence for CORE-MATH, host front end.
 *
 * Per CORE-MATH function libds carries, evidence that it is the function
 * linked and that it is correctly rounded ([NDET.1.4]), gathered without
 * linking anything into a runtime. This is the front end for a hosted target with MPFR:
 * every result is compared with MPFR. The functions, the input populations
 * and the hashes are cr_probe_core.c's, shared with the bare-metal front end
 * (cr_probe_mcu.c), so a target without MPFR is judged by producing the same
 * hashes as a run of this one.
 *
 *   E1  substitution detection: each function compared with MPFR over the
 *       hard-to-round arguments CORE-MATH publishes (`<fn>.wc`) and over a
 *       seeded random population, in round-to-nearest-even.
 *   E6  cross-target identity: every section prints an FNV-1a hash of the
 *       results, of the results with every NaN canonicalised, and of the
 *       inputs offered. `--blocks` adds the same per CR_BLOCK inputs.
 *   E8  cost: nanoseconds per call against the platform libm. Indicative only.
 *   special values: the table, printed in full for CORE-MATH, libm and MPFR.
 *   rounding mode: a subsample under each directed mode.
 *
 * WHAT IT PINS: SUBSTITUTION DETECTION, NOT CORRECT ROUNDING ([STYL.5.10.8]).
 * The domain is 2^64 (2^128 for two arguments) and sampling proves nothing
 * beyond the sample. A mismatch proves the function under test is NOT
 * correctly rounded; zero mismatches says only that no substitute was seen.
 *
 * THE REFERENCE is MPFR at 53 bits with the exponent range set to binary64's
 * (emin -1073, emax 1024) and the result subnormalized, so subnormal and
 * overflowing results round exactly once, as CORE-MATH's own harness does.
 * NaN compares equal to NaN, as there; NaN bit patterns are reported apart.
 * MPFR has no signaling NaN, so an sNaN input is judged by IEEE 754-2019 §7.2
 * alone -- the result must be a quiet NaN -- and counted apart.
 *
 * TWO NEGATIVE FIXTURES, both computed in the same pass over the same inputs:
 *   libm     the platform's own function -- the substitute a link is likeliest to take.
 *   perturb  the function under test with one ulp added on a fixed 1/1024 of
 *            inputs. It must be seen, or the comparison is dead (exit 3).
 *
 * MPFR HEADERS ARE NOT IN THE BUILD IMAGES, only libmpfr.so.6 (gcc depends on
 * it). The calls used are declared here against MPFR 4's LP64 ABI, the same
 * on x86_64, aarch64 and riscv64. On an ILP32 host (armhf) `long` is 32 bits
 * and so is MPFR's mpfr_prec_t / mpfr_exp_t there, which these declarations
 * follow because they are written in `long`.
 *
 * BUILD, one command, every CORE-MATH function compiled into it:
 *
 *   cc -O2 -std=gnu11 -ffp-contract=off -fno-builtin \
 *      -DCR_HAVE_exp ... -DCR_HAVE_pow \
 *      dev/probes/cr_probe.c dev/probes/cr_probe_core.c \
 *      <core-math>/src/binary64/exp/exp.c ... -lm -l:libmpfr.so.6
 *
 * -fno-builtin matters: without it gcc folds libm calls on constant arguments
 * at compile time -- with MPFR, correctly rounded -- and the libm column would
 * report on gcc rather than on the library. `cr_probe_run.py` does the build,
 * one function at a time first so that a function that does not compile costs
 * its row and is reported.
 *
 *   ./cr_probe --wc-dir <core-math>/src/binary64 [--only f,g] [--samples N]
 *              [--mode-cap N] [--reps N] [--blocks] [--emit-bin DIR]
 *
 * --emit-bin writes each function's hard cases as little-endian binary64
 * records to DIR/<fn>.bin, which is what a target reads: the host is the only
 * parser of the `.wc` text, so no target's strtod is trusted with a hard case.
 *
 * Exit 0: no mismatch in round-to-nearest and every perturb negative fixture
 * fired. Exit 1: a mismatch -- a hard case, a random input, a special-value row
 * (sNaN rows by §7.2), or this host's own fma against MPFR's, since the fma hash
 * is every target's reference. Exit 3: a perturb negative fixture did not fire.
 * Exit 2: usage.
 */
#define _GNU_SOURCE
#include <fenv.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "cr_probe_core.h"

#pragma STDC FENV_ACCESS ON

/* ---- MPFR 4 ------------------------------------------------------------- */
typedef long mpfr_prec_t;
typedef int mpfr_sign_t;
typedef long mpfr_exp_t;
typedef unsigned long mp_limb_t;
typedef struct {
    mpfr_prec_t _mpfr_prec;
    mpfr_sign_t _mpfr_sign;
    mpfr_exp_t _mpfr_exp;
    mp_limb_t *_mpfr_d;
} mpfr_struct;
typedef mpfr_struct mpfr_t[1];
typedef int (*mpfr_fn1)(mpfr_struct *, const mpfr_struct *, int);
typedef int (*mpfr_fn2)(mpfr_struct *, const mpfr_struct *, const mpfr_struct *, int);

void mpfr_init2(mpfr_struct *, mpfr_prec_t);
int mpfr_set_d(mpfr_struct *, double, int);
double mpfr_get_d(const mpfr_struct *, int);
int mpfr_set_emin(mpfr_exp_t);
int mpfr_set_emax(mpfr_exp_t);
int mpfr_subnormalize(mpfr_struct *, int, int);

#define M1(fn) int mpfr_##fn(mpfr_struct *, const mpfr_struct *, int);
#define M2(fn) int mpfr_##fn(mpfr_struct *, const mpfr_struct *, const mpfr_struct *, int);
M1(exp) M1(exp2) M1(exp10) M1(expm1) M1(log) M1(log2) M1(log10) M1(log1p)
M1(sin) M1(cos) M1(tan) M1(asin) M1(acos) M1(atan)
M1(sinh) M1(cosh) M1(tanh) M1(asinh) M1(acosh) M1(atanh) M1(cbrt)
M2(atan2) M2(hypot) M2(pow)
int mpfr_fma(mpfr_struct *, const mpfr_struct *, const mpfr_struct *, const mpfr_struct *, int);

static const struct { const char *name; mpfr_fn1 f1; mpfr_fn2 f2; } mpfr_table[] = {
    { "exp", mpfr_exp, 0 },     { "exp2", mpfr_exp2, 0 },   { "exp10", mpfr_exp10, 0 },
    { "expm1", mpfr_expm1, 0 }, { "log", mpfr_log, 0 },     { "log2", mpfr_log2, 0 },
    { "log10", mpfr_log10, 0 }, { "log1p", mpfr_log1p, 0 }, { "sin", mpfr_sin, 0 },
    { "cos", mpfr_cos, 0 },     { "tan", mpfr_tan, 0 },     { "asin", mpfr_asin, 0 },
    { "acos", mpfr_acos, 0 },   { "atan", mpfr_atan, 0 },   { "sinh", mpfr_sinh, 0 },
    { "cosh", mpfr_cosh, 0 },   { "tanh", mpfr_tanh, 0 },   { "asinh", mpfr_asinh, 0 },
    { "acosh", mpfr_acosh, 0 }, { "atanh", mpfr_atanh, 0 }, { "cbrt", mpfr_cbrt, 0 },
    { "atan2", 0, mpfr_atan2 }, { "hypot", 0, mpfr_hypot }, { "pow", 0, mpfr_pow },
};

/* MPFR's rounding constants, and the fenv.h mode that means the same */
static const int mpfr_rnd[4] = { 0 /* N */, 1 /* Z */, 2 /* U */, 3 /* D */ };
static const int fe_rnd[4] = { FE_TONEAREST, FE_TOWARDZERO, FE_UPWARD, FE_DOWNWARD };
static const char *const rnd_name[4] = { "RNDN", "RNDZ", "RNDU", "RNDD" };

static mpfr_t ma, mb, mr;
static mpfr_fn1 ref1;
static mpfr_fn2 ref2;
static const struct cr_func *F;   /* the function under test */
static const char *fname;

/* MPFR is called with the hardware in round-to-nearest; only the argument
   selects its rounding. */
static double reference(double a, double b, int m)
{
    int inex;
    mpfr_set_d(ma, a, 0);
    if (F->arity == 1) {
        inex = ref1(mr, ma, mpfr_rnd[m]);
    } else {
        mpfr_set_d(mb, b, 0);
        inex = ref2(mr, ma, mb, mpfr_rnd[m]);
    }
    mpfr_subnormalize(mr, inex, mpfr_rnd[m]);
    return mpfr_get_d(mr, mpfr_rnd[m]);
}

static double call_libm(double a, double b)
{
    if (F->arity == 1 ? !F->lm1 : !F->lm2) return cr_from_bits(0x7ff8dead00000000ull);
    return cr_call_libm(F, a, b);
}

static int snan_input(double a, double b)
{
    return cr_is_snan(a) || (F->arity == 2 && cr_is_snan(b));
}

static int64_t ulps_apart(double a, double b)
{
    int64_t ia = (int64_t)cr_bits(a), ib = (int64_t)cr_bits(b);
    if (ia < 0) ia = INT64_MIN - ia;
    if (ib < 0) ib = INT64_MIN - ib;
    return ia > ib ? ia - ib : ib - ia;
}

/* ---- one section's tally ------------------------------------------------ */
struct tally {
    const char *name;
    long checked;
    long cr_bad, libm_bad, perturb_bad, cr_nanbits;
    long snan_in, snan_bad_cr, snan_bad_libm;
    int64_t libm_worst;
    struct cr_section sec;
};

static int print_blocks;
static long dump_first; /* --dump N: cr_probe_mcu.c's CR_MCU_DUMP lines */

static void print_hashes(const char *what, const struct cr_hashes *h)
{
    printf("hash cr %016llx cr-nan-canonical %016llx libm %016llx inputs %016llx%s",
           (unsigned long long)h->cr, (unsigned long long)h->cr_canon,
           (unsigned long long)h->libm, (unsigned long long)h->in, what);
}

static void block_line(const struct tally *t, const struct cr_hashes *h)
{
    long k = (t->sec.n - 1) / CR_BLOCK;
    printf("%s %s block %ld: ", fname, t->name, k);
    print_hashes("\n", h);
}

static void tally_init(struct tally *t, const char *name)
{
    memset(t, 0, sizeof *t);
    t->name = name;
    cr_section_init(&t->sec);
}

static void check_rne(struct tally *t, double a, double b)
{
    double got = cr_call(F, a, b);
    double sub = call_libm(a, b);
    struct cr_hashes closed;
    if (t->sec.n < dump_first)
        printf("%s %s dump %ld: %016llx %016llx %016llx\n", fname, t->name, t->sec.n,
               (unsigned long long)cr_bits(a), (unsigned long long)cr_bits(b),
               (unsigned long long)cr_bits(got));
    if (cr_section_add(&t->sec, F, a, b, got, sub, &closed) && print_blocks)
        block_line(t, &closed);
    if (snan_input(a, b)) {
        t->snan_in++;
        if (!cr_is_nan(got) || cr_is_snan(got)) {
            t->snan_bad_cr++;
            printf("%s %s SNAN-NOT-QUIETED (%a, %a): cr %016llx\n", fname, t->name, a, b,
                   (unsigned long long)cr_bits(got));
        }
        if (!cr_is_nan(sub) || cr_is_snan(sub)) t->snan_bad_libm++;
        return;
    }
    double want = reference(a, b, 0);
    t->checked++;
    if (!cr_same(got, want)) {
        if (t->cr_bad++ < 10)
            printf("%s %s CR-MISMATCH (%a, %a): cr %a, mpfr %a\n", fname, t->name, a, b, got,
                   want);
    } else if (cr_is_nan(got) && cr_bits(got) != cr_bits(want)) {
        t->cr_nanbits++;
    }
    if (!cr_same(sub, want)) {
        int64_t d = cr_is_nan(sub) || cr_is_nan(want) ? -1 : ulps_apart(sub, want);
        if (d > t->libm_worst) t->libm_worst = d;
        if (t->libm_bad++ < 3)
            printf("%s %s libm-mismatch (%a, %a): libm %a, mpfr %a\n", fname, t->name, a, b,
                   sub, want);
    }
    if (!cr_same(cr_perturbed(a, b, got), want)) t->perturb_bad++;
}

static void report(struct tally *t)
{
    struct cr_hashes closed;
    if (cr_section_flush(&t->sec, &closed) && print_blocks) block_line(t, &closed);
    printf("%s %s: checked %ld | cr %ld mismatched, %ld NaN-payload-only | "
           "libm %ld mismatched (worst %lld ulp) | perturb %ld | "
           "sNaN inputs %ld, not quieted: cr %ld libm %ld | offered %ld | ",
           fname, t->name, t->checked, t->cr_bad, t->cr_nanbits, t->libm_bad,
           (long long)t->libm_worst, t->perturb_bad, t->snan_in, t->snan_bad_cr,
           t->snan_bad_libm, t->sec.n);
    print_hashes("\n", &t->sec.all);
}

/* ---- the hard cases ------------------------------------------------------ */
struct inputs {
    double *a, *b;
    long n, cap;
};

static void push(struct inputs *in, double a, double b)
{
    if (in->n == in->cap) {
        in->cap = in->cap ? 2 * in->cap : 4096;
        in->a = realloc(in->a, (size_t)in->cap * sizeof *in->a);
        in->b = realloc(in->b, (size_t)in->cap * sizeof *in->b);
        if (!in->a || !in->b) { fprintf(stderr, "out of memory\n"); exit(2); }
    }
    in->a[in->n] = a;
    in->b[in->n] = b;
    in->n++;
}

/* one `.wc` token: CORE-MATH writes hex floats, decimals, inf, nan, and
   snan (which strtod cannot read) */
static int parse_one(const char *s, double *out)
{
    while (*s == ' ' || *s == '\t') s++;
    int neg = *s == '-';
    const char *t = (*s == '-' || *s == '+') ? s + 1 : s;
    if (strncmp(t, "snan", 4) == 0) {
        *out = cr_from_bits(neg ? 0xfff4000000000000ull : 0x7ff4000000000000ull);
        return 1;
    }
    char *end;
    *out = strtod(s, &end);
    return end != s;
}

static int read_wc(const char *path, int arity, struct inputs *in)
{
    FILE *f = fopen(path, "r");
    if (!f) { perror(path); return -1; }
    char *line = NULL;
    size_t cap = 0;
    long bad = 0;
    while (getline(&line, &cap, f) >= 0) {
        char *hash = strchr(line, '#');
        if (hash) *hash = '\0';
        char *p = line;
        while (*p == ' ' || *p == '\t') p++;
        if (*p == '\0' || *p == '\n') continue;
        double a, b = 0.0;
        if (arity == 2) {
            char *comma = strchr(p, ',');
            if (!comma) { bad++; continue; }
            *comma = '\0';
            if (!parse_one(p, &a) || !parse_one(comma + 1, &b)) { bad++; continue; }
        } else if (!parse_one(p, &a)) {
            bad++;
            continue;
        }
        push(in, a, b);
    }
    free(line);
    fclose(f);
    if (bad) { fprintf(stderr, "%s: %ld unreadable lines\n", path, bad); return -1; }
    return 0;
}

static void put_le(FILE *f, double d)
{
    uint64_t u = cr_bits(d);
    unsigned char b[8];
    for (int i = 0; i < 8; i++) b[i] = (unsigned char)(u >> (8 * i));
    fwrite(b, 1, 8, f);
}

static int emit_bin(const char *dir, const struct inputs *in)
{
    char path[4096];
    snprintf(path, sizeof path, "%s/%s.bin", dir, fname);
    FILE *f = fopen(path, "wb");
    if (!f) { perror(path); return -1; }
    for (long i = 0; i < in->n; i++) {
        put_le(f, in->a[i]);
        if (F->arity == 2) put_le(f, in->b[i]);
    }
    if (fclose(f) != 0) { perror(path); return -1; }
    return 0;
}

/* ---- the special-value table -------------------------------------------- */
static void special_row(double a, double b, long *rows, long *cr_mpfr, long *cr_libm,
                        long *nanbits)
{
    double c = cr_call(F, a, b), l = call_libm(a, b), r = reference(a, b, 0);
    int ok_ref = snan_input(a, b) ? cr_is_nan(c) && !cr_is_snan(c) : cr_same(c, r);
    int ok_libm = cr_same(c, l);
    int nb = cr_is_nan(c) && cr_is_nan(l) && cr_bits(c) != cr_bits(l);
    (*rows)++;
    if (!ok_ref) (*cr_mpfr)++;
    if (!ok_libm) (*cr_libm)++;
    if (nb) (*nanbits)++;
    printf("%s special (%016llx, %016llx) cr %016llx libm %016llx mpfr %016llx%s%s%s%s\n",
           fname, (unsigned long long)cr_bits(a), (unsigned long long)cr_bits(b),
           (unsigned long long)cr_bits(c), (unsigned long long)cr_bits(l),
           (unsigned long long)cr_bits(r), snan_input(a, b) ? " sNaN-in(judged by 7.2)" : "",
           ok_ref ? "" : " CR!=MPFR", ok_libm ? "" : " CR!=LIBM", nb ? " NaN-BITS" : "");
}

/* returns the rows where CORE-MATH and MPFR disagree: a verdict, not a printout */
static long special_table(void)
{
    long rows = 0, cr_mpfr = 0, cr_libm = 0, nanbits = 0;
    if (F->arity == 1) {
        for (int i = 0; i < cr_nspecial1; i++)
            special_row(cr_from_bits(cr_special1[i]), 0.0, &rows, &cr_mpfr, &cr_libm,
                        &nanbits);
    } else {
        for (int i = 0; i < cr_nspecial2; i++)
            for (int j = 0; j < cr_nspecial2; j++)
                special_row(cr_from_bits(cr_special2[i]), cr_from_bits(cr_special2[j]), &rows,
                            &cr_mpfr, &cr_libm, &nanbits);
    }
    printf("%s special: %ld rows | cr!=mpfr %ld | cr!=libm %ld | NaN bits differ cr/libm %ld\n",
           fname, rows, cr_mpfr, cr_libm, nanbits);
    return cr_mpfr;
}

/* ---- the rounding mode --------------------------------------------------- */
static void mode_pass(const struct inputs *in, long cap)
{
    long stride = in->n > cap ? in->n / cap : 1;
    for (int m = 1; m < 4; m++) {
        long checked = 0, bad = 0, moved = 0, clobbered = 0;
        for (long i = 0; i < in->n; i += stride) {
            double a = in->a[i], b = in->b[i];
            if (snan_input(a, b)) continue;
            double rne = cr_call(F, a, b);
            double want = reference(a, b, m);
            if (fesetround(fe_rnd[m]) != 0) {
                printf("%s mode %s: fesetround refused -- not measured\n", fname, rnd_name[m]);
                goto next_mode;
            }
            double got = cr_call(F, a, b);
            int after = fegetround();
            fesetround(FE_TONEAREST);
            checked++;
            if (after != fe_rnd[m]) clobbered++;
            if (!cr_same(got, rne)) moved++;
            if (!cr_same(got, want) && bad++ < 3)
                printf("%s mode %s CR-MISMATCH (%a, %a): cr %a, mpfr %a\n", fname, rnd_name[m],
                       a, b, got, want);
        }
        printf("%s mode %s: checked %ld | cr!=mpfr %ld | result differs from RNDN %ld | "
               "mode not left as set %ld\n",
               fname, rnd_name[m], checked, bad, moved, clobbered);
    next_mode:;
    }
}

/* ---- cost ---------------------------------------------------------------- */
static double now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1e9 + (double)ts.tv_nsec;
}

static volatile double sink;

static void cost(const struct inputs *in, int reps)
{
    double best_cr = 1e300, best_libm = 1e300;
    for (int r = 0; r < reps; r++) {
        double acc = 0.0, t0 = now_ns();
        for (long i = 0; i < in->n; i++) acc += cr_call(F, in->a[i], in->b[i]);
        double t1 = now_ns();
        for (long i = 0; i < in->n; i++) acc += call_libm(in->a[i], in->b[i]);
        double t2 = now_ns();
        sink = acc;
        if (t1 - t0 < best_cr) best_cr = t1 - t0;
        if (t2 - t1 < best_libm) best_libm = t2 - t1;
    }
    printf("%s cost: %.1f ns/call cr, %.1f ns/call libm, ratio %.2f (best of %d over %ld calls)\n",
           fname, best_cr / (double)in->n, best_libm / (double)in->n, best_cr / best_libm, reps,
           in->n);
}

/* ---- the libc fma (cr_probe_core.h) --------------------------------------
 * The reference hash every target's libc fma is set against, and the proof
 * that this host's fma deserves to be the reference: each result is also
 * compared with MPFR's fma. */
/* returns the triples where this host's fma and MPFR's disagree: nonzero
   means this host's fma hash is no reference for any target */
static long fma_section(void)
{
    static mpfr_t mc;
    mpfr_init2(mc, 53);
    struct cr_rng rng;
    cr_rng_init(&rng);
    uint64_t h = CR_FNV_INIT, hin = CR_FNV_INIT;
    long bad = 0;
    for (long i = 0; i < CR_FMA_SAMPLES; i++) {
        double a, b, c;
        cr_fma_draw(&rng, i, &a, &b, &c);
        double r = fma(a, b, c);
        cr_fnv(&hin, a);
        cr_fnv(&hin, b);
        cr_fnv(&hin, c);
        cr_fnv(&h, r);
        mpfr_set_d(ma, a, 0);
        mpfr_set_d(mb, b, 0);
        mpfr_set_d(mc, c, 0);
        int inex = mpfr_fma(mr, ma, mb, mc, 0);
        mpfr_subnormalize(mr, inex, 0);
        double want = mpfr_get_d(mr, 0);
        if (!cr_same(r, want) && bad++ < 3)
            printf("libc fma MISMATCH fma(%a, %a, %a): %a, mpfr %a\n", a, b, c, r, want);
    }
    printf("libc fma: offered %ld | against mpfr %ld mismatched | hash fma %016llx inputs %016llx\n",
           CR_FMA_SAMPLES, bad, (unsigned long long)h, (unsigned long long)hin);
    return bad;
}

/* ---- the basic operations (cr_probe_core.h): hardware IEEE here --------- */
static void arith_section(void)
{
    struct cr_rng rng;
    cr_rng_init(&rng);
    uint64_t h[CR_ARITH_OPS], hin = CR_FNV_INIT;
    for (int k = 0; k < CR_ARITH_OPS; k++) h[k] = CR_FNV_INIT;
    for (long i = 0; i < CR_ARITH_SAMPLES; i++) {
        double a, b;
        cr_arith_draw(&rng, i, &a, &b);
        cr_fnv(&hin, a);
        cr_fnv(&hin, b);
        cr_arith_hash(h, a, b);
    }
    printf("arith: offered %ld | hash", CR_ARITH_SAMPLES);
    for (int k = 0; k < CR_ARITH_OPS; k++)
        printf(" %s %016llx", cr_arith_names[k], (unsigned long long)h[k]);
    printf(" inputs %016llx\n", (unsigned long long)hin);
}

/* ---- the libm functions CORE-MATH calls (cr_probe_core.h): glibc here ---- */
static void libm_section(void)
{
    struct cr_rng rng;
    cr_rng_init(&rng);
    uint64_t h[CR_LIBM_OPS], hin = CR_FNV_INIT;
    for (int k = 0; k < CR_LIBM_OPS; k++) h[k] = CR_FNV_INIT;
    for (long i = 0; i < CR_LIBM_SAMPLES; i++) {
        double a, b;
        cr_libm_draw(&rng, i, &a, &b);
        cr_fnv(&hin, a);
        cr_fnv(&hin, b);
        cr_libm_hash(h, a, b);
    }
    printf("libm: offered %ld | hash", CR_LIBM_SAMPLES);
    for (int k = 0; k < CR_LIBM_OPS; k++)
        printf(" %s %016llx", cr_libm_names[k], (unsigned long long)h[k]);
    printf(" inputs %016llx\n", (unsigned long long)hin);
}

/* ---- one function -------------------------------------------------------- */
static int only_has(const char *only, const char *name)
{
    if (!only) return 1;
    size_t n = strlen(name);
    for (const char *p = only; *p;) {
        const char *c = strchr(p, ',');
        size_t len = c ? (size_t)(c - p) : strlen(p);
        if (len == n && strncmp(p, name, n) == 0) return 1;
        if (!c) break;
        p = c + 1;
    }
    return 0;
}

struct opts {
    const char *wc_dir, *only, *emit_dir;
    long samples, mode_cap;
    int reps;
};

/* returns 0 pass, 1 mismatch, 3 perturb negative fixture dead, 2 error */
static int probe_one(const struct opts *o)
{
    int failed = 0, dead = 0;
    struct tally t;

    if (o->wc_dir) {
        char path[4096];
        snprintf(path, sizeof path, "%s/%s/%s.wc", o->wc_dir, fname, fname);
        struct inputs w = { 0 };
        if (read_wc(path, F->arity, &w) != 0) return 2;
        if (o->emit_dir && emit_bin(o->emit_dir, &w) != 0) return 2;
        tally_init(&t, "wc");
        for (long i = 0; i < w.n; i++) check_rne(&t, w.a[i], w.b[i]);
        report(&t);
        failed |= t.cr_bad != 0 || t.snan_bad_cr != 0;
        dead |= t.perturb_bad == 0;
        mode_pass(&w, o->mode_cap);
        free(w.a);
        free(w.b);
    }

    struct inputs r = { 0 };
    struct cr_rng rng;
    cr_rng_init(&rng);
    for (long i = 0; i < o->samples; i++) {
        double a, b;
        cr_draw(F, &rng, i, &a, &b);
        push(&r, a, b);
    }
    tally_init(&t, "random");
    for (long i = 0; i < r.n; i++) check_rne(&t, r.a[i], r.b[i]);
    report(&t);
    failed |= t.cr_bad != 0 || t.snan_bad_cr != 0;
    dead |= t.perturb_bad == 0;

    /* the special table is the D2 table's evidence: a row CORE-MATH gets
       wrong fails the function, as a wrong hard case does */
    failed |= special_table() != 0;
    if (o->reps > 0) cost(&r, o->reps);
    free(r.a);
    free(r.b);

    printf("%s verdict: %s\n", fname,
           failed ? "CR MISMATCH" : dead ? "PERTURB DID NOT FIRE" : "no substitute seen");
    fflush(stdout);
    return failed ? 1 : dead ? 3 : 0;
}

int main(int argc, char **argv)
{
    struct opts o = { 0, 0, 0, 1000000, 20000, 3 };
    for (int i = 1; i < argc; i++) {
        char *end = NULL;
        if (strcmp(argv[i], "--wc-dir") == 0 && i + 1 < argc) o.wc_dir = argv[++i];
        else if (strcmp(argv[i], "--only") == 0 && i + 1 < argc) o.only = argv[++i];
        else if (strcmp(argv[i], "--emit-bin") == 0 && i + 1 < argc) o.emit_dir = argv[++i];
        else if (strcmp(argv[i], "--blocks") == 0) print_blocks = 1;
        else if (strcmp(argv[i], "--dump") == 0 && i + 1 < argc)
            dump_first = strtol(argv[++i], &end, 10);
        else if (strcmp(argv[i], "--samples") == 0 && i + 1 < argc)
            o.samples = strtol(argv[++i], &end, 10);
        else if (strcmp(argv[i], "--mode-cap") == 0 && i + 1 < argc)
            o.mode_cap = strtol(argv[++i], &end, 10);
        else if (strcmp(argv[i], "--reps") == 0 && i + 1 < argc)
            o.reps = (int)strtol(argv[++i], &end, 10);
        else end = argv[i];
        if (end && *end != '\0') {
            fprintf(stderr,
                    "usage: %s [--wc-dir DIR] [--only f,g] [--samples N] [--mode-cap N] "
                    "[--reps N] [--blocks] [--emit-bin DIR]\n",
                    argv[0]);
            return 2;
        }
    }

    mpfr_set_emin(-1073);
    mpfr_set_emax(1024);
    mpfr_init2(ma, 53);
    mpfr_init2(mb, 53);
    mpfr_init2(mr, 53);
    fesetround(FE_TONEAREST);

    {
        /* before any function: sin's 128-bit conversion goes through this path */
        uint64_t got = 0, want = 0;
        int k = cr_u128_selftest(&got, &want);
        if (k == 0) printf("u128: selftest ok\n");
        else if (k < 0) printf("u128: no 128-bit integer type\n");
        else printf("u128: selftest FAILED case %d got %016llx want %016llx\n", k,
                    (unsigned long long)got, (unsigned long long)want);
    }
    long fma_bad = fma_section();
    if (fma_bad) printf("cr_probe: this host's fma is NOT correctly rounded -- no reference\n");
    arith_section();
    libm_section();
    int any_error = 0, any_mismatch = fma_bad != 0, any_dead = 0, ran = 0;
    for (int i = 0; i < cr_nfuncs; i++) {
        F = &cr_funcs[i];
        fname = F->name;
        if (!only_has(o.only, fname)) continue;
        ref1 = 0;
        ref2 = 0;
        for (size_t k = 0; k < sizeof mpfr_table / sizeof *mpfr_table; k++)
            if (strcmp(mpfr_table[k].name, fname) == 0) {
                ref1 = mpfr_table[k].f1;
                ref2 = mpfr_table[k].f2;
            }
        int rc = probe_one(&o);
        printf("cr_probe: %s rc=%d\n", fname, rc);
        ran++;
        any_error |= rc == 2;
        any_mismatch |= rc == 1;
        any_dead |= rc == 3;
    }
    printf("cr_probe: %d functions run\n", ran);
    if (ran == 0 || any_error) return 2;
    return any_mismatch ? 1 : any_dead ? 3 : 0;
}
