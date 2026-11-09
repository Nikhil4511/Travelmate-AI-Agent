"""Promote an EXISTING user to admin. Operator-only; there is intentionally no HTTP endpoint for this.

Usage (backend venv, DATABASE_URL and SECRET_KEY set, e.g. via .env loaded into the environment):
    python scripts/create_admin.py someone@example.com
The user must already have registered through the normal flow.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.core.config import get_settings  # noqa: E402
from app.core.exceptions import AppError  # noqa: E402
from app.core.security import PasswordService  # noqa: E402
from app.database.session import create_engine, create_session_factory  # noqa: E402
from app.services.auth import AuthService  # noqa: E402
from app.services.email import LogOnlyEmailSender  # noqa: E402


async def main(email: str) -> int:
    settings = get_settings()  # validates configuration; refuses to run misconfigured
    engine = create_engine(settings.database_url)
    try:
        service = AuthService(settings, create_session_factory(engine), PasswordService(settings),
                              limiter=None, email=LogOnlyEmailSender(settings))  # type: ignore[arg-type]
        await service.promote_to_admin(email)
    except AppError as exc:
        print(f"FAILED: {exc.message}")
        return 1
    finally:
        await engine.dispose()
    print(f"OK: {email} is now an admin.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(asyncio.run(main(sys.argv[1])))
