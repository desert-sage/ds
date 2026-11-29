/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * cr_probe_mcu — the CORE-MATH probe on a target with no MPFR.
 *
 * Runs cr_probe_core's functions over the same inputs the host front end
 * (cr_probe.c) uses and prints the same hashes, in the same line shapes. It
 * judges nothing itself: cr_probe_compare.py sets its output against a host
 * run, and a target passes where its hashes equal a run the host has already
 * compared with MPFR (cr_probe_core.h says why that is enough).
 *
 * WHAT IT PRINTS, per function:
 *   <fn> wc block <k>: hash cr .. cr-nan-canonical .. libm .. inputs ..
 *   <fn> wc: offered <n> | hash cr .. cr-nan-canonical .. libm .. inputs ..
 *   the same for `random`, and
 *   <fn> special (<a>, <b>) cr <bits>
 * `libm` is THIS target's C library -- a negative fixture: its hash must
 * differ from the host's CORE-MATH hash, or the comparison could not have seen
 * a substitute.
 *
 * INPUTS. The random population is drawn here, by the core, exactly as on the
 * host. The hard cases come from a platform hook, because targets differ in
 * how a file reaches them:
 *   semihosting (Arm, RISC-V under QEMU)  `<CR_MCU_BIN_DIR>/<fn>.bin`, the
 *       host's --emit-bin output, read whole;
 *   hosted (CR_MCU_HOSTED: a release row, scripts/release/core_math_probe.py)  the same
 *       files, from the directory named by the first argument;
 *   ESP-IDF (Xtensa under Espressif QEMU)  a shard in a flash partition, which
 *       starts at some block and is compared on its blocks only.
 * A shard that does not start at block 0 prints its section line as
 * `wc[shard]`, so its partial totals are never set against the host's whole.
 *
 * Configured at compile time, since a bare-metal program has no argv:
 *   CR_MCU_SAMPLES   the random population (default 1000000, as the host)
 *   CR_MCU_BIN_DIR   semihosting only: where the .bin files are
 *
 * Built with -ffp-contract=off like every other front end: the draws must be
 * the host's to the bit.
 *
 * HOSTED, it is `cr_probe_mcu BIN_DIR [ONLY]`: ONLY is a comma-separated
 * subset of the functions, as cr_probe_mcu_main takes it.
 */
#ifdef CR_MCU_HOSTED
#define _POSIX_C_SOURCE 200809L /* clock_gettime */
#endif
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "cr_probe_core.h"

#ifndef CR_MCU_SAMPLES
#define CR_MCU_SAMPLES 1000000L
#endif

/* EMULATED SOFT-FLOAT IS SLOW, so two bounds, both reported in the output and
   neither weakening a verdict:
   CR_MCU_MAX_BLOCKS   stop each section after this many blocks (default: none).
                       A run that stops early is compared on the blocks it ran,
                       and its section total is labelled partial.
   CR_MCU_LIBM_BLOCKS  evaluate this target's libm -- the negative fixture --
                       only in each section's first N blocks (default: all).
                       Past them the libm hash prints as 0, which the
                       comparator reads as "not evaluated", never as a
                       result. */
#ifndef CR_MCU_MAX_BLOCKS
#define CR_MCU_MAX_BLOCKS (-1L)
#endif
/* CR_MCU_DUMP  print the first N inputs and results of each section, as
                `<fn> <sec> dump <i>: <a> <b> <cr>` in hex bits -- the same
                lines cr_probe.c --dump prints, so the first input on which a
                target and the host part is found by a diff rather than
                guessed from a hash. Diagnostic only; 0 by default. */
#ifndef CR_MCU_DUMP
#define CR_MCU_DUMP 0L
#endif
#ifndef CR_MCU_LIBM_BLOCKS
#define CR_MCU_LIBM_BLOCKS (-1L)
#endif

/* ---- output: every byte through one writer ------------------------------ */
/* The log is read back over a serial link, which can drop or damage a line
   and say nothing. So every byte the probe prints passes through out(), which
   counts the lines and folds the bytes into an FNV-1a 64 hash, and the last
   line states both: cr_probe_compare.py recomputes them from the capture and
   tells a damaged capture from a wrong result. The trailer itself is outside
   the count and the hash. */
static uint64_t out_hash = 0xcbf29ce484222325ull;
static long out_lines;

