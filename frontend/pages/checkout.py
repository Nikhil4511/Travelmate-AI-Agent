"""Page 8: Book and pay. A DEMO checkout only: no real booking, no real payment, no card data is ever collected."""

from __future__ import annotations

import hashlib

import streamlit as st

from components import ui
from components.plan_page import load_plan
from services import plan as P
from utils.sanitize import md_escape

plan = load_plan()
if plan is None:
    st.stop()

ui.page_title("Book and pay", "Review your choices, then pick how to continue.")
ui.notice("warn", "Booking is not live yet",
          "TravelMate is not connected to any airline, hotel partner or payment provider. "
          "Nothing on this page books a trip or takes money.")

flights = P.flight_rows(plan)
hotels = P.hotel_rows(plan)
flight_labels = [f"{f.airline} {f.number}, {f.departs} to {f.arrives}, {f.price_text}" for f in flights]
hotel_labels = [f"{h.name}, {h.rating}, {h.total_text}" for h in hotels]

ui.section_title("Your selection")
pick_f = st.selectbox("Flight", flight_labels, index=next((i for i, f in enumerate(flights) if f.selected), 0),
                      key="co_flight") if flights else None
pick_h = st.selectbox("Hotel", hotel_labels, index=next((i for i, h in enumerate(hotels) if h.selected), 0),
                      key="co_hotel") if hotels else None
if pick_f is None and pick_h is None:
    st.info("This plan has no flights or hotels to book.")
    st.stop()

ui.section_title("How would you like to continue?")
tab_demo, tab_real = st.tabs(["Demo payment", "Real payment"])

with tab_demo:
    ui.notice("demo", "Demo only",
              "This simulates the last step so you can see the flow. No card details are asked for, "
              "no money moves, and no booking is made.")
    if st.button("Run demo checkout", type="primary", key="co_demo"):
        seed = f"{pick_f}|{pick_h}|{plan.get('trip_id', '')}"
        ref = "DEMO-" + hashlib.sha256(seed.encode()).hexdigest()[:8].upper()
        ui.notice("ok", "Demo complete (not a real booking)",
                  f"Reference {ref} is a demo code only. No tickets, no hotel reservation, no payment, "
                  "and no e-mail were created.")
        if pick_f:
            st.caption("Flight: " + md_escape(pick_f))
        if pick_h:
            st.caption("Hotel: " + md_escape(pick_h))

with tab_real:
    ui.notice("info", "Not available",
              "Real payments are not set up. They need a licensed booking partner and a payment provider, "
              "and TravelMate does not have either yet. You can still use this plan to book directly with "
              "the airline or hotel yourself.")
    st.button("Pay for real (not available)", disabled=True, key="co_real")
