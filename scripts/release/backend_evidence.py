#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""[NDET.1.4.1]: whether a row's double-arithmetic evidence carries from the
release that last measured it, or must be measured against the archive it
ships.

    python3 scripts/release/backend_evidence.py identity VERSION TRIPLE [--nm NM]
    python3 scripts/release/backend_evidence.py record VERSION [DIR]

A row's evidence is parts 1 and 3 of its double backend's admission
([NDET.1.4]): TestFloat (`double_backend_row.py`) and the CORE-MATH probe
(`core_math_probe.py row`). It carries when all of these are the same in the
archive the row ships and in the one the evidence was measured against:

  toolchain  the row's compiler, C++ compiler, linker, archiver and C
             library, and the hardening it compiles libds with: the
             archive's PROVENANCE.txt lines `tool.cc`, `tool.c++`, `tool.ld`,
             `tool.ar`, `libc`, `harden`, `harden_cfi`;
  pins       CORE-MATH's and musl's commits in vendor/source.lock, and the
             digest of what a row compiles of the portable 128-bit layer,
             vendor/core-math-u128's binary64/ and its two headers
             ([IARC.7.10], [IARC.7.14]);
  objects    those libraries' compiled objects in the archive, byte for byte:
             the members `cm_<fn>.o`, `libm_<fn>.o`, `core_math_<x>.o` and
             `u128_statement.o` of lib/libds.a;
  helpers    the helper functions the archive's link takes for double
             arithmetic: helper_check's covered set, derived from the archive
             at every release whether or not anything carries.

Anything else that differs, or a row no release has measured, is measured.
A difference is never passed over: each one is named, and the row measures.

THE RECORD is double_backend_evidence.json beside this file: per row, the
release that last measured it and what it measured, in the four parts above.
A release build never writes it. Once a release is published, `record` reads
the decisions its build left in .build/backend/ and writes every row it
measured into the record, for the merge-back to carry to main; a row it
carried keeps its entry. The record starts empty, so every row measures until a
release has measured it.

Nothing about a carry ships in the release. The `-backend` step's stamp and
the probe's verdict line say which release a row's evidence is from.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shlex
import shutil
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402,F401
import vendor_source  # noqa: E402

RECORD = Path(__file__).resolve().with_name("double_backend_evidence.json")
DECISIONS = REPO / ".build" / "backend"

TOOLCHAIN = ("tool.cc", "tool.c++", "tool.ld", "tool.ar", "libc", "harden", "harden_cfi")
PINNED = ("core-math", "musl")
U128_HEADERS = ("cr_u128.hpp", "cr_u128_prelude.h")
# The archive members the row's double arithmetic is compiled into
# (libds.build's CoreMath, Libm, core_math_*.c and u128_statement steps).
ARITHMETIC = re.compile(r"^(?:cm_\w+|libm_\w+|core_math_\w+|u128_statement)\.o$")
PARTS = ("toolchain", "pins", "objects", "helpers")


class Unreadable(ValueError):
    """An input this cannot read as it must be, said rather than guessed at."""


# ── reading an archive ───────────────────────────────────────────────────────

def members(archive: bytes) -> dict[str, bytes]:
    """An `ar` archive's members, by name: the GNU format (`/` and `//`), and
    the BSD `#1/<len>` names. A name that appears twice is refused, since
    which of the two a link takes is not this reader's to say."""
    if not archive.startswith(b"!<arch>\n"):
        raise Unreadable("not an ar archive")
    out: dict[str, bytes] = {}
    names = b""
    at = 8
    while at < len(archive):
        head = archive[at:at + 60]
        if len(head) < 60 or head[58:60] != b"`\n":
            raise Unreadable(f"a member header at {at} is not one")
        raw = head[:16].decode("ascii", "replace").rstrip()
        size = int(head[48:58].decode("ascii").strip())
        body = archive[at + 60:at + 60 + size]
        at += 60 + size + (size & 1)
        if raw == "//":
            names = body
            continue
        if raw in ("/", "/SYM64/", "__.SYMDEF", "__.SYMDEF SORTED"):
            continue
        if raw.startswith("#1/"):
            n = int(raw[3:])
            name, body = body[:n].rstrip(b"\0").decode(), body[n:]
        elif raw.startswith("/") and raw[1:].isdigit():
            off = int(raw[1:])
            name = names[off:names.index(b"\n", off)].decode().rstrip("/")
        else:
            name = raw.rstrip("/")
        if name in out:
            raise Unreadable(f"the member {name} appears twice")
        out[name] = body
    return out


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def provenance(text: str) -> dict[str, str]:
    """PROVENANCE.txt's toolchain lines; a missing one is refused, since a
    toolchain that was not stated cannot be said to be the same."""
    got: dict[str, str] = {}
    for line in text.splitlines():
        key, _, value = line.strip().partition(" ")
        if key in TOOLCHAIN:
            got[key] = value.strip()
    missing = [k for k in TOOLCHAIN if k not in got]
    if missing:
        raise Unreadable(f"PROVENANCE.txt states no {', '.join(missing)}")
    return got


