# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
# ds-musl-test — ds-musl plus what the BEHAVIOUR SUITE needs, and nothing else.
#
# ## Why a sibling rather than more packages in ds-musl
#
# `ds-musl` is the image the musl rows BUILD in. It is deliberately lean: it
# vendors from cold on any host, and every package in it is a package the
# shipped artifact's toolchain might touch. The test dependencies — pytest,
# cmocka, an interpreter — are needed by nothing that ships.
#
# ## The interpreter
#
# CPython is built here from a source tarball pinned by sha256, on the same
# base and with the same pinned gcc that built the artifact, so the pyds
# binding that links the shipped `libds.a` and the artifact share a toolchain.
#
# ## What is deliberately ABSENT
#
# `re2` and `protobuf-c` from apk. With a system `re2-dev` here the system copy
# gets linked in place of the vendored one, every check stays green, and the
# divergence is invisible. The NetBSD host's preflight bans the same two
# packages for the same reason (runtime/hosts/netbsd/README.md).
ARG BASE=ds-musl:latest
FROM ${BASE}

# cmocka for libds-unit; the autotools/pkgconf set because CPython's configure
# wants them. NOT re2, NOT protobuf-c — see the header.
#
# FROM KEPT BYTES, as ds-musl's are: the closure of the request below is
# the `musl-test` rows of `vendor/apk.lock`, installed offline from the
# build-inputs release `alpine-apk-<store>` after each file's sha256 is
# checked, through the host's CA bundle where the build is handed one
# (`host-ca`). See
# ds-musl.Dockerfile.
COPY vendor/apk.lock /tmp/apk.lock
ARG BUILD_INPUTS=https://github.com/desert-sage/build-inputs/releases/download
RUN --mount=type=secret,id=host-ca,target=/etc/ssl/certs/ca-certificates.crt set -eu; \
    arch="$(apk --print-arch)"; \
    store="$(sed -n 's/^store //p' /tmp/apk.lock)"; \
    grep "^musl-test $arch " /tmp/apk.lock > /tmp/apk.rows || true; \
    test -s /tmp/apk.rows || { echo "ds-musl-test: vendor/apk.lock has no musl-test row for $arch" >&2; exit 1; }; \
    mkdir /tmp/apk; \
    while read -r set a file sha; do \
        wget -q -O "/tmp/apk/$file" "$BUILD_INPUTS/alpine-apk-$store/$a-$file"; \
        echo "$sha  /tmp/apk/$file" | sha256sum -c -s; \
    done < /tmp/apk.rows; \
    apk add --no-cache --no-network --repositories-file /dev/null /tmp/apk/*.apk; \
    rm -rf /tmp/apk /tmp/apk.rows /tmp/apk.lock
RUN apk add --no-network --no-cache --repositories-file /dev/null \
        cmocka-dev \
        py3-pybind11-dev \
        pkgconf \
        linux-headers \
        libffi-dev \
        openssl-dev \
        zlib-dev \
        bzip2-dev \
        xz-dev \
        sqlite-dev \
        readline-dev \
        ncurses-dev
RUN test -f /usr/include/cmocka.h || { echo "ds-musl-test: cmocka-dev installed no header" >&2; exit 1; }

# CPython, pinned by version AND digest like cosign and the sigstore root above.
# --enable-optimizations is NOT used: it doubles the build for a speed-up that
# does not matter to a conformance run, and PGO makes the image's contents
# depend on the profile workload, which is the opposite of what a pinned input
# is for.
ARG PYTHON_VERSION=3.14.0
ARG PYTHON_SHA256=88d2da4eed42fa9a5f42ff58a8bc8988881bd6c547e297e46682c2687638a851
RUN set -eu; \
    url="https://www.python.org/ftp/python/${PYTHON_VERSION}/Python-${PYTHON_VERSION}.tgz"; \
    curl -fsSL "$url" -o /tmp/python.tgz; \
    echo "$PYTHON_SHA256  /tmp/python.tgz" | sha256sum -c -; \
    mkdir -p /tmp/python-src; \
    tar -xzf /tmp/python.tgz -C /tmp/python-src --strip-components=1; \
    cd /tmp/python-src; \
    ./configure --prefix=/opt/python314 --without-ensurepip >/dev/null; \
    make -j"$(nproc)" >/dev/null; \
    make install >/dev/null; \
    rm -rf /tmp/python-src /tmp/python.tgz; \
    /opt/python314/bin/python3.14 -VV

# THE INTERPRETER IS NOT ON PATH AS `python3`, deliberately. build.ini's
# [docker] section gives ONE global interpreter path for the whole fleet
# (/usr/local/bin/python3), and ds-musl symlinks Alpine's 3.12 there so that
# build-unit's remote wrapper resolves. Overwriting that link would change what
# every musl BUILD step runs, which is not this image's business.
#
# The row test names this interpreter explicitly instead, via DS_TEST_PYTHON.
ENV DS_TEST_PYTHON=/opt/python314/bin/python3.14
RUN /opt/python314/bin/python3.14 -m ensurepip --default-pip >/dev/null 2>&1 || true; \
    /opt/python314/bin/python3.14 -m pip install --no-cache-dir -q pytest meson meson-python ninja protobuf==7.36.2; \
    /opt/python314/bin/python3.14 -m pytest --version
