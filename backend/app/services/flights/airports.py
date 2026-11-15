"""City name -> IATA airport code for flight searches.

Google Flights (via SerpApi) needs airport codes, but trips store free-text city names. This is a small CURATED table
of common cities. A 3-letter code typed by the user is used as is. An unknown city is NOT guessed: the search fails
with a message asking for an airport code, so a wrong airport can never produce a wrong price.
"""

from __future__ import annotations

import re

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
    # Americas, Africa, Oceania
    "new york": "JFK", "los angeles": "LAX", "san francisco": "SFO", "chicago": "ORD", "toronto": "YYZ",
    "mexico city": "MEX", "sao paulo": "GRU", "cairo": "CAI", "nairobi": "NBO", "johannesburg": "JNB",
    "cape town": "CPT", "sydney": "SYD", "melbourne": "MEL", "auckland": "AKL",
}


def resolve_airport(place: str) -> str | None:
    """Return an IATA code, or None when we cannot be sure (never a guess)."""
    text = place.strip()
    if _CODE.match(text):
        return text.upper()
    name = text.split(",")[0].strip().lower()
    name = re.sub(r"\b(international )?airport\b", "", name).strip()
    name = re.sub(r"\bcity$", "", name).strip() if name not in AIRPORTS else name
    return AIRPORTS.get(name)
