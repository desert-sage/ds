# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
# ds-armv6hf — ds-test plus the cross toolchain of the armv6hf row:
# Raspberry Pi OS (32-bit) Trixie on the Pi Zero, an ARM1176JZF-S (ARMv6KZ,
# VFPv2, no NEON, no Thumb-2).
#
# The row is a device row: libds is cross-compiled here and the Zero only runs
# what is built. The compiler is ds-base's pinned validation clang, LLVM
# 22.1.8. The sysroot is Raspberry Pi OS's .debs,
# pinned in vendor/sysroot.lock and kept in the build-inputs store. Debian's
# own armhf is ARMv7 Thumb-2, and its start files, glibc and libstdc++ do not
# run on an ARM1176.
#
# On ds-test, the image the gates run in: a gate that builds libds for this
# row runs the same harness as every other gate, with this compiler.
#
# RE2, Abseil and protobuf-c are not in the image: scripts/vendor/vendor.py
# builds them for the row with this toolchain (the `armv6hf` lineage), from
# the source store under /ds-cache, as a build step does, never from a fetch.
ARG BASE=ds-test:latest
FROM ${BASE}

# ── the linker, and an ARM1176 to run on ────────────────────────────────────
#
# Debian's ARM cross binutils, the same 2.44 as ds-base's own, and qemu-user,
# both through ds-base's snapshot.debian.org pin. LLVM's linker is not in
# ds-base, which extracts only the clang driver from its tarball. GNU ld links
# against the sysroot's crt files and libgcc as the OS's own gcc would.
#
# qemu runs a binary as an ARM1176 (`-cpu arm1176`), which refuses an ARMv7
# instruction: a smoke run below is a statement about the CPU, not only the
# ABI.
RUN timeout 600 apt-get update \
    && timeout 600 apt-get install -y --no-install-recommends \
        binutils-arm-linux-gnueabihf=2.44-3 \
        qemu-user \
    && rm -rf /var/lib/apt/lists/* \
    && arm-linux-gnueabihf-ld --version | head -1 \
    && qemu-arm -cpu help | grep -qw arm1176

# ── the sysroot ─────────────────────────────────────────────────────────────
#
# The .debs vendor/sysroot.lock pins, from the build-inputs release it names,
# each held to its digest before a byte is unpacked (armv6hf_sysroot.py), then
# unpacked with dpkg-deb, which runs no maintainer script. Absolute symlinks
# are rewritten to stay inside the sysroot. BUILD_INPUTS is where that
# repository's releases are served, as for ds-musl's packages: the public
# address by default, or a mirror the builder names, fetched through the
# host's CA bundle, the secret `host-ca` (ds-musl.Dockerfile says why).
COPY vendor/sysroot.lock /ctx/vendor/sysroot.lock
COPY scripts/vendor/deb_snapshot.py /ctx/scripts/vendor/deb_snapshot.py
COPY runtime/docker/armv6hf_sysroot.py /ctx/runtime/docker/armv6hf_sysroot.py
ARG BUILD_INPUTS=https://github.com/desert-sage/build-inputs/releases/download
ENV DS_ARMV6HF_SYSROOT=/opt/sysroot/armv6hf
RUN --mount=type=secret,id=host-ca,target=/etc/ssl/certs/ca-certificates.crt \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    python3 /ctx/runtime/docker/armv6hf_sysroot.py /ctx "$DS_ARMV6HF_SYSROOT" "$BUILD_INPUTS" \
    && rm -rf /ctx

# ── the compilers ───────────────────────────────────────────────────────────
#
# `armv6hf-cc` and `armv6hf-c++` are the pinned clang with the row's target:
# the ARM1176's own CPU name, VFPv2, the hard-float ABI, ARM (not Thumb) code,
# the sysroot, and GNU ld. The OS's own gcc defaults to the same
# (-march=armv6+fp -mfpu=vfp -mfloat-abi=hard -marm). The flags are this
# file's; a build names the wrapper, so nothing else restates them.
#
# GNU ld is named only where the call links: on a call that stops before the
# link (-c, -E, -S, -fsyntax-only) clang calls -fuse-ld unused, and meson
# compiles its checks with -Werror=unused-command-line-argument, so every
# compile-only check (sizeof, compute_int, has_header_symbol) failed quietly.
ENV DS_ARMV6HF_FLAGS="--target=arm-linux-gnueabihf -mcpu=arm1176jzf-s -mfpu=vfp -mfloat-abi=hard -marm --sysroot=/opt/sysroot/armv6hf"
RUN set -eu; \
    for tool in cc c++; do \
        drv=clang; [ "$tool" = c++ ] && drv=clang++; \
        printf '#!/bin/sh\nld=-fuse-ld=bfd\nfor a in "$@"; do case "$a" in -c|-E|-S|-fsyntax-only) ld=;; esac; done\nexec /opt/llvm/bin/%s %s $ld "$@"\n' "$drv" "$DS_ARMV6HF_FLAGS" \
            > "/usr/local/bin/armv6hf-$tool"; \
        chmod 755 "/usr/local/bin/armv6hf-$tool"; \
    done; \
    ln -sf /usr/bin/arm-linux-gnueabihf-ar /usr/local/bin/armv6hf-ar

# The cmake toolchain file scripts/vendor/vendor.py's cross recipe names to
# build the vendored set for the row (runtime/docker/armv6hf.cmake), and the
# meson cross file the row's pyds wheel builds with (armv6hf-meson.ini),
# against the sysroot Python armv6hf_sysroot.py describes in its
# build-details.json.
COPY runtime/docker/armv6hf.cmake /opt/armv6hf/toolchain.cmake
COPY runtime/docker/armv6hf-meson.ini /opt/armv6hf/meson-cross.ini

# ── the image shows its toolchain holds ─────────────────────────────────────
#
# A C and a C++ program are built, read and run as an ARM1176:
#   * readelf says ARMv6, VFPv2, and no Thumb-2. A linked program's
#     Tag_CPU_arch is v6, not the v6KZ its own objects carry: the sysroot's
#     start files are the OS's, built for plain ARMv6, and the link merges
#     the two. v6T2 (Thumb-2) and anything v7 or later is refused;
#   * qemu -cpu arm1176 runs each, against the sysroot's own loader and libs;
#   * each compiles alone (-c) under -Werror=unused-command-line-argument,
#     as meson's checks compile.
# THE NEGATIVE FIXTURE: the same C program built for ARMv7 Thumb-2 must fail
# under -cpu arm1176. Were the CPU model to accept ARMv7 code, the runs above
# would show nothing about the start files and libraries being ARMv6.
RUN set -eu; \
    d=$(mktemp -d -p /root); cd "$d"; \
    printf '#include <stdio.h>\nint main(void){double x=1.5;printf("c %%g\\n",x*x);return 0;}\n' > c.c; \
    printf '#include <iostream>\n#include <vector>\nint main(){std::vector<double> v{1.5,2.0};std::cout<<"c++ "<<v[0]*v[1]<<"\\n";}\n' > cxx.cc; \
    armv6hf-cc -O2 -o c c.c; \
    armv6hf-c++ -O2 -o cxx cxx.cc; \
    armv6hf-cc -Werror=unused-command-line-argument -c -o c.o c.c; \
    armv6hf-c++ -Werror=unused-command-line-argument -c -o cxx.o cxx.cc; \
    for b in c cxx; do \
        arm-linux-gnueabihf-readelf -A "$b" > "$b.attr"; \
        grep -Eq 'Tag_CPU_arch: v6(K|Z|KZ)?$' "$b.attr" || { cat "$b.attr"; echo "ds-armv6hf: $b is not ARMv6" >&2; exit 1; }; \
        grep -q 'Tag_FP_arch: VFPv2' "$b.attr" || { cat "$b.attr"; echo "ds-armv6hf: $b is not VFPv2" >&2; exit 1; }; \
        ! grep -q 'Thumb-2' "$b.attr" || { cat "$b.attr"; echo "ds-armv6hf: $b uses Thumb-2" >&2; exit 1; }; \
    done; \
    qemu-arm -cpu arm1176 -L "$DS_ARMV6HF_SYSROOT" ./c | grep -qx 'c 2.25'; \
    qemu-arm -cpu arm1176 -L "$DS_ARMV6HF_SYSROOT" ./cxx | grep -qx 'c++ 3'; \
    /opt/llvm/bin/clang --target=arm-linux-gnueabihf -march=armv7-a -mthumb \
        -mfpu=vfpv3-d16 -mfloat-abi=hard --sysroot="$DS_ARMV6HF_SYSROOT" -fuse-ld=bfd \
        -O2 -o v7 c.c; \
    if qemu-arm -cpu arm1176 -L "$DS_ARMV6HF_SYSROOT" ./v7 >/dev/null 2>&1; then \
        echo "ds-armv6hf: an ARMv7 Thumb-2 binary ran as an ARM1176; the smoke runs prove nothing" >&2; exit 1; \
    fi; \
    cd /; rm -rf "$d"; \
    echo "ds-armv6hf: C and C++ built, ARMv6/VFPv2, ran as an ARM1176; ARMv7 refused"
