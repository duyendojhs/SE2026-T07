#!/usr/bin/env bash
# Unified local verification mirroring .github/workflows/ci.yml (fail-fast).
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

RUN_BACKEND=0
RUN_FRONTEND=0
RUN_COMPOSE=0

if [ "$#" -eq 0 ]; then
  RUN_BACKEND=1
  RUN_FRONTEND=1
  RUN_COMPOSE=1
else
  for arg in "$@"; do
    case "$arg" in
      --backend) RUN_BACKEND=1 ;;
      --frontend) RUN_FRONTEND=1 ;;
      --compose) RUN_COMPOSE=1 ;;
      --all)
        RUN_BACKEND=1
        RUN_FRONTEND=1
        RUN_COMPOSE=1
        ;;
      -h|--help)
        echo "Usage: $0 [--backend] [--frontend] [--compose] [--all]"
        exit 0
        ;;
      *)
        echo "Unknown flag: $arg" >&2
        echo "Usage: $0 [--backend] [--frontend] [--compose] [--all]" >&2
        exit 2
        ;;
    esac
  done
fi

if [ "$RUN_BACKEND" -eq 1 ]; then
  echo "==> Backend: ruff check, mypy, pytest"
  # shortcut: mirrors ci.yml (ruff format --check deferred pending style(backend) PR).
  (cd backend && ruff check . && mypy app && pytest -q)
fi

if [ "$RUN_FRONTEND" -eq 1 ]; then
  echo "==> Frontend: lint, typecheck, format:check, test, build"
  (cd frontend && npm run lint && npm run typecheck && npm run format:check && npm test && npm run build)
fi

if [ "$RUN_COMPOSE" -eq 1 ]; then
  echo "==> Compose: config & env forwarding"
  python3 scripts/ci/verify_compose_env.py
fi

echo "All selected verification checks passed."
