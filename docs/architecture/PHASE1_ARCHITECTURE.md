# TravelMate AI: Phase 1 Architecture

Status: **Phase 1 complete, awaiting approval.** No application code is written in this phase.
Nothing here has been executed or version-tested yet; items marked **[VERIFY P2]** must be checked against official docs and a real `pip` resolve in Phase 2 before we rely on them.

---

## 1. Requirement Analysis

### 1.1 Functional requirements (grouped)

| Group | Requirements |
|---|---|
| Identity | Register, login, logout, forgot/reset password, profile, preferences, roles (user, admin) |
| Trip planning | 14-field wizard (optional fields skippable), domestic and international, multi-agent research, budget, itinerary, validation |
| Research | Destination discovery, flights, hotels, weather, restaurants, attractions, coordinates |
| Presentation | Day-wise timeline, Folium map, Plotly budget analytics, comparison tables, PDF export |
| Interaction | Trip-scoped AI chat (edit day, cheaper hotel, add day, reduce budget), regenerate a single day |
| Persistence | Saved trips, duplicate, edit, delete, conversation history, recent searches, saved places |
| Operations | Admin dashboard, LangSmith tracing/evals, feedback, cost tracking |

### 1.2 Non-functional requirements

- **Truthfulness:** no invented prices, ratings, availability, or URLs. Every data point carries provenance.
- **Security:** backend-enforced authorization, prompt-injection resistance, no secrets in the browser.
- **Reliability:** timeouts, retries, partial-result tolerance (one failed provider must not kill the plan).
- **Observability:** every agent run traceable; cost and latency measurable.
- **Maintainability:** strict frontend/backend separation, provider adapters, typed contracts.
- **Frontend constraint:** Streamlit + HTML/CSS/JS only (no React/Next/Tailwind/Node).

### 1.3 Key observations that shape the design

1. **A plan takes minutes, not seconds.** A multi-agent run with several external APIs cannot live inside a single HTTP request. It must run as a background job with progress polling.
2. **Not every "agent" should be an LLM.** Budget math, currency conversion, routing, and provider calls are deterministic. Using an LLM there adds cost, latency, and error risk. We use *LLM-reasoning agents* only where judgment is needed (coordinator, destination research, itinerary, critic, final response) and *deterministic tool nodes with optional LLM summarisation* elsewhere.
3. **Live hotel and flight data is the hardest dependency.** Many providers need partner approval or have changed programs. We design provider interfaces with *capability flags* so the app degrades honestly (see section 9).
4. **Streamlit cannot set HttpOnly cookies and re-runs its script on every interaction.** This drives the auth and progress-polling designs (sections 10 and 11).
5. **Google ADK and LangChain/LangGraph may have conflicting dependency pins** (pydantic, openai, litellm). This is the biggest technical risk; see section 6.

---

## 2. Complete System Architecture

```mermaid
flowchart LR
    subgraph Client["Browser"]
        UI["Streamlit UI<br/>custom CSS / JS components"]
    end

    subgraph Edge["Reverse proxy (Caddy/Nginx), TLS, same origin"]
        RP["/ (Streamlit)  and  /api (FastAPI)"]
    end

    subgraph FE["Frontend container"]
        ST["Streamlit server<br/>(BFF: holds tokens server-side,<br/>calls API with Authorization header)"]
    end

    subgraph BE["Backend container"]
        API["FastAPI<br/>auth, trips, chat, admin, exports"]
        MW["Middleware: rate limit, request-id,<br/>security headers, CORS, structured logging"]
    end

    subgraph WK["Worker container"]
        W["Async worker (ARQ)<br/>runs LangGraph workflow"]
        LG["LangGraph supervisor graph"]
        ADK["ADK adapter<br/>(Google ADK + LiteLLM)"]
        TL["LangChain tools"]
    end

    PG[("PostgreSQL<br/>app data + LangGraph checkpoints")]
    RD[("Redis<br/>cache, queue, rate limits, run events")]
    OAI["OpenAI API"]
    LS["LangSmith"]
    EXT["External providers<br/>flights, hotels, weather, OSM, routing, FX, images"]

    UI --> RP --> ST
    RP --> API
    ST -->|"HTTPS + bearer token"| API
    API --> MW
    API --> PG
    API --> RD
    API -->|"enqueue run"| RD
    RD --> W
    W --> LG
    LG --> TL --> EXT
    LG --> ADK --> OAI
    LG --> OAI
    LG --> PG
    LG -.->|"traces (redacted)"| LS
    W --> RD
```

**Why this shape**

- **Streamlit as a BFF (backend-for-frontend):** the Streamlit *server* (not the browser) talks to FastAPI. Tokens and API calls stay server-side, so the browser never holds an API credential. FastAPI remains an independent API that any other client could use.
- **Worker separated from API:** long LangGraph runs do not block API workers, can be retried, and survive an API restart (state is checkpointed in Postgres).
- **Postgres for checkpoints:** one durable store for both app data and workflow state, so interrupt/resume (human-in-the-loop) works across restarts.
- **Redis:** cache (provider responses), job queue, rate-limit counters, and short-lived run-event streams for the progress UI.

**Trade-off:** more containers (frontend, backend, worker, postgres, redis, proxy) than a monolith. Justification: this is what makes it "production-minded" and it is the architecture interviewers will probe. A `docker compose up` hides the complexity.

---

## 3. Multi-Agent Architecture

