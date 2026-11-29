/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * cr_u128_prelude.h -- force-included (-include) ahead of every CORE-MATH
 * file built with the portable 128-bit type. DS-authored; not part of
 * CORE-MATH.
 *
 * The files are compiled as C++ so that cr_u128's operators can stand in for
 * the built-in 128-bit arithmetic. This prelude does the three things that
 * needs, without touching their text beyond the gates the modified copies
 * carry:
 *
 * 1. `u128` names cr_u128. Every file that declares the type -- sin.c,
 *    cos.c, tan.c, atan2's tint.h, and the dint.h / qint.h of log,
 *    log10 and pow -- carries a two-line gate on CR_PORTABLE_U128 around its
 *    own typedef. (dint.h's and qint.h's `#ifndef UINT128_T` is no help: it
 *    wraps their whole 128-bit helper block, not just the typedef.)
 * 2. The entry points keep C linkage: a function first declared
 *    extern "C" keeps it at its later definition, so declaring them here is
 *    enough and the definitions are unchanged.
 * 3. CR_PORTABLE_U128 is defined, which is what the gates test.
 */
#ifndef CR_U128_PRELUDE_H
#define CR_U128_PRELUDE_H

#ifndef __cplusplus
#error "cr_u128_prelude.h: compile the CORE-MATH files as C++ (-x c++)"
#endif

#include "cr_u128.hpp"

#define CR_PORTABLE_U128 1
typedef cr_u128 u128;

extern "C" {
double cr_log(double);
double cr_log10(double);
double cr_sin(double);
double cr_cos(double);
double cr_tan(double);
double cr_atan2(double, double);
double cr_pow(double, double);
}

#endif
