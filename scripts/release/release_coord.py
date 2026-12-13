#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""scripts/release/release_coord.py <version> [--dry-run] — the release graph's driver.

Runs inside the coordinator container (the build host's ssh material mounted,
a fresh clone at /ds), as the ssh user that owns that clone. build-unit is the
build system; this prepares its run and hands it runtime/docker/release.build.

WHAT IT DOES
------------
  1. Installs the staged ssh material, so build-unit can reach the build hosts.
  2. Resolves the run's fleet and prepares each host's images, by content tag.
     Every step container runs as the ssh user (build.ini `[docker] run-as`),
     so no host checkout holds what its next sync cannot clean.
  3. Installs the pinned build-unit wheel, which runs on the pinned DS
     substrate. Nothing is built from this tree before the graph runs, and
     the tree is checked to be the commit's before it does.
  4. Hands the whole job to build-unit.

--dry-run checks this driver without executing any recipe: build-unit stops
before placement, so no host is touched and nothing is built.
"""
from __future__ import annotations

import configparser
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402
import buildlib  # noqa: E402
import public_tree  # noqa: E402
import release_rows  # noqa: E402

import images  # noqa: E402

_BUILD_INI = Path("build.ini")
_SSH_STAGE = Path("/build-ssh")     # read-only bind mount (the coordinator's ssh dir)
# Where ssh looks: `.ssh` under the home directory of the container user's
# passwd entry, which the scaffold writes as /ds/.build/home (scaffold.COORD_HOME).
# Must be owned by that user.
_SSH_HOME = Path("/ds/.build/home/.ssh")

# NO `-L`. pyds, ds_docs and vendor are sections of release.build rather than
# files it pulls in by stem, so there is no import list here to keep in step.
_RELEASE_BU = "runtime/docker/release.build"
# The manifest is the fan-in every other release artifact feeds, and the one
# Output name not templated on {version} — so it is a stable target.
_TARGET = "builds/manifest.json"
# Asked for beside the manifest, so a release build runs them; no step reads them,
# and make_only.py never fails, so they cannot stop a release.
_MAKE_ONLY = tuple(f".build/make-only/{part}.result" for part in
                   ("bundle", "libds", "libds-u128", "root", "dsc", "c", "pyds", "mercury",
                    "js"))
# The graphs release.build imports: mercury.build, whose units and
# `ds.version.m` the release `dsc` is built from, ds_docs.build, the books'
# renders its docs section packs, and libds.build, whose units every row's
# libds.a is built from. build-unit finds each at the build root, this
# driver's cwd, with no `-L`. A tree without one is refused before anything
# starts, rather than failing deep in the run.
_IMPORTS = tuple(Path(__file__).resolve().parents[2] / f"{name}.build"
                 for name in ("mercury", "ds_docs", "libds"))

# Paths no step key folds whose change between two revisions forbids every
# carry. An image's Dockerfile chain reaches a key only through the content
# tag `_run_ini` writes, and build.ini's hosts and caps through placement; a
# carry is decided on the diff, so both are named here as well. So are the
# paths some step reads without declaring them. Every step that compiles libds
# reads its sources (`fileset libds_src`), so a libds fix rebuilds what
# compiles libds and carries the rest.
_CARRY_GUARDS = ("runtime/docker/*Dockerfile*", "build.ini", "vendor/*",
                 "runtime/mercury/*", "compiler/*", "proto/*",
                 "scripts/release/*.py", "scripts/private/release/*.py",
                 "scripts/build/ds-version.py",
                 "scripts/vendor/vendor*.py", "scripts/private/vendor/vendor*.py")

# Where the caller asks for this build's per-step logs. Unset outside a
# release run.
_STEP_LOGS_ENV = "DS_STEP_LOGS"


_RUN_ID_ENV = "BUILD_RUN_ID"


def _run_flags() -> list[str] | None:
    """build-unit's run options for a fleet build, or None when the build has
    no run of its own to work in.

    The RUN ID is the caller's, read by build-unit from `$BUILD_RUN_ID`: on
    every host the build works in `<[hosts] root>.runs/<id>/<slot>`, a tree of
    its own, instead of the slot every other build on that host shares, where
    another build's `clean -qfdx` would delete products later steps consume. A
    release build's run is `release-<version>`, so a resume works in the tree a
    failed build kept. It is named by the caller rather than derived from the
    version here, because the `release-*` rows all build one placeholder
    version and their lanes run at once. A fleet build without one is
    refused.

    `--revision commit` with `_CARRY_GUARDS`: a step whose key misses only on
    `-D commit` is carried from the entry at an ancestor commit when the diff
    touches none of its inputs and no guard. So `commit` is the one build-wide
    `-D` that names the commit: another would make every key miss on it too,
    and nothing would carry. The provenance version reaches each row's archive
    through its version object alone, which reads the never-cached
    `libds-version-header`; at a new commit that object, the archive and what
    reads the archive rebuild, and the rest is carried.

    `--step-logs`: each step's output in its own file, so the build log is the
    progress lines and a failed step names its log.
    """
    run = os.environ.get(_RUN_ID_ENV, "").strip()
    if not run:
        print(f"release_coord.py: REFUSED — no ${_RUN_ID_ENV}, so every host "
              f"step would work in the slot all other builds there share. Set "
              f"${_RUN_ID_ENV} to a run of this build's own.",
              file=sys.stderr, flush=True)
        return None
    print(f"=== run {run}: each host works in <[hosts] root>.runs/{run}/ ===",
          flush=True)
    flags = ["--revision", "commit"]
    for guard in _CARRY_GUARDS:
        flags += ["--carry-guard", guard]
    logs = os.environ.get(_STEP_LOGS_ENV, "").strip()
    if logs:
        flags += ["--step-logs", logs]
    return flags


def _install_ssh() -> None:
    """Copy the staged (bind-mounted, read-only) ssh material into _SSH_HOME
    with strict perms. ssh refuses a config/key it does not own or that is
    group/world-readable, so copy it here (700/600) rather than use the mount.
    ssh finds the directory through the user's passwd entry, which the scaffold
    writes with /ds/.build/home — and refuses outright a uid with no entry at
    all. No-op if nothing is mounted.

    A mount with no `config` is refused. The fleet's aliases live in it, so
    without it every host fails as "Could not resolve hostname", which reads as
    a network fault. An empty mount is what a missing host directory looks
    like: docker creates a bind mount's source, empty and root-owned, when the
    path does not exist."""
    if not _SSH_STAGE.is_dir():
        return
    staged = sorted(p for p in _SSH_STAGE.iterdir() if p.is_file())
    if not any(p.name == "config" for p in staged):
        held = ", ".join(p.name for p in staged) or "nothing"
        raise SystemExit(
            f"release_coord: the coordinator's ssh directory, mounted at "
            f"{_SSH_STAGE}, has no `config` (it holds {held}). The directory "
            f"mounted there must hold the fleet's ssh config and the keys "
            f"that config names.")
    _SSH_HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    for src in staged:
        dst = _SSH_HOME / src.name
        shutil.copyfile(src, dst)  # content only; the container user owns it
        dst.chmod(0o600)
    _SSH_HOME.chmod(0o700)
    print(f"=== staged ssh material -> {_SSH_HOME} (700/600): "
          f"{', '.join(p.name for p in staged)} ===", flush=True)


def _read_ini() -> configparser.ConfigParser | None:
    if not _BUILD_INI.is_file():
        return None
    # `=` ONLY. configparser also splits on `:`, which a container row's image
    # tag carries: `host|ds-build:latest = arm64 …` read as the key
    # `host|ds-build` with the value `latest = arm64 …`.
    cp = configparser.ConfigParser(interpolation=None,   # build.ini uses {root}/{ref}
                                   delimiters=("=",))
    cp.optionxform = str                                 # ssh aliases are case-sensitive
    cp.read(_BUILD_INI)
    return cp


def _width(fleet: list[str]) -> int:
    """How many steps the run keeps in flight: each kept host's build.ini
    `[slots]` count, 1 for a host it does not name, summed, and one for the
    coordinator's own. build-unit's worker pool is `--jobs` wide, so this is
    what lets every host fill its slots.

    Refused, by name: a `[slots]` alias that is not a `[hosts]` alias, which a
    typo would otherwise leave at 1 without a word, and a count that is not a
    whole number of at least 1, as build-unit refuses it."""
    cp = _read_ini()
    slots = cp["slots"] if cp and cp.has_section("slots") else {}
    hosts = cp["hosts"] if cp and cp.has_section("hosts") else {}
    stray = sorted(a for a in slots if a not in hosts)
    if stray:
        sys.exit(f"release: build.ini [slots] names {', '.join(stray)}, which "
                 f"[hosts] does not")
    total = 1
    for alias in fleet:
        raw = slots.get(alias, "1").strip()
        if not raw.isdigit() or int(raw) < 1:
            sys.exit(f"release: build.ini [slots] {alias} = {raw!r} is not a "
                     f"whole number of at least 1")
        total += int(raw)
    return total


def _sync_hosts(exclude: frozenset[str] = frozenset()) -> list[tuple[str, str]]:
    """[(ssh-alias, checkout-root)] for every build.ini host with a repo root.

    Every one of these is a tree build-unit may `[repo] sync` (reset --hard + clean
    -qfdx), so every one can be blocked by root-owned crumbs. fw_coord filters to
    the `microctl` cap because a firmware job only ever places there; a release
    places across the whole fleet, so this takes them all — less any host the
    run excludes. Bare aliases only — the `alias|image` docker-session variants
    share the bare alias's checkout."""
    cp = _read_ini()
    hosts = cp["hosts"] if cp and cp.has_section("hosts") else {}
    return [(alias, root.strip()) for alias, root in hosts.items()
            if "|" not in alias and alias not in exclude]


