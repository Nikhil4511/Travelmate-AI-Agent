"""Load trusted static assets (CSS) shipped with the app."""

from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
CSS_FILES = ("tokens.css", "base.css", "components.css", "skin3d.css", "motion.css")


SVG_FILES = ("plane", "island", "wave", "landscape")


def _svg_vars() -> str:
    """Our own SVG art as CSS variables (data URIs): st.html strips inline <svg>, a CSS background image is fine."""
    rules = []
    for name in SVG_FILES:
        raw = (STATIC_DIR / "svg" / f"{name}.svg").read_bytes()
        rules.append(f'--sk-img-{name}: url("data:image/svg+xml;base64,{base64.b64encode(raw).decode()}");')
    for icon in sorted((STATIC_DIR / "svg" / "icons").glob("*.svg")):
        raw = icon.read_bytes()
        rules.append(f'--sk-ic-{icon.stem}: url("data:image/svg+xml;base64,{base64.b64encode(raw).decode()}");')
    return ":root {" + " ".join(rules) + "}"


@lru_cache
def load_css() -> str:
    css = "\n".join((STATIC_DIR / "css" / name).read_text(encoding="utf-8") for name in CSS_FILES)
    return _svg_vars() + "\n" + css
