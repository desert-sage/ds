#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Refuse a NetBSD build host that has drifted from its provisioning record.

    python3 scripts/release/netbsd_preflight.py <stamp>

Runs ON the NetBSD host, placed there by build-unit (`require: "netbsd"`), from
the `[repo] sync`'d checkout — the same way every other step on that machine
runs. It writes `<stamp>` and nothing else; `libds-netbsd-amd64` reads it, so a
drifted host stops the row before the row builds anything.

A host provisioned once drifts more easily than an image rebuilt from a recipe:
nothing re-applies the record.

## The failure this exists for is silent in both directions

  * a MISSING build tool fails late, deep inside a vendor step, with
    `gmake: not found` — a message about a tool, two layers below the fact that
    the machine was never fully provisioned;

  * a PRESENT pkgsrc `re2` or `protobuf-c` does not fail at all. `/usr/pkg/lib`
    is on this platform's default search path, so the tarball links the pkgsrc
    copy, passes its own smoke test and ships. So those two are refused here,
    not merely outranked by a `-L` on the link line;

  * a missing store is silent BY DESIGN — `vendor.store_dir()` treats
    absent as legitimate and falls back to a scratch prefix, so the only symptom
    is that every release run recompiles all four dependencies from source.

## These tuples ARE the record

`NEEDS`, `BANNED`, `STORE`, `COSIGN_VERSION`, `MERCURY_VERSION` /
`MERCURY_GRADE` and `PYTHON` with its pins are the host's record, and the
only one. The host's provisioning runs this check as its last step.

The remedy for a failure here is always the same and is named in the message:
the record is the authority, so bring the machine to it, never the other way
round.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

# Commands that must RESOLVE, not packages that must be installed. `protoc`
# arrives with pkgsrc `protobuf` and `cosign` is a Go build into /usr/local/bin,
# so a package-name check would be wrong for two of the eight and would have to
# special-case both. What the recipe needs is the command.
NEEDS = ("cmake", "curl", "gmake", "pkg-config", "protoc", "python3", "git",
         "cosign", "mmc", "python3.12", "ninja")

# pkgsrc packages that must be ABSENT. See the header — these are the two whose
# presence is invisible rather than loud.
BANNED = ("re2", "protobuf-c")

# The persistent vendor store. Outside any tree the build cleans, so the four
# pinned dependencies compile once and are content-addressed reuses after. On
# /ci, the host's build disk, where `vendor.HOST_CACHE` finds it for a step that
# runs bare, as this row's do.
STORE = "/ci/ds-ci/cache"

# The cosign this host verifies RE2's tarball with. pkgsrc has none, so it is
# built from source at this tag. It is ds-base's pin (`ARG COSIGN_VERSION` in
# runtime/docker/ds-base.Dockerfile), because the BSD row verifies the same
# tarball as every container row; the two are equal.
COSIGN_VERSION = "3.1.3"

# The Mercury this host links its `dsc` with: ds-base's pin, version
# and default grade (`ARG MERCURY_VERSION` / `MERCURY_GRADE` in
# runtime/docker/ds-base.Dockerfile), because the NetBSD `dsc` must be the
# compiler every other row ships, built by the same Mercury. pkgsrc's is
# another version, so it is built from ds-base's srcdist into /usr/local. The
# two are equal.
MERCURY_VERSION = "22.01.8"
MERCURY_GRADE = "hlc.gc"

# The CPython pyds is built and tested with: the pyds wheel, its import gate's
# suite and the row test's corpus run all need it. 3.12 is pyds's floor
# (`requires-python`, the `cp312-abi3` tag), the minor version
# ds-python carries; pkgsrc's `python312` supplies it here, beside the
# `python3` (3.13) the build's own scripts run on.
PYTHON = "python3.12"
PYTHON_MINOR = "3.12"

# ds-python's pinned toolchain (`runtime/docker/ds-python.Dockerfile`), in
# PYTHON's own site-packages, as `pip install --no-deps` puts it there:
# the wheels first, then the sdists that have no NetBSD wheel, built against
# the pinned setuptools and wheel with `--no-build-isolation`. The two lists,
# with `NOT_FROM_PIP`, equal ds-python's.
PIP_WHEELS = (
    "meson==1.12.1", "meson-python==0.22.1", "hatchling==1.32.4",
    "editables==0.6", "pytest==9.1.1", "pytest-asyncio==1.4.0",
    "pytest-timeout==2.4.0", "lark==1.3.1", "protobuf==7.36.2",
    "pybind11==3.1.0", "setuptools==84.2.1", "wheel==0.48.0",
    "iniconfig==2.3.1", "packaging==26.3", "pathspec==1.1.1", "pluggy==1.6.0",
    "pyproject-metadata==0.12.1", "sortedcontainers==2.4.0",
    "trove-classifiers==2026.9.21.13", "typing_extensions==4.16.0",
    "tomlkit==0.15.1", "Pygments==2.21.0")
PIP_SDISTS = ("PyYAML==6.0.3", "msgpack==1.2.3")

# ds-python's pins this host does not take from pip, each with its reason.
NOT_FROM_PIP = {
    "ninja": "PyPI has no NetBSD wheel and its sdist builds through an "
             "unpinned scikit-build-core; pkgsrc `ninja-build` puts the same "
             "version on PATH (NINJA_VERSION), which is what meson runs",
    "hypothesis": "its sdist builds with maturin, a Rust toolchain this host "
                  "does not carry; only the `hypothesis` gate imports it, and "
                  "that gate never runs here",
}

# pkgsrc `ninja-build`'s version: ds-python's `ninja` pin.
NINJA_VERSION = "1.13.2"

_NINJA_VERSION = re.compile(r"^(\d+\.\d+\.\d+)\s*$")


