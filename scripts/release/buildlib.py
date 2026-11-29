#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Shared helpers for the release graph's build steps: the protoc proto_gen
step, version resolution, hardening and the harness. Run from the repo root
(/ds) in a build or test image.

ds_version() is the SEAM to the version script: it subprocesses the Python
scripts/build/ds-version.py — the ONE version derivation — so a change there
touches only this function, not the callers. pyds takes its version at build
time instead (scripts/python/version.py): DS_BUILD_VERSION when
set, the same derivation otherwise.
"""
from __future__ import annotations

import contextlib
import fcntl
import glob
import hashlib
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402


def sh(*argv: str, cwd: str | None = None, env: dict | None = None) -> None:
    print("+ " + " ".join(argv), flush=True)
    subprocess.run(list(argv), check=True, cwd=cwd, env=env)


def ds_version(clean: bool = False) -> str:
    """Build version from scripts/build/ds-version.py (VERSION, or VERSION.<sha>)."""
    argv = ["python3", "scripts/build/ds-version.py", "."] + (["--clean"] if clean else [])
    return subprocess.run(argv, check=True, capture_output=True, text=True).stdout.strip()


def have_harness_substrate() -> bool:
    """Can `python3 -m build_unit` start here already?

    Asked of the interpreter as the harness starts it, with `harness_env()`'s
    PYTHONPATH: build-unit, and the pinned pyds it runs in, both import.
    Asking that is cheaper and more honest than looking for files on disk.
    """
    return subprocess.run([HARNESS_PYTHON, "-c", "import build_unit, pyds"],
                          env=harness_env(), capture_output=True).returncode == 0


# ── exploit mitigations ──────────────────────────────────────────────────────
#
# libds.build's `harden` default, the portable set every hosted gcc takes. The
# binding glue linked against libds (`_pyds`, `ds.node`) takes the same
# set, so this is its one statement on the build side. It must equal
# libds.build's param, meson.options' `harden` and scripts/js/check.py's copy.
HARDEN = ("-fstack-protector-strong -D_FORTIFY_SOURCE=3 "
          "-fstack-clash-protection -ftrivial-auto-var-init=zero")

# The architecture's control-flow protection, by machine. gcc refuses each
# switch on the other architecture.
CFI = {"x86_64": "-fcf-protection=full",
       "aarch64": "-mbranch-protection=standard"}


def harden_cfi(machine: str) -> str:
    """The architecture's control-flow protection, libds.build's `harden_cfi`
    and the binding glue's, for the machine a gate runs on.

    gcc refuses each flag on the other architecture, so the value is chosen by
    machine. AN UNKNOWN MACHINE IS AN ERROR, NOT EMPTY: an empty value builds
    an object without CET or BTI, which strips them from every program that
    links it, while every step stays green. Only a machine hardening_check's
    NO_CFI names, with its reason, the release rows' one statement of it,
    takes none."""
    from hardening_check import NO_CFI
    if machine in NO_CFI:
        return ""
    if machine not in CFI:
        raise SystemExit(
            f"buildlib: no control-flow protection is named for machine "
            f"{machine!r}; libds and its glue are not built without one. Add "
            f"it to harden_cfi, or say why it has none in hardening_check's "
            f"NO_CFI.")
    return CFI[machine]


# A release row's `harden`, by profile, which release.build states per row. A
# row names a profile rather than the flags, so the portable set keeps its one
# statement (`HARDEN`, equal to libds.build's) instead of a copy per row, and
# `row_hardening` can refuse a row that names none.
HARDEN_PROFILES = {
    "portable": HARDEN,
    # musl's FORTIFY is fortify-headers 1.1 (ds-musl has it through
    # build-base), which has no level 3: its checks take the static
    # __builtin_object_size.
    "musl": HARDEN.replace("-D_FORTIFY_SOURCE=3", "-D_FORTIFY_SOURCE=2"),
    # wasm32 has no CET or BTI, and no stack protector or FORTIFY; a
    # microcontroller's stack protector needs the integrator's
    # `__stack_chk_guard`.
    "none": "",
}


def row_hardening(environ=os.environ) -> tuple[str, str]:
    """A release row's `harden` and `harden_cfi`, from the two names its step
    sets: `DS_ROW_HARDEN`, a `HARDEN_PROFILES` entry, and `DS_ROW_CFI`, a
    `CFI` switch or `none`.

    BOTH ARE REQUIRED, and a name not in the tables is refused. A row that set
    neither would build the Makefile's default, the portable set with no CFI:
    an archive that strips CET or BTI from every program linking it, with
    every step green."""
    profile = environ.get("DS_ROW_HARDEN", "")
    cfi = environ.get("DS_ROW_CFI", "")
    if profile not in HARDEN_PROFILES:
        raise SystemExit(
            f"buildlib: DS_ROW_HARDEN is {profile!r}. A release row names its "
            f"hardening, one of {', '.join(HARDEN_PROFILES)}, in "
            f"release.build.")
    if cfi != "none" and cfi not in CFI.values():
        raise SystemExit(
            f"buildlib: DS_ROW_CFI is {cfi!r}. A release row names its "
            f"control-flow protection, one of {', '.join(CFI.values())}, or "
            f"`none` with the reason in release.build.")
    return HARDEN_PROFILES[profile], "" if cfi == "none" else cfi


def release_libds_params() -> list[str]:
    """The `-D` a release graph's libds rows need, for every driver of
    release.build: scripts/release/release_coord.py and the buildfiles
    gate's dry run.

    * `protoc` and `protoc_gen_c`: the pinned generator, protobuf's `protoc`
      running protobuf-c's `protoc-gen-c` plugin, both from the coordinator
      image's own vendored set. The protoc steps run on the coordinator once
      per set, and every row compiles their bodies against the
      `libprotobuf-c.h` it ships, whose version guards refuse another
      generator's output. The image's `protoc` and `protoc-gen-c` on PATH are
      Debian's, which are the gates' and not the pin's.

    Not the provenance version. Every `-D` is in every step's key, so a
    `<version>+<sha>` here would move every key at every commit and nothing
    could be carried. Each row's archive takes it from the header release.build's
    `libds-version-header` step writes, which only its version object reads.
    """
    import vendor                                 # this directory is on sys.path
    return ["-D", f"protoc={vendor.protoc()}",
            "-D", f"protoc_gen_c={vendor.protoc_gen_c()}"]


def wheel_row(environ=os.environ) -> str:
    """A wheel row's name, `DS_WHEEL_ROW`, which its step sets: the row whose
    `_pyds` `hardening_check.WHEEL_EXPECTED_ABSENT` describes.

    REQUIRED, and a name the table does not hold is refused. Without it the
    shipped `_pyds` is judged against CI's glue, which links no vendored
    protobuf-c, and every wheel fails on what its own row is known to lack."""
    import hardening_check                        # this directory is on sys.path
    row = environ.get("DS_WHEEL_ROW", "")
    if row not in hardening_check.WHEEL_EXPECTED_ABSENT:
        raise SystemExit(
            f"buildlib: DS_WHEEL_ROW is {row!r}. A wheel row names itself, one "
            f"of {', '.join(hardening_check.WHEEL_EXPECTED_ABSENT)} "
            f"(hardening_check.WHEEL_EXPECTED_ABSENT).")
    return row


# Where bindings/python/meson.build finds the archive it links
# (`cc.find_library(dirs: [libds_dir])`).
PYDS_LIBDS_A = Path("runtime/src/libds/libds.a")


def take_row_archive(environ=os.environ) -> Path:
    """A release wheel's libds.a: its row's archive, named by the step in
    `DS_LIBDS_ARCHIVE`, put where the pyds build links it.

    release.build builds each row's archive from libds.build on the row's host
    (`.build/libds-release/<triple>/libds.a`), with the row's toolchain,
    hardening and provenance version, and the wheel step reads it. So a wheel
    links the archive its row's tarball packs, compiled once.

    REQUIRED. A wheel step that names none would link whatever `libds.a` the
    checkout holds, or none, and meson's lookup cannot tell an archive from
    another row or another commit from the right one."""
    archive = environ.get("DS_LIBDS_ARCHIVE", "").strip()
    if not archive:
        raise SystemExit("buildlib: no DS_LIBDS_ARCHIVE. A release wheel links "
                         "its row's archive, which its step names and reads "
                         "(release.build's LibdsArchive).")
    if not Path(archive).is_file():
        raise SystemExit(f"buildlib: DS_LIBDS_ARCHIVE names {archive}, which is "
                         f"not there. The step reads its row's archive, so "
                         f"build-unit should have built it first.")
    PYDS_LIBDS_A.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(archive, PYDS_LIBDS_A)
    print(f"--- libds.a: the row's archive, {archive} -> {PYDS_LIBDS_A} ---",
          flush=True)
    return PYDS_LIBDS_A


# ── build-unit, the harness, installed from its own published release ────────
#
# It is not in this repository. It lives in ds-lang/build-unit and ships a signed
# wheel; this pins which one, by version AND by digest.
#
# THE DIGEST IS THE POINT, not belt and braces. A version alone says which
# release was asked for; the digest says which bytes arrived. Without it a gate
# takes whatever the network hands back, and "the build system" is the last thing
# that should be decided by a download.
#
# Pinned rather than latest for the same reason every other dependency here is:
# a gate that silently changes what schedules it is not measuring the commit
# under test. Moving to a new build-unit is an edit here, gated like any other.
BUILD_UNIT_VERSION = "1.0.6"
BUILD_UNIT_SHA256 = "4a8ebfce2e5f84d88a379e09f7dfafc585e6db0c083ecbc047e599210e206ea7"
# The DS this build-unit release was built and tested against — build-unit's own
# `ci/substrate.py` DS_VERSION at its release tag. Stated rather than derived from
# BUILD_UNIT_VERSION: the two were different strings from build-unit 0.13.2 to
# 0.13.9 (all on DS 0.13.1), and build-unit 0.18.0 is numbered for its DS by
# choice, which a later release need not repeat.
BUILD_UNIT_BUILT_AGAINST = "1.0.0"
# Where build-unit's releases are served: its public repository's. Each wheel is
# `<this>/v<version>/build_unit-<version>-py3-none-any.whl`, and
# $DS_BUILD_UNIT_RELEASES names another place serving the same releases. The
# digest above is what is checked, wherever the bytes come from.
BUILD_UNIT_RELEASES = "https://github.com/desert-sage/build-unit/releases/download"
BUILD_UNIT_RELEASES_ENV = "DS_BUILD_UNIT_RELEASES"

# ── THE HARNESS SUBSTRATE: the DS that build-unit RUNS ON ────────────────────
#
# build-unit is a DS program. `cli.py` compiles `rules/scheduler.ds` at run
# time with the `dsc` bundled in the importable `pyds` (`pyds/bin/dsc`;
# `DS_MERCURY_DSC`, which names the product's compiler here, does not move
# it), and runs the result in that `pyds`'s engine, so the wheel alone does not
# say which build-unit runs. The wheel and the DS it is compiled against are
# the harness together, and this is the second half.
#
# THE PIN IS REQUIRED. The wheel holds the scheduler it was built with, and the
# branch's compiler need not parse it, so an unpinned run is broken, not merely
# less hermetic.
#
# ONE SUBSTRATE, ONE FACT. The harness runs on exactly the DS the pinned
# build-unit was built against (BUILD_UNIT_BUILT_AGAINST above), so the two move
# together or not at all. build-unit's version is not that DS version, and
# `test_harness_ref` asserts the substrate against the stated fact.
HARNESS_DS_VERSION = "1.0.0"
# THE HARNESS RUNS ON THE IMAGE'S `python3`: 3.12 in ds-test, 3.14 in
# ds-check. HARNESS_PYDS_WHEELS below are cp312-abi3 from DS 1.0.0, which
# install on both, and build-unit's floor is 3.12. A bare name, so each image
# answers it with its own interpreter.
HARNESS_PYTHON = "python3"
# ONE WHEEL PER ARCHITECTURE, AND NO COMPILER WHEEL. The compiler is the
# Mercury `dsc`, which ships inside the `pyds` package (`pyds/bin/dsc`), so the
# substrate is `pyds` alone. The distribution is `ds_lang`, and the package it
# installs is `pyds`, a native extension whose wheel carries a platform tag.
# Keyed by `platform.machine()` and listed rather than formatted, so an
# architecture with no published wheel fails here, by name, instead of 404ing
# halfway through a gate. The digests are DS v1.0.0's SHA256SUMS rows, which
# the pinned build-unit's `ci/substrate.py` pins too, and PyPI serves the same
# bytes (HARNESS_WHEEL_URLS). A Linux wheel is tagged manylinux_2_39: glibc
# 2.39 is the floor of the images the harness runs in, and
# `_verify_substrate` refuses one below it by name.
HARNESS_PYDS_WHEELS = {
    "x86_64": (f"ds_lang-{HARNESS_DS_VERSION}-cp312-abi3-manylinux_2_39_x86_64.whl",
               "eee80e5eeb6fe62d70b45a5bbfb7fb800fa03a0c0d3cbf82365a1911cc7007fe"),
    "aarch64": (f"ds_lang-{HARNESS_DS_VERSION}-cp312-abi3-manylinux_2_39_aarch64.whl",
                "cc452623dd470dc8f1c0f9f8cb5cbc11cf6845c67a4de4e52ccd4f97cc831d8d"),
    # The conformance corpus runs on build-rv64gc-linux from this wheel. NetBSD
    # has no row yet at all.
    "riscv64": (f"ds_lang-{HARNESS_DS_VERSION}-cp312-abi3-manylinux_2_39_riscv64.whl",
                "a77589c329de4823cb62fb5c2ed514625606b7a639b7db65768638cf315428f9"),
}
# build-unit's loader and step-sugar expander build DS as `ds_ast` nodes from
# 1.0.0 (ds-lang/build-unit#67), so the substrate carries `ds_ast` beside pyds:
# the pure wheel of the same DS release, and the same digest build-unit's
# `ci/substrate.py` pins.
HARNESS_AST_WHEEL = (f"ds_lang_ast-{HARNESS_DS_VERSION}-py3-none-any.whl",
                     "b6ae9018797b4f6125d27a4d9713d8d16c14c403e43fddde5ef6c83a4cf0ade9")
# Where each substrate wheel is served: PyPI, which published DS 1.0.0's wheels
# byte for byte. A file's PyPI address is not derivable from its name, so each
# is stated, and `test_harness_ref` holds this table to the wheels above.
HARNESS_WHEEL_URLS = {
    "ds_lang-1.0.0-cp312-abi3-manylinux_2_39_x86_64.whl":
        "https://files.pythonhosted.org/packages/0c/bc/08653a89f3de163e474ef0ddd680a5e3ab90d6c611535898e74614353d01/ds_lang-1.0.0-cp312-abi3-manylinux_2_39_x86_64.whl",
    "ds_lang-1.0.0-cp312-abi3-manylinux_2_39_aarch64.whl":
        "https://files.pythonhosted.org/packages/ed/78/075786fd1f8e3d0840bb2bbda61b3e9472f3953b7dd8fd48eff25d666e99/ds_lang-1.0.0-cp312-abi3-manylinux_2_39_aarch64.whl",
    "ds_lang-1.0.0-cp312-abi3-manylinux_2_39_riscv64.whl":
        "https://files.pythonhosted.org/packages/89/17/b2e2527723e5b6235608a1cae353f0dca72d2b6fd34fcffaac3aded59a6a/ds_lang-1.0.0-cp312-abi3-manylinux_2_39_riscv64.whl",
    "ds_lang_ast-1.0.0-py3-none-any.whl":
        "https://files.pythonhosted.org/packages/af/c5/333b5b2b5a55d91ff4c2a51f4e687d47412c9cc2ac48226a3c9b0f391bd0/ds_lang_ast-1.0.0-py3-none-any.whl",
}


def _build_unit_url() -> str:
    """The pinned wheel's address: BUILD_UNIT_RELEASES's, or
    $DS_BUILD_UNIT_RELEASES's where it is set."""
    store = os.environ.get(BUILD_UNIT_RELEASES_ENV, "").strip() or BUILD_UNIT_RELEASES
    return (f"{store.rstrip('/')}/v{BUILD_UNIT_VERSION}/"
            f"build_unit-{BUILD_UNIT_VERSION}-py3-none-any.whl")


