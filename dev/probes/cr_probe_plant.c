/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * cr_probe_plant.c — a planted-wrong exp, the negative fixture of the
 * release's CORE-MATH probe (scripts/release/core_math_probe.py).
 *
 * The shipped archive's own ds_cm_exp, one ulp away from zero on the fixed
 * 1/1024 of inputs cr_perturbed picks (cr_probe_core.c), and right
 * everywhere else. The row front end is built a second time with
 * -Dcr_exp=cr_planted_exp, so it calls this in exp's place, and the
 * comparison must refuse that run's exp. A comparison that passed it would
 * pass a substitute that is wrong one time in a thousand, which is what a
 * miscompiled or substituted function looks like on most inputs.
 */
#include "cr_probe_core.h"

double ds_cm_exp(double x);
double cr_planted_exp(double x);

double cr_planted_exp(double x)
{
    /* b is 0.0 for a one-argument function, as cr_draw and the hard cases
       give it, so the inputs perturbed are the core's own */
    return cr_perturbed(x, 0.0, ds_cm_exp(x));
}
