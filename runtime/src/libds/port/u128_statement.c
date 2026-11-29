/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * u128_statement.c — a row's statement about its 128-bit integer, refused when
 * it is false (libds.build's `u128` param).
 *
 * libds.build compiles this with the row's compiler and exactly the
 * `u128_lang` CORE-MATH's wide functions are compiled with, and with
 * DS_U128_<statement> defined. So it sees what those compiles see: whether the
 * compiler has a 128-bit integer (__SIZEOF_INT128__), whether the portable
 * layer's prelude is force-included (CR_PORTABLE_U128), and whether the
 * compiler is clang, the only one that builds the layer
 * (vendor/core-math-u128/README.md). The archive reads the object, so no build
 * of libds.a makes the choice silently.
 *
 * Valid C and C++: a `none` or `forced` row compiles it as the layer is
 * compiled, as C++. It defines nothing. In port/, which no glob compiles: built
 * without a statement it refuses, as it must.
 */

#if defined(DS_U128_native) + defined(DS_U128_none) + defined(DS_U128_forced) != 1
#error "libds u128: the row's u128 is none of native, none and forced"
#endif

#if defined(DS_U128_native)
#  if !defined(__SIZEOF_INT128__)
#    error "libds u128: the row states native, but its compiler has no 128-bit integer; it states none"
#  endif
#  if defined(CR_PORTABLE_U128) || defined(__cplusplus)
#    error "libds u128: the row states native, but its u128_lang builds the portable layer; native's is -std=gnu11"
#  endif
#else
#  if !defined(CR_PORTABLE_U128)
#    error "libds u128: the row states none or forced, but its u128_lang does not force-include cr_u128_prelude.h"
#  endif
#  if !defined(__clang__)
#    error "libds u128: the portable layer builds with clang only, and the row's cc is not clang"
#  endif
#  if defined(DS_U128_none) && defined(__SIZEOF_INT128__)
#    error "libds u128: the row states none, but its compiler has a 128-bit integer; it states native, or forced for a test row"
#  endif
#  if defined(DS_U128_forced) && !defined(__SIZEOF_INT128__)
#    error "libds u128: the row states forced, but its compiler has no 128-bit integer; it states none"
#  endif
#endif

typedef int ds_u128_statement_holds;
