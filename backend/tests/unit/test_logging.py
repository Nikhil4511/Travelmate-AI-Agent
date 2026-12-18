import json

import pytest

from app.core.logging import configure_logging, get_logger, redact


def test_redacts_keys_bearer_passwords_and_url_credentials():
    text = ("key sk-abcdefghijklmnop1234 Authorization: Bearer eyJhbGc.abc.def "
            "password=hunter2 url postgresql+asyncpg://user:dbpass@host/db redis://:redispw@r:6379/0")
    out = redact(text)
    for leaked in ("sk-abcdefghijklmnop1234", "eyJhbGc", "hunter2", "dbpass", "redispw"):
        assert leaked not in out
    assert "user:" in out and "@host/db" in out  # structure preserved for debugging


def test_logger_emits_json_with_redaction_and_context(capsys: pytest.CaptureFixture[str]):
    import structlog
    configure_logging("INFO")
    structlog.contextvars.bind_contextvars(request_id="req-1")
    try:
        get_logger("t").info("login", token="abc123secret")
    finally:
        structlog.contextvars.clear_contextvars()
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line["event"] == "login" and line["request_id"] == "req-1" and line["level"] == "info"
    assert "abc123secret" not in json.dumps(line)
