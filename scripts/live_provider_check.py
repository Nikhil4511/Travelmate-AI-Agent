"""Live check of the REAL data providers (OpenStreetMap places, Open-Meteo weather). Needs internet, NO API keys.

Checks, in order:
  1. Geocoding (Open-Meteo geocoder, then Nominatim): "Lisbon" is found, nonsense is "not found" (not an error)
  2. Weather: a real forecast for the next 5 days (provenance live, kind forecast, plausible temperatures)
  3. Weather: dates ~100 days out are labelled climate averages, never forecasts (provenance estimated)
  4. Places (Overpass): real attractions and restaurants near Lisbon, attribution present, no invented ratings
  5. Cache: the same places search again is served from the cache (provenance cached_live, no second API call)
  6. Currency: a real exchange rate (Frankfurter / ECB) converts EUR to USD and INR plausibly, and is then cached
  7. Flights and hotels are still DEMO and carry the demo disclaimer

Usage (repo root, backend venv active):   python scripts/live_provider_check.py
Exit codes: 0 all passed, 1 a check failed, 2 BLOCKED (the network could not be reached at all).
No secret is read or printed. Public servers are rate limited: this script makes about 10 requests in total.
"""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from pathlib import Path

if not (3, 12) <= sys.version_info[:2] < (3, 14):
    sys.exit(f"Python {sys.version_info.major}.{sys.version_info.minor} is not supported. Use Python 3.12 (64-bit).")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


class CheckFailed(Exception):
    pass


def require(condition: object, message: str) -> None:
    if not condition:
        raise CheckFailed(message)


