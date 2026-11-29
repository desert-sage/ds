# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
# ds-test — the workhorse gate image: ds-deps plus the C-test toolchain. The
# formal lanes are in ds-check; nothing here needs them.
#
# From ds-deps, not ds-base, for the shared RE2 and Abseil that ds-deps builds
# at the deps.lock pins: the gates build libds against RE2 on the default
# paths. RE2 decides the DS regex language ([LREG.7.1]), so there is one store,
# one pin, one RE2.
ARG BASE=ds-deps:latest
FROM ${BASE}

ENV DEBIAN_FRONTEND=noninteractive

#   libcmocka-dev    the libds unit tests link cmocka
#   libmsgpack-dev   libds msgpack paths
#   valgrind         the memcheck / memcheck-leak lanes (gcov ships with gcc), in
#                    a layer of its own below: riscv64's is built from source
#   openssh-client   this image is also the build-unit coordinator, whose ssh
#                    and scp reach the fleet
#   libprotobuf-c-dev, protobuf-c-compiler
#                    the gates build libds non-vendored, against the system
#                    protobuf-c and with `protoc` running `protoc-gen-c`, both
#                    from PATH. All from apt, so
#                    generator and runtime match: `.pb-c.c` carries version
#                    guards against the `libprotobuf-c.h` it compiles with. The
#                    vendored prefix is used only by a build that declares
#                    itself vendored.
#   clang, clang-tools, llvm, libclang-rt-dev
#                    msan and fuzz-dsc build with `-D cc=clang`, and scan-build
#                    runs `scan-build --use-cc=clang`. llvm supplies
#                    llvm-symbolizer, for source lines in MSan reports.
#                    libclang-rt-dev is the sanitizer runtime, a separate package
#                    on Debian; without it the msan test link fails. Unversioned,
#                    so they follow the `clang` metapackage.
#   clang-tidy       the C++ binding's lint, the same LLVM as its clang++
#   lua5.4, liblua5.4-dev, lua-busted, lua-check
#                    the Lua binding's lane: Lua 5.4 and its headers, busted for
#                    the specs and luacheck to lint them. luacheck runs under
#                    lua5.1, which it pulls in, and checks the source as 5.4.
#
# The pip set is inherited from ds-base and not repeated.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libcmocka-dev \
        libmsgpack-dev \
        clang \
        clang-tools \
        clang-tidy \
        libclang-rt-dev \
        llvm \
        openssh-client \
        libprotobuf-c-dev \
        protobuf-c-compiler \
        lua5.4 \
        liblua5.4-dev \
        lua-busted \
        lua-check \
    && rm -rf /var/lib/apt/lists/* \
    && ssh -V \
    && clang --version \
    && clang-tidy --version \
    && scan-build --help >/dev/null \
    && lua5.4 -v \
    && pkg-config --modversion lua5.4 \
    && luacheck --version

# Valgrind, for the memcheck and memcheck-leak lanes, on every architecture.
# Debian packages it for each one this image builds on but riscv64. There it is
# built from the upstream release vendor/valgrind.lock pins, taken from the
# build-inputs store and held to its digest before a byte is unpacked, with
# libc6-dbg: riscv64's ld.so is stripped, and memcheck must redirect its strcmp
# (Debian's valgrind package brings libc6-dbg itself on the other arches).
# BUILD_INPUTS is where that store's releases are served: the public address by
# default, or a mirror the builder names, fetched through the host's CA
# bundle, passed as the secret `host-ca` (ds-musl.Dockerfile says why). An architecture with no valgrind fails the
# build here.
COPY vendor/valgrind.lock /ctx/vendor/valgrind.lock
ARG BUILD_INPUTS=https://github.com/desert-sage/build-inputs/releases/download
RUN --mount=type=secret,id=host-ca,target=/etc/ssl/certs/ca-certificates.crt set -eu; \
    if [ "$(uname -m)" != riscv64 ]; then \
        apt-get update && apt-get install -y --no-install-recommends valgrind; \
        rm -rf /var/lib/apt/lists/*; \
    else \
        apt-get update && apt-get install -y --no-install-recommends libc6-dbg; \
        rm -rf /var/lib/apt/lists/*; \
        lock=/ctx/vendor/valgrind.lock; \
        release="$(awk -F ' *= *' '$1 == "release" {print $2}' "$lock")"; \
        set -- $(awk '/^files/ {f = 1; next} f && NF == 2 {print $1, $2}' "$lock"); \
        [ "$#" -eq 2 ] || { echo "ds-test: $lock names $# words in files, not one file and its digest" >&2; exit 1; }; \
        mkdir -p /usr/src/valgrind && cd /usr/src/valgrind; \
        SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
        python3 -c 'import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])' \
            "$BUILD_INPUTS/$release/$1" "$1"; \
        echo "$2  $1" | sha256sum -c -; \
        python3 -c 'import sys, tarfile; tarfile.open(sys.argv[1]).extractall(filter="data")' "$1"; \
        cd "${1%.tar.bz2}"; \
        ./configure --prefix=/usr/local > /var/tmp/valgrind-configure.log 2>&1 \
            || { tail -n 60 /var/tmp/valgrind-configure.log >&2; exit 1; }; \
        make -j"$(nproc)" > /var/tmp/valgrind-make.log 2>&1 \
            || { grep -n -B2 -A8 -E 'Error [0-9]|error:' /var/tmp/valgrind-make.log | tail -n 120 >&2; exit 1; }; \
        make install > /var/tmp/valgrind-install.log 2>&1 \
            || { tail -n 60 /var/tmp/valgrind-install.log >&2; exit 1; }; \
        cd / && rm -rf /usr/src/valgrind /var/tmp/valgrind-*.log; \
    fi; \
    valgrind --version

# Programs are probed by running them; libcmocka-dev and libmsgpack-dev install
# headers and archives with no program to run, and apt refusing a missing
# package is their check.

# The tools `libds.build` names as bare-name defaults (cc=`gcc`, cxx=`g++`,
# ld=`ld`, protoc=`protoc`, and `ar`) resolve through PATH at build time, and
# so does `protoc-gen-c`, which protoc finds there when `protoc_gen_c` is
# unset, so they are asserted here. Headers and libraries are not names; the
# gates that build libds.a are the check for those.
RUN set -eu; \
    for t in gcc g++ ld ar protoc protoc-gen-c; do \
        command -v "$t" >/dev/null \
            || { echo "ds-test: '$t' is not on PATH. libds.build resolves it by bare name, so every gate that builds libds.a dies looking for it." >&2; exit 1; }; \
    done; \
    echo "ds-test: libds.build's six bare-name tools all resolve"

# The tools a gate names rather than the build graph: `clang` reaches the graph
# as `-D cc=clang` from gate.py, and the binding lanes name the rest. Keep this
# list in step with gate.py and the binding drivers, not with libds.build.
RUN set -eu; \
    for t in clang scan-build clang-tidy; do \
        command -v "$t" >/dev/null \
            || { echo "ds-test: '$t' is not on PATH. gate.py's msan, fuzz-dsc and scan-build lanes name it directly, and each dies differently for it — the two -D cc=clang lanes at graph resolution ('no source or step produces clang'), scan-build with FileNotFoundError; cpp_plusds's tidy step names clang-tidy." >&2; exit 1; }; \
    done; \
    echo "ds-test: the gate-named clang tools resolve"; \
    for t in lua5.4 busted luacheck; do \
        command -v "$t" >/dev/null \
            || { echo "ds-test: '$t' is not on PATH. lua_plusds_build.py names it, and the lua_plusds lane stops at its toolchain step without it." >&2; exit 1; }; \
    done; \
    echo "ds-test: the Lua binding's tools resolve"

# No google-re2 and no RE2 build here: both come from ds-deps.

# duckdb — gate selection, which joins tables to decide which gates a change
# runs. Pinned to the version ds-spec carries.
RUN pip install --no-cache-dir duckdb==1.5.5 \
    && python3 -c "import duckdb; print('ds-test: duckdb', duckdb.__version__)"

# ruff and mypy — pyds's gate runs Python's own linter and type checker over the
# binding (bindings/README.md's rule that each binding's gate runs its host
# language's own tools): `ruff check`, `ruff format --check`, `mypy --strict`
# and `mypy.stubtest` for the extension's stub. Baked in and pinned, never
# fetched per run: a linter that moves under a gate turns it red for a change
# nobody made.
#
# types-protobuf is typeshed's stubs for the `protobuf` runtime, which pyds's
# generated `pyds.proto` stubs (protoc --pyi_out) import; without them mypy
# reads every message as Any. Pinned for the same reason, at the latest
# release whose major and minor are not past the image's protobuf (7.36 when
# pinned): a stub newer than its library describes an API the image lacks.
RUN pip install --no-cache-dir ruff==0.17.1 mypy==2.4.0 types-protobuf==7.35.1.20260906 \
    && ruff --version && python3 -m mypy --version

# coverage.py — the `coverage` gate's line figures for the Python surfaces
# [ITST.10.9] names: pyds's Python layer, ds_ast and the conformance harness.
# Pinned for the reason ruff is: a measuring tool that moves under a two-sided
# floor moves the figure for a change nobody made.
RUN pip install --no-cache-dir coverage==7.17.0 \
    && python3 -m coverage --version

# jupyter-book — the `docs-render` gate renders release.build's docs section in
# this image, after each merge that touches what the render reads (a background
# gate). ds-build renders the same books for the release, so the requirement
# is ds-build's, word for word; 2.x is an incompatible rewrite.
RUN pip install --no-cache-dir "jupyter-book>=1.0,<2" \
    && jupyter-book --version

# Copies nothing: recipes, harnesses and sources arrive on the /ds mount, so this
# builds from a piped Dockerfile with an empty context.

# Scratch is not /tmp, inside the container either. TMPDIR is set so tools that
# choose their own scratch (pip among them) use /ds-tmp. It is set here because
# every gate runs in this image. 1777 because some steps run
# as a user other than the one that created it.
RUN mkdir -p /ds-tmp && chmod 1777 /ds-tmp
ENV TMPDIR=/ds-tmp
