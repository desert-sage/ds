# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""The images a release is built in, each tagged by the digest of what it is
built from, and built on a host over ssh when the host lacks it.

`ensure(host, name)` gives the tag of image `name` on `host`, building it and
the images it is built on first if the host does not have them. The tag is
`ds-<name>:<arch>-<digest>`, the digest covering the Dockerfile, every file in
its build context and the digests of the images it is built on, so a change to
any of them is a new tag and an unchanged image is reused wherever it is.

`_IMAGES` names the images a release build places steps in (build.ini's
[caps]) and the ones they are built on; `_CONTEXT` names the files each one's
Dockerfile COPYs beyond itself. Other tooling may add images of its own to
both tables before it asks for them.
"""
from __future__ import annotations

import configparser
import hashlib
import io
import os
import re
import shlex
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCKER_DIR = ROOT / "runtime" / "docker"

_IMAGES = {
    "base": ("ds-base.Dockerfile", []),
    "deps": ("ds-deps.Dockerfile", ["base"]),
    "python": ("ds-python.Dockerfile", ["deps"]),
    "build": ("ds-build.Dockerfile", ["python"]),
    "emsdk": ("ds-emsdk.Dockerfile", ["python"]),
    "test": ("ds-test.Dockerfile", ["python"]),
    "musl": ("ds-musl.Dockerfile", []),
    "musl-test": ("ds-musl-test.Dockerfile", ["musl"]),
    "musl-wheel": ("ds-musl-wheel.Dockerfile", ["musl-test"]),
    "armv6hf": ("ds-armv6hf.Dockerfile", ["test"]),
}


def names() -> list[str]:
    return list(_IMAGES)


def built_on(name: str, base: str) -> bool:
    deps = _IMAGES[name][1]
    return base in deps or any(built_on(d, base) for d in deps)


APT_PROXY = os.environ.get("DS_APT_PROXY", "")
# Where the musl images take vendor/apk.lock's packages from, ds-armv6hf
# vendor/sysroot.lock's, and ds-test riscv64's vendor/valgrind.lock's: a store
# holding the build-inputs releases. Unset, the Dockerfiles' own default, the
# public one, stands.
BUILD_INPUTS = os.environ.get("DS_BUILD_INPUTS", "")


def build_args(name: str) -> dict[str, str]:
    args = {"base": {"APT_PROXY": APT_PROXY},
            "musl": {"BUILD_INPUTS": BUILD_INPUTS},
            "musl-test": {"BUILD_INPUTS": BUILD_INPUTS},
            "test": {"BUILD_INPUTS": BUILD_INPUTS},
            "armv6hf": {"BUILD_INPUTS": BUILD_INPUTS}}.get(name, {})
    return {k: v for k, v in args.items() if v}


_CONTEXT: dict[str, tuple[str, ...]] = {
    "base": ("vendor/glibc/glibc-release-key.asc",
             "runtime/docker/glibc_link_install.py"),
    "deps": ("scripts/vendor/vendor.py", "scripts/vendor/vendor_shared.py",
             "vendor/deps.lock"),
    "emsdk": ("scripts/vendor/vendor.py", "vendor/deps.lock",
              "scripts/vendor/mercury-wasm32.py"),
    "musl": ("vendor/apk.lock",),
    "musl-test": ("vendor/apk.lock",),
    "test": ("vendor/valgrind.lock",),
    "armv6hf": ("vendor/sysroot.lock", "scripts/vendor/deb_snapshot.py",
                "runtime/docker/armv6hf_sysroot.py", "runtime/docker/armv6hf.cmake",
                "runtime/docker/armv6hf-meson.ini"),
}


def _dockerfile(name: str) -> bytes:
    fn, _ = _IMAGES[name]
    return (DOCKER_DIR / fn).read_bytes()


def _repo_root() -> Path:
    return ROOT


def build_input(name: str) -> bytes:
    files = _CONTEXT.get(name, ())
    if not files:
        return _dockerfile(name)
    root, buf = _repo_root(), io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        df = _dockerfile(name)
        info = tarfile.TarInfo("Dockerfile")
        info.size = len(df)
        tar.addfile(info, io.BytesIO(df))
        for rel in files:
            tar.add(root / rel, arcname=rel)
    return buf.getvalue()


_PINNED: dict[str, str] = {
    "deps": "ds-deps.pin",
}


def _pin(name: str) -> dict[str, str]:
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(DOCKER_DIR / _PINNED[name], encoding="utf-8")
    section = f"ds-{name}"
    if not cp.has_section(section):
        return {}
    return {k: v.strip() for k, v in cp.items(section)}


def pinned_id(name: str) -> str:
    value = _pin(name).get("id", "")
    if not re.fullmatch(r"[0-9a-f]{12}", value):
        sys.exit(f"images: runtime/docker/{_PINNED[name]} pins no id for "
                 f"ds-{name} (12 lowercase hex digits); got {value!r}")
    return value


def _check_pinned_parents(name: str) -> None:
    pin = _pin(name)
    for dep in _IMAGES[name][1]:
        want, have = pin.get(dep, ""), _sha(dep)
        if want != have:
            sys.exit(
                f"images: ds-{name} is pinned to id {pin.get('id', '?')}, "
                f"built FROM ds-{dep} {want or '(not recorded)'}, but ds-{dep} "
                f"is now {have}. Everything built on ds-{name} would keep the "
                f"old ds-{dep}. Give runtime/docker/{_PINNED[name]} a new "
                f"[ds-{name}] id and set `{dep} = {have}`: that rebuilds "
                f"ds-{name} on the new ds-{dep}.")


def _sha(name: str) -> str:
    if name in _PINNED:
        _check_pinned_parents(name)
        return pinned_id(name)
    _, deps = _IMAGES[name]
    h = hashlib.sha256()
    for dep in deps:
        h.update(_sha(dep).encode())
    h.update(_dockerfile(name))
    for rel in sorted(_CONTEXT.get(name, ())):
        h.update(rel.encode())
        h.update((_repo_root() / rel).read_bytes())
    return h.hexdigest()[:12]


def host_arch(host: str) -> str:
    r = subprocess.run(
        ["ssh", host, "docker version --format '{{.Server.Arch}}'"],
        capture_output=True, text=True,
    )
    arch = r.stdout.strip()
    if r.returncode != 0 or not arch:
        sys.exit(f"images: cannot read docker server arch on {host}: "
                 f"{r.stderr.strip() or 'no output'}")
    return arch


def tag(name: str, arch: str) -> str:
    if name not in _IMAGES:
        sys.exit(f"images: unknown image '{name}' (have: {', '.join(_IMAGES)})")
    return f"ds-{name}:{arch}-{_sha(name)}"


def warn_if_ref_differs(name: str, ref: str) -> None:
    if name not in _IMAGES:
        return
    fns = []
    def _chain(n: str) -> None:
        fn, deps = _IMAGES[n]
        for d in deps:
            _chain(d)
        fns.append(fn)
    _chain(name)

    against = _pushed_ref(ref)
    if against is None:
        return
    for fn in fns:
        local = (DOCKER_DIR / fn).read_bytes()
        try:
            at_ref = subprocess.run(
                ["git", "show", f"{against}:runtime/docker/{fn}"],
                capture_output=True, check=True,
            ).stdout
        except (subprocess.CalledProcessError, FileNotFoundError):
            return
        if local != at_ref:
            stale = ("\n  (compared against your local '" + ref + "'; there is "
                     "no origin/" + ref + " to check, so it may simply be "
                     "behind what you pushed)") if against == ref else ""
            print(
                f"images: WARNING — runtime/docker/{fn} differs between your working "
                f"tree and '{against}'.\n"
                f"  The image is built from your LOCAL file; the source under test "
                f"comes from '{ref}' as GITEA has it.\n"
                f"  This run therefore tests a combination that exists in neither. "
                f"Push your Dockerfile change, or build the branch that has it."
                f"{stale}",
                file=sys.stderr, flush=True,
            )
            return


def _pushed_ref(ref: str) -> str | None:
    for cand in (f"origin/{ref}", ref):
        r = subprocess.run(["git", "rev-parse", "--verify", "--quiet",
                            f"{cand}^{{commit}}"], capture_output=True)
        if r.returncode == 0:
            return cand
    return None


def alias(name: str) -> str:
    return f"ds-{name}:latest"


HOST_LOCKS = "/ci/ds-ci/locks"
# docker's buildx client keeps its state, and a lock, under $HOME/.docker/buildx
# unless BUILDX_CONFIG names another place. $HOME on a fleet host is the NFS
# home, read-only, so every build names this directory on the host's own disk.
HOST_BUILDX = "/ci/ds-ci/buildx"


def _under_home(path: str) -> bool:
    return path == "/home" or path.startswith("/home/")


def refuse_home_or_nfs_locks(host: str) -> None:
    """Abandon unless the lock and buildx directories are on `host`'s own disk."""
    for d in (HOST_LOCKS, HOST_BUILDX):
        r = subprocess.run(["ssh", host, f"mkdir -p {d} && stat -f -c %T {d}"
                                         f" && readlink -f {d}"],
                           capture_output=True, text=True)
        out = r.stdout.split()
        kind, real = (out + ["", ""])[:2]
        if (r.returncode != 0 or len(out) != 2 or kind.startswith("nfs")
                or _under_home(d) or _under_home(real)):
            sys.exit(f"images: abandoned before anything ran: {host}:{d} "
                     f"is {kind or 'unreadable'} at {real or '?'} ({r.stderr.strip()}). "
                     f"No clone, build or store goes under /home or on NFS.")


