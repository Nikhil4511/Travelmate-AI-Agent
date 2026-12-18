"""Authentication endpoints. All state-changing calls here use bearer headers or credentials in the body,
never ambient cookies, so classic CSRF does not apply (see docs/decisions/0001-bff-session-auth.md)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status

from app.api.dependencies.auth import current_auth, get_auth_service, ip_rate_limit
from app.schemas.auth import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    MessageOut,
    RegisterRequest,
    ResetPasswordRequest,
    SessionOut,
    UserOut,
)
from app.services.auth import AuthContext, AuthService

router = APIRouter(prefix="/auth", tags=["auth"])

# Dependencies are evaluated per call; ruff's B008 does not understand FastAPI's Depends().
_auth = Depends(get_auth_service)
_ctx = Depends(current_auth)
_limit = [Depends(ip_rate_limit)]


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=UserOut, dependencies=_limit)
async def register(body: RegisterRequest, auth: AuthService = _auth) -> UserOut:
    user = await auth.register(body.email, body.password, body.display_name)
    return UserOut.model_validate(user)


@router.post("/login", response_model=SessionOut, dependencies=_limit)
async def login(body: LoginRequest, request: Request, response: Response, auth: AuthService = _auth) -> SessionOut:
    response.headers["Cache-Control"] = "no-store"  # the body carries a session token
    session = await auth.login(body.email, body.password, user_agent=request.headers.get("user-agent"))
    return SessionOut(
        session_token=session.token,
        idle_expires_at=session.idle_expires_at,
        absolute_expires_at=session.absolute_expires_at,
        user=UserOut.model_validate(session.user),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(ctx: AuthContext = _ctx, auth: AuthService = _auth) -> None:
    await auth.logout(ctx.session_id)


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
async def logout_all(ctx: AuthContext = _ctx, auth: AuthService = _auth) -> None:
    await auth.revoke_all_sessions(ctx.user.id)


@router.get("/me", response_model=UserOut)
async def me(ctx: AuthContext = _ctx) -> UserOut:
    return UserOut.model_validate(ctx.user)


@router.post("/password/change", response_model=MessageOut, dependencies=_limit)
async def change_password(
    body: ChangePasswordRequest, ctx: AuthContext = _ctx, auth: AuthService = _auth
) -> MessageOut:
    await auth.change_password(ctx, body.current_password, body.new_password)
    return MessageOut(message="Password changed. Other devices have been signed out.")


@router.post("/password/forgot", status_code=status.HTTP_202_ACCEPTED, response_model=MessageOut, dependencies=_limit)
async def forgot_password(body: ForgotPasswordRequest, auth: AuthService = _auth) -> MessageOut:
    await auth.request_password_reset(body.email)
    # Identical answer whether or not the account exists.
    return MessageOut(message="If that account exists, a reset link has been sent.")


@router.post("/password/reset", response_model=MessageOut, dependencies=_limit)
async def reset_password(body: ResetPasswordRequest, auth: AuthService = _auth) -> MessageOut:
    await auth.reset_password(body.token, body.new_password)
    return MessageOut(message="Password updated. Please sign in.")
