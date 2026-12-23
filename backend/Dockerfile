FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install dependencies from pyproject.toml before copying source so code edits
# reuse the cached dependency layer.
COPY pyproject.toml ./
RUN pip install --no-cache-dir --upgrade pip setuptools wheel \
    && mkdir -p app && touch app/__init__.py \
    && pip install --no-cache-dir --no-build-isolation . \
    && rm -rf app

COPY alembic.ini ./
COPY app ./app
COPY alembic ./alembic
COPY entrypoint.sh ./entrypoint.sh

RUN pip install --no-cache-dir --no-deps --no-build-isolation . \
    && chmod +x /app/entrypoint.sh

EXPOSE 8000

CMD ["/app/entrypoint.sh"]
