# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Rung A5: `unparse`, and the round trip that keeps it honest.

`unparse` is a printer written beside a parser it shares no code with, so the
two drift unless something holds them together. That is
`parse(unparse(parse(s))) == parse(s)` over the whole corpus, locations
excluded and trivia INCLUDED -- a comment or blank line that moves to another
node fails it (tools/ds_ast/DESIGN.md section 5).
"""
import math
import os
import pathlib
import re
import subprocess

import pytest

import ds_ast
from ds_ast import (AST, BinOp, BoolOp, Compare, Constant, Mult, Add, Name,
                    Pow, Sub, UnaryOp, USub, Attribute, Lt, Or, And, Not,
                    DSSyntaxError, QualifiedName, Schema, Slot)

from test_parse import PROGRAM, ROOT, _corpus

_LOCATIONS = {"lineno", "col_offset", "end_lineno", "end_col_offset"}


@pytest.fixture(scope="module")
def dsc():
    binary = os.environ.get("DS_AST_DSC")
    if not binary or not pathlib.Path(binary).is_file():
        pytest.fail("DS_AST_DSC must name the Mercury dsc binary; the ds-ast "
                    "gate builds it")
    return binary


def _difference(a, b, path="Module"):
    """Where two trees differ, ignoring locations, or None. Trivia is
    compared: that is the point of keeping it."""
    if type(a) is not type(b):
        return f"{path}: {type(a).__name__} != {type(b).__name__}"
    if isinstance(a, AST):
        for name in a._fields + a._attributes:
            if name in _LOCATIONS:
                continue
            found = _difference(getattr(a, name, None), getattr(b, name, None),
                                f"{path}.{name}")
            if found:
                return found
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            return f"{path}: {len(a)} items != {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            found = _difference(x, y, f"{path}[{i}]")
            if found:
                return found
        return None
    return None if a == b else f"{path}: {a!r} != {b!r}"


def test_the_a3_program_comes_back_byte_for_byte(dsc):
    """Comments, the trailing comment's two spaces, blank lines, `0x1F` and
    the ttl span: everything this program carries, the tree carries."""
    assert ds_ast.unparse(ds_ast.parse(PROGRAM, dsc=dsc)) == PROGRAM


def test_every_corpus_program_round_trips(dsc):
    """The property. Counted, and a program `parse` refuses is not a
    round-trip case -- test_parse owns that population."""
    checked = 0
    failures = []
    for name, source in _corpus():
        try:
            first = ds_ast.parse(source, name, dsc=dsc)
        except DSSyntaxError:
            continue
        checked += 1
        try:
            text = ds_ast.unparse(first)
        except ValueError as err:
            failures.append(f"{name}: unparse refused: {err}")
            continue
        try:
            second = ds_ast.parse(text, name, dsc=dsc)
        except DSSyntaxError as err:
            failures.append(f"{name}: the unparsed text does not parse: "
                            f"{err}\n--- unparsed ---\n{text}")
            continue
        found = _difference(first, second)
        if found:
            failures.append(f"{name}: {found}")
    print(f"round trip: {checked} programs, {len(failures)} failed")
    assert checked > 0
    assert not failures, "\n".join(failures[:15])


_CODE_LINE = re.compile(r"^([A-Z][A-Z0-9_]*): ", re.MULTILINE)
_USE_LINE = re.compile(r"^use\b", re.MULTILINE)
_HARNESS_DIALECTS = sorted(
    (ROOT / "specs" / "conformance" / "harness" / "dialects").glob("*.yaml"))


def _compile_outcome(dsc, source, scratch):
    """`dsc compile`'s exit status and the set of diagnostic codes it
    printed, for `source` written to a file under `scratch`.

    ⚠ COMPILED AS THE CONFORMANCE HARNESS COMPILES IT. A corpus source with no
    `use` line is a library ([LDIA.2.10.1]) that `dsc` refuses to build, so
    left as it is, both sides of the comparison would be the same
    DS_VALIDATE_NOT_A_PROGRAM and agree while saying nothing about the
    program. The conformance harness compiles such a test input as though
    it began with `use default`, and registers the harness
    dialects, as `runner._compile_mercury` does.

    A leading byte-order mark is looked past ([LLEX.1.2]): a source that
    begins with one and a `use` line has a `use` line, and prepending one
    would leave its BOM no longer leading, which `dsc` refuses."""
    if not _USE_LINE.search(source.removeprefix("﻿")):
        source = "use default\n" + source
    path = scratch / "program.ds"
    path.write_text(source, encoding="utf-8")
    dialects = [arg for d in _HARNESS_DIALECTS for arg in ("-d", str(d))]
    run = subprocess.run([dsc, "compile", str(path), "-o",
                          str(scratch / "program.dsc"), *dialects],
                         capture_output=True, check=False)
    stderr = run.stderr.decode("utf-8", errors="replace")
    return run.returncode, frozenset(_CODE_LINE.findall(stderr))


def test_unparsed_source_compiles_to_the_same_outcome(dsc):
    """DESIGN.md section 5's second check: the tree being equal is a claim
    about `ds_ast`; this is the claim about the program. `dsc compile` on
    `s` and on `unparse(parse(s))` must exit alike and name the same codes.
    Artefact bytes are not compared: the source spans and the embedded
    module text differ by construction wherever layout did.

    Scratch is under the clone's `.build/`, never `/tmp`."""
    scratch = ROOT / ".build" / "ds-ast-scratch"
    scratch.mkdir(parents=True, exist_ok=True)
    checked = 0
    failures = []
    for name, source in _corpus():
        try:
            text = ds_ast.unparse(ds_ast.parse(source, name, dsc=dsc))
        except (DSSyntaxError, ValueError):
            continue
        checked += 1
        before = _compile_outcome(dsc, source, scratch)
        after = _compile_outcome(dsc, text, scratch)
        if before != after:
            failures.append(f"{name}: {before} != {after}")
    print(f"compile equivalence: {checked} programs, {len(failures)} differ")
    assert checked > 0
    assert not failures, "\n".join(failures[:15])


