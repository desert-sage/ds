# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
# ds-musl-wheel — ds-musl-test plus what builds a musllinux `ds-lang` wheel:
# CPython 3.12 with its headers, and the pinned wheel toolchain.
#
# ## Why on ds-musl-test
#
# CPython's configure needs the headers ds-musl-test installs (libffi, openssl,
# zlib, bzip2, xz, sqlite, readline, ncurses), from the `musl-test` rows of
# vendor/apk.lock. Built on that image, this one installs no Alpine package of
# its own, so it adds no build input.
#
# ## Why a sibling rather than more in ds-musl-test
#
# ds-musl-test runs the behaviour suite and builds nothing that ships. This
# image builds a shipped wheel, so it has a cap token of its own, `muslwheel`
# (build.ini [caps]), which only the musl wheel steps require: placement can put
# neither a test in it nor a wheel in the test image.
#
# ## The interpreter
#
# 3.12, the wheel's floor (pyproject's `requires-python`, meson.build's
# `limited_api`): the extension builds against 3.12's headers, as the glibc
# wheels do in ds-python. The same source tarball, digest and sigstore identity
# as ds-python, the two copies equal. ds-musl carries cosign and the trust
# root.
#
# It is `python3` here: /opt/python312/bin leads PATH, so the wheel step's
# scripts run on it and `PY` needs no naming, and /usr/local/bin/python3,
# build.ini's one interpreter path, links to it. PATH and not the link alone:
# a venv made through /usr/local/bin/python3 records that directory as its
# home and finds no site-packages of 3.12's there, so the wheel's build venv
# would see no meson. Alpine's own 3.12 stays at /usr/bin/python3, and
# ds-musl-test's 3.14 at /opt/python314.
#
# No /tmp: scratch is /opt/python312/build, removed in the same RUN.
ARG BASE=ds-musl-test:latest
FROM ${BASE}

ENV PATH=/opt/python312/bin:$PATH

ARG CPYTHON_VERSION=3.12.15
ARG CPYTHON_SHA256=c2c4321961fab0fb999d66e0cecf521c2ab3994c7992873ea99e306c1094fd5a
RUN set -eu; \
    mkdir -p /opt/python312/build; \
    cd /opt/python312/build; \
    url="https://www.python.org/ftp/python/${CPYTHON_VERSION}/Python-${CPYTHON_VERSION}.tar.xz"; \
    curl -fsSL "$url" -o cpython.tar.xz; \
    echo "${CPYTHON_SHA256}  cpython.tar.xz" | sha256sum -c -; \
    curl -fsSL "$url.sigstore" -o cpython.tar.xz.sigstore; \
    cosign verify-blob --bundle cpython.tar.xz.sigstore \
        --trusted-root "$DS_SIGSTORE_ROOT" \
        --certificate-identity thomas@python.org \
        --certificate-oidc-issuer https://accounts.google.com \
        cpython.tar.xz; \
    mkdir src; \
    tar -xJf cpython.tar.xz -C src --strip-components=1; \
    cd src; \
    ./configure --prefix=/opt/python312 --with-ensurepip=install >/dev/null; \
    make -j"$(nproc)" >/dev/null; \
    make install >/dev/null; \
    cd /; \
    rm -rf /opt/python312/build; \
    ln -sf /opt/python312/bin/python3.12 /usr/local/bin/python3; \
    got="$(python3 --version 2>&1)"; \
    case "$got" in \
        *3.12*) echo "ds-musl-wheel: python3 -> $got" ;; \
        *) echo "ds-musl-wheel: python3 is not 3.12's: $got" >&2; exit 1 ;; \
    esac; \
    python3 -c 'import ssl, ctypes, bz2, lzma, sqlite3, zlib; print("ds-musl-wheel: CPython", __import__("sys").version.split()[0], "with its stdlib modules")'

# ── the wheel toolchain, pinned ─────────────────────────────────────────────
#
# ds-python's meson, meson-python and ninja, with their closure, and ds-build's
# auditwheel and pyelftools, which measure the wheel's musllinux tag
# (buildlib._wheel_platform). The same versions as those images;
# test_musl_wheel_image.py holds them equal. `--no-deps` makes the list the
# whole closure, and `pip check` refuses one that is not; `--only-binary` makes
# a package with no musllinux wheel a refusal here, not a source build.
RUN set -eu; \
    python3 -m pip install --no-cache-dir --no-deps --only-binary=:all: \
        meson==1.12.1 ninja==1.13.2 meson-python==0.22.1 \
        pyproject-metadata==0.12.1 packaging==26.3 \
        auditwheel==6.8.2 pyelftools==0.33; \
    python3 -m pip check; \
    test "$(command -v python3)" = /opt/python312/bin/python3; \
    python3 -m venv --system-site-packages /opt/python312/probe-venv; \
    /opt/python312/probe-venv/bin/python -m pip show --quiet meson meson-python; \
    rm -rf /opt/python312/probe-venv; \
    meson --version; ninja --version; python3 -m auditwheel --version
