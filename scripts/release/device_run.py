#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Run a cross-built program on a device, from the host that reaches it.

    python3 scripts/release/device_run.py --device ALIAS --dir DIR
            [--put PATH]... [--get PATH]... -- PROGRAM [ARG]...

A device row is cross-compiled in a container like any other row and judged on
the device it ships for. The device builds nothing and holds no checkout, so it
is never a place build-unit puts a step. A step that needs it requires the
device's token (build.ini `[caps]`), runs on the host whose ssh config names
the device, and runs its program there through this script.

What it does, in order:

1. makes `DIR/<run>`, a directory of this run's own on the device;
2. copies each `--put PATH` there, at the same relative path;
3. runs PROGRAM with its arguments in that directory;
4. copies each `--get PATH` back to the same relative path here, whether the
   program passed or not, since a failed run's output is the evidence;
5. removes `DIR/<run>` from the device, on every ending.

The exit status is the program's. If ssh itself fails (255), the device
was not reached, and the script says so rather than pass on a status that
reads as the program's.

`--put` and `--get` paths are relative and stay under the working directory:
an absolute path, or one that climbs out with `..`, is refused before anything
is copied. `DIR` is absolute and is on the device's own disk: a `/tmp` or
`/home` path is refused, as every build and scratch directory on the fleet is
(BUILD-RUNBOOK §4). The device and how it is reached are the ssh config's;
nothing here names a host.
"""
from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
from pathlib import PurePosixPath

SSH = ("ssh", "-o", "BatchMode=yes")
SCP = ("scp", "-q", "-r", "-o", "BatchMode=yes")
# ssh's own status when it cannot reach the host or authenticate.
UNREACHED = 255
REFUSED_DIRS = ("/tmp", "/home", "/var/tmp")


class Refused(ValueError):
    """An argument this script will not act on, said before anything runs."""


def relative(path: str) -> str:
    """`path`, checked to stay under the working directory."""
    p = PurePosixPath(path)
    if p.is_absolute() or ".." in p.parts or not p.parts:
        raise Refused(f"{path!r} is not a relative path under the working directory")
    return str(p)


def device_dir(path: str) -> str:
    """`path`, checked to be an absolute directory off /tmp and /home."""
    p = PurePosixPath(path)
    if not p.is_absolute() or ".." in p.parts:
        raise Refused(f"--dir {path!r} is not an absolute path")
    for bad in REFUSED_DIRS:
        if p == PurePosixPath(bad) or PurePosixPath(bad) in p.parents:
            raise Refused(f"--dir {path!r} is under {bad}: a run's files go on "
                          f"the device's own disk, never under {bad}")
    return str(p)


def run_name(environ=os.environ) -> str:
    """This run's directory name: build-unit's run id where there is one, and
    this process's id, so two steps of one run never share a directory."""
    stem = environ.get("BUILD_RUN_ID", "").strip() or "run"
    return f"{stem}.{os.getpid()}"


def plan(device: str, run_dir: str, puts: list[str], gets: list[str],
         program: list[str]) -> dict[str, list[list[str]]]:
    """The commands, as argv lists, for each phase: `prepare`, `put`, `run`,
    `get` and `clean`. Pure, so what is sent to the device can be read
    without one."""
    if not program:
        raise Refused("no program to run: name it after `--`")
    puts = [relative(p) for p in puts]
    gets = [relative(g) for g in gets]
    parents = sorted({run_dir} | {str(PurePosixPath(run_dir, p).parent) for p in puts})
    return {
        "prepare": [[*SSH, device, "--", shlex.join(["mkdir", "-p", *parents])]],
        "put": [[*SCP, p, f"{device}:{PurePosixPath(run_dir, p)}"] for p in puts],
        # `env -C` rather than `cd &&`: a leading `cd` in an ssh payload is
        # not to be relied on (BUILD-RUNBOOK §5).
        "run": [[*SSH, device, "--", shlex.join(["env", "-C", run_dir, *program])]],
        "get": [[*SCP, f"{device}:{PurePosixPath(run_dir, g)}", g] for g in gets],
        "clean": [[*SSH, device, "--", shlex.join(["rm", "-rf", "--", run_dir])]],
    }


def _call(argv: list[str]) -> int:
    print("device_run: " + shlex.join(argv), flush=True)
    return subprocess.run(argv).returncode


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="device_run.py", description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--device", required=True, help="the device's ssh alias")
    ap.add_argument("--dir", required=True,
                    help="the absolute directory on the device each run's own goes under")
    ap.add_argument("--put", action="append", default=[], metavar="PATH",
                    help="a file or directory to copy to the device (repeatable)")
    ap.add_argument("--get", action="append", default=[], metavar="PATH",
                    help="a file or directory to copy back after the run (repeatable)")
    ap.add_argument("program", nargs=argparse.REMAINDER,
                    help="after `--`: the program and its arguments")
    a = ap.parse_args(argv)
    program = a.program[1:] if a.program[:1] == ["--"] else a.program
    try:
        run_dir = str(PurePosixPath(device_dir(a.dir), run_name()))
        steps = plan(a.device, run_dir, a.put, a.get, program)
    except Refused as e:
        print(f"device_run: REFUSED: {e}", file=sys.stderr)
        return 2

    try:
        rc = _send_run_fetch(steps, a.device)
    finally:
        # On every ending, an exception included. A run directory left on the
        # device fails the step, so debris is never a green.
        left = _call(steps["clean"][0])
        if left != 0:
            print(f"device_run: {run_dir} was NOT removed from {a.device} "
                  f"(exit {left}); remove it by hand", file=sys.stderr)
    return rc or left


def _send_run_fetch(steps: dict[str, list[list[str]]], device: str) -> int:
    """Phases 1 to 4; the program's status, or the first failure's."""
    for phase in ("prepare", "put"):
        for cmd in steps[phase]:
            if (rc := _call(cmd)) != 0:
                print(f"device_run: {phase} failed (exit {rc}) on {device}; "
                      f"the program did not run", file=sys.stderr)
                return rc
    rc = _call(steps["run"][0])
    if rc == UNREACHED:
        print(f"device_run: ssh could not reach {device} (exit {UNREACHED}); "
              f"this is not the program's status", file=sys.stderr)
    for cmd in steps["get"]:
        if (got := _call(cmd)) != 0:
            print(f"device_run: copying back failed (exit {got}): {cmd[-1]}",
                  file=sys.stderr)
            rc = rc or got
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
