// SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
// SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
//
// A module loader that takes Node's own modules away from code a page runs:
// an import of a Node builtin (`node:fs`, or `fs` bare) made by a module under
// one of the fenced URLs fails, naming the importer and what it reached. The
// test that registers it (lsp-browser.test.mjs) runs in a process of its own,
// as `node --test` runs each file, and imports what it fences only after
// registering it, so nothing fenced is loaded around it.
//
//     register("./no-node.mjs", import.meta.url, { data: { fenced: [url, ...] } });

import { isBuiltin } from "node:module";

/** @type {string[]} the URLs under which a module may not reach Node */
let fenced = [];

/** @param {{ fenced: string[] }} data */
export async function initialize(data) {
    fenced = data.fenced;
}

/**
 * @param {string} specifier
 * @param {{ parentURL?: string }} context
 * @param {(specifier: string, context: object) => Promise<unknown>} next
 */
export async function resolve(specifier, context, next) {
    const parent = context.parentURL ?? "";
    if (fenced.some((f) => parent.startsWith(f)) && isBuiltin(specifier))
        throw new Error(`no-node: ${parent} reaches ${specifier}, which a page has not got`);
    return next(specifier, context);
}