def _caps_rows() -> dict[str, frozenset[str]]:
    """{row: its capability tokens} for every build.ini [caps] row."""
    cp = _read_ini()
    rows = cp["caps"] if cp and cp.has_section("caps") else {}
    return {row.strip(): frozenset(tokens.split()) for row, tokens in rows.items()}


def _row_host(row: str) -> str:
    return row.partition("|")[0].strip()


_CONNECT_TIMEOUT_S = 15     # build-unit's own ConnectTimeout (`running/remote.md`, *Connections*)


def _answers(alias: str) -> bool:
    return subprocess.run(
        ["ssh", "-n", "-o", "BatchMode=yes",
         "-o", f"ConnectTimeout={_CONNECT_TIMEOUT_S}", alias, "true"],
        capture_output=True).returncode == 0


# A failed build keeps its run trees on every host it reached (build-unit's
# `running/remote.md`, *Run trees*). Each fleet build removes, on every host it
# keeps, the run trees no build has touched in more than this many days, other
# than its own run's.
_KEPT_RUN_DAYS = 7


def prune_argv(root: str, run: str, days: int = _KEPT_RUN_DAYS) -> list[str]:
    """The `find` that removes `root`'s run trees untouched for more than
    `days` days, other than `run`'s, and prints each one it removes. Pure."""
    return ["find", f"{root}.runs", "-mindepth", "1", "-maxdepth", "1", "-type", "d",
            "-mtime", f"+{days}", "!", "-name", run, "-print",
            "-exec", "rm", "-rf", "{}", "+"]


def _prune_kept_runs(fleet: list[str]) -> None:
    """Remove each kept host's run trees older than `_KEPT_RUN_DAYS`, saying
    what went. A host whose prune fails is named, and the build goes on."""
    run = os.environ.get(_RUN_ID_ENV, "").strip()
    roots = dict(_sync_hosts())
    for alias in fleet:
        root = roots.get(alias)
        if not root or not run:
            continue
        r = subprocess.run(
            ["ssh", "-n", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={_CONNECT_TIMEOUT_S}",
             alias, shlex.join(prune_argv(root, run))],
            capture_output=True, text=True)
        removed = r.stdout.split()
        if r.returncode != 0 and "No such file" not in r.stderr:
            print(f"=== kept run trees on {alias}: not pruned (exit {r.returncode}): "
                  f"{r.stderr.strip()} ===", flush=True)
            continue
        print(f"=== kept run trees on {alias}: removed {len(removed)} older than "
              f"{_KEPT_RUN_DAYS} days{': ' + ', '.join(removed) if removed else ''} ===",
              flush=True)