def pins(root: Path = REPO) -> dict[str, str]:
    lock = vendor_source.lock(root / "vendor" / "source.lock")
    out = {name: vendor_source.row(name, lock)["commit"].strip() for name in PINNED}
    # What a row compiles from the layer (libds.build's wide CoreMath steps):
    # its copies and its two headers, not its proofs or its notes.
    layer = root / "vendor" / "core-math-u128"
    files = sorted([*(p for p in (layer / "binary64").rglob("*") if p.is_file()),
                    *(layer / h for h in U128_HEADERS if (layer / h).is_file())])
    if not files:
        raise Unreadable(f"no file under {layer}")
    h = hashlib.sha256()
    for p in files:
        h.update(f"{p.relative_to(layer).as_posix()}\0{_sha(p.read_bytes())}\n".encode())
    out["core-math-u128"] = h.hexdigest()
    return out


def objects(archive: bytes) -> dict[str, str]:
    got = {name: _sha(body) for name, body in members(archive).items()
           if ARITHMETIC.match(name)}
    if not any(n.startswith("cm_") for n in got) or "libm_fma.o" not in got:
        raise Unreadable("the archive carries no CORE-MATH or musl fma member: "
                         "this is not a libds archive this can judge")
    return dict(sorted(got.items()))


def helpers(nm: list[str], lib: Path) -> list[str]:
    import helper_check
    return sorted(helper_check.classify(helper_check.derive(nm, [lib])).covered)


def identity(staged: Path, nm: list[str], root: Path = REPO) -> dict[str, object]:
    """The four parts, for an unpacked tarball's top directory."""
    lib = staged / "lib" / "libds.a"
    return {"toolchain": provenance((staged / "PROVENANCE.txt").read_text(encoding="utf-8")),
            "pins": pins(root),
            "objects": objects(lib.read_bytes()),
            "helpers": helpers(nm, lib)}


# ── deciding ─────────────────────────────────────────────────────────────────

@dataclass
class Decision:
    triple: str
    carry_from: str | None          # the release carried from; None: measure
    why: list[str]                  # each reason it measures; empty on a carry
    identity: dict[str, object]

    def as_json(self) -> dict[str, object]:
        return {"triple": self.triple, "carry_from": self.carry_from,
                "why": self.why, "identity": self.identity}


def _differences(was: dict, now: dict) -> list[str]:
    out = []
    for part in PARTS:
        a, b = was.get(part), now.get(part)
        if a == b:
            continue
        if isinstance(a, dict) and isinstance(b, dict):
            keys = sorted(set(a) | set(b))
            moved = [k for k in keys if a.get(k) != b.get(k)]
            out.append(f"{part}: {', '.join(moved)}")
        elif isinstance(a, list) and isinstance(b, list):
            gone, new = sorted(set(a) - set(b)), sorted(set(b) - set(a))
            out.append(f"{part}: " + "; ".join(
                s for s in (f"new {' '.join(new)}" if new else "",
                            f"gone {' '.join(gone)}" if gone else "") if s))
        else:
            out.append(f"{part}: not recorded")
    return out


def decide(triple: str, now: dict[str, object], record: dict[str, dict]) -> Decision:
    entry = record.get(triple)
    if entry is None:
        return Decision(triple, None, [f"no release has measured {triple}"], now)
    diff = _differences(entry.get("identity", {}), now)
    if diff:
        return Decision(triple, None, [f"differs from {entry['measured_in']}'s: {d}"
                                       for d in diff], now)
    return Decision(triple, entry["measured_in"], [], now)