def ninja_version(text: str) -> str | None:
    """The version `ninja --version` reports, or None if it names none."""
    m = _NINJA_VERSION.match(text)
    return m.group(1) if m else None


def freeze(text: str) -> dict[str, str]:
    """`pip list --format=freeze` as {canonical name: version}. Names compare
    as PEP 503 normalises them, so `PyYAML` and `pyyaml` are one."""
    out = {}
    for line in text.splitlines():
        name, sep, version = line.strip().partition("==")
        if sep:
            out[_canonical(name)] = version.strip()
    return out


def _canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def pin_problems(installed: dict[str, str]) -> list[str]:
    """Every pin `installed` does not hold at its version."""
    problems = []
    for pin in PIP_WHEELS + PIP_SDISTS:
        name, _, want = pin.partition("==")
        have = installed.get(_canonical(name))
        if have != want:
            problems.append(f"WRONG {PYTHON} {name} {have or '(not installed)'}, "
                            f"want {want}")
    return problems

_COSIGN_GIT_VERSION = re.compile(r"^GitVersion:\s+v?(\S+)\s*$", re.MULTILINE)
_MERCURY_VERSION = re.compile(r"^Mercury Compiler, version (\S+), on ", re.MULTILINE)


def cosign_version(text: str) -> str | None:
    """The version `cosign version` reports, or None if it names none."""
    m = _COSIGN_GIT_VERSION.search(text)
    return m.group(1) if m else None


def mercury_version(text: str) -> str | None:
    """The version `mmc --version` reports, or None if it names none."""
    m = _MERCURY_VERSION.search(text)
    return m.group(1) if m else None


def _installed_packages() -> set[str]:
    """pkgsrc's view of this machine, as bare names without versions."""
    got = subprocess.run(["/usr/sbin/pkg_info"], capture_output=True, text=True)
    if got.returncode:
        return set()
    return {ln.split()[0].rsplit("-", 1)[0]
            for ln in got.stdout.splitlines() if ln.strip()}


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: netbsd_preflight.py <stamp>", file=sys.stderr)
        return 2

    problems = []
    # `command -v` through the shell, because two of these live outside
    # /usr/pkg/bin and PATH is the only thing that knows where.
    for tool in NEEDS:
        got = subprocess.run(f"command -v {tool}", shell=True,
                             capture_output=True, text=True)
        if got.returncode:
            problems.append(f"MISSING {tool}")

    if "MISSING cosign" not in problems:
        got = subprocess.run("cosign version", shell=True, capture_output=True,
                             text=True)
        have = cosign_version(got.stdout + got.stderr)
        if have != COSIGN_VERSION:
            problems.append(f"WRONG cosign {have or '(no version reported)'}, "
                            f"want {COSIGN_VERSION}")

    if "MISSING mmc" not in problems:
        got = subprocess.run("mmc --version", shell=True, capture_output=True,
                             text=True)
        have = mercury_version(got.stdout + got.stderr)
        if have != MERCURY_VERSION:
            problems.append(f"WRONG mmc {have or '(no version reported)'}, "
                            f"want {MERCURY_VERSION}")
        got = subprocess.run("mmc --output-grade-string", shell=True,
                             capture_output=True, text=True)
        grade = got.stdout.strip()
        if got.returncode or grade != MERCURY_GRADE:
            problems.append(f"WRONG mmc default grade {grade or '(none reported)'}, "
                            f"want {MERCURY_GRADE}")

    if f"MISSING {PYTHON}" not in problems:
        got = subprocess.run([PYTHON, "--version"], capture_output=True, text=True)
        have = got.stdout.strip().removeprefix("Python ")
        if not have.startswith(PYTHON_MINOR + "."):
            problems.append(f"WRONG {PYTHON} {have or '(no version reported)'}, "
                            f"want {PYTHON_MINOR}.x")
        got = subprocess.run([PYTHON, "-m", "pip", "list", "--format=freeze"],
                             capture_output=True, text=True)
        if got.returncode:
            problems.append(f"MISSING {PYTHON} -m pip")
        else:
            problems += pin_problems(freeze(got.stdout))
            got = subprocess.run([PYTHON, "-m", "pip", "check"],
                                 capture_output=True, text=True)
            if got.returncode:
                problems.append(f"BROKEN {PYTHON} pip check: "
                                f"{(got.stdout + got.stderr).strip()}")

    if "MISSING ninja" not in problems:
        got = subprocess.run(["ninja", "--version"], capture_output=True, text=True)
        have = ninja_version(got.stdout)
        if have != NINJA_VERSION:
            problems.append(f"WRONG ninja {have or '(no version reported)'}, "
                            f"want {NINJA_VERSION}")

    installed = _installed_packages()
    problems += [f"BANNED {p} is installed from pkgsrc" for p in BANNED
                 if p in installed]

    if not Path(STORE).is_dir():
        problems.append(f"MISSING-DIR {STORE}")

    if problems:
        print("error: this NetBSD host does not match its provisioning "
              "record:\n  " + "\n  ".join(problems)
              + "\n\nThe record is this file, scripts/release/netbsd_preflight.py. Bring the "
                "machine to it — do not edit these lists to fit the machine.",
              file=sys.stderr)
        return 1

    stamp = Path(argv[0])
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text("netbsd host matches its provisioning record\n",
                     encoding="utf-8")
    print(f"=== netbsd preflight: {len(NEEDS)} tools, {len(BANNED)} exclusions, "
          f"{STORE}, cosign {COSIGN_VERSION}, Mercury {MERCURY_VERSION} "
          f"{MERCURY_GRADE}, {PYTHON} with "
          f"{len(PIP_WHEELS) + len(PIP_SDISTS)} pins, ninja {NINJA_VERSION} ===",
          flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
