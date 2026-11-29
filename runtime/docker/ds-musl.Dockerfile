# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
# ds-musl — the musl-libc build toolchain (Alpine). It does NOT derive from
# ds-base (Debian/glibc): a musl libds is compiled by a musl-native gcc and
# links a musl-built libprotobuf-c.
# `scripts/release/build_libds_tarball.py`, run in here, detects the *-musl
# toolchain and emits ds-libds-<ver>-linux-musl-<arch>.tar.gz for the release
# set.
#
# Built content-addressed like the other DS images (scripts/release/images.py);
# a release builds libds in it as a capability-placed step (build.ini [caps]
# `musl`).
#
# ── ALPINE 3.22 ───────────────────────────────────────────────────────────────
#
# gcc, binutils, protobuf and RE2 are the same versions on every platform, and
# only the libc varies: Alpine 3.22's gcc 14.2.0 and binutils 2.44 are
# ds-base's trixie's, and the two files' versions must stay equal.
FROM alpine:3.22@sha256:14358309a308569c32bdc37e2e0e9694be33a9d99e68afb0f5ff33cc1f695dce

# build-base = gcc/g++/musl/binutils/make; protobuf-dev = protoc + descriptors.
# git for provenance. python3 runs the Python build recipes. cmake and
# autotools build the vendored set as build-unit steps (Abseil and RE2 are
# cmake, protobuf-c is autotools); curl because vendor.py fetches the pinned
# tarballs.
#
# ── NO re2-dev AND NO protobuf-c-dev, DELIBERATELY ───────────────────────────
#
# RE2 is DS's regex ([LREG.7.1] / [LREG.8.1]), so the musl tarball carries
# ds_re2.o like every other build of libds.a, from `deps.lock`'s pin. With the
# distro packages absent that is a property of the image, not of the order
# `vendor.dep_env` puts the prefixes in, and the musl and glibc tarballs carry
# one RE2 and one protobuf-c.
#
# `protobuf-dev` stays for `protoc`, which build_libds_tarball.py asserts on
# PATH. `protobuf-c-dev` and `protobuf-c-compiler` are absent because
# libds's build takes `protoc-gen-c` from the vendored prefix, and `.pb-c.c` carries
# version guards against the `libprotobuf-c.h` it compiles with: generator and
# runtime must match.
#
# ── THE COMPILE TOOLCHAIN IS VERSION-PINNED ──────────────────────────────────
#
# `build-base` is a metapackage with no version constraint on its members, and
# the digest-pinned base fixes only the initial package set, so the four that
# decide the bytes are named explicitly. `build-base` stays for the rest of its
# closure (make, and the fixup packages).
#
# musl and musl-dev 1.2.5-r13 add one patch over r12, CVE-2026-107891, to
# `src/regex/regcomp.c` (POSIX regcomp); libds's regex is RE2, and nothing it
# links calls regcomp.
#
# ── THE BYTES ARE KEPT, NOT RE-FETCHED ───────────────────────────────────────
#
# Alpine keeps no archive of superseded versions, so the whole closure this
# image installs, and ds-musl-test's, is captured once per arch, kept as the
# assets of the build-inputs release `alpine-apk-<store>`, each `<arch>-<file>`,
# and named with its sha256 in `vendor/apk.lock`. BUILD_INPUTS is where that
# repository's releases are served. This step installs those files and nothing
# else, offline; apk still checks Alpine's signature on each. The request below
# is then satisfied from what is installed, `--no-network`, so it also checks
# that the capture covered it. A bump is a re-capture.
#
# `--repositories-file /dev/null` is what makes it offline: `--no-network` alone
# still fetches v3.22's APKINDEX. With no repositories apk reaches nothing, and
# a package the capture missed is `no such package`, not a download.
#
# A mirror served behind its own CA, which the base image's bundle does not
# hold, needs the host's bundle, passed as the secret `host-ca`
# (scripts/release/images.py), mounted over the image's for this
# step alone and written into no layer. A build given none, from the public
# store, uses the image's own. Each file is held to its sha256 either way.
COPY vendor/apk.lock /tmp/apk.lock
ARG BUILD_INPUTS=https://github.com/desert-sage/build-inputs/releases/download
RUN --mount=type=secret,id=host-ca,target=/etc/ssl/certs/ca-certificates.crt set -eu; \
    arch="$(apk --print-arch)"; \
    store="$(sed -n 's/^store //p' /tmp/apk.lock)"; \
    grep "^musl $arch " /tmp/apk.lock > /tmp/apk.rows || true; \
    test -s /tmp/apk.rows || { echo "ds-musl: vendor/apk.lock has no musl row for $arch" >&2; exit 1; }; \
    mkdir /tmp/apk; \
    while read -r set a file sha; do \
        wget -q -O "/tmp/apk/$file" "$BUILD_INPUTS/alpine-apk-$store/$a-$file"; \
        echo "$sha  /tmp/apk/$file" | sha256sum -c -s; \
    done < /tmp/apk.rows; \
    apk add --no-cache --no-network --repositories-file /dev/null /tmp/apk/*.apk; \
    rm -rf /tmp/apk /tmp/apk.rows /tmp/apk.lock
RUN apk add --no-network --no-cache --repositories-file /dev/null \
        build-base=0.5-r3 \
        gcc=14.2.0-r6 \
        g++=14.2.0-r6 \
        binutils=2.44-r3 \
        musl-dev=1.2.5-r13 \
        make=4.4.1-r3 \
        cmake \
        autoconf automake libtool \
        curl \
        protobuf-dev \
        python3 \
        git \
        flex \
        bison

# build.ini's [docker] python is one global path for the whole fleet,
# /usr/local/bin/python3, and Alpine's apk puts it at /usr/bin/python3. Without
# this link a build-unit step placed here fails as a transport failure (1028),
# not as a missing interpreter.
RUN ln -s /usr/bin/python3 /usr/local/bin/python3

# ── cosign, because this image VENDORS ───────────────────────────────────────
#
# `scripts/vendor/vendor.py` verifies every dependency's sigstore bundle before
# building it, and the musl tarballs' Abseil, protobuf, protobuf-c and RE2 are
# built in this image, so a host whose /ds-cache is cold needs cosign here.
#
# A second copy of ds-base's block, since this image has no ds-base under it:
# the digests are the same pinned bytes, the two kept together. Pinned by
# digest and not by signature, as in ds-base: a verifier that verified itself
# would prove nothing.
ARG COSIGN_VERSION=3.1.3
ARG COSIGN_SHA256_X64=4629c757b7618056f8ddd7e2625ae9fdd94c0372a65049520bc7d9df9efc7f71
ARG COSIGN_SHA256_ARM64=c5d324e091826b0d7a78eb16fef316450b4eb9aaec045611c08ba06f5e73220a
ARG COSIGN_SHA256_RISCV64=9736177c6be33e4493304fc34feb8aa29209d531b3d40142d7e2a40bbe2f542f
RUN set -eu; \
    case "$(uname -m)" in \
        x86_64)  cosign_arch=amd64;   cosign_sha="$COSIGN_SHA256_X64" ;; \
        aarch64) cosign_arch=arm64;   cosign_sha="$COSIGN_SHA256_ARM64" ;; \
        riscv64) cosign_arch=riscv64; cosign_sha="$COSIGN_SHA256_RISCV64" ;; \
        *) echo "ds-musl: no cosign build for $(uname -m)" >&2; exit 1 ;; \
    esac; \
    url="https://github.com/sigstore/cosign/releases/download/v${COSIGN_VERSION}/cosign-linux-${cosign_arch}"; \
    curl -fsSL "$url" -o /usr/local/bin/cosign; \
    echo "$cosign_sha  /usr/local/bin/cosign" | sha256sum -c -; \
    chmod +x /usr/local/bin/cosign; \
    cosign version

# The trust anchor beside the verifier, as in ds-base: `cosign verify-blob`
# needs a trusted root, and `scripts/vendor/vendor.py` passes
# `--trusted-root "$DS_SIGSTORE_ROOT"`.
ARG SIGSTORE_ROOT_SHA256=6494e21ea73fa7ee769f85f57d5a3e6a08725eae1e38c755fc3517c9e6bc0b66
RUN set -eu; \
    mkdir -p /opt/sigstore; \
    curl -fsSL "https://tuf-repo-cdn.sigstore.dev/targets/${SIGSTORE_ROOT_SHA256}.trusted_root.json" \
         -o /opt/sigstore/trusted_root.json; \
    echo "$SIGSTORE_ROOT_SHA256  /opt/sigstore/trusted_root.json" | sha256sum -c -
ENV DS_SIGSTORE_ROOT=/opt/sigstore/trusted_root.json

# ── Mercury, for the static musl `dsc` ───────────────────────────────────────
#
# ONE `dsc` PER LINUX ARCHITECTURE, LINKED HERE FULLY STATIC: a binary with no
# NEEDED entries at all runs on any Linux of its architecture, glibc or musl,
# so it ships in both libds tarballs of that architecture and in its pyds
# wheel. Only a musl libc links that way: glibc's static libc still loads its
# NSS modules at run time. `scripts/release/release_dsc.py link
# --fully-static` refuses outside a musl toolchain for that reason.
#
# The same Mercury ds-base builds, from the same pinned srcdist, digest and
# grade, the three copies (ds-base, ds-check, this) equal. Not inherited, because this Alpine outlier has no
# ds-base under it (this file's header). `flex` and `bison` are in the request
# block above for the same reason ds-base's apt layer carries them: the
# srcdist ships no generated lexer or parser, and vendor/apk.lock pins their
# bytes as it pins the rest of the closure.
#
# BUSYBOX TAR, so no `--strip-components`: the srcdist unpacks into its own
# `mercury-srcdist-<version>` directory, and the build runs there.
#
# NO GCC OR ASM LABELS, answered rather than probed. configure's `gcc labels`
# test program never exits on riscv64 under this toolchain, and configure names
# no riscv64 case to skip it. On amd64 (PIC, gcc 5+) and aarch64 (PIC, gcc 9+) configure already
# answers `no` to both without running anything, so this is the answer those
# two architectures get, given to the third. `hlc.gc` is a high-level C grade
# and uses neither; ds-emsdk presets the same two for the same test.
ARG MERCURY_VERSION=22.01.8
ARG MERCURY_SHA256=a097e8cc8eca0152ed9527c1caf73e5c9c83f6ada1d313a25b80fe79072fbad8
ARG MERCURY_GRADE=hlc.gc
# The whole bin/ goes on PATH, as in ds-base: `mmc` runs `mkinit`, `mgnuc`,
# `ml` and c2init by bare name.
ENV PATH=/opt/mercury/bin:$PATH
RUN set -eu; \
    url="https://dl.mercurylang.org/release/mercury-srcdist-${MERCURY_VERSION}.tar.gz"; \
    curl -fsSL "$url" -o /tmp/mercury.tar.gz; \
    echo "${MERCURY_SHA256}  /tmp/mercury.tar.gz" | sha256sum -c -; \
    mkdir -p /tmp/mercury-src; \
    tar -xzf /tmp/mercury.tar.gz -C /tmp/mercury-src; \
    cd "/tmp/mercury-src/mercury-srcdist-${MERCURY_VERSION}"; \
    mercury_cv_gcc_labels=no mercury_cv_asm_labels=no \
    ./configure --prefix=/opt/mercury \
        --enable-libgrades="${MERCURY_GRADE}" \
        --with-default-grade="${MERCURY_GRADE}"; \
    make PARALLEL=-j"$(nproc)"; \
    make install PARALLEL=-j"$(nproc)"; \
    cd /; \
    rm -rf /tmp/mercury-src /tmp/mercury.tar.gz; \
    mmc --version; \
    mmc --output-grade-string