def _resolve_fleet(exclude: frozenset[str], row: bool = False) -> list[str] | None:
    """The run's host set: build.ini's [hosts], less `--exclude-host`.

    Excluding a host is an operation, not a commit: a commit to build.ini
    would re-key every step. Here the run names the hosts it will use,
    in its log, and build-unit is handed a build.ini without the others
    (`_run_ini`).

    Refused, by name, before anything reaches the fleet:
      * an excluded alias build.ini does not know — a typo would otherwise
        exclude nothing and say so nowhere;
      * an exclusion that leaves a [caps] row of the excluded host with no
        twin: another host's row naming the same image with at least its
        tokens. Without one, some steps can run only on the excluded host and
        would fail as unplaceable half-way through. With one, every step the
        excluded row could take still has a target in the same tag (the tag
        carries the arch), so no step's eligible images change and no key moves;
      * a host that does not answer ssh within the ConnectTimeout build-unit
        itself uses, asked of every host at once. A dead host otherwise stalls
        the first step placed on it, hours in.

    `row` is a run of one target, whose exclusions `_row_hosts` or `hosts_unused`
    made: every host but the ones its steps place on. The twin check is not asked
    of it. The other hosts' rows are left with no twin by design, and a step of
    the row that needed one of them fails as Unplaceable, naming itself.
    """
    hosts = [alias for alias, _ in _sync_hosts()]
    unknown = sorted(exclude - set(hosts))
    if unknown:
        print(f"release_coord.py: REFUSED — --exclude-host names "
              f"{', '.join(unknown)}, which build.ini [hosts] does not "
              f"(have: {', '.join(hosts)}).", file=sys.stderr, flush=True)
        return None

    rows = _caps_rows()
    kept = {r: t for r, t in rows.items() if _row_host(r) not in exclude}
    orphans = []
    for caps_row, tokens in rows.items():
        if row or _row_host(caps_row) not in exclude:
            continue
        image = caps_row.partition("|")[2].strip()
        if not any(t >= tokens and k.partition("|")[2].strip() == image
                   for k, t in kept.items()):
            orphans.append(f"{caps_row} = {' '.join(sorted(tokens))}")
    if orphans:
        print("release_coord.py: REFUSED — excluding "
              f"{', '.join(sorted(exclude))} leaves these [caps] rows with no "
              f"twin on another host, so the steps only they can run would be "
              f"unplaceable:", file=sys.stderr, flush=True)
        for o in orphans:
            print(f"    {o}", file=sys.stderr, flush=True)
        return None

    fleet = [h for h in hosts if h not in exclude]
    print(f"=== fleet: {', '.join(fleet)}"
          f"{'; excluded: ' + ', '.join(sorted(exclude)) if exclude else ''} ===",
          flush=True)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=max(1, len(fleet))) as pool:
        answered = dict(zip(fleet, pool.map(_answers, fleet)))
    dead = [h for h, ok in answered.items() if not ok]
    if dead:
        print(f"release_coord.py: REFUSED — {', '.join(dead)} did not answer ssh "
              f"within {_CONNECT_TIMEOUT_S}s. Bring it back, or run without it: "
              + " ".join(f"--exclude-host {h}" for h in dead),
              file=sys.stderr, flush=True)
        return None
    return fleet


# NO HEAL. Every step container runs as the ssh user (build.ini `[docker]
# run-as`), and build-unit fails a step that leaves anything owned by another
# user behind, so no host checkout needs repairing before a build.


def _caps_targets(exclude: frozenset[str] = frozenset()) -> list[tuple[str, str]]:
    """[(ssh-alias, image-name)] for every `<alias>|<image>` row in build.ini [caps].

    The bare rows are `_sync_hosts`'s business (they name checkouts); these name
    CONTAINERS, and a container row is a promise that `docker run <image>` works
    on that host. Deduplicated and order-preserving: several rows can name the
    same pair, and building an image twice is pure latency. An excluded host's
    rows are left out: the run places nothing there.
    """
    out: list[tuple[str, str]] = []
    for row in _caps_rows():
        if "|" not in row or _row_host(row) in exclude:
            continue
        host, _, image = row.partition("|")
        pair = (host.strip(), image.split(":", 1)[0].strip().removeprefix("ds-"))
        if pair not in out:
            out.append(pair)
    return out


def _image_tags(exclude: frozenset[str] = frozenset()
                ) -> dict[tuple[str, str], str]:
    """The content tag of every [caps] image on the host that advertises it,
    computed without building one.

    build.ini promises `build-amd64-linux|ds-build:latest`,
    `build-arm64-linux|ds-musl:latest` and the other image rows. A missing
    image fails every containerised step on that host with docker exit 125,
    and their consumers are reported as stuck, which reads like a graph defect.
    There is no registry to pull from.

    The images are built when the build needs them, not here. The run's
    build.ini places each row by the tag this returns, and its `[docker]
    prepare` (`_PREPARE`) has build-unit run `images.py prepare <host> <tag>`
    when it places the first step on that row: build or check by content tag,
    while every other host's steps run, so one host building its chain from
    source holds up no other. A tag costs one ssh round-trip per host, for its
    docker arch.
    """
    print("=== the content tag of every [caps] image on its host ===",
          flush=True)
    known = set(images.names())
    by_host: dict[str, list[str]] = {}
    for host, name in _caps_targets(exclude):
        if name not in known:
            sys.exit(f"release: build.ini [caps] names image 'ds-{name}' on {host}, "
                     f"which images.py cannot build (have: {', '.join(sorted(known))}). "
                     f"There is no registry to pull it from, so every step placed "
                     f"there would fail with docker 125.")
        if host == "localhost":
            # From the coordinator container, `localhost` is the container, so
            # an image prepared there would be in the wrong place. Refused
            # rather than skipped: an unresolved row would be placed by
            # `:latest`.
            sys.exit(f"release: build.ini [caps] row 'localhost|ds-{name}' cannot "
                     f"be resolved to a content tag from the coordinator. Name "
                     f"the host explicitly so it can be reached over ssh.")
        by_host.setdefault(host, []).append(name)

    # ONE THREAD PER HOST: each asks its host's docker for its arch, and a slow
    # host's answer holds no other's.
    def one_host(host: str) -> dict[tuple[str, str], str]:
        arch = images.host_arch(host)
        return {(host, name): images.tag(name, arch) for name in by_host[host]}

    from concurrent.futures import ThreadPoolExecutor
    tags: dict[tuple[str, str], str] = {}
    with ThreadPoolExecutor(max_workers=max(1, len(by_host))) as pool:
        for got in pool.map(one_host, by_host):
            tags.update(got)
    return tags


# The source store: each file vendor/deps.lock pins, at `<sha256>/<name>`, which
# a vendor step built offline (DS_VENDOR_OFFLINE, the armv6hf lineage's) reads
# and fetches nothing. The coordinator's is filled before it starts, by
# whoever starts it; a container step reads its own
# host's, through build.ini's `-v /ci/ds-ci/cache:/ds-cache`. `VENDOR_SRC` is
# the store where this process sees it, the coordinator container's mount;
# `HOST_VENDOR_SRC` is where a build host keeps it, which is what an ssh to the
# host names.
VENDOR_SRC = Path("/ds-cache/vendor-src")
HOST_VENDOR_SRC = "/ci/ds-ci/cache/vendor-src"


