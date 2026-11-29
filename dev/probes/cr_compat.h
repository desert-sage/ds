/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * cr_compat.h — force-included (-include) into each CORE-MATH source on the
 * emulated microcontroller targets, and nowhere else. Each shim below exists
 * because CORE-MATH at the pin does NOT COMPILE on that target without it, and
 * each announces itself with a `#pragma message` beginning `cr-compat:`, which
 * cr_probe_emu.py collects into its report. A shim is a finding about
 * adopting CORE-MATH, not a quiet fix: a vendored build would need the same.
 *
 * 1. <fenv.h> WITHOUT THE ROUNDING MODES OR EXCEPTIONS. picolibc, on a target
 *    with no FPU, declares fegetround and friends but defines only
 *    FE_TONEAREST, and CORE-MATH uses FE_DOWNWARD, FE_UPWARD, FE_TOWARDZERO,
 *    FE_UNDERFLOW, FE_INEXACT, FE_DIVBYZERO and FE_INVALID unconditionally.
 *    The rounding modes are given values fegetround never returns there (a
 *    soft-float target has one rounding mode), so CORE-MATH's switches take
 *    their round-to-nearest arm, which is the only mode such a target has. The
 *    exceptions are 0, so raising or testing one does nothing, which is what
 *    a target without exception flags does anyway.
 *
 * 2. ARMv8-M IS NOT ARMv8-A. Ten CORE-MATH files select `frintn %d0, %d1`, a
 *    double-precision instruction, whenever __ARM_ARCH >= 8. That holds for
 *    AArch64 and ARMv8-A; ARMv8-M.main (the Cortex-M33) is architecture 8 too
 *    and has at most a single-precision FPU, so the assembler rejects it.
 *    Stating architecture 7 here makes CORE-MATH take its own portable C
 *    rounding path, the one every non-Arm-v8 target already uses. The right fix
 *    is upstream's (test for A-profile and a double FPU, not the architecture
 *    number), and is reported as a CORE-MATH defect.
 */
#ifndef CR_COMPAT_H
#define CR_COMPAT_H

#include <fenv.h>

#ifndef FE_DOWNWARD
#define FE_DOWNWARD 0x100000
#pragma message("cr-compat: FE_DOWNWARD undefined by this libc; defined as an unused mode")
#endif
#ifndef FE_UPWARD
#define FE_UPWARD 0x200000
#pragma message("cr-compat: FE_UPWARD undefined by this libc; defined as an unused mode")
#endif
#ifndef FE_TOWARDZERO
#define FE_TOWARDZERO 0x300000
#pragma message("cr-compat: FE_TOWARDZERO undefined by this libc; defined as an unused mode")
#endif
#ifndef FE_UNDERFLOW
#define FE_UNDERFLOW 0
#pragma message("cr-compat: FE_UNDERFLOW undefined by this libc; defined as 0")
#endif
#ifndef FE_OVERFLOW
#define FE_OVERFLOW 0
#pragma message("cr-compat: FE_OVERFLOW undefined by this libc; defined as 0")
#endif
#ifndef FE_INEXACT
#define FE_INEXACT 0
#pragma message("cr-compat: FE_INEXACT undefined by this libc; defined as 0")
#endif
#ifndef FE_DIVBYZERO
#define FE_DIVBYZERO 0
#pragma message("cr-compat: FE_DIVBYZERO undefined by this libc; defined as 0")
#endif
#ifndef FE_INVALID
#define FE_INVALID 0
#pragma message("cr-compat: FE_INVALID undefined by this libc; defined as 0")
#endif

#if defined(__ARM_ARCH) && __ARM_ARCH >= 8 && defined(__ARM_ARCH_PROFILE) && \
    __ARM_ARCH_PROFILE == 'M'
#undef __ARM_ARCH
#define __ARM_ARCH 7
#pragma message("cr-compat: ARMv8-M -- __ARM_ARCH stated as 7 so CORE-MATH does not emit frintn")
#endif

#endif
