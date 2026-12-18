"""A printable PDF of a planned trip, built from the same plan JSON the pages show.

Nothing is invented here: every line comes from the plan, prices keep their Live / Estimate wording, and a
section the plan does not have is left out. Built-in PDF fonts only (no files to ship), so text is Latin-1.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from fpdf import FPDF

from services import plan as P
from utils.presentation import to_decimal

Plan = dict[str, Any]
_SWAPS = {"₹": "Rs ", "·": "-", "–": "-", "—": "-", "‘": "'", "’": "'", "“": '"', "”": '"', "≈": "about ", "…": "...",
          " ": " ", "→": "to"}
BLUE, GREEN, INK, MUTED = (14, 116, 144), (16, 150, 110), (15, 23, 42), (90, 104, 124)


def clean(text: Any) -> str:
    out = str(text)
    for a, b in _SWAPS.items():
        out = out.replace(a, b)
    return out.encode("latin-1", "replace").decode("latin-1")


class _Doc(FPDF):
    def footer(self) -> None:
        self.set_y(-12)
        self.set_font("Helvetica", "", 8)
        self.set_text_color(*MUTED)
        self.cell(0, 6, f"TravelMate AI - page {self.page_no()}", align="C")


def _h(pdf: _Doc, text: str) -> None:
    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 13)
    pdf.set_text_color(*BLUE)
    pdf.cell(0, 8, clean(text), new_x="LMARGIN", new_y="NEXT")
    pdf.set_draw_color(*GREEN)
    pdf.set_line_width(0.5)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
    pdf.ln(2)


def _p(pdf: _Doc, text: str, *, bold: bool = False, muted: bool = False, size: int = 10, indent: float = 0) -> None:
    pdf.set_x(pdf.l_margin + indent)
    pdf.set_font("Helvetica", "B" if bold else "", size)
    pdf.set_text_color(*(MUTED if muted else INK))
    pdf.multi_cell(0, 5.2, clean(text), new_x="LMARGIN", new_y="NEXT")


def _when(day: date | None) -> str:
    return f"{day:%a %d %b %Y}" if day else ""


def build_trip_pdf(plan: Plan, title: str = "") -> bytes:
    req = plan.get("request") or {}
    pdf = _Doc(format="A4", unit="mm")
    pdf.set_margins(16, 16, 16)
    pdf.set_auto_page_break(True, 16)
    pdf.add_page()
    pdf.set_fill_color(*BLUE)
    pdf.rect(0, 0, 210, 30, "F")
    pdf.set_xy(16, 8)
    pdf.set_font("Helvetica", "B", 20)
    pdf.set_text_color(255, 255, 255)
    heading = title or f"{req.get('origin') or 'Your city'} to {req.get('destination') or 'destination'}"
    pdf.cell(0, 9, clean(heading), new_x="LMARGIN", new_y="NEXT")
    pdf.set_x(16)
    pdf.set_font("Helvetica", "", 10)
    start, end = P.parse_day(req.get("start_date")), P.parse_day(req.get("end_date"))
    people = req.get("travelers")
    who = f"{people} traveller{'s' if people != 1 else ''}" if people else ""
    bits = [f"{_when(start)} to {_when(end)}" if start and end else "", who, str(req.get("currency") or "")]
    pdf.cell(0, 6, clean("  |  ".join(b for b in bits if b)), new_x="LMARGIN", new_y="NEXT")
    pdf.set_y(36)

    if isinstance(plan.get("summary"), str) and plan["summary"]:
        _p(pdf, plan["summary"])

    summary = P.flight_summary(plan)
    rows = P.flight_rows(plan)
    if rows:
        _h(pdf, "Flights")
        if summary:
            tags = [summary.get(k, "") for k in ("cabin", "trip", "travellers", "dates")]
            _p(pdf, f"{summary['route']}  -  " + ", ".join(t for t in tags if t), bold=True)
        chosen = [r for r in rows if r.selected] or rows[:1]
        for r in chosen + [r for r in rows if r not in chosen][:2]:
            mark = "Chosen: " if r in chosen else ""
            cabin = f", {r.cabin}" if r.cabin else ""
            _p(pdf, f"{mark}{r.airline} {r.number}: departs {r.departs}, arrives {r.arrives} ({r.duration}), "
                    f"{r.stops} stop{'s' if r.stops != 1 else ''}{cabin}", bold=r in chosen)
            if r.from_place or r.to_place:
                _p(pdf, f"Take-off: {r.from_place or 'not given'}  |  Landing: {r.to_place or 'not given'}", muted=True,
                   indent=4)
            note = f" - {r.price_note}" if r.price_note else ""
            _p(pdf, f"{r.price_text} ({r.badge_label}){note}", muted=True, indent=4)
        if summary:
            _p(pdf, summary["scope"], muted=True, size=8)

    hotels = P.hotel_rows(plan)
    if hotels:
        _h(pdf, "Where you stay")
        h = next((x for x in hotels if x.selected), hotels[0])
        _p(pdf, h.name, bold=True)
        _p(pdf, f"{h.per_night.text} per night, {h.total.text} in total. Rating: {h.rating}", indent=4)
        if h.amenities:
            _p(pdf, "Includes: " + ", ".join(h.amenities[:8]), muted=True, indent=4)

    days = P.itinerary_days(plan)
    if days:
        _h(pdf, "Day by day")
        for d in days:
            weather = d.get("weather") or {}
            _p(pdf, f"Day {d['number']}  {_when(d['date'])}", bold=True, size=11)
            for a in d["activities"]:
                place = (a.get("place") or {}).get("name")
                line = f"{a.get('start_time', '')}-{a.get('end_time', '')}  {a.get('title', '')}"
                _p(pdf, line + (f" ({place})" if place and place != a.get("title") else ""), indent=4)
                if a.get("notes"):
                    _p(pdf, str(a["notes"]), muted=True, size=9, indent=10)
            if weather:
                text = weather.get("summary") or weather.get("description")
                if text:
                    _p(pdf, f"Weather: {text}", muted=True, size=9, indent=4)
            pdf.ln(1)

    lines = P.budget_lines(plan)
    budget = P.section(plan, "budget") or {}
    if lines:
        _h(pdf, f"Budget for {people or 1} traveller{'s' if people != 1 else ''}")
        for ln in lines:
            name, _icon, sub = P.category_title(str(ln.get("category") or ""), str(ln.get("label")))
            _p(pdf, f"{name}{' - ' + sub if sub else ''}:  {ln['display'].text}")
            _p(pdf, ln["plain"], muted=True, size=8, indent=4)
        total = to_decimal(budget.get("total"))
        if total is not None:
            _p(pdf, f"Total for all travellers: {total:,.2f} {budget.get('currency')}", bold=True, size=11)
        for note in budget.get("notes", []):
            _p(pdf, str(note), muted=True, size=8)

    review = P.review_summary(P.section(plan, "review"), plan)
    if review["items"]:
        _h(pdf, "Good to know")
        for it in review["items"][:8]:
            _p(pdf, f"- {it['meaning']}" + (f" {it['fix']}" if it["fix"] else ""), size=9)

    _h(pdf, "About this plan")
    stamp = P.parse_dt(plan.get("generated_at"))
    made = f" on {stamp:%d %b %Y %H:%M}" if stamp else ""
    _p(pdf, f"Made by TravelMate AI{made}. Prices and timings change: check them with the airline or hotel before "
            "you book. Items marked Estimate are not quotes.", muted=True, size=8)
    sources = P.source_lines(plan)
    if sources:
        _p(pdf, "Sources: " + "; ".join(s["text"] for s in sources[:8]), muted=True, size=8)
    return bytes(pdf.output())
