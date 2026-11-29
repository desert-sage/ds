# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Compile every `.ds` fixture with the Mercury `dsc`, at test time.

There are no committed `.dsc`, and `.dsc` is gitignored repo-wide, so the
corpus is whatever this checkout's compiler emits: both runtimes are tested
against what the compiler emits now, and a stored copy cannot diverge from the
compiler that has to load it.

THE COMPILER IS THE MERCURY `dsc`: `DS_MERCURY_DSC`, else the shared binary
the `mdsc-bin` step builds at `.build/mdsc/dsc_cli`.

THE CORPUS IS TWO POPULATIONS. Everything under `fixtures/` must compile
except the entries in `_EXPECTED_REJECT`, each declared with the code it must
be refused with. Compiling such a fixture is a validator that stopped
enforcing a clause, so it fails here. A fixture whose `use` line names a
capability this edition defers (`_DEFERRED_USE`, [LCAP.2.1.5]) is refused by
the same logic, with DS_VALIDATE_REALTIME_DEFERRED, and is matched by its
text, not by name. The run's last line gives the counts.

`-L .` IS DERIVED FROM THE SOURCE. The compiler's default search path is
empty, not the source's directory, so a fixture with an `import` fails with
DS_VALIDATE_UNKNOWN_LIBRARY without it, and adding it unconditionally would
change what a plain compile resolves. The shipped libraries need no `-L`:
`dsc` finds its own beside its binary ([RCLI.1.11]), so a fixture calling
`log2` imports the shipped `math` ([LIMP.3.3.4]) as an author's program does.
Naming `stdlib/` again by `-L` would put a second copy of each library on the
search path, which is [LIMP.3.1.3]'s ambiguity.

A FIXTURE WITH NO `use` LINE IS COMPILED AS THOUGH IT BEGAN WITH `use default`.
To `dsc` such a file is a library ([LDIA.2.10.1]) and a library given to build
is refused ([LDIA.2.10.8]), so the line is supplied here, on standard input,
with `--filename` keeping the name the diagnostics and the DsSource atom carry.
The fixtures are not rewritten. Positions in a refusal are one line later than
the file's for such a fixture.

EVERY REJECTION IS REPORTED, not only the first.