def build_command(image_tag: str, args: str) -> str:
    """The `docker build` an image's build runs on its host, reading the context
    from stdin, with buildx's state in HOST_BUILDX."""
    return f"DOCKER_BUILDKIT=1 BUILDX_CONFIG={HOST_BUILDX} docker build -t {image_tag} {args}-"


# The host's CA bundle, which trusts the fleet's own CA, behind which the
# build-inputs store is served (BUILD_INPUTS). A build's containers carry their
# base image's bundle, so each RUN that fetches from the store mounts this one,
# handed to the build as the BuildKit secret `host-ca`, over the image's for
# that step alone: nothing of it is written into a layer. A host without one
# hands none, and the step uses the image's own bundle.
HOST_CA = "/etc/ssl/certs/ca-certificates.crt"
HOST_CA_SECRET = "host-ca"


def _host_ca_args(host: str) -> str:
    """`--secret` naming the host's CA bundle, when the host has one."""
    r = subprocess.run(["ssh", host, f"test -f {HOST_CA}"])
    return f"--secret id={HOST_CA_SECRET},src={HOST_CA} " if r.returncode == 0 else ""


def _host_has(host: str, image_tag: str) -> bool:
    r = subprocess.run(
        ["ssh", host, f"docker image inspect {image_tag} >/dev/null 2>&1"],
    )
    return r.returncode == 0