def vendor_src_missing(here: set[str], there: set[str]) -> list[str]:
    """The store's files, `<sha256>/<name>`, the coordinator holds and a host
    does not. A name not of that shape is never copied, nor a download or copy
    still in flight (`<name>.tmp-<pid>`, `<name>.part-<pid>`)."""
    shaped = {f for f in here if re.fullmatch(r"[0-9a-f]{64}/[^/.][^/]*", f)
              and not re.search(r"\.(?:tmp|part)-\d+$", f)}
    return sorted(shaped - there)


def _ensure_vendor_src(hosts: list[str], store: Path = VENDOR_SRC,
                       host_store: str = HOST_VENDOR_SRC) -> None:
    """Every container host holds the coordinator's source store, before
    build-unit runs.

    A vendor step built offline reads its host's store, and only the
    coordinator's is filled before the run, so a host that lacks a pinned file
    would refuse the step and stall every compile reading the set. The files
    are copied from the coordinator over ssh, under a name of their own and
    then renamed, so a step never reads half of one; nothing is fetched from
    outside the fleet. The step itself holds each file to its digest.
    """
    here = {p.relative_to(store).as_posix() for p in store.glob("*/*") if p.is_file()} \
        if store.is_dir() else set()
    print(f"=== the source store ({len(here)} file(s)) on "
          f"{', '.join(hosts) or 'no host'} ===", flush=True)
    for host in hosts:
        r = subprocess.run(["ssh", host, f"find {host_store} -type f"],
                           capture_output=True, text=True)
        there = {ln.removeprefix(f"{host_store}/") for ln in r.stdout.splitlines()} \
            if r.returncode == 0 else set()
        for rel in vendor_src_missing(here, there):
            dest = f"{host_store}/{rel}"
            part = f"{dest}.part-{os.getpid()}"
            steps = (["ssh", host, f"mkdir -p {host_store}/{rel.split('/', 1)[0]}"],
                     ["scp", "-q", str(store / rel), f"{host}:{part}"],
                     ["ssh", host, f"mv -f {part} {dest}"])
            for cmd in steps:
                if subprocess.run(cmd).returncode != 0:
                    sys.exit(f"release: {rel} could not be put in {host}'s source "
                             f"store ({' '.join(cmd[:2])} failed); an offline vendor "
                             f"step there would refuse it.")
            print(f"===   {host}: {rel} ===", flush=True)


# The run's own build.ini: build.ini with every container row placed by content
# tag. Under .build/, the coordinator's scratch.
_RUN_INI = Path(".build") / "release-build.ini"

# The run's `[docker] prepare`: build-unit runs it on
# the coordinator when it places the first step on a container row, with the
# row's host and tag filled in (`images.prepare`). This interpreter and this
# tree's images.py, by absolute path, so it does not depend on the directory
# build-unit runs it from.
_PREPARE = (f"{shlex.quote(sys.executable)} "
            f"{shlex.quote(str(Path(__file__).resolve().parent / 'images.py'))} "
            "prepare {alias} {image}")


def _run_ini(tags: dict[tuple[str, str], str], src: Path = _BUILD_INI,
             dest: Path = _RUN_INI,
             exclude: frozenset[str] = frozenset(),
             prepare: str = "") -> Path:
    """Write build.ini with each `<host>|ds-<name>:<alias>` row keyed by its tag.

    `[caps]` names images by a mutable alias, `:latest`, which every
    `images.ensure` on that host re-points, so a run would place steps in
    whatever image the last run from any branch left there. The content tag
    (`ds-<name>:<arch>-<digest of its Dockerfile chain>`) is the image this
    tree describes and nothing else.

    It also reaches the step keys without a line of build-unit: the key's
    `place` section folds the image of every eligible target, so a Dockerfile
    change is a key change and nothing is reused across it.

    A line rewrite, not a configparser round trip, so every other section
    reaches build-unit byte for byte. A container row with no tag is refused:
    left as it was, it would be placed by its alias.

    An excluded host's `[hosts]` and `[caps]` lines are dropped, so build-unit
    cannot place on it (`_resolve_fleet`).

    `prepare`, when given, is the run's `[docker] prepare` (`_PREPARE`): a line
    under `[docker]`, which is added when build.ini has none. build.ini setting
    one of its own is refused: the run's is the only one that knows the tags.
    """
    out: list[str] = []
    section = ""
    docker = False
    for line in src.read_text(encoding="utf-8").splitlines(keepends=True):
        bare = line.strip()
        entry = "=" in bare and not bare.startswith(("#", ";"))
        if bare.startswith("[") and bare.endswith("]"):
            section = bare[1:-1].strip()
            if section == "docker" and prepare:
                docker = True
                out.append(line)
                out.append(f"prepare = {prepare}\n")
                continue
        elif section == "docker" and entry and \
                bare.split("=", 1)[0].strip() == "prepare":
            sys.exit("release: build.ini sets [docker] prepare; the run writes its "
                     "own, from the content tags, and there can be one.")
        elif section in ("hosts", "caps") and entry and \
                _row_host(bare.split("=", 1)[0]) in exclude:
            continue
        elif section == "caps" and "|" in bare and entry:
            row = bare.split("=", 1)[0].strip()
            host, _, image = row.partition("|")
            name = image.split(":", 1)[0].strip().removeprefix("ds-")
            tag = tags.get((host.strip(), name))
            if tag is None:
                sys.exit(f"release: build.ini [caps] row {row!r} has no content "
                         f"tag; it would be placed by its alias.")
            line = line.replace(row, f"{host.strip()}|{tag}", 1)
        out.append(line)
    if prepare and not docker:
        if out and not out[-1].endswith("\n"):
            out.append("\n")
        out.append(f"\n[docker]\nprepare = {prepare}\n")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("".join(out), encoding="utf-8")
    print(f"=== placing by content tag ({dest})"
          f"{'; without ' + ', '.join(sorted(exclude)) if exclude else ''} ===",
          flush=True)
    for (host, name), tag in sorted(tags.items()):
        print(f"===   {host}|ds-{name} -> {tag} ===", flush=True)
    return dest


