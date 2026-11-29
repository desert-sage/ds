#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Fail the docs build on cross-book links that resolved to nothing.

Jupyter Book does not fail on a broken reference, and the two ways a DS
cross-book link dies are both invisible in a green build:

  * an unresolved markdown link to another book renders as
    ``<span class="xref myst">TEXT</span>`` — the text, unlinked;
  * an unresolved ``inv:`` target renders as **nothing at all** — the link node
    is dropped and the words vanish mid-sentence, silently editing prose.

A third shape: ``linkify`` turns a bare
``SOMETHING.md`` in prose into ``<a href="http://SOMETHING.md">``, a live link
to a host that does not exist, because ``.md`` is a real ccTLD.

None of these can be caught from the source tree. A file-existence sweep passes
them all — the *source* path is real; only the *rendered* one is missing. They
are only visible in the render, which is what this reads.

Run over the rendered books' archives (scripts/docs/render_book.py), after
the build::

    python3 scripts/release/docs_link_gate.py --max-dead N --max-linkify N ARCHIVE [ARCHIVE ...]

Each archive is unpacked and held to its `PAGES` first (book_archive.unpack),
so the gate refuses a book that lacks a page its TOC names rather than judge
the pages that arrived. `--zero DIR` names the archives under DIR.

Both budgets are ratchets, not targets: lower the number as the count drops;
never raise it.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import tempfile
from collections import Counter

import book_archive

# Count the OPENING tag. Capturing `>([^<]*)</span>` instead undercounts badly —
# an xref whose text carries nested markup (`<code>`, `<em>`, a line break inside
# a `<span>`) never matches, and 68 of the 238 in this corpus are that shape. A
# gate that reports 170 for 238 is worse than no gate.
DEAD_XREF = re.compile(r'<span class="xref myst">')
# Best-effort label for the report only; never for the count.
DEAD_XREF_TEXT = re.compile(r'<span class="xref myst">(.{0,120}?)</span>', re.S)
LINKIFIED = re.compile(r'href="(http://[^"]*\.md)"')
TAGS = re.compile(r"<[^>]*>")
# A resolved cross-book link. Root-absolute by design — see docs/_ext/ds_intersphinx.py.
CROSS_HREF = re.compile(
    r'href="/(author|integrator|bindings|internals|specs)/')
# A clause citation docs/_ext/ds_specref.py linked at render time. Its source is
# `[LEXP.7.13.1]`, with no `inv:`, so the conservation check counts these apart:
# otherwise each would stand in for an `inv:` link the render deleted.
SPECREF = re.compile(r'<a\b[^>]*\bds-specref\b[^>]*>')
# A `_toc.yml` page: the `root:` line, or a `file:` entry.
_TOC_ENTRY = re.compile(r"^\s*(?:-\s*)?(?:root|file):\s*(\S+)\s*$", re.M)


def rendered_pages(book):
    """The pages a book renders: what its `_toc.yml` names.

    Every book sets `only_build_toc_files`, so a `.md` no TOC names, a
    `-SUMMARY.md` hint among them, emits nothing. A book with no TOC, or
    an entry with no file, is refused: never pass by counting nothing.
    """
    toc = os.path.join(book, "_toc.yml")
    if not os.path.isfile(toc):
        sys.exit(f"docs_link_gate: --sources names no book: no {toc}")
    with open(toc, encoding="utf-8") as fh:
        entries = _TOC_ENTRY.findall(fh.read())
    if not entries:
        sys.exit(f"docs_link_gate: {toc} names no page")
    pages = [os.path.join(book, os.path.splitext(e)[0] + ".md") for e in entries]
    missing = [p for p in pages if not os.path.isfile(p)]
    if missing:
        sys.exit(f"docs_link_gate: {toc} names no such page: " + ", ".join(missing))
    return pages


def count_inv_links(books):
    """`](inv:…)` occurrences in the pages these books render."""
    n = 0
    for book in books:
        for page in rendered_pages(book):
            with open(page, encoding="utf-8", errors="replace") as fh:
                n += fh.read().count("](inv:")
    return n


def scan(dirs):
    dead, linkify, hrefs = Counter(), Counter(), Counter()
    pages = set()
    specrefs = 0
    for d in dirs:
        for root, subdirs, files in os.walk(d):
            # `_inv/` is the pass-1 render, which by design has no intersphinx
            # mapping at all (docs/_ext/ds_intersphinx.py) and so is *expected* to be
            # full of unresolved references. Counting it would roughly double
            # every number here and make the budget meaningless.
            subdirs[:] = [s for s in subdirs if s != "_inv"]
            for fn in files:
                if not fn.endswith(".html"):
                    continue
                path = os.path.join(root, fn)
                with open(path, encoding="utf-8", errors="replace") as fh:
                    html = fh.read()
                n = len(DEAD_XREF.findall(html))
                links = LINKIFIED.findall(html)
                if n:
                    pages.add(path)
                    labels = [
                        " ".join(TAGS.sub("", t).split()) or "(no text)"
                        for t in DEAD_XREF_TEXT.findall(html)
                    ]
                    dead.update(labels)
                    # Keep the reported total honest even where the label regex
                    # could not pair an opening tag with a closing one.
                    if len(labels) < n:
                        dead["(unlabelled)"] += n - len(labels)
                linkify.update(links)
                specrefs += len(SPECREF.findall(html))
                hrefs.update(CROSS_HREF.findall(SPECREF.sub("", html)))
    return dead, linkify, pages, hrefs, specrefs