static void out(const char *s)
{
    for (const char *p = s; *p; p++) {
        out_hash = (out_hash ^ (uint8_t)*p) * 0x100000001b3ull;
        if (*p == '\n') out_lines++;
    }
    FILE *con = stdout;
    fputs (s, con); /* the one direct write; spelled apart from the calls below */
}

/* ---- output: hex without relying on the target printf's %llx ------------ */
static void put_hex(uint64_t v)
{
    char buf[17];
    for (int i = 15; i >= 0; i--) {
        buf[i] = "0123456789abcdef"[v & 15];
        v >>= 4;
    }
    buf[16] = '\0';
    out(buf);
}

static void put_long(long v)
{
    char buf[24];
    int i = 23;
    int neg = v < 0;
    unsigned long u = neg ? 0ul - (unsigned long)v : (unsigned long)v;
    buf[i] = '\0';
    do {
        buf[--i] = (char)('0' + u % 10);
        u /= 10;
    } while (u);
    if (neg) buf[--i] = '-';
    out(buf + i);
}

static void put_hashes(const struct cr_hashes *h)
{
    out("hash cr ");
    put_hex(h->cr);
    out(" cr-nan-canonical ");
    put_hex(h->cr_canon);
    out(" libm ");
    put_hex(h->libm);
    out(" inputs ");
    put_hex(h->in);
    out("\n");
}

static void block_line(const struct cr_func *f, const char *sec, long k,
                       const struct cr_hashes *h)
{
    out(f->name);
    out(" ");
    out(sec);
    out(" block ");
    put_long(k);
    out(": ");
    put_hashes(h);
}

/* ---- input hooks --------------------------------------------------------- */
/* Open `fn`'s hard cases; 1 if there are any, 0 if this target has none.
   `*first_block` is the block the records start at (0 for a whole file). */
int cr_mcu_input_open(const struct cr_func *f, long *first_block);
/* the next record; 1 while there is one */
int cr_mcu_input_next(const struct cr_func *f, double *a, double *b);
void cr_mcu_input_close(void);
/* 1 if this run draws the random population and prints the special table.
   A target that takes its hard cases in several shards does those once. */
int cr_mcu_want_random(void);

#if defined(CR_MCU_SEMIHOST) || defined(CR_MCU_HOSTED)
#ifdef CR_MCU_SEMIHOST
#ifndef CR_MCU_BIN_DIR
#error "CR_MCU_SEMIHOST needs CR_MCU_BIN_DIR"
#endif
static const char *cr_mcu_bin_dir = CR_MCU_BIN_DIR;
#else
static const char *cr_mcu_bin_dir; /* main's first argument */
#endif
static FILE *in_file;

int cr_mcu_input_open(const struct cr_func *f, long *first_block)
{
    char path[4096];
    snprintf(path, sizeof path, "%s/%s.bin", cr_mcu_bin_dir, f->name);
    in_file = fopen(path, "rb");
    *first_block = 0;
    return in_file != NULL;
}

static int get_le(double *d)
{
    unsigned char b[8];
    if (fread(b, 1, 8, in_file) != 8) return 0;
    uint64_t u = 0;
    for (int i = 7; i >= 0; i--) u = (u << 8) | b[i];
    *d = cr_from_bits(u);
    return 1;
}

int cr_mcu_input_next(const struct cr_func *f, double *a, double *b)
{
    *b = 0.0;
    if (!get_le(a)) return 0;
    return f->arity == 1 || get_le(b);
}

void cr_mcu_input_close(void)
{
    if (in_file) fclose(in_file);
    in_file = NULL;
}

int cr_mcu_want_random(void) { return 1; }
#endif

/* ---- one section ---------------------------------------------------------- */
static double libm_or_nan(const struct cr_func *f, double a, double b)
{
    if (f->arity == 1 ? !f->lm1 : !f->lm2) return cr_from_bits(0x7ff8dead00000000ull);
    return cr_call_libm(f, a, b);
}

/* the first block number this section offered, so the bounds count from it */
static long first_block_of_section;
static int libm_skipped;