async def run() -> int:
    from app.core.config import Settings
    from app.core.exceptions import ProviderError
    from app.schemas.discovery import DiscoveryQuery, PlaceCategory
    from app.schemas.provider import Provenance
    from app.schemas.travel import FlightQuery, HotelQuery
    from app.schemas.weather import WeatherQuery
    from app.services.cache import MemoryCache
    from app.services.registry import build_data_providers

    settings = Settings(_env_file=None, environment="development", llm_enabled=False,
                        nominatim_user_agent=os.environ.get("NOMINATIM_USER_AGENT", "TravelMateAI-livecheck/0.1"))
    providers = build_data_providers(settings, MemoryCache())
    failures, reachable = 0, False
    today = date.today()

    async def step(label: str, body: Callable[[], Awaitable[str]], *, network: bool = True) -> None:
        nonlocal failures, reachable
        try:
            print(f"  OK  {label}: {await body()}")
            reachable = reachable or network
        except CheckFailed as exc:
            failures += 1
            print(f" FAIL {label}: {exc}")
        except ProviderError as exc:
            failures += 1
            print(f" FAIL {label}: provider error [{exc.error_code}] {exc.message}")

    async def geocoding() -> str:
        geocoder = providers.geocoder
        if geocoder is None:
            raise CheckFailed("no geocoder configured")
        found = await geocoder.geocode("Lisbon")
        if found is None or "Portugal" not in found.display_name:
            raise CheckFailed(f"unexpected match: {found}")
        require(38.5 < found.latitude < 39.0 and -9.4 < found.longitude < -8.9, "coordinates are not Lisbon's")
        nothing = await geocoder.geocode("Zzqxvbnmlkjh Nowhereville")
        require(nothing is None, "nonsense should be 'not found', not a match")
        return f"{found.display_name} ({found.latitude:.2f}, {found.longitude:.2f}) via {found.provider}"

    async def forecast() -> str:
        result = await providers.weather.forecast(
            WeatherQuery(destination="Lisbon", start_date=today + timedelta(days=1),
                         end_date=today + timedelta(days=5)))
        require(result.items, f"no days returned: {result.error}")
        require(result.provenance is Provenance.LIVE and all(d.kind == "forecast" for d in result.items),
                "near-term days must be live forecasts")
        require(all(-30 <= d.temp_min_c <= d.temp_max_c <= 55 for d in result.items), "implausible temperatures")
        require(result.attribution and "Open-Meteo" in result.attribution, "attribution missing")
        first = result.items[0]
        span = f"{first.temp_min_c:.0f}-{first.temp_max_c:.0f} C"
        return f"{len(result.items)} days, {first.day}: {span}, {first.condition}"

    async def normals() -> str:
        start = today + timedelta(days=100)
        result = await providers.weather.forecast(
            WeatherQuery(destination="Lisbon", start_date=start, end_date=start + timedelta(days=3)))
        require(result.items, f"no climate averages returned: {result.error}")
        require(all(d.kind == "climate_normal" and d.provenance is Provenance.ESTIMATED for d in result.items),
                "far-future days must be labelled climate averages, never forecasts")
        return f"{len(result.items)} days labelled climate_normal / estimated"

    query = DiscoveryQuery(destination="Lisbon", categories=(PlaceCategory.ATTRACTION, PlaceCategory.RESTAURANT),
                           limit_per_category=5)

    async def places() -> str:
        result = await providers.discovery.search(query)
        kinds = {p.category for p in result.items}
        require(PlaceCategory.ATTRACTION in kinds and PlaceCategory.RESTAURANT in kinds,
                f"expected attractions and restaurants, got {sorted(k.value for k in kinds)} ({result.error})")
        require(result.provenance is Provenance.LIVE, f"first search should be live, was {result.provenance}")
        require(result.attribution and "OpenStreetMap" in result.attribution, "OSM attribution missing")
        require(all(p.rating is None for p in result.items), "OpenStreetMap has no ratings; none may appear")
        sample = ", ".join(p.name for p in result.items[:3])
        return f"{len(result.items)} places, e.g. {sample}"

    async def cached() -> str:
        result = await providers.discovery.search(query)
        require(result.provenance is Provenance.CACHED_LIVE, f"expected cached_live, got {result.provenance}")
        return "second search served from cache (cached_live)"

    async def currency() -> str:
        from decimal import Decimal

        usd = await providers.converter.convert(Decimal(100), "EUR", "USD")
        inr = await providers.converter.convert(Decimal(100), "EUR", "INR")
        require(usd.provenance is Provenance.LIVE and usd.source, f"expected a live rate, got {usd.provenance}")
        require(Decimal(70) < usd.amount < Decimal(180), f"100 EUR = {usd.amount} USD is implausible")
        require(Decimal(4000) < inr.amount < Decimal(20000), f"100 EUR = {inr.amount} INR is implausible")
        again = await providers.converter.convert(Decimal(100), "EUR", "USD")
        require(again.provenance is Provenance.CACHED_LIVE, "second conversion should come from the cache")
        return f"100 EUR = {usd.amount} USD, {inr.amount} INR ({usd.source}, {usd.rate_date})"

    async def demo_flights_hotels() -> str:
        flights = await providers.flights.search(
            FlightQuery(origin="Delhi", destination="Lisbon", depart_date=today + timedelta(days=30)))
        hotels = await providers.hotels.search(
            HotelQuery(destination="Lisbon", check_in=today + timedelta(days=30),
                       check_out=today + timedelta(days=33)))
        require(flights.provenance is Provenance.DEMO and hotels.provenance is Provenance.DEMO, "must stay demo")
        require(flights.disclaimer and hotels.disclaimer, "demo results must carry a disclaimer")
        return "demo, with disclaimer (no credentials configured)"

    try:
        await step("geocoding", geocoding)
        await step("weather forecast", forecast)
        await step("weather climate averages", normals)
        await step("places (OpenStreetMap)", places)
        await step("places cache", cached)
        await step("currency (Frankfurter)", currency)
        await step("flights/hotels stay demo", demo_flights_hotels, network=False)
    finally:
        await providers.aclose()
    if not reachable:
        print("BLOCKED: no external API could be reached (check your internet, proxy or firewall).")
        return 2
    print("RESULT: all live provider checks passed" if not failures else f"RESULT: {failures} check(s) failed")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
