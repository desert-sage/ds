#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""pypi_tags.py — the wheel platform tags PyPI takes, and putting one on a wheel.

PyPI refuses a Linux wheel tagged `linux_<arch>`: it takes `manylinux_X_Y_<arch>`
and `musllinux_X_Y_<arch>` for the architectures in warehouse's
`warehouse/utils/wheel.py` (`_manylinux_arches`, `_musllinux_arches`), and no
NetBSD tag at all. `pypi_takes` holds that rule for the tags DS builds, and is
conservative: a tag it does not know is refused, never assumed.

A `ds-lang` wheel builds as `linux_<arch>`. Its release step measures the tag its
extension is consistent with (`auditwheel show`, read by `auditwheel_tag`),
holds it to the one `release.build` names, and puts that tag on the wheel
(`retag`): the filename, the `Tag:` lines of its `WHEEL` file, and that file's
`RECORD` row. Nothing else in the archive moves.
"""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import re
import zipfile
from pathlib import Path

# warehouse/utils/wheel.py's `_manylinux_arches` (`_jointlinux_arches` and
# `ppc64`) and `_musllinux_arches` (`_jointlinux_arches`).
_JOINT_ARCHES = frozenset({"x86_64", "i686", "aarch64", "armv7l", "ppc64le",
                           "s390x", "riscv64"})
_ARCHES = {"manylinux": _JOINT_ARCHES | {"ppc64"}, "musllinux": _JOINT_ARCHES}
_LINUX_TAG = re.compile(r"(?P<libc>many|musl)linux_(?P<major>\d+)_(?P<minor>\d+)"
                        r"_(?P<arch>[a-z0-9_]+)")

def pypi_takes(plat: str) -> bool:
    """Whether PyPI accepts a wheel whose platform tag is `plat`."""
    if plat == "any":
        return True
    m = _LINUX_TAG.fullmatch(plat)
    return bool(m) and m["arch"] in _ARCHES[m["libc"] + "linux"]


_CONSISTENT = re.compile(
    r'is consistent with the following platform tag: "([^"\s]+)"')


def auditwheel_tag(output: str) -> str:
    """The tag `auditwheel show` says a wheel is consistent with.

    auditwheel wraps its lines, so the text is read with its whitespace folded.
    Output that names no tag is refused: a wheel this cannot measure is not
    given a tag on a guess."""
    found = _CONSISTENT.findall(" ".join(output.split()))
    if len(found) != 1:
        raise SystemExit(
            "pypi_tags: `auditwheel show` named no platform tag the wheel is "
            "consistent with" + (f" (it named {found})" if found else "") +
            f". Its output:\n{output}")
    return found[0]


# PEP 427's filename, with no build tag: DS's wheels carry none.
_WHEEL_NAME = re.compile(r"(?P<head>[^-]+-[^-]+-[^-]+-[^-]+)-(?P<plat>[^-]+)\.whl")


def wheel_plat(name: str) -> str:
    """A wheel filename's platform tag."""
    m = _WHEEL_NAME.fullmatch(name)
    if not m:
        raise SystemExit(f"pypi_tags: {name} is not a wheel filename with a "
                         f"single platform tag and no build tag")
    return m["plat"]


def _record_hash(data: bytes) -> str:
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest())
    return "sha256=" + digest.rstrip(b"=").decode()


def retag(wheel: Path, plat: str) -> Path:
    """Put `plat` on `wheel` in place of its one platform tag; the new path.

    The `WHEEL` file's `Tag:` lines and its `RECORD` row change with the
    filename, and every other entry is copied as it was, with its own
    timestamp, attributes and compression, in the same order. The old file is
    removed. A tag PyPI would not take is refused, and so is a wheel whose
    `Tag:` lines do not all end in the filename's platform."""
    if not pypi_takes(plat):
        raise SystemExit(f"pypi_tags: PyPI does not take the platform tag "
                         f"{plat!r}, so no wheel is given it")
    old = wheel_plat(wheel.name)
    if old == plat:
        return wheel
    out = wheel.with_name(wheel.name[:-len(f"{old}.whl")] + f"{plat}.whl")

    with zipfile.ZipFile(wheel) as zin:
        infos = zin.infolist()
        names = [i.filename for i in infos]
        wheel_files = [n for n in names if re.fullmatch(r"[^/]+\.dist-info/WHEEL", n)]
        records = [n for n in names if re.fullmatch(r"[^/]+\.dist-info/RECORD", n)]
        if len(wheel_files) != 1 or len(records) != 1:
            raise SystemExit(f"pypi_tags: {wheel.name} has {wheel_files} as its "
                             f"WHEEL file and {records} as its RECORD; one each")
        meta, record = wheel_files[0], records[0]

        lines = zin.read(meta).decode().splitlines(keepends=True)
        tags = [ln for ln in lines if ln.startswith("Tag: ")]
        if not tags or any(not ln.rstrip("\r\n").endswith(f"-{old}") for ln in tags):
            raise SystemExit(f"pypi_tags: {wheel.name}'s {meta} carries the tags "
                             f"{[t.strip() for t in tags]}, not all for {old}")
        new_meta = "".join(
            ln.rstrip("\r\n")[:-len(old)] + plat + ln[len(ln.rstrip("\r\n")):]
            if ln.startswith("Tag: ") else ln
            for ln in lines).encode()

        rows = list(csv.reader(io.StringIO(zin.read(record).decode())))
        hits = [r for r in rows if r and r[0] == meta]
        if len(hits) != 1:
            raise SystemExit(f"pypi_tags: {wheel.name}'s RECORD has "
                             f"{len(hits)} rows for {meta}; one")
        hits[0][1:3] = [_record_hash(new_meta), str(len(new_meta))]
        buf = io.StringIO()
        csv.writer(buf, lineterminator="\n").writerows(rows)
        new_record = buf.getvalue().encode()

        replaced = {meta: new_meta, record: new_record}
        with zipfile.ZipFile(out, "w") as zout:
            for info in infos:
                data = (replaced[info.filename] if info.filename in replaced
                        else zin.read(info.filename))
                zout.writestr(info, data, compress_type=info.compress_type)
    wheel.unlink()
    return out