def _ds_asset_url(name: str) -> str:
    """Where the substrate wheel `name` is served (HARNESS_WHEEL_URLS)."""
    if name not in HARNESS_WHEEL_URLS:
        raise SystemExit(f"buildlib: {name} has no address in HARNESS_WHEEL_URLS")
    return HARNESS_WHEEL_URLS[name]


def fetch_build_unit(dest: Path | None = None) -> Path:
    """Fetch the pinned build-unit wheel and check its digest. Installs nothing.

    REFUSES ON A DIGEST MISMATCH rather than warning. The alternative is a build
    system nobody chose, installed because a URL answered — and every artifact
    downstream would carry its output while every check would report green.

    Separate from `install_build_unit` for the images that cannot install it:
    ds-musl has no pip, so a probe there reads one module out of the wheel's
    bytes instead.
    """
    name = f"build_unit-{BUILD_UNIT_VERSION}-py3-none-any.whl"
    src = _pinned_wheel(name, _build_unit_url(), BUILD_UNIT_SHA256)
    dest = dest or Path(".build") / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.resolve() != src.resolve():
        shutil.copyfile(src, dest)
    return dest


def install_build_unit(dest: Path | None = None) -> None:
    """Fetch the pinned build-unit wheel (`fetch_build_unit`), install it.

    `--no-deps` because build-unit declares `pyds`, and this repository is in
    the middle of building it. Without it pip would go to an
    index for the two things the substrate has just made from source, and the
    harness would run against a different pair than the product.
    """
    dest = fetch_build_unit(dest)
    # And `ds_ast`, which build-unit's loader and expander import: the pinned
    # pure wheel of the harness's DS, as the
    # substrate carries it. `--no-deps` drops build-unit's declaration of it,
    # so without this `import build_unit.expand` fails on every interpreter
    # this installs into.
    ast = _fetch_pinned(*HARNESS_AST_WHEEL, dest=dest.parent)
    # `--user`: into the user site under /ds/.build/home, the home the scaffold
    # gives the container user, which every interpreter in the container puts
    # on sys.path ahead of site-packages. A coordinator runs as the ssh
    # user and cannot write the image's site-packages.
    sh(HARNESS_PYTHON, "-m", "pip", "install", "--user", "--no-deps",
       "--force-reinstall", "-q", str(dest), str(ast))
    # The SAME wheel into the steps' interpreter too, wherever the harness runs
    # on another (HARNESS_PYTHON). Steps import `build_unit.expand` as a
    # library to read buildfiles as text, and it is pure Python. `--ignore-requires-python` because build-unit's floor is its pyds
    # substrate's; nothing on this interpreter runs the harness. In the images
    # the two are one CPython, the image's `python3`, and this installs nothing.
    if os.path.realpath(shutil.which(HARNESS_PYTHON) or HARNESS_PYTHON) != \
            os.path.realpath(sys.executable):
        sh(sys.executable, "-m", "pip", "install", "--user", "--no-deps",
           "--force-reinstall", "--ignore-requires-python", "-q", str(dest), str(ast))


