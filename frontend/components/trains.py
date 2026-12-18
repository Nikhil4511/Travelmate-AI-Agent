"""Trains: IRCTC is the official booking site; we only link to it (no timetable, fare or seat data)."""

from __future__ import annotations

import streamlit as st

from utils.i18n import t

IRCTC_URL = "https://www.irctc.co.in/nget/train-search"
TRAIN_NOTE = ("Train timetables, fares and seat availability change all day, and there is no free official live feed "
              "we can use. So we do not guess them here. IRCTC is the official booking site, so check them there.")


def panel() -> None:
    """The Trains option next to Flights and Stays: a direct link to IRCTC and an honest note."""
    st.link_button(t("Open IRCTC website"), IRCTC_URL, type="primary", icon=":material/train:")
    st.caption(t(TRAIN_NOTE))
