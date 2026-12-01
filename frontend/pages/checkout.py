"""Page 8: Book and pay. A DEMO checkout only: no real booking, no real payment, no card data is ever collected."""

from __future__ import annotations

import hashlib

import streamlit as st

from components import shell, ui
from components.plan_page import load_plan
from services import plan as P
from services.session import Session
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
tab_demo, tab_real = st.tabs(["Demo payment", "Test payment"])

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
    config = shell.call(lambda c: c.payment_config(), quiet=True)
    if config is None or not config.enabled:
        ui.notice("info", "Not available",
                  "Test payments are not switched on for this server, and TravelMate does not take real money. "
                  "You can still use this plan to book directly with the airline or hotel yourself.")
        st.button("Pay (not available)", disabled=True, key="co_real")
    else:
        ui.notice("demo", "Test mode: no real money",
                  "This opens the payment provider's TEST page. No money is charged and nothing is booked. "
                  "Use the test card details the provider shows you.")
        amount = st.number_input("Test amount (rupees)", min_value=1, max_value=config.max_amount_inr, value=1000,
                                 step=100, key="co_amount")
        trip_id = Session().trip_id or None
        label = "TravelMate test payment"
        if st.button("Create test payment", type="primary", key="co_pay"):
            made = shell.call(lambda c: c.create_payment(int(amount), label, trip_id))
            if made is not None:
                st.session_state["co_payment"] = made.reference
                st.session_state["co_pay_url"] = made.pay_url
        reference = st.session_state.get("co_payment")
        if reference:
            url = st.session_state.get("co_pay_url")
            st.caption(f"Reference {md_escape(str(reference))}")
            if url:
                st.link_button("Open the test payment page", url)
            if st.button("Check payment status", key="co_check"):
                state = shell.call(lambda c: c.refresh_payment(str(reference)))
                if state is not None:
                    if state.status == "paid":
                        ui.notice("ok", "Test payment received", f"{state.currency} {state.amount_inr:,.0f} paid in "
                                  "test mode. No real money moved and no booking was made.")
                    else:
                        ui.notice("info", "Not paid yet", f"Status: {state.status}. Finish paying on the provider's "
                                  "page, then check again.")