def load(path: Path = RECORD) -> dict[str, dict]:
    if not path.is_file():
        raise Unreadable(f"no record at {path}")
    got = json.loads(path.read_text(encoding="utf-8"))
    rows = got.get("rows")
    if not isinstance(rows, dict):
        raise Unreadable(f"{path.name} has no `rows` object")
    return rows


def unpack(version: str, triple: str, into: Path) -> Path:
    """The row's shipped tarball, unpacked under INTO; its top directory."""
    tarball = REPO / "builds" / f"ds-libds-{version}-{triple}.tar.gz"
    if not tarball.is_file():
        raise Unreadable(f"{tarball} does not exist")
    shutil.rmtree(into, ignore_errors=True)
    into.mkdir(parents=True)
    with tarfile.open(tarball) as tf:
        tf.extractall(into, filter="data")
    roots = [p for p in into.iterdir() if p.is_dir()]
    if len(roots) != 1:
        raise Unreadable(f"expected one top-level directory in {tarball.name}")
    return roots[0]


def decision_for(triple: str, staged: Path, nm: list[str]) -> Decision:
    return decide(triple, identity(staged, nm), load())


def say(d: Decision, who: str) -> str:
    if d.carry_from:
        return (f"{who}: {d.triple} CARRIES the evidence {d.carry_from} measured "
                f"([NDET.1.4.1]): its toolchain, pins, arithmetic objects and "
                f"helper set are that archive's")
    return f"{who}: {d.triple} is MEASURED: " + "; ".join(d.why)


# ── recording ────────────────────────────────────────────────────────────────

def record(version: str, where: Path, path: Path = RECORD) -> list[str]:
    """Write each row the release measured into the record; what it carried
    is left as it is. The decisions are the `-backend` steps' and the probe's,
    which must agree: a row one measured and the other carried is refused."""
    rows = load(path)
    backend = {p.name.removesuffix(".decision.json"): json.loads(p.read_text(encoding="utf-8"))
               for p in sorted(where.glob("*.decision.json"))}
    probe = {p.name.removesuffix(".probe-decision.json"): json.loads(p.read_text(encoding="utf-8"))
             for p in sorted(where.glob("*.probe-decision.json"))}
    if not backend:
        raise Unreadable(f"no decision under {where}: this is not a built release's")
    if set(backend) != set(probe):
        raise Unreadable(f"the -backend steps decided {sorted(backend)} and the probe "
                         f"{sorted(probe)}: a row one step judged, the other did not")
    written = []
    for triple, d in backend.items():
        p = probe[triple]
        if (d["carry_from"], d["identity"]) != (p["carry_from"], p["identity"]):
            raise Unreadable(f"{triple}: TestFloat's step and the probe's decided "
                             f"differently, so neither is recorded")
        if d["carry_from"] is None:
            rows[triple] = {"measured_in": version, "identity": d["identity"]}
            written.append(triple)
    text = json.dumps({"rows": dict(sorted(rows.items()))}, indent=1, sort_keys=True) + "\n"
    path.write_text(text, encoding="utf-8")
    return written


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("identity", help="print a shipped row's identity and decision")
    p.add_argument("version")
    p.add_argument("triple")
    p.add_argument("--nm", default="nm")
    p = sub.add_parser("record", help="write a published release's measured rows")
    p.add_argument("version")
    p.add_argument("dir", nargs="?", type=Path, default=DECISIONS)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "identity":
            staged = unpack(a.version, a.triple, REPO / ".build" / "evidence-scratch" / a.triple)
            d = decision_for(a.triple, staged, shlex.split(a.nm))
            print(json.dumps(d.as_json(), indent=1, sort_keys=True))
            print(say(d, "backend_evidence"), file=sys.stderr)
            return 0
        written = record(a.version, a.dir)
        print(f"backend_evidence: {RECORD.name}: {', '.join(written) or 'no row'} "
              f"measured in {a.version}")
        return 0
    except Unreadable as e:
        print(f"backend_evidence: REFUSED: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
