"""Stdlib-only smoke checker for a live Docker Compose or production stack."""

from __future__ import annotations

import argparse
import http.server
import json
import sys
import threading
import time
import urllib.error
import urllib.request
from email.message import Message


def _fetch(url: str, timeout: float = 10.0) -> tuple[int, Message, bytes]:
    req = urllib.request.Request(url, headers={"Accept": "application/json,text/html"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as exc:
        body = exc.read()
        headers = exc.headers
        exc.close()
        return exc.code, headers, body


def _check_headers(headers: Message, label: str) -> list[str]:
    errors: list[str] = []
    if headers.get("x-content-type-options", "").lower() != "nosniff":
        errors.append(f"{label}: missing X-Content-Type-Options: nosniff")
    if headers.get("x-frame-options", "").upper() != "DENY":
        errors.append(f"{label}: missing X-Frame-Options: DENY")
    if not headers.get("referrer-policy"):
        errors.append(f"{label}: missing Referrer-Policy header")
    return errors


def check_once(
    api_url: str,
    web_url: str,
    *,
    expect_sha: str | None = None,
    check_security_headers: bool = False,
) -> list[str]:
    """Run all 5 live checks once and return a list of failure descriptions."""
    api = api_url.rstrip("/")
    web = web_url.rstrip("/")
    errors: list[str] = []

    try:
        code, headers, body = _fetch(f"{api}/health")
        if code != 200:
            errors.append(f"/health returned HTTP {code}")
        else:
            payload = json.loads(body.decode("utf-8"))
            if not isinstance(payload, dict) or payload.get("status") != "ok":
                errors.append(f"/health unexpected payload: {payload!r}")
            else:
                if expect_sha and payload.get("git_sha") != expect_sha:
                    errors.append(
                        f"/health git_sha mismatch: got {payload.get('git_sha')!r}, "
                        f"expected {expect_sha!r}"
                    )
                if check_security_headers:
                    errors.extend(_check_headers(headers, "/health"))
    except (OSError, urllib.error.URLError, ValueError) as exc:
        errors.append(f"/health failed: {exc}")

    try:
        code, _, body = _fetch(f"{api}/ready")
        if code != 200:
            errors.append(f"/ready returned HTTP {code}")
        else:
            payload = json.loads(body.decode("utf-8"))
            if not isinstance(payload, dict):
                errors.append(f"/ready unexpected payload: {payload!r}")
            else:
                for key in ("status", "database", "redis"):
                    if payload.get(key) != "ok":
                        errors.append(f"/ready {key}={payload.get(key)!r} (expected 'ok')")
    except (OSError, urllib.error.URLError, ValueError) as exc:
        errors.append(f"/ready failed: {exc}")

    try:
        code, _, _ = _fetch(f"{api}/api/v1/me")
        if code != 401:
            errors.append(f"/api/v1/me without auth returned HTTP {code} (expected 401)")
    except (OSError, urllib.error.URLError) as exc:
        errors.append(f"/api/v1/me failed: {exc}")

    try:
        code, headers, body = _fetch(f"{web}/")
        text = body.decode("utf-8", errors="replace").lower()
        if code != 200:
            errors.append(f"web / returned HTTP {code}")
        elif not text.strip() or ("<html" not in text and "<!doctype html" not in text):
            errors.append("web / returned empty or non-HTML body")
        elif check_security_headers:
            errors.extend(_check_headers(headers, "web /"))
    except (OSError, urllib.error.URLError) as exc:
        errors.append(f"web / failed: {exc}")

    try:
        code, _, body = _fetch(f"{web}/privacy")
        if code != 200:
            errors.append(f"web /privacy returned HTTP {code}")
        elif "Zero-Code Retention Policy" not in body.decode("utf-8", errors="replace"):
            errors.append("web /privacy is missing the privacy statement")
    except (OSError, urllib.error.URLError) as exc:
        errors.append(f"web /privacy failed: {exc}")

    return errors


def wait_until_healthy(
    api_url: str,
    web_url: str,
    *,
    timeout: int = 120,
    interval: float = 5.0,
    expect_sha: str | None = None,
    check_security_headers: bool = False,
) -> int:
    """Retry check_once until all checks pass or timeout expires."""
    deadline = time.monotonic() + timeout
    attempt = 0
    while True:
        attempt += 1
        errors = check_once(
            api_url,
            web_url,
            expect_sha=expect_sha,
            check_security_headers=check_security_headers,
        )
        if not errors:
            print(f"Smoke check passed on attempt {attempt} (5/5 checks ok).")
            return 0
        print(f"Attempt {attempt} failed: {'; '.join(errors)}")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            print(f"ERROR: smoke check timed out after {timeout}s.")
            return 1
        time.sleep(min(interval, remaining))


def _self_test() -> int:
    me_status = 401
    redis_status = "ok"
    sha = "abc123"
    send_headers = True
    privacy_status = 200
    valid_privacy_body = "<h2>1. Zero-Code Retention Policy</h2>"
    privacy_body = valid_privacy_body

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            routes = {
                "/health": (200, "application/json", json.dumps({"status": "ok", "git_sha": sha})),
                "/ready": (200, "application/json", json.dumps({"status": "ok", "database": "ok", "redis": redis_status})),
                "/api/v1/me": (me_status, "application/json", "{}"),
                "/": (200, "text/html", "<!doctype html><html><body>ok</body></html>"),
                "/privacy": (privacy_status, "text/html", privacy_body),
            }
            code, ctype, body = routes.get(self.path, (404, "text/plain", "not found"))
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            if send_headers:
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
            self.end_headers()
            self.wfile.write(body.encode("utf-8"))

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        assert check_once(base, base, expect_sha="abc123", check_security_headers=True) == []
        me_status = 200
        assert any("401" in e for e in check_once(base, base))
        me_status = 401
        redis_status = "down"
        assert any("redis" in e for e in check_once(base, base))
        redis_status = "ok"
        privacy_status = 500
        assert any("/privacy returned HTTP 500" in e for e in check_once(base, base))
        privacy_status = 200
        privacy_body = '<article aria-label="Privacy statement"></article>'
        assert any("missing the privacy statement" in e for e in check_once(base, base))
        privacy_body = valid_privacy_body
        assert any("git_sha" in e for e in check_once(base, base, expect_sha="deadbeef"))
        send_headers = False
        assert any("X-Content-Type-Options" in e for e in check_once(base, base, check_security_headers=True))
    finally:
        server.shutdown()
        server.server_close()
    print("docker_smoke self-test: ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify a running SE2026-T07 stack.")
    parser.add_argument("--api-url", help="Backend base URL, e.g. http://localhost:8000")
    parser.add_argument("--web-url", help="Frontend base URL, e.g. http://localhost:3000")
    parser.add_argument("--timeout", type=int, default=120, help="Total wait seconds")
    parser.add_argument("--interval", type=float, default=5.0, help="Seconds between retries")
    parser.add_argument("--expect-sha", help="Assert /health git_sha matches this value")
    parser.add_argument(
        "--check-security-headers",
        action="store_true",
        help="Assert baseline security headers on /health and web /",
    )
    parser.add_argument("--self-test", action="store_true", help="Run built-in HTTP self-test")
    args = parser.parse_args(argv)

    if args.self_test:
        return _self_test()
    if not args.api_url or not args.web_url:
        parser.error("--api-url and --web-url are required unless --self-test is used")
    return wait_until_healthy(
        args.api_url,
        args.web_url,
        timeout=args.timeout,
        interval=args.interval,
        expect_sha=args.expect_sha,
        check_security_headers=args.check_security_headers,
    )


if __name__ == "__main__":
    sys.exit(main())
