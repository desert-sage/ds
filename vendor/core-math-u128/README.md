<!-- SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors -->
<!-- SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later -->

# CORE-MATH's 128-bit functions, portable to compilers without a 128-bit type

**Provenance.** Everything under `binary64/` is CORE-MATH's, copied at
commit `6b84457310ad90b644b3335af2faa8c7301e1c47` of
<https://gitlab.inria.fr/core-math/core-math> and distributed under its MIT
license (`LICENSE.core-math`), which each file's own header also carries.
Copyright in those files belongs to their CORE-MATH authors, as their
headers state. The DS-authored files are `cr_u128.hpp`, `cr_u128_prelude.h`,
everything under `proof/`, and this README.

A libds row that states `u128` `none` or `forced` compiles the wide functions
from here (`libds.build`'s `u128`). The probes under `dev/probes` build and
validate it (`cr_u128_build.py`, `cr_u128_ops_run.py`, `cr_u128_saw_run.py`,
`cr_u128_inventory.py`), and this is the one copy they read. The `u128-layer`
gate runs the first two on every pull request that touches the layer, in
`ds-armv6hf`, and the `u128` gate builds a `forced` libds from it after each
merge.

## Why it exists

Seven of the CORE-MATH binary64 functions libds compiles compute in 128-bit
integers: `log`, `log10`, `sin`, `cos`, `tan`, `atan2` and `pow`, the
functions `libds.build`'s `CoreMath` table marks `wide`. The layer holds those
seven and nothing else; the `u128-layer` gate refuses a function directory
here that the table does not mark. A 32-bit target's
compiler has no 128-bit integer type: gcc defines `__int128` only on 64-bit
targets, so 32-bit ARM (the Raspberry Pi OS armhf row) has none, and no Xtensa
compiler has one either (esp-gcc has no `__int128`, and esp-clang rejects
`unsigned _BitInt(128)`). On those targets the seven have no build without this
layer. Wherever the compiler has a 128-bit type they build unchanged.

## How it works

The CORE-MATH files are compiled **as C++**, with `u128` naming
`cr_u128` (`cr_u128.hpp`): a two-`uint64_t` class whose operators are the
128-bit operations. Every 128-bit expression in the functions stays exactly
as upstream wrote it; C++ resolves it to an operator. An operation the class
lacks is a compile error, never a silent fallback.
`dev/probes/cr_u128_inventory.py` lists every such operation from clang's
syntax tree.

`cr_u128_prelude.h` is force-included (`-include`) and does three things:
- it defines `u128`;
- it gives the entry points C linkage;
- it defines `CR_PORTABLE_U128`.

## Clang only

**The layer is built with clang, and only clang.** GCC refuses 6 of the 7 functions — `log`, `log10`, `cos`,
`tan`, `atan2`, `pow` — and `dev/probes/cr_u128_gcc_syntax.py` lists all
of its errors, about 2,300. Almost every one is a CORE-MATH constant table
written as C designated initializers in an order C++ requires to follow the
declaration, which GCC enforces and clang does not; the rest are the class
inside an anonymous struct, which GCC refuses. Making GCC accept them would
mean rewriting the tables, so the copies would stop being upstream's code
with named adjustments. esp-clang builds all seven on Xtensa.

## What was modified, and what was not

| File | State |
|---|---|
| `binary64/sin/sin.c`, `cos/cos.c`, `tan/tan.c`, `atan2/tint.h`, `log/dint.h`, `log10/dint.h`, `pow/dint.h`, `pow/qint.h` | **modified**: a DS modification notice after the license, and the `u128` typedef wrapped in `#ifndef CR_PORTABLE_U128 … #endif`; any further change is named in that file's notice and marked `DS:` at the line |
| `binary64/atan2/atan2.c`, `pow/pow.h`, `pow/pow.c` | **modified**: initialised declarations that a `goto` jumps past are split into declaration and assignment, which C++ requires; named in each notice |
| `binary64/log/log.c`, `log10/log10.c` | **unmodified copies**, needed beside the modified headers because a quoted include resolves in the includer's directory |

**Every change beyond the typedef gate is a C-to-C++ adjustment the compiler
demanded**. Each one names the C behaviour it preserves. In the native C build
each is the same code as upstream's; `cr_u128_build.py` checks that as
identical machine code.

Without the prelude, each modified file is inert. It either preprocesses to
exactly the upstream token stream, or it compiles to identical machine code.
The copies were first committed byte-identical to upstream, and the DS
changes arrive in later commits. `git log -p` on this directory is the whole
modification.

## How it is validated

The plan, in short:
1. **Native builds:** bit-identical to upstream.
2. **The class:** each operation proven equal to native 128-bit arithmetic,
   and checked against it on every executed operation (`CR_U128_CHECK`).
3. **The portable build on 64-bit hosts:** bit-identical to the native build
   over every hard case and random input.
4. **Other targets and compilers:** the portable path forced on each.
5. **Xtensa:** the full emulator campaign.
6. **Real ESP32 and ESP32-S3 boards.**

Every check is also shown able to fail.