`--out DIR` IS THE CORPUS THE SUITES READ: the committed fixtures compiled into
DIR, sources left where they are, and then the artefact no compiler emits made
from one of them (`_CRAFTED`). The `mercury-runtime` gate and the runtime
differential both take it from here, so they cannot read two corpora.
"""
from __future__ import annotations

import os
import pathlib
import re
import subprocess
import sys

# `import` or `from ... import` at the head of a line. Deliberately not a full
# parse: this decides a search-path flag, and over-matching costs an unused
# `-L` on a file that has nothing to find.
_IMPORT = re.compile(r"^\s*(import|from)\b", re.MULTILINE)

# A `use` line: at column 0, as [LGRA.3.1] places it. A source without one is a
# library, and is compiled under `use default`.
_USE = re.compile(r"^use\b", re.MULTILINE)

# The negative fixtures, each with the code that is the reason it exists. The
# code is matched against the compiler's output, so a fixture refused for a NEW
# reason fails too -- rejection alone is not the property under test.
#
# Each carries something a ratified clause refuses: string `+` ([LEXP.7.1a]),
# the `series_min`/`series_max` declaration spelling, `persist:` and a call to
# `storage.hydrate_*`, which names no service. The realtime-contract probes
# (`81_capkeys`, `82`-`85`, `90`, `92`) are not here: each opens with
# `use … (realtime)`, so `_DEFERRED_USE` decides them first. `55_hydrate.ds`
# is also the source the Hydration decoder test splices into.
_EXPECTED_REJECT = {
    "55_hydrate.ds": "DS_VALIDATE_UNKNOWN_SERVICE",
    "111_persisted_series.ds": "DS_PARSE_GENERIC",
    "41_string_plus.ds": "DS_VALIDATE_BAD_OPERAND_TYPE",
    "probe_series_minmax_read.ds": "DS_VALIDATE_SERIES_AGG_NOT_SUPPORTED",
}

# A `use` line naming `realtime` or `constspace`, which [LCAP.2.1.5] refuses in
# this edition. Such a fixture stays in the corpus, and here it
# must be refused with this code: one rule rather than a list of names, so the
# refusal is pinned once per fixture and a new realtime fixture is covered
# without anyone adding it. Read off the text, as `_IMPORT` is, because the
# expectation must not come from the compiler under test. The same rule is
# `deferred_source` in `compiler/mercury/test/test_lower.m`.
_DEFERRED_USE = re.compile(r"^use\b.*\b(realtime|constspace)\b", re.MULTILINE)
_DEFERRED_CODE = "DS_VALIDATE_REALTIME_DEFERRED"

REPO = pathlib.Path(__file__).resolve().parents[2]
FIXTURES = REPO / "runtime" / "mercury" / "test" / "fixtures"

# The artefacts no compiler emits, each a compiled fixture with one edit made
# in place by the crafting tool: (fixture, the tool's edit).
#
# `47_emit_softfail`: `+` on two Strings, the halt latch's only route through a
# real artefact. The compiler refuses the `+` statically, so the source reads
# `i.txt` and this puts the `+` in (pattern 0 `In`, slot 1 `txt`).
#
# Realtime is deferred in this edition, so the compiler refuses
# `74_realtime.ds` and there is no realtime artefact to craft from.
_CRAFTED = (("47_emit_softfail.dsc", ["--plus-self", "0", "1"]),)


def as_program(text: str) -> str:
    """`text` as the corpus compiles it: a source with no `use` line is a
    library ([LDIA.2.10.1]), so it is given `use default` first (the module
    docstring). The one statement of that rule: scripts/release/js_dsc_build.py
    feeds both of its compilers through it."""
    return text if _USE.search(text) else "use default\n" + text


def expected_refusal(name: str, text: str) -> str | None:
    """The code the source `name` must be refused with, or None if it must
    compile: a deferred `use` line's, else its `_EXPECTED_REJECT` entry."""
    return (_DEFERRED_CODE if _DEFERRED_USE.search(text)
            else _EXPECTED_REJECT.get(name))


def _mercury_dsc() -> pathlib.Path:
    """`DS_MERCURY_DSC`, else the shared binary `mdsc-bin` builds."""
    named = os.environ.get("DS_MERCURY_DSC")
    return (pathlib.Path(named) if named
            else REPO / ".build" / "mdsc" / "dsc_cli").resolve()


def _compile_one(src: pathlib.Path, out: pathlib.Path | None = None,
                 extra: list[str] | None = None) -> tuple[int, str]:
    """Compile `src` into `out` (beside itself when None), returning its exit
    code and everything it printed. It runs in the source's directory either
    way, which is what `-L .` means. `extra` is passed to `dsc` after the
    arguments this derives."""
    text = src.read_text(encoding="utf-8")
    if _USE.search(text):
        argv = ["compile", src.name]
        stdin = None
    else:
        argv = ["compile", "-", "--filename", src.name]
        stdin = as_program(text)
    argv += ["-o", str(out / f"{src.stem}.dsc") if out else src.stem + ".dsc"]
    if _IMPORT.search(text):
        argv += ["-L", "."]
    argv += extra or []
    proc = subprocess.run([str(_mercury_dsc()), *argv], input=stdin,
                          capture_output=True, text=True, cwd=str(src.parent))
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def compile_all(fixtures: pathlib.Path, out: pathlib.Path | None = None) -> int:
    sources = sorted(fixtures.glob("*.ds"))
    if not sources:
        print(f"compile_corpus: no .ds under {fixtures}", file=sys.stderr)
        return 1

    # A manifest entry whose fixture is gone is a silent loss of coverage: the
    # count still adds up and nothing is refused any more.
    absent = sorted(set(_EXPECTED_REJECT) - {src.name for src in sources})
    if absent:
        print(f"compile_corpus: declared negative fixtures are missing: "
              f"{' '.join(absent)}", file=sys.stderr)
        return 1

    failed: list[str] = []
    compiled = rejected = 0
    for src in sources:
        rc, said = _compile_one(src, out)
        want = expected_refusal(src.name, src.read_text(encoding="utf-8"))

        if want is None:
            if rc == 0:
                compiled += 1
            else:
                failed.append(src.name)
                sys.stderr.write(said)
        elif rc == 0:
            failed.append(src.name)
            print(f"compile_corpus: {src.name} compiled; it is in the corpus "
                  f"to be refused with {want}", file=sys.stderr)
        elif want not in said:
            failed.append(src.name)
            print(f"compile_corpus: {src.name} was refused, but not with "
                  f"{want}", file=sys.stderr)
            sys.stderr.write(said)
        else:
            rejected += 1

    print(f"compile_corpus: {compiled} compiled, {rejected} refused as "
          f"declared, {len(sources)} in the corpus, by the Mercury dsc "
          f"({_mercury_dsc()})")
    if failed:
        print(f"compile_corpus: FAILED: {' '.join(failed)}", file=sys.stderr)
        return 1
    return 0