# -- parentheses, which the tree does not record -----------------------------

@pytest.mark.parametrize("tree, text", [
    (BinOp(BinOp(Name("a"), Add(), Name("b")), Mult(), Name("c")),
     "(a + b) * c"),
    (BinOp(Name("a"), Add(), BinOp(Name("b"), Mult(), Name("c"))),
     "a + b * c"),
    (BinOp(Name("a"), Sub(), BinOp(Name("b"), Sub(), Name("c"))),
     "a - (b - c)"),
    (BinOp(BinOp(Name("a"), Sub(), Name("b")), Sub(), Name("c")),
     "a - b - c"),
    (BinOp(Name("a"), Pow(), BinOp(Name("b"), Pow(), Name("c"))),
     "a ** b ** c"),
    (BinOp(BinOp(Name("a"), Pow(), Name("b")), Pow(), Name("c")),
     "(a ** b) ** c"),
    (UnaryOp(USub(), BinOp(Name("a"), Pow(), Name("b"))), "-(a ** b)"),
    (BinOp(UnaryOp(USub(), Name("a")), Pow(), Name("b")), "-a ** b"),
    (UnaryOp(Not(), BoolOp(And(), [Name("a"), Name("b")])), "not (a and b)"),
    (BoolOp(Or(), [Name("a"), BoolOp(Or(), [Name("b"), Name("c")])]),
     "a or (b or c)"),
    (Attribute(Constant(5), "bit_count"), "(5).bit_count"),
    (Compare(BinOp(Name("a"), Add(), Constant(1)), [Lt()], [Name("b")]),
     "a + 1 < b"),
])
def test_parentheses_are_inserted_by_precedence(tree, text):
    assert ds_ast.unparse(tree) == text


