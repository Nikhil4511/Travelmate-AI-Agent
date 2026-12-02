"""Application settings with fail-fast validation.

`Settings` only parses and types values. `validate_settings` / `get_settings` then
check that everything required for the *enabled* features is present and report ALL
problems at once, so a misconfigured deployment shows every missing variable in one
error instead of one per restart. Secret values never appear in errors or repr().
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.core.exceptions import ConfigError

MIN_SECRET_LENGTH = 32
# Placeholders point at a closed local port so an unconfigured service fails fast and loudly.
UNSET_DATABASE_URL = "postgresql+asyncpg://travelmate:unset@127.0.0.1:1/travelmate"
UNSET_REDIS_URL = "redis://127.0.0.1:1/0"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Core
    environment: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    app_base_url: str = "http://localhost:8501"
    api_base_url: str = "http://localhost:8000"
    cors_allowed_origins: Annotated[list[str], NoDecode] = ["http://localhost:8501"]
    health_probe_timeout_seconds: float = Field(2.0, gt=0, le=30)

    # Secrets
    secret_key: SecretStr = SecretStr("")
    jwt_secret_key: SecretStr = SecretStr("")
    access_token_ttl_minutes: int = Field(15, ge=1, le=60)
    refresh_token_ttl_days: int = Field(7, ge=1, le=90)

    # Authentication (server-managed opaque sessions; see docs/decisions/0001-bff-session-auth.md)
    session_idle_timeout_minutes: int = Field(30, ge=1, le=1440)
    session_absolute_lifetime_hours: int = Field(168, ge=1, le=720)
    login_max_failures: int = Field(5, ge=3, le=20)
    login_lockout_minutes: int = Field(15, ge=1, le=1440)
    auth_rate_limit_per_minute: int = Field(10, ge=1, le=1000)  # per client IP, on /auth/* endpoints
    # Streamlit (BFF) is the only caller, so end-user IPs arrive in X-Forwarded-For. Trust it ONLY when the API is
    # reachable solely from the trusted frontend/proxy; otherwise a client could spoof it to dodge per-IP limits.
    trust_forwarded_for: bool = False
    password_reset_ttl_minutes: int = Field(30, ge=5, le=120)
    # Argon2id (defaults follow the RFC 9106 "low memory" profile; production floor enforced in problems())
    argon2_time_cost: int = Field(3, ge=1, le=10)
    argon2_memory_cost_kib: int = Field(65_536, ge=8)
    argon2_parallelism: int = Field(4, ge=1, le=16)

    max_request_body_bytes: int = Field(1_000_000, ge=1_024)
    max_trips_per_user: int = Field(200, ge=1)

    # Data stores
    database_url: str = UNSET_DATABASE_URL
    redis_url: str = UNSET_REDIS_URL

    # OpenAI (opt-in: no key is required until LLM_ENABLED=true)
    llm_enabled: bool = False
    openai_api_key: SecretStr = SecretStr("")
    openai_model_fast: str = ""
    openai_model_reasoning: str = ""
    openai_base_url: str = ""  # optional proxy / compatible endpoint; empty = OpenAI's default
    llm_timeout_seconds: int = Field(60, ge=5, le=300)
    llm_max_output_tokens: int = Field(4096, ge=64, le=32_768)
    llm_max_retries: int = Field(3, ge=0, le=6)
    run_token_budget: int = Field(200_000, ge=1_000)

    # Google ADK specialists: run in the main process, or via the separate adk_service/ if needed
    adk_enabled: bool = False  # optional: Destination Research through ADK instead of the LangChain gateway
    adk_mode: Literal["in_process", "service"] = "in_process"
    adk_service_url: str = ""

    # Workflow limits
    max_revisions: int = Field(2, ge=0, le=5)
    node_timeout_seconds: int = Field(90, ge=5)
    run_timeout_seconds: int = Field(600, ge=30)
    user_daily_run_limit: int = Field(5, ge=1)
    user_daily_chat_limit: int = Field(100, ge=1)   # LLM cost cap per user per day (chat)

    # LangSmith
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr = SecretStr("")
    langsmith_project: str = "TravelMate-AI"
    langsmith_endpoint: str = ""        # empty = LangSmith cloud; set for EU/self-hosted
    langsmith_sample_rate: float = Field(1.0, ge=0.0, le=1.0)
    trace_redaction_enabled: bool = True  # True: traces show structure, tokens and errors but not user/model text

    # Providers (credentials needed only for the provider selected)
    flights_provider: Literal["demo", "serpapi", "amadeus"] = "demo"
    hotels_provider: Literal["demo", "serpapi", "amadeus"] = "demo"
    weather_provider: Literal["demo", "open_meteo", "openweather"] = "open_meteo"
    discovery_provider: Literal["demo", "osm", "serpapi", "auto"] = "auto"   # auto: Google Maps via SerpApi, else OSM
    currency_provider: Literal["frankfurter", "none", "exchangerate_api"] = "frankfurter"   # none = same-currency only
    web_search_provider: Literal["none", "auto", "duckduckgo", "tavily"] = "auto"   # auto: Tavily if keyed, else DDG
    tavily_api_key: SecretStr = SecretStr("")
    serpapi_api_key: SecretStr = SecretStr("")   # real flight/hotel prices (Google Flights/Hotels via SerpApi)
    # Payments. "demo" charges nothing. "razorpay" = Razorpay TEST mode only; live keys are refused.
    payment_provider: Literal["demo", "razorpay"] = "demo"
    razorpay_key_id: str = ""
    razorpay_key_secret: SecretStr = SecretStr("")
    razorpay_webhook_secret: SecretStr = SecretStr("")
    payment_max_amount_inr: int = Field(500_000, ge=1)
    amadeus_client_id: str = ""
    amadeus_client_secret: SecretStr = SecretStr("")
    weather_api_key: SecretStr = SecretStr("")
    currency_api_key: SecretStr = SecretStr("")
    nominatim_user_agent: str = "TravelMateAI/0.1"   # identifies this app to OSM services; add a contact in production
    provider_timeout_seconds: float = Field(10.0, ge=2.0, le=60.0)
    provider_max_retries: int = Field(2, ge=0, le=4)
    discovery_radius_m: int = Field(5000, ge=500, le=20_000)
    overpass_urls: str = ""   # comma-separated Overpass endpoints; empty = built-in public servers

    @field_validator("database_url")
    @classmethod
    def _async_driver(cls, value: str) -> str:
        """Hosting platforms hand out postgres:// or postgresql:// URLs; this app needs the asyncpg driver."""
        for plain in ("postgres://", "postgresql://"):
            if value.startswith(plain):
                return "postgresql+asyncpg://" + value[len(plain):]
        return value

    @field_validator("cors_allowed_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @property
    def overpass_url_list(self) -> list[str]:
        return [u.strip() for u in self.overpass_urls.split(",") if u.strip()]

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    def problems(self) -> list[str]:
        """Every configuration problem for the enabled features (empty list = valid)."""
        found: list[str] = []

        def need(name: str, value: str | SecretStr, why: str) -> None:
            raw = value.get_secret_value() if isinstance(value, SecretStr) else value
            if not raw.strip():
                found.append(f"{name.upper()} is required ({why})")

        for name in ("secret_key", "jwt_secret_key"):
            raw = getattr(self, name).get_secret_value()
            if not raw:
                found.append(f"{name.upper()} is required (signing secret)")
            elif len(raw) < MIN_SECRET_LENGTH:
                found.append(f"{name.upper()} must be at least {MIN_SECRET_LENGTH} characters")
        if self.secret_key.get_secret_value() and (
            self.secret_key.get_secret_value() == self.jwt_secret_key.get_secret_value()
        ):
            found.append("SECRET_KEY and JWT_SECRET_KEY must be different values")

        if self.environment != "test":
            if self.database_url == UNSET_DATABASE_URL:
                found.append("DATABASE_URL is required (PostgreSQL connection)")
            if self.redis_url == UNSET_REDIS_URL:
                found.append("REDIS_URL is required (cache, queue and rate limits)")
            # A hosting reference such as ${{Postgres.PGHOST}} that points at a missing service resolves to an
            # empty string and leaves a URL with no host: say so instead of failing later with "connection refused".
            for name, url in (("DATABASE_URL", self.database_url), ("REDIS_URL", self.redis_url)):
                if url not in (UNSET_DATABASE_URL, UNSET_REDIS_URL) and not (urlsplit(url).hostname or "").strip():
                    found.append(f"{name} has no host name (a variable reference may point at a service that "
                                 "does not exist or a variable that is empty)")

        if self.llm_enabled:
            need("openai_api_key", self.openai_api_key, "LLM_ENABLED=true")
            need("openai_model_fast", self.openai_model_fast, "LLM_ENABLED=true")
            need("openai_model_reasoning", self.openai_model_reasoning, "LLM_ENABLED=true")
        if self.openai_base_url and not self.openai_base_url.startswith(("https://", "http://")):
            found.append("OPENAI_BASE_URL must start with https:// or http://")
        if self.is_production and self.openai_base_url.startswith("http://"):
            found.append("OPENAI_BASE_URL must use https in production")
        if self.adk_mode == "service":
            need("adk_service_url", self.adk_service_url, "ADK_MODE=service")
        if self.langsmith_tracing:
            need("langsmith_api_key", self.langsmith_api_key, "LANGSMITH_TRACING=true")
            if self.langsmith_endpoint and not self.langsmith_endpoint.startswith(("https://", "http://")):
                found.append("LANGSMITH_ENDPOINT must start with https:// or http://")
            if self.is_production and self.langsmith_endpoint.startswith("http://"):
                found.append("LANGSMITH_ENDPOINT must use https in production")
            if self.is_production and not self.trace_redaction_enabled:
                found.append("TRACE_REDACTION_ENABLED=false is not allowed in production (traces would hold user text)")
        if self.web_search_provider == "tavily":
            need("tavily_api_key", self.tavily_api_key, "WEB_SEARCH_PROVIDER=tavily")
        if self.discovery_provider == "serpapi":
            need("serpapi_api_key", self.serpapi_api_key, "DISCOVERY_PROVIDER=serpapi")
        if "serpapi" in (self.flights_provider, self.hotels_provider):
            need("serpapi_api_key", self.serpapi_api_key, "a SerpApi provider is enabled")
        if "amadeus" in (self.flights_provider, self.hotels_provider):
            need("amadeus_client_id", self.amadeus_client_id, "an Amadeus provider is enabled")
            need("amadeus_client_secret", self.amadeus_client_secret, "an Amadeus provider is enabled")
        if self.is_production and self.nominatim_user_agent.strip() in ("", "TravelMateAI/0.1"):
            found.append("NOMINATIM_USER_AGENT must identify your app with a contact in production "
                         "(OSM usage policy), e.g. 'TravelMateAI/1.0 (you@example.com)'")
        for url in self.overpass_url_list:
            if not url.startswith("https://"):
                found.append("OVERPASS_URLS entries must start with https://")
        if self.payment_provider == "razorpay":
            need("razorpay_key_id", self.razorpay_key_id, "PAYMENT_PROVIDER=razorpay")
            need("razorpay_key_secret", self.razorpay_key_secret, "PAYMENT_PROVIDER=razorpay")
            need("razorpay_webhook_secret", self.razorpay_webhook_secret, "PAYMENT_PROVIDER=razorpay")
            if self.razorpay_key_id.strip() and not self.razorpay_key_id.startswith("rzp_test_"):
                found.append("RAZORPAY_KEY_ID must be a TEST key (rzp_test_...). Live keys are refused: TravelMate "
                             "does not book or deliver anything yet, so it must not take real money")
        if self.weather_provider == "openweather":
            need("weather_api_key", self.weather_api_key, "WEATHER_PROVIDER=openweather")
        if self.currency_provider == "exchangerate_api":
            need("currency_api_key", self.currency_api_key, "CURRENCY_PROVIDER=exchangerate_api")

        if self.is_production:
            if self.argon2_memory_cost_kib < 19_456 or self.argon2_time_cost < 2:
                found.append("ARGON2 cost too low for production (need memory >= 19456 KiB and time_cost >= 2)")
            if "*" in self.cors_allowed_origins:
                found.append("CORS_ALLOWED_ORIGINS must not contain '*' in production")
            if not self.app_base_url.startswith("https://"):
                found.append("APP_BASE_URL must use https in production")
        return found


def validate_settings(settings: Settings) -> Settings:
    """Raise ConfigError listing every problem; never includes secret values."""
    problems = settings.problems()
    if problems:
        raise ConfigError("Invalid configuration:\n  - " + "\n  - ".join(problems))
    return settings


@lru_cache
def get_settings() -> Settings:
    return validate_settings(Settings())
