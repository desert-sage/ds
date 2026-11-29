#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Generate the libds cold-start Makefile from `libds.build`.

    scripts/release/gen_libds_makefile.py [--root DIR] [--target NAME] [-o FILE] [--check]

**This is not a build-unit output mode and must not become one.** It is one
program that emits one Makefile: the archive a machine with no DS toolchain
needs before it can have one. A general Make backend would have to answer for
placement, builtins, variants and every graph in the tree; this answers for
`libds.build` and refuses everything else it meets.

The graph is the only statement of what the archive is. Every flag reaches the
recipe by being read out of the graph, so the compile options exist once, in
`libds.build`, and this file restates none of them.

## Why generation and use happen at different moments

build-unit is a DS program: the buildfile is compiled by `ds_compiler` and run
in a `pyds` engine, and `pyds` links `libds.a` statically. Reading the graph
therefore requires the archive the cold start exists to produce. So this runs
where build-unit already works, and its output is consumed later by a machine
that has nothing. `--check` regenerates and diffs, which is what keeps a
committed artifact honest.

## How far build-unit is driven

To the closure, and not one step further. The graph alone is not enough: a
recipe's `{inputs}` and `{objs}` resolve through `Product` facts, which do not
exist until the closure hashes the leaves. Nothing is scheduled and nothing is
dispatched — no `BuildRequested` is ever asserted, so no step can run.

## What becomes a prerequisite

A consumed product whose resolved path lies under the build root. A step's tool
is a product too, and `cc` resolves to wherever the generating machine keeps its
compiler; writing that path into a prerequisite list would bake this machine's
toolchain into the bootstrap for every other machine. Tools are dropped from the
prerequisites and survive where they belong, as the command the recipe runs.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "build_unit"))

from build_unit import effects                                    # noqa: E402
from build_unit.cli import (DIALECT, DIALECT_FILE, DSC_DIR,       # noqa: E402
                            RULES_DIR, STATE_DIR, _expand_legacy,
                            _hash_leaves)
from build_unit.closure import demand                             # noqa: E402
from build_unit.effects import builtin_registry, materialize, variant_tag  # noqa: E402
from build_unit.loader import BuildFileError, compile_file        # noqa: E402
from build_unit.session import Session                            # noqa: E402

# The GRAPH's root, which is not where the projected Makefile lives. libds.build
# sits at the repository root, so every pathname it carries is relative
# to that — while the Makefile stays in runtime/src/libds, beside the sources,
# because its recipes run there (see below). `_here` is the whole of the
# difference: each pathname is rewritten for the directory its step runs in,
# which is what build-unit itself does for a recipe's argv.
DEFAULT_ROOT = "."
DEFAULT_BUILDFILE = "libds.build"
DEFAULT_TARGET = "runtime/src/libds/libds.a"
# Beside the graph it is projected from, because that is the directory its
# recipes run in: they say `-I../../include` and `../../../proto/`.
DEFAULT_OUT = "runtime/src/libds/Makefile"

# Knob defaults a Makefile derives rather than copies from the graph. Paths are
# relative to DEFAULT_OUT's directory, which is where the recipes already run.
DERIVED_DEFAULTS = {
    "version": ("$(or $(shell python3 ../../../scripts/build/ds-version.py ../../.. 2>/dev/null),"
                "$(shell cat ../../../VERSION 2>/dev/null))"),
}

# The file whose time moves when $(VERSION) does (`emit`).
VERSION_STAMP = "version.stamp"


class Refused(SystemExit):
    """The graph contains something a Makefile cannot honestly express."""

    def __init__(self, message: str) -> None:
        super().__init__(f"gen_libds_makefile: {message}")


def _cpus() -> int:
    return os.cpu_count() or 1


