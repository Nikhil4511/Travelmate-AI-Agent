"""Plan with chat: describe a trip in a sentence ("plan a trip from Kanpur to Goa for 4 days") and it is planned."""

from __future__ import annotations

import streamlit as st

from components import pictures, shell, ui
from services.session import Session

session = Session()
HISTORY = "tm_assistant_history"
ui.page_title("Plan with chat", "Say where you are going from and to. For example: plan a trip from Kanpur to Goa for "
              "4 days.")
history: list[dict[str, object]] = st.session_state.setdefault(HISTORY, [])
if not history:
    history.append({"role": "assistant", "text": "Hi! I plan trips in India. Tell me where you are travelling from and "
                    "to, and I will find flights, a stay, places and a day-by-day itinerary with a map.",
                    "suggestions": []})


def _destination_of(message: str) -> str:
    from re import search

    found = search(r"\bto\s+([A-Za-z .\'-]{2,40}?)(?:\s+for\b|\s*$|[.,!?])", message, flags=2) or search(
        r"\bse\s+([A-Za-z .\'-]{2,40}?)\s+trip", message, flags=2)
    return found.group(1).strip() if found else ""


def send(message: str) -> None:
    history.append({"role": "user", "text": message, "suggestions": []})
    reply = shell.call(lambda c: c.assistant(message))
    if reply is None:
        history.append({"role": "assistant", "text": "Something went wrong. Please try again.", "suggestions": []})
        return
    history.append({"role": "assistant", "text": reply.reply,
                    "suggestions": [s.name for s in reply.suggestions]})
    if reply.trip_id:
        if (place := _destination_of(message)):
            pictures.prefetch(place)
        session.trip_id = reply.trip_id
        session.flash("ok", "Planning started. Flights, a stay, the itinerary and the map are being prepared.")
        session.go("pages/workspace.py")
        st.rerun()


for i, turn in enumerate(history):
    with st.chat_message("assistant" if turn["role"] == "assistant" else "user"):
        st.text(str(turn["text"]))                       # plain text: model output is never rendered as markup
        names = turn.get("suggestions") or []
        if names and i == len(history) - 1:
            cols = st.columns(len(names))                # type: ignore[arg-type]
            for col, name in zip(cols, names, strict=True):  # type: ignore[arg-type]
                if col.button(str(name), key=f"sugg_{i}_{name}", width="stretch"):
                    send(f"plan a trip to {name}")
                    st.rerun()

text = st.chat_input("Plan a trip from Kanpur to Goa for 4 days", max_chars=4000)
if text and text.strip():
    with st.spinner("Working on it..."):
        send(text.strip())
    st.rerun()
