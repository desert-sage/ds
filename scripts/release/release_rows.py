# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Which hosts a release row's tarball step can be placed on.

Read from the two files that decide it and from nothing else: the step's
`require` in runtime/docker/release.build, matched against build.ini [caps].
A host is eligible when one of its [caps] targets carries every token the step
requires, which is build-unit's own placement rule (`running/remote.md`,
*Placement*).

scripts/release/release_coord.py reads it to build one row's images, on that
row's hosts, for a `--gate` run, and a coordinator check's images on the hosts
its steps use.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402


def caps(text: str) -> list[tuple[str, set[str]]]:
    """[(target, tokens)] for every build.ini [caps] row, `#` comments dropped."""
    out: list[tuple[str, set[str]]] = []
    section = ""
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
        elif section == "caps" and "=" in line:
            target, tokens = line.split("=", 1)
            out.append((target.strip(), set(tokens.split())))
    return out


def _table_rows(blocks: list[str], name: str) -> list[dict[str, str]]:
    """The rows of `table <name>`, each a {column: value}; none if it has no table."""
    for block in blocks:
        if block.split("\n", 1)[0].split() == ["table", name]:
            lines = [[cell.strip('"') for cell in re.findall(r'"[^"]*"|\S+', line)]
                     for line in block.splitlines()[1:]
                     if line.strip() and not line.lstrip().startswith("#")]
            columns = [c.split(":", 1)[0] for c in lines[0]]
            return [dict(zip(columns, row)) for row in lines[1:]]
    return []


def _steps_of_each(blocks: list[str]) -> list[str]:
    """One text per row per step of each unconditional `each TABLE var` block.

    A block with `when`, `unless`, `where` or `with` selects rows this does not
    evaluate, so it is left out rather than read as every row.
    """
    out: list[str] = []
    for block in blocks:
        head = re.fullmatch(r"each (\w+) (\w+)\s*", block.split("\n", 1)[0])
        if not head or re.search(r"^\s+with\s", block, re.M):
            continue
        steps = re.split(r"\n(?=\s+step\s)", block)[1:]
        for row in _table_rows(blocks, head.group(1)):
            for step in steps:
                for column, value in row.items():
                    step = step.replace(f"{{{head.group(2)}.{column}}}", value)
                out.append(step)
    return out


def require_of_step_making(text: str, made: str, coordinator: bool = False) -> set[str]:
    """The `require` tokens of the one step whose `makes` is `made`.

    A top-level step, or one row of an unconditional `each TABLE var` block's
    step (a row's `-backend` step), with the row's values in place.

    `made` is the Output as release.build writes it, `{version}` and all, or
    the name a named Output gives it (`makes  lexer-wheel = dist/...`), which
    is what build-unit takes as the target for one. ValueError unless exactly
    one step makes it and that step declares a require: a row read from nothing
    would place nowhere and say nothing. With COORDINATOR, a step that declares
    none is the coordinator's, as build-unit places it, and its require is the
    empty set: for a caller that places such a step there itself.
    """
    blocks = re.split(r"\n(?=\S)", text)
    # `made` is the line's named Output, or one of the outputs the line lists
    # (a step may make its stamp and a record beside it).
    named = re.compile(rf"^\s+makes\s+{re.escape(made)}\s*=\s*\S+\s*$", re.M)
    listed = re.compile(r"^\s+makes\s+(?P<outputs>[^=\n]+?)\s*$", re.M)

    def makes(step: str) -> bool:
        return bool(named.search(step)) or any(
            made in m.group("outputs").split() for m in listed.finditer(step))

    steps = [b for b in blocks if b.startswith("step ")] + _steps_of_each(blocks)
    hits = [s for s in steps if makes(s)]
    if len(hits) != 1:
        raise ValueError(f"{len(hits)} top-level steps make {made}; a row is read "
                         f"from exactly one")
    req = re.search(r"^\s+require\s+(.+)$", hits[0], re.M)
    if not req and coordinator:
        return set()
    if not req:
        raise ValueError(f"the step making {made} declares no require")
    return set(req.group(1).split())


def hosts_for(require: set[str], caps: list[tuple[str, set[str]]]) -> set[str]:
    """The ssh aliases with a [caps] target carrying every token of `require`."""
    return {target.split("|", 1)[0] for target, have in caps if require <= have}


def hosts_used(requires: list[set[str]], caps: list[tuple[str, set[str]]]) -> set[str]:
    """Every host some step's `require` can be placed on. An empty `require` runs
    on the coordinator and needs no host. ValueError names a `require` no host
    carries: that step would fail as Unplaceable, after the fleet was reached."""
    used: set[str] = set()
    for require in requires:
        if not require:
            continue
        hosts = hosts_for(require, caps)
        if not hosts:
            raise ValueError(f"no [caps] row carries every token of "
                             f"`{' '.join(sorted(require))}`")
        used |= hosts
    return used


def step_requires(buildfile: str, targets: list[str], params: dict[str, str]) -> list[set[str]]:
    """The `require` of every step in `targets`' closure, read from the graph."""
    import gen_libds_makefile as gml                    # needs build-unit
    root = Path(__file__).resolve().parents[2]
    session, need = gml.load(root, root / buildfile, targets, params, products=False)
    steps = (session.tape["Step"].one(id=sid) for sid in sorted(need.steps))
    return [set((s.slots.get("require") or "").split()) for s in steps if s is not None]


def main(argv: list[str]) -> int:
    """`requires --buildfile F [-D NAME=VALUE]... TARGET...`: the closure's
    `require`s as JSON. A command because it needs build-unit, which only the
    harness's interpreter has."""
    ap = argparse.ArgumentParser(prog="release_rows")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("requires")
    r.add_argument("--buildfile", required=True)
    r.add_argument("-D", dest="params", action="append", default=[], metavar="NAME=VALUE")
    r.add_argument("targets", nargs="+", metavar="TARGET")
    a = ap.parse_args(argv)
    params = dict(kv.split("=", 1) for kv in a.params)
    print(json.dumps([sorted(x) for x in step_requires(a.buildfile, a.targets, params)]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