def _row_hosts(target: str, version: str) -> frozenset[str] | None:
    """The hosts a `--gate` run of one row reaches: those its tarball step places on.

    A row builds one target for one system, so it reaches only the hosts it
    places on: it neither waits on image builds for systems it never touches
    nor fails for a host down elsewhere. The step's require against build.ini
    [caps] is build-unit's own placement rule (scripts/release/release_rows.py).
    """
    made = target.replace(version, "{version}", 1)
    try:
        require = release_rows.require_of_step_making(
            Path(_RELEASE_BU).read_text(encoding="utf-8"), made, coordinator=True)
    except ValueError as e:
        print(f"release_coord.py: REFUSED — {_RELEASE_BU}: {e}", file=sys.stderr,
              flush=True)
        return None
    known = {alias for alias, _ in _sync_hosts()}
    caps = release_rows.caps(_BUILD_INI.read_text(encoding="utf-8"))
    hosts = release_rows.hosts_for(require, caps) & known
    if not require or (not hosts
                       and release_rows.hosts_for(require, caps) == {"localhost"}):
        # A step that declares no require, the coordinator's by build-unit's
        # placement (a device row's part 3 verdict, set against the
        # reference), or one only the coordinator carries the require of, a
        # device row's (a device is reached from the coordinator, never placed
        # on): it runs here, and the run reaches the hosts its closure places on.
        unused = hosts_unused(_RELEASE_BU, [target], {"version": version})
        if unused is None:
            return None
        hosts = set(known - unused)
        print(f"=== gate row: {made} runs on the coordinator; its closure "
              f"places on {', '.join(sorted(hosts)) or 'no host'} ===", flush=True)
        return frozenset(hosts)
    if not hosts:
        print(f"release_coord.py: REFUSED — no build.ini host carries every token "
              f"of {made}'s require ({' '.join(sorted(require))})",
              file=sys.stderr, flush=True)
        return None
    print(f"=== gate row: {made} places on {', '.join(sorted(hosts))}; the run "
          f"reaches only those ===", flush=True)
    return frozenset(hosts)


def hosts_unused(buildfile: str, targets: list[str],
                 params: dict[str, str] | None = None) -> frozenset[str] | None:
    """Every build.ini host none of `targets`' steps can be placed on, for
    `placed(.., row=True)`, so a check reaches only the hosts its closure
    places on. The closure's `require`s come from the graph, through
    build-unit, so a step this forgets cannot be placed on a host it left out.
    None when the closure cannot be read or a step can go nowhere.
    """
    cmd = [buildlib.HARNESS_PYTHON, "scripts/release/release_rows.py", "requires", "--buildfile", buildfile]
    for name, value in (params or {}).items():
        cmd += ["-D", f"{name}={value}"]
    got = subprocess.run([*cmd, *targets], env=buildlib.harness_env(), text=True,
                         stdout=subprocess.PIPE)
    if got.returncode != 0:
        print(f"release_coord.py: REFUSED — could not read the hosts of "
              f"{' '.join(targets)} from {buildfile}", file=sys.stderr, flush=True)
        return None
    requires = [set(r) for r in json.loads(got.stdout)]
    try:
        used = release_rows.hosts_used(
            requires, release_rows.caps(_BUILD_INI.read_text(encoding="utf-8")))
    except ValueError as e:
        print(f"release_coord.py: REFUSED — {' '.join(targets)}: {e}",
              file=sys.stderr, flush=True)
        return None
    known = {alias for alias, _ in _sync_hosts()}
    print(f"=== {' '.join(targets)} places on {', '.join(sorted(used & known)) or 'no host'}; "
          f"the run reaches only those ===", flush=True)
    return frozenset(known - used)


def placed(exclude: frozenset[str] = frozenset(), row: bool = False
           ) -> tuple[list[str], dict[str, str]] | None:
    """(fleet, env) for a coordinator job that PLACES steps: the fleet resolved,
    every [caps] image's content tag computed, and `BUILD_INI` naming the run's
    build.ini, every container row keyed by its content tag and each image
    built or checked when build-unit first places a step on it (`_PREPARE`).

    Every coordinator job that places steps uses it. build.ini as committed
    places steps by `:latest`, whatever image the last run from any branch left
    on that host, so a branch that changes a Dockerfile would not be measured
    in its own image.

    None when the fleet is refused (`_resolve_fleet` has said why). `row` is
    `_resolve_fleet`'s.
    """
    fleet = _resolve_fleet(exclude, row)
    if fleet is None:
        return None
    env = buildlib.harness_env()
    tags = _image_tags(exclude)
    _ensure_vendor_src(sorted({host for host, _ in tags}))
    env["BUILD_INI"] = str(_run_ini(tags, exclude=exclude, prepare=_PREPARE).resolve())
    return fleet, env


_GATED_AT = "Gated-At"


def bump_commit(version: str) -> tuple[str, int] | None:
    """(sha, author date) of the release's version-bump commit.

    That commit is `release: <version>` with a `Gated-At:` trailer, on the
    branch's first-parent line. Newest first, so a version cut twice takes
    the cut being built. None when this tree holds no such commit.

    `-c safe.directory=*` because this runs before `prepare_coordinator`, so a
    refusal costs nothing, and the bind-mounted tree belongs to another uid.
    """
    got = subprocess.run(
        ["git", "-c", "safe.directory=*", "log", "--first-parent", "-z",
         f"--format=%H%x1f%at%x1f%s%x1f%(trailers:key={_GATED_AT},valueonly)"],
        capture_output=True, text=True)
    if got.returncode:
        return None
    for entry in got.stdout.split("\0"):
        sha, at, subject, gated = (entry.strip("\n").split("\x1f") + ["", "", "", ""])[:4]
        if subject == f"release: {version}" and gated.strip() and at.isdigit():
            return sha, int(at)
    return None


def _release_epoch(version: str, dry: bool) -> int | None:
    """SOURCE_DATE_EPOCH: the author date of the release's version-bump commit.

    THE RELEASE'S, not HEAD's and not the clock's. It is a byte of every
    archive, so a value that moved with the tip would re-key every step on
    every fix. The bump commit is made once, when the release branch is cut,
    and nothing after it moves it.

    Computed here and passed down as a `-D` because this is the only machine
    in the run with the history; a value each host derived for itself could
    differ per host.

    No bump commit is a refusal: a release is built from its release branch. A
    dry run builds nothing, so it takes 0 and says so.
    """
    found = bump_commit(version)
    if found:
        sha, epoch = found
        print(f"=== SOURCE_DATE_EPOCH={epoch}: the author date of {sha[:9]} "
              f"`release: {version}` ===", flush=True)
        return epoch
    if dry:
        print(f"=== dry run: no `release: {version}` commit here; "
              f"SOURCE_DATE_EPOCH=0 ===", flush=True)
        return 0
    print(f"release_coord.py: REFUSED — this tree holds no `release: {version}` "
          f"commit with a `{_GATED_AT}:` trailer, so the release has no epoch. "
          f"Build the branch release-{version}, whose first commit beyond main "
          f"is that bump.", file=sys.stderr, flush=True)
    return None


