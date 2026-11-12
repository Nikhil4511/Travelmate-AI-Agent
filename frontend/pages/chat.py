"""Page 11: Assistant chat."""

from __future__ import annotations

import streamlit as st

from components import ui
from components.plan_page import load_plan

plan = load_plan()
if plan is None:
    st.stop()

ui.page_title("Assistant", "Ask about your plan.")
ui.notice("info", "Not available yet", "Chat is connected in the next release. Nothing you type here is sent anywhere.")
with st.chat_message("assistant"):
    st.write("When chat is connected I will answer questions about this plan and suggest changes you can approve.")
st.chat_input("Ask about your trip", disabled=True)