def build_harness_substrate(*, skip_if_present: bool = False) -> None:
    """The harness's entry fee: the pinned build-unit wheel, on the pinned DS.

    BOTH HALVES ARE PUBLISHED ARTIFACTS, and nothing here is built. build-unit
    runs in the pinned DS's own pyds (`harness_substrate`, put first on PYTHONPATH
    by `harness_env`), and arrives as its own pinned wheel. The libds every
    gate tests is the graph's: the `libds.a` step builds it from `libds.build`,
    and `env.stamp` installs the pyds the gates run over it. DS builds no
    libds with make; the generated Makefile is for downstream users.
    """
    if skip_if_present and have_harness_substrate():
        print("=== harness substrate already present — skipping ===", flush=True)
        return
    harness_substrate()
    install_build_unit()


def harness(*args: str) -> list[str]:
    """The argv prefix for the Python harness. There is no other one.

    The INTERPRETER is `HARNESS_PYTHON`, not a venv's, even for a pinned
    harness: the pinned packages arrive on `PYTHONPATH` (see `harness_env`)
    rather than in a venv. A venv would have to re-acquire meson/ninja/
    meson-python to build `_pyds`, and — worse — a venv on `PATH` would capture
    the STEPS too. Steps' argv say `python3`, and inside a container that has to
    resolve to the image's interpreter, which is the PRODUCT's. Pinning the
    steps as well as the scheduler is the same defect with the sign flipped, and
    it would still read green.
    """
    return [HARNESS_PYTHON, "-m", "build_unit", *args]


