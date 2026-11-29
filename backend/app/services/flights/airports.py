"""City name -> IATA airport code for flight searches.

Google Flights (via SerpApi) needs airport codes, but trips store free-text city names. This is a small CURATED table
of common cities. A 3-letter code typed by the user is used as is. An unknown city is NOT guessed: the search fails
with a message asking for an airport code, so a wrong airport can never produce a wrong price.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache

_CODE = re.compile(r"^[A-Za-z]{3}$")

AIRPORTS: dict[str, str] = {
    # India
    "delhi": "DEL", "new delhi": "DEL", "mumbai": "BOM", "bombay": "BOM", "bengaluru": "BLR", "bangalore": "BLR",
    "chennai": "MAA", "kolkata": "CCU", "calcutta": "CCU", "hyderabad": "HYD", "pune": "PNQ", "ahmedabad": "AMD",
    "goa": "GOI", "jaipur": "JAI", "kochi": "COK", "cochin": "COK", "thiruvananthapuram": "TRV", "trivandrum": "TRV",
    "lucknow": "LKO", "chandigarh": "IXC", "amritsar": "ATQ", "varanasi": "VNS", "srinagar": "SXR", "leh": "IXL",
    "patna": "PAT", "bhubaneswar": "BBI", "indore": "IDR", "nagpur": "NAG", "guwahati": "GAU", "coimbatore": "CJB",
    "visakhapatnam": "VTZ", "udaipur": "UDR", "dehradun": "DED", "ranchi": "IXR", "raipur": "RPR",
    "port blair": "IXZ", "mangalore": "IXE", "madurai": "IXM", "agra": "AGR", "bhopal": "BHO", "jodhpur": "JDH",
    # Cities with no airport of their own, mapped to the airport people actually fly from
    "noida": "DEL", "greater noida": "DEL", "gurgaon": "DEL", "gurugram": "DEL", "ghaziabad": "DEL",
    "faridabad": "DEL", "navi mumbai": "BOM", "thane": "BOM", "kalyan": "BOM",
    # Asia and Middle East
    "singapore": "SIN", "bangkok": "BKK", "phuket": "HKT", "kuala lumpur": "KUL", "hong kong": "HKG",
    "tokyo": "HND", "osaka": "KIX", "seoul": "ICN", "beijing": "PEK", "shanghai": "PVG", "hanoi": "HAN",
    "ho chi minh city": "SGN", "manila": "MNL", "jakarta": "CGK", "bali": "DPS", "denpasar": "DPS",
    "kathmandu": "KTM", "colombo": "CMB", "male": "MLE", "maldives": "MLE", "dhaka": "DAC",
    "dubai": "DXB", "abu dhabi": "AUH", "doha": "DOH", "muscat": "MCT", "riyadh": "RUH", "jeddah": "JED",
    "kuwait city": "KWI", "istanbul": "IST",
    # Europe
    "london": "LHR", "paris": "CDG", "frankfurt": "FRA", "amsterdam": "AMS", "rome": "FCO", "madrid": "MAD",
    "barcelona": "BCN", "zurich": "ZRH", "vienna": "VIE", "munich": "MUC", "milan": "MXP", "lisbon": "LIS",
    "athens": "ATH", "dublin": "DUB", "copenhagen": "CPH", "stockholm": "ARN", "prague": "PRG", "berlin": "BER",
    # Countries: the main international gateway (the flight result shows the airport code, so it is visible)
    "france": "CDG", "italy": "FCO", "spain": "MAD", "germany": "FRA", "switzerland": "ZRH", "united kingdom": "LHR",
    "uk": "LHR", "england": "LHR", "netherlands": "AMS", "portugal": "LIS", "greece": "ATH", "turkey": "IST",
    "japan": "HND", "south korea": "ICN", "thailand": "BKK", "vietnam": "SGN", "indonesia": "DPS", "malaysia": "KUL",
    "uae": "DXB", "united arab emirates": "DXB", "usa": "JFK", "united states": "JFK", "canada": "YYZ",
    "australia": "SYD", "new zealand": "AKL", "egypt": "CAI", "kenya": "NBO", "south africa": "JNB",
    "sri lanka": "CMB", "nepal": "KTM", "austria": "VIE", "czech republic": "PRG", "ireland": "DUB",
    "denmark": "CPH", "sweden": "ARN",
    # Americas, Africa, Oceania
    "new york": "JFK", "los angeles": "LAX", "san francisco": "SFO", "chicago": "ORD", "toronto": "YYZ",
    "mexico city": "MEX", "sao paulo": "GRU", "cairo": "CAI", "nairobi": "NBO", "johannesburg": "JNB",
    "cape town": "CPT", "sydney": "SYD", "melbourne": "MEL", "auckland": "AKL",
}


def resolve_airport(place: str) -> str | None:
    """Return an IATA code, or None when we cannot be sure (never a guess)."""
    text = place.strip()
    first = text.split(",")[0].strip().lower()
    if _CODE.match(text) and first not in AIRPORTS:      # "Goa" and "Leh" are places, not the codes GOA and LEH
        return text.upper()
    name = first
    name = re.sub(r"\b(international )?airport\b", "", name).strip()
    name = re.sub(r"\bcity$", "", name).strip() if name not in AIRPORTS else name
    return AIRPORTS.get(name)


_NOT_PASSENGER = re.compile(r"heliport|airstrip|seaplane|air force|air base|military|airfield|aerodrome", re.I)


@lru_cache(maxsize=1)
def _table() -> list[tuple[str, str, float, float]]:
    import airportsdata

    return [(code, a["name"], float(a["lat"]), float(a["lon"])) for code, a in airportsdata.load("IATA").items()
            if a.get("lat") and a.get("lon") and not _NOT_PASSENGER.search(a["name"])]


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def nearest_airports(lat: float, lon: float, *, limit: int = 3, max_km: float = 250) -> list[tuple[str, str, float]]:
    """Closest airports with an IATA code (offline table), as (code, name, km). Empty when none is within max_km."""
    ranked = sorted(((_km(lat, lon, la, lo), c, n) for c, n, la, lo in _table()))
    return [(c, n, round(d)) for d, c, n in ranked[:limit] if d <= max_km]
