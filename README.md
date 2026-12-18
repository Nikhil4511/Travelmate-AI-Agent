# TravelMate AI

**An India-only, multi-agent AI travel planner.** Tell it where you are travelling from, where to and when. A team of cooperating AI agents plans flights, a stay, places to visit, a budget and a day-by-day itinerary on a map.

![Landing page](docs/images/landing.png)

## Why this project

Planning a trip means juggling flights, hotels, weather, places and money in a dozen tabs. TravelMate AI puts that in one flow and, importantly, **tells you where every number comes from**. Each result carries a badge: *Live* (from a provider), *Estimate*, *AI notes* or *Sample*. Nothing is passed off as live data when it is not.

## Features

### Planning a trip
- **Four ways to start:** a quick form (about 30 seconds), **plan with chat** ("plan a trip from Kanpur to Goa for 4 days in business class"), a step-by-step custom trip, or browse **trip ideas** (Kerala, Manali, Varanasi and more) and build a trip from a card.
- **Landing page mode pills:** Whole trip, Flights, Stays, **Trains** and Places, so you can start from what you need most.
- **Multi-agent planning:** coordinator, destination research, weather, flights, hotels, places, budget, itinerary, critic and final agents, orchestrated with LangGraph. The coordinator can ask you a follow-up question when something is unclear.
- **Background jobs:** plans run in a worker (Redis + ARQ) and the UI shows progress while it polls.
- **Revision loop:** a critic agent reviews the itinerary and can send it back for changes before you see it.

### Travel options
- **Flights:** round trip or one way, cabin class, travellers, take-off and landing airports (SerpApi / Google Flights).
- **Hotels:** stays for your dates from a provider, with the price shown only when it is real.
- **Trains:** there is no train search or booking. A **Trains** pill on the landing page and a **Trains tab** on Flights & hotels open the **IRCTC website** directly in a new tab.
- **Places and weather:** places to visit (OpenStreetMap), weather for your dates (Open-Meteo), and a map of the itinerary.
- **Budget:** INR by default, plus neighbouring-country currencies, USD and EUR; shows how many travellers the budget covers.

### Your trips
- **Itinerary, map and budget pages**, a dashboard, and **saved trips** you can open, duplicate, delete or export as **PDF**.
- **Destination explorer:** photos, highlights and "read more" links related to your trip only.
- **Community tips:** real experiences posted by users, plus tips found on the web for a destination.
- **Profile and security:** account details, password change and reset, log out of all devices.
- **Admin page:** platform overview and health, visible only to admins (the backend enforces the role).

### Honest data
- Every result carries a badge: **Live**, **Estimate**, **AI notes** or **Sample**. Missing prices show "Live price not available". Nothing is passed off as live when it is not, and no demo or sample prices are shown as real.

### Look and feel
- **Two colour themes:** **Indian** (warm saffron, cream and deep indigo with teal accents) and **Sky blue** (the original look). Both have the same layout and features; only the colours differ.
- **Theme picker** in the header, remembered in the web address (`?theme=india` or `?theme=sky`). The default is set with `UI_THEME` in `.env`.
- **Dark mode** that follows the device, a **live date and time** (hours and minutes) above the header, and calm, flat buttons.
- **Phone friendly:** the header wraps and the hero artwork never covers the headline.
- **How-to-plan page** with an autoplaying screen recording, plus a clickable **Terms & Privacy** page.
- Subtle animations that respect the reduced-motion setting. The interface is in English only.

### Safety and payments
- **Account safety:** repeated wrong passwords lock an account for a growing time (15 min, 1 h, 4 h ... up to 24 h), with rate limiting and session login.
- **Test payments:** a real-style checkout flow in Razorpay **test mode** (no real money, no card data collected). Live keys are refused in code on purpose, because TravelMate does not book or deliver anything.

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
| Payments | Razorpay Payment Links (test mode only) |
| Ops | Docker, Docker Compose, Caddy, GitHub Actions CI |
| Quality | pytest (backend and frontend), Streamlit AppTest, ruff, mypy |

## Engineering highlights

- **Honest data:** provenance badges are shared between backend and frontend; missing prices are withheld, never invented.
- **Security:** session auth through a backend-for-frontend, rate limiting, account lockout that grows with repeated failures, signed payment webhooks (HMAC), secrets only from environment variables, log redaction (tested), a written security audit in `docs/SECURITY_AUDIT.md`. Postgres and Redis are not published to the host.
- **Tests:** more than 880 backend tests (real PostgreSQL and Redis in integration tests), 100+ frontend tests and Playwright end-to-end flows; CI runs lint, type checks, security scans and tests on every push.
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

Full code map: [docs/CODE_GUIDE.md](docs/CODE_GUIDE.md). Set the default theme with `UI_THEME=india` or `sky`.

On Windows see `docs/DEVELOPMENT_WINDOWS.md`. To deploy, see `docs/DEPLOYMENT.md` (a server with Docker Compose) or `docs/RAILWAY_DEPLOY.md` (Railway).

Optional test payments: set `PAYMENT_PROVIDER=razorpay` with your own **test** keys (`rzp_test_...`) in `.env` or your host's variables. Never commit keys.

## Project layout

```
backend/    FastAPI app, agents, LangGraph workflow, services, migrations, tests
frontend/   Streamlit pages, components, styles, tests
deploy/     Caddy reverse proxy config
docs/       CODE_GUIDE (start here), architecture, security audit, providers, deployment guides
e2e/        Playwright end-to-end flows
scripts/    Env generator, health and live-provider check scripts
```

## Status and limits

- Flight prices are shown "as quoted by the provider"; whether that is per person or total is not yet confirmed.
- Booking and payment are demo only. The Razorpay test flow is covered by tests with a fake provider; a real Razorpay test call has not been run in the build environment.
- Trains: no search or booking; a Trains pill and tab open the IRCTC website.
- Some live checks (real photo search, live currency rates) were not run in the build environment; run `scripts/live_provider_check.py` on your machine.
- India only.

## Author

Nikhil Pal. Built with AI-assisted development; the development history is in `DEVELOPMENT_LOG.md` and requirements status in `REQUIREMENTS_CHECKLIST.md`.
