#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""promise_ledger: hold the Mercury runtime and compiler to the promise ledger.

    python3 scripts/mercury/promise_ledger.py
    python3 scripts/mercury/promise_ledger.py --markdown docs/PROMISE_LEDGER.md

Run from the repository root. The first judges: it reads the Mercury sources
`SCOPE` names and `LEDGER_MD`, builds nothing and writes nothing. The second
writes `markdown_ledger()`'s text, the ledger as Markdown, to the path named,
and judges nothing.

A promise is a claim the Mercury compiler cannot verify, and `PROMISES` is
the constructs that count as one. `LEDGER` is the ledger: the sources that may
hold a promise, and in each the foreign procedures, the number of
`foreign_decl`s and `foreign_code`s, and the clauses holding a
`promise_equivalent_solutions`. `LEDGER_MD` is generated from `LEDGER` and
`PROMISES` alone, and carries nothing else.

## What it reports

- a promise `LEDGER` does not hold, by file and line: one in a source with no
  entry, a foreign procedure its source's entry does not name, or one more of
  a kind than the entry counts;
- a `foreign_proc` without one of `ATTRIBUTES`;
- a `foreign_proc` that states neither or both of `THREAD_SAFETY`, or, where
  its source's entry names it, the one the entry does not name it;
- a procedure an entry names `not_thread_safe` that is not one of that
  entry's foreign procedures;
- an entry of `LEDGER` the tree no longer holds: its source, a foreign
  procedure, a `foreign_decl`, a `foreign_code` or a clause's
  `promise_equivalent_solutions`;
- `LEDGER_MD`, missing or not `markdown_ledger()`'s text;
- a Mercury source under a tree of `SCOPE` that `SCOPE` does not read;
- a source in which a comment or a quote opens and never closes, since nothing
  after it reads as code.

Any of them exits 1.

## How a source is read

As Mercury code. Comments (`%` to the end of its line, `/* ... */`), string
literals, quoted names and character codes are blanked first, line breaks
kept. So a word in a comment or between quotes is no promise, and a `%`
between quotes hides nothing after it. The blanked text is cut at each end
token, a `.` before white space, into declarations and clauses, and each is
judged whole.

## The fixtures

`FIXTURES`, `GONE_FIXTURES`, `STRAY_FIXTURES`, `UNREAD_FIXTURES` and
`UNCLOSED_FIXTURES` are sources, trees and ledgers with what the check must
say of each: its reports, line by line, or nothing. Every run judges them
before it reads the tree, and fails if one is judged otherwise or if a kind in
`PROMISES` has no fixture that reports it. A pattern that matches nothing
cannot pass.
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

ROOT = Path.cwd()

# The ledger's reach: each tree, with the suffixes of the sources read under
# it at any depth. The runtime's tree holds one template a source is generated
# from.
SCOPE: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("runtime/mercury", (".m", ".m.in")),
    ("compiler/mercury", (".m",)),
)
MERCURY_SUFFIXES = (".m", ".m.in")

# What every foreign procedure states.
ATTRIBUTES = ("promise_pure", "will_not_call_mercury")

# Of these, every foreign procedure states exactly one: the one its entry
# names it, `not_thread_safe` where the entry lists it and `thread_safe`
# otherwise.
THREAD_SAFETY = ("thread_safe", "not_thread_safe")


@dataclass(frozen=True)
class Promise:
    """One construct that counts: the kind it is reported as, and how it
    reads in a blanked declaration or clause."""
    kind: str
    pattern: re.Pattern[str]


def _word(word: str) -> Promise:
    return Promise(word, re.compile(rf"\b{word}\b"))


def _declaration(word: str) -> Promise:
    """A declaration that opens with `word`, and not the word elsewhere."""
    return Promise(f"{word} declaration", re.compile(rf"\A:-\s*{word}\b"))


def _pragma(word: str) -> Promise:
    return Promise(f"pragma {word}",
                   re.compile(rf"\A:-\s*pragma\s+{word}\b"))


def _user_defined(word: str) -> Promise:
    """A type declaration whose `where` clause defines `word`, equality or
    comparison."""
    return Promise(f"user-defined {word}",
                   re.compile(rf"\A:-\s*(?:solver\s+)?type\b.*\bwhere\b.*"
                              rf"\b{word}\s+is\b", re.S))


# What counts as a promise. `mutable` is the declaration and not the word,
# which is DS vocabulary in the compiler and its tests; so is `promise` and
# each promise declaration.
PROMISES: tuple[Promise, ...] = (
    _word("promise_pure"),
    _word("promise_semipure"),
    _word("promise_equivalent_solutions"),
    _word("promise_equivalent_solution_sets"),
    _word("promise_only_solution"),
    _word("promise_only_solution_io"),
    _word("promise_equivalent_clauses"),
    _declaration("promise"),
    _declaration("promise_exclusive"),
    _declaration("promise_exhaustive"),
    _declaration("promise_exclusive_exhaustive"),
    _pragma("terminates"),
    _user_defined("equality"),
    _user_defined("comparison"),
    _pragma("foreign_type"),
    _pragma("foreign_enum"),
    _pragma("foreign_import_module"),
    _word("impure"),
    _word("semipure"),
    _word("cc_multi"),
    _word("cc_nondet"),
    _word("foreign_proc"),
    _word("foreign_decl"),
    _word("foreign_code"),
    _word("foreign_export"),
    _word("foreign_export_enum"),
    Promise("mutable declaration", re.compile(r"\A:-\s*mutable\s*\(")),
    Promise("trace goal", re.compile(r"\btrace\s*\[")),
    Promise("unsafe_ procedure", re.compile(r"\bunsafe_\w+")),
    Promise("unsafe module", re.compile(r"\bunsafe\b")),
)


