/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * planted_libm_conversion.c -- the negative fixture of part 2's refusal of the
 * C library's floating-to-integer conversions ([NDET.1.4]).
 *
 * An object that calls llround. C leaves its result unspecified for an
 * operand out of range or not finite, and the census reads what the compiler
 * emits, so it cannot see the conversion a library function makes. No check
 * judges such a call, and the driver refuses one by name wherever the link
 * uses it. On every run it derives the helper set over the row's libds.a and
 * this object together, and fails unless the classification refuses
 * `llround`. Compiled with -fno-builtin, so the call is the library's and
 * not an instruction the compiler chose; compiled, never linked.
 */
#include <math.h>

long long ds_testfloat_planted_conversion(double x)
{
    return llround(x);
}
