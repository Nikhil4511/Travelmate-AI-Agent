"""LIVE check of the SerpApi flight and hotel providers. Uses YOUR key from backend\\.env and spends 2 searches.

Run from the project root with the BACKEND venv:   python scripts\\live_serpapi_check.py
Never prints the key. Prints what came back so you can compare it with Google Flights/Hotels in a browser.
"""

from __future__ import annotations

import asyncio
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def load_key() -> str:
    env = ROOT / "backend" / ".env"
    if not env.exists():
        return ""
    for line in env.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("SERPAPI_API_KEY="):
            return line.split("=", 1)[1].split(" #")[0].strip().strip('"').strip("'")
    return ""


async def main() -> int:
    from app.schemas.travel import FlightQuery, HotelQuery
    from app.services.cache import MemoryCache
    from app.services.external import ExternalApiClient
    from app.services.flights.serpapi import SerpApiFlightProvider
    from app.services.hotels.serpapi import SerpApiHotelProvider
    from pydantic import SecretStr

    key = load_key()
    if not key:
        print("FAIL  SERPAPI_API_KEY is empty in backend\\.env")
        return 1
    client = ExternalApiClient("serpapi", user_agent="TravelMateAI/live-check", timeout_seconds=30, max_retries=1)
    start = date.today() + timedelta(days=45)
    failed = False
    try:
        flights = await SerpApiFlightProvider(client, MemoryCache(), SecretStr(key)).search(
            FlightQuery(origin="Delhi", destination="Mumbai", depart_date=start, currency="INR"))
        if flights.status.value == "ok" and flights.items:
            top = flights.items[0]
            print(f"OK    flights: {len(flights.items)} options, first: {top.airline} {top.flight_number} "
                  f"{top.price} {top.currency}, {top.stops} stop(s), {top.duration_minutes} min")
        else:
            failed = True
            print(f"FAIL  flights: status={flights.status.value} items={len(flights.items)} error={flights.error}")
        hotels = await SerpApiHotelProvider(client, MemoryCache(), SecretStr(key)).search(
            HotelQuery(destination="Mumbai", check_in=start, check_out=start + timedelta(days=2), currency="INR"))
        if hotels.items:
            top = hotels.items[0]
            print(f"OK    hotels: {len(hotels.items)} options, first: {top.name} {top.price_per_night} "
                  f"{top.currency}/night, rating={top.rating}")
        else:
            failed = True
            print("FAIL  hotels: no options returned")
    except Exception as exc:  # noqa: BLE001 - diagnostics only
        failed = True
        print(f"FAIL  {type(exc).__name__}: {getattr(exc, 'message', exc)}")
    finally:
        await client.aclose()
    print("RESULT:", "live SerpApi checks FAILED" if failed else "live SerpApi checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
