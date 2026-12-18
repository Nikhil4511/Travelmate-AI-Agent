"""Open-Meteo weather: real forecasts, plus climate averages for dates beyond the forecast horizon.

Honesty rules (enforced by types and tests):
- Days inside the forecast horizon are real forecasts (`kind="forecast"`, provenance LIVE, or CACHED_LIVE with the
  original `fetched_at` when served from cache).
- Days beyond the horizon are NOT forecasts. They are averages computed here from real archived observations of the same
  calendar days in recent years (`kind="climate_normal"`, provenance ESTIMATED) and the result says so.
- If the API is down and an older cached forecast exists, it is served labelled CACHED_LIVE with its age. If nothing is
  cached the call fails with a typed error. It never falls back to demo data.

Open-Meteo is free for non-commercial use without a key; attribution (CC BY 4.0) is returned with every result.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.exceptions import ProviderError, ProviderSchemaError
from app.core.logging import get_logger
from app.schemas.provider import Provenance, ProviderCapabilities, ProviderResult, ResultStatus
from app.schemas.weather import DailyWeather, WeatherQuery
from app.services.cache import JsonCache
from app.services.external import ExternalApiClient
from app.services.geocoding.base import Geocoder

logger = get_logger(__name__)

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
FORECAST_HORIZON_DAYS = 16            # Open-Meteo serves today + 15 days
NORMAL_YEARS = 5                      # how many past years feed a climate average
NORMAL_WINDOW_DAYS = 3                # each average pools +-3 calendar days around the target day
ARCHIVE_LAG_DAYS = 7                  # the newest days are not archived yet
FORECAST_TTL_SECONDS = 30 * 60
NORMAL_TTL_SECONDS = 7 * 24 * 3600
ATTRIBUTION = "Weather data by Open-Meteo.com (CC BY 4.0)"

# WMO weather interpretation codes. Dry-ish codes avoid the word "rain" (the Weather agent matches that keyword).
WMO_CONDITIONS = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "freezing fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "light freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "light freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "light rain showers", 81: "rain showers",
    82: "violent rain showers", 85: "light snow showers", 86: "snow showers", 95: "thunderstorm",
    96: "thunderstorm with hail", 99: "severe thunderstorm with hail",
}


def describe(code: Any) -> str:
    try:
        return WMO_CONDITIONS.get(int(code), "unknown conditions")
    except (TypeError, ValueError):
        return "unknown conditions"


def _num(values: list[Any], index: int) -> float | None:
    try:
        value = values[index]
    except IndexError:
        return None
    return None if value is None else float(value)


def parse_forecast(payload: Any) -> list[dict[str, Any]]:
    """Open-Meteo `daily` arrays -> plain day dicts. Days without temperatures are dropped, never invented."""
    try:
        daily = payload["daily"]
        days = daily["time"]
        out: list[dict[str, Any]] = []
        for i, day in enumerate(days):
            low, high = _num(daily["temperature_2m_min"], i), _num(daily["temperature_2m_max"], i)
            if low is None or high is None:
                continue
            probability = _num(daily.get("precipitation_probability_max", []), i)
            out.append({"day": day, "min": low, "max": high,
                        "prob": None if probability is None else int(round(probability)),
                        "condition": describe(_num(daily.get("weather_code", []), i))})
        return out
    except (KeyError, TypeError, ValueError):
        raise ProviderSchemaError() from None


def parse_archive(payload: Any) -> list[dict[str, Any]]:
    try:
        daily = payload["daily"]
        out: list[dict[str, Any]] = []
        for i, day in enumerate(daily["time"]):
            low, high = _num(daily["temperature_2m_min"], i), _num(daily["temperature_2m_max"], i)
            if low is None or high is None:
                continue
            out.append({"day": day, "min": low, "max": high, "rain_mm": _num(daily.get("precipitation_sum", []), i)})
        return out
    except (KeyError, TypeError, ValueError):
        raise ProviderSchemaError() from None


def _same_day_in_year(day: date, year: int) -> date:
    try:
        return day.replace(year=year)
    except ValueError:                      # 29 February in a non-leap year
        return day.replace(year=year, day=28)


def compute_normals(history: dict[date, tuple[float, float, float | None]], targets: list[date],
                    base_year: int, years: list[int]) -> list[dict[str, Any]]:
    """Pool the same calendar days (+-window) of past years into one average per target day."""
    out: list[dict[str, Any]] = []
    for target in targets:
        highs, lows, wet, dry = [], [], 0, 0
        for year in years:
            centre = _same_day_in_year(target, year + (target.year - base_year))
            for offset in range(-NORMAL_WINDOW_DAYS, NORMAL_WINDOW_DAYS + 1):
                sample = history.get(centre + timedelta(days=offset))
                if sample is None:
                    continue
                low, high, rain = sample
                lows.append(low)
                highs.append(high)
                if rain is not None:
                    wet, dry = (wet + 1, dry) if rain >= 1.0 else (wet, dry + 1)
        if not highs:
            continue
        share = round(100 * wet / (wet + dry)) if wet + dry else None
        out.append({"day": target.isoformat(), "min": round(sum(lows) / len(lows), 1),
                    "max": round(sum(highs) / len(highs), 1), "prob": share, "samples": len(highs),
                    "condition": _normal_condition(share)})
    return out


def _normal_condition(share: int | None) -> str:
    if share is None:
        return "climate average"
    if share < 25:
        return "climate average: mostly dry"
    if share < 55:
        return "climate average: occasional showers"
    return "climate average: frequently wet"


def _local_today(timezone: str | None, clock: Callable[[], datetime]) -> date:
    now = clock()
    if timezone:
        try:
            return now.astimezone(ZoneInfo(timezone)).date()
        except ZoneInfoNotFoundError:
            pass
    return now.astimezone(UTC).date()


def _age_text(seconds: float) -> str:
    minutes = max(int(seconds // 60), 0)
    return f"{minutes} min" if minutes < 120 else f"{minutes // 60} h"


class OpenMeteoWeatherProvider:
    name = "open_meteo"
    capabilities = ProviderCapabilities()

    def __init__(self, client: ExternalApiClient, geocoder: Geocoder, cache: JsonCache, *,
                 forecast_url: str = FORECAST_URL, archive_url: str = ARCHIVE_URL,
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._client, self._geocoder, self._cache = client, geocoder, cache
        self._forecast_url, self._archive_url, self._clock = forecast_url, archive_url, clock

    async def forecast(self, query: WeatherQuery) -> ProviderResult[DailyWeather]:
        place = await self._geocoder.geocode(query.destination)
        if place is None:
            return ProviderResult[DailyWeather](status=ResultStatus.FAILED, provider=self.name,
                                                provenance=Provenance.LIVE,
                                                error=f"Could not find a place called '{query.destination}'.")
        today = _local_today(place.timezone, self._clock)
        horizon_end = today + timedelta(days=FORECAST_HORIZON_DAYS - 1)
        days = [query.start_date + timedelta(days=i) for i in range((query.end_date - query.start_date).days + 1)]
        in_forecast = [d for d in days if today <= d <= horizon_end]
        beyond = [d for d in days if d not in in_forecast]

        notes = [f"Weather for {place.display_name} ({place.latitude:.2f}, {place.longitude:.2f})."]
        items: list[DailyWeather] = []
        any_live, any_cached = False, False
        status = ResultStatus.OK

        if in_forecast:
            rows, stored_at, from_cache, stale = await self._forecast_rows(place.latitude, place.longitude, in_forecast)
            fetched = datetime.fromtimestamp(stored_at, UTC)
            provenance = Provenance.CACHED_LIVE if from_cache else Provenance.LIVE
            any_live, any_cached = not from_cache, from_cache
            items += [self._day(r, "forecast", provenance, fetched) for r in rows]
            if from_cache and stale:
                age = _age_text((self._clock() - fetched).total_seconds())
                notes.append(f"The weather service was unreachable; this forecast is {age} old (cached).")
        if beyond:
            normals = await self._normals(place.latitude, place.longitude, beyond, today)
            if normals:
                items += [self._day(r, "climate_normal", Provenance.ESTIMATED, self._clock()) for r in normals]
                notes.append(f"Days beyond the {FORECAST_HORIZON_DAYS}-day forecast show climate averages from the "
                             f"last {NORMAL_YEARS} years, not forecasts.")
            else:
                status = ResultStatus.PARTIAL
                notes.append("Climate averages for the later dates could not be loaded.")
        if not items:
            raise ProviderError("Weather data could not be loaded.")
        provenance = (Provenance.LIVE if any_live else Provenance.CACHED_LIVE if any_cached else Provenance.ESTIMATED)
        return ProviderResult[DailyWeather](status=status, provider=self.name, provenance=provenance, items=items,
                                            disclaimer=" ".join(notes), attribution=ATTRIBUTION)

    def _day(self, row: dict[str, Any], kind: Any, provenance: Provenance, fetched: datetime) -> DailyWeather:
        return DailyWeather(provider=self.name, provenance=provenance, fetched_at=fetched,
                            day=date.fromisoformat(row["day"]), temp_min_c=row["min"], temp_max_c=row["max"],
                            precipitation_probability_pct=row["prob"], condition=row["condition"], kind=kind)

    # ------------------------------------------------------------------ forecast
    async def _forecast_rows(
        self, lat: float, lon: float, days: list[date],
    ) -> tuple[list[dict[str, Any]], float, bool, bool]:
        """(rows, stored_at timestamp, served_from_cache, served_stale_after_an_error)."""
        key = f"wx:fc:{lat:.2f},{lon:.2f}:{days[0]}:{days[-1]}"
        hit = await self._cache.get(key)
        if hit is not None:
            return hit.value, hit.stored_at, True, False
        try:
            payload = await self._client.get_json(self._forecast_url, params={
                "latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}", "timezone": "auto",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "start_date": days[0].isoformat(), "end_date": days[-1].isoformat()})
            rows = parse_forecast(payload)
        except ProviderError as exc:
            old = await self._cache.get(key, stale_ok=True)
            if old is None:
                raise
            logger.warning("weather_served_stale", error_code=exc.error_code)
            return old.value, old.stored_at, True, True
        if not rows:
            raise ProviderSchemaError()
        stored = await self._cache.set(key, rows, FORECAST_TTL_SECONDS)
        return rows, stored, False, False

    # ------------------------------------------------------------------ climate averages
    async def _normals(self, lat: float, lon: float, days: list[date], today: date) -> list[dict[str, Any]]:
        key = f"wx:nm:{lat:.1f},{lon:.1f}:{days[0]}:{days[-1]}:{today.year}"
        hit = await self._cache.get(key)
        if hit is not None:
            return hit.value
        base_year = days[0].year
        newest_complete = (today - timedelta(days=ARCHIVE_LAG_DAYS)).year - 1
        years = [newest_complete - i for i in range(NORMAL_YEARS)]
        pad = timedelta(days=NORMAL_WINDOW_DAYS)

        async def one(year: int) -> list[dict[str, Any]]:
            start = _same_day_in_year(days[0], year) - pad
            end = _same_day_in_year(days[-1], year + (days[-1].year - base_year)) + pad
            payload = await self._client.get_json(self._archive_url, params={
                "latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}", "timezone": "auto",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum",
                "start_date": start.isoformat(), "end_date": end.isoformat()})
            return parse_archive(payload)

        results = await asyncio.gather(*(one(y) for y in years), return_exceptions=True)
        history: dict[date, tuple[float, float, float | None]] = {}
        usable = 0
        for outcome in results:
            if isinstance(outcome, ProviderError):
                logger.warning("weather_archive_failed", error_code=outcome.error_code)
                continue
            if isinstance(outcome, BaseException):
                raise outcome
            usable += 1
            for row in outcome:
                history[date.fromisoformat(row["day"])] = (row["min"], row["max"], row["rain_mm"])
        if usable < 2:                                   # too few years for an honest average
            return []
        rows = compute_normals(history, days, base_year, years)
        if rows:
            await self._cache.set(key, rows, NORMAL_TTL_SECONDS)
        return rows
