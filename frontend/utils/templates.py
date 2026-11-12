"""Jinja2 rendering with autoescape ON. All dynamic values are escaped by default."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"

_env = Environment(  # noqa: S701  autoescape is enabled for .html via select_autoescape
    loader=FileSystemLoader(TEMPLATE_DIR),
    autoescape=select_autoescape(["html"]),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)


def render(template_name: str, **context: Any) -> str:
    return _env.get_template(template_name).render(**context)


def macro(name: str, *args: Any, **kwargs: Any) -> str:
    """Call a macro from templates/ui.html. Arguments are escaped by Jinja autoescape; the result is trusted markup."""
    return str(getattr(_env.get_template("ui.html").module, name)(*args, **kwargs))