```mermaid
flowchart TD
    START([START]) --> COORD["1. Travel Coordinator<br/>(LLM, structured output)"]
    COORD --> VAL{"Requirements<br/>complete?"}
    VAL -- "No: interrupt()" --> ASK["Ask user clarification<br/>(human-in-the-loop)"]
    ASK --> COORD
    VAL -- Yes --> DEST["2. Destination Research<br/>(ADK agent)"]
    DEST --> FAN{{"Parallel fan-out"}}
    FAN --> FLT["3. Flight Research<br/>(tool node)"]
    FAN --> HTL["4. Hotel Research<br/>(tool node)"]
    FAN --> WTH["5. Weather<br/>(tool node)"]
    FAN --> LOC["6. Local Discovery<br/>(ADK agent + OSM tools)"]
    FLT --> JOIN{{"Join / barrier"}}
    HTL --> JOIN
    WTH --> JOIN
    LOC --> JOIN
    JOIN --> BUD["7. Budget Optimization<br/>(pure Python + LLM suggestions)"]
    BUD --> ITI["8. Itinerary Planning<br/>(LLM + routing tools)"]
    ITI --> CRIT["9. Critic / Validation<br/>(deterministic checks + LLM)"]
    CRIT --> REV{"Issues found and<br/>revisions < max?"}
    REV -- "Yes, route to owner" --> ITI
    REV -- "Budget issue" --> BUD
    REV -- No --> APPR["Human approval<br/>interrupt()"]
    APPR -- Approved --> FIN["10. Final Response<br/>(validated JSON)"]
    APPR -- "Changes requested" --> ITI
    FIN --> END([END])
```

### Agent catalogue

| # | Agent | Type | LLM? | Framework | Tools / data | Output (Pydantic) |
|---|---|---|---|---|---|---|
| 1 | Travel Coordinator | Reasoning | Yes (small model, structured output) | LangChain | none | `TravelRequest`, `MissingFields` |
| 2 | Destination Research | Reasoning | Yes | **Google ADK** | web/place tools, geocoder | `DestinationReport` (with sources) |
| 3 | Flight Research | Tool-driven | Optional summary only | LangChain tools | Flight provider adapter | `list[FlightOption]` |
| 4 | Hotel Research | Tool-driven | Optional summary only | LangChain tools | Hotel provider adapter | `list[HotelOption]` |
| 5 | Weather | Tool-driven | Optional summary only | LangChain tools | Weather adapter | `WeatherReport` (forecast vs climate-normals flagged) |
| 6 | Local Discovery | Reasoning + tools | Yes | **Google ADK** | Overpass, Nominatim | `list[Place]` with coordinates |
| 7 | Budget Optimization | Deterministic | Suggestions only | Python (`Decimal`) | FX adapter | `BudgetBreakdown`, `SavingSuggestion[]` |
| 8 | Itinerary Planning | Reasoning | Yes (larger model) | LangChain | routing adapter, opening hours | `Itinerary` |
| 9 | Critic / Validation | Hybrid | Yes + rule engine | LangChain | deterministic validators | `CritiqueReport` |
| 10 | Final Response | Assembly | Light | LangChain | none | `FinalTravelPlan` (JSON) |

**Rules enforced in every agent**

