"""Trains: open to everyone. Links to IRCTC for timetables and seats; TravelMate shows no train data of its own."""

from __future__ import annotations

import streamlit as st

from components import trains, ui
from services.session import Session
from utils.i18n import t

wizard = Session().wizard
ui.page_title(t("Trains"), t("Check trains and seats on IRCTC, the official booking site."))
with st.container(key="trains_card"):
    trains.panel("trains_page", str(wizard.get("origin") or ""), str(wizard.get("destination_name") or ""))
