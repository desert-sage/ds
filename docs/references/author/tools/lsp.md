<!-- SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors -->
<!-- SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later -->

# `ds lsp`

## Server

### Command

**`ds lsp [-L DIR]...`**

`ds lsp` is a language server on stdin and stdout, for an editor.

`-L DIR`, or `--search-path DIR`, adds a library directory to every compile, after the document's own and any the editor gives. Accumulates. `-h` prints the usage.

The exit status is `0` after `shutdown`, and `1` if `exit` or the end of input comes without one.

*(Source: tools/dsdb/lib/cli/main.js, tools/dsdb/lib/lsp/server.js)*

### Search path

Every file of a document's program resolves its imports against one search path, as `dsc` resolves them: the document's directory, then the editor's `libs`, then each `-L` directory, then the standard library bundled with the compiler.

A directory listed twice is one entry. A library name that two entries hold resolves to nothing, as `dsc` refuses it with `DS_VALIDATE_AMBIGUOUS_LIBRARY`.

*(Spec: [LIMP.3.1], [LIMP.3.1.3], [LIMP.3.3.1], Source: tools/dsdb/lib/lsp/references.js, tools/dsdb/lib/lsp/ports.js)*

### Transport

Messages are framed by a `Content-Length` header, with a body of at most 64 MiB and a header of at most 8 KiB. Bytes past either limit, or a header with no `Content-Length`, end the session.

Requests are answered one at a time, in order. Document sync is full.

*(Source: tools/dsdb/lib/lsp/framing.js, tools/dsdb/lib/lsp/server.js)*

### Errors

| Code | When |
|---|---|
| `-32700` | a message that is not JSON |
| `-32600` | a message that is neither request nor notification, or a request after `shutdown` |
| `-32601` | a request the server does not answer |
| `-32002` | a request before `initialize` |
| `-32803` | a `textDocument/rename` refused |
| `-32603` | a failure while answering |

*(Source: tools/dsdb/lib/lsp/server.js)*

## Lifecycle

### `initialize`

**`initialize`**

`initialize` gives the server's capabilities.

The position encoding is `utf-32` where `general.positionEncodings` offers it, else `utf-16`.

| `initializationOptions` | Value |
|---|---|
| `libs` | library directories for every compile; a relative one is the root's |
| `docs` | where the rendered documentation is, a URL or a path; a relative path is the root's |

*(Source: tools/dsdb/lib/lsp/server.js, tools/dsdb/lib/lsp/positions.js)*

### `shutdown`

**`shutdown`**

`shutdown` answers null, and every later request is refused with `-32600`.

*(Source: tools/dsdb/lib/lsp/server.js)*

### `exit`

**`exit`**

`exit` ends the server.

*(Source: tools/dsdb/lib/lsp/server.js)*

## Documents

### `textDocument/didOpen`

**`textDocument/didOpen`**

This holds the document and analyses it at once.

*(Source: tools/dsdb/lib/lsp/server.js)*

### `textDocument/didChange`

**`textDocument/didChange`**

This replaces the text, and analyses it once 200 ms pass with no later change.

Any request but completion and signature help first analyses what is waiting. Until a source parses again, the last tree that parsed answers.

*(Source: tools/dsdb/lib/lsp/server.js)*

### `textDocument/didSave`

**`textDocument/didSave`**

This analyses the document at once.

*(Source: tools/dsdb/lib/lsp/server.js)*

### `textDocument/didClose`

**`textDocument/didClose`**

This drops the document and clears its diagnostics.

*(Source: tools/dsdb/lib/lsp/server.js)*

### `workspace/didChangeWatchedFiles`

**`workspace/didChangeWatchedFiles`**

This analyses every open document, on the same wait as a change.

*(Source: tools/dsdb/lib/lsp/server.js)*

### `textDocument/publishDiagnostics`

**`textDocument/publishDiagnostics`**

The server sends the compiler's diagnostics after each analysis, each with severity error, its code, source `ds lsp`, and a hint in its message.

