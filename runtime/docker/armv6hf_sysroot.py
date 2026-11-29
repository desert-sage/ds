#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Install the armv6hf row's Raspberry Pi OS (32-bit) Trixie sysroot from the
build-inputs store.

    python3 runtime/docker/armv6hf_sysroot.py CONTEXT SYSROOT STORE

CONTEXT is the image's build context, laid out as the repository is:
`vendor/sysroot.lock` and `scripts/vendor/deb_snapshot.py`. STORE is where the
build-inputs releases are served (the Dockerfile's BUILD_INPUTS).
ds-armv6hf.Dockerfile runs this once.

Each .deb the lock pins is downloaded from the release the lock's `release`
names into CONTEXT, and held to its digest there before anything reads it
(`deb_snapshot.from_store`): a set with a missing, changed or unpinned file
installs nothing. Then each .deb is unpacked into SYSROOT with `dpkg-deb -x`,
which runs no maintainer script, and the downloads are removed.

An absolute symlink a package carries (`/lib/arm-linux-gnueabihf/...`) names
the target's root, so it is rewritten relative to the link, inside SYSROOT;
left absolute it would resolve into the build image's own /lib. The OS is
merged-/usr, so `lib` is made a link to `usr/lib`, as on the Pi.

Last, the sysroot's Python is described for meson (`build_details`): the pyds
wheel is built against the Pi's Python headers, and the interpreter that runs
the build is the image's own, of another architecture and version.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

SECTION = "raspberry-pi-os-32bit-trixie-armhf"

# Links libgcc-14-dev carries to runtimes the set leaves out: the sanitizers'
# and OpenMP's, which no armv6hf build links. Any other dangling link is a
# broken sysroot and stops the install.
EXPECTED_DANGLING = {
    "usr/lib/gcc/arm-linux-gnueabihf/14/libasan.so",
    "usr/lib/gcc/arm-linux-gnueabihf/14/libubsan.so",
    "usr/lib/gcc/arm-linux-gnueabihf/14/libgomp.so",
    # The Python packages' documentation directories, links to those of
    # libpython3.13-minimal and -stdlib, which the set leaves out: no build
    # reads documentation.
    "usr/share/doc/libpython3.13",
    "usr/share/doc/libpython3.13-dev",
}


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print((__doc__ or "").split("\n\n")[1], file=sys.stderr)
        return 2
    ctx, root, store = Path(argv[1]).resolve(), Path(argv[2]), argv[3]
    sys.path.insert(0, str(ctx / "scripts" / "vendor"))
    import deb_snapshot  # noqa: E402

    lock = ctx / "vendor" / "sysroot.lock"
    debs_dir = ctx / "debs"
    debs = deb_snapshot.from_store(SECTION, store, debs_dir, lock)
    if len(debs) != len(deb_snapshot.packages(deb_snapshot.section(SECTION, lock))):
        sys.exit("armv6hf_sysroot: the lock pins a different number of files "
                 "than it asks packages for")

    root.mkdir(parents=True, exist_ok=True)
    for deb in debs:
        subprocess.run(["dpkg-deb", "-x", str(deb), str(root)], check=True)
        print(f"armv6hf_sysroot: {deb.name}", flush=True)
    shutil.rmtree(debs_dir)

    lib = root / "lib"
    if not lib.exists() and not lib.is_symlink():
        lib.symlink_to("usr/lib")

    rewritten = 0
    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            p = Path(dirpath) / name
            if not p.is_symlink():
                continue
            target = os.readlink(p)
            if not target.startswith("/"):
                continue
            inside = root / target.lstrip("/")
            p.unlink()
            p.symlink_to(os.path.relpath(inside, p.parent))
            rewritten += 1

    # Every link now resolves inside SYSROOT, but the few EXPECTED_DANGLING names.
    dangling = {p.relative_to(root).as_posix() for p in root.rglob("*")
                if p.is_symlink() and not p.exists()}
    print(f"armv6hf_sysroot: {len(debs)} packages into {root}; {rewritten} "
          f"absolute links made relative; {len(dangling)} dangling, as expected",
          flush=True)
    if dangling != EXPECTED_DANGLING:
        sys.exit("armv6hf_sysroot: dangling links differ from those expected:\n"
                 f"  unexpected: {sorted(dangling - EXPECTED_DANGLING)}\n"
                 f"  missing:    {sorted(EXPECTED_DANGLING - dangling)}")
    # The Python headers are the row's pyds wheel's: Python.h, and the armhf
    # pyconfig.h it includes, whose sizes are the target's.
    for need in ("usr/include/stdio.h", "usr/lib/arm-linux-gnueabihf/crt1.o",
                 "usr/lib/arm-linux-gnueabihf/libc.so",
                 "usr/include/c++/14/vector",
                 "usr/include/python3.13/Python.h",
                 "usr/include/arm-linux-gnueabihf/python3.13/pyconfig.h"):
        if not (root / need).exists():
            sys.exit(f"armv6hf_sysroot: the sysroot has no {need}")
    out = build_details(root)
    print(f"armv6hf_sysroot: {out.relative_to(root)} describes the sysroot's "
          f"Python {json.loads(out.read_text())['language']['version']}",
          flush=True)
    return 0


# The OS's triple: Debian's multiarch directory, and the tail of the extension
# suffix its CPython builds with.
TRIPLE = "arm-linux-gnueabihf"
# What Python's sysconfig.get_platform() says on the Pi Zero: `linux-` and the
# kernel's machine, which an ARM1176 reports as armv6l.
PLATFORM = "linux-armv6l"


def build_details(root: Path) -> Path:
    """Write the sysroot's Python as PEP 739 describes one, where CPython 3.14
    installs its own: `usr/lib/python3.N/build-details.json`.

    The OS's Python 3.13 installs none, and its sysconfig data is in
    libpython3.13-stdlib, which the set leaves out. So every value is read from
    the headers the set installs (`patchlevel.h`) or follows from the OS's
    triple, and each path it names is held to exist. Paths are relative to
    `base_prefix`, which is relative to the file, so the description does not
    depend on where the sysroot is installed.

    meson reads it as `python.build_config`: the version, the extension
    suffixes, the headers' directory and whether extensions link libpython
    (Debian's do not). The interpreter running meson then answers nothing about
    the target."""
    usr = root / "usr"
    level = (usr / "include" / "python3.13" / "patchlevel.h").read_text()

    def define(name: str) -> str:
        m = re.search(rf"^#define\s+{name}\s+(\S+)", level, re.M)
        if not m:
            sys.exit(f"armv6hf_sysroot: patchlevel.h defines no {name}")
        return m.group(1)

    major, minor, micro, serial = (int(define(f"PY_{k}")) for k in
                                   ("MAJOR_VERSION", "MINOR_VERSION",
                                    "MICRO_VERSION", "RELEASE_SERIAL"))
    level_name = define("PY_RELEASE_LEVEL").removeprefix("PY_RELEASE_LEVEL_")
    release = {"ALPHA": "alpha", "BETA": "beta", "GAMMA": "candidate",
               "FINAL": "final"}.get(level_name)
    if release is None:
        sys.exit(f"armv6hf_sysroot: patchlevel.h's release level is {level_name}")
    hexlevel = {"alpha": 0xA, "beta": 0xB, "candidate": 0xC, "final": 0xF}[release]
    version = {"major": major, "minor": minor, "micro": micro,
               "releaselevel": release, "serial": serial}
    short = f"{major}.{minor}"
    ext = f".cpython-{major}{minor}-{TRIPLE}.so"
    details = {
        "schema_version": "1.0",
        "base_prefix": "../..",
        "platform": PLATFORM,
        "language": {"version": short, "version_info": version},
        "implementation": {
            "name": "cpython",
            "version": version,
            "hexversion": (major << 24 | minor << 16 | micro << 8
                           | hexlevel << 4 | serial),
            "cache_tag": f"cpython-{major}{minor}",
        },
        "abi": {"flags": [], "extension_suffix": ext,
                "stable_abi_suffix": ".abi3.so"},
        "suffixes": {"source": [".py"], "bytecode": [".pyc"],
                     "extensions": [ext, ".abi3.so", ".so"]},
        "libpython": {
            "dynamic": f"lib/{TRIPLE}/libpython{short}.so.1.0",
            "link_extensions": False,
        },
        "c_api": {"headers": f"include/python{short}"},
    }
    for rel in (details["libpython"]["dynamic"],
                f"{details['c_api']['headers']}/Python.h",
                f"include/{TRIPLE}/python{short}/pyconfig.h"):
        if not (usr / rel).exists():
            sys.exit(f"armv6hf_sysroot: build-details.json would name "
                     f"usr/{rel}, which the sysroot does not hold")
    out = usr / "lib" / f"python{short}" / "build-details.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(details, indent=2) + "\n")
    return out


if __name__ == "__main__":
    sys.exit(main(sys.argv))
