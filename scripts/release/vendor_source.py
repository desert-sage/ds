#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Read vendor/source.lock and check a fetched source set against it: the
pins, each file's sha256, and that a directory holds exactly the files the
lock names.
"""
from __future__ import annotations

import configparser
import hashlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import urllib.request
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LOCK = REPO / "vendor" / "source.lock"

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")

def lock(path: Path = LOCK) -> configparser.ConfigParser:
    cp = configparser.ConfigParser()
    if not cp.read(path, encoding="utf-8"):
        raise SystemExit(f"vendor_source: cannot read {path}")
    return cp


def row(name: str, cp: configparser.ConfigParser | None = None) -> configparser.SectionProxy:
    cp = cp or lock()
    if name not in cp:
        raise SystemExit(f"vendor_source: {name!r} is not a section of {LOCK.name}; "
                         f"known: {', '.join(cp.sections())}")
    r = cp[name]
    commit = r.get("commit", "").strip()
    if not _COMMIT.match(commit):
        raise SystemExit(f"vendor_source: [{name}] commit {commit!r} is not 40 hex")
    url = r.get("url", "").strip()
    # Three shapes. GitLab's raw URLs put the commit in the path, so `url` ends
    # in it and a file is `url/<path>`. cgit's (musl) put the commit in the
    # query, `plain/<path>?id=<commit>`, so `url` carries `{path}` and must name
    # the commit as that query's value, not merely somewhere. A build-inputs
    # release has no `url`: its `release` is named for the commit its files
    # are at, and a file is `<store>/<release>/<its file name>`.
    if "release" in r:
        pinned, what = r["release"].strip().endswith("-" + commit), "release"
    elif "{path}" in url:
        pinned, what = url.endswith(("?id=" + commit, "&id=" + commit)), "url"
    else:
        pinned, what = url.endswith("/" + commit), "url"
    if not pinned:
        raise SystemExit(f"vendor_source: [{name}] {what} does not end in its commit. "
                         f"The commit is the pin; a {what} naming another ref fetches "
                         f"files the digests were never taken from.")
    return r


def files(r: configparser.SectionProxy) -> list[tuple[str, str]]:
    """The (path, sha256) pairs, in lock order. Refuses a malformed line rather
    than skipping it: a line this cannot read is a file nobody checks."""
    out: list[tuple[str, str]] = []
    for line in r.get("files", "").splitlines():
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) != 2 or not _SHA256.match(parts[1]):
            raise SystemExit(f"vendor_source: [{r.name}] files line {line.strip()!r} "
                             f"is not `<path> <sha256>`")
        rel = parts[0]
        if rel.startswith("/") or ".." in Path(rel).parts:
            raise SystemExit(f"vendor_source: [{r.name}] path {rel!r} leaves the "
                             f"destination")
        out.append((rel, parts[1]))
    if not out:
        raise SystemExit(f"vendor_source: [{r.name}] names no files")
    seen = [p for p, _ in out]
    if len(set(seen)) != len(seen):
        raise SystemExit(f"vendor_source: [{r.name}] names a file twice")
    return out


def cflags(name: str, cp: configparser.ConfigParser | None = None) -> list[str]:
    """The compile flags pinned beside the commit ([IARC.7.10])."""
    got = shlex.split(row(name, cp).get("cflags", ""))
    if not got:
        raise SystemExit(f"vendor_source: [{name}] pins no cflags")
    return got


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def verify(name: str, into: Path, cp: configparser.ConfigParser | None = None) -> list[Path]:
    """INTO holds exactly the pinned files, each with its pinned digest, and
    nothing is fetched: the check for a snapshot COMMITTED to the repository
    (CORE-MATH's). Raises naming every file that is missing, differs or is
    not pinned, so one run reports the whole difference."""
    r = row(name, cp)
    into = into.resolve()
    want = files(r)
    problems: list[str] = []
    for rel, sha in want:
        p = into / rel
        if not p.is_file():
            problems.append(f"missing  {rel}")
        elif digest(p) != sha:
            problems.append(f"differs  {rel}  (got {digest(p)}, pinned {sha})")
    pinned = {into / rel for rel, _ in want}
    if into.is_dir():
        problems += [f"unpinned {p.relative_to(into).as_posix()}"
                     for p in sorted(into.rglob("*")) if p.is_file() and p not in pinned]
    if problems:
        raise SystemExit(f"vendor_source: [{name}] {into} is not the pinned "
                         f"snapshot:\n  " + "\n  ".join(problems))
    return sorted(pinned)


