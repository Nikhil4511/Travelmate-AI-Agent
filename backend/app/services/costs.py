"""Researched daily costs for a destination, from web search snippets. No model is involved: parsing and the
median are plain Python, so the same snippets always give the same numbers.

Every figure keeps the links it came from. Too few usable figures means "no estimate" (the budget then falls back to a
clearly labelled allowance) rather than a guess.
"""

from __future__ import annotations

import asyncio
import re
import statistics
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from app.core.exceptions import ProviderError
from app.core.logging import get_logger
from app.services.currency.base import CurrencyConverter, CurrencyUnavailable
from app.services.websearch.base import WebHit, WebSearchProvider

logger = get_logger(__name__)

MIN_SAMPLES = 3
MAX_SOURCES = 4
SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP", "₹": "INR", "¥": "JPY"}
CODES = ("USD", "EUR", "GBP", "INR", "JPY", "AUD", "CAD", "CHF", "SGD", "AED", "THB")
_NUM = r"(\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_AMOUNT = re.compile(
    rf"(?:(?P<sym>[$€£₹¥])\s?(?P<a>{_NUM})(?:\s?(?:-|–|to)\s?[$€£₹¥]?\s?(?P<b>{_NUM}))?"
    rf"|(?P<code>{'|'.join(CODES)})\s?(?P<c>{_NUM})"
    rf"|(?P<d>{_NUM})\s?(?P<code2>{'|'.join(CODES)})\b)")
_PER_DAY = re.compile(r"per day|a day|/day|daily|per person", re.I)
# Plausible range per person per day, in US dollars. Anything outside is parsing noise (a hotel price, a year).
BOUNDS_USD = {"food": (3, 250), "local_transport": (1, 120), "activities": (2, 200)}
QUERIES = {
    "food": "average daily food cost per person {place} restaurants meals per day",
    "local_transport": "local transport cost per day {place} taxi metro bus tourist",
    "activities": "{place} tourist attraction entry ticket price admission",
}


@dataclass(frozen=True)
class CostFinding:
    per_person_day: Decimal          # in the target currency
    samples: int
    sources: list[str] = field(default_factory=list)


def _to_decimal(text: str) -> Decimal | None:
    try:
        return Decimal(text.replace(",", ""))
    except InvalidOperation:
        return None


def parse_amounts(text: str) -> list[tuple[Decimal, str]]:
    """Money amounts found in free text as (amount, ISO code). A range ("$10-20") becomes its midpoint."""
    found: list[tuple[Decimal, str]] = []
    for m in _AMOUNT.finditer(text):
        if m["sym"]:
            low, high, code = _to_decimal(m["a"]), _to_decimal(m["b"]) if m["b"] else None, SYMBOLS[m["sym"]]
        elif m["code"]:
            low, high, code = _to_decimal(m["c"]), None, m["code"]
        else:
            low, high, code = _to_decimal(m["d"]), None, m["code2"]
        if low is None:
            continue
        value = (low + high) / 2 if high is not None and high >= low else low
        found.append((value, code))
    return found


async def _samples(hits: list[WebHit], category: str, converter: CurrencyConverter, target: str,
                   bounds: tuple[Decimal, Decimal]) -> list[tuple[Decimal, str]]:
    out: list[tuple[Decimal, str]] = []
    for hit in hits:
        text = f"{hit.title}. {hit.snippet}"
        if category != "activities" and not _PER_DAY.search(text):
            continue
        for amount, code in parse_amounts(text)[:3]:
            try:
                value = (await converter.convert(amount, code, target)).amount
            except CurrencyUnavailable:
                continue
            if bounds[0] <= value <= bounds[1]:
                out.append((value, hit.url))
    return out


async def research_costs(web: WebSearchProvider, converter: CurrencyConverter, place: str,
                         target: str) -> dict[str, CostFinding]:
    """Per-person daily cost by category (food, local_transport, activities). Missing categories are simply absent."""
    try:
        unit = (await converter.convert(Decimal(1), "USD", target)).amount
    except CurrencyUnavailable:
        return {}

    async def one(category: str) -> tuple[str, list[tuple[Decimal, str]]]:
        try:
            res = await web.search(QUERIES[category].format(place=place), max_results=8)
        except ProviderError:
            return category, []
        low, high = BOUNDS_USD[category]
        return category, await _samples(res.hits, category, converter, target, (unit * low, unit * high))

    findings: dict[str, CostFinding] = {}
    for category, samples in await asyncio.gather(*(one(c) for c in QUERIES)):
        if len(samples) < MIN_SAMPLES:
            logger.info("cost_research_thin", category=category, samples=len(samples))
            continue
        median = statistics.median(v for v, _ in samples)
        sources = list(dict.fromkeys(url for _, url in samples))[:MAX_SOURCES]
        findings[category] = CostFinding(Decimal(median).quantize(Decimal("0.01")), len(samples), sources)
    return findings