def report(label, counter, limit):
    total = sum(counter.values())
    status = "OK" if total <= limit else "FAIL"
    print(f"[{status}] {label}: {total} (budget {limit})")
    if total:
        for text, n in counter.most_common(15):
            print(f"         {n:4d}  {text[:88]}")
        if len(counter) > 15:
            print(f"         … {len(counter) - 15} more distinct")
    return total <= limit


def under(archives, tree):
    """The archives whose path lies under the directory `tree`."""
    prefix = os.path.normpath(tree) + os.sep
    return [a for a in archives if os.path.normpath(a).startswith(prefix)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("archives", nargs="+", help="rendered books' archives")
    ap.add_argument("--max-dead", type=int, default=0,
                    help="budget for unresolved cross-references")
    ap.add_argument("--max-linkify", type=int, default=0,
                    help="budget for linkify-mangled bare filenames")
    ap.add_argument("--zero", action="append", default=[], metavar="DIR",
                    help="a tree whose archives must have NO unresolved references "
                         "at all, whatever the global budget (repeatable). Lets a "
                         "clean part of the corpus be held clean while a dirty part "
                         "still has a budget.")
    ap.add_argument("--stamp", help="on success, write this file (build-unit Output)")
    ap.add_argument("--sources", action="append", default=[],
                    help="a book whose rendered pages' `](inv:` links to count; "
                         "enables the conservation check (repeatable)")
    args = ap.parse_args(argv)

    # Never pass by finding nothing to look at.
    missing = [a for a in args.archives if not os.path.isfile(a)]
    if missing:
        sys.exit("docs_link_gate: no such archive: " + ", ".join(missing))
    for d in args.zero:
        if not under(args.archives, d):
            sys.exit(f"docs_link_gate: --zero names no archive's directory: {d}")

    # Beside the first archive, on the disk the render was written to: never /tmp.
    scratch = tempfile.mkdtemp(dir=os.path.dirname(os.path.abspath(args.archives[0])),
                               prefix=".docs-link-gate-")
    try:
        rendered = {}
        for i, archive in enumerate(args.archives):
            dest = os.path.join(scratch, str(i))
            n = book_archive.unpack(archive, dest)
            print(f"         {archive}: {n} pages")
            rendered[archive] = dest
        return judge(args, rendered)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def judge(args, rendered):
    """The gate over `rendered`, archive -> the directory it was unpacked to."""
    dead, linkify, pages, hrefs, specrefs = scan(list(rendered.values()))
    ok_dead = report("unresolved cross-references", dead, args.max_dead)
    ok_link = report("linkify-mangled bare filenames", linkify, args.max_linkify)
    print(f"         ({len(pages)} pages carry at least one unresolved reference)")

    # Conservation: every `inv:` link in the source must appear as a link in the
    # render. This is the ONLY check that sees the worst failure mode — an
    # unresolved `inv:` target is not rendered as broken, it is not rendered at
    # all, text and all, leaving nothing for the scanners above to find. The
    # build warns (myst.iref_missing) and still exits 0, so counting is what
    # catches it. It is how the storage.md admonition bug was found.
    ok_conserved = True
    if args.sources:
        want = count_inv_links(args.sources)
        got = sum(hrefs.values())
        ok_conserved = want == got
        status = "OK" if ok_conserved else "FAIL"
        print(f"[{status}] cross-book links: {want} in source, {got} in render")
        print(f"         and {specrefs} clause citations linked by ds_specref, "
              f"counted apart")
        if not ok_conserved:
            print("         a shortfall means an inv: target did not resolve and "
                  "its link text was DELETED from the page.")
            for book, n in sorted(hrefs.items()):
                print(f"         {n:4d}  -> /{book}/")

    ok_zero = True
    for d in args.zero:
        z_dead, _, z_pages, _, _ = scan([rendered[a] for a in under(list(rendered), d)])
        n = sum(z_dead.values())
        status = "OK" if n == 0 else "FAIL"
        print(f"[{status}] {d}: {n} unresolved (must be 0)")
        if n:
            ok_zero = False
            for text, c in z_dead.most_common(10):
                print(f"         {c:4d}  {text[:88]}")
            print(f"         in {len(z_pages)} page(s)")

    if not (ok_dead and ok_link and ok_conserved and ok_zero):
        sys.exit("docs_link_gate: over budget — a cross-book link resolved to "
                 "nothing, or linkify made a link of a bare filename.")
    if args.stamp:
        # build-unit's `sh` tool execs argv rather than running a shell, so the stamp
        # cannot be a `&& touch` tacked onto the command line.
        with open(args.stamp, "w", encoding="utf-8") as fh:
            fh.write(f"dead={sum(dead.values())} linkify={sum(linkify.values())}\n")
    print("docs_link_gate: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
