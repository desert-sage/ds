// SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
// SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
//
// Writing a file so that a write that fails leaves the path as it was: the
// bytes go to a new file in the same directory, which is renamed over the path
// once it is whole and removed when anything fails. It never leaves a file at
// the path truncated or partly written.

import { randomBytes } from "node:crypto";
import * as fs from "node:fs";
import { basename, dirname, join } from "node:path";

/**
 * The file operations replaceFile uses.
 * @typedef {Pick<typeof fs, "accessSync" | "closeSync" | "fchmodSync" | "fsyncSync" | "lstatSync" | "openSync"
 *     | "realpathSync" | "renameSync" | "statSync" | "unlinkSync" | "writeFileSync">} FileOps
 */

/**
 * Writes `bytes` to `path`, replacing any file there. A symbolic link at
 * `path` is written through to the file it names, and a file replaced keeps
 * its mode. An existing file the process may not write is refused, and so is a
 * path whose directory it may not write. Throws what the failing file
 * operation threw, and `path` is then as it was.
 * @param {string} path
 * @param {Uint8Array} bytes
 * @param {object} [o]
 * @param {FileOps} [o.io]  the file operations: Node's, unless a test gives others
 * @returns {void}
 */
export function replaceFile(path, bytes, { io = fs } = {}) {
    let target = path;
    /** @type {number | null} */
    let mode = null;
    const st = present(() => io.lstatSync(path));
    if (st !== null) {
        if (st.isSymbolicLink()) target = present(() => io.realpathSync(path)) ?? path;
        const was = present(() => io.statSync(target));
        if (was !== null && was.isFile()) {
            io.accessSync(target, fs.constants.W_OK);
            mode = was.mode & 0o7777;
        }
    }
    const tmp = join(dirname(target), `.${basename(target)}.${randomBytes(6).toString("hex")}.tmp`);
    const fd = io.openSync(tmp, "wx", 0o666);
    try {
        try {
            if (mode !== null) io.fchmodSync(fd, mode);
            io.writeFileSync(fd, bytes);
            io.fsyncSync(fd);
        } finally {
            io.closeSync(fd);
        }
        io.renameSync(tmp, target);
    } catch (err) {
        try {
            io.unlinkSync(tmp);
        } catch {
            // The failure thrown is the one that refused the write; `path` is
            // as it was whether or not the temporary file could be removed.
        }
        throw err;
    }
}

/**
 * What `f` returns, or null when the file it looks at does not exist.
 * @template T
 * @param {() => T} f
 * @returns {T | null}
 */
function present(f) {
    try {
        return f();
    } catch (err) {
        if (err instanceof Error && "code" in err && err.code === "ENOENT") return null;
        throw err;
    }
}
