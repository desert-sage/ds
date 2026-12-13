/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * [RFCS.6.3]: a fact body decodes with its schema's descriptor. A slot's field
 * has the wire type [RDSC.5.8.6] gives its kind in every occurrence, and a body
 * with one of another type is DS_ERR_PARSE. A field written twice takes its last
 * value, and a fact-ref field resolves that value's handle alone.
 *
 * A file of its own for the leak lanes: one body fails after a Json field
 * parsed, and that tree must be freed. Bodies are hand-built, as no conforming
 * writer writes a mistyped or repeated field.
 *
 * PATH PINNED: rfcs/codec.c's decode_body (its wire check, and the resolve loop
 * after the read), through ds_rfcs_decode_fact_body_resolving.
 */
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "libds.h"
#include "engine.h"          /* ds_engine_register_schema */
#include "rfcs/rfcs.h"

static int failures = 0;

#define CHECK(cond, msg)                                                      \
    do {                                                                      \
        if (!(cond)) {                                                        \
            fprintf(stderr, "FAIL: %s (%s:%d)\n", (msg), __FILE__, __LINE__); \
            failures++;                                                       \
        }                                                                     \
    } while (0)

/* Handle 5 names the one fact; any other names no record. `user` stands for
   that fact and is never followed. */
#define KNOWN_HANDLE 5u
static unsigned resolve_calls = 0;
static uint64_t resolved_handle = 0;

static ds_result_t resolve_known(void *user, uint64_t handle, ds_fact_t **out)
{
    resolve_calls++;
    resolved_handle = handle;
    if (handle != KNOWN_HANDLE) {
        *out = NULL;
        return (ds_result_t){ DS_ERR_PARSE, "test: no record has this handle" };
    }
    *out = (ds_fact_t *) user;
    return (ds_result_t){ DS_OK, NULL };
}

static char target_stand_in;

struct fixture {
    ds_engine_t       *e;
    const ds_schema_t *s;
};

/* S: id Int key (f1), n Int? (f2), r Owner (f3), j Json (f4). */
static int fixture_open(struct fixture *f)
{
    memset(f, 0, sizeof *f);
    if (ds_engine_new(NULL, &f->e).status != DS_OK || f->e == NULL) return 0;
    static const ds_slot_desc_t OWNER[1] = {
        { .name = "id", .type = DS_SLOT_TYPE_INT, .identity_role = DS_IDENTITY_KEY },
    };
    const ds_schema_t *owner = NULL;
    if (ds_engine_register_schema(f->e, "Owner", DS_SCHEMA_LIFECYCLE_LOGICAL, 0,
                                  OWNER, 1, &owner).status != DS_OK)
        return 0;
    const ds_slot_desc_t S[4] = {
        { .name = "id", .type = DS_SLOT_TYPE_INT,
          .identity_role = DS_IDENTITY_KEY },
        { .name = "n",  .type = DS_SLOT_TYPE_INT,
          .identity_role = DS_IDENTITY_MUTABLE, .nullable = true },
        { .name = "r",  .type = DS_SLOT_TYPE_SCHEMA, .schema_ref = owner,
          .identity_role = DS_IDENTITY_MUTABLE },
        { .name = "j",  .type = DS_SLOT_TYPE_JSON,
          .identity_role = DS_IDENTITY_MUTABLE },
    };
    return ds_engine_register_schema(f->e, "S", DS_SCHEMA_LIFECYCLE_LOGICAL, 0,
                                     S, 4, &f->s).status == DS_OK;
}

/* Decodes `body` into `v`; frees a decoded Json tree on success, so every case
   leaves nothing for the leak lanes. */
static ds_result_t decode(const struct fixture *f, const uint8_t *body,
                          size_t len, ds_slot_value_t v[4])
{
    char scratch[32];
    uint32_t n = 0;
    resolve_calls = 0;
    resolved_handle = 0;
    memset(v, 0, 4 * sizeof v[0]);
    ds_result_t r = ds_rfcs_decode_fact_body_resolving(
        f->s, body, len, v, 4, scratch, sizeof scratch,
        resolve_known, &target_stand_in, &n);
    if (r.status == DS_OK && v[3].kind == DS_SLOT_JSON && v[3].v.json != NULL) {
        ds_json_free(v[3].v.json);
        v[3].v.json = NULL;
    }
    return r;
}

