import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from app.github.allowed_endpoints import EndpointNotAllowed
from app.github.app_auth import GitHubAPIError
from app.github.client import GitHubClient


def test_rate_limit_response_fixtures_are_offline_and_distinguishable() -> None:
    fixtures_path = Path(__file__).parent / "mocks" / "rate_limit_responses_mock.json"
    scenarios = json.loads(fixtures_path.read_text(encoding="utf-8"))

    for name, expected_status, expected_remaining in (
        ("permission_denied", 403, 45),
        ("primary_rate_limit", 403, 0),
        ("secondary_rate_limit", 429, 0),
    ):
        fixture = scenarios[name]
        calls = 0

        def handler(
            request: httpx.Request,
            scenario_name: str = name,
            response_fixture: dict = fixture,
        ) -> httpx.Response:
            nonlocal calls
            calls += 1
            assert request.url.params["case"] == scenario_name
            return httpx.Response(
                response_fixture["status"],
                headers=response_fixture["headers"],
                json=response_fixture["json"],
            )

        client = GitHubClient(
            token_provider=lambda: "offline-fixture-token",
            base_url="https://api.github.com",
            transport=httpx.MockTransport(handler),
            sleep=lambda _: None,
            max_retries=0,
        )
        with pytest.raises(GitHubAPIError) as exc_info:
            client.get_json("/repos/example/project", params={"case": name})

        assert exc_info.value.status_code == expected_status
        assert client.remaining == expected_remaining
        assert calls == 1
        client.close()


def test_rate_limit_retry_after_is_respected() -> None:
    calls = 0
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.headers["Authorization"].startswith("Bearer ")
        if calls == 1:
            return httpx.Response(
                403,
                headers={"Retry-After": "1"},
                json={"message": "secondary rate limit"},
            )
        return httpx.Response(200, json={"full_name": "duyendojhs/SE2026-T07"})

    client = GitHubClient(
        token_provider=lambda: "installation-token",
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
    )
    payload, _ = client.get_json("/repos/duyendojhs/SE2026-T07")

    assert payload["full_name"] == "duyendojhs/SE2026-T07"
    assert calls == 2
    assert sleeps == [1.0]
    client.close()


def test_rate_limit_exhaustion_raises() -> None:
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(403, headers={"Retry-After": "0"}, json={"message": "limited"})

    client = GitHubClient(
        token_provider=lambda: "token",
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
        max_retries=1,
    )
    with pytest.raises(GitHubAPIError):
        client.get_json("/repos/duyendojhs/SE2026-T07")
    assert calls == 2
    client.close()


@pytest.mark.parametrize("error", [httpx.ConnectError("offline"), httpx.ReadTimeout("timed out")])
def test_get_transport_failure_retries_then_succeeds(error: Exception) -> None:
    calls = 0
    sleeps: list[float] = []

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise error
        return httpx.Response(200, json={"ok": True})

    client = GitHubClient(
        token_provider=lambda: "token",
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
    )
    payload, _ = client.get_json("/repos/duyendojhs/SE2026-T07")

    assert payload == {"ok": True}
    assert calls == 2
    assert len(sleeps) == 1
    client.close()


def test_get_transport_failure_exhaustion_preserves_original_error() -> None:
    original = httpx.ConnectError("offline")
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise original

    client = GitHubClient(
        token_provider=lambda: "token",
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
        max_retries=2,
    )
    with pytest.raises(httpx.ConnectError) as exc_info:
        client.get_json("/repos/duyendojhs/SE2026-T07")

    assert exc_info.value is original
    assert calls == 3
    client.close()


def test_get_server_failures_retry_and_backoff_is_capped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0
    sleeps: list[float] = []
    monkeypatch.setattr("app.github.client.random.uniform", lambda _start, _end: 0.0)

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls <= 7:
            return httpx.Response(503)
        return httpx.Response(200, json={"ok": True})

    client = GitHubClient(
        token_provider=lambda: "token",
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
        max_retries=7,
    )
    payload, _ = client.get_json("/repos/duyendojhs/SE2026-T07")

    assert payload == {"ok": True}
    assert calls == 8
    assert sleeps == [1, 2, 4, 8, 16, 32, 60]
    client.close()


def test_forbidden_without_rate_limit_evidence_is_not_retried() -> None:
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(403, json={"message": "forbidden"})

    client = GitHubClient(
        token_provider=lambda: "token",
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
    )
    with pytest.raises(GitHubAPIError) as exc_info:
        client.get_json("/repos/duyendojhs/SE2026-T07")

    assert exc_info.value.status_code == 403
    assert calls == 1
    client.close()


def test_forbidden_with_rate_limit_remaining_zero_retries() -> None:
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(403, headers={"X-RateLimit-Remaining": "0"})
        return httpx.Response(200, json={"ok": True})

    client = GitHubClient(
        token_provider=lambda: "token",
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
    )
    payload, _ = client.get_json("/repos/duyendojhs/SE2026-T07")

    assert payload == {"ok": True}
    assert calls == 2
    client.close()


@pytest.mark.parametrize("status_code", [400, 401, 404, 403])
def test_non_retryable_status_is_not_retried(status_code: int) -> None:
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code)

    client = GitHubClient(
        token_provider=lambda: "token",
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
    )
    with pytest.raises(GitHubAPIError):
        client.get_json("/repos/duyendojhs/SE2026-T07")

    assert calls == 1
    client.close()


