"""Page 13: Profile and security."""

from __future__ import annotations

import streamlit as st

from components import shell, ui
from services.api_client import ApiError
from services.session import Session

session = Session()
user = session.user
if user is None:
    st.stop()

ui.page_title("Your profile", "Account details and security.")
ui.grid([ui.card("info_card", user.name, [user.email, f"Role: {user.role}"], True),
         ui.card("info_card", "Travel preferences",
                 ["Preferences such as interests and pace are saved with each trip in the trip wizard."])])

ui.section_title("Change password")
with st.form("change_password"):
    current = st.text_input("Current password", type="password", max_chars=1024, autocomplete="current-password")
    new = st.text_input("New password", type="password", max_chars=1024, autocomplete="new-password",
                        help="At least 12 characters. Avoid common passwords.")
    submitted = st.form_submit_button("Update password", type="primary")
if submitted:
    try:
        with shell.api() as client:
            client.change_password(current, new)
        ui.notice("ok", "Password updated", "Other devices may be signed out.")
    except ApiError as exc:
        ui.notice("error", "Could not update the password", exc.message)
        for name, msg in exc.fields.items():
            st.caption(f"{name.replace('_', ' ').capitalize()}: {msg}")
    except Exception:  # noqa: BLE001
        ui.notice("error", "Service unavailable", "We could not reach TravelMate. Please try again shortly.")

ui.section_title("Sessions")
left, right = st.columns(2)
if left.button("Sign out", key="signout", width="stretch"):
    shell.call(lambda c: c.logout(), quiet=True)
    session.sign_out()
    session.flash("info", "You are signed out.")
    st.rerun()
if right.button("Sign out on all devices", key="signout_all", width="stretch"):
    shell.call(lambda c: c.logout_everywhere(), quiet=True)
    session.sign_out()
    session.flash("info", "You are signed out everywhere.")
    st.rerun()
