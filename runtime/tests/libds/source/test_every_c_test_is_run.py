# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Every test function in the libds suites is called from its file.

A suite's binary runs the functions its `main` names, through `RUN(...)` or a
table. A `static` test function nothing names is compiled and never run, and
the compile only warns about it: the suites build with `-Wall` and no
`-Werror`, and a binary's pass reads the same with or without it.
`test_every_c_test_is_built.py` holds each file to a build row; this holds
each `static ... test_<name>(` definition in it to a second mention of its
name outside comments.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
SUITES = (REPO / "runtime/tests/libds/impl", REPO / "runtime/tests/libds/spec")

_DEFINITION = re.compile(r"^static\s[^;{=()]*?\b(test_\w+)\s*\(", re.MULTILINE)
_COMMENT = re.compile(r"/\*.*?\*/|//[^\n]*", re.DOTALL)


def unrun(text: str) -> list[str]:
    """The `static` test functions `text` defines and never names again,
    comments left out. A prototype is a definition's shape, not a use, so the
    mentions counted are those beyond every definition and prototype."""
    code = _COMMENT.sub(" ", text)
    defined = _DEFINITION.findall(code)
    return sorted(name for name in set(defined)
                  if len(re.findall(rf"\b{re.escape(name)}\b", code))
                  <= defined.count(name))


def _files() -> list[Path]:
    return sorted(p for suite in SUITES for p in suite.glob("test_*.c"))


def test_every_test_function_is_called() -> None:
    offenders = {p.relative_to(REPO).as_posix(): names
                 for p in _files()
                 if (names := unrun(p.read_text(encoding="utf-8")))}
    assert not offenders, (
        "test functions defined and never called, so the suite never runs "
        "them; add each to its file's RUN list, or remove it:\n  "
        + "\n  ".join(f"{f}: {', '.join(n)}" for f, n in offenders.items()))


def test_the_scan_reads_the_suites() -> None:
    # Fails on: a moved suite or a definition shape the pattern no longer
    # matches, either of which would read as "every function is called" over
    # nothing.
    files = _files()
    assert len(files) > 50, f"only {len(files)} test sources found"
    wm = (REPO / "runtime/tests/libds/impl/test_rete_wm.c").read_text(encoding="utf-8")
    assert "test_assert_basic" in _DEFINITION.findall(_COMMENT.sub(" ", wm))


def test_an_uncalled_function_is_named_and_a_called_one_is_not() -> None:
    text = ("static int test_called(void) { return 0; }\n"
            "static int test_forgotten(void) { return 0; }\n"
            "static void test_in_a_table(int x) { (void)x; }\n"
            "static void (*const TABLE[])(int) = { test_in_a_table };\n"
            "int main(void) { RUN(test_called); return 0; }\n")
    assert unrun(text) == ["test_forgotten"]


def test_a_mention_in_a_comment_is_no_call() -> None:
    text = ("static int test_commented(void) { return 0; }\n"
            "int main(void) {\n"
            "    /* RUN(test_commented); */\n"
            "    // RUN(test_commented);\n"
            "    return 0;\n"
            "}\n")
    assert unrun(text) == ["test_commented"]


def test_a_prototype_is_no_call() -> None:
    called = ("static int test_proto(void);\n"
              "int main(void) { RUN(test_proto); return 0; }\n"
              "static int test_proto(void) { return 0; }\n")
    assert unrun(called) == []
    forgotten = ("static int test_proto(void);\n"
                 "int main(void) { return 0; }\n"
                 "static int test_proto(void) { return 0; }\n")
    assert unrun(forgotten) == ["test_proto"]


def test_a_return_type_on_its_own_line_is_read() -> None:
    text = ("static int\n"
            "test_split(void) { return 0; }\n"
            "int main(void) { return 0; }\n")
    assert unrun(text) == ["test_split"]
