FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install dependencies first for better layer caching.
COPY pyproject.toml ./
RUN mkdir -p src/frontierlm && touch src/frontierlm/__init__.py \
    && pip install . && pip uninstall -y frontierlm \
    && rm -rf build src/frontierlm src/*.egg-info

COPY . .
# Versioned inference configs (build context "configs", see docker-compose.yml).
COPY --from=configs inference /app/configs/inference
COPY --from=configs external /app/configs/external
RUN pip install --no-deps . \
    && useradd --create-home --uid 1000 app
USER app

EXPOSE 8000
CMD ["frontierlm", "api", "--port", "8000"]