An empty span is widened to one character. The codes are the [diagnostic catalogue](diagnostics.md#diagnostic-catalogue).

*(Source: tools/dsdb/lib/lsp/server.js)*

## Requests

### `textDocument/hover`

**`textDocument/hover`**

This gives Markdown for the name at the position: a name the document or a library it imports declares, or a builtin where it is called.

A declared name's hover gives its declaration and docstring. On a `call`'s service name, it gives the service's kwargs, their modifiers and its response, with its docstring. A builtin's hover gives each overload's signature, its summary and the clauses that define it, linked under `docs` where given.

*(Source: tools/dsdb/lib/lsp/server.js, tools/dsdb/lib/lsp/analysis.js, tools/dsdb/lib/lsp/builtins.js)*

### `textDocument/definition`

**`textDocument/definition`**

This gives the declaration of the name at the position, in the file that declares it: the document, or a library the program imports.

*(Source: tools/dsdb/lib/lsp/server.js, tools/dsdb/lib/lsp/references.js)*

### `textDocument/references`

**`textDocument/references`**

This gives every site of the name at the position, in the program rooted at the document and every library it imports.

`context.includeDeclaration` false leaves the declaration out. An open library is read from the editor's text.

*(Source: tools/dsdb/lib/lsp/server.js)*

### `textDocument/rename`

**`textDocument/rename`**

This gives a workspace edit of every site of the name at the position.

It is refused for a name that is not a DS name, a reserved word, a position that names nothing the program declares, or a site outside the workspace folders.

*(Source: tools/dsdb/lib/lsp/server.js)*

### `textDocument/completion`

**`textDocument/completion`**

This gives completions at the position, from the last tree that parsed, the line's text, and the libraries the program imports.

What the program's imports add:

| Position | Completions from the imports |
|---|---|
| after a library's qualifier | its schemas and constants |
| after a binding | its schema's slots, an imported schema's included |
| a bare name | the schemas and constants a `from` import brings |
| after `emit` or `publish`, and in an expression | each library imported whole, as a qualifier |
| after `call` | each service the program declares, by what follows the typed part of its name |
| on a `call`'s line | the service's kwargs the line does not write yet |

The trigger characters are `.` and `:`.

*(Source: tools/dsdb/lib/lsp/server.js, tools/dsdb/lib/lsp/complete.js)*

### `textDocument/signatureHelp`

**`textDocument/signatureHelp`**

This gives the signature of the call at the position, from the last tree that parsed and the line's text.

The trigger characters are `(` and `,`.

*(Source: tools/dsdb/lib/lsp/server.js)*

### `textDocument/documentSymbol`

**`textDocument/documentSymbol`**

This gives the document's outline.

*(Source: tools/dsdb/lib/lsp/server.js)*

### `workspace/symbol`

**`workspace/symbol`**

This gives the matching symbols of every file an open document's program reaches.

A name matches when it holds the query's characters in order, in any case. An empty query matches every name.

*(Source: tools/dsdb/lib/lsp/server.js, tools/dsdb/lib/lsp/symbols.js)*

### `textDocument/semanticTokens/full`

**`textDocument/semanticTokens/full`**

This gives the document's tokens, one per line. A document that has not parsed still has its reserved words, literals and comments coloured.

| Legend | Values |
|---|---|
| `tokenTypes` | `namespace`, `type`, `struct`, `interface`, `function`, `variable`, `property`, `keyword`, `operator`, `string`, `number`, `comment` |
| `tokenModifiers` | `declaration`, `readonly`, `defaultLibrary`, `action`, `clause`, `constant` |

*(Source: tools/dsdb/lib/lsp/semantic.js, tools/dsdb/lib/lsp/server.js)*

## In a web page

### Browser module

**`@ds-lang/tools/lsp/browser`**

The language server for a web page, with no Node: the same session as `ds lsp`, answering the same messages, on the WebAssembly compiler and a file set the page supplies.

It exports `browserHost`, `startLspWorker`, `lspSession`, `PROGRAM` and `STDLIB`. It imports nothing from Node. The compiler it runs is `ds_dsc` from the bundled [`@ds-lang/ds`](inv:bindings:std:doc#index): the binding's browser entry, `@ds-lang/ds/browser`, and `build/ds_dsc/ds_dsc.mjs` with its `build/ds_dsc/dsc_cli.wasm`, which the page serves.

*(Source: tools/dsdb/lib/lsp/browser.js, tools/dsdb/package.json, scripts/dsdb/pack.mjs, Release: ds-tools-<version>.tgz)*

### `browserHost`

**`browserHost({ binding, compiler, compilerWasm, files })`**

`browserHost` makes the session's host from the compiler and a file set, and resolves to it.

| Option | Value |
|---|---|
| `binding` | `@ds-lang/ds/browser`, as the page imported it |
| `compiler` | `ds_dsc.mjs`'s module, its URL, or its factory |
| `compilerWasm` | optional: `dsc_cli.wasm`'s bytes or compiled module, compiled once; without it, the module fetches the `.wasm` for every compile |
| `files` | optional: a `Map` from absolute POSIX path to text, holding each library the program imports at its path |

The host keeps `files` itself, not a copy, as its `files` property. A page that changes the set sends `workspace/didChangeWatchedFiles`. A factory carries no standard library, and the compiler then refuses every compile.

*(Source: tools/dsdb/lib/lsp/browser.js, Spec: [RCLI.1.11])*

### `startLspWorker`

**`startLspWorker({ host, scope, libs, settleMs, version })`**

`startLspWorker` serves the session from inside a worker, and returns `session`, `exited` and `close`.

| Option | Value |
|---|---|
| `host` | `browserHost`'s, or the page's own |
| `scope` | optional: the worker's global |
| `libs` | optional: library directories for every compile, as `initializationOptions.libs` |
| `settleMs` | optional: how long a change waits, with no later change, to be analysed |
| `version` | optional: the server's version, sent in `serverInfo` only when given |

Each message is one of the protocol's, as JSON text over `postMessage` in both directions, with no `Content-Length` framing. A message that is not JSON is answered with `-32700`. After `exit` the worker answers nothing, and `exited` resolves to the exit status.

*(Source: tools/dsdb/lib/lsp/browser.js)*

### Paths in a page

A document opened with a `file:` URI names a path, and its directory is the first search-path entry. Paths are absolute and `/`-separated.

The standard library is the one `ds_dsc` carries, at `STDLIB`, `/ds_dsc/share/ds/stdlib`, the search path's last entry. A definition in it is a `file:///ds_dsc/share/ds/stdlib/` location.

*(Spec: [LIMP.3.1], [LIMP.3.3.1], Source: tools/dsdb/lib/lsp/browser.js)*
