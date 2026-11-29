// SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
// SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
//
// A NEGATIVE FIXTURE, defective on purpose: a module a page could not run,
// since it reaches Node. lsp-browser.test.mjs feeds it to both of its fences
// on every run, and each must refuse it: the loader (no-node.mjs) refuses the
// import, and the scan of what a page loads finds the import and the global.

import { readFileSync } from "node:fs";

export const read = (/** @type {string} */ path) => Buffer.from(readFileSync(path));