def load(root: Path, buildfile: Path, target: str | list[str], params: dict[str, str],
         products: bool = True):
    """Drive build-unit to the closure of `target`, one product or a list of
    them (the Mercury projection asks for several). Returns (session,
    demand).

    The sequence is the engine's own: seed `Graph`, pump, expand the globs, pump
    again — then walk backwards from the target and hash what it needs. The
    registry is built with no cache and `dry_run=True` because neither a warm
    entry nor a real `exec.run` has anything to offer a run that will not
    schedule; the flags keep the handlers from reaching for either.
    """
    try:
        compiled = compile_file(buildfile, dialect_name=DIALECT,
                                dialect_file=DIALECT_FILE,
                                search_paths=[root, RULES_DIR],
                                label=buildfile.name,
                                cache_dir=root / STATE_DIR / DSC_DIR)
    except BuildFileError as e:
        print(f"gen_libds_makefile: {e.label} did not compile:\n", file=sys.stderr)
        print(e.report, file=sys.stderr)
        raise SystemExit(1) from None

    import pyds
    eng = pyds.Engine()
    eng.load_dsc(compiled.dsc)
    session = Session(eng, builtin_registry(root=root, cache=None, dry_run=True),
                      jobs=1)
    session.attach()
    session.registry.verify(compiled.services)
    # Every assert below goes through the session's engine, as build-unit's own
    # `_graph_of` does: it resolves the harness's names (`Graph`) to the
    # program's own (`scheduler.Graph`, [LIMP.13]), which the raw engine refuses.
    eng = session.engine

    for name, value in params.items():
        eng.assert_("Parameter", name=name, val=value)
    eng.assert_("Variant", id="variant", tag=variant_tag(params))
    eng.assert_("Graph", id="graph")
    eng.pump()
    _expand_legacy(session, eng)
    session.drain()
    eng.pump()

    targets = [target] if isinstance(target, str) else list(target)
    produced = {o.name for o in session.tape["Output"]}
    for t in targets:
        if t not in produced:
            raise Refused(f"{t} is not produced by {buildfile.name} — it "
                          f"builds {len(produced)} products, and this is not one")

    need = demand(session.tape, targets)
    if not products:
        # A probe asking only what the graph's SHAPE is. Products exist to
        # resolve `{inputs}` and `{objs}` in a recipe, and hashing nine hundred
        # leaves to answer a question about step ids is the slowest possible way
        # not to use the answer.
        return session, need
    for leaf, path, digest in _hash_leaves(sorted(need.leaves), root, _cpus()):
        if digest is None:
            eng.assert_("Unsatisfiable", name=leaf)
            continue
        eng.assert_("Product", name=leaf, pathname=str(path), digest=digest)
    eng.pump()
    return session, need


def refuse_the_inexpressible(tape, steps, placed_ok: bool = False) -> None:
    """The three shapes that would produce a Makefile which lies.

    None of them occur in `libds.build`, and that is the point: this fires the
    moment somebody gives the bootstrap graph a capability the bootstrap cannot
    have, rather than emitting something that looks runnable and is not.

    `placed_ok` lets a projection whose own prerequisites name the toolchain a
    placed step needs take that step anyway (`gen_mercury_makefile`): Make runs
    every recipe on the machine it runs on, which that projection says to
    equip. libds's bootstrap never does, so it is False there.
    """
    placed, builtin, stamped = [], [], []
    for sid in sorted(steps):
        s = tape["Step"].one(id=sid)
        if s is None:
            continue
        if (s.slots.get("require") or "").strip():
            placed.append(sid)
        if (s.slots.get("tool") or "").startswith(effects.BUILTIN_PREFIX):
            builtin.append(sid)
        if tape["Stamp"].one(step=sid) is not None:
            stamped.append(sid)

    if placed and not placed_ok:
        raise Refused(
            f"these steps are placed on another host with `require:` and Make "
            f"has no such notion: {', '.join(placed)}")
    if builtin:
        raise Refused(
            f"these steps run a build-unit builtin, which is not a command a "
            f"shell can invoke: {', '.join(builtin)}")
    if stamped:
        raise Refused(
            f"these steps produce a stamp rather than a file, so nothing they "
            f"claim to make would ever appear: {', '.join(stamped)}")


# Where the projected Makefile lives, relative to the graph's root. Every target
# and prerequisite in it is spelled from HERE — one directory for the whole file,
# because that is what `make -C runtime/src/libds` gives every rule.
MAKEFILE_DIR = "runtime/src/libds"


def _here(path: str) -> str:
    """A root-relative pathname as the MAKEFILE's directory sees it.

    Products are named relative to the graph root
    (`runtime/src/libds/builtins.o`); the Makefile is read from that
    directory and says `builtins.o`.
    `effects.from_workdir` is the same function build-unit uses on an argv, so
    the two cannot drift.
    """
    return effects.from_workdir(path, MAKEFILE_DIR)


