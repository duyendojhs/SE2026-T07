#!/bin/sh
set -eu

alembic upgrade head
python -m app.consents.preflight --require-migrated --require-marker-key
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