def test_a_log_keeps_the_arguments_validate_refuses(dsc):
    """`log` takes no kwarg, and `validate` says so by code
    (`LGRA.10.3.3_unknown_kwarg_log`) -- which only works if the argument
    survives into the tree. Were it dropped, the unparsed program would
    compile where the source is refused."""
    source = 'rule r:\n    S s\n->\n    log info "x" level: 3\n'
    tree = ds_ast.parse(source, dsc=dsc)
    log = tree.body[0].actions[0]
    assert [k.arg for k in log.args] == ["level"]
    assert ds_ast.unparse(tree) == source


def test_a_unit_suffix_keeps_the_authors_code_points():
    """The lexer canonicalises `μ` (U+03BC) to `µ` (U+00B5) in the unit, so a
    correct `raw` and the unit differ in code points (LUNI.3.1_duration_sub_ms).
    The author's spelling is what is written back."""
    from ds_ast import Quantity
    assert ds_ast.unparse(Quantity("3", "_µs", "3_μs")) == "3_μs"
    assert ds_ast.unparse(Quantity("4", "_µs", "3_μs")) == "4_µs"


def test_a_changed_value_is_not_written_with_its_stale_spelling():
    literal = Constant(31, "0x1F")
    assert ds_ast.unparse(literal) == "0x1F"
    literal.value = 32
    assert ds_ast.unparse(literal) == "32"


def test_a_capture_list_round_trips(dsc):
    """[LREG.4.1]'s `where (a, b) = ...`: `captures` is a prefix on the
    `where`, which holds the whole condition, and both come back."""
    text = ("schema Log scope logical:\n    k: Int key\n    msg: String mutable\n"
            "\nrule r:\n"
            "    Log e where (a, b) = e.msg ~ /(\\w+) (\\w+)/ and a == \"x\"\n"
            "->\n    log info \"{b}\"\n")
    mod = ds_ast.parse(text, dsc=dsc)
    body = next(n for n in ds_ast.walk(mod)
                if isinstance(n, ds_ast.PatternBody))
    assert body.captures == ["a", "b"]
    assert "Log e where (a, b) = e.msg ~ " in ds_ast.unparse(mod)
    assert _difference(mod, ds_ast.parse(ds_ast.unparse(mod), dsc=dsc)) is None


def test_a_built_program_unparses_and_parses(dsc):
    """The fourth job: build a program from nodes, write it, read it back."""
    from ds_ast import Emit, Module, PatternBody, PatternClause, Rule, \
        Schema, Simple, Slot, TypeName, keyword
    where = Compare(Attribute(Name("r"), "value"), [Lt()], [Constant(5, "5")])
    body = PatternBody(TypeName("Reading"), "r", where=where)
    emit = Emit(TypeName("Alert"),
                args=[keyword("value", Attribute(Name("r"), "value"))])
    rule = Rule("hot", lhs=[PatternClause(Simple(body))], actions=[emit])
    mod = Module(body=[
        Schema("Reading", slots=[Slot("value", "Int", False)]),
        Schema("Alert", slots=[Slot("value", "Int", False)]),
        rule])
    text = ds_ast.unparse(mod)
    again = ds_ast.parse(text, dsc=dsc)
    assert _difference(mod, again) is None, text


