/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * cr_pow_probe — is the `pow` this libc links correctly rounded?
 *
 * [LEXP.7.3a] requires `**` with a negative or unknown-sign exponent to be
 * computed by a CORRECTLY-ROUNDED `pow`. Both runtimes call the host's: libds's
 * `builtin_pow` calls C `pow`, the Mercury runtime's `ds.eval.power` calls
 * `math.pow`, which is C `pow` again. This measures the property.
 *
 * WHAT IT PINS: SUBSTITUTION DETECTION, NOT CORRECT ROUNDING ([STYL.5.10.8]).
 * The domain is 2^128 pairs and sampling cannot prove rounding. A mismatch is a
 * proof that the linked `pow` is NOT correctly rounded; zero mismatches over
 * the sample proves nothing beyond the sample.
 *
 * THE REFERENCE is MPFR's `mpfr_pow` at 53 bits, round-to-nearest: correctly
 * rounded by MPFR's own specification, computed once from the exact inputs.
 * Results outside the normal double range are skipped, so no subnormal
 * double-rounding enters the comparison.
 *
 * MPFR HEADERS ARE NOT IN THE BUILD IMAGES, only libmpfr.so.6 (gcc depends on
 * it). The five calls used are declared here against MPFR 4's LP64 ABI, which
 * is the same on x86_64 and aarch64. Link with `-l:libmpfr.so.6`.
 *
 * TWO POPULATIONS:
 *   A  every `b ** n` for integer b in [2, 1000] and n in [-64, -1] -- the
 *      `Int ** negative Int` inputs v1 admits and [LEXP.7.3a] governs.
 *   B  random Float pairs, x in [2^-16, 2^16), y in [-32, 32), seeded, so a
 *      run is reproducible: fractional exponents, outside v1's surface.
 *   C  random Float x in [2^-16, 2^16) under integer n in [-64, 64] -- the
 *      `Float ** Int` inputs v1 admits.
 *
 * EACH POPULATION PRINTS A HASH of every linked result (FNV-1a over the bits).
 * The inputs are seeded, so two runs on two platforms hash equal exactly when
 * their `pow` agrees bit-for-bit on every input -- [LDET.3.4.1]'s claim,
 * compared directly rather than inferred from mismatch counts.
 *
 * THE NEGATIVE FIXTURE IS BUILT IN: `--substitute` replaces `pow` with
 * `exp(y * log(x))`, which is not correctly rounded. A run with it must report
 * mismatches, or this probe detects nothing whatever it prints.
 *
 *   cc -O2 -o cr_pow_probe dev/probes/cr_pow_probe.c -lm -l:libmpfr.so.6
 *   ./cr_pow_probe [--substitute] [random-samples]
 *
 * Exit 0 when no mismatch was found, 1 when one was, 2 on a usage error.
 */
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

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
enum { MPFR_RNDN = 0 };

void mpfr_init2(mpfr_struct *, mpfr_prec_t);
void mpfr_clear(mpfr_struct *);
int mpfr_set_d(mpfr_struct *, double, int);
int mpfr_pow(mpfr_struct *, const mpfr_struct *, const mpfr_struct *, int);
double mpfr_get_d(const mpfr_struct *, int);

static int substitute = 0;

static double linked_pow(double x, double y)
{
    return substitute ? exp(y * log(x)) : pow(x, y);
}

static mpfr_t mx, my, mr;

static double reference_pow(double x, double y)
{
    mpfr_set_d(mx, x, MPFR_RNDN);
    mpfr_set_d(my, y, MPFR_RNDN);
    mpfr_pow(mr, mx, my, MPFR_RNDN);
    return mpfr_get_d(mr, MPFR_RNDN);
}

static int64_t ulps_apart(double a, double b)
{
    int64_t ia, ib;
    memcpy(&ia, &a, sizeof ia);
    memcpy(&ib, &b, sizeof ib);
    return ia > ib ? ia - ib : ib - ia;
}

