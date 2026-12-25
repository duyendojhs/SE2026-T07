FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install pinned runtime dependencies before copying source to keep cache hits
# and guarantee parity between CI and container images.
COPY requirements.lock ./
RUN pip install --no-cache-dir --upgrade pip setuptools wheel \
    && pip install --no-cache-dir -r requirements.lock

COPY pyproject.toml ./
COPY alembic.ini ./
COPY app ./app
COPY alembic ./alembic
COPY entrypoint.sh ./entrypoint.sh

RUN pip install --no-cache-dir --no-deps --no-build-isolation . \
    && python -m pip uninstall -y pip setuptools wheel \
    && rm -rf /usr/local/lib/python3.12/ensurepip \
    && chmod +x /app/entrypoint.sh \
    && groupadd --system appuser \
    && useradd --system --gid appuser --home-dir /app --no-create-home appuser \
    && chown -R appuser:appuser /app \
    && mkdir -p /var/lib/audit-anchors \
    && chown 999:999 /var/lib/audit-anchors

# Set after dependency install so per-commit SHA updates keep layer cache warm.
ARG APP_GIT_SHA=dev
ENV APP_GIT_SHA=${APP_GIT_SHA}

USER appuser

EXPOSE 8000

CMD ["/app/entrypoint.sh"]