def harness_env(env: dict | None = None, roots: list[str] | None = None) -> dict:
    """`env` with build_unit reachable — it is not installed until P7.

    `roots`, the harness to put on `PYTHONPATH` AHEAD of everything else, are
    the pinned substrate unless the caller names others.
    `PYTHONPATH` precedes site-packages, so the pinned pair wins over whatever
    the worktree installed, so this needs no venv.
    """
    e = dict(env if env is not None else os.environ)
    # NOTHING FOR build_unit ITSELF. It is installed from its published wheel
    # (`install_build_unit`) and resolves from site-packages like any other
    # dependency. A directory named `build_unit` on the path would shadow the
    # installed harness.
    # The pinned substrate, unless the caller hands other roots: the wheel's
    # scheduler is compiled against the pinned DS, not this branch's compiler.
    if roots is None:
        roots = [harness_substrate()]
    e["PYTHONPATH"] = os.pathsep.join(
        p for p in (*roots, e.get("PYTHONPATH", "")) if p)
    # NO STEP HAS A WALL CLOCK: a step that can hang is fixed or disabled,
    # never given a timeout. build-unit bounds a step at an hour unless this is
    # 0 (build-unit's `running/environment.md`, *BUILD_STEP_TIMEOUT*), and the
    # riscv64 rows' vendored protobuf build takes longer. Every build-unit DS
    # starts takes its environment from here, so it is 0 for all of them.
    e["BUILD_STEP_TIMEOUT"] = NO_STEP_TIMEOUT
    return e


NO_STEP_TIMEOUT = "0"


HARNESS_STORE_ENV = "DS_HARNESS_STORE"
_DEFAULT_HARNESS_STORE = Path("/ds-cache/harness")


def _libc_tag() -> str:
    """The C library this interpreter runs against — a key dimension.

    THE SUBSTRATE IS A NATIVE ARTIFACT AND THE STORE IS SHARED. `pyds` is a
    compiled extension, so the substrate is only usable on a libc at least as
    new as the one its wheel was built against. `/ds-cache/harness` is mounted
    into every image, so without the libc in the key two images of one
    architecture would share an entry built for whichever came first: an
    entry from a glibc 2.41 image does not load in a glibc 2.35 one.

    `os.confstr` is asked first because it is the libc's own answer.
    `platform.libc_ver()` reads version strings out of the executable and is
    the fallback. A libc that answers neither shares one `unknown` bucket.
    """
    try:
        v = os.confstr("CS_GNU_LIBC_VERSION")   # e.g. "glibc 2.35"
    except (AttributeError, OSError, ValueError):
        v = None
    if not v:
        lib, ver = platform.libc_ver()
        v = f"{lib} {ver}" if lib and ver else ""
    return re.sub(r"[^0-9A-Za-z.]+", "-", v).strip("-") or "libc-unknown"


def _harness_store() -> Path:
    env = os.environ.get(HARNESS_STORE_ENV)
    if env:
        return Path(env)
    parent = _DEFAULT_HARNESS_STORE.parent
    return _DEFAULT_HARNESS_STORE if parent.is_dir() else Path(".build/harness")


def _builder_fingerprint() -> str:
    """A digest of THIS FILE, which is the recipe the substrate is built by.

    A key of the sources alone says which sources and not how they were built,
    and a cache whose key omits the recipe is not invalidated by fixing the
    recipe. So the recipe goes in the key.

    THE WHOLE FILE: `proto_gen` and `sh` also run during the build and can
    change what lands in `site/`. An extra rebuild costs about two minutes; a
    stale substrate costs a false green.
    """
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]


def _pinned_wheel(name: str, url: str, want: str) -> Path:
    """The pinned file `name`, from the harness store's `wheels/`, downloaded
    from `url` only when the store does not hold it at `want`.

    ONCE PER STORE, NOT ONCE PER INSTALL. Every job installs the harness, some
    several times, and the addresses are public hosts (PyPI, build-unit's
    releases): a download per install is the same bytes fetched again and
    again. The store is shared by every job on a host, so a file is written
    under a name of its own and renamed into place, and one whose digest is not
    the pin is never kept or used."""
    store = _harness_store() / "wheels"
    store.mkdir(parents=True, exist_ok=True)
    out = store / name
    if out.is_file() and hashlib.sha256(out.read_bytes()).hexdigest() == want:
        print(f"=== {name}: the store's copy, at its pinned digest ===", flush=True)
        return out
    part = store / f"{name}.part-{os.getpid()}"
    print(f"=== {name} <- {url} ===", flush=True)
    try:
        sh("curl", "-sSLf", "-o", str(part), url)
        got = hashlib.sha256(part.read_bytes()).hexdigest()
        if got != want:
            raise SystemExit(
                f"buildlib: {name} does not match its pin.\n"
                f"  wanted {want}\n  got    {got}\n  from   {url}\n"
                f"A released file's bytes do not change. Nothing is installed.")
        os.replace(part, out)
    finally:
        part.unlink(missing_ok=True)
    print(f"    digest {got[:16]} matches the pin", flush=True)
    return out


def _fetch_pinned(name: str, want: str, dest: Path) -> Path:
    """One substrate wheel at its pin (`_pinned_wheel`), copied to `dest`."""
    src = _pinned_wheel(name, _ds_asset_url(name), want)
    out = dest / name
    if out != src:
        shutil.copyfile(src, out)
    return out


