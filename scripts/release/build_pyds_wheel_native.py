#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""build_pyds_wheel_native.py <version> — build the native pyds wheel on THIS host.

pyds is a meson-python C extension linked against libds, so its wheel is
platform- and Python-specific: built natively on each target host (like
scripts/release/build_libds_tarball.py). Not macOS: DS builds no macOS wheel,
and refuses it below.

THIS IS THE amd64, rv64gc, NetBSD AND armv6hf RELEASE ROWS, not a fallback.
`release.build`'s `pyds-wheel-amd64`, `pyds-wheel-rv64gc`,
`pyds-wheel-netbsd-amd64` and `pyds-wheel-armv6hf` run exactly this; the last
is cross-built for the Pi in ds-armv6hf, which its step's DS_WHEEL_CROSS says
and `buildlib.pip_wheel_pyds` reads. Each links its row's archive, which
release.build builds from libds.build on the row's host and the step names in
DS_LIBDS_ARCHIVE (`buildlib.take_row_archive`); the arm64 row does the
same through `build_pyds_wheel.py`. Both end in `buildlib.pip_wheel_pyds`, which
is where the vendored set reaches the wheel.

    python3 scripts/release/build_pyds_wheel_native.py <VERSION> [REPO_ROOT]
Env: PY=python3 (the interpreter to build against, which carries the build
stack below; on NetBSD the step names python3.12, the record's PYTHON).

Prerequisites (provisioned out-of-band, like scripts/release/build_libds_tarball.py):
  - a C AND C++ toolchain (clang/clang++ or gcc/g++) for the glue, which links
    libds.a's ds_re2.o, the C++ RE2 seam;
  - protoc: pyds meson-generates stream_header_pb2;
  - the vendored libprotobuf-c and RE2, which `buildlib.pip_wheel_pyds` puts on
    PKG_CONFIG_PATH. RE2 IS DS's regex ([LREG.7.1] / [LREG.8.1]), not a backend
    choice, so libds.a carries ds_re2.o and every consumer links it;
  - meson, meson-python and ninja, PINNED, in PY's own site-packages: ds-python's
    toolchain on the Linux rows, the record's (scripts/release/netbsd_preflight.py) on
    NetBSD. The build venv inherits them and installs nothing.

It builds the wheel with DS_BUILD_VERSION set to <VERSION>, which meson.build
takes as the version -- as the arm64 row's step does, so both rows report the
same one.
"""
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402
import buildlib  # noqa: E402


def main(argv: list[str]) -> int:
    version = argv[1] if len(argv) > 1 else "dev"
    root = Path(argv[2]) if len(argv) > 2 else REPO
    os.chdir(root)
    env = os.environ

    osname = platform.system()
    if osname == "Darwin":
        # DS builds no macOS wheel. Refused here, where the error names the
        # decision, rather than in meson as a missing protobuf-c.
        print("build_pyds_wheel_native: DS builds no macOS wheel.\n"
              "  This repository builds only platforms whose toolchain it can "
              "pin and rebuild;\n"
              "  macOS's arrives with the OS. A macOS wheel is a downstream "
              "packaging,\n"
              "  without the reproducibility guarantee.",
              file=sys.stderr)
        return 2
    if osname in ("Linux", "NetBSD"):
        extra = env.get("EXTRA_CFLAGS", "")
        py = env.get("PY", "python3")
    else:
        print(f"error: unsupported OS {osname!r}", file=sys.stderr)
        return 1
    env["EXTRA_CFLAGS"] = extra

    # protoc is a baseline build tool, like a C compiler, asserted here so a
    # missing one is a sentence rather than a failure deep inside meson. It is
    # the image's: it generates the `*_pb2.py` this wheel ships, and generated
    # Python is version-checked at import against the pip `protobuf` runtime
    # installed beside it. The C plugin is not this script's: the row's archive
    # was compiled from bodies the coordinator generated with the pinned
    # plugin (release.build's `-D protoc_gen_c`), and the glue runs none.
    if not shutil.which("protoc"):
        print("error: 'protoc' not on PATH — required to build pyds.",
              file=sys.stderr)
        print("           apt-get install protobuf-compiler  (Debian)", file=sys.stderr)
        return 1

    buildlib.clean_pyds_build()
    shutil.rmtree(root / "bindings/python/dist", ignore_errors=True)

    # The row's archive, built from libds.build on this host with the row's
    # toolchain, hardening and provenance version.
    buildlib.take_row_archive()
    # The row's exploit mitigations, as its step names them: the glue carries
    # the ones its archive was built with.
    harden, harden_cfi = buildlib.row_hardening()

    # The version is not stamped into the source. meson.build decides it at
    # configure time (scripts/python/version.py) and takes
    # DS_BUILD_VERSION when it is set, so the wheel's filename, its metadata and
    # `pyds.__version__` are one value -- the one release.build's arm64 row
    # passes the same way. Without a version this builds the provenance form.
    if version != "dev":
        env["DS_BUILD_VERSION"] = version
        print(f"--- version {version} (DS_BUILD_VERSION) ---", flush=True)

    # A throwaway venv over PY's own site-packages, which carry the PINNED build
    # stack, and nothing installed into it; build non-isolated so the extension
    # links the row's archive, just put in-tree. Nothing is installed from an
    # index, so every row builds with the pins it is recorded to carry (and
    # PyPI has no NetBSD `ninja`).
    venv = root / ".pyds-wheel-venv"
    print(f"--- build venv ({py}, its pinned build stack) + wheel ---", flush=True)
    buildlib.sh(py, "-m", "venv", "--system-site-packages", str(venv))
    pip = str(venv / "bin" / "pip")
    # meson-python (non-isolated) runs `meson` and `ninja` from PATH: the venv's
    # interpreter first, then PY's scripts and the host's `ninja` where they are.
    env["PATH"] = f"{venv / 'bin'}:{env['PATH']}"
    for dist in ("meson", "meson-python"):
        if subprocess.run([pip, "show", "--quiet", dist]).returncode:
            print(f"error: {py} carries no {dist}. The wheel builds with the "
                  f"pinned stack in its interpreter's site-packages "
                  f"(ds-python on Linux, scripts/release/netbsd_preflight.py on NetBSD), "
                  f"and installs none of its own.", file=sys.stderr)
            return 1
    if not shutil.which("ninja"):
        print("error: no `ninja` on PATH, which meson runs. The wheel builds "
              "with the pinned one its host carries.", file=sys.stderr)
        return 1
    # Through buildlib, because the wheel has a second half to its build
    # environment when DS_VENDORED is set (PKG_CONFIG_PATH and meson's
    # `-Dvendored=true`), and the arm64 row takes the identical one.
    buildlib.pip_wheel_pyds(pip, harden=harden, harden_cfi=harden_cfi,
                            row=buildlib.wheel_row())

    # The distribution is `ds-lang`, which a wheel's filename spells
    # `ds_lang` (PEP 427's escaping).
    wheels = sorted((root / "dist").glob("ds_lang-*.whl"))
    for whl in wheels:
        print(f"==> {whl} ({whl.stat().st_size} bytes)", flush=True)
    if not wheels:
        print("error: no ds_lang wheel produced in dist/", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