def test_a_qualified_schema_head_round_trips(dsc):
    """LGRA.10.1 / LTSL.4.4: `emit` and `publish`, and
    a test's facts and `produces` heads, name a schema as a pattern does --
    `lib.Name` included -- and the qualifier survives a write and a
    read."""
    source = (
        "import ha\n\n"
        "rule r:\n"
        "    ha.Trig t\n"
        "->\n"
        "    emit ha.Alert logical v: t.v\n"
        "    publish ha.Alert v: t.v\n\n"
        "test \"qualified\":\n"
        "    inputs:\n"
        "        at 0_s:\n"
        "            ha.Trig v: 1\n"
        "    produces:\n"
        "        emitted ha.Alert v: 1\n"
        "        wm count ha.Alert == 1\n"
        "        wm has ha.Alert v: 1\n")
    mod = ds_ast.parse(source, dsc=dsc)
    rule = mod.body[1]
    assert [type(a.schema).__name__ for a in rule.actions] == \
        ["QualifiedType"] * 2
    assert [(a.schema.library, a.schema.name) for a in rule.actions] == \
        [(["ha"], "Alert"), (["ha"], "Alert")]
    text = ds_ast.unparse(mod)
    assert "emit ha.Alert logical" in text and "wm count ha.Alert == 1" in text
    assert _difference(mod, ds_ast.parse(text, dsc=dsc)) is None, text


# -- what no corpus program holds ---------------------------------------------

def _const(dsc, text):
    """The value of `const c = <text>`, as `dsc` reads it."""
    return ds_ast.parse(f"const c = {text}\n", dsc=dsc).body[0].value


def test_a_sequence_on_its_own_is_the_one_line_form(dsc):
    """A pattern unparsed alone has no lines to put its steps on: it is the
    one-line form, whose trailing `where` is its last step's
    ([LGRA.8.5.10]), and `dsc` reads it back as the same pattern."""
    line = "A a then B b within 5_s then C c within 10_s where c.v > 1"
    rule = "rule r:\n    {}\n->\n    log info \"x\"\n"
    pattern = ds_ast.parse(rule.format(line), dsc=dsc).body[0].lhs[0].pattern
    assert isinstance(pattern, ds_ast.Sequence) and len(pattern.steps) == 2
    assert ds_ast.unparse(pattern) == line
    again = ds_ast.parse(rule.format(ds_ast.unparse(pattern)), dsc=dsc)
    assert _difference(pattern, again.body[0].lhs[0].pattern, "Sequence") \
        is None


def test_a_type_and_a_scope_unparse_on_their_own():
    assert ds_ast.unparse(ds_ast.TypeName("S")) == "S"
    assert ds_ast.unparse(ds_ast.QualifiedType(["ha", "core"], "S")) == \
        "ha.core.S"
    assert ds_ast.unparse(ds_ast.Logical(True)) == "scope logical ambient"


def test_a_qualified_name_is_read_back_as_dscs_attribute_chain(dsc):
    """`dsc` writes a library member as an `Attribute` chain ([LGRA.22.9]);
    a `QualifiedName` built by hand is written `lib.NAME`, which reads back
    as that chain."""
    text = ds_ast.unparse(QualifiedName(["ha", "core"], "LIMIT"))
    assert text == "ha.core.LIMIT"
    value = _const(dsc, text)
    assert ds_ast.dump(value) == ds_ast.dump(
        Attribute(Attribute(Name("ha"), "core"), "LIMIT"))


def test_a_log_level_the_parser_does_not_know_keeps_its_word(dsc):
    """`logged <level>` with a word outside the five is `LogUnknown`, for the
    validator to refuse, and is written back as the author wrote it."""
    source = ('test "t":\n    inputs:\n        at 0_s:\n            S v: 1\n'
              '    produces:\n        logged verbose "x"\n')
    tree = ds_ast.parse(source, dsc=dsc)
    level = next(n for n in ds_ast.walk(tree) if isinstance(n, ds_ast.Logged))
    assert ds_ast.dump(level.level) == "LogUnknown(written='verbose')"
    text = ds_ast.unparse(tree)
    assert '        logged verbose "x"\n' in text
    assert _difference(tree, ds_ast.parse(text, dsc=dsc)) is None, text


def test_a_string_with_no_spelling_is_escaped_and_reads_back(dsc):
    """[LGRA.2.9.1]'s escapes, for a string built with no `raw`: what `dsc`
    reads back is the value written."""
    value = "back\\slash cr\r bel\x07 del\x7f"
    text = ds_ast.unparse(Constant(value))
    assert text == '"back\\\\slash cr\\r bel\\x07 del\\x7F"'
    assert _const(dsc, text).value == value


