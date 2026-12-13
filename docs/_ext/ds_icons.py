# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""Every page of the books carries DS's favicons.

Every book loads this extension. It adds `favicon.svg` and `favicon.ico` from
`assets/icons/` to the book's static files, and links both from the head of
every page: the SVG as the icon, typed `image/svg+xml`, and the ICO as the
fallback for a browser without SVG favicons. Which file of the set is which is
`assets/icons/README.md`'s.

The links are written here rather than through `html_favicon`, which links
its file with no `type`, so a browser that cannot draw an SVG favicon could
not tell the SVG from the fallback. Each href is relative to its page, so it
resolves at every depth and under any prefix the site is served at.

The files are taken as they are: nothing re-renders, resizes or rewrites them.
A file that is missing stops the render.
"""
from __future__ import annotations

from pathlib import Path

from sphinx.errors import ExtensionError

__all__ = ["FALLBACK", "ICON", "ICONS", "setup"]

__version__ = "1.0"

ICONS = Path(__file__).resolve().parents[2] / "assets" / "icons"
ICON = "favicon.svg"
FALLBACK = "favicon.ico"


def _add_static(app, config):
    """Put the two files among the book's static paths, once, refusing a
    file that is not there."""
    paths = list(getattr(config, "html_static_path", None) or [])
    for name in (ICON, FALLBACK):
        path = ICONS / name
        if not path.is_file():
            raise ExtensionError(f"ds_icons: {path} is not there")
        if str(path) not in paths:
            paths.append(str(path))
    config.html_static_path = paths


def _link(app, pagename, templatename, context, doctree):
    """Link both icons from the page's head, the fallback first."""
    pathto = context.get("pathto")
    if pathto is None:
        return
    fallback = pathto(f"_static/{FALLBACK}", 1)
    icon = pathto(f"_static/{ICON}", 1)
    context["metatags"] = (
        context.get("metatags", "")
        + f'\n<link rel="icon" href="{fallback}" />'
        + f'\n<link rel="icon" href="{icon}" type="image/svg+xml" />')


def setup(app):
    app.connect("config-inited", _add_static)
    app.connect("html-page-context", _link)
    return {"version": __version__,
            "parallel_read_safe": True,
            "parallel_write_safe": True}