def craft(out: pathlib.Path) -> int:
    """Make `_CRAFTED` in `out`, each over its own compiled fixture.

    The crafting tool reads this tree's pyds protobuf classes, so PYTHONPATH
    is cleared: under build-unit it carries the harness's pinned release DS,
    whose pyds would shadow this tree's. Only CI's corpus runs craft: the
    release reads this module for `as_program` alone."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    tool = REPO / "scripts" / "private" / "mercury" / "craft_dsc.py"
    for name, edit in _CRAFTED:
        artefact = str(out / name)
        rc = subprocess.run([sys.executable, str(tool), artefact, artefact,
                             *edit], env=env).returncode
        if rc:
            print(f"compile_corpus: craft_dsc.py {' '.join(edit)} failed on "
                  f"{name} (exit {rc})", file=sys.stderr)
            return 1
    return 0


def _dsc_is_runnable() -> bool:
    """Refuse a compiler binary that is not an executable file.

    A missing binary would make every fixture "refused", and the negative
    table would then pass its entries -- a run that measured nothing and
    reported most of a corpus as failing for a reason no fixture has.
    """
    dsc = _mercury_dsc()
    if dsc.is_file() and os.access(dsc, os.X_OK):
        return True
    print(f"compile_corpus: the Mercury dsc {dsc} is not an executable file "
          f"-- refusing (set DS_MERCURY_DSC, or build it with the mdsc-bin "
          f"step)", file=sys.stderr)
    return False


if __name__ == "__main__":
    if not _dsc_is_runnable():
        sys.exit(2)

    # `--one <file.ds> [<dsc argument>...]`: compile ONE source beside itself,
    # with no negative table, for a caller that generates its own programs and
    # needs this checkout's compiler, or compiles one fixture as this corpus
    # does. The arguments after the source go to `dsc` as they are
    # (`-d <dialect.yaml>`).
    if len(sys.argv) >= 3 and sys.argv[1] == "--one":
        src = pathlib.Path(sys.argv[2]).resolve()
        os.chdir(src.parent)
        rc, out = _compile_one(src, extra=sys.argv[3:])
        sys.stdout.write(out)
        sys.exit(rc)

    # `--out <dir> [--no-craft]`: the committed fixtures compiled into `dir`,
    # then crafted. `--no-craft` leaves `_CRAFTED` to a caller whose process
    # has no pyds of this tree to craft with, and crafts elsewhere.
    if (len(sys.argv) in (3, 4) and sys.argv[1] == "--out"
            and sys.argv[3:] in ([], ["--no-craft"])):
        into = pathlib.Path(sys.argv[2]).resolve()
        into.mkdir(parents=True, exist_ok=True)
        rc = compile_all(FIXTURES, into)
        sys.exit(rc or (0 if sys.argv[3:] else craft(into)))

    # cwd is the fixtures directory: `-o` is relative, and `-L .` means it.
    here = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    os.chdir(here)
    sys.exit(compile_all(here))