def _gate_epoch(version: str) -> int | None:
    """SOURCE_DATE_EPOCH for a `--gate` build: HEAD's author date.

    A `release-*` check builds one row from a branch that is not a cut, so it
    has no bump commit. HEAD's author date is a function of the commit alone,
    so two runs of one commit agree, and `_check_epoch_reached` has a value
    the 1970 fallback cannot fake; 0 would make that check vacuous.

    ONLY FOR A PLACEHOLDER VERSION, one carrying a `+` local segment, as
    `<VERSION>+relarchgate` does. No release version carries one, so a real
    version is never stamped with HEAD's date.
    """
    if "+" not in version:
        print(f"release_coord.py: REFUSED — --gate takes HEAD's date as the "
              f"epoch, which only a placeholder version may carry (one with a "
              f"`+` local segment, like `1.1.0+relarchgate`); {version!r} could "
              f"be a release. Build a release from its release branch.",
              file=sys.stderr, flush=True)
        return None
    got = subprocess.run(
        ["git", "-c", "safe.directory=*", "log", "-1", "--format=%H%x1f%at", "HEAD"],
        capture_output=True, text=True)
    sha, _, at = got.stdout.strip().partition("\x1f")
    if got.returncode or not at.isdigit():
        print(f"release_coord.py: REFUSED — --gate needs HEAD's author date, and "
              f"git could not give it: {got.stderr.strip() or 'no output'}",
              file=sys.stderr, flush=True)
        return None
    print(f"=== gate build: SOURCE_DATE_EPOCH={at}, the author date of HEAD "
          f"{sha[:9]} (not a release) ===", flush=True)
    return int(at)


def _commit_sha() -> str:
    """The commit this release is cut from, for manifest.json.

    Computed here, the only machine in the run with a git tree, and passed
    down as a `-D`. It is an argument rather than something the manifest
    builtin reads for itself: build-unit folds a step's command into its key,
    so a different commit gives a different key, and a warm store cannot
    answer with a manifest stamped with an earlier build's commit.

    Empty rather than a guess when there is no git tree: the field is then
    absent and reconcile reports that it cannot check provenance. A
    placeholder would make an inert check look like a passing one.
    """
    got = subprocess.run(["git", "rev-parse", "HEAD"],
                         capture_output=True, text=True)
    sha = got.stdout.strip()
    if got.returncode or len(sha) != 40:
        print("=== WARNING: no commit sha; manifest.json will carry no "
              "`commit` and provenance cannot be checked against it ===",
              flush=True)
        return ""
    return sha


# THE SPEC GATES ARE NOT THE RELEASE PATH'S TO RUN. The spec corpus is a
# property of the commit, gated where the commit merged; running it per release
# row would answer one question once per row.


def prepare_coordinator() -> None:
    """Everything a coordinator container needs before build-unit can place a step.

    One name for the whole preamble, which every coordinator job calls. Order
    matters: the harness (`_install_harness`), then ssh, which must precede any
    reach to the fleet.

    There is no `git config --global safe.directory`. The container runs as the
    ssh user that owns the bind-mounted tree, so git has no dubious ownership to
    refuse, and nothing writes a global git config.
    """
    _install_harness()
    _install_ssh()          # must precede any ssh (build-unit's [repo] sync)


def _install_harness() -> None:
    """The pinned build-unit wheel, and nothing built from this tree.

    build-unit runs on the pinned DS substrate `buildlib.harness_env()` puts on
    PYTHONPATH, published wheels kept under `/ds-cache/harness`, so the harness
    needs no `libds.a` or `pyds` from this commit, and a file built here cannot
    reach a release step.

    A coordinator places every step that builds; its local steps (src-bundle,
    the manifest, the `*-here` receipts) link nothing. `_check_tree_untouched`
    holds that before the graph runs."""
    buildlib.install_build_unit()


# Where the coordinator may write in the tree before the graph runs: its own
# scratch (`.build/`, which holds the build-unit wheel and the build records),
# the scaffold's `out/`, and the command script the scaffold drops at the root.
_COORD_SCRATCH = (".build/", "out/")


# What the last build left in the tree, path -> sha256, written when the graph
# returns. A release workspace keeps its tree between builds (R2), so the next
# build starts beside these files, and they are explained by this record.
_OUTPUTS = Path(".build") / "outputs.json"
_AFTER_CANCEL_ENV = "DS_AFTER_CANCEL"


def _not_the_commits() -> list[tuple[str, str]] | None:
    """[(git status code, path)] for everything outside the coordinator's
    scratch that is modified, untracked or ignored. None if git cannot say."""
    got = subprocess.run(
        ["git", "-c", "safe.directory=*", "status", "--porcelain=v1", "-z",
         "--ignored", "--untracked-files=all"],
        capture_output=True, text=True)
    if got.returncode:
        print(f"release_coord.py: cannot read the tree's state: "
              f"{got.stderr.strip()}", file=sys.stderr, flush=True)
        return None
    out = []
    for entry in got.stdout.split("\0"):
        path = entry[3:]
        if not path or _is_scratch(path):
            continue
        out.append((entry[:2], path))
    return out


def _is_scratch(path: str) -> bool:
    """The coordinator's own: `_COORD_SCRATCH`, or the scaffold's command script."""
    return path.startswith(_COORD_SCRATCH) or (
        "/" not in path and path.startswith(".") and path.endswith("-cmd.sh"))


def _sha256(path: str) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _record_outputs() -> None:
    """Write `_OUTPUTS`: every untracked or ignored file the build left, by digest.

    Run whenever build-unit has run, green or red: a failed build's outputs
    are still build-unit's, and the next build reuses or replaces them."""
    entries = _not_the_commits() or []
    record = {p: _sha256(p) for code, p in entries
              if code in ("??", "!!") and os.path.isfile(p)}
    _OUTPUTS.parent.mkdir(parents=True, exist_ok=True)
    _OUTPUTS.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n",
                        encoding="utf-8")
    print(f"=== recorded {len(record)} output(s) the next build may start "
          f"beside ({_OUTPUTS}) ===", flush=True)


def _record_a_cancelled_builds_outputs() -> None:
    """A cancel stops the container, so the build it stopped never reached
    `_record_outputs`, and what it fetched since the last record would be
    refused as written by nobody. The caller says, in `_AFTER_CANCEL_ENV`,
    when the last thing to happen here was a cancel. Called before this container writes
    anything, so everything recorded is the stopped build's. A step that left a
    file with no key behind it runs again and replaces it."""
    if os.environ.get(_AFTER_CANCEL_ENV):
        print("=== the last build here was cancelled: recording what it left ===",
              flush=True)
        _record_outputs()


