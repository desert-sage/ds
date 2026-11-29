/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * misaligned_read.c — the ubsan lane's negative fixture for its alignment
 * check.
 *
 * It reads an int64_t and a double through pointers one byte past 8-aligned
 * storage: misaligned for both types on every target. On ARMv6 such a read
 * through LDRD or VLDR raises SIGBUS; on amd64 it runs. Built with the lane's
 * flags it must abort with UBSan naming a misaligned address. A lane whose
 * flags have lost the check runs it to the end, and the gate fails.
 *
 * Not a test of libds: it links nothing of it, and no suite runs it.
 */
#include <stdint.h>
#include <stdio.h>
#include <string.h>

int main(int argc, char **argv)
{
    (void) argv;
    union {
        uint64_t      align;
        unsigned char b[32];
    } buf;
    /* From argc, so no compiler folds the reads away. */
    memset(buf.b, argc, sizeof buf.b);
    const unsigned char *p = buf.b + 1;
    int64_t i = *(const int64_t *) (const void *) p;
    double  d = *(const double *) (const void *) (p + 8);
    printf("misaligned_read: read %lld and %g, and UBSan did not stop it\n",
           (long long) i, d);
    return 0;
}
