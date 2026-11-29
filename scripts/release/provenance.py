#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""What built this artifact, rendered into the artifact.

DS publishes its pins: an end user finds the right versions later from
official archives, and DS says precisely what they were. A downloaded tarball
is self-contained, so the pins ship in it, as PROVENANCE.txt: the compiler,
the libc, the vendored versions, the hardening and the link line.

## OBSERVED, NOT DECLARED

Every value here is read from the environment that is compiling, at the moment
it compiles. A Dockerfile line is what someone intended; `gcc --version` in the
container is what happened.

`vendor.tool_identity` is the observer: it is the function the vendored store
keys on, so what this publishes is the string that decided whether a cached
prefix could be reused, and the provenance and the cache cannot disagree.

## DETERMINISTIC

This file goes into the tarball, so the tarball's reproducibility includes it:
fixed field order, sorted collections, and no clock. The one time-like value
is `SOURCE_DATE_EPOCH`, which is derived from the commit.
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402
import buildlib    # noqa: E402  — CFI: each architecture's switch
import vendor      # noqa: E402  — tool_identity IS the store's observer

FILENAME = "PROVENANCE.txt"

# THE CONTROL-FLOW PROTECTION A ROW SETS NONE OF, ASKED OF ITS OWN COMPILER.
# A row scripts/release/hardening_check.py's NO_CFI or NO_CFI_ROWS exempts passes
# no CFI switch, so its objects show what the toolchain writes unasked and
# nothing of what it would write if asked. hardening_check runs in the
# coordinator, without the row's compiler, so the row asks here, on its own
# host, and the answer ships in this file for hardening_check to read.
#
# The switch is the architecture's, `buildlib.CFI`'s where it has one.
# riscv64's is gcc 15's spelling of Zicfilp and Zicfiss, which gcc 14 refuses.
# 32-bit ARM's is BTI and PAC's switch, which ARMv8.1-M added and the armv6hf
# row's ARMv6 has no form of.
CFI_PROBE = {**buildlib.CFI,
             "riscv64": "-march=rv64gc_zicfilp_zicfiss -mabi=lp64d -fcf-protection=full",
             "arm": "-mbranch-protection=standard"}

_PROBE_SOURCE = "int ds_cfi_probe(int x) { return x + 1; }\n"
# Under -W readelf prints a note's properties on its NT_GNU_PROPERTY_TYPE_0
# line, after the header, so the match is not anchored to a line's start.
_PROPERTIES = re.compile(r"Properties:\s*(?P<p>.*?)\s*$", re.M)


def cfi_probe(cc: str, machine: str, scratch: Path) -> str:
    """`<switch>: <what the compiler made of it>`, one of `refused (<its first
    line>)`, `no property note`, or `property note: <readelf's Properties>`.

    A refused switch is no support, not a failure of the row. The compiler's
    first line is kept, so a spelling it does not know reads apart from a
    target it does not support. readelf that cannot run fails the row: an
    answer nobody read is not `no property note`."""
    switch = CFI_PROBE.get(machine)
    if switch is None:
        raise SystemExit(f"provenance: no CFI probe switch is named for {machine!r}")
    obj = scratch / ".cfi_probe.o"
    r = subprocess.run([*shlex.split(cc), *shlex.split(switch), "-x", "c", "-c",
                        "-o", str(obj), "-"],
                       input=_PROBE_SOURCE, capture_output=True, text=True)
    if r.returncode:
        first = next((ln.strip() for ln in r.stderr.splitlines() if ln.strip()), "")
        return f"{switch}: refused ({first})"
    try:
        notes = subprocess.run(["readelf", "-n", "-W", str(obj)], capture_output=True,
                               text=True, check=True).stdout
    finally:
        obj.unlink(missing_ok=True)
    if "NT_GNU_PROPERTY_TYPE_0" not in notes:
        return f"{switch}: no property note"
    props = [m.group("p") for m in _PROPERTIES.finditer(notes)]
    return f"{switch}: property note: {'; '.join(props) or '(empty)'}"

# The tools whose output ends up in the shipped bytes. `cc`/`c++` rather than
# `gcc`/`g++`: this runs on five platforms and two of them are clang-only, which
# is the same reason scripts/release/build_libds_tarball.py defaults CC to `cc`.
_TOOLS = ("cc", "c++", "ld", "ar")


