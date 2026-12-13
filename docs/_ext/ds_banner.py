# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Version banner for the DS documentation books.

Every rendered page states which release it documents, and offers the same page
in whatever is current. Loaded by all five books' ``_config.yml`` through
``local_extensions``, as ``ds_lexer`` and ``ds_intersphinx`` are, so the banner
has one definition rather than one per config.

THE CONSTRAINT THAT SHAPES ALL OF THIS: a render cannot know what will be
current when someone reads it. So the banner names ONLY the page's own version
— a baked "this is the latest" would become false in HTML nobody can correct —
and defers currency to a ``latest`` alias the site resolves at request time.

THE DEEP LINK IS BAKED PER PAGE, AND THE SCRIPT IS THE FALLBACK. ``announcement``
is a single HTML string in ``html_theme_options``, injected verbatim with no
per-page templating, so the config-inited half can only name the ``latest``
root. ``html-page-context`` fires per page and carries ``pagename``, so the real
href is written there, and a reader with scripts disabled lands on their own
page rather than on a book index.

THE SCRIPT ANCHORS ON THE VERSION, NOT ON THE SERVER ROOT. The site mounts each
release under a versioned prefix, which is what makes a ``latest`` alias
meaningful, so the script finds ``/<version>/`` in the request path and keeps
what follows. Anchoring on the version rather than on ``/docs/`` means the mount
point can move; if the segment is absent the script leaves the baked href alone,
so an unexpected layout degrades to the correct book-relative link rather than
to a wrong one.

Published renders are immutable and the site does not rewrite book HTML, so a
wrong link in a release's books is wrong permanently.

The site handles the other half: a page that was renamed or split since this
render falls back to the book index under ``latest``. The books supply the label
and the link; the site supplies the resolution.
"""
from pathlib import Path

__version__ = "1.0"

# The site's stable alias. Only the ALIAS is hardcoded — never a version, which
# is the whole point of the constraint above.
_LATEST_ROOT = "https://ds-lang.org/docs/latest"


def _repo_version() -> str:
    """The release this render documents, from the repo-root VERSION file.

    Walks up from this file rather than taking a configured value: VERSION is
    the one source of truth, and a second copy in six `_config.yml` files is
    the drift this extension exists to avoid.

    Returns "" when VERSION cannot be found or is empty. Callers treat that as
    "emit no banner" rather than guessing — a banner naming the wrong release
    is worse than no banner, because it is quotable.
    """
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "VERSION"
        if candidate.is_file():
            try:
                return candidate.read_text(encoding="utf-8").strip()
            except OSError:
                return ""
    return ""


def _book_segment(app) -> str:
    """This book's URL segment, or "" when it cannot be resolved.

    Deferred to `ds_intersphinx.BOOKS`, which is already THE cross-book
    catalogue and says so — a private copy here would make four places to touch
    when a book is added, and the segment being wrong is the failure this exists
    to prevent.

    The import is inside the function because both are `local_extensions` loaded
    by path: at module-import time there is no guarantee the sibling is on
    `sys.path` yet, and a book that loads `ds_banner` without `ds_intersphinx`
    should degrade to the root link rather than fail the render.
    """
    try:
        from ds_intersphinx import book_name
    except ImportError:
        return ""
    return book_name(app.srcdir) or ""


def _banner_html(version: str, page_path: str = "") -> str:
    """The banner, optionally deep-linked to ``page_path`` within the book.

    ``page_path`` is the page's path relative to the BOOK ROOT
    (``author/lang/facts.html``), never the request path. Empty for the
    template-level default, which reaches the ``latest`` root.
    """
    href = f"{_LATEST_ROOT}/{page_path}" if page_path else f"{_LATEST_ROOT}/"
    # The version segment as it appears in the served path. Anchoring on the
    # VERSION rather than on a mount prefix is deliberate — see below.
    seg = f"/{version}/"
    return (
        f'<span>This is the documentation for DS {version}.</span> '
        f'<a id="ds-latest-link" href="{href}">'
        f'View this page in the current release</a>'
        f'<script>(function(){{'
        f'var a=document.getElementById("ds-latest-link");'
        f'if(!a){{return;}}'
        f'var p=window.location.pathname,s="{seg}",i=p.indexOf(s);'
        f'if(i>=0){{a.href="{_LATEST_ROOT}/"+p.slice(i+s.length);}}'
        f'}})();</script>'
    )


def setup(app):
    version = _repo_version()
    if not version:
        # Loud, and no banner. A silent skip here would ship a book with no
        # version statement and nothing saying why.
        app.warn = getattr(app, "warn", None)
        print("ds_banner: no VERSION file found — no version banner rendered")
        return {"version": __version__, "parallel_read_safe": True}

    # Books that set their own announcement opt out of both halves below.
    ours = {"claimed": False}

    def _apply(app_, config):
        opts = dict(getattr(config, "html_theme_options", None) or {})
        # Do not clobber a book that sets its own announcement deliberately.
        if not opts.get("announcement"):
            opts["announcement"] = _banner_html(version)
            config.html_theme_options = opts
            ours["claimed"] = True

    def _per_page(app_, pagename, templatename, context, doctree):
        """Bake THIS page's path into the href.

        The theme renders `announcement` from the template context, so
        overriding it here gives each page its own deep link, which a no-JS
        reader otherwise never gets.

        ⚠ `pagename` IS NOT ENOUGH. It is relative to *this book's* Sphinx
        project root, and the five books are five separate projects — so for
        `author/lang/facts.html` it is `lang/facts`, carrying nothing that says
        `author`. The site's URL space is `/docs/<version>/<book>/<path>`, so a
        href baked from `pagename` alone is short by exactly one segment, and
        worse than a dead link: every book's `search.html`, `index.html` and
        `genindex.html` would bake one shared URL, which no redirect can repair.
        `window.location.pathname`, which the script reads, carries the book
        segment; `pagename` does not.

        The segment comes from `ds_intersphinx.BOOKS`, the existing catalogue —
        see its `book_name`. With no segment resolvable, leave the
        config-inited banner alone: the `latest` ROOT is a poor link but a true
        one, whereas a guessed segment is a confident link to another book's
        page.

        STRICTLY ADDITIVE. If a theme ignores `theme_announcement`, the script
        below still corrects the href, so this cannot leave a page worse off
        than the script alone. Guarded on `ours` so a book with its own
        announcement is never rewritten.
        """
        if not ours["claimed"]:
            return
        if not context.get("theme_announcement"):
            return
        book = _book_segment(app_)
        if not book:
            return
        context["theme_announcement"] = _banner_html(
            version, f"{book}/{pagename}.html",
        )

    app.connect("config-inited", _apply)
    app.connect("html-page-context", _per_page)
    return {"version": __version__, "parallel_read_safe": True}
