"""Page 11: Assistant chat, grounded in the saved plan."""

from __future__ import annotations

import streamlit as st

from components import shell, ui
from components.plan_page import load_plan
from services.session import Session

session = Session()
plan = load_plan()
if plan is None:
    st.stop()

ui.page_title("Assistant", "Ask about your plan.")
if session.preview:
    ui.notice("info", "Preview", "Chat works on your own planned trips. In the sample preview the input is off.")
    with st.chat_message("assistant"):
        st.write("Ask me about your itinerary, the weather or the places in it once you have planned a trip.")
    st.chat_input("Ask about your trip", disabled=True)
    st.stop()

trip_id = session.trip_id or ""
ui.notice("info", "How the assistant answers",
          "It only uses your saved plan. It cannot book anything, and it will not quote prices that are sample data.")
history = shell.call(lambda c: c.chat_history(trip_id)) or []
for message in history:
    with st.chat_message("assistant" if message.role == "assistant" else "user"):
        st.text(message.content)                        # plain text: model output is never rendered as markup

text = st.chat_input("Ask about your trip", max_chars=1000)
if text and text.strip():
    with st.chat_message("user"):
        st.text(text)
    with st.chat_message("assistant"), st.spinner("Thinking..."):
        reply = shell.call(lambda c: c.chat_send(trip_id, text.strip()))
        if reply is not None:
            st.text(reply.content)
