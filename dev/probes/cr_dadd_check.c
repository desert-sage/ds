/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * cr_dadd_check — are libgcc's soft-float double operations correctly rounded?
 *
 * cr_trace_exp found the Thumb-2 exp misses at one operation: `fh + (fl+eps)`,
 * 1.0 plus a tiny negative, rounded one ulp low. Both operands agree with the
 * host, so the add itself parts: on Cortex-M3/M33 it is libgcc's
 * `__aeabi_dadd`, the hand-written Thumb-2 ieee754-df.S. Cortex-M0+ links a
 * different routine -- libgcc's C soft-fp -- and passes.
 *
 * This program is built for armhf Linux (static) and run twice: NATIVELY on an
 * AArch32-capable core, and under qemu-arm. Linked in beside armhf libgcc's
 * own routines are the Cortex-M3 libgcc objects (`m3_` prefix, the asm) and
 * the Cortex-M0+ ones (`v6_` prefix, soft-fp). Every operation is measured
 * against the VFP instruction, and the add against an integer reference too.
 *
 *   native wrong, qemu wrong   -> the libgcc routine is wrong
 *   native right, qemu wrong   -> QEMU executes Thumb-2 wrongly
 *
 * `uname -m` says which run is which: aarch64 (or armv8l) natively on an ARMv8
 * core in AArch32, armv7l under qemu-arm.
 */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/utsname.h>

#define AEABI __attribute__((pcs("aapcs")))
typedef double (*op_fn)(double, double) AEABI;
extern double __aeabi_dadd(double, double) AEABI;
extern double __aeabi_dsub(double, double) AEABI;
extern double __aeabi_dmul(double, double) AEABI;
extern double __aeabi_ddiv(double, double) AEABI;
extern double m3___aeabi_dadd(double, double) AEABI;
extern double m3___aeabi_dsub(double, double) AEABI;
extern double m3___aeabi_dmul(double, double) AEABI;
extern double m3___aeabi_ddiv(double, double) AEABI;
extern double v6___aeabi_dadd(double, double) AEABI;
extern double v6___aeabi_dsub(double, double) AEABI;
extern double v6___aeabi_dmul(double, double) AEABI;
extern double v6___aeabi_ddiv(double, double) AEABI;

static uint64_t bits(double d) { uint64_t u; memcpy(&u, &d, 8); return u; }
static double dbl(uint64_t u) { double d; memcpy(&d, &u, 8); return d; }

/* x + y for finite, normal, nonzero x and y with |x| > |y| and a result
 * that is normal: exact in integers, rounded to nearest-even once. */
static uint64_t ref_add(uint64_t x, uint64_t y)
{
    int ex = (int)((x >> 52) & 0x7ff), ey = (int)((y >> 52) & 0x7ff);
    uint64_t mx = (x & 0xfffffffffffffull) | (1ull << 52);
    uint64_t my = (y & 0xfffffffffffffull) | (1ull << 52);
    int sub = (int)((x ^ y) >> 63);
    /* three guard bits below the lsb, and a sticky */
    uint64_t a = mx << 3, b = my << 3;
    int d = ex - ey;
    if (d > 0) {
        if (d >= 60) b = 1;
        else { uint64_t lost = b & ((1ull << d) - 1); b = (b >> d) | (lost != 0); }
    }
    uint64_t r = sub ? a - b : a + b;
    int e = ex;
    if (r >> 56) { r = (r >> 1) | (r & 1); e++; }         /* carry out */
    while (!(r >> 55)) { r <<= 1; e--; }                  /* cancellation */
    uint64_t lsb = (r >> 3) & 1, g = r & 7;
    r >>= 3;
    if (g > 4 || (g == 4 && lsb)) r++;
    if (r >> 53) { r >>= 1; e++; }
    return (x & (1ull << 63)) | ((uint64_t)e << 52) | (r & 0xfffffffffffffull);
}

static uint64_t s = 0x9e3779b97f4a7c15ull;
static uint64_t next(void) { s ^= s << 13; s ^= s >> 7; s ^= s << 17; return s; }

static uint64_t rnd_normal(int emin, int emax)
{
    uint64_t r = next();
    uint64_t e = (uint64_t)(emin + (int)(r % (uint64_t)(emax - emin + 1)));
    return ((r >> 40) & 1) << 63 | e << 52 | (next() & 0xfffffffffffffull);
}

enum { ADD, SUB, MUL, DIV, NOPS };
static const char *const names[NOPS] = { "add", "sub", "mul", "div" };
static const op_fn lib[NOPS] = { __aeabi_dadd, __aeabi_dsub, __aeabi_dmul, __aeabi_ddiv };
static const op_fn m3[NOPS] = { m3___aeabi_dadd, m3___aeabi_dsub, m3___aeabi_dmul,
                                m3___aeabi_ddiv };
static const op_fn v6[NOPS] = { v6___aeabi_dadd, v6___aeabi_dsub, v6___aeabi_dmul,
                                v6___aeabi_ddiv };

static double vfp(int op, double a, double b)
{
    volatile double va = a, vb = b;
    switch (op) {
    case ADD: return va + vb;
    case SUB: return va - vb;
    case MUL: return va * vb;
    default:  return va / vb;
    }
}