@dataclass(frozen=True)
class Entry:
    """What one source may hold: its foreign procedures, each once, by name;
    how many `foreign_decl`s and `foreign_code`s; the clauses that hold one
    `promise_equivalent_solutions` each; and the foreign procedures, of its
    own, that state `not_thread_safe`."""
    foreign_procs: tuple[str, ...] = ()
    foreign_decls: int = 0
    foreign_codes: int = 0
    solutions_in: tuple[str, ...] = ()
    not_thread_safe: tuple[str, ...] = ()


# The ledger. A promise is added here, in the change that adds it.
LEDGER: dict[str, Entry] = {
    "runtime/mercury/src/ds.re2.m": Entry(
        foreign_procs=("foreign_compile", "foreign_matches",
                       "foreign_capture"),
        foreign_decls=1),
    "runtime/mercury/src/ds.chrono.m": Entry(
        foreign_procs=("both_clocks_ns",),
        foreign_decls=1),
    "runtime/mercury/src/ds.float_text.m": Entry(
        foreign_procs=("foreign_canonical", "foreign_fixed", "foreign_parse"),
        foreign_decls=1),
    "runtime/mercury/src/ds.core_math.m": Entry(
        foreign_procs=("exp", "ln", "log2", "log10",
                       "sin", "cos", "tan", "asin", "acos", "atan", "atan2",
                       "sinh", "cosh", "tanh",
                       "pow", "fma"),
        foreign_decls=1),
    "runtime/mercury/src/ds.platform.m": Entry(
        foreign_procs=("os_family", "cpu_arch", "libc", "compiler"),
        foreign_decls=1),
    "compiler/mercury/src/dsc.cli.m": Entry(
        foreign_procs=("rcli_3_1_install_exit_hooks", "rcli_3_1_finished",
                       "rcli_3_1_writing", "rcli_3_1_written",
                       "rcli_3_1_abandon_output"),
        foreign_decls=1,
        foreign_codes=1,
        solutions_in=("rcli_3_1_run",),
        # Two file-scope statics, the path and the done flag, no lock guards.
        not_thread_safe=("rcli_3_1_install_exit_hooks", "rcli_3_1_finished",
                         "rcli_3_1_writing", "rcli_3_1_written",
                         "rcli_3_1_abandon_output")),
}

# Why a promise or an entry is reported.
UNLISTED = "not in the ledger"
EXTRA = "one more than the ledger holds"
GONE = "in the ledger and not in the tree"
NEITHER = "states neither thread_safe nor not_thread_safe"
BOTH = "states both thread_safe and not_thread_safe"
STRAY = "named not_thread_safe and not a foreign procedure of its entry"
UNREAD = "a Mercury source this check does not read"
OPEN = "a comment or a quote opens here and never closes: the rest is not read"


@dataclass(frozen=True)
class Use:
    """One promise in a source: the line it is on, its kind, the name it goes
    by (a foreign procedure's, the clause a `promise_equivalent_solutions` is
    in, an `unsafe_` procedure's) and a foreign procedure's attributes."""
    line: int
    kind: str
    name: str = ""
    attributes: frozenset[str] = frozenset()

    @property
    def what(self) -> str:
        if self.kind == "promise_equivalent_solutions":
            return f"{self.kind} in {self.name or 'no clause'}"
        return f"{self.kind} {self.name}".strip()


@dataclass(frozen=True)
class Problem:
    """One report. Line 0 is the source as a whole."""
    path: str
    line: int
    kind: str
    what: str
    why: str

    def __str__(self) -> str:
        where = f"{self.path}:{self.line}" if self.line else self.path
        return f"{where}: {self.what}: {self.why}"


# ── reading a source ────────────────────────────────────────────────────────

# A backslash between quotes escapes what follows it: a hexadecimal or an
# octal character code up to the backslash that closes it (`\x202A\`), or one
# character.
_ESCAPE = r"\\(?:x[0-9A-Fa-f]+\\|[0-7]+\\|.)?"

# What is not code, leftmost first: a comment to the end of its line, a block
# comment, a string literal, a character code (`0'c`) and a quoted name. A
# doubled quote between quotes is the quote itself. One left open runs to the
# end of the text, and the group named for it says so.
_NOT_CODE = re.compile(
    rf"""  %[^\n]*
        | /\*.*?(?:\*/|(?P<open_comment>\Z))
        | "(?:{_ESCAPE}|""|[^"\\])*(?:"|(?P<open_string>\Z))
        | (?<![A-Za-z0-9_])0'(?:\\.|''|.)
        | '(?:{_ESCAPE}|''|[^'\\])*(?:'|(?P<open_name>\Z))
    """, re.S | re.X)
_NOT_NEWLINE = re.compile(r"[^\n]")


def blank(text: str) -> str:
    """`text` with everything that is not code replaced by spaces, each line
    break kept: an offset or a line in the result is the source's."""
    return _NOT_CODE.sub(lambda m: _NOT_NEWLINE.sub(" ", m.group(0)), text)


def unclosed(text: str) -> int:
    """The line on which a block comment, a string literal or a quoted name
    that never closes opens, or 0. Nothing after it reads as code."""
    for m in _NOT_CODE.finditer(text):
        if m.lastgroup:
            return text.count("\n", 0, m.start()) + 1
    return 0


# An end token: a `.` before white space or the end of the text, and not the
# second `.` of `..`.
_END = re.compile(r"(?<!\.)\.(?=\s|\Z)")


def items(code: str) -> list[tuple[int, str]]:
    """Each declaration and clause of the blanked `code`, without its end
    token, and the line it starts on."""
    found: list[tuple[int, str]] = []
    line, at = 1, 0
    ends = [(m.start(), m.end()) for m in _END.finditer(code)]
    for start, end in ends + [(len(code), len(code))]:
        body = code[at:start]
        lead = len(body) - len(body.lstrip())
        if body.strip():
            found.append((line + body.count("\n", 0, lead), body.strip()))
        line += code.count("\n", at, end)
        at = end
    return found


