#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""What PyPI and npm show of a DS package, held before anything is signed.

    python3 scripts/release/package_metadata.py wheel --dist D --version V [--plat P] --stamp S

PyPI builds a project's page from the metadata inside the file it was sent,
and npm from the package.json inside the tarball; a version once published
keeps both. So the release refuses, before `src-bundle` and so before
SHA256SUMS, a package that does not carry:

* its links: the project's site, its source and its issue tracker (`URLS`),
  and for a wheel, where its reference is (`DOCUMENTATION`);
* the project's licence as an SPDX expression (`LICENSE`), and for a wheel
  the licence's text inside it, at `<dist-info>/licenses/<License-File>`;
* a summary that means something to a reader of the page: none, or one
  citing a clause ID, is refused;
* for a wheel, a long description, which PyPI renders as the page.

`wheel` checks the one wheel of `--dist` at `--version` (and `--plat`) in
`dist/`, refusing none or several, and writes `--stamp` when it passes.
`npm_problems` holds an npm package to the same links and licence;
scripts/release/ds_tools_build.py calls it before each install test.
"""
from __future__ import annotations

import argparse
import email.parser
import email.policy
import json
import re
import sys
import tarfile
import zipfile
from pathlib import Path

SITE = "https://ds-lang.org"
SOURCE = "https://github.com/desert-sage/ds"
ISSUES = f"{SOURCE}/issues"
LICENSE = "BSD-4-Clause OR AGPL-3.0-or-later"

# A wheel's Project-URL labels, the ones PyPI gives an icon.
URLS = {"Homepage": SITE, "Source": SOURCE, "Issues": ISSUES}

# Each wheel's Documentation link: the reference that documents it.
DOCUMENTATION = {
    "ds_lang": "https://ds-lang.org/docs/latest/bindings/index.html",
    "ds_lang_lexer": "https://ds-lang.org/docs/latest/bindings/ds_lexer/ds_lexer.html",
    "ds_lang_ast": "https://ds-lang.org/docs/latest/bindings/ds_ast/ds_ast.html",
}

# npm's `repository`: the form `npm pkg fix` writes for a GitHub source.
NPM_REPOSITORY = f"git+{SOURCE}.git"

# A clause ID as the specification writes one: LLEX.9.6, RDSC.4a.9.5.
CLAUSE = re.compile(r"\b[A-Z]{3,5}\.\d+[a-z]?(?:\.\d+[a-z]?)*\b")


def wheel_problems(path: Path, dist: str) -> list[str]:
    """What `path`, a wheel of `dist`, lacks of what its PyPI page shows."""
    if dist not in DOCUMENTATION:
        return [f"{path.name}: {dist} is a distribution this check does not know; "
                "name its Documentation link in DOCUMENTATION"]
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        metas = [n for n in names if n.count("/") == 1 and n.endswith(".dist-info/METADATA")]
        if len(metas) != 1:
            return [f"{path.name}: {len(metas)} .dist-info/METADATA files, not one"]
        info = metas[0].rsplit("/", 1)[0]
        meta = email.parser.BytesParser(policy=email.policy.compat32).parsebytes(z.read(metas[0]))

    problems: list[str] = []
    urls: dict[str, str] = {}
    for v in meta.get_all("Project-URL") or []:
        label, _, url = str(v).partition(",")
        urls[label.strip()] = url.strip()
    want = dict(URLS)
    want["Documentation"] = DOCUMENTATION[dist]
    for label, url in want.items():
        if urls.get(label) != url:
            problems.append(f"Project-URL {label} is {urls.get(label)!r}, not {url!r}")

    if meta.get("License-Expression") != LICENSE:
        problems.append(f"License-Expression is {meta.get('License-Expression')!r}, not {LICENSE!r}")
    files = [str(f) for f in meta.get_all("License-File") or []]
    if not files:
        problems.append("no License-File: the licence's text is not in the wheel")
    for f in files:
        if f"{info}/licenses/{f}" not in names:
            problems.append(f"License-File {f} is not at {info}/licenses/{f}")

    summary = str(meta.get("Summary") or "")
    if not summary.strip():
        problems.append("no Summary")
    elif m := CLAUSE.search(summary):
        problems.append(f"the Summary cites the clause ID {m.group(0)}, which says nothing on PyPI")

    body = meta.get_payload()
    if not isinstance(body, str) or not body.strip():
        problems.append("no long description: PyPI would show an empty page")
    return [f"{path.name}: {p}" for p in problems]


def npm_problems(tgz: Path) -> list[str]:
    """What `tgz`, an npm package, lacks of what its npm page shows."""
    try:
        with tarfile.open(tgz, "r:gz") as t:
            f = t.extractfile("package/package.json")
            pkg = json.load(f) if f is not None else None
    except KeyError:
        pkg = None
    if not isinstance(pkg, dict):
        return [f"{tgz.name}: no package/package.json"]

    problems: list[str] = []
    if pkg.get("license") != LICENSE:
        problems.append(f"license is {pkg.get('license')!r}, not {LICENSE!r}")
    if pkg.get("homepage") != SITE:
        problems.append(f"homepage is {pkg.get('homepage')!r}, not {SITE!r}")
    repo = pkg.get("repository")
    if not (isinstance(repo, dict) and repo.get("type") == "git" and repo.get("url") == NPM_REPOSITORY):
        problems.append(f"repository is {repo!r}, not git at {NPM_REPOSITORY!r}")
    bugs = pkg.get("bugs")
    if not (isinstance(bugs, dict) and bugs.get("url") == ISSUES):
        problems.append(f"bugs is {bugs!r}, not {ISSUES!r}")
    description = str(pkg.get("description") or "")
    if not description.strip():
        problems.append("no description")
    elif m := CLAUSE.search(description):
        problems.append(f"the description cites the clause ID {m.group(0)}, which says nothing on npm")
    return [f"{tgz.name}: {p}" for p in problems]


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("wheel", help="check the one wheel of --dist at --version in --dir")
    w.add_argument("--dist", required=True, help="the wheel's distribution, as its filename spells it")
    w.add_argument("--version", required=True)
    w.add_argument("--plat", default="", help="the platform tag that selects one of several wheels")
    w.add_argument("--dir", default="dist", type=Path)
    w.add_argument("--stamp", required=True, type=Path)
    a = p.parse_args(argv)

    found = sorted(a.dir.glob(f"{a.dist}-{a.version}-*{a.plat}.whl"))
    if len(found) != 1:
        raise SystemExit(f"package_metadata: {len(found)} wheels of {a.dist} {a.version}"
                         f"{' ' + a.plat if a.plat else ''} in {a.dir}, not one: "
                         f"{[f.name for f in found]}")
    problems = wheel_problems(found[0], a.dist)
    for line in problems:
        print(f"package_metadata: {line}", file=sys.stderr)
    if problems:
        raise SystemExit(f"package_metadata: {found[0].name} would publish without what its "
                         "PyPI page shows")
    a.stamp.parent.mkdir(parents=True, exist_ok=True)
    a.stamp.write_text(f"{found[0].name}\n", encoding="utf-8")
    print(f"package_metadata: {found[0].name} carries its links, licence and summary", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