@pytest.mark.parametrize("value", ["nul\0", "lone \ud800"])
def test_a_string_holding_what_no_string_holds_is_refused(value):
    """U+0000 and a surrogate are in no `String` ([LSTR.1.1]) and have no
    escape ([LGRA.2.9.4]): `dsc` refuses `\\0` and `\\x00` alike."""
    with pytest.raises(ValueError, match="a String holds no U\\+"):
        ds_ast.unparse(Constant(value))


def test_a_docstring_holding_a_quote_or_a_newline_is_triple_quoted(dsc):
    """Its text is the literal's raw content, so it is written between
    the one pair of quotes that holds it as it is."""
    schema = Schema("S", docstring='says "hi" here', slots=[Slot("v", "Int", False)])
    text = ds_ast.unparse(schema)
    assert text.splitlines()[1] == '    """says "hi" here"""'
    assert ds_ast.parse(text, dsc=dsc).body[0].docstring == 'says "hi" here'
    schema.docstring = "two\n    lines"
    again = ds_ast.parse(ds_ast.unparse(schema), dsc=dsc).body[0]
    assert again.docstring == "two\n    lines"


@pytest.mark.parametrize("value, text", [
    (None, "null"), (True, "true"), (False, "false"), (7, "7"),
    (2.0, "2.0"), (0.25, "0.25"), (1e+20, "1e+20"), (1e-07, "1e-07"),
])
def test_a_literal_with_no_spelling_is_written_from_its_value(dsc, value, text):
    """Each reads back as its value: `dsc` takes Python's spelling of a
    float, `1e+20` included ([LLEX.11.2])."""
    assert ds_ast.unparse(Constant(value)) == text
    again = _const(dsc, text)
    assert isinstance(again, Constant)
    assert (type(again.value), again.value) == (type(value), value)


def test_a_spelling_that_no_longer_parses_as_a_number_is_not_written():
    assert ds_ast.unparse(Constant(5, "five")) == "5"
    assert ds_ast.unparse(Constant(0.5, "half")) == "0.5"


@pytest.mark.parametrize("tree, message", [
    (ds_ast.keyword("level", Name("x")), "cannot unparse a keyword on its own"),
    (Schema("S", scope=Name("x")), "not a scope: Name"),
    (ds_ast.Assertion(False, Name("x")), "not a test head: Name"),
    (BinOp(Name("a"), Add(), Slot("s", "Int", False)),
     "not an expression: Slot"),
    (Constant([1]), "a Constant cannot hold list"),
    (Constant([1], "[1]"), "a Constant cannot hold list"),
])
def test_a_node_where_its_parent_takes_another_kind_is_refused(tree, message):
    with pytest.raises(ValueError, match=message):
        ds_ast.unparse(tree)


def _step(name, binding, where=None):
    return ds_ast.Then(False, ds_ast.PatternBody(ds_ast.TypeName(name), binding,
                                                 where=where),
                       ds_ast.Quantity("5", "_s", "5_s"))


@pytest.mark.parametrize("tree, message", [
    (ds_ast.Service(["a", "svc"], response=ds_ast.NoServiceResponse(),
                    hydration=[ds_ast.Hydrates(["S"])]),
     "`hydration` has no DS spelling"),
    (ds_ast.Series("S", "v", options=[ds_ast.Persist(
        ds_ast.Quantity("1", "_h", "1_h"))]),
     "`persist` option has no DS spelling"),
    (ds_ast.UnitSymbol("ft", "Length", ds_ast.Tier2(Name("a"), Name("b")),
                       None, ["foot"]),
     "a tier-2 unit takes no aliases"),
    (ds_ast.ServiceCall(["lib"], ["svc", "op"]),
     "named through library 'lib' has no DS spelling"),
    (ds_ast.Let(), "a `let` with no bindings"),
    (ds_ast.Cache(block=[ds_ast.keyword("k", Constant(1))]),
     "`cache` takes no indented block"),
    (ds_ast.Sequence(False, ds_ast.PatternBody(ds_ast.TypeName("A"), "a"),
                     [_step("B", "b", where=Name("ok")), _step("C", "c")]),
     "a step's own `where` needs the step on its own line"),
])
def test_a_tree_with_no_ds_spelling_is_refused(tree, message):
    """Each is a tree `dsc` never writes, and the text for it would not
    parse, or would parse as another tree."""
    with pytest.raises(ValueError, match=message):
        ds_ast.unparse(tree)


