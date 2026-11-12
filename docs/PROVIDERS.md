# Data providers (Phase 8)

| Area | Provider | Real? | Key needed | Configure |
|---|---|---|---|---|
| Weather | Open-Meteo forecast + archive | Real | No (free, non-commercial) | `WEATHER_PROVIDER=open_meteo` |
| Places, attractions, restaurants, cafes, shops, experiences | OpenStreetMap via Overpass | Real | No | `DISCOVERY_PROVIDER=osm` |
| Geocoding (name -> coordinates) | Open-Meteo geocoder, then Nominatim | Real | No | automatic (needs either of the above) |
| Currency conversion | Frankfurter (ECB reference rates) | Real (daily rates, ~30 currencies) | No | `CURRENCY_PROVIDER=frankfurter` (`none` = same currency only) |
| Flights | Demo | **No, sample data** | Amadeus (later) | `FLIGHTS_PROVIDER=demo` |
| Hotels | Demo | **No, sample data** | Amadeus (later) | `HOTELS_PROVIDER=demo` |

Set `WEATHER_PROVIDER=demo` / `DISCOVERY_PROVIDER=demo` for fully offline development.

## Honesty rules (enforced by types and tests)
- Every item carries a provenance: `live`, `cached_live` (real, saved copy with its age), `estimated` (our own calculation),
  `demo` (fictional). `ProviderResult` refuses a DEMO result without a disclaimer and refuses mixed provenance.
- Weather: days within 16 days are real forecasts. Later days are **climate averages** from the last 5 years of archived
  observations, labelled `climate_normal` / `estimated`, never presented as forecasts.
- Places: OpenStreetMap has no ratings or prices, so none are shown. Opening hours appear only for simple schedules.
  Visit durations are planning defaults. Required credit is returned as `attribution` and **must be shown in the UI**
  ("Place data (c) OpenStreetMap contributors (ODbL)"; "Weather data by Open-Meteo.com (CC BY 4.0)").
- No provider ever falls back to demo data silently. If the live API is down: a saved copy is used and labelled with its age;
  if there is none, the stage fails with a typed error and the plan is `partial`.
- **Demo flight/hotel prices are never displayed as prices.** UI and API must format money with
  `app.schemas.presentation.price_display()`: demo amounts are withheld and replaced by "Sample data (not a real price)";
  unknown provenance fails closed the same way; estimates are shown as "estimate"; cached data shows its age.
  `data_badges(plan.data_sources)` gives the per-area badge (Live / Real (saved copy) / Estimate / AI notes / Sample data).

## Robustness (`ExternalApiClient`, `cache.py`)
- Timeouts (`PROVIDER_TIMEOUT_SECONDS`), bounded retries with backoff for 5xx / network / timeout / 429 (`Retry-After` honoured, capped),
  response size cap, per-client concurrency limit, Nominatim spacing of 1 request/second, no redirects.
- Typed errors only; upstream text is never put into user messages or logs with secrets.
- Cache: forecast 30 min, climate averages 7 days, places 24 h, geocoding long-lived. Redis-backed when available; a dead cache is a
  miss, never an outage. Stale-if-error serves an expired copy (up to 7 days) labelled `cached_live` with its age.
- Overpass: several community mirrors are tried in turn (same OSM data). Queries contain only numbers and constants, never user text.
- Fair use: public OSM servers are shared. Set `NOMINATIM_USER_AGENT` to identify your app with a contact (enforced in production).
  For heavy traffic run your own Overpass/Nominatim or use a commercial provider.

## Adding a real flight or hotel provider later
1. Implement `FlightProvider` / `HotelProvider` (`services/flights/base.py`, `services/hotels/base.py`): return
   `ProviderResult` items with `Provenance.LIVE` and set capabilities honestly.
2. Use `ExternalApiClient` for HTTP (timeouts, retries, typed errors) and `JsonCache` for caching.
3. Add one branch to `get_flight_provider` / `get_hotel_provider` in `services/registry.py` and the setting value to `config.py`.
Agents, the budget, the graph and the UI do not change: they already read provenance and `price_display()` handles the label.

## Verifying against the real services (needs internet; no keys)
```powershell
python scripts\live_provider_check.py
```
Expected: `OK` lines for geocoding, weather forecast, climate averages, places, places cache and currency, then
`OK  flights/hotels stay demo`, then `RESULT: all live provider checks passed`. Exit code `2` = BLOCKED (network unreachable).

## Currency (Phase 9)
- Rates come from Frankfurter (ECB reference rates, updated once per working day), cached 6 h; an expired saved rate (<= 7 days) is used
  when the service is down and labelled `cached_live`. Without any rate the amount is **not** converted: the budget lists it under
  `unconverted` and is marked incomplete. A currency the ECB does not publish behaves the same way.
- The budget states the rate, its date and its source in its notes. Frankfurter v1 is documented as deprecated but still working;
  the URL is a constructor argument so v2 can be adopted without redesign (the live check will show if v1 stops answering).
