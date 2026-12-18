"""What may leave the process towards LangSmith."""

import json

from app.observability.redaction import mask, scrub

SECRETS = ["sk-proj-abcdefghijklmnop1234", "lsv2_pt_abcdef1234567890", "Bearer abcdef123456789xyz",
           "eyJhbGciOi.eyJzdWIiOiIx.c2lnbmF0dXJl", "alice@example.com", "4111 1111 1111 1111"]


def test_secrets_are_masked_even_when_content_is_allowed() -> None:
    out = mask("keys: " + " | ".join(SECRETS))
    for secret in SECRETS:
        assert secret not in out
    assert "[email]" in out and "[secret]" in out and "[number]" in out


def test_content_hidden_by_default_but_structure_kept() -> None:
    message = {"lc": 1, "type": "constructor", "id": ["langchain", "schema", "messages", "HumanMessage"],
               "kwargs": {"content": "Plan Lisbon for Alice, alice@example.com", "type": "human",
                          "usage_metadata": {"input_tokens": 12, "output_tokens": 3}}}
    out = scrub({"messages": [[message]]}, hide_content=True)
    text = json.dumps(out)
    assert "Lisbon" not in text and "alice" not in text.lower()
    assert "[hidden:" in text and "HumanMessage" in text and '"input_tokens": 12' in text


def test_hide_off_still_masks_pii_but_keeps_text() -> None:
    out = scrub({"content": "Plan Lisbon, mail alice@example.com"}, hide_content=False)
    assert out == {"content": "Plan Lisbon, mail [email]"}


def test_scrub_does_not_mutate_and_bounds_depth() -> None:
    original = {"content": "secret text"}
    scrub(original, hide_content=True)
    assert original == {"content": "secret text"}
    deep: dict = {}
    cursor = deep
    for _ in range(40):
        cursor["x"] = {}
        cursor = cursor["x"]
    assert "[truncated]" in json.dumps(scrub(deep, hide_content=True))