def harness_substrate() -> str:
    """Install (once) the pinned DS the harness runs on; return its site dir.

    DOWNLOADED, NOT BUILT. These are DS's own published wheels for a released
    version (one `pyds` wheel, its `dsc` inside), put in a `--target`
    directory for `PYTHONPATH`, so there is nothing to compile.

    NO `build_unit` PATH COMES BACK. build-unit arrives as a wheel in
    site-packages; a second copy ahead of it on `PYTHONPATH` would ship one
    build-unit and run another.

    Keyed on the DS version and the recipe, for `_builder_fingerprint`'s
    reason.

    WITH DEPENDENCIES, unlike `install_build_unit`: the pinned pair's
    third-party dependencies (`cryptography` and the rest) must resolve for
    the harness process, which may run before anything has installed them.

    `--ignore-installed` IS REQUIRED. `--target` does not imply it: pip
    resolves against the ambient environment first and skips whatever is
    satisfied there, and `env.stamp` installs a `pyds` there, which a
    long-lived container keeps. Without it `site/` holds only the third-party
    dependencies, `PYTHONPATH` shadows nothing, and the harness imports the
    branch's `pyds`.

    The marker is a claim about the contents, so it is written only after
    `_verify_substrate` has checked them.
    """
    machine = platform.machine()
    if machine not in HARNESS_PYDS_WHEELS:
        raise SystemExit(
            f"buildlib: no pinned pyds wheel for {machine!r} at DS "
            f"{HARNESS_DS_VERSION} (have: {', '.join(sorted(HARNESS_PYDS_WHEELS))}).\n"
            f"The harness substrate is a published artifact, so a new "
            f"architecture needs a published wheel, not a code change here.")

    root = (_harness_store()
            / f"ds-{HARNESS_DS_VERSION}-{machine}-{_libc_tag()}"
              f"-{_builder_fingerprint()}")
    root.mkdir(parents=True, exist_ok=True)
    with _store_entry_held(root):
        return _harness_substrate_held(root, machine)


@contextlib.contextmanager
def _store_entry_held(root: Path):
    """Hold `root`'s lock for the block: one job at a time checks, installs
    and marks a store entry.

    THE STORE IS SHARED BY CONCURRENT JOBS. `/ds-cache` is one host directory
    mounted into every job a runner takes, and a runner takes several at once.
    Two jobs that both find no marker would both install into one `site/`,
    leaving it half written. flock is a kernel lock on the inode, so it
    excludes jobs in different containers on one host as it excludes
    processes.
    """
    path = root / ".lock"
    with open(path, "a") as fh:
        # World-writable: the jobs sharing a store need not be one user, and a
        # lock file one of them cannot open would stop it rather than
        # serialize it. Best effort.
        with contextlib.suppress(OSError):
            os.chmod(path, 0o666)
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            # SAID OUT LOUD: a job waiting on a lock reads exactly like a job
            # hanging, and the log is the only place the difference shows.
            print(f"=== harness: another job holds {path} — waiting ===",
                  flush=True)
            fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _harness_substrate_held(root: Path, machine: str) -> str:
    """`harness_substrate`'s work, under the store entry's lock."""
    site, ok = root / "site", root / ".harness-ok"
    if ok.is_file() and not _substrate_missing(site):
        # SAID OUT LOUD on the warm path too, so a run that served a cached
        # substrate does not read like one that pinned nothing.
        print(f"=== harness: reusing DS {HARNESS_DS_VERSION} substrate "
              f"({site}) ===", flush=True)
        return str(site)

    # RE-CHECKED ON REUSE, not only at creation: a step running with this
    # directory on PYTHONPATH can have pip uninstall from it. A marker is a
    # claim about contents that something else can invalidate, so the contents
    # are what gets believed.
    if ok.is_file():
        print(f"=== harness: {site} is marked complete but is missing "
              f"{_substrate_missing(site)} — rebuilding ===", flush=True)
        ok.unlink()

    print(f"=== harness: DS {HARNESS_DS_VERSION} substrate for build-unit "
          f"{BUILD_UNIT_VERSION} ===", flush=True)
    print(f"    only build-unit's own pyds (and the dsc inside it) come from here;\n"
          f"    the STEPS keep running against this worktree's product",
          flush=True)
    dl = root / "wheels"
    dl.mkdir(parents=True, exist_ok=True)
    wheels = [_fetch_pinned(*HARNESS_PYDS_WHEELS[machine], dest=dl),
              _fetch_pinned(*HARNESS_AST_WHEEL, dest=dl)]
    # STAGED, THEN RENAMED IN. `pip install --target` over an existing
    # `site/` keeps whatever top-level entries are already there ("already
    # exists. Specify --upgrade to force replacement"), so a `pyds/` half
    # written by a job that died would stay half written for every later run.
    # A `site/` with no valid marker is therefore never installed over: the
    # install goes into a fresh
    # directory beside it -- under `root`, so the rename stays on one
    # filesystem -- is verified there, and only then replaces `site/`. The
    # marker goes down last. Leftover stages from a job killed mid-install are
    # this lock's holder's to remove.
    for leftover in root.glob("site.staging-*"):
        shutil.rmtree(leftover)
    stage = root / f"site.staging-{os.getpid()}"
    sh(HARNESS_PYTHON, "-m", "pip", "install", "-q", "--target", str(stage),
       "--ignore-installed", *(str(w) for w in wheels))
    _verify_substrate(stage)
    if site.exists():
        print(f"=== harness: removing {site}, which no valid marker vouches "
              f"for ===", flush=True)
        shutil.rmtree(site)
    os.rename(stage, site)
    ok.write_text(f"ds {HARNESS_DS_VERSION} {machine}\n", encoding="utf-8")
    return str(site)


def _substrate_missing(site: Path) -> list[str]:
    """Which of the pinned substrate is absent from `site` — the whole test.

    `pyds` and the `dsc` it carries, which is what build-unit compiles its
    scheduler with. A pyds without its compiler would send build-unit to
    `PATH`, and so to a compiler nobody pinned. And `ds_ast`, which its loader
    builds every buildfile with.
    """
    return [p for p in ("pyds", "pyds/bin/dsc", "ds_ast") if not (site / p).exists()]


def _verify_substrate(site: Path) -> None:
    """Refuse to mark a substrate complete that does not contain a substrate.

    The substrate is the pinned `pyds` where PYTHONPATH sees it first. If it
    is missing, `PYTHONPATH` shadows nothing and the harness runs on the
    ambient one, which works until a version boundary and then reports a parse
    error in a file nobody edited.

    CHECKED BEFORE THE MARKER, because the marker makes it permanent: an
    unverified `.harness-ok` serves a broken substrate to every later run.
    """
    missing = _substrate_missing(site)
    if missing:
        raise SystemExit(
            f"buildlib: the pinned substrate at {site} is missing {missing}.\n"
            f"  present: {sorted(p.name for p in site.iterdir())[:12]}\n"
            f"`pip install --target` resolves against the AMBIENT environment "
            f"and skips what is already satisfied there, so an ambient pyds "
            f"(env.stamp's, say) keeps the pinned one out without "
            f"--ignore-installed. Nothing is marked complete.")

    # PRESENT IS NOT LOADABLE. `pyds` is a native extension: it can sit in the
    # directory, satisfy every check above, and still fail to load, as a wheel
    # needing a newer glibc than the image's does, and then fails as an
    # ImportError deep inside build-unit's `cli.py`.
    #
    # Checked here, before the marker, for the same reason as presence. A
    # subprocess rather than an import in this process, because this process
    # must not hold the pinned pyds itself.
    err = _substrate_import_error(site)
    if err:
        raise SystemExit(
            f"buildlib: the pinned substrate at {site} is present but its "
            f"`pyds` does not load here.\n"
            f"  {err}\n"
            f"  this interpreter: {_libc_tag()} / {platform.machine()}\n"
            f"The substrate is a PUBLISHED artifact ({HARNESS_PYDS_WHEELS[platform.machine()][0]}), "
            f"so it is built against whatever libc the release host had — it is "
            f"not rebuilt to fit this image. If that floor is above this image's "
            f"libc, the image is too old for the pinned harness and no cache "
            f"key can reconcile them. Nothing is marked complete.")


