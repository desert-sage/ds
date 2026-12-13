// SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
// SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
//
// The package's entry points, imported by the package's name as an integrator
// imports them: package.json's `exports` resolves `@ds-lang/tools` and
// `@ds-lang/tools/api` (dsdb/DSDB_WEB.md §3), and each name they give is the
// one its own module defines. Every other test imports lib/ by path, so a name
// an entry point dropped or misspelled, or an `exports` row that points
// nowhere, fails here and nowhere else.

import { test, describe } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import * as root from "@ds-lang/tools";
import * as api from "@ds-lang/tools/api";

import * as grammar from "../lib/core/grammar.js";
import * as render from "../lib/text/render.js";
import * as ops from "../lib/api/ops.js";
import * as open from "../lib/api/open.js";
import * as bytes from "../lib/api/bytes.js";
import * as rpc from "../lib/api/rpc.js";
import * as json from "../lib/api/json.js";
import * as worker from "../lib/api/worker.js";

const PKG = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8"));

describe("the package's entry points, by its name", () => {
    test("`exports` names the two entry points this file imports", () => {
        assert.equal(PKG.name, "@ds-lang/tools");
        assert.equal(PKG.exports["."], "./lib/index.js");
        assert.equal(PKG.exports["./api"], "./lib/api/index.js");
    });

    test("`@ds-lang/tools` gives the grammar and the text renderers, whole", () => {
        assert.deepEqual(Object.keys(root).sort(), ["grammar", "text"]);
        assert.deepEqual(Object.keys(root.grammar).sort(), Object.keys(grammar).sort());
        for (const k of Object.keys(grammar)) assert.equal(root.grammar[k], grammar[k], `grammar.${k}`);
        assert.deepEqual(Object.keys(root.text).sort(), Object.keys(render).sort());
        for (const k of Object.keys(render)) assert.equal(root.text[k], render[k], `text.${k}`);
    });

    test("`@ds-lang/tools/api` gives each name from the module that defines it", () => {
        /** @type {Array<[string, Record<string, unknown>]>} */
        const from = [
            ["Api", ops], ["OpError", ops], ["OPS", ops],
            ["openSession", open], ["sniff", open], ["emptyProgram", open], ["EMPTY_PROGRAM", open],
            ["bytesLoad", bytes], ["fromBase64", bytes],
            ["Rpc", rpc],
            ["project", json], ["replacer", json], ["resultSchema", json], ["outputSchema", json],
            ["startWorker", worker],
        ];
        assert.deepEqual(Object.keys(api).sort(), from.map(([name]) => name).sort());
        for (const [name, mod] of from) {
            assert.notEqual(mod[name], undefined, `${name} is not defined by its module`);
            assert.equal(/** @type {Record<string, unknown>} */ (api)[name], mod[name], name);
        }
    });
});
