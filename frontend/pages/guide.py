"""How to plan a trip: four ways to start, what happens next and what the choices mean (for a first-time visitor)."""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from components import ui
from services.session import Session

session = Session()
ui.page_title("How to plan a trip", "New here? Pick the way that suits you. You can always change the plan later.")

VIDEO = Path(__file__).resolve().parent.parent / "static" / "video" / "how-to-plan.mp4"
if VIDEO.exists():
    ui.section_title("Watch: plan a trip in under a minute")
    st.video(str(VIDEO), autoplay=True, muted=True, loop=True)
    st.caption("A real screen recording of the app: sign up, open the quick form, fill From, To and dates.")

HOME = "pages/dashboard.py" if session.authed else "pages/landing.py"
WAYS = [
    ("1", "Quick plan", "About 30 seconds",
     "Type where you are travelling from, where you want to go, and your dates. Choose round trip or one way, "
     "your flight class, how many people travel and your currency, then press Plan trip.",
     "Best when you already know the place and dates.", "Open the quick form", HOME, "g_quick"),
    ("2", "Plan with chat", "One sentence",
     "Write it like you would tell a friend: \"plan a trip from Kanpur to Goa for 4 days\". "
     "Add \"in business class\" or \"one way\" if you want.",
     "Best when you do not want to fill a form.", "Start chatting", "pages/assistant.py", "g_chat"),
    ("3", "Custom trip", "A few steps",
     "Go step by step: where and when, who is travelling and your total budget, then interests, pace, stay type, "
     "flight type and class. You see everything once more before saving.",
     "Best when you have a budget or special wishes.", "Make a custom trip", "pages/create_trip.py", "g_custom"),
    ("4", "Get an idea", "Browse first",
     "Not sure where to go? Open the trip ideas on the home page. Each card shows a real photo and a short "
     "description. Open one to read more, then plan it.",
     "Best when you want inspiration.", "See trip ideas", HOME, "g_ideas"),
]

ui.section_title("4 ways to start")
for row in range(0, len(WAYS), 2):
    for col, way in zip(st.columns(2), WAYS[row:row + 2], strict=True):
        num, title, how_long, text, best, button, target, key = way
        with col, st.container(border=True):
            st.markdown(f"### Way {num}: {title}")
            st.caption(how_long)
            st.write(text)
            st.markdown(f"**{best}**")
            if session.authed or target in ("pages/landing.py",):
                if st.button(button, key=key, width="stretch", type="primary"):
                    session.go(target)
                    st.rerun()
            elif st.button("Sign in to start", key=key, width="stretch"):
                session.go("pages/auth.py")
                st.rerun()

ui.section_title("What happens after you press Plan")
STEPS = [
    ("We check the places", "Only places in India are planned. For a place outside India you get Indian ideas."),
    ("We find real options", "Flights, a hotel, places and weather come from live sources where they exist."),
    ("We build your days", "An itinerary is written day by day and checked for problems, like too much in one day."),
    ("You see it in tabs", "Planning, Explore, Flights & Hotels, Itinerary, Map and Budget each show one part."),
    ("You keep it", "Download a PDF, or open the trip again later from Saved trips."),
]
for i, (title, text) in enumerate(STEPS, 1):
    st.markdown(f"**{i}. {title}.** {text}")

ui.section_title("What the choices mean")
with st.container(border=True):
    st.markdown(
        "- **Round trip** is a flight there and back. **One way** is there only; you book the return yourself.\n"
        "- **Class**: Economy is the usual seat. Premium economy, Business and First cost more and have more space.\n"
        "- **Travellers**: how many people are flying. The budget page shows the total for all of them.\n"
        "- **Currency**: Indian rupees (INR) by default. You can also pick US dollar, Euro or a neighbouring "
        "country's currency; amounts are then converted with a published daily rate.\n"
        "- **Live / Estimate**: Live is a price found for your trip today. Estimate is a typical price, not a quote. "
        "Check prices with the airline or hotel before you book."
    )