_FOREIGN_PROC = re.compile(r"\A:-\s*pragma\s+foreign_proc\s*\(")
_NAME = re.compile(r"\s*(?:[a-z]\w*\s*\.\s*)*([a-z]\w*)")
_ATOM = re.compile(r"[a-z]\w*")


def _name(text: str) -> str:
    """The name `text` opens with, its module qualifiers dropped, or ""."""
    m = _NAME.match(text)
    return m.group(1) if m else ""


def _arguments(text: str) -> list[str]:
    """The arguments of the parenthesised list `text` opens with, split at
    its own commas. One left open gives what it holds."""
    found: list[str] = []
    depth, start = 0, 1
    for i, c in enumerate(text):
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                return found + [text[start:i]]
        elif c == "," and depth == 1:
            found.append(text[start:i])
            start = i + 1
    return found + [text[start:]]


def _item_uses(line: int, item: str) -> list[Use]:
    """The promises in one declaration or clause, which starts on `line`."""
    hits = sorted((m.start(), p.kind, m.group(0))
                  for p in PROMISES for m in p.pattern.finditer(item))
    clause = "" if item.startswith(":-") else _name(item)
    found: list[Use] = []
    spent: list[str] = []
    opened = _FOREIGN_PROC.match(item)
    if opened:
        # `foreign_proc(Language, Head, Attributes, Code)`. The pragma's own
        # word and the `promise_pure` among its attributes are the
        # procedure's, and no promise beside it.
        arguments = _arguments(item[opened.end() - 1:])
        name = _name(arguments[1]) if len(arguments) > 1 else ""
        attributes = (frozenset(_ATOM.findall(arguments[2]))
                      if len(arguments) > 2 else frozenset())
        found.append(Use(line, "foreign_proc", name, attributes))
        spent = ["foreign_proc"] + (
            ["promise_pure"] if "promise_pure" in attributes else [])
    for start, kind, text in hits:
        if kind in spent:
            spent.remove(kind)
            continue
        if kind == "promise_equivalent_solutions":
            name = clause
        elif kind == "unsafe_ procedure":
            name = text
        else:
            name = ""
        found.append(Use(line + item.count("\n", 0, start), kind, name))
    return found


def uses(text: str) -> list[Use]:
    """Every promise in the Mercury source `text`."""
    return [use for line, item in items(blank(text))
            for use in _item_uses(line, item)]


# ── judging ─────────────────────────────────────────────────────────────────

def _allowed(entry: Entry, use: Use) -> int:
    """How many of `use` its source's entry holds."""
    if use.kind == "foreign_proc":
        return int(use.name in entry.foreign_procs)
    if use.kind == "foreign_decl":
        return entry.foreign_decls
    if use.kind == "foreign_code":
        return entry.foreign_codes
    if use.kind == "promise_equivalent_solutions":
        return int(use.name in entry.solutions_in)
    return 0


def outside(path: str, found: Iterable[Use],
            ledger: Mapping[str, Entry] = LEDGER) -> list[Problem]:
    """The promises among `found`, the source `path`'s, that `ledger` does not
    hold; each foreign procedure without one of `ATTRIBUTES`; and each that
    states other than exactly one of `THREAD_SAFETY`, or, where `ledger`
    names it, the other one."""
    entry = ledger.get(path, Entry())
    seen: Counter[tuple[str, str]] = Counter()
    problems: list[Problem] = []
    for use in found:
        seen[use.kind, use.name] += 1
        allowed = _allowed(entry, use)
        if allowed == 0:
            problems.append(Problem(path, use.line, use.kind, use.what, UNLISTED))
        elif seen[use.kind, use.name] > allowed:
            problems.append(Problem(path, use.line, use.kind, use.what, EXTRA))
        if use.kind == "foreign_proc":
            missing = [a for a in ATTRIBUTES if a not in use.attributes]
            if missing:
                problems.append(Problem(path, use.line, use.kind, use.what,
                                        "without " + ", ".join(missing)))
            why = _thread_safety(entry, use, allowed > 0)
            if why:
                problems.append(Problem(path, use.line, use.kind, use.what,
                                        why))
    return problems


def _thread_safety(entry: Entry, use: Use, listed: bool) -> str:
    """Why the foreign procedure `use` states its thread safety wrongly, or
    "". Which one is right is the entry's to say only where it lists the
    procedure."""
    stated = [a for a in THREAD_SAFETY if a in use.attributes]
    if not stated:
        return NEITHER
    if len(stated) > 1:
        return BOTH
    wanted = ("not_thread_safe" if use.name in entry.not_thread_safe
              else "thread_safe")
    if listed and stated[0] != wanted:
        return f"states {stated[0]}, and the ledger names it {wanted}"
    return ""


def stray(ledger: Mapping[str, Entry] = LEDGER) -> list[Problem]:
    """Each procedure an entry of `ledger` names `not_thread_safe` that is not
    one of that entry's foreign procedures."""
    return [Problem(path, 0, "ledger", f"not_thread_safe {name}", STRAY)
            for path, entry in sorted(ledger.items())
            for name in entry.not_thread_safe
            if name not in entry.foreign_procs]


