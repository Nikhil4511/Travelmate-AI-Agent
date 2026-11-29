"""A "PDF" button that builds the trip's PDF on click and then shows a Download button."""

from __future__ import annotations

import re
from typing import Any

import streamlit as st

from components import shell
from services.pdf import build_trip_pdf


def file_name(title: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-") or "trip"
    return f"travelmate-{stem[:60]}.pdf"


def render(trip_id: str, title: str, *, key: str, plan: dict[str, Any] | None = None) -> None:
    """`plan` is passed when the page already has it; otherwise it is fetched when the button is pressed."""
    slot = f"pdf_{trip_id}"
    data = st.session_state.get(slot)
    done = f"pdfdone_{trip_id}"
    if data:
        # One small button, no boxes: "Download" and, after the click, "Downloaded".
        got = bool(st.session_state.get(done))
        st.download_button("Downloaded" if got else "Download", data=data, file_name=file_name(title),
                           mime="application/pdf", key=f"{key}_dl", width="stretch",
                           type="secondary" if got else "primary",
                           icon=":material/download_done:" if got else ":material/download:",
                           on_click=lambda: st.session_state.__setitem__(done, True),
                           help=f"Saved as {file_name(title)} in your Downloads folder" if got else "Save the PDF")
        if st.session_state.get(done) is True:
            st.toast(f"Downloaded {file_name(title)}", icon=":material/download_done:")
            st.session_state[done] = "shown"
        return
    if st.button("PDF", key=key, width="stretch", help="Make a PDF of this trip to save or print"):
        found = plan if plan is not None else shell.call(lambda c: c.trip_plan(trip_id))
        if not found:
            st.toast("This trip has not been planned yet, so there is nothing to put in a PDF.")
            return
        with st.spinner("Making your PDF..."):
            st.session_state[slot] = build_trip_pdf(found, title)
        st.session_state.pop(done, None)
        st.rerun()