@pytest.mark.parametrize("status_code", [403, 429, 503])
def test_post_http_failure_is_not_retried(status_code: int) -> None:
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code, headers={"Retry-After": "0"})

    client = GitHubClient(
        token_provider=lambda: "token",
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
    )
    with pytest.raises(GitHubAPIError):
        client.request("POST", "/graphql", json_body={"query": "query { viewer { login } }"})

    assert calls == 1
    client.close()


def test_post_transport_failure_is_not_retried() -> None:
    calls = 0
    original = httpx.ConnectError("offline")

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise original

    client = GitHubClient(
        token_provider=lambda: "token",
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
    )
    with pytest.raises(httpx.ConnectError) as exc_info:
        client.request("POST", "/graphql", json_body={"query": "query { viewer { login } }"})

    assert exc_info.value is original
    assert calls == 1
    client.close()


@pytest.mark.parametrize("retry_after", ["invalid", "nan", "-1"])
def test_malformed_retry_after_uses_bounded_backoff(
    retry_after: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0
    sleeps: list[float] = []
    monkeypatch.setattr("app.github.client.random.uniform", lambda _start, _end: 0.0)

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": retry_after})
        return httpx.Response(200, json={"ok": True})

    client = GitHubClient(
        token_provider=lambda: "token",
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
    )
    payload, _ = client.get_json("/repos/duyendojhs/SE2026-T07")

    assert payload == {"ok": True}
    assert calls == 2
    assert sleeps == [1]
    client.close()


def test_bad_token_is_not_retried() -> None:
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(401, json={"message": "bad credentials"})

    client = GitHubClient(
        token_provider=lambda: "token",
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
    )
    with pytest.raises(GitHubAPIError):
        client.get_json("/repos/duyendojhs/SE2026-T07")
    assert calls == 1
    client.close()


def test_content_endpoint_is_blocked_before_network() -> None:
    def handler(_: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        raise AssertionError("network should not be called")

    client = GitHubClient(
        token_provider=lambda: "token",
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(EndpointNotAllowed):
        client.get_json("/repos/duyendojhs/SE2026-T07/contents/app.py")
    client.close()


def test_pagination_follows_link_header() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("page") == "2":
            return httpx.Response(200, json=[{"id": 2}])
        return httpx.Response(
            200,
            json=[{"id": 1}],
            headers={
                "Link": (
                    '<https://api.github.com/repos/duyendojhs/SE2026-T07/issues?page=2>; rel="next"'
                )
            },
        )

    client = GitHubClient(
        token_provider=lambda: "token",
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
    )
    pages = list(client.paginate("/repos/duyendojhs/SE2026-T07/issues"))

    assert pages == [[{"id": 1}], [{"id": 2}]]
    client.close()


def test_pagination_next_link_does_not_duplicate_first_page_params() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.params.get("page") == "2":
            return httpx.Response(200, json=[{"id": 2}])
        return httpx.Response(
            200,
            json=[{"id": 1}],
            headers={
                "Link": (
                    "<https://api.github.com/repos/duyendojhs/SE2026-T07/issues"
                    '?state=all&per_page=100&after=cursor&page=2>; rel="next"'
                )
            },
        )

    client = GitHubClient(
        token_provider=lambda: "token",
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
    )
    pages = list(
        client.paginate(
            "/repos/duyendojhs/SE2026-T07/issues",
            params={"state": "all", "per_page": 100},
        )
    )

    assert pages == [[{"id": 1}], [{"id": 2}]]
    assert len(seen) == 2
    assert seen[0].url.params.get_list("state") == ["all"]
    assert seen[1].url.params.get_list("state") == ["all"]
    assert seen[1].url.params.get_list("per_page") == ["100"]
    assert seen[1].url.params["page"] == "2"
    assert seen[1].url.params["after"] == "cursor"
    client.close()


def test_pagination_stops_when_next_link_repeats() -> None:
    calls = 0
    next_link = '<https://api.github.com/repos/duyendojhs/SE2026-T07/issues?page=2>; rel="next"'

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=[{"id": calls}], headers={"Link": next_link})

    client = GitHubClient(
        token_provider=lambda: "token",
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
        max_retries=0,
    )
    pages = list(client.paginate("/repos/duyendojhs/SE2026-T07/issues"))

    assert pages == [[{"id": 1}], [{"id": 2}]]
    assert calls == 2
    client.close()


def test_wait_for_reset_sleeps_in_bounded_slices(caplog: pytest.LogCaptureFixture) -> None:
    sleeps: list[float] = []
    client = GitHubClient(
        token_provider=lambda: "token",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})),
        sleep=sleeps.append,
        reserve=100,
    )
    client.remaining = 0
    client.reset_at = datetime.now(UTC) + timedelta(seconds=150)

    with caplog.at_level("INFO"):
        client._wait_for_reset()

    assert sleeps[:2] == [60.0, 60.0]
    assert sleeps[2] == pytest.approx(30.0, abs=0.01)
    assert "rate-limit reserve reached" in caplog.text
    client.close()


def test_wait_for_reset_noop_above_reserve() -> None:
    sleeps: list[float] = []
    client = GitHubClient(
        token_provider=lambda: "token",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})),
        sleep=sleeps.append,
        reserve=100,
    )
    client.remaining = 500
    client.reset_at = datetime.now(UTC) + timedelta(seconds=150)

    client._wait_for_reset()

    assert sleeps == []
    client.close()
