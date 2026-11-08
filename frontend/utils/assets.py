"""Load trusted static assets (CSS) shipped with the app."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
CSS_FILES = ("tokens.css", "base.css", "components.css")


@lru_cache
def load_css() -> str:
    return "\n".join((STATIC_DIR / "css" / name).read_text(encoding="utf-8") for name in CSS_FILES)
