"""Text helper. The app is English only; `t()` just fills `{name}` placeholders so call sites stay simple."""

from __future__ import annotations


def t(text: str, **values: object) -> str:
    return text.format(**values) if values else text
