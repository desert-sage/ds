/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * re2_seam.c — the armv6hf row's RE2 seam, run. The armv6hf-libds gate
 * links it against the row's libds.a and the armv6hf set's RE2,
 * Abseil and protobuf-c, and runs it as an ARM1176 under qemu. Exit 0 only when
 * the seam reports RE2 linked and RE2 compiles, matches and captures as
 * [LREG.4.1] and [LREG.5] say. Linked against port/ds_re2_stub.c instead, it
 * must exit 1 naming ds_re2_available(): the gate's negative fixture.
 */
#include <stdbool.h>
#include <stdio.h>
#include <string.h>

#include "ds_re2.h"

static int failed(const char *what)
{
    fprintf(stderr, "re2_seam: %s\n", what);
    return 1;
}

int main(void)
{
    char err[256] = "";
    bool oom = false;
    const char *piece[2];
    size_t len[2];
    const char *name;
    ds_re2_t *re;
    ds_re2_t *folded;

    if (!ds_re2_available())
        return failed("ds_re2_available() is false: this build links no RE2");

    re = ds_re2_compile("(?P<word>[a-z]+)-([0-9]+)", 0, err, sizeof err);
    if (re == NULL)
        return failed(err);
    if (ds_re2_group_count(re) != 2)
        return failed("the pattern does not have two groups");
    name = ds_re2_group_name(re, 1);
    if (name == NULL || strcmp(name, "word") != 0)
        return failed("group 1 is not named `word`");
    if (!ds_re2_match(re, "x abc-42 y", &oom) || oom)
        return failed("`x abc-42 y` does not match");
    if (ds_re2_match(re, "ABC-42", &oom) || oom)
        return failed("`ABC-42` matches without `i`");
    if (!ds_re2_capture(re, "x abc-42 y", piece, len, 2, &oom) || oom)
        return failed("`x abc-42 y` captures nothing");
    if (len[0] != 3 || memcmp(piece[0], "abc", 3) != 0
        || len[1] != 2 || memcmp(piece[1], "42", 2) != 0)
        return failed("the captures are not `abc` and `42`");

    folded = ds_re2_compile("abc", DS_RE2_ICASE, err, sizeof err);
    if (folded == NULL)
        return failed(err);
    if (!ds_re2_match(folded, "xABCx", &oom) || oom)
        return failed("`abc` under `i` does not match `xABCx`");

    if (ds_re2_compile("(", 0, err, sizeof err) != NULL || err[0] == '\0')
        return failed("`(` compiles, or is refused with no text");

    ds_re2_free(folded);
    ds_re2_free(re);
    printf("re2_seam: RE2 linked; compiled, matched, captured and folded case\n");
    return 0;
}
