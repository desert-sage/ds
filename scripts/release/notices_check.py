#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Every built archive that CONTAINS RE2 or Abseil ships their notices.

    python3 scripts/release/notices_check.py [builds]

`THIRD_PARTY_NOTICES.md`'s table says release tarballs carry it. This check
reads the artifact, not the recipe.

## Why the artifact and not the buildfile

RE2 is BSD-3-Clause and its second condition binds binary redistribution. What
matters is therefore what is inside `lib/libds.a` after the build folds the
vendored archives in, and that is decided by the link line `vendor.link_flags()`
resolves, not by which row emitted the step or which env var it set. A check
over the graph would agree with the graph.

`vendor.link_flags()` resolves the static RE2 closure unconditionally, so a
`re2=stub` build that folded it in would be an archive named `noregex`
containing the engine and owing notices its own name says it does not need.
This catches that.

## How "contains RE2" is decided

By scanning the archive's bytes for the Itanium-mangled namespace prefixes
`_ZN3re2` and `_ZN4absl`.

Not `nm`. The wasm archives hold wasm objects, which the host `nm` in the
coordinator image cannot read: it would report no symbols and every wasm
archive would read clean. A mangled name is plain ASCII in the object's string
table whatever the container format is, so one method covers ELF, Mach-O and
wasm alike and needs no toolchain.

The prefixes are namespace-anchored (`3re2` / `4absl` are the length-prefixed
namespace components), so they cannot match DS's own `ds_re2_*` seam, which is C
and unmangled.
"""
from __future__ import annotations

import re
import sys
import tarfile
import zipfile
from pathlib import Path

NOTICES = "THIRD_PARTY_NOTICES.md"

# Itanium ABI: `_ZN` then length-prefixed namespace components.
MARKERS = {"RE2": b"_ZN3re2", "Abseil": b"_ZN4absl"}

_ARCHIVE = re.compile(r"^[^/]+/lib/libds\.a$")
_NOTICE_AT_ROOT = re.compile(rf"^[^/]+/{re.escape(NOTICES)}$")
_PROVENANCE = re.compile(r"^[^/]+/PROVENANCE\.txt$")
_RE2_LINE = re.compile(r"^re2\s+(?P<state>linked|absent)\b", re.M)
_HEADING = re.compile(r"^## (?P<name>.+?)\s*$", re.M)


# WHAT `bin/dsc` CARRIES, decided by its PRESENCE rather than by a marker. A
# Mercury executable is linked statically and shipped stripped, so there is no
# mangled name to find; but every Mercury executable contains the first two, by
# the way the Mercury system links (its `LICENSE`: the core libraries are the
# only part "automatically linked into an executable program"), and musl's
# code is in every release `dsc`: its `fma` and `scalbn` (`MercuryLibm`) and
# the runtime's getopt on every row, and its C library too where the `dsc` is
# fully static. So the binary being there is the fact the notices
# answer to. The names are the `## ` headings in THIRD_PARTY_NOTICES.md.
DSC_COMPONENTS = ("Mercury Core Libraries",
                  "Boehm-Demers-Weiser garbage collector",
                  "musl")
_DSC = re.compile(r"^[^/]+/bin/dsc$")

# WHAT ONLY ds-tools CARRIES: its two wasm programs are linked by
# Emscripten, and the binding's links emnapi. No libds tarball and no pyds
# wheel contains either, so both builders drop these sections and this check
# refuses them there. The names are the `## ` headings.
WASM_TOOLS_COMPONENTS = ("emnapi", "Emscripten")

# WHAT ONLY THE DOCS TARBALL CARRIES: Fira Code, the font its books set code in
# (docs/_ext/ds_codefont.py), shipped beside its licence in each book. No libds
# tarball and no wheel contains it, so both builders drop this section and this
# check refuses it there. The name is the `## ` heading.
DOCS_COMPONENTS = ("Fira Code",)
_WHEEL_DSC = re.compile(r"^pyds/bin/dsc$")


def carried(blob: bytes) -> list[str]:
    """Which third-party components' code is present in this archive."""
    return sorted(name for name, marker in MARKERS.items() if marker in blob)


def sections(text: str) -> set[str]:
    """The `## ` headings of a notices file — which components it gives notice for."""
    return {m.group("name") for m in _HEADING.finditer(text)}


