"""Page 2: Sign in, create account, password reset."""

from __future__ import annotations

import streamlit as st

from components import shell, ui
from services.api_client import ApiError, SessionInfo
from services.session import Session
from utils.i18n import t

LOGIN_HINT = (
    "For your safety: after 5 wrong password attempts the account is locked for 15 minutes. Please try again after "
    "15 minutes, or use the Forgot password tab. Repeated lockouts last longer."
)

session = Session()
ui.page_title(t("Welcome to TravelMate"), t("Sign in to plan and save your trips."))

if session.authed:
    ui.notice("ok", "Signed in", f"You are signed in as {session.user.name if session.user else ''}.")
    if st.button(t("Go to your dashboard"), type="primary"):
        session.go("pages/dashboard.py")
        st.rerun()
    st.stop()


def field_errors(exc: ApiError) -> None:
    ui.notice("error", "Please check the form", exc.message)
    for name, msg in exc.fields.items():
        st.caption(f"{name.replace('_', ' ').capitalize()}: {msg}")


st.page_link("pages/legal.py", label="By continuing you agree to the Terms & Privacy")
tab_in, tab_up, tab_forgot = st.tabs([t("Sign in"), t("Create account"), t("Forgot password")])

with tab_in, st.form("login_form"):
    email = st.text_input(t("Email"), key="login_email", max_chars=320, autocomplete="username")
    password = st.text_input(t("Password"), type="password", key="login_password", max_chars=1024,
                             autocomplete="current-password")
    submitted = st.form_submit_button(t("Sign in"), type="primary")
with tab_in:
    st.caption(LOGIN_HINT)
if submitted:
    if not email or not password:
        ui.notice("error", t("Missing details"), t("Enter your email and password."))
    else:
        result: SessionInfo | None = shell.call(lambda c: c.login(email.strip(), password))  # shows its own error
        if result is not None:
            session.sign_in(result.session_token, result.user)
            session.go("pages/dashboard.py")
            st.rerun()
with tab_up, st.form("register_form"):
    name = st.text_input(t("Your name (optional)"), key="reg_name", max_chars=80)
    reg_email = st.text_input(t("Email"), key="reg_email", max_chars=320, autocomplete="email")
    reg_password = st.text_input(t("Password"), type="password", key="reg_password", max_chars=1024,
                                 help="At least 12 characters. Avoid common passwords.", autocomplete="new-password")
    created = st.form_submit_button(t("Create account"), type="primary")
if created:
    try:
        with shell.api() as client:
            client.register(reg_email.strip(), reg_password, name.strip() or None)
            info = client.login(reg_email.strip(), reg_password)
        session.sign_in(info.session_token, info.user)
        session.flash("ok", "Your account is ready. Welcome aboard!")
        session.go("pages/dashboard.py")
        st.rerun()
    except ApiError as exc:
        field_errors(exc)
    except Exception:  # noqa: BLE001 - any transport failure becomes one friendly message
        ui.notice("error", "Service unavailable", "We could not reach TravelMate. Please try again shortly.")

with tab_forgot:
    with st.form("forgot_form"):
        fe = st.text_input(t("Email"), key="forgot_email", max_chars=320)
        sent = st.form_submit_button(t("Send reset link"))
    if sent and fe:
        shell.call(lambda c: c.forgot_password(fe.strip()), quiet=True)
        ui.notice("info", "Check your inbox", "If that email has an account, a reset link is on its way.")
    with st.expander("I have a reset token"), st.form("reset_form"):
        token = st.text_input("Reset token", type="password", max_chars=200)
        new_password = st.text_input("New password", type="password", max_chars=1024, autocomplete="new-password")
        reset = st.form_submit_button("Set new password")
    if reset:
        try:
            with shell.api() as client:
                client.reset_password(token.strip(), new_password)
            ui.notice("ok", "Password updated", "You can now sign in with your new password.")
        except ApiError as exc:
            field_errors(exc)
        except Exception:  # noqa: BLE001
            ui.notice("error", "Service unavailable", "We could not reach TravelMate. Please try again shortly.")
