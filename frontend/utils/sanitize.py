"""Allow-list HTML sanitising for any untrusted (user or AI generated) markup."""

from __future__ import annotations

import nh3

ALLOWED_TAGS = {"b", "strong", "i", "em", "p", "br", "ul", "ol", "li", "a", "span"}
ALLOWED_ATTRIBUTES = {"a": {"href"}}
ALLOWED_URL_SCHEMES = {"http", "https", "mailto"}


def clean_html(untrusted: str) -> str:
    """Strip everything outside a small allow-list; links get rel=noopener noreferrer."""
    return nh3.clean(
        untrusted,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        url_schemes=ALLOWED_URL_SCHEMES,
        link_rel="noopener noreferrer",
    )


_MD_SPECIAL = "\\`*_{}[]()#+-.!|<>~$&"


def md_escape(untrusted: str) -> str:
    """Escape Markdown syntax so user text renders literally (no links, images or formatting)."""
    return "".join(f"\\{ch}" if ch in _MD_SPECIAL else ch for ch in untrusted)


def md_link(label: str, url: str) -> str:
    """A markdown link that cannot be broken out of: http(s) only, brackets and parentheses neutralised."""
    if not url.startswith(("https://", "http://")):
        return md_escape(label)
    safe = url.replace("(", "%28").replace(")", "%29").replace(" ", "%20").replace("[", "%5B").replace("]", "%5D")
    return f"[{md_escape(label)}]({safe})"
