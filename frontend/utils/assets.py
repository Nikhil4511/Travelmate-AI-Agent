"""Load trusted static assets (CSS) shipped with the app."""

from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
CSS_FILES = ("tokens.css", "base.css", "components.css", "skin3d.css", "motion.css", "polish.css")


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


FONTS = (("Poppins", 400, "poppins-latin-400-normal"), ("Poppins", 500, "poppins-latin-500-normal"),
         ("Poppins", 600, "poppins-latin-600-normal"), ("Poppins", 700, "poppins-latin-700-normal"),
         ("Yatra One", 400, "yatra-one-latin-400-normal"))


@lru_cache
def load_india_css(theme: str = "india") -> str:
    """The Indian-style look for the whole app. Fonts (Poppins, Yatra One: SIL Open Font License) ship with the
    app as data URIs, so no request goes to a font server."""
    faces = []
    for family, weight, stem in FONTS:
        data = base64.b64encode((STATIC_DIR / "fonts" / f"{stem}.woff2").read_bytes()).decode()
        faces.append(f'@font-face {{ font-family: "{family}"; font-weight: {weight}; font-display: swap; '
                     f'src: url("data:font/woff2;base64,{data}") format("woff2"); }}')
    css = "\n".join(faces) + "\n" + (STATIC_DIR / "css" / "india.css").read_text(encoding="utf-8")
    return css


@lru_cache
def load_css() -> str:
    css = "\n".join((STATIC_DIR / "css" / name).read_text(encoding="utf-8") for name in CSS_FILES)
    return _svg_vars() + "\n" + css
