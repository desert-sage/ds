#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""A platform package of @ds-lang/ds, built, checked, packed and tested on its
row's own host.

    python3 scripts/release/js_native_build.py <version> <platform>-<arch> <out dir> <junit.xml>

release.build's `ds-lang-ds-<platform>-<arch>` steps run this, one per entry of
scripts/dsdb/pack.mjs's PLATFORMS, each placed on the host of the libds row
whose archive it links. In order:

1. `ds.node`: the glue (bindings/js/src/ds.c) linked with the row's archive,
   which the step names in DS_LIBDS_ARCHIVE and reads, and the vendored set,
   compiled with the row's hardening (DS_ROW_HARDEN and DS_ROW_CFI,
   `buildlib.row_hardening`), as the row's wheel links its `_pyds`;
2. `scripts/release/hardening_check.py --shared`, holding `ds.node` to the row
   the step names in DS_WHEEL_ROW, as it holds the row's `_pyds`;
3. the row's `dsc`, which the step names in DS_RELEASE_DSC and reads
   (`release_dsc.take`), held to the provenance version the row's archive
   embeds and stripped as the tarball's is;
4. the package, `@ds-lang/ds-<platform>-<arch>`, by `pack.mjs --platform`,
   written to <out dir>;
5. the package unpacked as npm installs it, and @ds-lang/ds's suite run on the
   native target over what it holds: its `ds.node`, and its `bin/dsc`, which
   compiles the fixtures.

Steps 4 and 5 run on the Node the build image carries.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import _release_paths  # noqa: E402,F401
import buildlib  # noqa: E402
import js_build  # noqa: E402
import release_dsc  # noqa: E402
import vendor  # noqa: E402

check = js_build.check
WORK = check.WORK / "native-package"
PACKER = ROOT / "scripts" / "dsdb" / "pack.mjs"


def _say(msg: str) -> None:
    print(f"=== js native package: {msg} ===", flush=True)


def glue(work: Path) -> Path:
    """`ds.node`, linked with the row's archive and the vendored set, hardened as
    the row is."""
    archive = os.environ.get("DS_LIBDS_ARCHIVE", "").strip()
    if not archive or not (ROOT / archive).is_file():
        raise SystemExit(f"js native package: DS_LIBDS_ARCHIVE is {archive!r}. The step "
                         "names its row's archive and reads it.")
    if not vendor.enabled():
        raise SystemExit("js native package: DS_VENDORED is not set. The package links "
                         "the vendored set, as its row's tarball and wheel do.")
    harden, cfi = buildlib.row_hardening()
    _say(f"ds.node, from {archive}")
    return check.build_native((ROOT / archive).resolve(),
                              [vendor.libprotobuf_c(), *vendor.link_flags(), "-lpthread", "-lm"],
                              work / "ds.node", harden=harden, harden_cfi=cfi)


def hardened(node: Path) -> None:
    """`ds.node` carries the row's mitigations."""
    row = buildlib.wheel_row()
    _say(f"hardening_check --shared ds.node {row}")
    subprocess.run([sys.executable, str(HERE / "hardening_check.py"), "--shared", str(node), row],
                   check=True)


def compiler(work: Path) -> Path:
    """The row's `dsc`, proven to run and stripped. It reports the provenance
    version, `<VERSION>+<sha>`, that the row's archive embeds, as the row's
    wheel holds it (`buildlib.pip_wheel_pyds`); the release's own version is
    the package's."""
    _say("the row's dsc")
    binary = release_dsc.take(buildlib.ds_version())
    dsc = work / "dsc"
    release_dsc.strip_into(binary, dsc, "strip")
    return dsc


def pack(version: str, platform: str, node: Path, dsc: Path, out: Path) -> Path:
    """The package, by pack.mjs --platform; its path."""
    _say(f"pack @ds-lang/ds-{platform}")
    out.mkdir(parents=True, exist_ok=True)
    run = subprocess.run(["node", str(PACKER), "--platform", platform, "--version", version,
                          "--node", str(node), "--dsc", str(dsc), "--out", str(out)],
                         capture_output=True, text=True)
    sys.stdout.write(run.stdout)
    sys.stderr.write(run.stderr)
    if run.returncode != 0:
        raise SystemExit(f"js native package: pack.mjs exited {run.returncode}")
    tgz = out / f"ds-lang-ds-{platform}-{version}.tgz"
    if not tgz.is_file():
        raise SystemExit(f"js native package: pack.mjs wrote no {tgz}")
    return tgz


def unpacked(tgz: Path, platform: str, work: Path) -> Path:
    """The package as npm installs it, under node_modules/@ds-lang/; its
    directory. Every entry is under package/, as npm's are."""
    at = work / "node_modules" / "@ds-lang" / f"ds-{platform}"
    if at.exists():
        shutil.rmtree(at)
    at.mkdir(parents=True)
    with tarfile.open(tgz) as t:
        for m in t.getmembers():
            if not m.name.startswith("package/"):
                raise SystemExit(f"js native package: {tgz.name} holds {m.name}, outside package/")
            m.name = m.name[len("package/"):]
            t.extract(m, at, filter="data")
    for f in ("ds.node", "bin/dsc", "package.json"):
        if not (at / f).is_file():
            raise SystemExit(f"js native package: {tgz.name} holds no package/{f}")
    return at


def build(version: str, platform: str, out: Path, junit: Path) -> None:
    # buildlib.ds_version reads the tree it runs in.
    os.chdir(ROOT)
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    node = glue(WORK)
    hardened(node)
    tgz = pack(version, platform, node, compiler(WORK), out)
    package = unpacked(tgz, platform, WORK)
    installed_dsc = str(package / "bin" / "dsc")
    _say(f"the suite on the native target, over {tgz.name} as installed")
    fixtures = check.compile_fixtures(installed_dsc)
    check.run_suite("native", fixtures, str(junit), native=package / "ds.node",
                    extra_env={"DS_MERCURY_DSC": installed_dsc})
    print(f"js native package: {tgz} ({tgz.stat().st_size} bytes)", flush=True)


def main(argv: list[str]) -> int:
    if len(argv) == 5:
        build(argv[1], argv[2], Path(argv[3]), Path(argv[4]))
        return 0
    print("usage: js_native_build.py <version> <platform>-<arch> <out dir> <junit.xml>",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