def gone(held: Mapping[str, Iterable[Use]],
         ledger: Mapping[str, Entry] = LEDGER) -> list[Problem]:
    """The entries of `ledger` that `held`, each source's promises, lacks."""
    problems: list[Problem] = []
    for path, entry in sorted(ledger.items()):
        if path not in held:
            problems.append(Problem(path, 0, "source", "source", GONE))
            continue
        have = Counter((use.kind, use.name) for use in held[path])
        for name in entry.foreign_procs:
            if not have["foreign_proc", name]:
                problems.append(Problem(path, 0, "foreign_proc",
                                        f"foreign_proc {name}", GONE))
        for kind, count in (("foreign_decl", entry.foreign_decls),
                            ("foreign_code", entry.foreign_codes)):
            if have[kind, ""] < count:
                problems.append(Problem(path, 0, kind, kind, GONE))
        for name in entry.solutions_in:
            if not have["promise_equivalent_solutions", name]:
                problems.append(Problem(
                    path, 0, "promise_equivalent_solutions",
                    f"promise_equivalent_solutions in {name}", GONE))
    return problems


def in_scope(name: str) -> bool:
    """Whether `SCOPE` reads the file `name`."""
    return any(name.startswith(tree + "/") and name.endswith(suffixes)
               for tree, suffixes in SCOPE)


def unread(names: Iterable[str]) -> list[Problem]:
    """The Mercury sources among `names`, under a tree of `SCOPE`, that
    `SCOPE` does not read."""
    return [Problem(name, 0, "source", "source", UNREAD)
            for name in sorted(names)
            if name.endswith(MERCURY_SUFFIXES) and not in_scope(name)
            and any(name.startswith(tree + "/") for tree, _ in SCOPE)]


# ── the fixtures ────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Fixture:
    """A source, where it is taken to be, and every report it must draw: the
    line, what, and why. No report is a source the check must pass."""
    name: str
    path: str
    source: str
    reports: tuple[tuple[int, str, str], ...] = ()


_NO_ENTRY = "runtime/mercury/src/ds.engine.m"
_RE2 = "runtime/mercury/src/ds.re2.m"
_CHRONO = "runtime/mercury/src/ds.chrono.m"
_CLI = "compiler/mercury/src/dsc.cli.m"

_CLOCKS = """\
:- pragma foreign_proc("C",
    both_clocks_ns(Mono::out, Wall::out, _IO0::di, _IO::uo),
    [%s],
"
    Mono = 0; Wall = 0;
").
"""
_CLOCKS_WHOLE = _CLOCKS % (
    "will_not_call_mercury, promise_pure, thread_safe, tabled_for_io")
_TIME_H = ':- pragma foreign_decl("C", "#include <time.h>").\n'
_FINISHED = """\
:- pragma foreign_proc("C",
    rcli_3_1_finished(IO0::di, IO::uo),
    [%s],
"
    IO = IO0;
").
"""
_RUN = """\
rcli_3_1_run(Args, Status, !IO) :-
    promise_equivalent_solutions [Result, !:IO] (
        exception.try_io(run(Args), Result, !IO)
    ),
    Status = status(Result).
"""


def _one(kind: str, source: str, line: int = 1) -> Fixture:
    """A source with no entry holding one promise, of `kind`."""
    return Fixture(f"{kind}, in a source with no entry", _NO_ENTRY, source,
                   ((line, kind, UNLISTED),))


