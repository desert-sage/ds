// SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
// SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
//
// `ds lsp`: a Language Server Protocol server over stdio, under Node. The
// language server is session.js, which imports nothing from Node; this is its
// Node front: the base protocol's framing over the client's bytes
// (framing.js), and the session's host, Node's: the ports a caller gives
// (ports.js's, as `ds lsp` gives them, or a test's own), with paths and
// `file:` URIs as Node's own `path` and `url` name them. browser.js is the
// other front, a page's.

import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

import { FrameError, bodies, frame } from "./framing.js";
import { lspSession } from "./session.js";

/** @typedef {import("./session.js").LspPorts} LspPorts */
/** @typedef {import("./session.js").Dumped} Dumped */
/** @import { LspHost } from "./session.js" */

const PARSE = -32700;

const VERSION = JSON.parse(readFileSync(new URL("../../package.json", import.meta.url), "utf8")).version;

/**
 * The session's host under Node: `ports`, with paths and `file:` URIs as Node
 * names them. A URI of any other scheme is an unsaved buffer, which no path
 * names.
 * @param {LspPorts} ports
 * @returns {LspHost}
 */
export function nodeHost(ports) {
    return {
        ...ports,
        uriPath: (uri) => (uri.startsWith("file:") ? fileURLToPath(uri) : null),
        pathUri: (path) => pathToFileURL(path).href,
        dirname: (path) => dirname(path),
        resolve: (base, path) => resolve(base, path),
    };
}

/**
 * Serve until the client sends `exit`, or the input ends.
 * @param {object} o
 * @param {AsyncIterable<Uint8Array>} o.input  the client's bytes
 * @param {(s: string) => void} o.write  to the client
 * @param {(s: string) => void} o.log  not to the client: stderr
 * @param {LspPorts} o.ports
 * @param {string[]} [o.libs]  library directories for every compile, after the document's own
 * @param {number} [o.settleMs]  how long a change waits, with no change after it, to be analysed
 * @returns {Promise<number>} the exit status: 0 after `shutdown`, 1 if the client exits without one
 */
export async function runLsp({ input, write, log, ports, libs = [], settleMs = 200 }) {
    const session = lspSession({ host: nodeHost(ports), send: (msg) => write(frame(msg)), log, libs, settleMs,
                                 version: VERSION });

    /** The client's messages, ended by bytes that cannot be read as one, which stderr hears of. */
    async function* read() {
        try {
            yield* bodies(input);
        } catch (err) {
            if (!(err instanceof FrameError)) throw err;
            log(`ds lsp: ${err.message}`);
        }
    }

    for await (const body of read()) {
        /** @type {unknown} */
        let msg;
        try {
            msg = JSON.parse(body);
        } catch {
            write(frame({ jsonrpc: "2.0", id: null, error: { code: PARSE, message: "not JSON" } }));
            continue;
        }
        const code = await session.receive(msg);
        if (code !== null) return code;
    }
    return session.end();
}