def _substrate_import_error(site: Path) -> str | None:
    """`None` if the substrate's `pyds` imports here, else the last error line.

    Run in a subprocess with `site` first on PYTHONPATH, as `harness_env`
    presents it to build-unit.
    """
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        p for p in (str(site), env.get("PYTHONPATH", "")) if p)
    r = subprocess.run([HARNESS_PYTHON, "-c", "import pyds"],
                       env=env, capture_output=True, text=True, check=False)
    if r.returncode == 0:
        return None
    lines = [ln for ln in r.stderr.strip().splitlines() if ln.strip()]
    return lines[-1] if lines else f"exit {r.returncode}, no output"


def clean_pyds_build() -> None:
    import shutil
    for d in [Path("bindings/python/build"), *Path("bindings/python").glob("build-*")]:
        shutil.rmtree(d, ignore_errors=True)


def _pyds_dsc_and_notices(vendored: bool, libds_version: str,
                          strip: str, row: str | None = None) -> list[str]:
    """The `dsc` a pyds wheel carries, and the notices that match it.

    A VENDORED wheel carries the release `dsc` at `pyds/bin/dsc`: the binary
    mercury.build links for this row, which the libds tarball of the row ships
    too, checked by `scripts/release/release_dsc.py` to say
    the version this wheel's libds.a embeds, since that libds is what loads its
    output ([LDET.1.10]). Every release wheel row is vendored, so every one
    carries it, through this one place, but a row whose tarball ships no
    compiler: `release_dsc.ROWS_WITHOUT_DSC` names it, with the reason, and
    its wheel carries no `dsc` for the same one.

    An unvendored wheel cannot: the release `dsc` links the pinned RE2 by
    archive path. It carries none, and its notices drop the three Mercury
    sections, which describe code it does not contain (`notices_check`).
    """
    import notices_check                           # this directory is on sys.path
    import release_dsc

    work = Path(".build") / "pyds-wheel-extras"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    opts = []
    # The wasm tools' sections belong to ds-tools alone; no wheel
    # carries emnapi or Emscripten. The docs' font belongs to the docs tarball.
    absent: set[str] = (set(notices_check.WASM_TOOLS_COMPONENTS)
                        | set(notices_check.DOCS_COMPONENTS))
    if row in release_dsc.ROWS_WITHOUT_DSC:
        absent |= set(notices_check.DSC_COMPONENTS)
        print(f"pyds wheel: no dsc for {row} — "
              f"{release_dsc.ROWS_WITHOUT_DSC[row]}", flush=True)
    elif vendored:
        binary = release_dsc.take(libds_version or ds_version())
        shipped = work / "dsc"
        release_dsc.strip_into(binary, shipped, strip)
        opts.append(f"-Csetup-args=-Ddsc={shipped.resolve()}")
        # And the standard library it ships with, which it finds beside itself
        # ([LIMP.3.3.1]): meson installs it at pyds/share/ds/stdlib.
        opts.append(f"-Csetup-args=-Dstdlib={Path('stdlib').resolve()}")
        print(f"pyds wheel: carries dsc ({shipped.stat().st_size} bytes) and "
              f"stdlib/", flush=True)
    else:
        absent |= set(notices_check.DSC_COMPONENTS)
        print("pyds wheel: unvendored, so no dsc and no Mercury notices", flush=True)
    notices = work / notices_check.NOTICES
    notices.write_text(notices_check.strip_sections(
        Path(notices_check.NOTICES).read_text(encoding="utf-8"), absent),
        encoding="utf-8")
    opts.append(f"-Csetup-args=-Dnotices={notices.resolve()}")
    return opts