/* 0 when the section has reached CR_MCU_MAX_BLOCKS */
static int add(struct cr_section *s, const struct cr_func *f, const char *sec, double a,
               double b)
{
    struct cr_hashes closed;
    long k = s->n / CR_BLOCK - first_block_of_section;
    if (CR_MCU_MAX_BLOCKS >= 0 && k >= CR_MCU_MAX_BLOCKS) return 0;
    double cr = cr_call(f, a, b);
    if (s->n - first_block_of_section * CR_BLOCK < CR_MCU_DUMP) {
        out(f->name);
        out(" ");
        out(sec);
        out(" dump ");
        put_long(s->n);
        out(": ");
        put_hex(cr_bits(a));
        out(" ");
        put_hex(cr_bits(b));
        out(" ");
        put_hex(cr_bits(cr));
        out("\n");
    }
    int want_libm = CR_MCU_LIBM_BLOCKS < 0 || k < CR_MCU_LIBM_BLOCKS;
    double lm = want_libm ? libm_or_nan(f, a, b) : 0.0;
    if (!want_libm) libm_skipped = 1;
    if (cr_section_add(s, f, a, b, cr, lm, &closed)) {
        if (!want_libm) closed.libm = 0;
        block_line(f, sec, (s->n - 1) / CR_BLOCK, &closed);
    }
    return 1;
}

static void finish(struct cr_section *s, const struct cr_func *f, const char *sec,
                   const char *label, int stopped)
{
    struct cr_hashes closed;
    if (cr_section_flush(s, &closed)) {
        long k = (s->n - 1) / CR_BLOCK - first_block_of_section;
        if (CR_MCU_LIBM_BLOCKS >= 0 && k >= CR_MCU_LIBM_BLOCKS) closed.libm = 0;
        block_line(f, sec, (s->n - 1) / CR_BLOCK, &closed);
    }
    out(f->name);
    out(" ");
    out(label);
    if (stopped) out("[partial]");
    out(": offered ");
    put_long(s->n);
    out(" | ");
    if (libm_skipped) s->all.libm = 0;
    put_hashes(&s->all);
    fflush(stdout);
}

static void run_wc(const struct cr_func *f)
{
    long first = 0;
    if (!cr_mcu_input_open(f, &first)) {
        out(f->name);
        out(" wc: no inputs on this target\n");
        return;
    }
    struct cr_section s;
    cr_section_init(&s);
    s.n = first * CR_BLOCK; /* block numbers are the host's */
    first_block_of_section = first;
    libm_skipped = 0;
    double a, b;
    int stopped = 0;
    while (cr_mcu_input_next(f, &a, &b))
        if (!add(&s, f, "wc", a, b)) { stopped = 1; break; }
    cr_mcu_input_close();
    /* a shard's blocks carry the host's numbering; its total is partial, and
       is labelled so the comparator never sets it against the host's whole */
    finish(&s, f, "wc", first == 0 ? "wc" : "wc[shard]", stopped);
}

static void run_random(const struct cr_func *f)
{
    struct cr_section s;
    struct cr_rng rng;
    cr_section_init(&s);
    cr_rng_init(&rng);
    first_block_of_section = 0;
    libm_skipped = 0;
    int stopped = 0;
    for (long i = 0; i < CR_MCU_SAMPLES; i++) {
        double a, b;
        cr_draw(f, &rng, i, &a, &b);
        if (!add(&s, f, "random", a, b)) { stopped = 1; break; }
    }
    finish(&s, f, "random", "random", stopped);
}

static void run_special(const struct cr_func *f)
{
    const uint64_t *v = f->arity == 1 ? cr_special1 : cr_special2;
    int n = f->arity == 1 ? cr_nspecial1 : cr_nspecial2;
    for (int i = 0; i < n; i++) {
        for (int j = 0; j < (f->arity == 1 ? 1 : n); j++) {
            double a = cr_from_bits(v[i]);
            double b = f->arity == 1 ? 0.0 : cr_from_bits(v[j]);
            out(f->name);
            out(" special (");
            put_hex(cr_bits(a));
            out(", ");
            put_hex(cr_bits(b));
            out(") cr ");
            put_hex(cr_bits(cr_call(f, a, b)));
            out("\n");
        }
    }
}

/* this target's libc fma over the core's triples; see cr_probe_core.h */
static void fma_section(void)
{
    struct cr_rng rng;
    cr_rng_init(&rng);
    uint64_t h = CR_FNV_INIT, hin = CR_FNV_INIT;
    for (long i = 0; i < CR_FMA_SAMPLES; i++) {
        double a, b, c;
        cr_fma_draw(&rng, i, &a, &b, &c);
        cr_fnv(&hin, a);
        cr_fnv(&hin, b);
        cr_fnv(&hin, c);
        cr_fnv(&h, fma(a, b, c));
    }
    out("libc fma: offered ");
    put_long(CR_FMA_SAMPLES);
    out(" | hash fma ");
    put_hex(h);
    out(" inputs ");
    put_hex(hin);
    out("\n");
    fflush(stdout);
}

