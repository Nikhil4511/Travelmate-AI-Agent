"""TravelMate plans trips inside India only. This module decides whether a place is in India and, when it is not,
suggests Indian places with a similar feel so the traveller still gets a useful answer.

Order of evidence: (1) the name matches a known Indian place or says "India"; (2) the name matches a well-known
foreign country or city; (3) a real geocoder's country code. When nothing is certain the place is allowed, because a
wrong refusal is worse than a flight search that then fails with a clear message."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.core.exceptions import ProviderError
from app.services.geocoding.base import Geocoder

INDIA_ONLY_MESSAGE = "I plan trips in India only."

INDIAN_STATES = (
    "andhra pradesh", "arunachal pradesh", "assam", "bihar", "chhattisgarh", "goa", "gujarat", "haryana",
    "himachal pradesh", "jharkhand", "karnataka", "kerala", "madhya pradesh", "maharashtra", "manipur", "meghalaya",
    "mizoram", "nagaland", "odisha", "punjab", "rajasthan", "sikkim", "tamil nadu", "telangana", "tripura",
    "uttar pradesh", "uttarakhand", "west bengal", "delhi", "jammu", "kashmir", "ladakh", "andaman", "lakshadweep",
    "puducherry", "pondicherry", "chandigarh",
)
INDIAN_PLACES = (
    "mumbai", "delhi", "new delhi", "kolkata", "chennai", "bengaluru", "bangalore", "hyderabad", "pune", "jaipur",
    "udaipur", "jodhpur", "jaisalmer", "agra", "varanasi", "kanpur", "lucknow", "etawah", "noida", "gurgaon",
    "gurugram", "ghaziabad", "prayagraj", "allahabad", "mathura", "vrindavan", "ayodhya", "rishikesh", "haridwar",
    "dehradun", "mussoorie", "nainital", "manali", "shimla", "dharamshala", "leh", "srinagar", "gulmarg", "amritsar",
    "kochi", "munnar", "alleppey", "alappuzha", "thiruvananthapuram", "kovalam", "varkala", "mysuru", "mysore",
    "coorg", "hampi", "gokarna", "ooty", "kodaikanal", "madurai", "rameswaram", "pondicherry", "darjeeling",
    "gangtok", "shillong", "guwahati", "kaziranga", "puri", "bhubaneswar", "konark", "ahmedabad", "kutch", "dwarka",
    "somnath", "indore", "bhopal", "khajuraho", "ujjain", "nagpur", "aurangabad", "lonavala", "mahabaleshwar",
    "nashik", "goa", "panaji", "patna", "bodh gaya", "ranchi", "raipur", "visakhapatnam", "tirupati", "port blair",
    "havelock", "jim corbett", "ranthambore", "pushkar", "mount abu", "bikaner", "chittorgarh", "surat", "vadodara",
)
# Well-known foreign names (countries and popular tourist cities). Matching is whole-word, case-insensitive.
FOREIGN_PLACES = (
    "usa", "united states", "america", "new york", "los angeles", "las vegas", "san francisco", "miami", "hawaii",
    "canada", "toronto", "vancouver", "mexico", "cancun", "brazil", "argentina", "peru", "france", "paris", "nice",
    "italy", "rome", "venice", "florence", "milan", "spain", "madrid", "barcelona", "portugal", "lisbon", "germany",
    "berlin", "munich", "switzerland", "zurich", "interlaken", "austria", "vienna", "netherlands", "amsterdam",
    "belgium", "greece", "athens", "santorini", "turkey", "istanbul", "uk", "united kingdom", "england", "london",
    "scotland", "ireland", "dublin", "iceland", "norway", "sweden", "denmark", "finland", "russia", "moscow",
    "dubai", "abu dhabi", "uae", "qatar", "doha", "saudi arabia", "oman", "egypt", "cairo", "morocco", "kenya",
    "south africa", "cape town", "tanzania", "zanzibar", "mauritius", "seychelles", "maldives", "sri lanka",
    "colombo", "nepal", "kathmandu", "bhutan", "thimphu", "bangladesh", "dhaka", "pakistan", "karachi", "lahore",
    "thailand", "bangkok", "phuket", "pattaya", "singapore", "malaysia", "kuala lumpur", "indonesia", "bali",
    "vietnam", "hanoi", "cambodia", "laos", "philippines", "japan", "tokyo", "kyoto", "osaka", "south korea",
    "seoul", "china", "beijing", "shanghai", "hong kong", "macau", "taiwan", "australia", "sydney", "melbourne",
    "new zealand", "fiji", "europe", "asia", "africa",
)

# What a traveller who wanted a foreign place might enjoy in India. (name, why it fits)
ALTERNATIVES: dict[str, list[tuple[str, str]]] = {
    "beach": [("Goa", "sun, sand and nightlife"), ("Andaman Islands", "clear water and coral"),
              ("Gokarna", "quieter beaches and cliffs")],
    "island": [("Andaman Islands", "Havelock and Neil Island beaches"), ("Lakshadweep", "lagoons and diving")],
    "alps": [("Kashmir", "snow, meadows and lakes"), ("Manali", "mountain roads and snow"),
             ("Auli", "skiing and Himalayan views")],
    "europe": [("Udaipur", "lakes and palaces"), ("Pondicherry", "French-quarter streets and cafes"),
               ("Coorg", "misty hills and coffee estates")],
    "paris": [("Pondicherry", "French-quarter streets and cafes"), ("Udaipur", "the most romantic city in India")],
    "city": [("Mumbai", "skyline, food and nightlife"), ("Delhi", "history, markets and food")],
    "desert": [("Jaisalmer", "dunes and desert camps"), ("Kutch", "the white salt desert")],
    "romantic": [("Udaipur", "lake palaces"), ("Kerala backwaters", "houseboats"), ("Munnar", "tea hills")],
    "default": [("Goa", "beaches and food"), ("Jaipur", "forts and palaces"), ("Kerala", "backwaters and hills"),
                ("Manali", "mountains and adventure")],
}
_ALT_KEYS = {
    "beach": ("thailand", "phuket", "pattaya", "bali", "indonesia", "vietnam", "philippines", "mexico", "cancun",
              "miami", "hawaii", "brazil", "australia", "sydney"),
    "island": ("maldives", "seychelles", "mauritius", "fiji", "zanzibar", "sri lanka", "santorini"),
    "alps": ("switzerland", "zurich", "interlaken", "austria", "vienna", "norway", "iceland", "canada", "vancouver",
             "new zealand", "nepal", "kathmandu", "bhutan", "thimphu", "japan", "tokyo", "kyoto", "south korea"),
    "europe": ("europe", "italy", "rome", "venice", "florence", "spain", "madrid", "barcelona", "portugal", "lisbon",
               "germany", "berlin", "greece", "athens", "turkey", "istanbul", "uk", "london", "england", "ireland"),
    "paris": ("france", "paris", "nice"),
    "city": ("new york", "los angeles", "las vegas", "san francisco", "usa", "united states", "america", "singapore",
             "hong kong", "tokyo", "dubai", "abu dhabi", "uae", "bangkok", "kuala lumpur", "shanghai", "beijing"),
    "desert": ("egypt", "cairo", "morocco", "saudi arabia", "oman", "qatar", "doha"),
}


def _words(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9 ]+", " ", text.lower()).strip() + " "


def _contains(haystack: str, names: tuple[str, ...]) -> str | None:
    padded = _words(haystack)
    return next((n for n in names if f" {n} " in padded), None)


@dataclass(frozen=True)
class Suggestion:
    name: str
    why: str


@dataclass(frozen=True)
class IndiaVerdict:
    ok: bool
    outside: list[str] = field(default_factory=list)
    message: str = ""
    suggestions: list[Suggestion] = field(default_factory=list)


def suggest_for(place: str) -> list[Suggestion]:
    for key, names in _ALT_KEYS.items():
        if _contains(place, names):
            return [Suggestion(n, w) for n, w in ALTERNATIVES[key]]
    return [Suggestion(n, w) for n, w in ALTERNATIVES["default"]]


def known_verdict(place: str) -> bool | None:
    """True = Indian, False = foreign, None = not sure. Pure and offline."""
    if _contains(place, ("india",)) or _contains(place, INDIAN_STATES) or _contains(place, INDIAN_PLACES):
        return True
    if _contains(place, FOREIGN_PLACES):
        return False
    return None


async def is_indian(place: str, geocoder: Geocoder | None) -> bool:
    known = known_verdict(place)
    if known is not None:
        return known
    if geocoder is None:
        return True
    try:
        geo = await geocoder.geocode(place)
    except ProviderError:
        return True
    return geo is None or geo.country_code is None or geo.country_code.upper() == "IN"


async def check_places(geocoder: Geocoder | None, **places: str) -> IndiaVerdict:
    """places = {'destination': 'Paris', 'origin': 'Delhi'}. Empty values are skipped."""
    outside = [v for v in places.values() if v and v.strip() and not await is_indian(v, geocoder)]
    if not outside:
        return IndiaVerdict(ok=True)
    return IndiaVerdict(ok=False, outside=outside, suggestions=suggest_for(outside[0]),
                        message=f"{INDIA_ONLY_MESSAGE} {', '.join(outside)} is outside India, so I cannot plan it.")