def _lines(version: str, triple: str, commit: str,
           harden: str | None = None, harden_cfi: str | None = None,
           cfi_probe: str | None = None) -> list[str]:
    out = [
        "# DS libds — build provenance",
        "#",
        "# Every value below was observed in the environment that compiled this",
        "# artifact, not declared. To reproduce it you need these exact versions;",
        "# DS publishes them rather than mirroring the sources they came from.",
        "#",
        "# Sorted and clock-free: this file ships inside the tarball, which is",
        "# reproducible byte for byte.",
        "",
        f"release        {version}",
        f"platform       {triple}",
        f"commit         {commit or '(unknown)'}",
    ]

    # WHICH THIRD-PARTY CODE IS IN HERE. THIRD_PARTY_NOTICES.md's table is
    # written for the whole artifact set, so a reader holding a `re2=stub`
    # archive learns here whether it contains RE2. Observed: the projection
    # the build used.
    re2 = os.environ.get("DS_LIBDS_RE2", "").strip() or "re2"
    out.append(f"re2            {'linked' if re2 == 're2' else 'absent (port/ds_re2_stub.c)'}")

    # THE EXPLOIT MITIGATIONS THIS ROW COMPILED libds WITH, as the row passed
    # them. `-D` leaves no trace in
    # an object, so this line is the evidence for musl's FORTIFY, whose checks
    # are inline (scripts/release/hardening_check.py). `(none)` is a row that sets the value
    # empty.
    if harden is not None:
        out.append(f"harden         {harden or '(none)'}")
    if harden_cfi is not None:
        out.append(f"harden_cfi     {harden_cfi or '(none)'}")
    # What this row's compiler does with the switch it was not given.
    if cfi_probe is not None:
        out.append(f"cfi_probe      {cfi_probe}")

    epoch = os.environ.get("SOURCE_DATE_EPOCH", "")
    if epoch:
        # Derived from the commit, so it is an input and not a timestamp of
        # this run, and part of why two builds of one commit agree.
        out.append(f"source_epoch   {epoch}")

    # The image, when a container ran the step: DS_IMAGE is the
    # content-addressed tag, so this names the exact Dockerfile chain rather
    # than a floating `:latest`.
    image = os.environ.get("DS_IMAGE", "")
    if image:
        out.append(f"image          {image}")

    out += ["", "# toolchain (apt is pinned to a Debian snapshot; Alpine to exact",
            "#            package revisions; the Dockerfiles hold the pins)"]
    out += [f"{('tool.' + t):<15}{vendor.tool_identity(t)}" for t in _TOOLS]
    out.append(f"{'libc':<15}{vendor.platform_identity()}")

    out += ["", "# vendored dependencies. `key` is the content-addressed store",
            "#     key: source digest, toolchain identity, platform, and every",
            "#     dependency's own key. Two artifacts with the same key were built",
            "#     from the same bytes by the same tools."]
    if vendor.enabled():
        cp = vendor.lock()
        # sorted() and not ORDER: ORDER is a build sequence, and a reader wants a
        # stable index.
        #
        # `vendor.deps()`, not `cp.sections()`: not every pin in deps.lock is a
        # dependency to build (the sigstore trust anchor is pinned there too),
        # and `store_key` knows only the dependencies.
        for name in sorted(vendor.deps(cp)):
            row = cp[name]
            key = vendor.store_key(name, row, cp)
            out.append(f"dep.{name:<11}{row['version']}  sha256={row['sha256']}  key={key}")
        # THE MITIGATIONS THE SET WAS COMPILED WITH, from the function the store
        # key above hashes. musl's FORTIFY leaves no trace in an object, so this
        # line is scripts/release/hardening_check.py's evidence for the vendored
        # parts of a musl row, as `harden` is for libds's; and for protobuf-c's
        # on every row, whose bytes cannot show it.
        out.append(f"vendored_harden {vendor.hardening() or '(none)'}")
        # WHOSE SET THAT LINE DESCRIBES: the lineage of the process writing
        # this file. hardening_check refuses one that is not the row's, so a row
        # packed elsewhere cannot pass on another row's line.
        out.append(f"vendored_lineage {vendor.lineage()}")
    else:
        out += ["# NOT VENDORED — this build linked the distribution's RE2 and",
                "# protobuf-c. Their versions are the platform's, not DS's, and",
                "# DS makes no pinning claim about them.",
                "vendored       no"]
    return out