/* this target's + - * / over the core's pairs; see cr_probe_core.h */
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
    out("arith: offered ");
    put_long(CR_ARITH_SAMPLES);
    out(" | hash");
    for (int k = 0; k < CR_ARITH_OPS; k++) {
        out(" ");
        out(cr_arith_names[k]);
        out(" ");
        put_hex(h[k]);
    }
    out(" inputs ");
    put_hex(hin);
    out("\n");
    fflush(stdout);
}

/* this target's libm, for the functions CORE-MATH calls; cr_probe_core.h */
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
    out("libm: offered ");
    put_long(CR_LIBM_SAMPLES);
    out(" | hash");
    for (int k = 0; k < CR_LIBM_OPS; k++) {
        out(" ");
        out(cr_libm_names[k]);
        out(" ");
        put_hex(h[k]);
    }
    out(" inputs ");
    put_hex(hin);
    out("\n");
    fflush(stdout);
}

/* ---- identity ------------------------------------------------------------ */
/* A log handed back by someone else must say which binary wrote it. The
   driver passes these as string literals; a build that does not says so. */
#ifndef CR_PROBE_COMMIT
#define CR_PROBE_COMMIT "unstated"
#endif
#ifndef CR_CM_PIN
#define CR_CM_PIN "unstated"
#endif
#ifndef CR_TARGET
#define CR_TARGET "unstated"
#endif
#ifndef CR_VARIANT
#define CR_VARIANT "unstated"
#endif
#ifdef __VERSION__
#define CR_COMPILER __VERSION__
#else
#define CR_COMPILER "unstated"
#endif

/* ---- platform: clock and memory ----------------------------------------- */
/* Milliseconds since an arbitrary start, or -1 if this platform has no clock.
   UNDER EMULATION THIS IS THE HOST'S WALL TIME, not the board's: it says how
   long the run took here, and nothing about how fast the chip is. */
long cr_mcu_now_ms(void);
/* what the clock is, for the log */
const char *cr_mcu_clock_name(void);
/* called first, before any work: e.g. paint the stack */
void cr_mcu_mem_begin(void);
/* peak stack use and its size, and peak heap use, in bytes; `*note` says what
   the heap figure covers. 0 if this platform cannot tell. */
int cr_mcu_mem_report(long *stack_peak, long *stack_size, long *heap_peak, const char **note);

#ifdef CR_MCU_SEMIHOST
#include <semihost.h>

/* SYS_CLOCK: centiseconds since the program started, by the host's clock */
long cr_mcu_now_ms(void)
{
    int cs = sys_semihost_clock();
    return cs < 0 ? -1 : (long)cs * 10;
}

const char *cr_mcu_clock_name(void) { return "semihosting SYS_CLOCK (the debug host's clock)"; }

/* picolibc's linker script: the stack runs down from __stack, and the driver
   sizes it with --defsym=__stack_size. Everything below this frame is painted
   with a pattern at the start, and the deepest word not carrying it at
   the end is the peak. */
extern char __stack[];
extern char __stack_size[];
#define CR_PAINT 0xc0def00du
static volatile uint32_t *paint_lo, *paint_hi;

void cr_mcu_mem_begin(void)
{
    char here;
    uintptr_t bottom = (uintptr_t)__stack - (uintptr_t)__stack_size;
    paint_lo = (volatile uint32_t *)((bottom + 3u) & ~(uintptr_t)3u);
    /* a margin under this frame, which painting must not reach */
    paint_hi = (volatile uint32_t *)(((uintptr_t)&here - 256u) & ~(uintptr_t)3u);
    for (volatile uint32_t *p = paint_lo; p < paint_hi; p++) *p = CR_PAINT;
}

int cr_mcu_mem_report(long *stack_peak, long *stack_size, long *heap_peak, const char **note)
{
    volatile uint32_t *p = paint_lo;
    while (p < paint_hi && *p == CR_PAINT) p++;
    *stack_peak = (long)((uintptr_t)__stack - (uintptr_t)p);
    *stack_size = (long)(uintptr_t)__stack_size;
    *heap_peak = 0;
    *note = "the probe and CORE-MATH allocate nothing";
    return 1;
}
#endif