# -- a docstring's or label's raw content --------------------------------------

def _docstring_read(dsc, literal):
    """The docstring `dsc` reads from `literal` on a schema, or None where it
    refuses the program."""
    try:
        tree = ds_ast.parse(f"schema S:\n    {literal}\n    v: Int\n", dsc=dsc)
    except DSSyntaxError:
        return None
    return tree.body[0].docstring


def _documented(text):
    return Schema("S", docstring=text, slots=[Slot("v", "Int", False)])


@pytest.mark.parametrize("text", [
    'ends in an escaped quote \\"',
    'tab \\t, \\x41, \\u00e9 and \\U0001F600',
    'a "quote" inside',
    'a quote then a newline "\nand more',
    # `dsc` reads no docstring's escapes, so these read back as written.
    "an unknown escape \\q",
    "a short one \\x4",
    "no NUL \\x00",
    "an escaped backslash, then a quote \\\\\" inside",
])
def test_raw_content_with_a_spelling_reads_back_as_itself(dsc, text):
    """Escapes stay as written (the tree's raw content, rung A6): a `\\`
    takes the character after it, as the lexer finds the closing quotes.
    Only an unescaped quote or a newline needs the triple-quoted form."""
    written = ds_ast.unparse(_documented(text))
    assert ds_ast.parse(written, dsc=dsc).body[0].docstring == text, written


@pytest.mark.parametrize("text, why", [
    ('ends in a quote "', "an unescaped quote would close it"),
    ('ends in two quotes ""', "an unescaped quote would close it"),
    ('holds """ three', "an unescaped quote would close it"),
    ('an escaped backslash, then a quote last \\\\"',
     "an unescaped quote would close it"),
    ("ends in a backslash \\", "would escape the closing quote"),
])
def test_raw_content_with_no_spelling_is_refused(dsc, text, why):
    """Each is text no literal's content can be: `unparse` refuses it, and
    the spelling it would otherwise write, the text between triple quotes,
    is one `dsc` refuses or reads as other text."""
    with pytest.raises(ValueError, match=why):
        ds_ast.unparse(_documented(text))
    with pytest.raises(ValueError, match=why):
        ds_ast.unparse(ds_ast.UnitScalar("pct", "Float", text))
    assert _docstring_read(dsc, f'"""{text}"""') != text


def test_an_infinity_is_written_inf_and_a_nan_is_refused(dsc):
    """[LEXP.4.1]: `inf` is infinity, which `dsc` reads as a name; `nan` is
    not a usable value, so a NaN has no spelling."""
    assert ds_ast.unparse(Constant(math.inf)) == "inf"
    assert ds_ast.unparse(Constant(-math.inf)) == "-inf"
    assert ds_ast.unparse(Constant(math.inf, "1e400")) == "inf", \
        "Python reads 1e400 as infinity; DS refuses it ([LLEX.11.2.4])"
    assert ds_ast.dump(_const(dsc, "inf")) == "Name(id='inf')"
    assert ds_ast.dump(_const(dsc, "-inf")) == \
        "UnaryOp(op=USub(), operand=Name(id='inf'))"
    with pytest.raises(ValueError, match="`nan` is not a usable value"):
        ds_ast.unparse(Constant(math.nan))
