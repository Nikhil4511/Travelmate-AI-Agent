"""Explore page: each note (attraction, hidden gem, best season, cultural note) gets a photo that matches its text.

The photo for a note is looked up from the note's own wording plus the destination (Wikipedia, then web image search),
downloaded on the server in the background and shown when ready; until then a soft placeholder is shown, and a note
with no usable photo simply has none (nothing is invented or substituted).
"""

from __future__ import annotations

import re
from urllib.parse import urlencode

import streamlit as st

from components import pictures
from utils.templates import macro

SEASONS = ("monsoon", "winter", "summer", "spring", "autumn", "post-monsoon", "rainy", "festival")
_CUT = re.compile(r"\s+[-–—:(]\s*|:\s*|\s*\(|,\s+")


def head(text: str, words: int = 5) -> str:
    """The short place-like start of a note: 'Palolem Beach - quiet and clean' becomes 'Palolem Beach'."""
    first = _CUT.split(str(text).strip(), maxsplit=1)[0]
    return " ".join(first.split()[:words]).strip(" .")


def photo_args(kind: str, destination: str, note: str) -> tuple[str, str, str] | None:
    """(name, near, hint) for the photo lookup, or None when no related photo can be asked for."""
    if kind == "season":
        word = next((x for x in SEASONS if x in note.lower()), "")
        return (destination, destination, word) if word else None
    phrase = head(note)
    return (phrase or destination, destination, "")


def search_url(kind: str, destination: str, note: str) -> str:
    """A DuckDuckGo search for the note, so the traveller can read more about it."""
    if kind == "season":
        words = f"best time to visit {destination} {next((x for x in SEASONS if x in note.lower()), '')}"
    elif kind == "culture":
        words = f"{head(note, 6)} {destination} culture"
    else:
        words = f"{head(note, 6)} {destination} travel"
    return "https://duckduckgo.com/?" + urlencode({"q": " ".join(words.split()), "ia": "web"})


def _entries(kind: str, destination: str, notes: list[str]) -> tuple[list[tuple[str, str, str, str]], bool]:
    entries, pending = [], False
    for note in notes:
        args = photo_args(kind, destination, str(note))
        status, photo = pictures.state(*args) if args else ("missing", None)
        pending = pending or status == "pending"
        entries.append((str(note), photo.data_uri if photo else "", status, search_url(kind, destination, str(note))))
    return entries, pending


def _render(title: str, kind: str, destination: str, notes: list[str], poll: bool) -> None:
    entries, pending = _entries(kind, destination, notes)
    if poll and not pending:
        st.rerun()                      # all photos are in: redraw once, then stop polling
    st.html(macro("explore_section", title, entries))


def section(title: str, kind: str, destination: str, notes: list[str]) -> None:
    notes = [n for n in notes if str(n).strip()][:6]
    if not notes:
        return
    pending = _entries(kind, destination, notes)[1]
    st.fragment(run_every=1.2 if pending else None)(_render)(title, kind, destination, notes, pending)