FIXTURES: tuple[Fixture, ...] = (
    # Each kind in `PROMISES`, in a source the ledger has no entry for.
    Fixture("a foreign_proc in a source with no entry", _NO_ENTRY,
            ':- pragma foreign_proc("C",\n'
            '    twice(X::in) = (Y::out),\n'
            '    [will_not_call_mercury, promise_pure, thread_safe],\n'
            '"\n    Y = 2 * X;\n").\n',
            ((1, "foreign_proc twice", UNLISTED),)),
    _one("promise_pure", ":- pragma promise_pure(p/1).\n"),
    _one("promise_semipure", ":- pragma promise_semipure(p/1).\n"),
    Fixture("a promise_equivalent_solutions in a source with no entry",
            _NO_ENTRY,
            "p(X) :-\n    promise_equivalent_solutions [X] ( q(X) ).\n",
            ((2, "promise_equivalent_solutions in p", UNLISTED),)),
    _one("promise_equivalent_solution_sets",
         "p(X) :-\n    promise_equivalent_solution_sets [X] ( q(X) ).\n", 2),
    _one("promise_only_solution", "p(X) :- X = promise_only_solution(q).\n"),
    _one("promise_equivalent_clauses",
         ":- pragma promise_equivalent_clauses(p/2).\n"),
    _one("impure", "p(X) :-\n    impure q(X).\n", 2),
    _one("semipure", ":- semipure pred p(int::out) is det.\n"),
    _one("cc_multi", ":- pred p(int::out) is cc_multi.\n"),
    _one("cc_nondet", ":- pred p(int::out) is cc_nondet.\n"),
    _one("foreign_decl", _TIME_H),
    _one("foreign_code", ':- pragma foreign_code("C", "static int n;").\n'),
    _one("foreign_export",
         ':- pragma foreign_export("C", p(in, out), "ds_p").\n'),
    _one("foreign_export_enum",
         ':- pragma foreign_export_enum("C", colour/0).\n'),
    _one("mutable declaration",
         ":- mutable(n, int, 0, ground, [untrailed]).\n"),
    _one("trace goal",
         'p(X) :-\n    trace [io(!IO)] ( io.write_string("x", !IO) ),\n'
         '    q(X).\n', 2),
    Fixture("a call of an unsafe_ procedure", _NO_ENTRY,
            "p(S, U) :-\n    string.unsafe_index_code_unit(S, 0, U).\n",
            ((2, "unsafe_ procedure unsafe_index_code_unit", UNLISTED),)),
    _one("unsafe module", ":- import_module unsafe.\n"),
    _one("promise_only_solution_io",
         "p(X, !IO) :- promise_only_solution_io(q, X, !IO).\n"),
    _one("promise declaration", ":- promise all [X] ( p(X) => q(X) ).\n"),
    _one("promise_exclusive declaration",
         ":- promise_exclusive all [X] ( p(X) ; q(X) ).\n"),
    _one("promise_exhaustive declaration",
         ":- promise_exhaustive all [X] ( p(X) ; q(X) ).\n"),
    _one("promise_exclusive_exhaustive declaration",
         ":- promise_exclusive_exhaustive all [X] ( p(X) ; q(X) ).\n"),
    _one("pragma terminates", ":- pragma terminates(p/1).\n"),
    _one("user-defined equality",
         ":- type t ---> t(int) where equality is t_eq.\n"),
    _one("user-defined comparison",
         ":- type t ---> t(int) where comparison is t_cmp.\n"),
    _one("pragma foreign_type", ':- pragma foreign_type("C", t, "int").\n'),
    _one("pragma foreign_enum",
         ':- pragma foreign_enum("C", colour/0, [red - "1"]).\n'),
    _one("pragma foreign_import_module",
         ':- pragma foreign_import_module("C", other).\n'),

    # The words of the declarations above, where they are not one, are no
    # promise.
    Fixture("the atom promise in a clause", _NO_ENTRY,
            "p(X) :- X = promise.\n"),
    Fixture("a type's where clause naming neither equality nor comparison",
            _NO_ENTRY, ":- type t ---> a ; b where direct_arg is [a].\n"),
    Fixture("equality and comparison as atoms", _NO_ENTRY,
            "p(equality, comparison).\n"),

    # A source with an entry: what the entry names passes, and nothing else.
    Fixture("a listed foreign procedure and its source's one foreign_decl",
            _CHRONO, _TIME_H + "\n" + _CLOCKS_WHOLE),
    Fixture("a foreign_proc its source's entry does not name", _RE2,
            ':- pragma foreign_proc("C",\n'
            '    foreign_extra(X::in, Y::out),\n'
            '    [will_not_call_mercury, promise_pure, thread_safe],\n'
            '"\n    Y = X;\n").\n',
            ((1, "foreign_proc foreign_extra", UNLISTED),)),
    Fixture("a listed foreign procedure stating neither thread safety",
            _CHRONO,
            _CLOCKS % "will_not_call_mercury, promise_pure, tabled_for_io",
            ((1, "foreign_proc both_clocks_ns", NEITHER),)),
    Fixture("a listed foreign procedure stating both thread safeties",
            _CHRONO,
            _CLOCKS % ("will_not_call_mercury, promise_pure, thread_safe, "
                       "not_thread_safe, tabled_for_io"),
            ((1, "foreign_proc both_clocks_ns", BOTH),)),
    Fixture("a foreign procedure stating not_thread_safe, as its entry names "
            "it", _CLI,
            _FINISHED % "will_not_call_mercury, promise_pure, not_thread_safe"),
    Fixture("a foreign procedure stating not_thread_safe where its entry "
            "names it thread_safe", _CHRONO,
            _CLOCKS % ("will_not_call_mercury, promise_pure, not_thread_safe, "
                       "tabled_for_io"),
            ((1, "foreign_proc both_clocks_ns",
              "states not_thread_safe, and the ledger names it thread_safe"),)),
    Fixture("a foreign procedure stating thread_safe where its entry names "
            "it not_thread_safe", _CLI,
            _FINISHED % "will_not_call_mercury, promise_pure, thread_safe",
            ((1, "foreign_proc rcli_3_1_finished",
              "states thread_safe, and the ledger names it not_thread_safe"),)),
    Fixture("an unlisted foreign procedure stating neither thread safety",
            _NO_ENTRY,
            ':- pragma foreign_proc("C",\n'
            '    twice(X::in) = (Y::out),\n'
            '    [will_not_call_mercury, promise_pure],\n'
            '"\n    Y = 2 * X;\n").\n',
            ((1, "foreign_proc twice", UNLISTED),
             (1, "foreign_proc twice", NEITHER))),
    Fixture("a listed foreign procedure with thread_safe alone", _CHRONO,
            _CLOCKS % "thread_safe",
            ((1, "foreign_proc both_clocks_ns",
              "without promise_pure, will_not_call_mercury"),)),
    Fixture("a listed foreign procedure that promises semipurity", _CHRONO,
            _CLOCKS % "will_not_call_mercury, promise_semipure, thread_safe",
            ((1, "foreign_proc both_clocks_ns", "without promise_pure"),
             (3, "promise_semipure", UNLISTED))),
    Fixture("a second foreign_proc for a listed procedure", _CHRONO,
            _CLOCKS_WHOLE + "\n" + _CLOCKS_WHOLE,
            ((8, "foreign_proc both_clocks_ns", EXTRA),)),
    Fixture("a second foreign_decl in a source whose entry holds one",
            _CHRONO, _TIME_H + _TIME_H, ((2, "foreign_decl", EXTRA),)),
    Fixture("a foreign_code in a source whose entry holds none", _RE2,
            ':- pragma foreign_code("C", "static int n;").\n',
            ((1, "foreign_code", UNLISTED),)),
    Fixture("the one promise_equivalent_solutions, in its clause", _CLI, _RUN),
    Fixture("a second promise_equivalent_solutions in its clause", _CLI,
            "rcli_3_1_run(Args, Status, !IO) :-\n"
            "    promise_equivalent_solutions [Result, !:IO] (\n"
            "        exception.try_io(run(Args), Result, !IO)\n"
            "    ),\n"
            "    promise_equivalent_solutions [Again, !:IO] (\n"
            "        exception.try_io(run(Args), Again, !IO)\n"
            "    ),\n"
            "    Status = status(Result, Again).\n",
            ((5, "promise_equivalent_solutions in rcli_3_1_run", EXTRA),)),
    Fixture("a promise_equivalent_solutions in another clause of its source",
            _CLI,
            "main(!IO) :-\n"
            "    promise_equivalent_solutions [R] ( p(R) ),\n"
            "    io.write(R, !IO).\n",
            ((2, "promise_equivalent_solutions in main", UNLISTED),)),
    Fixture("a `..` in the clause holding the one promise_equivalent_solutions",
            _CLI,
            "rcli_3_1_run(Args, Status, !IO) :-\n"
            "    Tries = 1 .. 3,\n"
            "    promise_equivalent_solutions [Result, !:IO] (\n"
            "        exception.try_io(run(Args, Tries), Result, !IO)\n"
            "    ),\n"
            "    Status = status(Result).\n"),

    # What is not code is no promise, and hides none.
    Fixture("a promise after a `%` in a string", _NO_ENTRY,
            'r(X) :-\n    X = "100%", impure p(X).\n',
            ((2, "impure", UNLISTED),)),
    Fixture("a word in a trailing comment", _NO_ENTRY,
            "p(X) :- q(X). % impure in a trailing comment\n"),
    Fixture("a word in a block comment", _NO_ENTRY,
            "p(X) :- /* cc_multi */ q(X).\n"),
    Fixture("a comment naming a sync-impure builtin", _NO_ENTRY,
            "    % A sync-impure builtin, and its arities.\n"
            "p(X) :- q(X).\n"),
    Fixture("DS source in a string", _NO_ENTRY,
            'p(S) :- S = "    v: Int mutable\\n".\n'),
    Fixture("a word that is a whole string", _NO_ENTRY,
            'p(S) :- S = "impure".\n'),
    Fixture("a pragma in a comment", _NO_ENTRY,
            '% :- pragma foreign_decl("C", "#include <time.h>").\n'
            "p(X) :- q(X).\n"),
    Fixture("a comment that names a trace and cites a clause", _NO_ENTRY,
            "    % the trace [LTIM.2.8.5], before everything the step emits.\n"
            "p(X) :- q(X).\n"),
    Fixture("the word mutable as a name", _NO_ENTRY,
            "identity(mutable) = 2.\n"),
    Fixture("a promise after an escaped quote in a string", _NO_ENTRY,
            'p(S) :- S = "a \\" % b", impure q(S).\n',
            ((1, "impure", UNLISTED),)),
    Fixture("a promise after a doubled quote in a string", _NO_ENTRY,
            'p(S) :- S = "a "" % b", impure q(S).\n',
            ((1, "impure", UNLISTED),)),
    Fixture("a promise after a string that spans lines", _NO_ENTRY,
            'p(S) :-\n    S = "one\n% two",\n    impure q(S).\n',
            ((4, "impure", UNLISTED),)),
    Fixture("a promise after a string holding a comment's opening",
            _NO_ENTRY, 'p(S) :- S = "/*", impure q(S).\n',
            ((1, "impure", UNLISTED),)),
    Fixture("a promise after a quoted `%`", _NO_ENTRY,
            "p(C) :- C = '%', impure q(C).\n", ((1, "impure", UNLISTED),)),
    Fixture("a promise after a quoted double quote", _NO_ENTRY,
            "p(C) :- C = '\"', impure q(C).\n", ((1, "impure", UNLISTED),)),
    Fixture("a promise after a quoted hexadecimal character code", _NO_ENTRY,
            "p(C) :- C = '\\x202A\\', impure q(C).\n",
            ((1, "impure", UNLISTED),)),
    Fixture("a promise after a quoted octal character code", _NO_ENTRY,
            "p(C) :- C = '\\101\\', impure q(C).\n",
            ((1, "impure", UNLISTED),)),
    Fixture("a promise after a string ending in a hexadecimal character code",
            _NO_ENTRY, 'p(S) :- S = "a\\x41\\", impure q(S).\n',
            ((1, "impure", UNLISTED),)),
    Fixture("a word in a string after an escaped backslash", _NO_ENTRY,
            'p(S) :- S = "a\\\\", T = "impure", q(S, T).\n'),
    Fixture("a promise after the character code of `%`", _NO_ENTRY,
            "p(C) :- C = 0'%, impure q(C).\n", ((1, "impure", UNLISTED),)),
    Fixture("a promise after the character code of a quote", _NO_ENTRY,
            "p(C) :- C = 0'\", impure q(C).\n", ((1, "impure", UNLISTED),)),
    Fixture("a promise after a block comment on its line", _NO_ENTRY,
            "p(X) :- /* 100% */ impure q(X).\n", ((1, "impure", UNLISTED),)),
    Fixture("a promise under a comment that holds a block's opening",
            _NO_ENTRY, "% /* no block\np(X) :- impure q(X).\n",
            ((2, "impure", UNLISTED),)),
    Fixture("two promises, each on its line", _NO_ENTRY,
            "p(X) :- q(X).\n\n:- impure pred r(int::in) is det.\n\n"
            "s(X) :-\n    q(X),\n    semipure t(X).\n",
            ((3, "impure", UNLISTED), (7, "semipure", UNLISTED))),
)