def strip_sections(text: str, drop: set[str]) -> str:
    """The notices file without the `## ` sections named in `drop`.

    A build that contains no RE2 ships no RE2 notice: the file says so itself
    ("shipping a notice for a component that is absent is its own kind of
    inaccuracy"). Each section runs from its heading to the next `## ` heading.
    """
    out, keep = [], True
    for line in text.splitlines(keepends=True):
        m = _HEADING.match(line)
        if m:
            keep = m.group("name") not in drop
        if keep:
            out.append(line)
    return "".join(out)


def _notice_problems(found: list[str], text: str | None) -> list[str]:
    """Both directions, per component with a marker: code without its section,
    and a section without its code. `text` is None when no notices file ships."""
    problems = []
    have = sections(text) if text is not None else set()
    for name in found:
        if text is None:
            problems.append(f"carries {name} without {NOTICES}")
        elif name not in have:
            problems.append(f"carries {name} without its section in {NOTICES}")
    for name in (sorted(MARKERS) + list(DSC_COMPONENTS) + list(WASM_TOOLS_COMPONENTS)
                 + list(DOCS_COMPONENTS)):
        if name in have and name not in found:
            problems.append(f"ships the {name} notice for code it does not contain")
    return problems


def notices_text(tarball: Path) -> str | None:
    """The notices file shipped at a tarball's root, or None."""
    with tarfile.open(tarball, "r:gz") as tf:
        for member in tf:
            if _NOTICE_AT_ROOT.match(member.name):
                fh = tf.extractfile(member)
                return fh.read().decode("utf-8", "replace") if fh else ""
    return None


def inspect_wheel(wheel: Path) -> tuple[list[str], str | None]:
    """(components carried, notices text or None) for a wheel.

    `_pyds.so` links RE2 and Abseil statically, so a wheel owes their notices
    as a tarball does. Every member but the notices file itself is
    scanned; a notices file anywhere in the wheel counts (in the package or
    under `*.dist-info/licenses/`).

    A wheel that carries the compiler (`pyds/bin/dsc`) owes the same three
    Mercury sections a tarball's `bin/dsc` does, decided the same way: by the
    binary's presence.
    """
    blob, text, dsc = bytearray(), None, False
    with zipfile.ZipFile(wheel) as zf:
        for name in zf.namelist():
            data = zf.read(name)
            if Path(name).name == NOTICES:
                text = data.decode("utf-8", "replace")
            else:
                blob += data
            dsc = dsc or _WHEEL_DSC.match(name) is not None
    return carried(bytes(blob)) + (list(DSC_COMPONENTS) if dsc else []), text


def inspect(tarball: Path) -> tuple[list[str], bool, str]:
    """(components carried, ships the notices, declared re2 state).

    The third value is what the build said it did, read from PROVENANCE.txt's
    observed `re2` line; the first is what the bytes contain. Holding both
    makes the check two-directional.
    """
    found, notices, declared = [], False, ""
    with tarfile.open(tarball, "r:gz") as tf:
        for member in tf:
            if _NOTICE_AT_ROOT.match(member.name):
                notices = True
            elif _PROVENANCE.match(member.name):
                fh = tf.extractfile(member)
                if fh is not None:
                    m = _RE2_LINE.search(fh.read().decode("utf-8", "replace"))
                    declared = m.group("state") if m else ""
            elif _ARCHIVE.match(member.name):
                fh = tf.extractfile(member)
                if fh is not None:
                    found = carried(fh.read()) + found
            elif _DSC.match(member.name):
                found = found + list(DSC_COMPONENTS)
    return found, notices, declared


# THE PATTERN IS NAMED ONCE, because the vacuity message below quotes it, and
# a copy there could describe a search that was not run.
#
# It also matches the `-debug.tar.gz` packs: a pack is the same staged tree
# with an unstripped archive, so it redistributes the same RE2 and Abseil
# object code and owes the same notices.
ARCHIVE_GLOB = "ds-libds-*.tar.gz"
WHEEL_GLOB = "*.whl"


