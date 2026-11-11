import pytest

from app.core.config import Settings, validate_settings
from app.core.exceptions import ConfigError
from tests.conftest import make_settings

REAL_URLS = dict(
    database_url="postgresql+asyncpg://u:p@db:5432/x",
    redis_url="redis://:p@redis:6379/0",
)


def test_valid_config_passes():
    assert validate_settings(make_settings()).environment == "test"


def test_all_problems_reported_together_for_an_empty_environment():
    with pytest.raises(ConfigError) as exc:
        validate_settings(Settings(_env_file=None, environment="development"))
    msg = str(exc.value)
    for name in ("SECRET_KEY", "JWT_SECRET_KEY", "DATABASE_URL", "REDIS_URL"):
        assert name in msg
    assert "OPENAI_API_KEY" not in msg  # LLM is opt-in


def test_short_secret_rejected():
    with pytest.raises(ConfigError, match="at least 32"):
        validate_settings(make_settings(secret_key="short"))


def test_identical_secrets_rejected():
    with pytest.raises(ConfigError, match="must be different"):
        validate_settings(make_settings(jwt_secret_key="s" * 40))


def test_llm_credentials_required_only_when_enabled():
    validate_settings(make_settings(llm_enabled=False))
    with pytest.raises(ConfigError, match="OPENAI_API_KEY"):
        validate_settings(make_settings(llm_enabled=True))
    llm = dict(llm_enabled=True, openai_api_key="k", openai_model_fast="a", openai_model_reasoning="b")
    validate_settings(make_settings(**llm))


def test_provider_credentials_required_only_for_selected_provider():
    validate_settings(make_settings(flights_provider="demo"))
    with pytest.raises(ConfigError, match="AMADEUS_CLIENT_ID"):
        validate_settings(make_settings(flights_provider="amadeus"))


def test_langsmith_key_required_when_tracing():
    with pytest.raises(ConfigError, match="LANGSMITH_API_KEY"):
        validate_settings(make_settings(langsmith_tracing=True))


def test_production_rules():
    with pytest.raises(ConfigError) as exc:
        validate_settings(make_settings(environment="production", cors_allowed_origins=["*"], **REAL_URLS))
    assert "CORS" in str(exc.value) and "APP_BASE_URL" in str(exc.value)
    strong = dict(argon2_time_cost=3, argon2_memory_cost_kib=65_536, argon2_parallelism=4)
    ua = "TravelMateAI/1.0 (ops@example.com)"
    validate_settings(make_settings(environment="production", cors_allowed_origins=["https://a.example"],
                                    app_base_url="https://a.example", nominatim_user_agent=ua, **strong, **REAL_URLS))


def test_secrets_never_leak_into_repr_or_errors():
    assert "TOPSECRET" not in repr(make_settings(secret_key="TOPSECRET" + "x" * 30))
    with pytest.raises(ConfigError) as exc:
        validate_settings(make_settings(secret_key="TOPSECRET"))
    assert "TOPSECRET" not in str(exc.value)


def test_invalid_provider_value_rejected():
    with pytest.raises(ValueError):
        make_settings(flights_provider="nonsense")


def test_cors_origins_parsed_from_comma_separated_env(monkeypatch):
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "http://a.example, http://b.example")
    assert Settings(_env_file=None).cors_allowed_origins == ["http://a.example", "http://b.example"]


def test_openai_base_url_must_be_http_s_and_https_in_production():
    assert any("OPENAI_BASE_URL" in p for p in make_settings(openai_base_url="ftp://x").problems())
    assert not any("OPENAI_BASE_URL" in p for p in make_settings(openai_base_url="http://localhost:9/v1").problems())
    prod = make_settings(environment="production", openai_base_url="http://proxy/v1", database_url="postgresql+asyncpg://a:b@h/d",
                         redis_url="redis://:p@h:6379/0", app_base_url="https://x.example", argon2_time_cost=3,
                         argon2_memory_cost_kib=65536)
    assert any("OPENAI_BASE_URL must use https" in p for p in prod.problems())
