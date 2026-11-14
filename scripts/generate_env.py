"""Create .env from .env.example with freshly generated secrets.

Usage:  python scripts/generate_env.py [--production] [--force]

--production writes .env.production from .env.production.example (used by docker-compose.prod.yml).
Refuses to overwrite an existing file unless --force is given. The file is created
with owner-only permissions (0600). Secrets are never printed.
"""

from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GENERATED = {
    "SECRET_KEY": lambda: secrets.token_urlsafe(48),
    "JWT_SECRET_KEY": lambda: secrets.token_urlsafe(48),
    "POSTGRES_PASSWORD": lambda: secrets.token_hex(24),  # hex: safe inside a URL
    "REDIS_PASSWORD": lambda: secrets.token_hex(24),
}


def build_env(template: str) -> str:
    lines = []
    for line in template.splitlines():
        key, sep, value = line.partition("=")
        if sep and key in GENERATED and not value.strip():
            line = f"{key}={GENERATED[key]()}"
        lines.append(line)
    return "\n".join(lines) + "\n"


def main() -> int:
    production = "--production" in sys.argv
    target = ROOT / (".env.production" if production else ".env")
    if target.exists() and "--force" not in sys.argv:
        print(f"{target.name} already exists; use --force to overwrite.", file=sys.stderr)
        return 1
    template = ROOT / (".env.production.example" if production else ".env.example")
    content = build_env(template.read_text(encoding="utf-8"))
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(content)
    print(f"Wrote {target} with generated secrets (permissions 0600).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
