/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * rete/pool.c — fixed-size slab pool.
 */
#include <stdlib.h>
#include <string.h>

#include "libds.h"
#include "ds_alloc.h"
#include "rete/pool.h"

/* The alignment every pooled object starts at: that of the widest scalar a
   pooled object holds, an int64_t, a double or a pointer. The block itself is
   aligned to max_align_t ([IALC.7.1]); object i is at i * obj_size from it, so
   obj_size is rounded up to this, or every second object of an odd stride is
   misaligned. A token is its header and k fact pointers: 4 mod 8 bytes on a
   32-bit target when k is odd, where an int64_t is 8-aligned and ARMv6 traps a
   misaligned LDRD or VLDR. Spelled with offsetof because libds is C99, which
   has neither _Alignof nor max_align_t. */
typedef union {
    int64_t i;
    double  d;
    void   *p;
} pool_widest_t;

struct pool_align_probe {
    char          c;
    pool_widest_t w;
};

#define POOL_ALIGN offsetof(struct pool_align_probe, w)

ds_result_t ds_rete_pool_init(ds_rete_pool_t *pool,
                               size_t          obj_size,
                               uint32_t        cap)
{
    if (!pool || obj_size == 0 || cap == 0)
        return DS_ERR_R(DS_ERR_INVAL, "pool_init: bad args");
    if (obj_size > SIZE_MAX - (POOL_ALIGN - 1))
        return DS_ERR_R(DS_ERR_INVAL, "pool_init: object size overflows");
    obj_size = (obj_size + POOL_ALIGN - 1) / POOL_ALIGN * POOL_ALIGN;

    pool->base = DS_CALLOC(cap, obj_size);
    if (!pool->base)
        return DS_ERR_R(DS_ERR_OOM, "pool_init: object storage");

    pool->free_stack = DS_MALLOC(cap * sizeof(uint32_t));
    if (!pool->free_stack) {
        DS_FREE(pool->base);
        pool->base = NULL;
        return DS_ERR_R(DS_ERR_OOM, "pool_init: free stack");
    }

    pool->obj_size = obj_size;
    pool->cap      = cap;
    for (uint32_t i = 0; i < cap; i++)
        pool->free_stack[i] = i;
    pool->free_top = cap;

    return DS_OK_R;
}

void ds_rete_pool_destroy(ds_rete_pool_t *pool)
{
    if (!pool) return;
    DS_FREE(pool->base);
    DS_FREE(pool->free_stack);
    pool->base       = NULL;
    pool->free_stack = NULL;
    pool->cap        = 0;
    pool->free_top   = 0;
}

void *ds_rete_pool_alloc(ds_rete_pool_t *pool)
{
    if (!pool || pool->free_top == 0) return NULL;
    uint32_t idx = pool->free_stack[--pool->free_top];
    return pool->base + (size_t)idx * pool->obj_size;
}

void ds_rete_pool_free(ds_rete_pool_t *pool, void *ptr)
{
    if (!pool || !ptr) return;
    uint32_t idx = (uint32_t)(((uint8_t *)ptr - pool->base) / pool->obj_size);
    pool->free_stack[pool->free_top++] = idx;
}
