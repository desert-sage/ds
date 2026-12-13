<!-- SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors -->
<!-- SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later -->

# The Mercury promise ledger

## Sanctioned

| Source | `foreign_proc` | `foreign_decl` | `foreign_code` | `promise_equivalent_solutions` in | `not_thread_safe` |
|---|---|---:|---:|---|---|
| `compiler/mercury/src/dsc.cli.m` | `rcli_3_1_install_exit_hooks`, `rcli_3_1_finished`, `rcli_3_1_writing`, `rcli_3_1_written`, `rcli_3_1_abandon_output` | 1 | 1 | `rcli_3_1_run` | `rcli_3_1_install_exit_hooks`, `rcli_3_1_finished`, `rcli_3_1_writing`, `rcli_3_1_written`, `rcli_3_1_abandon_output` |
| `runtime/mercury/src/ds.chrono.m` | `both_clocks_ns` | 1 | 0 |  |  |
| `runtime/mercury/src/ds.core_math.m` | `exp`, `ln`, `log2`, `log10`, `sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `atan2`, `sinh`, `cosh`, `tanh`, `pow`, `fma` | 1 | 0 |  |  |
| `runtime/mercury/src/ds.float_text.m` | `foreign_canonical`, `foreign_fixed`, `foreign_parse` | 1 | 0 |  |  |
| `runtime/mercury/src/ds.platform.m` | `os_family`, `cpu_arch`, `libc`, `compiler` | 1 | 0 |  |  |
| `runtime/mercury/src/ds.re2.m` | `foreign_compile`, `foreign_matches`, `foreign_capture` | 1 | 0 |  |  |

Every `foreign_proc` is `promise_pure`, `will_not_call_mercury`.
Each the `not_thread_safe` column names is `not_thread_safe`, and every other is `thread_safe`.

## What counts

- `promise_pure`
- `promise_semipure`
- `promise_equivalent_solutions`
- `promise_equivalent_solution_sets`
- `promise_only_solution`
- `promise_only_solution_io`
- `promise_equivalent_clauses`
- `promise declaration`
- `promise_exclusive declaration`
- `promise_exhaustive declaration`
- `promise_exclusive_exhaustive declaration`
- `pragma terminates`
- `user-defined equality`
- `user-defined comparison`
- `pragma foreign_type`
- `pragma foreign_enum`
- `pragma foreign_import_module`
- `impure`
- `semipure`
- `cc_multi`
- `cc_nondet`
- `foreign_proc`
- `foreign_decl`
- `foreign_code`
- `foreign_export`
- `foreign_export_enum`
- `mutable declaration`
- `trace goal`
- `unsafe_ procedure`
- `unsafe module`