@dataclass(frozen=True)
class GoneFixture:
    """A tree, each source with its text, against a ledger of one entry, and
    what of that entry the tree must be reported as lacking."""
    name: str
    sources: Mapping[str, str]
    reports: tuple[str, ...] = ()


_GONE_PATH = "runtime/mercury/src/ds.fixture.m"
_GONE_LEDGER = {_GONE_PATH: Entry(foreign_procs=("both_clocks_ns",),
                                  foreign_decls=1, foreign_codes=1,
                                  solutions_in=("rcli_3_1_run",))}
_STATIC = ':- pragma foreign_code("C", "static int n;").\n'

GONE_FIXTURES: tuple[GoneFixture, ...] = (
    GoneFixture("a source holding all its entry names",
                {_GONE_PATH: _TIME_H + _STATIC + _CLOCKS_WHOLE + _RUN}),
    GoneFixture("a source of the ledger that is not in the tree",
                {_NO_ENTRY: "p(X) :- q(X).\n"}, ("source",)),
    GoneFixture("a listed foreign procedure that is gone",
                {_GONE_PATH: _TIME_H + _STATIC + _RUN},
                ("foreign_proc both_clocks_ns",)),
    GoneFixture("a foreign_decl that is gone",
                {_GONE_PATH: _STATIC + _CLOCKS_WHOLE + _RUN},
                ("foreign_decl",)),
    GoneFixture("a foreign_code that is gone",
                {_GONE_PATH: _TIME_H + _CLOCKS_WHOLE + _RUN},
                ("foreign_code",)),
    GoneFixture("a promise_equivalent_solutions that is gone",
                {_GONE_PATH: _TIME_H + _STATIC + _CLOCKS_WHOLE},
                ("promise_equivalent_solutions in rcli_3_1_run",)),
    GoneFixture("a promise_equivalent_solutions that left its clause",
                {_GONE_PATH: _TIME_H + _STATIC + _CLOCKS_WHOLE
                 + _RUN.replace("rcli_3_1_run", "main")},
                ("promise_equivalent_solutions in rcli_3_1_run",)),
)

