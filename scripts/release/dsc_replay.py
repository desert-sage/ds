#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""A `dsc` that answers each compile with one recorded by the real `dsc`.

    DS_DSC_REPLAY_STORE=DIR DS_DSC_REPLAY_REAL=/path/to/dsc dsc_replay.py ARGS…
    DS_DSC_REPLAY_STORE=DIR dsc_replay.py ARGS…

A device row runs the conformance corpus on its device, which compiles
nothing: the row ships no `dsc`, and a `.dsc` does not depend on the machine
that compiled it. The corpus compiles each fixture through
`pyds.compile`, which runs whatever `DS_MERCURY_DSC` names. So the corpus runs
twice:

* on the coordinator, with `DS_DSC_REPLAY_REAL` naming the release `dsc`:
  each call runs that `dsc`, stores what it answered, and answers the same;
* on the device, with no `DS_DSC_REPLAY_REAL`: each call is answered from the
  store. A call the store does not hold exits 3, which `pyds.compile` raises
  as `InternalCompilerError`, so the fixture fails. It never falls back to
  compiling.

Two forms are served, pyds's two:
* `pyds.compile`'s, `compile - -o - --filename F`, the source on standard
  input;
* `pyds.compile_file`'s, `compile FILE -o -`, the source read from FILE, and
  its companion `<stem>.dstest` beside it when there is one ([LTSL.2.4]);
each then `-d DIALECT` and `-L DIR` options. Any other form exits 2.

A call's key is what the compile reads, not where it read it from: the
filename it is given, the source, each dialect file's bytes in order, and each
`-L` directory's files, by relative path and bytes, in order. The harness
writes its libraries into a fresh temporary directory per compile and its
dialects are wherever the tree is, so a key over paths would never match
between the two runs. A `compile FILE` call is keyed on FILE as it was given,
since the artefact and the diagnostics name the source that way
([RDSC.14.2.3]): an absolute FILE under a temporary directory is a different
key on another machine, and that compile cannot be answered there. An answer
is the exit status, standard output and standard error, one JSON file per key
under `DIR/<2 hex>/<key>.json`.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

STORE_ENV = "DS_DSC_REPLAY_STORE"
REAL_ENV = "DS_DSC_REPLAY_REAL"
# The answer to a call the store does not hold: neither `dsc`'s refusal (1)
# nor a form this refuses (2).
NOT_RECORDED = 3
UNSERVED = 2


class Unserved(ValueError):
    """An argument list that is neither of pyds's forms."""


def parse(argv: list[str]) -> tuple[str, bool, list[Path], list[Path]]:
    """pyds's argv: (filename, whether the source is that file, dialect files,
    search directories)."""
    head = ["compile", "-", "-o", "-", "--filename"]
    if argv[:5] == head and len(argv) >= 6:
        filename, from_file, rest = argv[5], False, argv[6:]
    elif (len(argv) >= 4 and argv[0] == "compile" and argv[1] != "-"
          and not argv[1].startswith("-") and argv[2:4] == ["-o", "-"]):
        filename, from_file, rest = argv[1], True, argv[4:]
    else:
        raise Unserved(f"not pyds.compile's form ({' '.join(head)} F …) or "
                       f"compile_file's (compile FILE -o - …): {argv}")
    dialects: list[Path] = []
    dirs: list[Path] = []
    if len(rest) % 2:
        raise Unserved(f"an option without its value: {rest}")
    for opt, value in zip(rest[::2], rest[1::2]):
        if opt == "-d":
            dialects.append(Path(value))
        elif opt == "-L":
            dirs.append(Path(value))
        else:
            raise Unserved(f"an option pyds does not pass: {opt}")
    return filename, from_file, dialects, dirs


def file_source(filename: str) -> tuple[bytes, bytes | None]:
    """What `dsc compile FILE` reads of FILE itself: its bytes, and its
    companion `<stem>.dstest`'s when one sits beside it ([LTSL.2.4]). A FILE
    that is not there reads as nothing, as the real `dsc` then refuses."""
    path = Path(filename)
    source = path.read_bytes() if path.is_file() else b""
    companion = path.with_suffix(".dstest")
    return source, companion.read_bytes() if companion.is_file() else None


def key(filename: str, source: bytes, dialects: list[Path], dirs: list[Path],
        companion: bytes | None = None, from_file: bool = False) -> str:
    """The digest of everything the compile reads, and of no path it read it at."""
    h = hashlib.sha256()

    def part(label: str, data: bytes) -> None:
        h.update(label.encode() + b"\0" + str(len(data)).encode() + b"\0" + data)

    if from_file:
        part("form", b"file")
    part("filename", filename.encode())
    part("source", source)
    if companion is not None:
        part("companion", companion)
    for d in dialects:
        part("dialect", d.read_bytes())
    for root in dirs:
        part("search", b"")
        for f in sorted(p for p in root.rglob("*") if p.is_file()):
            part("file", f.relative_to(root).as_posix().encode())
            part("bytes", f.read_bytes())
    return h.hexdigest()


def entry(store: Path, k: str) -> Path:
    return store / k[:2] / f"{k}.json"


def record(store: Path, k: str, real: str, argv: list[str], source: bytes) -> dict:
    """Run the real `dsc` and keep its answer under `k`."""
    p = subprocess.run([real, *argv], input=source, capture_output=True)
    answer = {"rc": p.returncode,
              "stdout": base64.b64encode(p.stdout).decode(),
              "stderr": base64.b64encode(p.stderr).decode()}
    out = entry(store, k)
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(f"{out.name}.part-{os.getpid()}")
    part.write_text(json.dumps(answer, sort_keys=True), encoding="utf-8")
    os.replace(part, out)
    return answer


def main(argv: list[str], stdin: bytes, environ=os.environ) -> int:
    store = environ.get(STORE_ENV, "").strip()
    if not store:
        print(f"dsc_replay: no {STORE_ENV}: name the directory compiles are "
              f"recorded in", file=sys.stderr)
        return UNSERVED
    try:
        filename, from_file, dialects, dirs = parse(argv)
    except Unserved as e:
        print(f"dsc_replay: {e}", file=sys.stderr)
        return UNSERVED
    if from_file:
        source, companion = file_source(filename)
        k = key(filename, source, dialects, dirs, companion, from_file=True)
    else:
        k = key(filename, stdin, dialects, dirs)
    real = environ.get(REAL_ENV, "").strip()
    if real:
        answer = record(Path(store), k, real, argv, stdin)
    else:
        path = entry(Path(store), k)
        if not path.is_file():
            print(f"dsc_replay: no recorded compile of {filename} (key {k}). "
                  f"The coordinator's run did not compile this; nothing here "
                  f"compiles in its place.", file=sys.stderr)
            return NOT_RECORDED
        answer = json.loads(path.read_text(encoding="utf-8"))
    sys.stdout.buffer.write(base64.b64decode(answer["stdout"]))
    sys.stderr.buffer.write(base64.b64decode(answer["stderr"]))
    return int(answer["rc"])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], sys.stdin.buffer.read()))
