#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""site_pack.py [--icon=PATH]... OUT NAME INDEX ARCHIVE:LABEL... — assemble a static-site tarball.

A DS build-driver helper (run as a build-unit Step by release.build's docs section), not a build-unit primitive:
build-unit owns generic artifact packing/attestation (build.pack/build.manifest); assembling
a docs site is DS's publishing concern, so it lives here with the other docs
build-driver assets (docs-index.html).

Generic site packer with no knowledge of any doc tool: a landing INDEX plus one
subdir per ARCHIVE:LABEL pair, all under a top-level NAME/ directory, tarred
to OUT. Each ARCHIVE is a rendered book's archive (scripts/docs/render_book.py),
its `html/` unpacked as subdir LABEL. The packer reads the archive's `PAGES`,
not the doc tool: an archive that lacks a page its `PAGES` names is refused
(book_archive.unpack), so a book that lost pages on its way here does not ship.

LINKS BETWEEN THE PACKED DIRECTORIES ARE MADE RELATIVE. A page may link
another packed directory root-absolutely — `href="/integrator/…"` — which is
only right when the site is served at `/`, not under a prefix such as
`/docs/<version>/`. `href="/LABEL/` is rewritten to the relative
path from that page to LABEL, for the LABELs this run packed and no others, so
the packer still knows nothing about the tool that wrote the link.

THE FILES THE LANDING PAGE LINKS GO AT THE SITE ROOT. Each `--icon=PATH` is
copied there under its own name, as it is. A PATH that is not a file, or a name
the site root already holds, is refused, naming it, so a landing page never
ships linking an icon the site does not carry.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _release_paths  # noqa: E402,F401
import book_archive  # noqa: E402
import buildlib  # noqa: E402


def relativize_links(site: str, labels: list[str]) -> int:
    """Rewrite `href="/LABEL/` to a page-relative path in every .html under
    `site`, for each packed LABEL. Returns how many links were rewritten."""
    if not labels:
        return 0
    pattern = re.compile(
        r'href="/(' + "|".join(re.escape(lb) for lb in sorted(labels)) + r')/')
    total = 0
    for dirpath, _dirs, files in os.walk(site):
        up = os.path.relpath(site, dirpath).replace(os.sep, "/")
        prefix = "" if up == "." else up + "/"
        for fname in files:
            if not fname.endswith(".html"):
                continue
            path = Path(dirpath) / fname
            text = path.read_text(encoding="utf-8")
            new, n = pattern.subn(lambda m: f'href="{prefix}{m.group(1)}/', text)
            if n:
                path.write_text(new, encoding="utf-8")
                total += n
    return total


# A `<link>` tag, and the attributes theme_links reads in it.
_LINK = re.compile(r"<link\b[^>]*>", re.I)
_REL_STYLESHEET = re.compile(r'\brel\s*=\s*"stylesheet"', re.I)
_HREF = re.compile(r'\bhref\s*=\s*"([^"]*)"', re.I)


def theme_links(page: str, label: str) -> str:
    """The stylesheet `<link>` tags of `page`, a packed directory's page at its
    root, with each page-relative href made relative to the site root.

    A packed book's `index.html` links its theme's stylesheets as
    `_static/styles/…?digest=…`. Under LABEL they are `LABEL/_static/…` from the
    site root, where the landing page sits. Their names and digests are the
    theme's, so they are read from the page rather than written down anywhere.
    A tag whose href is absolute, root-absolute or a fragment is left out: it
    names nothing the pack carries."""
    out = []
    for tag in _LINK.findall(page):
        href = _HREF.search(tag)
        if not _REL_STYLESHEET.search(tag) or href is None:
            continue
        target = href.group(1)
        if not target or re.match(r"[a-z][a-z0-9+.-]*:|/|#", target, re.I):
            continue
        out.append(tag[:href.start(1)] + f"{label}/{target}" + tag[href.end(1):])
    return "\n".join(out)


def stamp_commit(tree: str) -> str:
    """The full HEAD sha of the git tree at `tree`, or "" where there is none."""
    try:
        r = subprocess.run(["git", "-C", tree, "rev-parse", "HEAD"],
                           capture_output=True, text=True)
    except OSError:
        return ""
    out = r.stdout.strip()
    return out if r.returncode == 0 and len(out) == 40 else ""


def main(argv):
    usage = ("usage: site_pack.py [--version=V] [--theme-from=LABEL] [--icon=PATH]... "
             "OUT NAME INDEX ARCHIVE:LABEL...")
    if len(argv) < 3:
        sys.exit(usage)

    # --version substitutes `__DS_VERSION__` in INDEX. The landing page is
    # hand-written HTML, not a rendered book, so `ds_banner` never sees it. The
    # placeholder is in the caller's own file, so this packer knows nothing
    # about any doc tool.
    #
    # --theme-from substitutes `__DS_THEME__` in INDEX with the stylesheet links
    # of LABEL's own index.html, so the landing page wears the theme the books
    # are rendered in, at the files and digests this render produced
    # (theme_links). A LABEL that is not packed, a page that links no
    # stylesheet, or an INDEX with no placeholder is refused: each would ship
    # the landing page unthemed with nothing saying why.
    version = ""
    theme_from = ""
    icons = []
    rest = []
    for arg in argv:
        if arg.startswith("--version="):
            version = arg.split("=", 1)[1]
        elif arg.startswith("--theme-from="):
            theme_from = arg.split("=", 1)[1]
        elif arg.startswith("--icon="):
            icons.append(arg.split("=", 1)[1])
        else:
            rest.append(arg)
    argv = rest
    if len(argv) < 3:
        sys.exit(usage)

    out, name, index, parts = argv[0], argv[1], argv[2], argv[3:]

    # Stage next to OUT, on real disk, never in the default /tmp, which can be a
    # tmpfs too small for a docs site. OUT's directory is made first, since the
    # staging directory goes inside it and no step orders this one after
    # another that makes it.
    outdir = os.path.dirname(os.path.abspath(out)) or "."
    os.makedirs(outdir, exist_ok=True)
    work = tempfile.mkdtemp(dir=outdir)
    try:
        site = os.path.join(work, name)
        os.makedirs(site)
        for part in parts:
            src, sep, label = part.rpartition(":")     # LABEL is the last field
            if not sep or not label:
                sys.exit(f"site_pack: malformed ARCHIVE:LABEL '{part}'")
            n = book_archive.unpack(src, os.path.join(site, label))
            print(f"site_pack: {label}: {n} pages, from {src}")
        labels = [p.rpartition(":")[2] for p in parts]

        # Copy, or substitute-then-write when a version or a theme was given.
        # An INDEX with no version placeholder is copied unchanged without
        # --version, so that flag is inert for a caller that does not use it.
        # The theme comes from a packed directory, so it is read after them.
        dest = os.path.join(site, "index.html")
        if version or theme_from:
            html = Path(index).read_text(encoding="utf-8")
            if version:
                html = html.replace("__DS_VERSION__", version)
            if theme_from:
                if theme_from not in labels:
                    sys.exit(f"site_pack: --theme-from={theme_from} names no packed "
                             f"directory ({', '.join(labels)})")
                page = Path(site, theme_from, "index.html")
                if not page.is_file():
                    sys.exit(f"site_pack: --theme-from={theme_from}: no index.html "
                             f"at the directory's root")
                links = theme_links(page.read_text(encoding="utf-8"), theme_from)
                if not links:
                    sys.exit(f"site_pack: {theme_from}/index.html links no stylesheet, "
                             f"so the landing page would be unthemed")
                if "__DS_THEME__" not in html:
                    sys.exit(f"site_pack: --theme-from given, and {index} has no "
                             f"__DS_THEME__ placeholder to take the theme")
                html = html.replace("__DS_THEME__", links)
                print(f"site_pack: the landing page takes "
                      f"{links.count(chr(10)) + 1} stylesheet(s) from {theme_from}")
            Path(dest).write_text(html, encoding="utf-8")
        else:
            shutil.copy(index, dest)
        for icon in icons:
            if not os.path.isfile(icon):
                sys.exit(f"site_pack: --icon={icon} is not a file")
            target = os.path.join(site, os.path.basename(icon))
            if os.path.lexists(target):
                sys.exit(f"site_pack: --icon={icon}: the site root already holds "
                         f"{os.path.basename(icon)}")
            shutil.copyfile(icon, target)
            print(f"site_pack: {os.path.basename(icon)}, from {icon}")
        rewritten = relativize_links(site, labels)
        print(f"site_pack: {rewritten} root-absolute link(s) between packed "
              f"directories made relative")

        # THE SITE SAYS WHICH TREE IT CAME FROM. `COMMIT` at the site root is
        # the HEAD of the tree this packer ran in, observed rather than passed:
        # a `-D commit` would fold into the pack step's key and re-pack on every
        # commit, while the stamp exists to tell a site rendered from another
        # tree, or reused from an older one, apart from the one asked for. It is
        # written only where there is a git tree to ask; an image built with
        # `.git` left out has none.
        head = stamp_commit(os.getcwd())
        if head:
            Path(os.path.join(site, "COMMIT")).write_text(head + "\n", encoding="utf-8")
            print(f"site_pack: COMMIT {head}")
        else:
            print("site_pack: no git tree here, so no COMMIT stamp")

        # A plain tarball's gzip header records the wall clock, so two packs of
        # identical pages would differ (`buildlib.reproducible_tar`).
        buildlib.reproducible_tar(out, site, name)
        print(f"==> {out}")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main(sys.argv[1:])
