# TravelMate AI

**An India-only, multi-agent AI travel planner.** Tell it where you are travelling from, where to and when. A team of cooperating AI agents plans flights, a stay, places to visit, a budget and a day-by-day itinerary on a map.

![Landing page](docs/images/landing.png)

## Why this project

Planning a trip means juggling flights, hotels, weather, places and money in a dozen tabs. TravelMate AI puts that in one flow and, importantly, **tells you where every number comes from**. Each result carries a badge: *Live* (from a provider), *Estimate*, *AI notes* or *Sample*. Nothing is passed off as live data when it is not.

## Features

- **Four ways to start:** quick form (30 seconds), plan with chat ("plan a trip from Kanpur to Goa for 4 days in business class"), a step-by-step custom trip, or browse trip ideas.
- **Multi-agent planning:** coordinator, destination research, weather, flights, hotels, budget, itinerary, critic and final agents, orchestrated with LangGraph.
- **Flights:** round trip or one way, cabin class, travellers, take-off and landing airports (SerpApi / Google Flights).
- **Budget:** INR by default, plus neighbouring-country currencies, USD and EUR; shows how many travellers the budget covers.
- **Explore:** photos and "read more" links related to your trip only.
- **Itinerary + map**, saved trips, community tips, PDF export, light/dark theme.
- **Background jobs:** plans run in a worker (Redis + ARQ) and the UI polls for progress.
- **Booking and payment are a demo** and are labelled as such.

| How to plan | New trip preferences |
|---|---|
| ![How to plan](docs/images/guide.png) | ![Preferences](docs/images/preferences.png) |

## Architecture

```mermaid
flowchart LR
    U[User] --> FE[Streamlit frontend]
    FE -->|REST, session auth| API[FastAPI backend]
    API --> PG[(PostgreSQL)]
    API --> RD[(Redis)]
    RD --> W[ARQ worker]
    W --> G[LangGraph workflow]
    G --> A1[Coordinator]
    G --> A2[Destination / Weather / Flights / Hotels]
    G --> A3[Budget / Itinerary]
    G --> A4[Critic and Final]
    A2 --> EXT[SerpApi, Open-Meteo, OpenStreetMap, FX rates]
    G --> LLM[OpenAI via LiteLLM]
    G --> PG
```

A supervisor node routes work between agents. A critic agent reviews the itinerary and can send it back for revision. Workflow state is checkpointed in PostgreSQL.

## Tech stack

| Area | Tools |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy, Alembic |
| AI | LangChain, LangGraph, LiteLLM / OpenAI, optional Google ADK specialist, LangSmith tracing |
| Data | PostgreSQL, Redis, ARQ worker |
| Frontend | Streamlit with custom CSS |
| Providers | SerpApi (flights, hotels), Open-Meteo (weather), OpenStreetMap (places), Frankfurter / ExchangeRate-API (currency) |
| Ops | Docker, Docker Compose, Caddy |
| Quality | pytest (backend and frontend), Streamlit AppTest, ruff, mypy |

## Engineering highlights

- **Honest data:** provenance badges are shared between backend and frontend; missing prices are withheld, never invented.
- **Security:** session auth through a backend-for-frontend, rate limiting, secrets only from environment variables, log redaction (tested), a written security audit in `docs/SECURITY_AUDIT.md`. Postgres and Redis are not published to the host.
- **Tests:** about 870 backend tests (real PostgreSQL and Redis in integration tests) and 115 frontend tests; lint and type checks are clean.
- **Observability:** structured logs and optional LangSmith traces (`docs/OBSERVABILITY.md`).

## Run locally

Requires Docker.

```bash
python scripts/generate_env.py        # creates .env with random secrets (never commit it)
docker compose build
docker compose up -d
```

Open http://localhost:8501 (frontend) and http://localhost:8000/docs (API). Add your own keys to `.env` to enable AI and live prices:

```
LLM_ENABLED=true
OPENAI_API_KEY=...
FLIGHTS_PROVIDER=serpapi
SERPAPI_API_KEY=...
```

Without keys the app still runs, with AI and live flight/hotel features off.

On Windows see `docs/DEVELOPMENT_WINDOWS.md`; for deployment see `docs/DEPLOYMENT.md`.

## Project layout

```
backend/    FastAPI app, agents, LangGraph workflow, services, migrations, tests
frontend/   Streamlit pages, components, styles, tests
deploy/     Caddy reverse proxy config
docs/       Architecture, security audit, providers, deployment
scripts/    Env generator, health and live-provider check scripts
```

## Status and limits

- Flight prices are shown "as quoted by the provider"; whether that is per person or total is not yet confirmed.
- Booking and payment are demo only.
- Some live checks (real photo search, live currency rates) were not run in the build environment; run `scripts/live_provider_check.py` on your machine.
- India only.

## Author

Nikhil Pal. Built with AI-assisted development; the development history is in `DEVELOPMENT_LOG.md` and requirements status in `REQUIREMENTS_CHECKLIST.md`.