#ifdef CR_MCU_HOSTED
#include <time.h>

long cr_mcu_now_ms(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return -1;
    return (long)ts.tv_sec * 1000L + (long)(ts.tv_nsec / 1000000L);
}

const char *cr_mcu_clock_name(void) { return "CLOCK_MONOTONIC (this host's)"; }

void cr_mcu_mem_begin(void) {}

/* a hosted process's stack and heap are the operating system's to size; the
   probe reports neither rather than guess */
int cr_mcu_mem_report(long *stack_peak, long *stack_size, long *heap_peak, const char **note)
{
    (void)stack_peak;
    (void)stack_size;
    (void)heap_peak;
    (void)note;
    return 0;
}
#endif

static void put_ms(long ms)
{
    put_long(ms);
    out(" ms");
}

/* Every function this build compiled, or only `only` (comma-separated) */
int cr_probe_mcu_main(const char *only)
{
    cr_mcu_mem_begin();
    long t_start = cr_mcu_now_ms();
    out("cr_probe_mcu: ");
    put_long(cr_nfuncs);
    out(" functions, samples ");
    put_long(CR_MCU_SAMPLES);
    out("\n");
    out("cr_probe_mcu: probe " CR_PROBE_COMMIT " core-math " CR_CM_PIN " target " CR_TARGET
        " variant " CR_VARIANT "\n");
    out("cr_probe_mcu: compiler " CR_COMPILER "\n");
    out("cr_probe_mcu: clock ");
    out(cr_mcu_clock_name());
    out("\n");
    {
        /* before any function: sin's 128-bit conversion goes through this path */
        uint64_t got = 0, want = 0;
        int k = cr_u128_selftest(&got, &want);
        if (k == 0) out("u128: selftest ok\n");
        else if (k < 0) out("u128: no 128-bit integer type\n");
        else {
            out("u128: selftest FAILED case ");
            put_long(k);
            out(" got ");
            put_hex(got);
            out(" want ");
            put_hex(want);
            out("\n");
        }
    }
    fma_section();
    arith_section();
    libm_section();
    for (int i = 0; i < cr_nfuncs; i++) {
        const struct cr_func *f = &cr_funcs[i];
        if (only) {
            const char *p = strstr(only, f->name);
            size_t n = strlen(f->name);
            if (!p || (p != only && p[-1] != ',') || (p[n] != '\0' && p[n] != ',')) continue;
        }
        out(f->name);
        out(" compiled\n");
        long t_fn = cr_mcu_now_ms();
        run_wc(f);
        if (cr_mcu_want_random()) {
            run_random(f);
            run_special(f);
        }
        if (t_fn >= 0) {
            out(f->name);
            out(" time: ");
            put_ms(cr_mcu_now_ms() - t_fn);
            out("\n");
        }
        fflush(stdout);
    }

    out("cr_probe_mcu: runtime ");
    if (t_start >= 0) put_ms(cr_mcu_now_ms() - t_start);
    else out("unknown (no clock)");
    out("\n");
    long stack_peak, stack_size, heap_peak;
    const char *note;
    if (cr_mcu_mem_report(&stack_peak, &stack_size, &heap_peak, &note)) {
        out("cr_probe_mcu: memory stack-peak ");
        put_long(stack_peak);
        out(" of ");
        put_long(stack_size);
        out(" bytes, heap-peak ");
        put_long(heap_peak);
        out(" bytes (");
        out(note);
        out(")\n");
    } else {
        out("cr_probe_mcu: memory unknown on this platform\n");
    }

    /* the trailer: what everything above hashed to, itself outside the hash */
    uint64_t h = out_hash;
    long n = out_lines;
    out("cr_probe_mcu: done lines ");
    put_long(n);
    out(" fnv1a64 ");
    put_hex(h);
    out("\n");
    fflush(stdout);
    return 0;
}

#ifdef CR_MCU_SEMIHOST
int main(void) { return cr_probe_mcu_main(0); }
#endif

#ifdef CR_MCU_HOSTED
int main(int argc, char **argv)
{
    if (argc < 2 || argc > 3) {
        fprintf(stderr, "usage: %s BIN_DIR [ONLY]\n", argv[0]);
        return 2;
    }
    cr_mcu_bin_dir = argv[1];
    return cr_probe_mcu_main(argc == 3 ? argv[2] : 0);
}
#endif