def _retag(host: str, t: str, name: str) -> None:
    subprocess.run(["ssh", host, f"docker tag {t} {alias(name)}"], check=False)


WATCH_SECONDS = 5


def remote_build(lock: str, check: str, build: str, poll: int = WATCH_SECONDS) -> str:
    base = lock.rsplit("/", 1)[-1]
    say = (f'echo "images: waiting on {base}, which another run holds:" >&2; '
           f'ps -C flock -o etime=,args= | grep -F "{base}" | cut -c1-160 >&2; ')
    return (f"mkdir -p {HOST_LOCKS} {HOST_BUILDX}; "
            f"{{ while kill -0 $PPID 2>/dev/null; do sleep {poll}; done; "
            "kill -TERM 0; } </dev/null >/dev/null 2>&1 & w=$!; "
            f"flock -n {lock} true || {{ {say}}}; "
            f"flock {lock} sh -c '{check} || {build}'; rc=$?; "
            "kill $w 2>/dev/null; exit $rc")


def ensure(host: str, name: str) -> str:
    refuse_home_or_nfs_locks(host)
    arch = host_arch(host)
    t = tag(name, arch)
    if _host_has(host, t):
        _retag(host, t, name)
        return t
    _, deps = _IMAGES[name]
    args = f"--build-arg TARGETARCH={arch} "
    for dep in deps:
        dep_tag = ensure(host, dep)
        args += f"--build-arg BASE={dep_tag} "
    for k, v in build_args(name).items():
        args += f"--build-arg {shlex.quote(f'{k}={v}')} "
    args += _host_ca_args(host)
    print(f"images: building {t} on {host} ...", file=sys.stderr)
    lock = "/ci/ds-ci/locks/" + t.replace(":", "_").replace("/", "_") + ".lock"
    build = build_command(t, args)
    r = subprocess.run(
        ["ssh", host,
         remote_build(lock, f"docker image inspect {t} >/dev/null 2>&1", build)],
        input=build_input(name),
    )
    if r.returncode != 0:
        sys.exit(f"images: build of {t} failed (rc={r.returncode})")
    _retag(host, t, name)
    return t


def prepare(host: str, image: str) -> int:
    """build-unit's `[docker] prepare` for target `<host>|<image>`: build or
    check `image` on `host` with `ensure`, when the build places its first step
    there (ds-lang/build-unit#86). `image` is the content tag the run's
    build.ini placed the row by, so a tree whose files hash to another refuses
    rather than run its steps in an image it does not describe."""
    name = image.split(":", 1)[0].removeprefix("ds-")
    if name not in _IMAGES:
        print(f"images: prepare: {image} is no image this tree builds "
              f"(have: {', '.join(_IMAGES)})", file=sys.stderr)
        return 2
    got = ensure(host, name)
    if got != image:
        print(f"images: prepare: {host} was placed by {image}, but this tree's "
              f"files make {got}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str]) -> int:
    """`images.py prepare <host> <image>`: `prepare`, from a build.ini command."""
    if len(argv) != 3 or argv[0] != "prepare":
        print("usage: images.py prepare <host> <image>", file=sys.stderr)
        return 2
    return prepare(argv[1], argv[2])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