struct tally {
    const char *name;
    long checked, skipped, mismatched;
    int64_t worst;
    uint64_t hash;
    uint64_t inputs;   /* the same hash over every (x, y) offered, skipped or
                          not: two platforms whose result hashes differ prove
                          `pow` differs only if these agree */
};

static void fnv(uint64_t *h, double d)
{
    uint64_t u;
    memcpy(&u, &d, sizeof u);
    for (int i = 0; i < 8; i++) {
        *h ^= (u >> (8 * i)) & 0xffu;
        *h *= 0x100000001b3u;
    }
}

static void hash_in(struct tally *t, double d) { fnv(&t->hash, d); }

static void compare(struct tally *t, double x, double y)
{
    fnv(&t->inputs, x);
    fnv(&t->inputs, y);
    double want = reference_pow(x, y);
    if (!isnormal(want)) { t->skipped++; return; }
    double got = linked_pow(x, y);
    hash_in(t, got);
    t->checked++;
    if (got == want) return;
    int64_t d = ulps_apart(got, want);
    if (d > t->worst) t->worst = d;
    if (t->mismatched++ < 10)
        printf("  %s MISMATCH pow(%a, %a): linked %a, correctly rounded %a (%lld ulp)\n",
               t->name, x, y, got, want, (long long)d);
}

static uint64_t rng = 0x9e3779b97f4a7c15u;

static uint64_t next(void)
{
    rng ^= rng << 13;
    rng ^= rng >> 7;
    rng ^= rng << 17;
    return rng;
}

/* uniform in [lo, hi) with a full 52-bit mantissa draw */
static double uniform(double lo, double hi)
{
    return lo + (hi - lo) * ((double)(next() >> 11) * 0x1p-53);
}

static void report(const struct tally *t)
{
    printf("%s: %ld checked, %ld skipped, %ld mismatched, worst %lld ulp, "
           "results hash %016llx, inputs hash %016llx\n",
           t->name, t->checked, t->skipped, t->mismatched, (long long)t->worst,
           (unsigned long long)t->hash, (unsigned long long)t->inputs);
}

int main(int argc, char **argv)
{
    long samples = 2000000;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--substitute") == 0) substitute = 1;
        else {
            char *end;
            samples = strtol(argv[i], &end, 10);
            if (*end != '\0' || samples < 0) {
                fprintf(stderr, "usage: %s [--substitute] [random-samples]\n", argv[0]);
                return 2;
            }
        }
    }
    mpfr_init2(mx, 53);
    mpfr_init2(my, 53);
    mpfr_init2(mr, 53);

    printf("cr_pow_probe: pow is %s\n",
           substitute ? "exp(y*log(x)) -- the negative fixture" : "the libc's");

    struct tally a = { "A int**negint", 0, 0, 0, 0, 0xcbf29ce484222325u, 0 };
    for (int b = 2; b <= 1000; b++)
        for (int n = -64; n <= -1; n++)
            compare(&a, (double)b, (double)n);
    report(&a);

    /* ONE DRAW PER STATEMENT. C leaves the order of a call's argument
       evaluations unspecified, and gcc on x86_64 and aarch64 chose differently
       when two draws shared one `ldexp(...)`: the platforms were offered
       different inputs and the hashes compared nothing. */
    struct tally r = { "B random", 0, 0, 0, 0, 0xcbf29ce484222325u, 0 };
    for (long i = 0; i < samples; i++) {
        double m = uniform(1.0, 2.0);
        int e = (int)(next() % 32) - 16;
        double y = uniform(-32.0, 32.0);
        compare(&r, ldexp(m, e), y);
    }
    report(&r);

    struct tally c = { "C float**int", 0, 0, 0, 0, 0xcbf29ce484222325u, 0 };
    for (long i = 0; i < samples; i++) {
        double m = uniform(1.0, 2.0);
        int e = (int)(next() % 32) - 16;
        int n = (int)(next() % 129) - 64;
        compare(&c, ldexp(m, e), (double)n);
    }
    report(&c);

    mpfr_clear(mx);
    mpfr_clear(my);
    mpfr_clear(mr);
    return (a.mismatched || r.mismatched || c.mismatched) ? 1 : 0;
}
