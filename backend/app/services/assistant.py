"""The chat assistant: understands "plan a trip from Kanpur to Goa for 4 days" (English or Hinglish), creates the trip
and starts planning; answers other India travel questions; refuses places outside India."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from app.agents.coordinator import cabin_from_text, trip_type_from_text
from app.agents.prompts import load_prompt, untrusted
from app.core.exceptions import LLMError, ProviderError
from app.llm import LLMGateway
from app.services.geocoding.base import Geocoder
from app.services.india import FOREIGN_PLACES, INDIA_ONLY_MESSAGE, Suggestion, _contains, check_places, suggest_for
from app.services.websearch.base import WebSearchProvider

DEFAULT_DAYS, MAX_DAYS, DEFAULT_LEAD_DAYS = 4, 30, 30
_ONE_WAY_WORDS = re.compile(
    r"\b(?:in|as|with|a)?\s*(?:one[\s-]*way|round[\s-]*trip)(?:\s+(?:trip|flights?|ticket))?\b", re.I)
_CABIN_WORDS = re.compile(r"\b(?:in|by|with|via)?\s*(?:premium[\s-]*economy|business|first|economy)[\s-]*class\b", re.I)
_FILLER = {"plan", "a", "an", "the", "my", "me", "trip", "tour", "please", "pls", "kro", "karo", "kar", "do", "banao",
           "bana", "for", "i", "want", "to", "go", "visit", "travel", "from", "ka", "ki", "ke", "ek", "mujhe", "hum",
           "we", "need", "make", "create", "itinerary", "chahiye", "of"}
_PAIR = re.compile(r"(?:^|\b)(?:from\s+)?(?P<o>[a-z][a-z .'-]{1,40}?)\s+(?:to|se)\s+(?P<d>[a-z][a-z .'-]{1,40}?)"
                   r"(?=\s+(?:trip|tour|ka|ki|ke|for|in|on|with|by|plan|\d)|\s*[,.!?]|\s*$)", re.I)
_DEST_ONLY = re.compile(r"\b(?:trip|tour|plan|visit|travel|go)\s+(?:to|for)\s+(?P<d>[a-z][a-z .'-]{1,40}?)"
                        r"(?=\s+(?:for|in|on|with|by)|\s*[,.!?]|\s*$)", re.I)
_DAYS = re.compile(r"(\d{1,2})\s*(?:days?|din|nights?|raat)", re.I)
_WANTS_PLAN = re.compile(r"\b(plan|trip|tour|itinerary|yatra|ghumna|ghoomna|jana|jaana)\b", re.I)


@dataclass(frozen=True)
class ParsedTrip:
    origin: str | None
    destination: str | None
    days: int = DEFAULT_DAYS
    cabin: str = "economy"
    trip_type: str = "round_trip"


def _clean(text: str) -> str | None:
    words = [w for w in re.split(r"\s+", text.strip(" .,'-")) if w]
    while words and words[0].lower() in _FILLER:
        words.pop(0)
    while words and words[-1].lower() in _FILLER:
        words.pop()
    name = " ".join(words).strip()
    return name.title() if name and len(name) >= 2 else None


def parse_request(text: str) -> ParsedTrip | None:
    """Pull origin, destination and trip length out of a short message. None when it is not a planning request."""
    if not _WANTS_PLAN.search(text):
        return None
    cabin = cabin_from_text(text)
    one_way = trip_type_from_text(text)
    text = _ONE_WAY_WORDS.sub(" ", _CABIN_WORDS.sub(" ", text))
    days_match = _DAYS.search(text)
    days = min(int(days_match.group(1)), MAX_DAYS) if days_match and int(days_match.group(1)) > 0 else DEFAULT_DAYS
    stripped = _DAYS.sub(" ", text)
    pair = _PAIR.search(stripped)
    if pair:
        origin, destination = _clean(pair.group("o")), _clean(pair.group("d"))
        if origin and destination:
            return ParsedTrip(origin, destination, days, cabin, one_way)
    only = _DEST_ONLY.search(stripped)
    destination = _clean(only.group("d")) if only else None
    return ParsedTrip(None, destination, days, cabin, one_way) if destination else None


@dataclass
class AssistantReply:
    text: str
    suggestions: list[Suggestion] = field(default_factory=list)
    plan: ParsedTrip | None = None            # set when the caller should create the trip and start planning
    start: date | None = None


def foreign_mention(text: str) -> str | None:
    return _contains(text, FOREIGN_PLACES)


class Assistant:
    def __init__(self, gateway: LLMGateway | None, web: WebSearchProvider | None, geocoder: Geocoder | None) -> None:
        self._gateway, self._web, self._geocoder = gateway, web, geocoder

    async def reply(self, text: str, *, today: date | None = None) -> AssistantReply:
        today = today or date.today()
        parsed = parse_request(text)
        if parsed and parsed.destination:
            verdict = await check_places(self._geocoder, destination=parsed.destination, origin=parsed.origin or "")
            if not verdict.ok:
                return AssistantReply(verdict.message, verdict.suggestions)
            if parsed.origin is None:
                return AssistantReply(f"Nice choice. Where will you travel from? For example: "
                                      f"\"plan a trip from Kanpur to {parsed.destination}\".")
            return AssistantReply(
                f"Planning {parsed.days} days from {parsed.origin} to {parsed.destination}, starting in about a month "
                "(you can change the dates later). I am looking up flights, stays, places and a day-by-day itinerary.",
                plan=parsed, start=today + timedelta(days=DEFAULT_LEAD_DAYS))
        outside = foreign_mention(text)
        if outside:
            return AssistantReply(f"{INDIA_ONLY_MESSAGE} Here are Indian places with a similar feel:",
                                  suggest_for(text))
        return AssistantReply(await self._answer(text))

    async def _answer(self, text: str) -> str:
        if self._gateway is None:
            return ("I can plan trips in India. Try: \"plan a trip from Kanpur to Goa for 4 days\". "
                    "Questions about places need the AI assistant, which is switched off on this server.")
        web = "(web search is off)"
        if self._web is not None:
            try:
                res = await self._web.search(f"India travel {text}"[:200], max_results=5)
                web = "\n".join(f"- [{h.domain}] {h.title}: {h.snippet[:300]}" for h in res.hits) or "(no web results)"
            except ProviderError:
                web = "(web search was unavailable)"
        try:
            variables = {"web": untrusted("web_results", web), "message": untrusted("traveller", text)}
            result = await self._gateway.text(load_prompt("assistant", 1), variables, node="assistant")
        except LLMError:
            return "I could not answer that right now. Please try again in a moment."
        return result.data.strip()[:2_000] or "Could you rephrase that?"
