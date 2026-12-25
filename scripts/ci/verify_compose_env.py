"""Validate Compose configs and withdrawal-marker env forwarding."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

COMPOSE_FILES = ("compose.yml", "compose.coolify.yml", "compose.release.yml")
REQUIRED_DOCKERFILES = ("backend/Dockerfile", "frontend/Dockerfile")
TARGET_SERVICES = ("backend", "worker")
SYNTHETIC_ENV = {
    "WITHDRAWAL_MARKER_HMAC_SECRET": "ci-synthetic-marker-secret-32b!!",
    "WITHDRAWAL_MARKER_KEY_ID": "ci-v2",
    "WITHDRAWAL_MARKER_PREVIOUS_SECRETS": json.dumps(
        {"ci-v1": "ci-synthetic-prev-secret-32b!!!!"}
    ),
    "AUDIT_CHECKPOINT_PATH": "/tmp/ci-audit-anchors",
}
BACKEND_ONLY_SYNTHETIC_ENV = {
    "SYNC_COOLDOWN_SECONDS": "420",
    "COOKIE_SECURE": "true",
}


def check_compose_services(
    services: dict[str, Any],
    expected: dict[str, str],
    compose_file: str,
    *,
    backend_expected: dict[str, str] | None = None,
) -> tuple[bool, list[str]]:
    """Return (ok, messages) verifying expected env vars exist on target services."""
    ok = True
    messages: list[str] = []
    for service in TARGET_SERVICES:
        required = dict(expected)
        if service == "backend" and backend_expected:
            required.update(backend_expected)
        resolved_env = services.get(service, {}).get("environment", {})
        missing = [k for k, v in required.items() if resolved_env.get(k) != v]
        matched = len(required) - len(missing)
        messages.append(f"{compose_file} {service}: {matched}/{len(required)}")
        if missing:
            ok = False
            messages.append(f"ERROR: {compose_file} {service} missing: {', '.join(missing)}")
    return ok, messages


def verify_compose_files(files: tuple[str, ...] = COMPOSE_FILES) -> int:
    """Validate Dockerfiles, compose syntax, and withdrawal-marker env wiring."""
    failed = False
    for dockerfile in REQUIRED_DOCKERFILES:
        if not Path(dockerfile).is_file():
            print(f"ERROR: {dockerfile} is missing")
            failed = True

    env = dict(os.environ, **SYNTHETIC_ENV, **BACKEND_ONLY_SYNTHETIC_ENV)
    for compose_file in files:
        cfg_proc = subprocess.run(
            ["docker", "compose", "--env-file", ".env.example", "-f", compose_file, "config", "-q"],
            capture_output=True,
            text=True,
            check=False,
        )
        if cfg_proc.returncode != 0:
            print(f"ERROR: {compose_file} config -q failed (rc={cfg_proc.returncode})")
            if cfg_proc.stderr:
                print(cfg_proc.stderr.strip())
            failed = True
            continue

        json_proc = subprocess.run(
            [
                "docker",
                "compose",
                "--env-file",
                ".env.example",
                "-f",
                compose_file,
                "config",
                "--format",
                "json",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if json_proc.returncode != 0:
            print(f"ERROR: {compose_file} failed to resolve (rc={json_proc.returncode})")
            failed = True
            continue

        services = json.loads(json_proc.stdout)["services"]
        ok, messages = check_compose_services(
            services,
            SYNTHETIC_ENV,
            compose_file,
            backend_expected=BACKEND_ONLY_SYNTHETIC_ENV,
        )
        for line in messages:
            print(line)
        if not ok:
            failed = True

    return 1 if failed else 0


def _self_test() -> int:
    good = {
        "backend": {"environment": {**SYNTHETIC_ENV, **BACKEND_ONLY_SYNTHETIC_ENV}},
        "worker": {"environment": dict(SYNTHETIC_ENV)},
    }
    ok, _ = check_compose_services(
        good,
        SYNTHETIC_ENV,
        "good.yml",
        backend_expected=BACKEND_ONLY_SYNTHETIC_ENV,
    )
    assert ok, "expected good compose services to pass"

    bad = {
        "backend": {"environment": dict(SYNTHETIC_ENV)},
        "worker": {"environment": {"WITHDRAWAL_MARKER_KEY_ID": "ci-v2"}},
    }
    ok, msgs = check_compose_services(
        bad,
        SYNTHETIC_ENV,
        "bad.yml",
        backend_expected=BACKEND_ONLY_SYNTHETIC_ENV,
    )
    assert not ok and any("worker missing" in m for m in msgs), "expected missing env to fail"
    assert any("backend missing" in m and "SYNC_COOLDOWN_SECONDS" in m for m in msgs)
    assert any("backend missing" in m and "COOKIE_SECURE" in m for m in msgs)
    print("verify_compose_env self-test: ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if args == ["--self-test"]:
        return _self_test()
    if args:
        print(f"Usage: {Path(sys.argv[0]).name} [--self-test]", file=sys.stderr)
        return 2
    return verify_compose_files()


if __name__ == "__main__":
    sys.exit(main())
