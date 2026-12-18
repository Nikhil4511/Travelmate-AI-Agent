"""Terms, Privacy and Payments in plain language. A summary, not legal advice."""

from __future__ import annotations

import streamlit as st

from components import ui

LAST_UPDATED = "30 November 2026"
OWNER = "[BUSINESS / OWNER NAME]"
CONTACT = "[CONTACT EMAIL]"
LAW = "[GOVERNING LAW / CITY]"

ui.page_title("Terms & Privacy", f"Last updated: {LAST_UPDATED}")
ui.notice("info", "Plain-language summary", "This page explains how TravelMate AI works and what it does with your "
          "data in simple words. It is a summary, not legal advice.")
st.html('<nav class="tm-toc" aria-label="On this page"><a href="#terms">Terms</a>'
        '<a href="#privacy">Privacy</a><a href="#payments">Payments and refunds</a></nav>')

st.html(f"""
<section class="tm-legal" id="terms"><h2>Terms of use</h2>
<h3>What TravelMate AI is</h3>
<p>TravelMate AI is a helper that plans trips inside India. It suggests flights, stays, places, a budget and a
day-by-day itinerary. It is run by {OWNER}.</p>
<h3>Suggestions, not promises</h3>
<p>Plans, prices, times and places are suggestions and estimates. Each result carries a label that says where it
came from: <b>Live</b> (from a data provider), <b>Estimate</b>, <b>AI notes</b> or <b>Sample</b>. Always check
details with the airline, hotel or place before you book or travel. We do not guarantee that anything is available,
correct or up to date.</p>
<h3>Booking is not done by us</h3>
<p>TravelMate AI does not book tickets or hotels. Nothing in the app reserves a seat or a room. To book, use the
airline or hotel directly.</p>
<h3>Your responsibilities</h3>
<ul><li>Give accurate information and use the app lawfully.</li>
<li>Keep your password private. You are responsible for activity on your account.</li>
<li>Do not abuse the service: no scraping, no attempts to break it, no overloading it, no harmful content in
community posts.</li></ul>
<h3>Accounts</h3>
<p>We may limit or close an account that abuses the service. You can stop using the service at any time.</p>
<h3>Limits of liability</h3>
<p>The service is provided "as is". To the extent the law allows, we are not responsible for losses caused by
relying on a suggestion, a price, a delay or a cancellation.</p>
<h3>Changes and contact</h3>
<p>We may update these terms and will change the date at the top. Governing law: {LAW}. Questions: {CONTACT}.</p>
</section>

<section class="tm-legal" id="privacy"><h2>Privacy policy</h2>
<h3>What we collect</h3>
<ul><li>Account: your name (optional), email and a hashed password. We never store your password in plain text.</li>
<li>Your content: trips, preferences, saved plans, chat messages and community posts you write.</li>
<li>Technical data: for example your IP address, used for rate limiting and security, and logs with secrets
removed.</li></ul>
<h3>Why we use it</h3>
<p>To sign you in, build and save your plans, show your trips, keep the service secure and fix problems.</p>
<h3>Where it is stored</h3>
<p>In our database (PostgreSQL) and a cache (Redis) used for speed and rate limits. Sign-in sessions expire after
a period of inactivity.</p>
<h3>Who else receives data</h3>
<p>To make a plan, parts of your trip request (places, dates, number of travellers, preferences) are sent to
services we use, when they are switched on: an AI model provider, a flight and hotel price provider, weather and
map services, a currency-rate service and web search. We do not send your password. We do not sell your data.</p>
<h3>Cookies and sessions</h3>
<p>The app keeps a session so you stay signed in. It does not use advertising trackers.</p>
<h3>Keeping and deleting data</h3>
<p>We keep your data while your account exists. To ask for your data to be deleted, write to {CONTACT}.</p>
<h3>Children</h3>
<p>TravelMate AI is not meant for people under 18.</p>
<h3>Changes and contact</h3>
<p>We will update this policy here and change the date at the top. Questions: {CONTACT}.</p>
</section>

<section class="tm-legal" id="payments"><h2>Payments and refunds</h2>
<p><b>Test mode only.</b> If the Book page offers a payment, it uses the payment provider's test mode. No real
money is charged, no card is billed and nothing is booked. The provider's test page may ask for test card numbers
that it shows you itself.</p>
<p>Because no real money moves in test mode, there is nothing to refund. TravelMate AI does not take real
payments. If that ever changes, this section will be updated first, with a clear refund policy.</p>
</section>
""")
