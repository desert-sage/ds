#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Take a pinned set of .deb files from a signed apt archive ONCE, for the
build-inputs store; and take them back from that store, checked.

    python3 scripts/vendor/deb_snapshot.py NAME OUTDIR [--first]

NAME is a section of vendor/sysroot.lock. Run it in the ds-test image. The
files land in OUTDIR/NAME/<pool path>, and OUTDIR/sysroot.lock is the lock
with that section's `key_fingerprint`, `release_date` and `files` written in.
The files are then published as the assets of the build-inputs release the
section's `release` names, each under its pool path's last component, and the
lock is committed. The .deb files are never committed.

`from_store` is the other half: a build that needs the set (ds-armv6hf's
sysroot) downloads each file from `<store>/<release>/<basename>` and holds it
to the lock before anything reads it.

WHAT IS CHECKED, in order, so every digest the lock records came down a signed
chain:
  1. the archive key's fingerprint is the section's `key_fingerprint`;
  2. dists/SUITE/InRelease carries a good signature by that key: gpg reports
     VALIDSIG naming it, and the text read after is gpg's, not the file's;
  3. COMPONENT/binary-ARCH/Packages.xz has the sha256 InRelease lists for it;
  4. each package in `packages` is in that index at its pinned version, and
     each .deb fetched has the sha256 the index lists.
Only then is a file written. A package missing at its version stops the run,
naming the versions the index does hold: the pin is decided again, never
taken from whatever the archive serves today.

`--first` is for a section with no `key_fingerprint` yet. It records the one
the key file states, and that key must still be the one gpg names as the
signer of InRelease. Without it, an empty fingerprint is refused.

ONCE, AND SLOWLY. A pause comes before each request. Nothing builds from the
archive: the files are kept in the build-inputs store, since the archive keeps
no snapshot and its pool drops a superseded build, and `verify` checks them
wherever they sit.

WHY NOT vendor_source.py. Its pin is a git commit and its files are blobs. An
apt archive has no commit; its pin is the chain above.
"""
from __future__ import annotations

import configparser
import hashlib
import lzma
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LOCK = REPO / "vendor" / "sysroot.lock"

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_FPR = re.compile(r"^[0-9A-F]{40}$")
PAUSE = 2.0          # seconds before each request

Fetcher = Callable[[str], bytes]


class Refused(SystemExit):
    """A link of the chain did not hold. A SystemExit, so a script run stops
    with the message; a test catches it by type."""


# ── the lock ────────────────────────────────────────────────────────────────

def section(name: str, path: Path = LOCK) -> configparser.SectionProxy:
    cp = configparser.ConfigParser(interpolation=None)
    if not cp.read(path, encoding="utf-8"):
        raise Refused(f"deb_snapshot: cannot read {path}")
    if name not in cp:
        raise Refused(f"deb_snapshot: {name!r} is not a section of {path.name}; "
                      f"known: {', '.join(cp.sections())}")
    return cp[name]


def packages(s: configparser.SectionProxy) -> list[tuple[str, str]]:
    """The (package, version) pairs asked for. A line this cannot read is
    refused, not skipped: it would be a package nobody fetches."""
    out = []
    for line in s.get("packages", "").splitlines():
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) != 2:
            raise Refused(f"deb_snapshot: [{s.name}] packages line {line.strip()!r} "
                          f"is not `<package> <version>`")
        out.append((parts[0], parts[1]))
    if not out:
        raise Refused(f"deb_snapshot: [{s.name}] asks for no packages")
    if len({p for p, _ in out}) != len(out):
        raise Refused(f"deb_snapshot: [{s.name}] asks for a package twice")
    return out


def files(s: configparser.SectionProxy) -> list[tuple[str, str]]:
    """The (pool path, sha256) pairs the lock pins."""
    out = []
    for line in s.get("files", "").splitlines():
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) != 2 or not _SHA256.match(parts[1]):
            raise Refused(f"deb_snapshot: [{s.name}] files line {line.strip()!r} "
                          f"is not `<pool path> <sha256>`")
        rel = parts[0]
        if not rel.startswith("pool/") or ".." in Path(rel).parts:
            raise Refused(f"deb_snapshot: [{s.name}] path {rel!r} is not under pool/")
        out.append((rel, parts[1]))
    return out


# ── the chain ───────────────────────────────────────────────────────────────

def _gpg(home: Path, *args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["gpg", "--homedir", str(home), "--batch", "--no-tty", *args],
                          input=stdin, capture_output=True)


def key_fingerprints(home: Path, key: bytes) -> list[str]:
    """The primary-key fingerprints a key file holds."""
    r = _gpg(home, "--with-colons", "--show-keys", stdin=key)
    if r.returncode:
        raise Refused(f"deb_snapshot: gpg cannot read the archive key:\n"
                      f"{r.stderr.decode(errors='replace')}")
    fprs, primary = [], False
    for line in r.stdout.decode().splitlines():
        f = line.split(":")
        if f[0] == "pub":
            primary = True
        elif f[0] == "fpr" and primary:
            fprs.append(f[9])
            primary = False
    return fprs


def verified_text(home: Path, key: bytes, fingerprint: str, signed: bytes) -> str:
    """The text of a clearsigned file, as gpg read it, when it carries a good
    signature by the key whose primary fingerprint is `fingerprint`. The text
    gpg returns, not the file's: what a signature covers is gpg's to say."""
    if not _FPR.match(fingerprint):
        raise Refused(f"deb_snapshot: {fingerprint!r} is not a 40-hex fingerprint")
    if fingerprint not in key_fingerprints(home, key):
        raise Refused(f"deb_snapshot: the archive key file is not {fingerprint}")
    r = _gpg(home, "--import", stdin=key)
    if r.returncode:
        raise Refused(f"deb_snapshot: gpg --import failed:\n{r.stderr.decode(errors='replace')}")
    # The status goes to stderr, so stdout is the signed text alone.
    r = _gpg(home, "--status-fd", "2", "--output", "-", "--decrypt", stdin=signed)
    status = [ln for ln in r.stderr.decode(errors="replace").splitlines()
              if ln.startswith("[GNUPG:] ")]
    # VALIDSIG's last field is the primary key's fingerprint, whichever subkey signed.
    signers = {ln.split()[-1] for ln in status if ln.startswith("[GNUPG:] VALIDSIG ")}
    if r.returncode or fingerprint not in signers:
        raise Refused(f"deb_snapshot: InRelease has no good signature by "
                      f"{fingerprint}; gpg said:\n  " + "\n  ".join(
                          status or [r.stderr.decode(errors='replace').strip()]))
    return r.stdout.decode("utf-8")


def release_field(text: str, field: str) -> str:
    m = re.search(rf"^{field}:\s*(.+)$", text, re.M)
    if not m:
        raise Refused(f"deb_snapshot: InRelease has no {field}: line")
    return m.group(1).strip()


def release_sha256(text: str, path: str) -> str:
    """The sha256 InRelease's SHA256 section lists for `path`."""
    block = re.search(r"^SHA256:\n((?:[ \t].*\n?)+)", text, re.M)
    if not block:
        raise Refused("deb_snapshot: InRelease lists no SHA256 sums")
    for line in block.group(1).splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[2] == path:
            return parts[0]
    raise Refused(f"deb_snapshot: InRelease lists no sha256 for {path}")