def _cd_prefix(tape, sid: str) -> str:
    """`cd <dir> && ` when the step does not run where the Makefile is.

    Almost every step in the archive's closure runs in `runtime/src/libds`,
    which is where the Makefile is, and gets no prefix. The protoc-c steps run
    at the root — their inputs are `.proto` files outside this directory, and
    naming them from here would have meant absolute paths in the graph (see
    libds.build's note on those steps). A rule whose recipe changes
    directory is the honest projection of a step whose workdir differs; the
    targets stay spelled from the Makefile's directory either way.
    """
    wd = effects.workdir(tape, sid)
    return "" if wd == MAKEFILE_DIR else f"cd {effects.from_workdir(wd or '.', MAKEFILE_DIR)} && "


def prerequisites(tape, sid: str, root: Path) -> list[str]:
    """The consumed products of `sid` that are files, as paths Make can follow.

    A step's tool is a consumed product too, and `cc` resolves to wherever the
    GENERATING machine keeps its compiler. Writing that into a prerequisite list
    would carry one machine's `/usr/bin/cc` to every machine that reads the
    Makefile, so tools are dropped here and survive where they belong — in the
    recipe, as the command it runs.

    Files and tools are told apart the way `effects.resolve` tells them apart,
    and not by asking whether the resolved path is under the build root: the
    protos live at `../../../proto/`, which is outside it, and dropping them
    would leave the generated bindings with no stated dependency on the files
    they are generated from.
    """
    out = []
    for c in tape["Consumes"].where(step=sid):
        name = c.slots.get("product") or ""
        if not name:
            continue
        o = tape["Output"].one(name=name)
        if o is not None:
            out.append(_here(o.slots.get("pathname") or o.name))
            continue
        if os.sep in name or name.startswith("."):
            # Path-like: a source. Root-relative as every Product name is, so it
            # gets the same rewrite as an Output pathname.
            out.append(_here(name))
            continue
        p = tape["Product"].one(name=name)         # bare: a local file beats $PATH
        rel = _under_root(p.slots.get("pathname") or "", root) if p else None
        if rel is not None:
            out.append(_here(rel))
    return sorted(dict.fromkeys(out))


def _under_root(path: str, root: Path) -> str | None:
    """`path` relative to the root, or None when it lies outside it."""
    if not path:
        return None
    try:
        rel = os.path.relpath(path, root)
    except ValueError:
        return None
    return None if rel.startswith(os.pardir) else rel


def recipes(session, steps) -> dict[str, str]:
    """Each step's materialized command line, keyed by step id."""
    out = {}
    for sid in sorted(steps):
        s = session.tape["Step"].one(id=sid)
        if s is not None:
            out[sid] = materialize(s.slots.get("argv") or "", session, sid)
    return out


def knob_rows(tape) -> dict[str, tuple[str, str, str]]:
    """The graph's own knobs: name -> (default, prefix, suffix)."""
    return {p.slots.get("name") or "": (p.slots.get("val") or "",
                                        p.slots.get("prefix") or "",
                                        p.slots.get("suffix") or "")
            for p in tape["ParamDefault"] if p.slots.get("name")}


def sentinel(name: str) -> str:
    return f"@@DS_KNOB_{name.upper()}@@"


def makevar(name: str) -> str:
    return name.upper()


def for_shell(text: str) -> str:
    """Graph text, made safe for Make without being reinterpreted.

    THE QUOTING IS ALREADY RIGHT AND MUST BE LEFT ALONE. build-unit hands a
    step's argv to `shlex.split`, which is POSIX shell word-splitting, and a Make
    recipe goes to `/bin/sh`, which is the same rules — so text written to
    survive one survives the other unchanged, and re-escaping it here would
    double every backslash the buildfile already put in.

    That equivalence is what keeps this a projection rather than an improvement
    on one. When `libds.build` got the version quoting wrong, the graph failed to
    compile and so did the Makefile; a version that quietly fixed it in passing
    would have left the graph broken and hidden it.

    `$` is the exception, and it is Make's alone: a literal `$` in a command is
    `$$` in a recipe. Applied BEFORE the Make variables go in, since `$(CC)` is
    ours and has to stay live.
    """
    return text.replace("$", "$$")


