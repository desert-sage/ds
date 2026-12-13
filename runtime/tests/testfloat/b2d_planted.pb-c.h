/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/* The bits-to-double census's negative fixture's wire message: a struct as a
 * generated `.pb-c.h` declares one, named as protobuf-c names it, whose
 * floating member b2d_planted.c reads (a D site). No proto/ file declares it. */
#ifndef DS_B2D_PLANTED_PB_C_H
#define DS_B2D_PLANTED_PB_C_H

typedef struct Ds__V1__B2dPlanted {
    double planted_val;
} Ds__V1__B2dPlanted;

#endif /* DS_B2D_PLANTED_PB_C_H */
