#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""A release row's libds compile, run on the row's own host.

    python3 scripts/release/libds_row.py [--env NAME=VALUE]... <compiler> <compile argv>

release.build builds each release row's `libds.a` from libds.build's units:
one `LibdsRow` per row, every compile placed on the row's host by its
`require`, as the release `dsc` is (`scripts/release/release_dsc.py`). This is that row's
`cc` and `cxx`. Three things a compile line in the graph cannot say, it adds:

* **The pinned headers.** The vendored prefixes are content-addressed paths
  known only on the row's host, in its image (`scripts/vendor/vendor.py`). Every compile
  gets `vendor.cflags()`, the same `-I` set the Makefile build was handed as
  EXTRA_CFLAGS, so a unit including `protobuf-c/protobuf-c.h` or `re2/re2.h`
  finds the pinned copy and no other.
* **The row's hardening, by profile.** The row's `harden` and `harden_cfi`
  cells are the placeholders `@harden@` and `@harden_cfi@`, and they are
  replaced here, in place, by `buildlib.row_hardening()` from the row's
  `DS_ROW_HARDEN` and `DS_ROW_CFI`. The flags keep their one statement
  (`buildlib.HARDEN_PROFILES`), and their position: CORE-MATH's
  `-U_FORTIFY_SOURCE` comes after them. A compile without both
  placeholders is refused, since it would build an object with none.
* **The output's directory.** build-unit does not make it for a remote step,
  and a compiler does not either.
* **The switch that records the flags.** `vendor.record_flags()`, on a
  lineage whose compiler writes no compile switch into DWARF unasked (the
  armv6hf row's clang), so `scripts/release/hardening_check.py` reads libds's
  units as it reads the vendored set's.

`--env` sets a variable before any of that is read: the row's
`DS_ROW_HARDEN`/`DS_ROW_CFI`, and for wasm32 the store and toolchain the
vendored set is found by (`DS_VENDOR_STORE`, `DS_VENDOR_TOOLCHAIN_FILE`, `CC`).
They are the same values the row's tarball step sets, so the prefixes the
compiles include are the ones the tarball folds and links.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402

import buildlib                                                     # noqa: E402

HARDEN = "@harden@"
HARDEN_CFI = "@harden_cfi@"


def parse(argv: list[str]) -> tuple[dict[str, str], list[str]]:
    """The `--env` settings, then the compile command."""
    env: dict[str, str] = {}
    rest = list(argv)
    while rest[:1] == ["--env"]:
        if len(rest) < 2 or "=" not in rest[1]:
            raise SystemExit(f"libds_row: `--env` takes NAME=VALUE, got {rest[1:2]}")
        name, value = rest[1].split("=", 1)
        env[name] = value
        rest = rest[2:]
    if not rest:
        raise SystemExit("libds_row: no compile command")
    return env, rest


def hardened(command: list[str], harden: str, harden_cfi: str) -> list[str]:
    """`command` with the two placeholders replaced by the row's flags.

    Each placeholder must appear exactly once. A compile with neither would
    build an object with no mitigations, and the linker drops CET and BTI from
    the whole program for one such object."""
    for mark in (HARDEN, HARDEN_CFI):
        if command.count(mark) != 1:
            raise SystemExit(f"libds_row: the compile must carry {mark} exactly once, "
                             f"in the place the row's flags go: {command}")
    out: list[str] = []
    for word in command:
        if word == HARDEN:
            out += harden.split()
        elif word == HARDEN_CFI:
            out += harden_cfi.split()
        else:
            out.append(word)
    return out


def out_dir(command: list[str]) -> Path:
    """The directory the compile's `-o` names."""
    if "-o" not in command[:-1]:
        raise SystemExit(f"libds_row: no `-o` in {command}")
    return Path(command[command.index("-o") + 1]).parent


def command_of(argv: list[str]) -> list[str]:
    """The compile `main` runs for ARGV (the `--env`s, then the compile): the
    row's flags in place of the placeholders, and the pinned headers and the
    recording switch after the compiler. The `--env`s are set in this
    process, as `main` sets them. A census that reads a compile's standard
    output runs this itself."""
    env, command = parse(argv)
    os.environ.update(env)
    import vendor                                                   # after --env
    harden, harden_cfi = buildlib.row_hardening()
    command = hardened(command, harden, harden_cfi)
    return [command[0], *vendor.cflags().split(), *vendor.record_flags().split(),
            *command[1:]]


def main(argv: list[str]) -> int:
    command = command_of(argv[1:])
    out_dir(command).mkdir(parents=True, exist_ok=True)
    buildlib.sh(*command)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