def stanzas(index: str) -> list[dict[str, str]]:
    """A Packages index as one dict per stanza, its continuation lines dropped:
    the fields read here are single-line."""
    out = []
    for block in re.split(r"\n\s*\n", index.strip()):
        fields = {}
        for line in block.splitlines():
            if line[:1] in (" ", "\t") or ":" not in line:
                continue
            k, v = line.split(":", 1)
            fields[k.strip()] = v.strip()
        if fields:
            out.append(fields)
    return out


def select(index: list[dict[str, str]], want: list[tuple[str, str]],
           arch: str) -> list[tuple[str, str]]:
    """The (pool path, sha256) of each wanted package at its version. Refuses
    one the index does not hold at that version, naming what it does hold."""
    out = []
    for pkg, ver in want:
        hits = [s for s in index if s.get("Package") == pkg
                and s.get("Architecture") in (arch, "all")]
        exact = [s for s in hits if s.get("Version") == ver]
        if len(exact) != 1:
            held = sorted({s.get("Version", "?") for s in hits}) or ["none"]
            raise Refused(f"deb_snapshot: the index holds {pkg} at "
                          f"{', '.join(held)}, not {ver}. Decide the pin again.")
        s = exact[0]
        if not _SHA256.match(s.get("SHA256", "")):
            raise Refused(f"deb_snapshot: the index gives {pkg} {ver} no sha256")
        out.append((s["Filename"], s["SHA256"]))
    return out


# ── fetching ────────────────────────────────────────────────────────────────

def fetch(url: str) -> bytes:
    time.sleep(PAUSE)
    print(f"deb_snapshot: GET {url}", file=sys.stderr, flush=True)
    with urllib.request.urlopen(url, timeout=120) as resp:
        return resp.read()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def capture(name: str, out: Path, *, first: bool = False, lock: Path = LOCK,
            get: Fetcher = fetch) -> tuple[str, str, list[tuple[str, str]]]:
    """Walk the chain and write each pinned .deb to OUT/NAME/<pool path>.
    Returns the key fingerprint, InRelease's Date and the (path, sha256) list."""
    s = section(name, lock)
    want = packages(s)
    archive, suite = s["archive"].strip(), s["suite"].strip()
    comp, arch = s["component"].strip(), s["arch"].strip()
    work = out / ".work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    home = work / "gnupg"
    home.mkdir(mode=0o700)
    try:
        key = get(s["key_url"].strip())
        fpr = s.get("key_fingerprint", "").strip()
        if not fpr:
            held = key_fingerprints(home, key)
            if not first or len(held) != 1:
                raise Refused(f"deb_snapshot: [{name}] pins no key_fingerprint. The "
                              f"key file states {held}; run with --first to record it.")
            fpr = held[0]
            print(f"deb_snapshot: FIRST CAPTURE records key {fpr}", file=sys.stderr)
        text = verified_text(home, key, fpr, get(f"{archive}/dists/{suite}/InRelease"))
        idx_path = f"{comp}/binary-{arch}/Packages.xz"
        idx_raw = get(f"{archive}/dists/{suite}/{idx_path}")
        if sha256(idx_raw) != release_sha256(text, idx_path):
            raise Refused(f"deb_snapshot: {idx_path} is not the index InRelease signs")
        pinned = select(stanzas(lzma.decompress(idx_raw).decode("utf-8")), want, arch)
        dest_root = out / name
        for rel, digest in pinned:
            data = get(f"{archive}/{rel}")
            if sha256(data) != digest:
                raise Refused(f"deb_snapshot: {rel} is not the file the index lists "
                              f"(got {sha256(data)}, listed {digest})")
            dest = dest_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        return fpr, release_field(text, "Date"), pinned
    finally:
        shutil.rmtree(work, ignore_errors=True)


