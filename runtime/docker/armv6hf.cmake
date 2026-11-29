# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
#
# The armv6hf row's cmake toolchain file, installed by ds-armv6hf.Dockerfile at
# /opt/armv6hf/toolchain.cmake. scripts/vendor/vendor.py's cross recipe names
# it (DS_VENDOR_TOOLCHAIN_FILE) to build Abseil and RE2 for the row.
#
# The compilers are the image's wrappers, which carry the row's target, CPU,
# float ABI, ARM code, sysroot and linker; nothing here restates them. The
# sysroot is named so cmake's own searches stay inside it.
#
# CMAKE_FIND_ROOT_PATH is not set: vendor.py passes the installed dependency
# prefixes there, and a value set here would replace them. The sysroot is a
# find root through CMAKE_SYSROOT.
set(CMAKE_SYSTEM_NAME Linux)
set(CMAKE_SYSTEM_PROCESSOR arm)
set(CMAKE_SYSROOT /opt/sysroot/armv6hf)
set(CMAKE_C_COMPILER /usr/local/bin/armv6hf-cc)
set(CMAKE_CXX_COMPILER /usr/local/bin/armv6hf-c++)
set(CMAKE_AR /usr/bin/arm-linux-gnueabihf-ar CACHE FILEPATH "")
set(CMAKE_RANLIB /usr/bin/arm-linux-gnueabihf-ranlib CACHE FILEPATH "")
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)