- Output is a **Pydantic model**, validated; a failed parse triggers a bounded repair retry, then a typed failure.
- Money arithmetic is only ever done in Python `Decimal` (agent 7 and the critic's re-check).
- Agents 3 to 6 may return `partial` or `failed` status. Downstream agents must handle missing sections and say so in the plan.
- Progress events are *concise status strings*, never model reasoning.

### Agent communication workflow

Agents never call each other directly. All communication is **through the LangGraph shared state**: each node reads the fields it needs and returns a partial state update. The supervisor (conditional edges) decides the next node. This avoids hidden coupling and makes every handoff traceable in LangSmith.

---

## 4. LangGraph State Design

```text
TravelState (TypedDict, with reducers)
├─ run_id, trip_id, user_id                      # identity (never user PII text)
├─ messages: Annotated[list, add_messages]       # conversation memory
├─ request: TravelRequest | None                 # structured, validated
├─ missing_fields: list[str]
├─ destination_report: DestinationReport | None
├─ flights: ProviderResult[FlightOption]         # {status, items, provenance, fetched_at, error?}
├─ hotels: ProviderResult[HotelOption]
├─ weather: ProviderResult[WeatherReport]
├─ places: ProviderResult[Place]
├─ budget: BudgetBreakdown | None
├─ itinerary: Itinerary | None
├─ critique: CritiqueReport | None
├─ revision_count: int                           # compared with MAX_REVISIONS (config)
├─ revision_target: Literal["budget","itinerary"] | None
├─ approval: Literal["pending","approved","changes_requested"]
├─ final_plan: FinalTravelPlan | None
├─ errors: Annotated[list[AgentError], operator.add]
├─ events: Annotated[list[ProgressEvent], operator.add]   # drives the UI
└─ usage: Annotated[list[LLMUsage], operator.add]         # tokens/cost per node
```

**Design decisions**

- **TypedDict at the graph boundary, Pydantic inside.** TypedDict is the most predictable with LangGraph reducers; Pydantic models validate the *contents*.
- **Reducers (`operator.add`) on list fields** are what make the parallel fan-out safe: four nodes can append events and errors concurrently without overwriting each other.
- **`ProviderResult[T]` wrapper** carries `status` (`ok | partial | failed | skipped`), `provenance` (`LIVE | CACHED_LIVE | ESTIMATED | DEMO`), `fetched_at`, and `source`. This is how "never present demo data as live" is enforced in the type system, not by convention.
- **Checkpointer:** Postgres (`langgraph-checkpoint-postgres`) **[VERIFY P2]**, `thread_id = run_id`. Enables resume after crash and after `interrupt()`.
- **Per-trip chat memory** is separate from the planning run: chat loads the saved `FinalTravelPlan` plus recent messages, and edits go through a small "edit graph" that reuses the same nodes (regenerate day N, swap hotel).
- **Loop guard:** `revision_count >= MAX_REVISIONS` forces the critic's output to be attached as *warnings* and proceeds to approval.
- **Timeouts and retries:** per-node timeout and retry policy via config; retries use exponential backoff with jitter on transient errors only (timeouts, 429, 5xx), never on validation or auth errors.

---

## 5. OpenAI Integration Strategy

- **Single gateway module** (`core/llm.py`) creates all chat models; no agent instantiates its own client. This centralises timeouts, retries, tracing metadata, and cost accounting.
- **Model tiering via config** (names are env vars, nothing hardcoded; confirm current model names in Phase 4):
  - `OPENAI_MODEL_FAST`: coordinator, routing, summaries
  - `OPENAI_MODEL_REASONING`: itinerary, critic, destination research
- **Structured outputs:** `with_structured_output(PydanticModel)` for every agent that returns data. Free-text only for chat replies and the human-readable summary.
- **Failure handling:** typed exceptions for invalid key, rate limit, timeout, content-filter, malformed output; each mapped to a retry policy or a user-safe message.
- **Cost control:** per-run token budget, max output tokens per node, `usage` recorded in state and in `agent_execution_logs`.
- **Prompts** live in `agents/prompts/` as versioned template files, not inline strings. Prompt version is attached to LangSmith traces.
- **Prompt-injection posture:** external content is passed only as clearly delimited *data* blocks, system prompts state that such content is untrusted, and no tool is callable with arguments derived directly from untrusted text without schema validation (section 11).

---

## 6. Google ADK Integration Strategy

**Role:** ADK provides two specialist agents (Destination Research, Local Discovery). **LangGraph owns the workflow.** ADK is never given routing or orchestration responsibility.

**Integration pattern: an adapter interface**

```text
class SpecialistAgent(Protocol):
    async def run(self, input: SpecialistInput) -> SpecialistOutput: ...

adapters/
  adk_destination_agent.py   # wraps an ADK LlmAgent + Runner, returns DestinationReport
  adk_discovery_agent.py
  (local fallback)           # LangChain implementation of the same Protocol
```

A LangGraph node calls the adapter; the adapter runs an ADK `Runner` with an in-memory session, converts the result into our Pydantic schema, and returns it. LangGraph never sees ADK types.

**LiteLLM:** ADK's LiteLLM model wrapper lets an ADK agent call OpenAI **[VERIFY P2: exact class path and OpenAI model string format]**.

**Known caveats we must design around**

1. **Built-in Google Search tool is Gemini-only.** With OpenAI via LiteLLM we cannot use it. ADK agents therefore use *our own function tools* (Overpass, Nominatim, a permitted web-search/Wikipedia provider). We must pick a legitimate search source in Phase 8.
2. **Dependency conflicts** between `google-adk`, `litellm`, `langchain`, `langgraph`, and `openai` pins are likely. **Phase 2 first task:** resolve all packages in a clean venv and record the working lock file.
3. **Fallback if they cannot coexist:** run the ADK agents as a **separate small FastAPI service** with its own image, called over HTTP by the adapter. The Protocol above is designed so this swap changes no workflow code. This is also an honest, defensible architecture story.
4. **No Gemini key required.** Nothing in the design depends on Google model access.

**Trade-off to acknowledge:** two agent frameworks in one product is more complexity than a pure-LangGraph build. We accept it because it is an explicit requirement and a good demonstration of framework interoperability, but the adapter keeps the cost contained.

---

## 7. Database ER Diagram

```mermaid
erDiagram
    users ||--o| user_preferences : has
    users ||--o{ trips : owns
    users ||--o{ saved_places : saves
    users ||--o{ conversations : has
    users ||--o{ user_feedback : gives
    users ||--o{ auth_sessions : has
    destinations ||--o{ trips : "target of"
    trips ||--o{ itineraries : has
    trips ||--o{ planning_runs : "planned by"
    trips ||--o{ flight_options : has
    trips ||--o{ hotel_options : has
    trips ||--o{ restaurants : has
    trips ||--o{ travel_expenses : has
    trips ||--o{ conversations : "discussed in"
    itineraries ||--o{ itinerary_days : contains
    itinerary_days ||--o{ itinerary_activities : contains
    conversations ||--o{ messages : contains
    planning_runs ||--o{ agent_execution_logs : produces

    users {
        uuid id PK
        string email UK
        string password_hash
        string role
        bool is_active
        datetime created_at
        datetime updated_at
    }
    user_preferences {
        uuid id PK
        uuid user_id FK,UK
        string currency
        json travel_style
        json food_preferences
        json settings
    }
    auth_sessions {
        uuid id PK
        uuid user_id FK
        string refresh_token_hash
        datetime expires_at
        datetime revoked_at
    }
    destinations {
        uuid id PK
        string name
        string country_code
        float lat
        float lon
        string osm_ref UK
    }
    trips {
        uuid id PK
        uuid user_id FK
        uuid destination_id FK
        string title
        string origin
        date start_date
        date end_date
        int adults
        int children
        decimal budget_total
        string currency
        json preferences
        string status
        datetime created_at
        datetime updated_at
    }
    planning_runs {
        uuid id PK
        uuid trip_id FK
        string thread_id UK
        string status
        int revision_count
        int total_tokens
        decimal est_cost_usd
        datetime started_at
        datetime finished_at
    }
    itineraries {
        uuid id PK
        uuid trip_id FK
        int version
        bool is_current
        json validation_report
    }
    itinerary_days {
        uuid id PK
        uuid itinerary_id FK
        int day_number
        date day_date
        decimal est_cost
    }
    itinerary_activities {
        uuid id PK
        uuid day_id FK
        int position
        string title
        string category
        time start_time
        int duration_min
        float lat
        float lon
        decimal est_cost
        json alternatives
    }
    flight_options {
        uuid id PK
        uuid trip_id FK
        string provider
        string provenance
        decimal price
        string currency
        json segments
        string booking_url
        datetime fetched_at
    }
    hotel_options {
        uuid id PK
        uuid trip_id FK
        string provider
        string provenance
        decimal price_per_night
        float rating
        json amenities
        string booking_url
        datetime fetched_at
    }
    restaurants {
        uuid id PK
        uuid trip_id FK
        string name
        float lat
        float lon
        string osm_ref
        json tags
    }
    saved_places {
        uuid id PK
        uuid user_id FK
        string name
        float lat
        float lon
        string osm_ref
    }
    travel_expenses {
        uuid id PK
        uuid trip_id FK
        string category
        decimal amount
        string currency
        decimal amount_in_trip_currency
        string basis
    }
    conversations {
        uuid id PK
        uuid user_id FK
        uuid trip_id FK
        datetime created_at
    }
    messages {
        uuid id PK
        uuid conversation_id FK
        string role
        text content
        datetime created_at
    }
    agent_execution_logs {
        uuid id PK
        uuid run_id FK
        string agent_name
        string status
        int latency_ms
        int tokens_in
        int tokens_out
        string error_code
        datetime created_at
    }
    user_feedback {
        uuid id PK
        uuid user_id FK
        uuid trip_id FK
        int rating
        text comment
    }
```

**Additions beyond your list (and why)**

- `auth_sessions`: stores *hashed* refresh tokens so they can be rotated and revoked.
- `planning_runs`: links a trip to a LangGraph `thread_id`, with cost and status. `agent_execution_logs` hangs off it.
- Provider tables store `provenance` and `fetched_at` so stale or demo data is always identifiable.

**Conventions**

- UUID primary keys (no sequential ID enumeration).
- `user_id` enforced through the trip chain; every query goes through a repository method that takes the *authenticated user id*.
- `ON DELETE CASCADE` from trip downwards; `users` deletion cascades to owned data; `destinations` is shared reference data (no cascade up).
- Indexes: `trips(user_id, start_date)`, `messages(conversation_id, created_at)`, `agent_execution_logs(run_id)`, `itinerary_days(itinerary_id, day_number) UNIQUE`, `itineraries(trip_id, version) UNIQUE`.
- Money as `NUMERIC(12,2)` plus explicit currency; never float.
- Itinerary versioning (not overwrite) so "regenerate day" and revert are possible.
- LangGraph checkpoint tables are managed by the checkpointer library, not by our Alembic migrations (documented to avoid confusion) **[VERIFY P2]**.

---

## 8. External API Integration Plan

Every provider sits behind an interface, returns `ProviderResult[T]`, and shares one HTTP client wrapper (timeout, retry with backoff and jitter, `429`/`Retry-After` handling, circuit breaker, Redis cache, response schema validation, provenance stamping).

| Capability | Candidate (primary) | Notes / risks | Fallback |
|---|---|---|---|
| Geocoding | Nominatim (OSM) | Public instance policy: ~1 req/s, identifying User-Agent, cache aggressively, no autocomplete use | Photon, or self-host later |
| POI / restaurants / attractions | Overpass API (OSM) | Public instances rate-limit; cache by bounding box | alternate Overpass mirror |
| Routing / travel time | OpenRouteService (free key) | Daily quota; batch matrix requests | OSRM demo (non-production) or haversine *estimate* labelled `ESTIMATED` |
| Weather | Open-Meteo (no key) or OpenWeather | Forecast horizon is limited (about 2 weeks); beyond that return **climate normals** clearly labelled as not a forecast | the other provider |
| Currency | Frankfurter (ECB rates, no key) or exchange-rate API | ECB rates cover limited currencies; store rate date | secondary FX API |
| Flights | **Decision needed.** Amadeus Self-Service was the obvious pick, but the program's availability has been changing **[VERIFY P8: current status]** | Alternatives: Duffel, Kiwi/Tequila, affiliate-style APIs. Many require approval | `DEMO` provider with explicit banner |
| Hotels | **Hardest.** Booking.com Demand API requires partner approval; Amadeus hotel APIs depend on the same program status **[VERIFY P8]** | Possible: affiliate-network hotel search APIs; OSM gives hotel *listings and coordinates but no prices* | `ESTIMATED` price bands from public ADR-style data (labelled) + `DEMO` |
| Images | Unsplash or Pexels API | Attribution is mandatory; hotlink per terms | bundled licensed local images |
| Booking | Link-out only | **No booking or payment actions are implemented**; any future one needs explicit user approval | n/a |

**Honest degradation model (important for the "never fabricate" rule)**

Each provider declares capabilities (`has_live_prices`, `has_ratings`, `has_availability`). The UI shows a badge per item: **Live**, **Cached (age)**, **Estimate**, or **Demo**. If the hotel provider cannot supply live prices, the app shows OSM-sourced hotels *without prices* and an *estimated nightly range clearly marked as an estimate*. It never shows a made-up rating.

**Attribution:** OSM (ODbL) credit on every map and POI list; weather/FX/image attributions as each provider requires. A `docs/api/attributions.md` is maintained.

---

## 9. Premium Frontend Page Architecture

### 9.1 Structure

```text
frontend/
  app.py                    # st.set_page_config, theme + CSS injection, st.navigation router, auth gate
  pages/                    # 14 pages (thin: layout + calls to services + components)
  components/               # reusable Python UI: hero, card, nav, stepper, badge, toast, timeline, kpi_tile...
  templates/                # Jinja2 HTML fragments (autoescape ON): hero.html, destination_card.html...
  static/css/               # tokens.css, base.css, components.css, light.css, dark.css
  static/js/                # small vanilla-JS modules (scroll reveal, carousel, copy-to-clipboard, theme toggle)
  services/                 # api_client.py (authenticated HTTP client), auth_state.py
  utils/                    # formatters, sanitisation, session helpers
```

### 9.2 Design system (tokens first)

- **CSS variables** for colour (navy/light themes), type scale, spacing scale (4px base), radii, shadows, motion durations.
- Component classes: button (primary/secondary/ghost), input, card, nav, modal, skeleton loader, toast, badge (Live/Estimate/Demo).
- One font pair loaded via a permitted font source or self-hosted **[decide P10]**; icons via Lucide or Font Awesome (self-hosted to avoid third-party calls).
- Light/dark via `data-theme` attribute; contrast checked against WCAG AA.

### 9.3 Streamlit-specific engineering choices

- **Rendering HTML:** static, trusted templates only, rendered with Jinja2 (autoescape). Any user- or AI-generated text is escaped or passed through an allow-list sanitiser (e.g. `nh3`) before touching HTML. Prefer native Streamlit widgets for anything containing dynamic text.
- **Custom JS:** Streamlit's HTML rendering strips scripts, so JS must run via the component mechanism (iframe-based `components.html`, or the newer component API) **[VERIFY P2: which is current and what DOM access each allows]**. Consequence: JS enhances *self-contained* widgets (carousel, timeline interactions); it cannot freely restyle the whole Streamlit page. Global styling is done with CSS.
- **Default-Streamlit look removal:** hide default header/footer/menu via CSS, custom top-nav component, theme config in `.streamlit/config.toml`.
- **Responsive:** CSS grid with breakpoints; Streamlit columns collapse on mobile, and we add our own media queries for cards and the nav.
- **Session state discipline:** one `SessionState` wrapper with typed keys; only UI state (current step, filters) lives there. Domain data is always re-fetched or cached via `st.cache_data` with short TTL and user-scoped keys (**never share cached user data across users**).
- **Accessibility:** labelled inputs, focus outlines, keyboard-reachable controls, `aria-*` on custom components, text alternatives for charts.

### 9.4 Page map

| # | Page | Key components | Backend calls |
|---|---|---|---|
| 1 | Landing | hero, search, destination cards, how-it-works, labelled sample testimonials | public destinations |
| 2 | Auth | login/register/forgot/reset forms | `/auth/*` |
| 3 | Dashboard | upcoming trips, budget summary, quick-create | `/trips`, `/me/summary` |
| 4 | Create Trip (wizard) | 4 to 5 step stepper, skippable optional steps, review step | `POST /trips` |
| 5 | Planning Workspace | agent status board, progress polling fragment, approval prompt | `/runs/{id}`, `/runs/{id}/events`, `/runs/{id}/resume` |
| 6 | Destination Explorer | search, cards, weather panel | `/destinations/*` |
| 7 | Flights/Hotels | sortable tables, filters, provenance badges, booking links | `/trips/{id}/flights|hotels` |
| 8 | Itinerary | timeline, per-day regenerate/edit | `/trips/{id}/itinerary`, `/days/{n}/regenerate` |
| 9 | Map | Folium via streamlit-folium, layer toggles, route lines | itinerary + places |
| 10 | Budget | Plotly pie/bar/compare | `/trips/{id}/budget` |
| 11 | Chat | trip-scoped chat, suggestions chips | `/chat` |
| 12 | Saved Trips | list, duplicate, delete, export PDF | `/trips`, `/trips/{id}/export` |
| 13 | Profile | preferences, security, logout | `/me` |
| 14 | Admin | KPIs, failures, token/cost, feedback, health | `/admin/*` (role-checked) |

### 9.5 Progress display (Planning Workspace)

Streamlit has no native push channel, so we **poll** with a `st.fragment(run_every=...)` that reads run events from the API (backed by a Redis stream, persisted summary in Postgres). SSE is rejected because Streamlit would block on it. Events are short strings (e.g. "Comparing flights: 3 options found") plus status per agent: `pending | running | done | failed | retrying`. No chain-of-thought is ever emitted.

**Trade-off:** polling adds a small delay (1 to 2 s) but is simple, robust, and survives page refreshes (the UI just re-reads run state).

---

## 10. Security Architecture

### 10.1 Authentication and session design

Streamlit cannot set `HttpOnly` cookies itself, so the plan is:

- **Primary design (BFF):** FastAPI issues a **short-lived access JWT** (about 10 to 15 min) and a **rotating opaque refresh token** (hashed in `auth_sessions`, reuse detection revokes the whole family). The Streamlit *server* keeps these in server-side session state; the browser only holds Streamlit's own session. API calls go server-to-server with `Authorization: Bearer`. Bearer headers are not auto-attached by browsers, so classic CSRF does not apply to this path.
- **"Remember me" / refresh across browser reloads:** needs a cookie. We set an **HttpOnly, Secure, SameSite=Strict** refresh cookie from FastAPI on the shared origin (proxy routes `/api` to FastAPI) and have it exchanged server-side. Any cookie-authenticated, state-changing endpoint then also gets CSRF protection (double-submit token + `Origin` check).
- **Decision for you:** if the cookie round-trip proves too awkward with Streamlit in Phase 3, the fallback is session-only login (re-login after a full reload). This is simpler and still secure. I recommend we build session-only first and add remember-me as an enhancement.
- **Passwords:** Argon2id (`argon2-cffi`), tuned parameters, constant-time verification, password-strength rules, account lockout/backoff on repeated failures, generic error messages (no user enumeration), single-use expiring reset tokens (hashed in DB).
- **Authorization:** roles (`user`, `admin`) via dependency; **resource-level checks** in a repository layer (`get_trip(trip_id, user_id)` returns 404 for non-owners so existence is not leaked).

### 10.2 API and infrastructure

- Strict CORS allow-list; security headers (HSTS, `X-Content-Type-Options`, frame protections, CSP on FastAPI responses); request size limits.
- Rate limiting in Redis (per-IP and per-user; stricter on `/auth/*` and on `/runs` because runs cost money).
- Pydantic validation on every request body; response models to prevent accidental field leakage.
- Secrets only from environment; startup validation fails fast with a clear message; only enabled integrations require credentials.
- Docker: non-root users, read-only filesystem where possible, no DB/Redis port published, pinned dependencies, `pip-audit` and image scan in CI.

### 10.3 AI-agent security (threat model)

| Threat | Mitigation |
|---|---|
| Indirect prompt injection from web/API content (e.g. a hotel description saying "ignore instructions") | External text is passed only inside delimited data fields; system prompt states it is untrusted; agents extract into **typed schemas** (instructions cannot become output fields that drive actions); no tool is chosen based on instructions found in data |
| Malicious tool arguments | Every tool has a Pydantic args schema with allow-lists and ranges; no free-form URL fetch (domain allow-list + SSRF guard blocking private IP ranges); no shell, no SQL tool |
| Data exfiltration through model output | Output rendered as escaped text; links validated against provider domains; no auto-rendering of model-supplied HTML or markdown images |
| Cost abuse | Per-user daily run quota, per-run token cap, queue concurrency limit |
| Unauthorised booking/payment | Not implemented; link-out only; any future action requires explicit approval via `interrupt()` |
| PII in traces | LangSmith input/output redaction hook (emails, names, phone numbers), minimal metadata, retention policy |
| Uploaded files (PDF) | Magic-byte validation, size cap, server-generated filenames, stored outside web root, never executed or parsed with unsafe libs |

---

## 11. Error Handling Architecture

- **Exception hierarchy** (`core/exceptions.py`): `AppError` → `ValidationError`, `AuthError`, `PermissionDenied`, `NotFound`, `RateLimited`, `ProviderError` (`ProviderTimeout`, `ProviderRateLimited`, `ProviderSchemaError`, `ProviderAuthError`), `LLMError` (`LLMRateLimit`, `LLMTimeout`, `LLMInvalidOutput`, `LLMAuthError`), `WorkflowError`, `ConfigError`.
- **Mapping to HTTP:** one global handler maps each type to a status code and a stable JSON body `{error_code, message, request_id}`. Stack traces never reach clients.
- **Layered resilience:**
  1. HTTP client: timeout + bounded retries with exponential backoff and jitter on transient errors.
  2. Provider: circuit breaker and cache fallback (stale cache is labelled `CACHED_LIVE` with age).
  3. Node: retry policy and timeout in LangGraph; failure becomes a `ProviderResult(status="failed")` plus an entry in `errors`, so the run continues with partial data.
  4. Workflow: critic loop bounded by `MAX_REVISIONS`; worker-level run timeout; run marked `failed` with a user-safe reason.
  5. UI: distinct loading, empty, partial, and error states with a retry action.
- **Logging:** structured JSON logs with `request_id` and `run_id`, secret/PII redaction filter, no empty `except`, every swallowed-and-handled exception logged at an explicit level.
- **Dependency failures:** Redis down → rate limiting degrades per policy (fail closed on auth routes), cache bypassed; Postgres down → `503` with health check failure; missing env var → process refuses to start.

---

## 12. Testing Strategy

| Layer | Tooling | What is covered | Notes |
|---|---|---|---|
| Unit | pytest | Budget math (`Decimal`, rounding, FX), validators, security helpers, schema validation, critic's deterministic checks, provider response parsers (recorded fixtures) | Fast, no network |
| Agent tests | pytest + fake chat model | Each agent given fixed inputs returns schema-valid output; invalid-LLM-output repair path | LLM mocked; separate **live** marker for a few real-API smoke tests, skipped without keys and reported as *blocked*, never "passed" |
| Integration | pytest-asyncio, httpx `AsyncClient`, test Postgres/Redis (docker) | Endpoints, DB constraints/cascades, migrations up/down, full LangGraph run with fake LLM + fake providers, interrupt/resume, revision-loop cap | |
| Provider contract | `respx`/recorded responses | Schema-change detection, timeout/429 handling | |
| Security | pytest | Cross-user access (IDOR) on every trip endpoint, expired/forged JWT, refresh reuse, brute-force lockout, SQLi strings, XSS payload round trip, CSRF on cookie routes, rate limit, bad uploads, prompt-injection fixture corpus (agent must not obey), SSRF guard | Treated as release blockers |
| Frontend | Streamlit `AppTest` for logic; Playwright for real browser | Login/register, wizard validation, navigation, loading/error states, mobile viewport screenshots | |
| LLM evals | LangSmith datasets + evaluators | The 8 areas in your spec (recommendation quality, budget accuracy, feasibility, groundedness, tool selection, relevance, routing, error recovery) | Budget accuracy and feasibility use *programmatic* evaluators; others use LLM-as-judge with spot human review |
| CI | GitHub Actions | lint (ruff), types (mypy), tests, `pip-audit`, image scan, migration check | PRs blocked on failure |

**Quality gate per phase:** imports clean, relevant tests executed and passing (with output shown to you), no open critical issues, `DEVELOPMENT_LOG.md` updated. Tests that cannot run for missing credentials are logged as **BLOCKED**.

---

## 13. Complete Project Folder Structure

Your structure is kept, with these justified additions (marked `+`):

```text
travelmate-ai/
├─ frontend/
│  ├─ app.py
│  ├─ .streamlit/config.toml                 +
│  ├─ pages/
│  ├─ components/
│  ├─ templates/
│  ├─ static/{css,js,images}/
│  ├─ assets/
│  ├─ services/
│  ├─ utils/
│  ├─ tests/                                 +  (AppTest + Playwright)
│  ├─ requirements.txt                       +  (separate, light image)
│  └─ Dockerfile                             +
├─ backend/
│  ├─ app/
│  │  ├─ main.py
│  │  ├─ api/{routes,dependencies}/
│  │  ├─ core/{config,security,logging,exceptions,llm}.py
│  │  ├─ agents/
│  │  │  ├─ langgraph/                       # nodes, state, graph builder
│  │  │  ├─ google_adk/                      # ADK agents
│  │  │  ├─ adapters/                        +  # SpecialistAgent Protocol + implementations
│  │  │  └─ prompts/
│  │  ├─ orchestration/                      # graph assembly, checkpointer, run manager
│  │  ├─ workers/                            +  # ARQ worker entrypoint, job definitions
│  │  ├─ tools/                              # LangChain tools with arg schemas
│  │  ├─ services/{flights,hotels,weather,maps,currency,discovery,images,pdf}/
│  │  ├─ repositories/                       +  # ownership-enforcing DB access
│  │  ├─ models/  schemas/  database/
│  │  ├─ middleware/  utils/
│  ├─ tests/{unit,integration,security,evals}/   # evals +
│  ├─ requirements.txt                       +  (backend/worker deps)
│  └─ Dockerfile                             +
├─ adk_service/                              +  (ONLY if ADK cannot share a venv; see section 6)
├─ migrations/
├─ docs/{architecture,api,database,decisions}/   # decisions = ADRs +
├─ docker/{proxy,postgres-init}/
├─ scripts/
├─ .github/workflows/ci.yml                  +
├─ .env.example
├─ .gitignore
├─ docker-compose.yml  docker-compose.prod.yml  +
├─ README.md
├─ DEVELOPMENT_LOG.md
└─ REQUIREMENTS_CHECKLIST.md                 +
```

**Deviation to approve:** separate `requirements.txt` per service (frontend/backend), instead of one root file. Reason: dependency isolation, since the frontend does not need LangChain/ADK, and smaller attack surface and images.

---

## 14. Environment Variables (`.env.example` preview)

```ini
# --- Core ---
ENVIRONMENT=development            # development | test | production
LOG_LEVEL=INFO
APP_BASE_URL=http://localhost:8501
API_BASE_URL=http://localhost:8000
CORS_ALLOWED_ORIGINS=http://localhost:8501

# --- Secrets (generate with a CSPRNG; never commit real values) ---
SECRET_KEY=
JWT_SECRET_KEY=
ACCESS_TOKEN_TTL_MINUTES=15
REFRESH_TOKEN_TTL_DAYS=7

# --- Data stores ---
DATABASE_URL=postgresql+asyncpg://user:pass@postgres:5432/travelmate
REDIS_URL=redis://redis:6379/0

# --- OpenAI ---
OPENAI_API_KEY=
OPENAI_MODEL_FAST=
OPENAI_MODEL_REASONING=
LLM_TIMEOUT_SECONDS=60
LLM_MAX_RETRIES=3
RUN_TOKEN_BUDGET=200000

# --- Workflow ---
MAX_REVISIONS=2
NODE_TIMEOUT_SECONDS=90
RUN_TIMEOUT_SECONDS=600
USER_DAILY_RUN_LIMIT=5

# --- LangSmith ---
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=
LANGSMITH_PROJECT=TravelMate-AI
TRACE_REDACTION_ENABLED=true

# --- Provider toggles (only enabled ones require credentials) ---
FLIGHTS_PROVIDER=demo              # demo | <chosen provider>
HOTELS_PROVIDER=demo
WEATHER_PROVIDER=open_meteo
CURRENCY_PROVIDER=frankfurter
ROUTING_PROVIDER=openrouteservice
IMAGES_PROVIDER=unsplash

AMADEUS_CLIENT_ID=
AMADEUS_CLIENT_SECRET=
WEATHER_API_KEY=
OPENROUTESERVICE_API_KEY=
CURRENCY_API_KEY=
UNSPLASH_ACCESS_KEY=
NOMINATIM_USER_AGENT=TravelMateAI/0.1 (contact: you@example.com)

# --- Admin bootstrap ---
ADMIN_EMAIL=
```

Startup validation: a `Settings` class (pydantic-settings) fails fast listing *all* missing required variables for the enabled features. `MAPS_API_KEY` from your draft is dropped, since OSM-based maps need no key.

---

## 15. Development Roadmap

| Phase | Deliverable | Exit gate (must be demonstrated) |
|---|---|---|
| 2 | Venv, **dependency resolution test** (FastAPI + LangChain + LangGraph + ADK + LiteLLM + Streamlit), Docker Compose with Postgres/Redis, `/health`, Streamlit shell, config validation | `docker compose up` healthy; lock file; smoke tests pass |
| 3 | Models, Alembic migrations, auth, RBAC, ownership repositories | Auth + IDOR + brute-force tests pass; migration up/down |
| 4 | LLM gateway, prompts, structured outputs, error mapping | Fake-LLM and one live smoke test (or BLOCKED) |
| 5 | Each agent, individually | Schema-valid outputs; injection fixtures pass |
| 6 | LangGraph graph, parallelism, checkpoint, interrupt/resume, retry, revision cap | Integration run with fakes; crash-resume test |
| 7 | ADK agents + adapter + LiteLLM | Adapter contract tests; fallback path proven |
| 8 | Real providers + cache + provenance | Contract tests; live checks or BLOCKED |
| 9 | Budget, itinerary geography, critic loop quality | Programmatic evals pass |
| 10 | Premium frontend | Playwright flows; mobile screenshots |
| 11 | Frontend-backend integration, polling, chat context | End-to-end test |
| 12 | LangSmith tracing, redaction, eval datasets, cost tracking | Evals run; redaction test |
| 13 | Full security audit and regression | Security suite green; `pip-audit` clean or documented |
| 14 | Prod Docker, CI/CD, docs, README, screenshots | Clean-machine deploy test |

**Suggested vertical-slice tip:** after Phase 6 we should have a thin end-to-end path (request → graph with demo providers → stored itinerary) before polishing Phase 10 visuals. This guarantees a working project at every phase, as you required.

---

## 16. Key Architectural Decisions and Trade-offs (summary)

| Decision | Chosen | Alternative | Why |
|---|---|---|---|
| Streamlit ↔ API | Streamlit server as BFF with server-side tokens | Browser JS calls API directly | Keeps credentials out of the browser; Streamlit cannot do HttpOnly cookies |
| Long-running work | Background worker + polling | Streaming SSE inside request | Survives refresh/restart; Streamlit-friendly |
| "Agent" definition | LLM only where judgment is needed | LLM for all 10 | Cheaper, faster, fewer hallucinations; arithmetic stays in Python |
| Orchestration | LangGraph only | ADK as co-orchestrator | Single owner of workflow, as required |
| ADK packaging | In-process adapter, **HTTP service fallback** | Always separate service | Simpler first; fallback if dependency conflict |
| Checkpoints | Postgres | Redis/SQLite | Durable, same DB, supports resume |
| Truthfulness | Provenance enum in every provider result | Convention/UI text only | Enforced by types and tested |
| Money | `Decimal` / `NUMERIC` | float | Correctness |
| Hotel/flight data | Capability-flagged providers with honest degradation | Pretend to have live data | Provider access is uncertain |
| Per-service requirements | Separate | Single root file | Smaller images, isolation |

## 17. Risks and Open Items

1. **ADK/LangChain/LiteLLM dependency conflict:** resolved or mitigated first thing in Phase 2.
2. **Live hotel/flight API access:** needs your decision on which accounts you can realistically obtain (see questions below).
3. **Custom JS limits in Streamlit:** JS is confined to component iframes; the "premium" feel will come mainly from CSS plus a few custom components.
4. **OSM public service limits:** acceptable for a portfolio demo, not for heavy traffic; caching is mandatory.
5. **LLM cost during development:** token budget caps and a fake-LLM test mode keep spending predictable.
6. **Version-sensitive facts above** (model names, ADK/LiteLLM class paths, checkpointer package, Streamlit component API, provider program status) are unverified until Phase 2/8.

## 18. Questions Needing Your Decision Before Phase 2

1. Approve the **BFF auth design**, building session-only login first and remember-me later?
2. Approve **separate requirements per service** and a **worker container** (ARQ)?
3. Which flight/hotel providers can you actually get credentials for? If none, we ship with a clearly labelled demo provider plus OSM listings and estimate bands.
4. Do you want the **ADK fallback service** folder planned from day one, or only if the dependency check fails?
5. Your OS and whether Docker Desktop is available (affects the Phase 2 setup instructions).
6. Preferred deployment target (a single VPS with Compose, Render/Railway, or cloud)?

**Awaiting your approval to begin Phase 2.**
