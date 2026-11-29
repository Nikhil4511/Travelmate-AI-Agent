"""LIVE probe: what does the `price` from SerpApi/Google Flights actually cover? Spends 3 searches of YOUR key.

Run from the project root with the BACKEND venv:
    python scripts\\flight_price_probe.py DEL BOM 2026-12-20 2026-12-24
It searches the same route three ways and prints the first 4 prices of each, so you can see whether the price changes
with the return date (round trip) and with the number of travellers. Never prints the key.
"""

from __future__ import annotations

import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


def load_key() -> str:
    env = ROOT / "backend" / ".env"
    for line in env.read_text(encoding="utf-8").splitlines() if env.exists() else []:
        if line.strip().startswith("SERPAPI_API_KEY="):
            return line.split("=", 1)[1].split(" #")[0].strip().strip('"').strip("'")
    return ""


def search(key: str, origin: str, dest: str, out: str, back: str | None, adults: int) -> list[str]:
    params = {"engine": "google_flights", "departure_id": origin, "arrival_id": dest, "outbound_date": out,
              "type": 1 if back else 2, "adults": adults, "currency": "INR", "hl": "en", "api_key": key}
    if back:
        params["return_date"] = back
    data = httpx.get("https://serpapi.com/search", params=params, timeout=40).json()
    if "error" in data:
        return ["(provider error: " + str(data["error"])[:80].replace(key, "***") + ")"]
    rows = [*(data.get("best_flights") or []), *(data.get("other_flights") or [])]
    return [f"{o.get('price')} INR  {(o.get('flights') or [{}])[0].get('flight_number', '?')}" for o in rows[:4]]


def main() -> int:
    if len(sys.argv) < 4:
        print("usage: python scripts\\flight_price_probe.py DEL BOM 2026-12-20 [2026-12-24]")
        return 1
    key = load_key()
    if not key:
        print("FAIL  SERPAPI_API_KEY is empty in backend\\.env")
        return 1
    origin, dest, out = sys.argv[1:4]
    back = sys.argv[4] if len(sys.argv) > 4 else None
    for label, ret, adults in (("one-way, 1 adult", None, 1), ("round trip, 1 adult", back, 1),
                               ("round trip, 2 adults", back, 2)):
        if label != "one-way, 1 adult" and not back:
            continue
        print(f"\n{label}:")
        for line in search(key, origin, dest, out, ret, adults):
            print("   ", line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
