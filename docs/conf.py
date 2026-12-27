"""Sphinx configuration for Loctran documentation."""

from __future__ import annotations

import html
import importlib.util
import os
import re
import sys
from pathlib import Path
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib as _tomllib
else:
    try:
        import tomllib as _tomllib  # type: ignore[no-redef]
    except ImportError:
        import tomli as _tomllib  # type: ignore[no-redef]

DOCS_DIR = Path(__file__).resolve().parent
REPO_ROOT = DOCS_DIR.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _resolve_release() -> str:
    """Resolve package version from pyproject.toml or installed metadata."""
    pyproject_path = REPO_ROOT / "pyproject.toml"
    if pyproject_path.is_file():
        with pyproject_path.open("rb") as fh:
            data = _tomllib.load(fh)
        proj_ver = data.get("project", {}).get("version")
        if isinstance(proj_ver, str) and proj_ver:
            return proj_ver

    try:
        from loctran import __version__ as pkg_version
    except Exception:
        pkg_version = "0.0.0.dev0"

    return pkg_version


project = "Loctran"
author = "Anzal K. Shahul"
copyright = "2026, Anzal K. Shahul"
release = _resolve_release()
version = release

extensions = [
    "myst_parser",
    "sphinx.ext.autodoc",
    "sphinx.ext.napoleon",
    "sphinx.ext.viewcode",
    "sphinx.ext.intersphinx",
]
if importlib.util.find_spec("sphinx_copybutton") is not None:
    extensions.append("sphinx_copybutton")

source_suffix = {
    ".rst": "restructuredtext",
    ".md": "markdown",
}

root_doc = "index"
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store", "model-handout.md"]

myst_enable_extensions = [
    "colon_fence",
    "deflist",
    "fieldlist",
]
myst_heading_anchors = 3

_OPTIONAL_RUNTIME_MODULES = [
    "click",
    "fastapi",
    "langdetect",
    "ollama",
    "PIL",
    "pydantic",
    "pypdfium2",
    "pytesseract",
    "uvicorn",
]
autodoc_mock_imports = [
    mod for mod in _OPTIONAL_RUNTIME_MODULES if importlib.util.find_spec(mod) is None
]
autodoc_member_order = "bysource"
autodoc_typehints = "description"

napoleon_google_docstring = True
napoleon_numpy_docstring = False

if (
    os.environ.get("READTHEDOCS") == "True"
    or os.environ.get("LOCTRAN_DOCS_INTERSPHINX") == "1"
):
    intersphinx_mapping = {
        "python": ("https://docs.python.org/3", None),
    }
else:
    intersphinx_mapping = {}

if importlib.util.find_spec("furo") is not None:
    html_theme = "furo"
    html_theme_options = {
        "sidebar_hide_name": True,
        "navigation_with_keys": True,
        "source_repository": "https://github.com/anzalks/loctran/",
        "source_branch": "main",
        "source_directory": "docs/",
        "light_css_variables": {
            "color-brand-primary": "#6B5A8E",
            "color-brand-content": "#6B5A8E",
            "color-background-primary": "#FFFFFF",
            "color-background-secondary": "#F5F3F7",
            "color-background-hover": "#EEEAF3",
            "color-background-border": "#E4DFEC",
            "color-foreground-primary": "#241E30",
            "color-foreground-secondary": "#5E5470",
            "color-admonition-background": "#F5F3F7",
        },
        "dark_css_variables": {
            "color-brand-primary": "#9E8EC2",
            "color-brand-content": "#9E8EC2",
            "color-background-primary": "#121016",
            "color-background-secondary": "#18151E",
            "color-background-hover": "#201C27",
            "color-background-border": "#282331",
            "color-foreground-primary": "#EAE6F2",
            "color-foreground-secondary": "#A097B2",
            "color-admonition-background": "#18151E",
        },
    }
else:
    html_theme = "alabaster"

html_title = f"Loctran {release}"
html_baseurl = "https://loctran.readthedocs.io/en/latest/"
html_logo = "../loctran/server/static/logo.svg"
html_favicon = "../loctran/server/static/logo-mark.svg"
html_static_path = ["_static"]
html_css_files = ["custom.css"]

# Emit empty permalink anchors so no literal pilcrow (U+00B6) or "#" enters
# heading text, search indexes, copied selections, or link-preview scrapers.
# custom.css draws the hover "#" marker with a CSS ::after pseudo-element.
html_permalinks_icon = ""

# OpenGraph, Twitter Card, and meta description tags for link previews.
SITE_NAME = "Loctran"
SITE_TITLE = "Loctran: Local Document Translation & Conversion"
SITE_DESCRIPTION = (
    "Loctran translates and converts PDFs, scanned images, and text documents "
    "on local hardware with pypdfium2, Tesseract OCR, and Ollama. Files never "
    "leave your machine."
)
SOCIAL_IMAGE_URL = f"{html_baseurl}_static/logo.png"

_TAG_RE = re.compile(r"<[^>]+>")


def _clean_page_title(raw_title: str | None) -> str:
    """Return plain heading text without markup, pilcrows, or trailing '#'."""
    text = html.unescape(_TAG_RE.sub("", raw_title or ""))
    text = text.replace("\u00b6", "")
    return " ".join(text.split()).rstrip("#").strip()


def _page_url(pagename: str) -> str:
    """Return the canonical Read the Docs URL for a built page."""
    if pagename == root_doc:
        return html_baseurl
    return f"{html_baseurl}{pagename}.html"


def _add_social_metatags(
    app: Any,
    pagename: str,
    templatename: str,
    context: dict[str, Any],
    doctree: Any,
) -> None:
    """Append escaped description, OpenGraph, and Twitter Card meta tags."""
    page_title = _clean_page_title(context.get("title"))
    if pagename == root_doc or not page_title:
        og_title = SITE_TITLE
    else:
        og_title = f"{page_title} | {SITE_NAME}"

    tags = (
        ("name", "description", SITE_DESCRIPTION),
        ("property", "og:site_name", SITE_NAME),
        ("property", "og:title", og_title),
        ("property", "og:description", SITE_DESCRIPTION),
        ("property", "og:type", "website"),
        ("property", "og:url", _page_url(pagename)),
        ("property", "og:image", SOCIAL_IMAGE_URL),
        ("property", "og:image:alt", "Loctran logo"),
        ("name", "twitter:card", "summary"),
        ("name", "twitter:title", og_title),
        ("name", "twitter:description", SITE_DESCRIPTION),
    )
    rendered = "\n".join(
        f'<meta {attr}="{html.escape(key, quote=True)}" '
        f'content="{html.escape(value, quote=True)}" />'
        for attr, key, value in tags
    )
    existing = context.get("metatags") or ""
    context["metatags"] = f"{existing}\n{rendered}\n" if existing else f"{rendered}\n"


def setup(app: Any) -> dict[str, Any]:
    """Register the link-preview metadata hook."""
    app.connect("html-page-context", _add_social_metatags)
    return {"parallel_read_safe": True, "parallel_write_safe": True}