def render(version: str, triple: str, commit: str = "",
           harden: str | None = None, harden_cfi: str | None = None,
           cfi_probe: str | None = None) -> str:
    """The document, as text. Newline-terminated, no trailing whitespace."""
    return "\n".join(line.rstrip() for line in
                     _lines(version, triple, commit, harden, harden_cfi,
                            cfi_probe)) + "\n"


def fields(text: str) -> dict[str, str]:
    """A PROVENANCE.txt's `key   value` lines; comments, section heads and
    blanks dropped."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("["):
            continue
        key, _, value = line.partition(" ")
        out[key.strip()] = value.strip()
    return out


def hardening_of(fields: dict[str, str]) -> tuple[str, str] | None:
    """`harden` and `harden_cfi` from a PROVENANCE.txt's `key value` fields,
    `(none)` read back as empty; None for a file that records neither."""
    if "harden" not in fields or "harden_cfi" not in fields:
        return None
    back = {"(none)": ""}
    return (back.get(fields["harden"], fields["harden"]),
            back.get(fields["harden_cfi"], fields["harden_cfi"]))


_COMMIT = re.compile(r"^commit\s+(\S+)\s*$", re.M)


def commit_of(text: str) -> str:
    """The `commit` line's value in a PROVENANCE.txt, or "" if it has none."""
    hit = _COMMIT.search(text)
    return hit.group(1) if hit else ""


def wrong_commit(text: str, want: str) -> str | None:
    """None if `text` names the commit `want`, else why not.

    `want` is the version the run itself was built at: the coordinator's
    `ds_version()`, `<base>+<sha>` with the sha cut to nine. Every host syncs
    to the coordinator's own `[repo] rev`, so a tarball naming another commit
    was built from another tree, as when a second run moves a shared host
    checkout under the first.
    """
    got = commit_of(text)
    if got == want:
        return None
    return (f"PROVENANCE.txt names {got or 'no commit'!r}, and this run was built "
            f"at {want!r}: the artifact came from another tree")


def write(stage: Path, version: str, triple: str, commit: str = "",
          link_flags: list[str] | None = None,
          harden: str | None = None, harden_cfi: str | None = None,
          cfi_probe: str | None = None) -> Path:
    path = Path(stage) / FILENAME
    text = render(version, triple, commit, harden, harden_cfi, cfi_probe)
    if link_flags is not None:
        text += _link_section(link_flags)
    path.write_text(text, encoding="utf-8")
    print(f"--- provenance -> {path} ---", flush=True)
    return path


def _link_section(rest: list[str]) -> str:
    """The link line, COMPUTED BY THE BUILD, shipped beside the thing it links.

    No static answer is right: the residue differs per platform, because it is
    whatever the vendored objects still need from the system after `libds.a`
    absorbed them. linux-glibc-amd64 needs `-pthread -lrt -lpthread -lm`;
    NetBSD also needs libexecinfo, which Abseil's stacktrace pulls in.

    So this is the residue from this row's own smoke link: the list that
    linked and ran the smoke binary, minus the archives now inside libds.a. If
    it is wrong, that row's gate failed before this file was written.
    """
    libs = " ".join(rest)
    return (
        "\n[link]\n"
        "# The smoke gate for this artifact linked with exactly these flags, on\n"
        "# this platform, against the libds.a in this tarball. The pinned RE2\n"
        "# and Abseil objects are inside that archive, so they are not listed.\n"
        f"c++ <your objects> -I include lib/libds.a lib/libprotobuf-c.a {libs}\n"
        "# libds.a contains C++ objects (ds_re2.o), so LINK WITH THE C++ DRIVER —\n"
        "# c++/g++/clang++ — or add the C++ runtime by hand: -lstdc++ on\n"
        "# GNU/NetBSD, -lc++ on Darwin and OpenBSD.\n"
    )
