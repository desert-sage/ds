/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/* The bits-to-double census's negative fixture: one site of each kind the
 * census reads, declared nowhere, which every census run must report. It is
 * compiled with the archive's own C flags and is in no archive. */
#include <math.h>
#include <stdint.h>
#include <string.h>

#include "b2d_planted.pb-c.h"
#include "libds.h"

union ds_b2d_planted_word {
    int64_t i;
    double  f;
};

/* A record whose `void *` member the census watches (PLANTED_MEMBER), as an
 * entry watches a member whose readers it speaks for. */
struct ds_b2d_planted_box {
    void *v;
};

double ds_b2d_planted_copy(uint64_t bits);
void ds_b2d_planted_store(union ds_b2d_planted_word *w, int64_t i);
double ds_b2d_planted_read(const union ds_b2d_planted_word *w);
double ds_b2d_planted_cast(const uint64_t *bits);
double ds_b2d_planted_external(void);
double ds_b2d_planted_call(void);
double ds_b2d_planted_nan(void);
double ds_b2d_planted_nans(void);
double ds_b2d_planted_wire(const Ds__V1__B2dPlanted *m);
void ds_b2d_planted_host_store(ds_slot_value_t *v, int64_t i);
double ds_b2d_planted_host_read(const ds_slot_value_t *v);
double ds_b2d_planted_host_member(const ds_slot_desc_t *d);
double ds_b2d_planted_store_word(uint64_t bits);
double ds_b2d_planted_store_bytes(unsigned char b);
void ds_b2d_planted_sink(void *p);
void ds_b2d_planted_peek(const void *p);
void ds_b2d_planted_sink_out(void *p);
double ds_b2d_planted_void_copy(uint64_t bits);
double ds_b2d_planted_void_handed(void);
double ds_b2d_planted_void_out(void);
double ds_b2d_planted_void_const(void);
double ds_b2d_planted_void_bytes(unsigned char b);
double ds_b2d_planted_void_view(uint64_t bits);
void ds_b2d_planted_member_copy(struct ds_b2d_planted_box *b, uint64_t bits);
void ds_b2d_planted_member_store(struct ds_b2d_planted_box *b, uint64_t bits);
void ds_b2d_planted_member_offset(struct ds_b2d_planted_box *b, uint64_t bits);
void ds_b2d_planted_member_handed(struct ds_b2d_planted_box *b);

double ds_b2d_planted_copy(uint64_t bits)
{
    double d;
    memcpy(&d, &bits, sizeof d);
    return d;
}

void ds_b2d_planted_store(union ds_b2d_planted_word *w, int64_t i)
{
    w->i = i;
}

double ds_b2d_planted_read(const union ds_b2d_planted_word *w)
{
    return w->f;
}

double ds_b2d_planted_cast(const uint64_t *bits)
{
    return *(const double *) bits;
}

double ds_b2d_planted_call(void)
{
    return ds_b2d_planted_external();
}

double ds_b2d_planted_nan(void)
{
    return NAN;
}

double ds_b2d_planted_nans(void)
{
    return __builtin_nans("");
}

double ds_b2d_planted_wire(const Ds__V1__B2dPlanted *m)
{
    return m->planted_val;
}

void ds_b2d_planted_host_store(ds_slot_value_t *v, int64_t i)
{
    v->v.i = i;
}

double ds_b2d_planted_host_read(const ds_slot_value_t *v)
{
    return v->v.f;
}

double ds_b2d_planted_host_member(const ds_slot_desc_t *d)
{
    return d->tolerance;
}

double ds_b2d_planted_store_word(uint64_t bits)
{
    double d;
    *(uint64_t *) &d = bits;
    return d;
}

double ds_b2d_planted_store_bytes(unsigned char b)
{
    double d = 0.0;
    unsigned char *p = (unsigned char *) &d;
    p[0] = b;
    return d;
}

/* Two functions of this unit, so of the closure: one with a parameter that
 * is a pointer to void, one with a pointer to const void. ds_b2d_planted_sink_out
 * is defined nowhere, so it is out of the closure. */
void ds_b2d_planted_sink(void *p)
{
    (void) p;
}

void ds_b2d_planted_peek(const void *p)
{
    (void) p;
}

double ds_b2d_planted_void_copy(uint64_t bits)
{
    double d = 0.0;
    void *v = &d;
    memcpy(v, &bits, sizeof bits);
    return d;
}

double ds_b2d_planted_void_handed(void)
{
    double d = 0.0;
    ds_b2d_planted_sink(&d);
    return d;
}

double ds_b2d_planted_void_out(void)
{
    double d = 0.0;
    void *o = &d;
    ds_b2d_planted_sink_out(o);
    return d;
}

/* A pointer to const void stores nothing: no site here. */
double ds_b2d_planted_void_const(void)
{
    double d = 0.0;
    const void *k = &d;
    ds_b2d_planted_peek(k);
    ds_b2d_planted_peek(&d);
    return d;
}

/* Conversions that pass through an unstored pointer to void: each is the
 * conversion from the address it starts at. */
double ds_b2d_planted_void_bytes(unsigned char b)
{
    double d = 0.0;
    unsigned char *q = (unsigned char *)(void *)&d;
    q[0] = b;
    return d;
}

double ds_b2d_planted_void_view(uint64_t bits)
{
    double *w = (double *)(void *)&bits;
    return *w;
}

/* Writes through a watched member's value: a copy and a store. */
void ds_b2d_planted_member_copy(struct ds_b2d_planted_box *b, uint64_t bits)
{
    memcpy(b->v, &bits, sizeof bits);
}

void ds_b2d_planted_member_store(struct ds_b2d_planted_box *b, uint64_t bits)
{
    *(uint64_t *) b->v = bits;
}

/* The watched member's value followed through an offset, and handed to a
 * function of the unit at a pointer-to-void parameter. */
void ds_b2d_planted_member_offset(struct ds_b2d_planted_box *b, uint64_t bits)
{
    ((uint64_t *) b->v)[1] = bits;
}

void ds_b2d_planted_member_handed(struct ds_b2d_planted_box *b)
{
    ds_b2d_planted_sink(b->v);
}

/* A definition of a function libds.h declares with a floating parameter:
 * the census's E site for the host's value arriving. */
ds_result_t ds_json_new_float(double v, ds_json_t **out)
{
    ds_result_t r;
    memset(&r, 0, sizeof r);
    (void) v;
    (void) out;
    return r;
}