def _check_tree_untouched() -> int:
    """Refuse to run the graph if anything but scratch differs from the commit
    and is not explained by the last build's record.

    Before build-unit runs every file in the tree is either the commit's, an
    output the last build in this workspace left (`_OUTPUTS`, by digest), or
    something this container wrote. Something it wrote at a path the graph
    declares is an Output with a digest no record explains: build-unit would
    reuse it, hash it into the
    manifest, or ship it. So anything else outside `_COORD_SCRATCH` that is
    modified, untracked or ignored is refused here, by name, before a step runs.
    A modified tracked file is never explained: the workspace is reset to the
    branch before a build.
    """
    entries = _not_the_commits()
    if entries is None:
        return 1
    known = json.loads(_OUTPUTS.read_text(encoding="utf-8")) \
        if _OUTPUTS.is_file() else {}
    stray = [f"{code} {path}" for code, path in entries
             if not (code in ("??", "!!") and path in known
                     and os.path.isfile(path) and _sha256(path) == known[path])]
    if not stray:
        print(f"=== the tree is the commit's, outside the coordinator's scratch "
              f"and {len(known)} recorded output(s) ===", flush=True)
        return 0
    print(f"release_coord.py: REFUSED — {len(stray)} path(s) in the tree are not "
          f"the commit's, and no build recorded them. Something on the "
          f"coordinator wrote them; a declared Output among them would be reused "
          f"or shipped with a digest no build explains:",
          file=sys.stderr, flush=True)
    for line in stray[:40]:
        print(f"    {line}", file=sys.stderr, flush=True)
    return 1


def _snapshot_public_tree() -> None:
    """Copy the release's tree for `src_bundle.py`. `_check_tree_untouched` has
    just said every file outside scratch and the last build's record is the
    commit's, and from here on a step may write beside them."""
    known = json.loads(_OUTPUTS.read_text(encoding="utf-8")) \
        if _OUTPUTS.is_file() else {}
    count = public_tree.snapshot(Path("."), public_tree.SNAPSHOT,
                                 lambda p: _is_scratch(p) or p in known)
    print(f"=== the public tree: {count} file(s) in {public_tree.SNAPSHOT} ===",
          flush=True)


def _check_epoch_reached(epoch: int) -> None:
    """Assert the archives carry this build's epoch.

    If SOURCE_DATE_EPOCH does not reach the steps, the tarballs still
    reproduce, because `buildlib.source_date_epoch` falls back to a fixed 0:
    two runs agree and every archive is stamped 1970. Reproducibility cannot
    tell the fallback from the mechanism; the date can.

    Advisory rather than fatal: a wrong mtime is a provenance defect, not a
    broken tarball. It names every archive and member that is wrong.
    """
    import tarfile
    found = sorted(Path("builds").glob("ds-libds-*.tar.gz"))
    if not found:
        print("=== no tarball to check — skipping the epoch assertion ===",
              flush=True)
        return

    # EVERY archive, and every member of it: a check of one names one row and
    # says nothing of the rest.
    empty = [p.name for p in found]
    bad: list[str] = []
    for path in found:
        with tarfile.open(path) as tf:
            stamps = {m.mtime for m in tf}
        if stamps:
            empty.remove(path.name)
        wrong = sorted(s for s in stamps if s != epoch)
        if wrong:
            shown = ", ".join(str(s) for s in wrong[:4])
            more = "" if len(wrong) <= 4 else f", +{len(wrong) - 4} more"
            bad.append(f"{path.name} [{shown}{more}]")
    for name in empty:
        print(f"=== {name} is EMPTY ===", flush=True)

    if not bad:
        print(f"=== all {len(found)} archive(s) carry the release "
              f"epoch {epoch}, in every member ===", flush=True)
        return

    if all(b.endswith("[0]") for b in bad):
        why = ("that is the 1970 FALLBACK, so SOURCE_DATE_EPOCH is not reaching "
               "the steps at all — check that Env survives placement; env does "
               "not cross an ssh boundary")
    else:
        why = "something overrides the epoch between here and the archive"
    print(f"=== WARNING: {len(bad)} of {len(found)} archive(s) do not "
          f"carry this build's epoch {epoch} — {why}. The assets still "
          f"reproduce; their provenance is wrong. ===", flush=True)
    for b in bad:
        print(f"===   {b} ===", flush=True)


def _check_every_sums_row_is_a_file() -> int:
    """Refuse a SHA256SUMS row naming a file the asset set does not contain.

    FATAL, where `_check_epoch_reached` above is advisory, and the difference is
    what each defect costs downstream. A wrong mtime ships a correct tarball with
    wrong provenance. A phantom row cannot be published at all — `publish.collect()`
    exits on it — so continuing produces a release that is already known not to
    work.

    IT RUNS BEFORE ANYTHING IS SIGNED: signing comes before publish's
    `collect()`, so a bad row found at publish time has already cost a
    smartcard touch. A gate's receipt can become a row, since
    `build.manifest` cannot tell a gating input from an artifact.
    """
    sums = Path("builds") / "SHA256SUMS"
    if not sums.is_file():
        print("=== SHA256SUMS: absent — nothing to check ===", flush=True)
        return 0

    # `sha256sum` format: digest, two spaces, name. Names are relative to the
    # directory the file sits in, which is where the assets are staged.
    missing: list[str] = []
    rows = 0
    for line in sums.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rows += 1
        name = line.split("  ", 1)[-1].strip()
        if not (sums.parent / name).is_file() and not (Path("dist") / name).is_file():
            missing.append(name)

    if not missing:
        print(f"=== SHA256SUMS: all {rows} row(s) name a staged file ===", flush=True)
        return 0

    print(f"=== SHA256SUMS ERROR: {len(missing)} of {rows} row(s) name no file in "
          f"the asset set — the release cannot be published and must not be "
          f"signed ===", file=sys.stderr, flush=True)
    for name in missing:
        print(f"===   {name} ===", file=sys.stderr, flush=True)
    print("=== A row with no file is usually a build-unit Product that is an "
          "ORDERING input rather than an artifact: everything the `manifest` "
          "step Consumes becomes a row. Check what was added to `rule manifest` "
          "in runtime/docker/release.build. ===", file=sys.stderr, flush=True)
    return 1


def _check_notices() -> int:
    """Every built tarball AND WHEEL gives notice for exactly the code it carries.

    FATAL and before signing, for `_check_every_sums_row_is_a_file`'s reason and
    one of its own: once published, the redistribution has happened without the
    notice. The per-row release gates read the tarballs; this reads the
    wheels too. Only on a full release set — a `--target` run builds one asset and has no
    SHA256SUMS, and the check's vacuity control would call that a failure.
    """
    if not (Path("builds") / "SHA256SUMS").is_file():
        print("=== notices: no SHA256SUMS, not a full release set — skipped ===",
              flush=True)
        return 0
    import notices_check
    print("=== notices: tarballs and wheels ===", flush=True)
    return notices_check.main(["notices_check", "builds", "dist"])