def write_lock(name: str, src: Path, dest: Path, fpr: str, date: str,
               pinned: list[tuple[str, str]]) -> None:
    """`src` with NAME's key_fingerprint, release_date and files written in;
    every other line, comments included, as it was."""
    lines = src.read_text(encoding="utf-8").splitlines()
    out, in_sec, skipping = [], False, False
    width = max(len(p) for p, _ in pinned)
    for line in lines:
        if line.startswith("["):
            in_sec, skipping = line.strip() == f"[{name}]", False
        if skipping:
            if line.startswith((" ", "\t")) or not line.strip():
                continue
            skipping = False
        if in_sec and re.match(r"^key_fingerprint\s*=", line):
            line = f"key_fingerprint = {fpr}"
        elif in_sec and re.match(r"^release_date\s*=", line):
            line = f"release_date    = {date}"
        elif in_sec and re.match(r"^files\s*=", line):
            out.append("files           =")
            out += [f"    {p:<{width}}  {d}" for p, d in pinned]
            skipping = True
            continue
        out.append(line)
    dest.write_text("\n".join(out) + "\n", encoding="utf-8")


def verify(name: str, into: Path, lock: Path = LOCK) -> list[Path]:
    """INTO holds exactly the pinned files at their digests; nothing is fetched.
    Raises naming every file that is missing, differs or is not pinned."""
    s = section(name, lock)
    want = files(s)
    if not want:
        raise Refused(f"deb_snapshot: [{name}] pins no files")
    problems = []
    for rel, digest in want:
        p = into / rel
        if not p.is_file():
            problems.append(f"missing  {rel}")
        elif sha256(p.read_bytes()) != digest:
            problems.append(f"differs  {rel}")
    pinned = {(into / rel).resolve() for rel, _ in want}
    if into.is_dir():
        problems += [f"unpinned {p.relative_to(into).as_posix()}"
                     for p in sorted(into.rglob("*"))
                     if p.is_file() and p.resolve() not in pinned]
    if problems:
        raise Refused(f"deb_snapshot: [{name}] {into} is not the pinned set:\n  "
                      + "\n  ".join(problems))
    return sorted(pinned)


def release(s: configparser.SectionProxy) -> str:
    """The build-inputs release that holds the section's files."""
    tag = s.get("release", "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", tag):
        raise Refused(f"deb_snapshot: [{s.name}] names no build-inputs `release` "
                      f"(got {tag!r})")
    return tag


def asset_names(s: configparser.SectionProxy) -> dict[str, str]:
    """{pool path: its asset's name}: the path's last component. Two pinned
    files with one name would be one asset, and are refused."""
    names = {rel: Path(rel).name for rel, _ in files(s)}
    if len(set(names.values())) != len(names):
        raise Refused(f"deb_snapshot: [{s.name}] pins two files with one name")
    return names


def from_store(name: str, store: str, into: Path, lock: Path = LOCK,
               get: Fetcher = fetch) -> list[Path]:
    """Download the section's files from the build-inputs store to
    INTO/<pool path> and return them once `verify` holds them to the lock. A
    file that is not its digest is not kept."""
    s = section(name, lock)
    tag = release(s)
    want = dict(files(s))
    for rel, asset in asset_names(s).items():
        data = get(f"{store.rstrip('/')}/{tag}/{asset}")
        if sha256(data) != want[rel]:
            raise Refused(f"deb_snapshot: {tag}/{asset} from {store} is "
                          f"{sha256(data)}, and the lock pins {want[rel]}")
        dest = into / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    return verify(name, into, lock)


def main(argv: list[str]) -> int:
    args = [a for a in argv[1:] if a != "--first"]
    if len(args) != 2:
        print((__doc__ or "").split("\n\n")[1], file=sys.stderr)
        return 2
    name, out = args[0], Path(args[1])
    out.mkdir(parents=True, exist_ok=True)
    fpr, date, pinned = capture(name, out, first="--first" in argv)
    write_lock(name, LOCK, out / "sysroot.lock", fpr, date, pinned)
    verify(name, out / name, out / "sysroot.lock")
    print(f"deb_snapshot: {name}: {len(pinned)} files, key {fpr}, InRelease of "
          f"{date} -> {out}", file=sys.stderr, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
