import json
from pathlib import Path
from typing import Any

FORBIDDEN_KEYS = {
    "patch",
    "diff",
    "diff_hunk",
    "blob",
    "content",
    "raw_content",
    "file_content",
    "encoded_content",
    "body",
    "body_html",
    "body_text",
    "commit_body",
    "comment_body",
    "authorization",
    "token",
    "access_token",
    "refresh_token",
    "private_key",
    "client_secret",
    "password",
    "secret",
}


def collect_keys(value: Any) -> set[str]:
    """Collect every dictionary key recursively."""

    keys: set[str] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            keys.add(key.lower())
            keys.update(collect_keys(child))
    elif isinstance(value, list):
        for child in value:
            keys.update(collect_keys(child))
    return keys


def test_fixture_contains_no_forbidden_payload() -> None:
    fixtures = [Path(__file__).parent / "fixtures" / "github_metadata.json"]
    fixtures.extend((Path(__file__).parent / "mocks").glob("*.json"))

    for fixture in fixtures:
        payload = json.loads(fixture.read_text(encoding="utf-8"))
        forbidden = FORBIDDEN_KEYS.intersection(collect_keys(payload))

        assert forbidden == set(), f"{fixture.name} contains forbidden keys: {sorted(forbidden)}"


def test_adversarial_fixture_is_explicit_and_scrubbed_by_production_filter() -> None:
    from app.github.allowed_endpoints import strip_payload

    fixture = Path(__file__).parent / "fixtures" / "adversarial" / "webhook_content.json"
    payload = json.loads(fixture.read_text(encoding="utf-8"))
    clean, stripped = strip_payload(payload)

    assert stripped == 20
    issue = clean["payload"]["issue"]
    assert not FORBIDDEN_KEYS.intersection(collect_keys(clean))
    assert "title" in issue