def main(argv: list[str]) -> int:
    dirs = [Path(d) for d in argv[1:]] or [Path("builds")]
    tarballs = sorted(t for d in dirs for t in d.glob(ARCHIVE_GLOB))
    wheels = sorted(w for d in dirs for w in d.glob(WHEEL_GLOB))
    where = ", ".join(str(d) for d in dirs)

    # THE VACUITY CONTROL, and on this check it is not a formality. A glob that
    # matches nothing, a rename of the asset prefix, or a run pointed at the
    # wrong directory all produce "0 archives, all compliant".
    if not tarballs and not wheels:
        print(f"notices: no {ARCHIVE_GLOB} or {WHEEL_GLOB} under {where} — "
              f"nothing was checked, which is not the same as nothing being "
              f"wrong.",
              file=sys.stderr)
        return 1

    violations, undecidable = [], []
    for wheel in wheels:
        found, text = inspect_wheel(wheel)
        print(f"    {wheel.name}\n        carries:  "
              f"{', '.join(found) if found else 'neither'}\n"
              f"        {NOTICES}: {'yes' if text is not None else 'no'}",
              flush=True)
        violations += [(wheel.name, p) for p in _notice_problems(found, text)]
    for tarball in tarballs:
        found, notices, declared = inspect(tarball)
        state = ", ".join(found) if found else "neither"
        print(f"    {tarball.name}\n        declares: re2 {declared or '(absent from PROVENANCE)'}\n"
              f"        carries:  {state}\n"
              f"        {NOTICES}: {'yes' if notices else 'NO'}", flush=True)

        # EVERY ARCHIVE IS CHECKED AGAINST ITS OWN DECLARATION, which is what
        # makes this two-directional. An earlier version asserted only that the
        # detector fired SOMEWHERE in the set — reasoning that every vendored row
        # folds RE2 in, so zero detections meant a broken scan. That was true
        # when written and stopped being true the moment `re2=stub` archives
        # existed: a run building only the noregex asset has nothing to detect,
        # and the guard reported the correct build as a malfunction.
        #
        # PROVENANCE.txt's `re2` line is OBSERVED by the build, so this compares
        # what the build says it did against what the bytes contain — a stronger
        # question than "did anything match", and the one that catches the defect
        # that prompted the check: a stub archive that folded RE2 in anyway.
        if not declared:
            undecidable.append(tarball.name)
            continue
        # The `re2` declaration speaks for libds.a's RE2 and Abseil, so it is
        # held against the two markers alone; `bin/dsc`'s components are judged
        # by `_notice_problems` below and say nothing about the projection.
        regex = [n for n in found if n in MARKERS]
        if declared == "linked" and not regex:
            violations.append((tarball.name,
                               "declares re2 linked and carries neither "
                               "marker — the scan or the fold is broken"))
        text = notices_text(tarball) if notices else None
        violations += [(tarball.name, p) for p in _notice_problems(found, text)]
        if declared == "absent":
            if regex:
                violations.append((tarball.name,
                                   f"declares re2 absent and carries "
                                   f"{', '.join(regex)} — the stub build folded "
                                   f"in what it excludes"))

    # An archive whose provenance does not state the configuration cannot be
    # judged either way, and silently passing it is how a check stops covering
    # the thing it was added for.
    if undecidable:
        print(f"\nnotices: {len(undecidable)} archive(s) carry no `re2` line in "
              f"PROVENANCE.txt, so what they should contain is unknown: "
              f"{', '.join(undecidable)}", file=sys.stderr)
        return 1

    if violations:
        print(f"\nnotices: {len(violations)} archive(s) disagree with "
              f"themselves or ship unnotified code:", file=sys.stderr)
        for name, why in violations:
            print(f"  {name} — {why}", file=sys.stderr)
        print(f"\n  RE2's second condition binds BINARY redistribution and is "
              f"not satisfied by the notice living in a source tree the "
              f"recipient never receives. Stage {NOTICES} into the tarball "
              f"(scripts/release/build_libds_tarball.py) — and an archive that CARRIES code "
              f"its provenance says it excludes is the more serious of the two, "
              f"because its name and its bytes disagree.", file=sys.stderr)
        return 1

    print(f"\nnotices: {len(tarballs)} tarball(s) and {len(wheels)} wheel(s) "
          f"checked; each gives notice for exactly the RE2/Abseil code it "
          f"carries", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