def pip_wheel_pyds(pip: str = "pip", *, dist: str = "dist",
                   libds_version: str = "", strip: str = "strip",
                   harden: str | None = None,
                   harden_cfi: str | None = None,
                   row: str | None = None) -> None:
    """`pip wheel` for pyds — the ONE place the vendored set reaches the wheel.

    `_pyds.so` links RE2 and protobuf-c into itself, which makes it the only
    artifact whose own bytes carry those libraries; the libds tarballs ship
    `libprotobuf-c.a` beside libds. A wheel built against the distro copies
    while `libds.a` was compiled against the vendored RE2 headers would take
    the two halves of `ds_re2.o` from different RE2s.

    Two things travel together, so they are set here and not at the call
    sites:

      * `PKG_CONFIG_PATH`: meson.build asks `dependency('re2')`, which follows
        it.
      * `-Dvendored=true`: meson.options' switch for `static:`. The vendored
        archives are PIC and static-only, Debian's are shared and its archives
        are not PIC, so the right answer differs by which is on the path. The
        option without the path asks for Debian's non-PIC archive and the
        link fails.

    Non-isolated and no-deps: the extension links the `libds.a` already built
    in this tree, and fetches no pyds from an index.

    The compiler is added here too (`_pyds_dsc_and_notices`), so every wheel
    row carries `dsc` through one call site. `libds_version` is what the caller
    built libds.a with, when it said; `strip` is the row's strip.

    `harden` and `harden_cfi` are the row's values of meson.options' two
    options, the ones its libds.a was built with. `None` leaves meson's default, the portable set
    and no CFI; an empty string is passed as empty.

    `row` is the release wheel row (`wheel_row`), whose table the shipped
    `_pyds` is held to. `None` is a wheel no release ships, held to CI's glue.
    """
    import vendor                                  # this directory is on sys.path
    opts, env = [], None
    prefixes: list[Path] = []
    if vendor.enabled():
        # `prefixes()` REFUSES when a prefix is missing rather than falling
        # back: a wheel linked against the distro copy looks like a correct one.
        prefixes = list(vendor.prefixes().values())
        env = vendor.dep_env(prefixes)
        # PATH IS PUT BACK. dep_env prepends each prefix's `bin` so that
        # protobuf-c's own build finds the vendored `protoc`, which is wrong
        # for this build.
        #
        # meson.build calls `find_program('protoc')` to generate the six
        # `*_pb2.py` the wheel ships, and generated Python is version-checked
        # at import against the `protobuf` runtime pip installed in the image,
        # which is why the image carries a protoc. Vendored protobuf 30.2's
        # protoc would emit gencode for a runtime this image does not have, and
        # the failure would surface at the first `Atom.message()`, in whatever
        # consumed the wheel.
        #
        # `protoc-gen-c`, the C plugin, stays vendored: `.pb-c.c` carries
        # version guards against the `libprotobuf-c.h` it compiles with, so
        # generator and runtime must match.
        env["PATH"] = os.environ["PATH"]
        opts = ["-Csetup-args=-Dvendored=true"]
        print(f"pyds wheel: vendored (PKG_CONFIG_PATH={env['PKG_CONFIG_PATH']})",
              flush=True)
    opts += _pyds_dsc_and_notices(vendor.enabled(), libds_version, strip, row)
    opts += [f"-Csetup-args=-D{name}={value}"
             for name, value in (("harden", harden), ("harden_cfi", harden_cfi))
             if value is not None]
    # A musllinux wheel's `_pyds.so` may need libc alone, so its step links the
    # C++ runtime into it (meson.options' `static_cxx`).
    static_cxx = os.environ.get(WHEEL_STATIC_CXX_ENV, "").strip()
    if static_cxx not in ("", "1"):
        raise SystemExit(f"pyds wheel: {WHEEL_STATIC_CXX_ENV} is {static_cxx!r}; "
                         f"a step sets it to 1 or not at all")
    if static_cxx:
        opts.append("-Csetup-args=-Dstatic_cxx=true")
    if os.environ.get(WHEEL_CROSS_ENV, "").strip():
        env, cross = _cross_wheel(pip, prefixes, env or dict(os.environ))
        opts += cross
    # `-C` is a `pip wheel` option, so it follows the subcommand. Into a
    # scratch of its own, so the one wheel there is the one just built: `dist`
    # may hold another row's (`table PydsWheel`'s note).
    built = Path(".build") / "pyds-wheel"
    shutil.rmtree(built, ignore_errors=True)
    sh(pip, "wheel", *opts, "--no-build-isolation", "--no-deps",
       "-w", str(built), "./bindings/python", env=env)
    wheels = sorted(built.glob("ds_lang-*.whl"))
    if len(wheels) != 1:
        raise SystemExit(f"pyds wheel: expected one ds_lang wheel in {built}, "
                         f"found {[w.name for w in wheels]}")
    _assert_wheel_hardened(wheels[0], built, row, harden)
    wheel = _wheel_platform(wheels[0], row)
    Path(dist).mkdir(parents=True, exist_ok=True)
    shutil.move(str(wheel), Path(dist) / wheel.name)


# A cross-built wheel's two statements of its target, each a file the image
# carries, which the wheel's step names: meson's cross file for the row's
# compilers and machine, and the target Python's PEP 739 build-details.json.
WHEEL_CROSS_ENV = "DS_WHEEL_CROSS"
WHEEL_PYTHON_ENV = "DS_WHEEL_PYTHON"
# A musllinux wheel's step sets it to 1: the extension carries its C++ runtime.
WHEEL_STATIC_CXX_ENV = "DS_WHEEL_STATIC_CXX"
# What the build environment says for the build machine, which meson must not
# take for the target's. The cross files are the target's one statement.
_CROSS_DROPPED = ("CC", "CXX", "AR", "LD", "CFLAGS", "CXXFLAGS", "CPPFLAGS",
                  "LDFLAGS", "PKG_CONFIG_PATH", "PKG_CONFIG_LIBDIR")


def _cross_wheel(pip: str, prefixes: list[Path], env: dict[str, str],
                 environ=os.environ) -> tuple[dict[str, str], list[str]]:
    """The environment and meson arguments of a wheel built for another
    machine than the one building it: the armv6hf row's, in ds-armv6hf.

    meson compiles the extension with the row's compilers (the image's cross
    file, `DS_WHEEL_CROSS`) against the target's Python headers, read from the
    target's build-details.json (`DS_WHEEL_PYTHON`, meson's
    `python.build_config`). Without it meson asks the interpreter running the
    build, an x86-64 3.12, for its headers, and its pyconfig.h states another
    machine's sizes.

    A second cross file, written here, names the vendored set's pkg-config
    directories as the target's only ones (`pkg_config_libdir`), so neither the
    image's packages nor the sysroot's answer for RE2 or protobuf-c, and the
    build's interpreter, which meson introspects for its install paths alone.
    The build environment's compilers, flags and pkg-config paths describe the
    build machine and are dropped: the step sets CC and its kin for the
    vendored set's store key, and meson would read them for the build machine.

    meson-python tags the wheel with the running interpreter's tags, and its
    platform tag from `_PYTHON_HOST_PLATFORM`, set from the step's
    `DS_WHEEL_PLAT`. The interpreter and ABI tags, `cp312-abi3`, are the
    limited API's (meson.build), which the target's newer headers serve.

    REFUSED unvendored: the target's pkg-config directories are the vendored
    set's, and there is no other."""
    cross = environ.get(WHEEL_CROSS_ENV, "").strip()
    python_config = environ.get(WHEEL_PYTHON_ENV, "").strip()
    plat = environ.get("DS_WHEEL_PLAT", "").strip()
    for name, path in ((WHEEL_CROSS_ENV, cross), (WHEEL_PYTHON_ENV, python_config)):
        if not path or not Path(path).is_file():
            raise SystemExit(f"pyds wheel: {name} is {path!r}, which is no file. "
                             f"A cross-built wheel's step names the image's "
                             f"cross file and the target Python's "
                             f"build-details.json.")
    if not prefixes:
        raise SystemExit("pyds wheel: a cross-built wheel is built vendored "
                         "(DS_VENDORED): the vendored set's pkg-config "
                         "directories are the target's only ones.")
    if not plat.startswith("linux_"):
        raise SystemExit(f"pyds wheel: DS_WHEEL_PLAT is {plat!r}. A cross-built "
                         f"wheel names its `linux_<machine>` tag, which no "
                         f"interpreter here reports.")
    work = Path(".build") / "pyds-wheel-cross"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    python = Path(pip).with_name("python3") if Path(pip).parent != Path() \
        else Path(shutil.which("python3") or "python3")
    dirs = ", ".join(f"'{d / 'lib' / 'pkgconfig'}'" for d in prefixes)
    deps = work / "deps.ini"
    deps.write_text("[binaries]\n"
                    f"python = '{python}'\n\n"
                    "[properties]\n"
                    f"pkg_config_libdir = [{dirs}]\n", encoding="utf-8")
    env = {k: v for k, v in env.items() if k not in _CROSS_DROPPED}
    env["_PYTHON_HOST_PLATFORM"] = plat.replace("_", "-", 1)
    print(f"pyds wheel: cross-built with {cross} and {deps}, against "
          f"{python_config}, tagged {plat}", flush=True)
    return env, [f"-Csetup-args=--cross-file={cross}",
                 f"-Csetup-args=--cross-file={deps.resolve()}",
                 f"-Csetup-args=-Dpython.build_config={python_config}"]