struct tally { long n, lib, m3, v6; };

/* one pair through all three soft routines, against VFP */
static void measure(const char *shape, int op, uint64_t x, uint64_t y, struct tally *t)
{
    double a = dbl(x), b = dbl(y);
    uint64_t want = bits(vfp(op, a, b));
    uint64_t l = bits(lib[op](a, b)), m = bits(m3[op](a, b)), v = bits(v6[op](a, b));
    t->n++;
    t->lib += l != want;
    t->v6 += v != want;
    if (m != want && t->m3++ < 3)
        printf("  %s %s miss x %016llx y %016llx want %016llx got %016llx\n", shape,
               names[op], (unsigned long long)x, (unsigned long long)y,
               (unsigned long long)want, (unsigned long long)m);
}

static void report(const char *shape, int op, const struct tally *t)
{
    printf("%-8s %s n %ld wrong: armhf-libgcc %ld m3-asm %ld v6-softfp %ld\n", shape,
           names[op], t->n, t->lib, t->m3, t->v6);
}

int main(void)
{
    struct utsname u;
    uname(&u);
    printf("machine %s\n", u.machine);

    /* the three inputs cr_trace_exp isolated: 1.0 + (fl + eps) */
    static const uint64_t known[] = { 0xbdec0f61336ee3a4ull, 0xbdefa9452495229bull,
                                      0xbde2ca006f38c419ull };
    for (unsigned k = 0; k < 3; k++) {
        double x = 1.0, y = dbl(known[k]);
        printf("known %u ref %016llx vfp %016llx libgcc %016llx m3 %016llx v6 %016llx\n", k,
               (unsigned long long)ref_add(bits(x), bits(y)), (unsigned long long)bits(x + y),
               (unsigned long long)bits(__aeabi_dadd(x, y)),
               (unsigned long long)bits(m3___aeabi_dadd(x, y)),
               (unsigned long long)bits(v6___aeabi_dadd(x, y)));
    }

    const long n = 2000000;

    /* VFP itself, against the integer reference, on the crossing shape: the
     * reference the rest of this program uses must be right */
    long ref_bad = 0;
    for (long i = 0; i < n; i++) {
        uint64_t r = next(), sx = (r & 1) << 63, ex = 1000 + ((r >> 1) % 48);
        uint64_t x = sx | ex << 52 | (next() & ((1ull << ((r >> 8) % 20)) - 1));
        uint64_t y = (sx ^ 1ull << 63) | (ex - 2 - ((r >> 16) % 60)) << 52 |
                     (next() & 0xfffffffffffffull);
        ref_bad += bits(dbl(x) + dbl(y)) != ref_add(x, y);
    }
    printf("vfp vs integer reference: %ld wrong of %ld\n", ref_bad, n);

    for (int op = 0; op < NOPS; op++) {
        /* uniform: normal operands over a wide exponent range */
        struct tally t = {0};
        for (long i = 0; i < n; i++)
            measure("uniform", op, rnd_normal(900, 1150), rnd_normal(900, 1150), &t);
        report("uniform", op, &t);
    }

    /* crossing: an effective subtraction whose result leaves x's binade, by
     * exponent difference d; the exp misses are this shape */
    for (int op = ADD; op <= SUB; op++) {
        struct tally all = {0};
        long bad_d[64] = {0}, n_d[64] = {0};
        for (long i = 0; i < n; i++) {
            uint64_t r = next(), sx = (r & 1) << 63, ex = 1000 + ((r >> 1) % 48);
            uint64_t x = sx | ex << 52 | (next() & ((1ull << ((r >> 8) % 20)) - 1));
            int d = 1 + (int)((r >> 16) % 62);
            /* opposite sign for add, same sign for sub: both subtract */
            uint64_t sy = op == ADD ? sx ^ 1ull << 63 : sx;
            uint64_t y = sy | (ex - (uint64_t)d) << 52 | (next() & 0xfffffffffffffull);
            long before = all.m3;
            measure("crossing", op, x, y, &all);
            n_d[d]++;
            if (all.m3 != before)
                bad_d[d]++;
        }
        report("crossing", op, &all);
        for (int d = 1; d < 64; d++)
            if (bad_d[d])
                printf("  crossing %s d %2d: m3-asm wrong %ld of %ld\n", names[op], d, bad_d[d],
                       n_d[d]);
    }

    /* products and quotients landing in or next to the subnormal range */
    for (int op = MUL; op <= DIV; op++) {
        struct tally t = {0};
        for (long i = 0; i < n; i++) {
            uint64_t x = rnd_normal(1, 1022), y;
            int ex = (int)((x >> 52) & 0x7ff);
            if (op == MUL) y = rnd_normal(1023 - ex - 60 > 1 ? 1023 - ex - 60 : 1,
                                          1023 - ex + 2 > 1 ? 1023 - ex + 2 : 1);
            else y = rnd_normal(ex + 1023 - 2 < 2046 ? ex + 1023 - 2 : 2046,
                                ex + 1023 + 60 < 2046 ? ex + 1023 + 60 : 2046);
            measure("tiny", op, x, y, &t);
        }
        report("tiny", op, &t);
    }

    printf("cr_dadd_check: done\n");
    return 0;
}
