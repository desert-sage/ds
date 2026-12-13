# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
# GENERATED. DO NOT EDIT.
#
# DS from its source tree, with GNU make:
#
#     make            libds.a and dsc
#     make libds      runtime/src/libds/libds.a
#     make dsc        .build/mdsc/dsc_cli, the standard library beside it
#
# Each target runs the Makefile beside what it builds: runtime/src/libds/Makefile
# and mercury.mk. A variable given on the command line reaches both, so
# each one's settings (PROTOC, PROTOC_GEN_C, CFLAGS_EXTRA, HARDEN,
# HARDEN_CFI and the rest) are given here as there.

.PHONY: all libds dsc
all: libds dsc

libds:
	$(MAKE) -C runtime/src/libds

dsc:
	$(MAKE) -f mercury.mk all