def apply_knobs(recipe: str, knobs, substitutable) -> str:
    """Turn each knob's sentinel into the Make variable that carries it.

    A knob with a prefix is wrapped rather than substituted. `alloc_mode` and
    `version` are spliced as prefix+value+suffix ONLY when the value is
    non-empty, and both default to empty — so a bare `$(ALLOC_MODE)` would make
    `-DDS_ALLOC_MODE=` permanent and turn an undefined macro into a defined
    empty one, in every compile. `$(if …)` reproduces the graph's own condition.
    """
    for name in sorted(substitutable):
        _, prefix, suffix = knobs[name]
        var, sen = makevar(name), sentinel(name)
        if prefix or suffix:
            # The sentinel is bare in the materialized text, but the prefix and
            # suffix around it came from the graph and were escaped with it.
            pre, suf = for_shell(prefix), for_shell(suffix)
            recipe = recipe.replace(pre + sen + suf,
                                    f"$(if $({var}),{pre}$({var}){suf})")
        recipe = recipe.replace(sen, f"$({var})")
    return recipe


def knob_block(knobs, substitutable) -> list[str]:
    """The variable definitions, defaulted from the graph and overridable.

    `?=` IS WRONG HERE and silently so: `CC`, `CXX`, `LD` and `AR` are Make
    built-ins with values already, so `?=` would never fire and the compiler
    would quietly be Make's `cc` rather than the graph's `gcc`. Assigning when
    the origin is `default` or `undefined` sets exactly the ones nobody chose,
    and leaves anything from the command line or the environment alone.

    `version` IS THE ONE DEFAULT NOT TAKEN FROM THE GRAPH. The
    graph defaults it to empty because build-unit is always handed `-D version`;
    this Makefile is what someone builds `ds-src-<v>.tar.gz` with, and nobody
    hands them one. Empty leaves DS_LIBDS_VERSION at "0.0.0+dev", and since
    [LDET.1.10] that runtime refuses every artefact the same release's compiler
    writes. So the default is the one derivation, `ds-version.py` (the bare
    VERSION in a tarball with no git, VERSION + sha in a checkout), falling back
    to reading VERSION when python3 is absent. A tree with no VERSION still
    gets the sentinel, which is what it is for. `:=` so it runs once.
    """
    lines = [
        "# The knobs libds.build declares, with its own defaults. Override on",
        "# the command line (make CC=aarch64-linux-gnu-gcc AR=aarch64-linux-gnu-ar)",
        "# or in the environment; either wins over what is written here.",
    ]
    for name in sorted(substitutable):
        value = knobs[name][0]
        var = makevar(name)
        lines.append(f"ifeq ($(filter-out default undefined,$(origin {var})),)")
        if not value and name in DERIVED_DEFAULTS:
            lines.append(f"{var} := {DERIVED_DEFAULTS[name]}")
        else:
            lines.append(f"{var} = {value}")
        lines.append("endif")
    lines.append("")
    return lines


def regen_command(args) -> str:
    """The command that reproduces this file, built from what actually shapes
    it — never from the raw argv, which would let `--check` record a different
    header than the run it is checking and report a diff on every invocation."""
    cmd = ["scripts/release/gen_libds_makefile.py"]
    if args.root != DEFAULT_ROOT:
        cmd += ["--root", args.root]
    if args.buildfile != DEFAULT_BUILDFILE:
        cmd += ["--buildfile", args.buildfile]
    if args.target != DEFAULT_TARGET:
        cmd += ["--target", args.target]
    for name, value in sorted(dict(s.partition("=")[::2] for s in args.params).items()):
        cmd += ["-D", f"{name}={value}"]
    if args.out != DEFAULT_OUT:
        cmd += ["-o", args.out]
    return " ".join(cmd)