# Ledgers, and what each must be reported as naming `not_thread_safe` that is
# no foreign procedure of its entry.
STRAY_FIXTURES: tuple[tuple[str, Mapping[str, Entry], tuple[str, ...]], ...] = (
    ("every procedure named not_thread_safe is a foreign procedure of its "
     "entry",
     {_GONE_PATH: Entry(foreign_procs=("both_clocks_ns", "other"),
                        not_thread_safe=("other",))}, ()),
    ("a procedure named not_thread_safe that its entry does not hold",
     {_GONE_PATH: Entry(foreign_procs=("both_clocks_ns",),
                        not_thread_safe=("other",))},
     ("not_thread_safe other",)),
)

# File names, and the ones that must be reported as unread.
UNREAD_FIXTURES: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("every Mercury source is read",
     ("runtime/mercury/src/ds.wire.m", "runtime/mercury/src/ds.atom.m.in",
      "runtime/mercury/test/test_ds.m", "runtime/mercury/lib/a/b/deep.m",
      "compiler/mercury/src/dsc.cli.m", "compiler/mercury/test/test_dsc.m",
      "runtime/mercury/test/scenarios/MANIFEST", "runtime/mercury/.gitignore",
      "bindings/mercury/src/mercury_ds.m"), ()),
    ("a template under the compiler's tree",
     ("compiler/mercury/src/dsc.cli.m", "compiler/mercury/src/dsc.gen.m.in"),
     ("compiler/mercury/src/dsc.gen.m.in",)),
)


# Sources, and the line each must be reported as left open on; 0 is closed.
UNCLOSED_FIXTURES: tuple[tuple[str, str, int], ...] = (
    ("every comment and quote closed",
     "p(S, C) :- S = \"a\", C = 'b'. /* c */ % d\n", 0),
    ("a comment to the end of a last line with no line break",
     "p(X) :- q(X). % the last line", 0),
    ("quoted hexadecimal character codes, each closed by its backslash",
     "p(C) :-\n    ( C = '\\x202A\\'\n    ; C = '\\x202B\\'\n"
     "    ; C = '\\x2069\\'\n    ).\n", 0),
    ("a string left open",
     'p(S) :-\n    S = "no end,\n    impure q(S).\n', 2),
    ("a string left open on a backslash", 'p(S) :- S = "no end\\', 1),
    ("a block comment left open", "p(X) :- q(X).\n\n/* no end\nr.\n", 3),
    ("a quoted name left open", "p(C) :- C = 'x.\n", 1),
)


def fixture_failures() -> list[str]:
    """Each fixture the check judges otherwise than it states, and each kind
    in `PROMISES` that no fixture reports."""
    wrong: list[str] = []
    reported: set[str] = set()
    for f in FIXTURES:
        problems = outside(f.path, uses(f.source))
        reported |= {p.kind for p in problems}
        got = tuple((p.line, p.what, p.why) for p in problems)
        if got != f.reports:
            wrong.append(f"fixture `{f.name}`: wanted {list(f.reports)}, "
                         f"got {list(got)}")
    for g in GONE_FIXTURES:
        held = {path: uses(text) for path, text in g.sources.items()}
        got_gone = tuple(p.what for p in gone(held, _GONE_LEDGER))
        if got_gone != g.reports or any(
                p.why != GONE for p in gone(held, _GONE_LEDGER)):
            wrong.append(f"fixture `{g.name}`: wanted {list(g.reports)} gone, "
                         f"got {list(got_gone)}")
    for name, stray_ledger, wanted_stray in STRAY_FIXTURES:
        got_stray = tuple(p.what for p in stray(stray_ledger))
        if got_stray != wanted_stray or any(
                p.why != STRAY for p in stray(stray_ledger)):
            wrong.append(f"fixture `{name}`: wanted {list(wanted_stray)} "
                         f"stray, got {list(got_stray)}")
    for name, names, wanted_unread in UNREAD_FIXTURES:
        got_unread = tuple(p.path for p in unread(names))
        if got_unread != wanted_unread:
            wrong.append(f"fixture `{name}`: wanted {list(wanted_unread)} "
                         f"unread, got {list(got_unread)}")
    for name, source, wanted_line in UNCLOSED_FIXTURES:
        if unclosed(source) != wanted_line:
            wrong.append(f"fixture `{name}`: wanted line {wanted_line} left "
                         f"open, got line {unclosed(source)}")
    silent = sorted({p.kind for p in PROMISES} - reported)
    if silent:
        wrong.append("no fixture reports " + ", ".join(silent))
    return wrong