def _wheel_platform(wheel: Path, row: str | None,
                    environ=os.environ) -> Path:
    """A release wheel carries the platform tag its step names, `DS_WHEEL_PLAT`.

    pip names a Linux wheel `linux_<arch>`, which PyPI refuses. For a
    `manylinux_*` or `musllinux_*` tag the wheel is measured (`auditwheel
    show`), the measurement must be the tag the step names, and the wheel is
    retagged to it (`pypi_tags.retag`). A measurement that differs is the
    wheel's glibc floor moving, which changes who can install it, so it stops
    the build rather than shipping the new floor. Any other tag, such
    as NetBSD's, is the one pip gave, and must already be the one named.

    `row` None is a wheel no release ships, which keeps pip's tag."""
    if row is None:
        return wheel
    import pypi_tags                              # this directory is on sys.path
    plat = environ.get("DS_WHEEL_PLAT", "")
    if not plat:
        raise SystemExit(f"pyds wheel: DS_WHEEL_PLAT is unset for row {row}. "
                         f"A release wheel's step names its platform tag.")
    if not re.match(r"(many|musl)linux_", plat):
        have = pypi_tags.wheel_plat(wheel.name)
        if have != plat:
            raise SystemExit(f"pyds wheel: {wheel.name} is tagged {have}; its "
                             f"step names {plat}")
        return wheel
    p = subprocess.run([sys.executable, "-m", "auditwheel", "show", str(wheel)],
                       capture_output=True, text=True)
    if p.returncode:
        raise SystemExit(f"pyds wheel: `auditwheel show {wheel.name}` exited "
                         f"{p.returncode}:\n{p.stdout}{p.stderr}")
    measured = pypi_tags.auditwheel_tag(p.stdout + p.stderr)
    if measured != plat:
        raise SystemExit(
            f"pyds wheel: {wheel.name} is consistent with {measured}, and its "
            f"step names {plat}. The wheel's glibc floor moved, which changes "
            f"which systems `pip install ds-lang` reaches: find what moved it, "
            f"or re-peg the step's DS_WHEEL_PLAT and PydsWheel's plat to "
            f"{measured} as a decision.")
    print(f"pyds wheel: {wheel.name} measures {measured}; retagged", flush=True)
    return pypi_tags.retag(wheel, plat)


def _assert_wheel_hardened(wheel: Path, scratch: Path,
                           row: str | None = None,
                           harden: str | None = None) -> None:
    """The wheel's `_pyds`, as it ships, carries the mitigations
    `scripts/release/hardening_check.py --shared SO ROW` owes its row.

    `harden` is what the build passed the glue, which is a musl row's FORTIFY
    evidence (`hardening_check.check_shared`).

    THE SHIPPED EXTENSION, not CI's build of the binding, which the per-PR
    `pyds` check reads: each wheel row links its own, in its own image or on
    its own host. Read out of the wheel the row just built, so what is judged
    is the file a user installs, and a wheel that fails never reaches `dist`.
    """
    import zipfile
    import hardening_check                        # this directory is on sys.path
    out = scratch / "extension"
    with zipfile.ZipFile(wheel) as zf:
        names = [n for n in zf.namelist()
                 if re.fullmatch(r"pyds/_pyds[^/]*\.so", n)]
        if len(names) != 1:
            raise SystemExit(f"pyds wheel: expected one pyds/_pyds*.so in "
                             f"{wheel.name}, found {names}")
        zf.extract(names[0], out)
    print(f"--- hardening: {wheel.name}'s {names[0]} ---", flush=True)
    if not hardening_check.report(hardening_check.check_shared(out / names[0], row,
                                                               harden)):
        table = ("SHARED_EXPECTED_ABSENT" if row is None
                 else f"WHEEL_EXPECTED_ABSENT[{row!r}]")
        raise SystemExit(f"pyds wheel: {wheel.name}'s {names[0]} lacks a "
                         f"mitigation its row owes, or carries one "
                         f"{table} says it does not")


# ── reproducible archives ────────────────────────────────────────────────────
# Two builds of one commit produce byte-identical contents; these make the
# archive metadata identical too.
#
# Python's tarfile rather than `tar`: `--sort=name --mtime=` are GNU
# extensions, and the NetBSD row's tar is BSD tar, which has neither.

SOURCE_DATE_EPOCH_ENV = "SOURCE_DATE_EPOCH"


def source_date_epoch(default: int = 0) -> int:
    """The build's timestamp: $SOURCE_DATE_EPOCH, or `default`.

    NOT derived from git here: a value derived on each row's host could differ
    per host. It is passed in, from the one place that knows.
    """
    raw = os.environ.get(SOURCE_DATE_EPOCH_ENV, "").strip()
    try:
        return int(raw)
    except ValueError:
        return default


def _normalise(ti, epoch: int):
    """Strip everything about a tar member that is about THIS build.

    mtime is the obvious one. uid/gid/uname/gname matter just as much: the
    tarball is staged by whichever user the step ran as, so a container running
    as root and a bare host running as `cicd` would otherwise disagree on every
    member of an otherwise identical archive.
    """
    ti.mtime = epoch
    ti.uid = ti.gid = 0
    ti.uname = ti.gname = ""
    return ti


def reproducible_tar(out, tree, arcname: str, epoch: int | None = None) -> None:
    """Write `tree` to `out` as a .tar.gz that depends only on its contents.

    THREE sources of nondeterminism, and missing any one leaves the digest
    moving:

      * per-member mtime and ownership       — `_normalise` above
      * member ORDER                         — free: tarfile.add sorts each
                                               directory's entries already
      * the GZIP HEADER's own timestamp      — the one that is easy to miss.
        `tarfile.open(mode="w:gz")` hands GzipFile no mtime, so it writes
        `time.time()` INTO THE HEADER and the archive differs even when every
        byte of the tar inside it is identical. Hence the explicit GzipFile.

    `filename=""` for the same reason: GzipFile otherwise records the output
    file's name in the header, which is stable here but is one more thing about
    the machine rather than the contents.
    """
    import gzip
    import tarfile
    epoch = source_date_epoch() if epoch is None else epoch
    with open(out, "wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=epoch) as gz:
            with tarfile.open(fileobj=gz, mode="w") as tar:
                tar.add(str(tree), arcname=arcname,
                        filter=lambda ti: _normalise(ti, epoch))


