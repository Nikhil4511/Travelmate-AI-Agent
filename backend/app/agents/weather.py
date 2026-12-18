"""Weather Agent. Deterministic suitability rules; keeps forecasts and climate averages clearly apart."""

from __future__ import annotations

from app.agents.base import AgentResult, execute, failed, needs_input, ok
from app.schemas.agents import DayAssessment, TravelRequest, WeatherReport
from app.schemas.provider import ResultStatus
from app.schemas.weather import DailyWeather, WeatherQuery
from app.services.weather.base import WeatherProvider

AGENT = "weather"
RAIN_PROBABILITY_LIMIT = 60
HOT_C, COLD_C = 35.0, 0.0
BAD_WORDS = ("rain", "storm", "snow", "thunder", "hail")
INDOOR_ALTERNATIVES = ["museums and galleries", "covered markets", "cafes and long meals", "indoor workshops"]


def assess_day(day: DailyWeather) -> DayAssessment:
    reasons: list[str] = []
    probability = day.precipitation_probability_pct
    if probability is not None and probability >= RAIN_PROBABILITY_LIMIT:
        reasons.append(f"precipitation probability {probability}%")
    if any(word in day.condition.lower() for word in BAD_WORDS):
        reasons.append(f"conditions: {day.condition}")
    if day.temp_max_c >= HOT_C:
        reasons.append(f"very hot ({day.temp_max_c:.0f} °C)")
    if day.temp_min_c <= COLD_C:
        reasons.append(f"freezing ({day.temp_min_c:.0f} °C)")
    suitable = not reasons
    return DayAssessment(weather=day, outdoor_suitable=suitable, reasons=reasons,
                         alternatives=[] if suitable else list(INDOOR_ALTERNATIVES))


async def run_weather_agent(provider: WeatherProvider, request: TravelRequest) -> AgentResult[WeatherReport]:
    async def body() -> AgentResult[WeatherReport]:
        destination, start, end = request.destination, request.start_date, request.end_date
        if not (destination and start and end):
            return needs_input(AGENT, [n for n, v in (("destination", destination), ("start date", start),
                                                      ("end date", end)) if not v])
        result = await provider.forecast(WeatherQuery(destination=destination, start_date=start, end_date=end))
        if result.status is ResultStatus.FAILED:
            return failed(AGENT, result.error or "Weather lookup failed.", "provider_error")
        days = [assess_day(d) for d in sorted(result.items, key=lambda d: d.day)]
        kinds = {d.weather.kind for d in days}
        data_kind = "none" if not kinds else ("mixed" if len(kinds) > 1 else next(iter(kinds)))
        notes: list[str] = []
        if data_kind in ("climate_normal", "mixed"):
            notes.append("Climate averages describe a typical year for these dates; they are NOT a forecast.")
        if not days:
            notes.append("No weather data was available for these dates.")
        report = WeatherReport(provider=result.provider, provenance=result.provenance, disclaimer=result.disclaimer,
                               data_kind=data_kind, days=days, notes=notes,
                               attribution=result.attribution)
        return ok(AGENT, report, warnings=[result.disclaimer] if result.disclaimer else [])

    return await execute(AGENT, body)