/* @spec [RFCS.6.3] */
static void test_rfcs_6_3__a_mistyped_field_is_malformed(void)
{
    struct fixture f;
    CHECK(fixture_open(&f), "open the fixture");
    if (f.s == NULL) { ds_engine_free(f.e); return; }
    ds_slot_value_t v[4];

    /* The control: every field of its own wire type. */
    static const uint8_t well[] = {
        0x08, 0x01, 0x10, 0x07, 0x18, KNOWN_HANDLE, 0x22, 0x01, '1'
    };
    CHECK(decode(&f, well, sizeof well, v).status == DS_OK
              && v[1].kind == DS_SLOT_INT && v[1].v.i == 7
              && v[2].kind == DS_SLOT_FACT_REF
              && v[2].v.ref == (ds_fact_t *) &target_stand_in,
          "a body whose fields have their kinds' wire types decodes");

    /* A nullable Int's field as a length-delimited one: neither null nor 0. */
    static const uint8_t int_as_len[] = {
        0x08, 0x01, 0x12, 0x01, 'x', 0x18, KNOWN_HANDLE, 0x22, 0x01, '1'
    };
    CHECK(decode(&f, int_as_len, sizeof int_as_len, v).status == DS_ERR_PARSE,
          "an Int slot's field of wire type 2 is a malformed body");

    /* A non-nullable reference's field as a length-delimited one: no reference
       with no target. */
    static const uint8_t ref_as_len[] = {
        0x08, 0x01, 0x10, 0x07, 0x1A, 0x01, 'x', 0x22, 0x01, '1'
    };
    CHECK(decode(&f, ref_as_len, sizeof ref_as_len, v).status == DS_ERR_PARSE
              && resolve_calls == 0,
          "a fact-ref slot's field of wire type 2 is a malformed body");

    /* Every occurrence is judged, a later one too. */
    static const uint8_t int_then_len[] = {
        0x08, 0x01, 0x10, 0x07, 0x12, 0x01, 'x', 0x18, KNOWN_HANDLE,
        0x22, 0x01, '1'
    };
    CHECK(decode(&f, int_then_len, sizeof int_then_len, v).status == DS_ERR_PARSE,
          "a mistyped occurrence after a well-typed one is a malformed body");

    /* Wire type 5 is no slot kind's: a known slot's field of it refuses, and
       a field no slot reads is passed over, as protobuf passes over one. */
    static const uint8_t int_as_fixed32[] = {
        0x08, 0x01, 0x15, 0, 0, 0, 0, 0x18, KNOWN_HANDLE, 0x22, 0x01, '1'
    };
    CHECK(decode(&f, int_as_fixed32, sizeof int_as_fixed32, v).status
              == DS_ERR_PARSE,
          "an Int slot's field of wire type 5 is a malformed body");
    static const uint8_t unknown_fixed32[] = {
        0x08, 0x01, 0x10, 0x07, 0x18, KNOWN_HANDLE, 0x22, 0x01, '1',
        0x2D, 0, 0, 0, 0
    };
    CHECK(decode(&f, unknown_fixed32, sizeof unknown_fixed32, v).status == DS_OK
              && v[1].kind == DS_SLOT_INT && v[1].v.i == 7,
          "a field of wire type 5 that no slot reads is passed over");

    /* After `j` parsed: the leak lanes judge its tree. */
    static const uint8_t json_then_fixed64[] = {
        0x08, 0x01, 0x10, 0x07, 0x18, KNOWN_HANDLE, 0x22, 0x01, '1',
        0x09, 0, 0, 0, 0, 0, 0, 0, 0
    };
    CHECK(decode(&f, json_then_fixed64, sizeof json_then_fixed64, v).status
              == DS_ERR_PARSE,
          "an Int slot's field of wire type 1 after a Json field parsed");

    ds_engine_free(f.e);
}

/* @spec [RFCS.6.3] */
static void test_rfcs_6_3__a_repeated_field_takes_its_last_value(void)
{
    struct fixture f;
    CHECK(fixture_open(&f), "open the fixture");
    if (f.s == NULL) { ds_engine_free(f.e); return; }
    ds_slot_value_t v[4];

    static const uint8_t int_twice[] = {
        0x08, 0x01, 0x10, 0x07, 0x18, KNOWN_HANDLE, 0x10, 0x09, 0x22, 0x01, '1'
    };
    CHECK(decode(&f, int_twice, sizeof int_twice, v).status == DS_OK
              && v[1].kind == DS_SLOT_INT && v[1].v.i == 9,
          "an Int field written twice is its last value");

    /* The first handle names no record: only the last is resolved. */
    static const uint8_t ref_unknown_then_known[] = {
        0x08, 0x01, 0x10, 0x07, 0x18, 0x06, 0x18, KNOWN_HANDLE, 0x22, 0x01, '1'
    };
    CHECK(decode(&f, ref_unknown_then_known, sizeof ref_unknown_then_known,
                 v).status == DS_OK
              && resolve_calls == 1 && resolved_handle == KNOWN_HANDLE
              && v[2].v.ref == (ds_fact_t *) &target_stand_in,
          "a fact-ref field written twice resolves its last handle alone");

    static const uint8_t ref_known_then_unknown[] = {
        0x08, 0x01, 0x10, 0x07, 0x18, KNOWN_HANDLE, 0x18, 0x06, 0x22, 0x01, '1'
    };
    CHECK(decode(&f, ref_known_then_unknown, sizeof ref_known_then_unknown,
                 v).status == DS_ERR_PARSE
              && resolve_calls == 1 && resolved_handle == 0x06,
          "and its last handle naming no record refuses the body");

    ds_engine_free(f.e);
}

int main(void)
{
    test_rfcs_6_3__a_mistyped_field_is_malformed();
    test_rfcs_6_3__a_repeated_field_takes_its_last_value();
    if (failures) {
        fprintf(stderr, "test_rfcs_6_3_field_wire: %d failure(s)\n", failures);
        return 1;
    }
    printf("test_rfcs_6_3_field_wire: OK\n");
    return 0;
}