def emit(session, need, target: str, root: Path, command: str,
         knobs, substitutable) -> str:
    """The Makefile: one rule per needed step, deepest first."""
    tape = session.tape
    refuse_the_inexpressible(tape, need.steps)

    order = sorted(need.steps, key=lambda s: (-need.depth.get(s, 0), s))
    lines = [
        "# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors",
        "# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later",
        "# GENERATED FROM libds.build. DO NOT EDIT.",
        "#",
        "# Regenerate with:",
        f"#     {command}",
        "#",
        "# Every option here is read out of the graph. Change one by editing",
        "# libds.build and regenerating; an edit made here is erased by the",
        "# freshness check.",
        "#",
        "# Run it from this directory. The recipes say `-I../../include` and",
        "# `../../../proto/`.",
        "",
    ]
    lines += knob_block(knobs, substitutable)
    # The default goal is spelled the way the Makefile's own directory sees it
    # (`libds.a`), not the way the graph names the Product
    # (`runtime/src/libds/libds.a`).
    lines += [".PHONY: all clean FORCE", f"all: {_here(target)}", ""]
    # VERSION REACHES A COMPILE ONLY ON ITS COMMAND LINE, and Make rebuilds by
    # file times, so without a stamp `make VERSION=x` after a build would
    # rebuild nothing and keep the old version. Every object whose recipe carries
    # $(VERSION) depends on version.stamp, which FORCE runs every time and
    # which is rewritten only when $(VERSION) differs from what it holds: its
    # time moves exactly when the version does. printf and cmp, so it runs on
    # the macOS make 3.81 the rule above was kept portable for.
    lines += [
        f"{VERSION_STAMP}: FORCE",
        "\t@printf '%s\\n' '$(VERSION)' | cmp -s - $@ || "
        "printf '%s\\n' '$(VERSION)' > $@",
        "",
        "FORCE:",
        "",
    ]
    made: list[str] = [VERSION_STAMP]

    for sid in order:
        s = tape["Step"].one(id=sid)
        if s is None:
            continue
        outputs = sorted(_here(o.slots.get("pathname") or o.name)
                         for o in tape["Output"].where(step=sid))
        if not outputs:
            continue
        recipe = _cd_prefix(tape, sid) + apply_knobs(
            for_shell(materialize(s.slots.get("argv") or "", session, sid)),
            knobs, substitutable)
        # A knob reaches a prerequisite as it reaches a recipe: `u128_src` is a
        # directory every wide CORE-MATH compile reads from, so its sources are
        # `../../../$(U128_SRC)/...`. Make expands a variable in a prerequisite
        # list as it reads the rule, after the knob block has set it.
        reqs = [apply_knobs(r, knobs, substitutable)
                for r in prerequisites(tape, sid, root)]
        if "$(VERSION)" in recipe:
            reqs = [*reqs, VERSION_STAMP]
        made += outputs

        # ONE STEP PRODUCING MANY FILES IS NOT ONE MAKE RULE WITH MANY TARGETS.
        # An explicit rule with N targets is N rules that each run the whole
        # recipe, so a single protoc-c invocation over thirty files becomes
        # thirty invocations — and under `-j`, thirty writers racing on the same
        # thirty outputs.
        #
        # The first output carries the recipe and the rest depend on it, which is
        # the portable spelling. Make 4.3's grouped-target `&:` says this
        # directly and says it better, and is not available: /usr/bin/make on
        # macOS is 3.81, and a porting path that cannot be run on the platform
        # being ported from is not one.
        head, rest = outputs[0], outputs[1:]
        lines.append(f"{head}:" + (f" {' '.join(reqs)}" if reqs else ""))
        lines.append(f"\t{recipe}")
        if rest:
            lines.append("")
            lines.append(f"{' '.join(rest)}: {head}")
        lines.append("")

    # `clean` removes what this Makefile makes and nothing else: every rule's
    # outputs and the stamp, named, never a glob.
    lines += ["clean:", f"\trm -f {' '.join(made)}", ""]
    text = "\n".join(lines)
    # A sentinel left anywhere is a knob some line did not substitute: a path
    # no file has, or a flag no compiler takes. Refused here, since `--check`
    # compares this text with itself and a release build's make-only part is
    # the first thing that would run it.
    if left := sorted(set(re.findall(r"@@DS_KNOB_[A-Z0-9_]+@@", text))):
        raise Refused(f"the Makefile still names {', '.join(left)}: a knob "
                      f"reached a line apply_knobs was not given")
    return text


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="gen_libds_makefile",
        description="Emit the libds cold-start Makefile from libds.build.")
    p.add_argument("--root", default=DEFAULT_ROOT,
                   help=f"the build root (default: {DEFAULT_ROOT})")
    p.add_argument("--buildfile", default=DEFAULT_BUILDFILE,
                   help=f"buildfile within the root (default: {DEFAULT_BUILDFILE})")
    p.add_argument("--target", default=DEFAULT_TARGET,
                   help=f"the product to project (default: {DEFAULT_TARGET})")
    p.add_argument("-D", dest="params", action="append", default=[],
                   metavar="NAME=VALUE",
                   help="a graph parameter, exactly as `build -D` takes it")
    p.add_argument("-o", "--out", default=DEFAULT_OUT,
                   help=f"write here (default: {DEFAULT_OUT}; `-` for stdout)")
    p.add_argument("--check", action="store_true",
                   help="regenerate and exit non-zero if -o differs, naming the "
                        "command that fixes it")
    args = p.parse_args(argv)

    root = Path(args.root).resolve()
    buildfile = root / args.buildfile
    if not buildfile.is_file():
        raise Refused(f"no {args.buildfile} in {root}")
    if args.check and args.out == "-":
        raise Refused("--check needs -o: there is nothing to compare stdout against")

    params = dict(s.partition("=")[::2] for s in args.params)

    # THE KNOBS ARE FOUND, NOT LISTED. Driving once with the graph's own
    # defaults says which knobs exist and what they default to; driving again
    # with a unique sentinel for each says which of them reach a recipe as TEXT.
    #
    # That second question is the one that matters, because not every knob is a
    # flag. `re2` SELECTS A SOURCE FILE — the rules join on `r2.val == "re2"`
    # against a stub alternative — so a Make variable there would match neither
    # branch and silently drop a compile unit from the archive. Its sentinel
    # never appears in a recipe, which is exactly how it is told apart from
    # `cc`, and the step-set comparison below is what catches the case this
    # reasoning has not anticipated.
    plain, plain_need = load(root, buildfile, args.target, params, products=False)
    knobs = {k: v for k, v in knob_rows(plain.tape).items() if k not in params}
    steps_default = set(plain_need.steps)

    # ONE KNOB AT A TIME. A knob that steers the graph hides every knob
    # downstream of it: sentinelling `re2` selects neither the RE2 source nor
    # the stub, so the C++ compile unit vanishes and with it every trace of
    # `cxx` — which then looks like a knob this Makefile has no use for.
    # Probing them together reported exactly that, and the archive still came
    # out byte-identical, because a knob left unsubstituted is simply spelled
    # out in the recipe. Equivalence cannot see a missing knob.
    structural = set()
    for name in sorted(knobs):
        _, probe_need = load(root, buildfile, args.target,
                             {**params, name: sentinel(name)}, products=False)
        if set(probe_need.steps) != steps_default:
            structural.add(name)

    carried = {k: sentinel(k) for k in knobs if k not in structural}
    session, need = load(root, buildfile, args.target, {**params, **carried})
    if set(need.steps) != steps_default:
        raise Refused(
            "the knobs change the graph in combination though none does alone: "
            f"{', '.join(sorted(carried))}")

    # A knob can be harmless and still never reach THIS target: one consumed
    # only by a step libds.a does not need. It gets no Make variable, because
    # one that steered nothing would be a lie.
    seen = "\n".join(recipes(session, need.steps).values())
    substitutable = {k for k in carried if sentinel(k) in seen}
    for name in sorted(structural):
        print(f"{name}: selects rather than configures — left at "
              f"{knobs[name][0]!r}", file=sys.stderr)

    text = emit(session, need, args.target, root, regen_command(args),
                knobs, substitutable)

    if args.check:
        have = Path(args.out).read_text(encoding="utf-8") if Path(args.out).is_file() else None
        if have == text:
            print(f"{args.out} is current with {args.buildfile}")
            return 0
        what = "differs from" if have is not None else "is missing beside"
        print(f"{args.out} {what} the graph. Regenerate:\n"
              f"    {regen_command(args)}", file=sys.stderr)
        return 1

    if args.out == "-":
        sys.stdout.write(text)
    else:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"wrote {args.out}: {len(need.steps)} steps from {args.buildfile}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