# ── the tree ────────────────────────────────────────────────────────────────

def tree_names(root: Path) -> list[str]:
    """Every file under a tree of `SCOPE`, as a repository path."""
    return sorted(p.relative_to(root).as_posix()
                  for tree, _ in SCOPE for p in (root / tree).rglob("*")
                  if p.is_file())


def judge_tree(root: Path) -> tuple[list[Problem], dict[str, list[Use]]]:
    """Every report the tree at `root` draws, and each source's promises."""
    names = tree_names(root)
    held: dict[str, list[Use]] = {}
    problems: list[Problem] = []
    for name in names:
        if not in_scope(name):
            continue
        text = (root / name).read_text(encoding="utf-8", errors="replace")
        held[name] = uses(text)
        problems += outside(name, held[name])
        line = unclosed(text)
        if line:
            problems.append(Problem(name, line, "source", "source", OPEN))
    problems += gone(held)
    problems += stray()
    problems += unread(names)
    for tree, _ in SCOPE:
        if not any(name.startswith(tree + "/") for name in held):
            problems.append(Problem(tree, 0, "source", "tree",
                                    "no Mercury source read under it"))
    problems += ledger_md_stale(root)
    return problems, held


def say(line: str) -> None:
    print(f"promise_ledger: {line}", flush=True)


CLEAN = "every promise is in the ledger, and every entry of the ledger is in the tree"


def fixture_census() -> tuple[int, int]:
    """How many fixtures there are, and how many of them draw a report."""
    fixtures = (len(FIXTURES) + len(GONE_FIXTURES) + len(STRAY_FIXTURES)
                + len(UNREAD_FIXTURES) + len(UNCLOSED_FIXTURES))
    drawing = (sum(bool(f.reports) for f in FIXTURES)
               + sum(bool(g.reports) for g in GONE_FIXTURES)
               + sum(bool(s[2]) for s in STRAY_FIXTURES)
               + sum(bool(u[2]) for u in UNREAD_FIXTURES)
               + sum(bool(c[2]) for c in UNCLOSED_FIXTURES))
    return fixtures, drawing


def promise_census(held: Mapping[str, Iterable[Use]]) -> str:
    """Every promise `held` holds, counted by kind."""
    census = Counter(use.kind for found in held.values() for use in found)
    return (", ".join(f"{n} {kind}" for kind, n in sorted(census.items()))
            or "no promise")


LEDGER_MD = "docs/PROMISE_LEDGER.md"
_SPDX = ("<!-- SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage "
         "Contributors -->\n"
         "<!-- SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later -->\n")


def _names(names: Iterable[str]) -> str:
    return ", ".join(f"`{n}`" for n in names)


def markdown_ledger(ledger: Mapping[str, Entry] = LEDGER,
                    promises: Iterable[Promise] = PROMISES) -> str:
    """`LEDGER_MD`'s text: `ledger` and `promises` as Markdown, and nothing
    else. A clean run of the check is the tree holding exactly this."""
    out = [_SPDX, "# The Mercury promise ledger", "",
           "## Sanctioned", "",
           "| Source | `foreign_proc` | `foreign_decl` | `foreign_code` "
           "| `promise_equivalent_solutions` in | `not_thread_safe` |",
           "|---|---|---:|---:|---|---|"]
    for path, entry in sorted(ledger.items()):
        out.append(f"| `{path}` | {_names(entry.foreign_procs)} "
                   f"| {entry.foreign_decls} | {entry.foreign_codes} "
                   f"| {_names(entry.solutions_in)} "
                   f"| {_names(entry.not_thread_safe)} |")
    out += ["", "Every `foreign_proc` is " + _names(ATTRIBUTES) + ".",
            "Each the `not_thread_safe` column names is `not_thread_safe`, "
            "and every other is `thread_safe`.",
            "", "## What counts", ""]
    out += [f"- `{p.kind}`" for p in promises]
    out.append("")
    return "\n".join(out)


def ledger_md_stale(root: Path) -> list[Problem]:
    """`LEDGER_MD` at `root`, if it is not `markdown_ledger()`'s text."""
    doc = root / LEDGER_MD
    if doc.is_file() and doc.read_text(encoding="utf-8") == markdown_ledger():
        return []
    return [Problem(LEDGER_MD, 0, "ledger", "ledger",
                    "not the text `--markdown` generates from LEDGER")]


def _options(argv: list[str]) -> dict[str, str] | None:
    """`--markdown PATH`, or None for any other argument list."""
    if len(argv) == 1:
        return {}
    if len(argv) == 3 and argv[1] == "--markdown":
        return {"--markdown": argv[2]}
    return None


def main(argv: list[str]) -> int:
    options = _options(argv)
    if options is None:
        print(__doc__, file=sys.stderr)
        return 2
    if "--markdown" in options:
        path = Path(options["--markdown"])
        path.write_text(markdown_ledger(), encoding="utf-8")
        say(f"ledger written to {path}")
        return 0
    wrong = fixture_failures()
    for line in wrong:
        say(line)
    if wrong:
        say(f"REFUSED -- {len(wrong)} of the check's own fixtures are judged "
            "otherwise than they state")
        return 1
    fixtures, drawing = fixture_census()
    say(f"{fixtures} fixtures judged as they state: {drawing} reported, "
        f"{fixtures - drawing} passed")
    problems, held = judge_tree(ROOT)
    say(f"{len(held)} sources read, holding {promise_census(held)}")
    for problem in problems:
        say(str(problem))
    if problems:
        say(f"FAILED -- {len(problems)} report(s)")
        return 1
    say(CLEAN)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