def _stage_out() -> None:
    """Copy the release artifacts into out/, which is what the scaffold ships back.

    release.build's Outputs land in builds/, and the job's caller takes back
    out/. Copying rather than moving keeps builds/ intact as the Output
    location, so a warm re-run still hits the cache.

    A FULL RELEASE SET STAGES ITS ASSETS AND NOTHING ELSE: the files SHA256SUMS
    names, and SHA256SUMS and manifest.json themselves. out/ becomes the asset
    set, and steps write more than assets into builds/ (a gate's JUnit report,
    a step's intermediate input); a file in the asset directory that is not an
    asset could be signed or shipped. A run with no SHA256SUMS (a `--target`
    build) has no asset set to stage to, and stages what it built."""
    out = Path("out")
    out.mkdir(exist_ok=True)
    # BOTH dirs. release.build writes the tarballs, manifest and SHA256SUMS to
    # builds/ and the wheels to dist/, the same split publish's collect()
    # walks.
    sums = Path("builds") / "SHA256SUMS"
    keep = None
    if sums.is_file():
        keep = {"SHA256SUMS", "manifest.json"} | {
            line.split("  ", 1)[-1].strip()
            for line in sums.read_text(encoding="utf-8").splitlines() if line.strip()}
    for d in (Path("builds"), Path("dist")):
        if not d.is_dir():
            continue
        for src in sorted(d.iterdir()):
            if not src.is_file():
                continue
            if keep is not None and src.name not in keep:
                print(f"=== not an asset, not staged: {src} ===", flush=True)
                continue
            shutil.copy2(src, out / src.name)
            print(f"=== staged {src} -> {out / src.name} ===", flush=True)


# The publisher's plan, which decides which files become release assets, is
# checked where the publisher runs, before the tag, not in this container.


def _missing_imports() -> list[str]:
    """The graphs release.build imports that this tree lacks, named on stderr."""
    missing = [p.name for p in _IMPORTS if not p.is_file()]
    if missing:
        print(f"release_coord.py: {_RELEASE_BU} imports {', '.join(missing)}, "
              f"which this tree does not have at the repo root. "
              f"Refusing before anything is built.", file=sys.stderr)
    return missing


def main(argv: list[str]) -> int:
    args = argv[1:]
    dry = "--dry-run" in args
    # --no-carry: every miss runs at this revision and nothing is carried. An
    # operation, not a commit: it moves no key. For when a carried entry's
    # provenance cannot be trusted. The revision is still recorded, so the next
    # build may carry from this one.
    no_carry = "--no-carry" in args
    # --gate: a `release-*` check, building one row of a branch that is not a
    # cut. Its epoch is HEAD's (`_gate_epoch`).
    gate = "--gate" in args
    rest = [a for a in args if a not in ("--dry-run", "--no-carry", "--gate")]
    exclude: set[str] = set()
    while "--exclude-host" in rest:
        at = rest.index("--exclude-host")
        if at + 1 >= len(rest):
            print("release_coord.py: --exclude-host takes an ssh alias",
                  file=sys.stderr)
            return 2
        exclude.add(rest[at + 1])
        del rest[at:at + 2]
    if not 1 <= len(rest) <= 2:
        print("usage: release_coord.py <version> [target] [--dry-run] [--no-carry] "
              "[--gate] [--exclude-host ALIAS]...", file=sys.stderr)
        return 2
    version = rest[0]
    # An optional single target, so one artifact can be driven on its own
    # without the whole manifest's run reaching every host.
    target = rest[1] if len(rest) == 2 else _TARGET
    if _missing_imports():
        return 1

    # ONE value, used twice: passed to build-unit, then asserted against what came out.
    # Recomputing it for the check would compare the epoch to itself and prove
    # nothing — the same trap `store_key`'s docstring records for re-derived knobs.
    # First, before anything is built or any host is reached: a refusal is free.
    epoch = _gate_epoch(version) if gate else _release_epoch(version, dry)
    if epoch is None:
        return 1
    run = [] if dry else _run_flags()
    if run is None:
        return 1
    if no_carry and not dry:
        run += ["--no-carry"]
        print("=== --no-carry: every miss runs at this revision; nothing is "
              "carried ===", flush=True)

    if not dry:
        _record_a_cancelled_builds_outputs()
    prepare_coordinator()
    env = buildlib.harness_env()
    wide: list[str] = []
    if not dry:
        # A dry run places nothing and syncs nothing, so there is no reason to
        # reach out to the fleet at all. The fleet first: the image builds below
        # reach only the hosts it keeps.
        # The image builds are the expensive part, since a host missing an image
        # pays a full docker build. A dry run asserts no caps, so it reads no
        # image name either.
        row = gate and target != _TARGET
        if row:
            keep = _row_hosts(target, version)
            if keep is None:
                return 1
            exclude |= {alias for alias, _ in _sync_hosts()} - keep
        got = placed(frozenset(exclude), row)
        if got is None:
            return 1
        fleet, env = got
        _prune_kept_runs(fleet)
        # As many steps in flight as the kept hosts have slots, and one for the
        # coordinator's own (`_width`). A host never runs more than its `[slots]`
        # count, each in a slot tree of its own; a host build.ini gives no count
        # runs one step at a time. Unset, build-unit would run the whole release
        # one step at a time.
        wide = ["--jobs", str(_width(fleet)), *run]
        # Last before the graph. A dry run is exempt: it hashes and ships
        # nothing, and may run in a tree that already holds a libds.a.
        if _check_tree_untouched():
            return 1
        _snapshot_public_tree()

    cmd = buildlib.harness(*(["--dry-run"] if dry else wide), "-D", f"version={version}",
                           "-D", f"source_date_epoch={epoch}",
                           "-D", f"commit={_commit_sha()}",
                           *buildlib.release_libds_params())
    cmd += [_RELEASE_BU, target, *(_MAKE_ONLY if target == _TARGET else ())]
    print("=== " + " ".join(cmd) + " ===", flush=True)
    rc = subprocess.run(cmd, env=env).returncode
    if not dry:
        _record_outputs()
    if rc == 0 and not dry:
        # BEFORE staging, so it reads what build-unit produced rather than a copy, and
        # so the warning appears above the asset list rather than buried under it.
        _check_epoch_reached(epoch)
        rc = _check_every_sums_row_is_a_file() or rc
        rc = _check_notices() or rc
        _stage_out()
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
