"""FastAPI dependencies: bearer-session authentication, RBAC, client-IP resolution, IP rate limiting."""

from __future__ import annotations

import ipaddress

from fastapi import Depends, Request

from app.core.exceptions import AuthError, PermissionDenied
from app.services.auth import AuthContext, AuthService
from app.services.rate_limit import RateLimiter


def get_auth_service(request: Request) -> AuthService:
    service: AuthService = request.app.state.auth_service
    return service


def get_rate_limiter(request: Request) -> RateLimiter:
    limiter: RateLimiter = request.app.state.rate_limiter
    return limiter


def client_ip(request: Request) -> str:
    """Best available client address for rate limiting.

    Behind the Streamlit BFF every request comes from the frontend container, so the real end-user address is
    only available in X-Forwarded-For, which is trusted ONLY when TRUST_FORWARDED_FOR is enabled. The right-most
    entry is used because that is the one appended by our own trusted hop (left entries are client-controlled).
    """
    direct = request.client.host if request.client else "unknown"
    if not request.app.state.settings.trust_forwarded_for:
        return direct
    forwarded = request.headers.get("x-forwarded-for", "")
    candidate = forwarded.split(",")[-1].strip()
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return direct


async def ip_rate_limit(
    request: Request, limiter: RateLimiter = Depends(get_rate_limiter)  # noqa: B008
) -> None:
    settings = request.app.state.settings
    await limiter.check(f"auth:ip:{client_ip(request)}", limit=settings.auth_rate_limit_per_minute, window_seconds=60)


async def current_auth(
    request: Request, auth: AuthService = Depends(get_auth_service)  # noqa: B008
) -> AuthContext:
    """Authenticate from `Authorization: Bearer <session token>`. Cookies are deliberately NOT accepted."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AuthError()
    return await auth.authenticate(token.strip())


async def require_admin(ctx: AuthContext = Depends(current_auth)) -> AuthContext:  # noqa: B008
    if ctx.user.role != "admin":
        raise PermissionDenied()
    return ctx
