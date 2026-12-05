FROM python:3.12-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /uvx /bin/
WORKDIR /app
ENV CALLGUARD_IN_DOCKER=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy JUDGE_BACKEND=mock PYTHONHASHSEED=0 \
    HYPOTHESIS_STORAGE_DIRECTORY=/tmp/hypothesis XDG_CACHE_HOME=/tmp/.cache
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-dev

FROM base AS runtime
COPY src/ src/
COPY policies/ policies/
COPY lexicons/ lexicons/
COPY data/ data/
COPY schema/ schema/
COPY README.md ./
RUN uv sync --frozen --no-dev
ENV PATH="/app/.venv/bin:$PATH"
CMD ["callguard", "demo"]

FROM runtime AS test
RUN uv sync --frozen
COPY tests/ tests/
CMD ["pytest", "-q", "--cov=callguard", "-p", "no:cacheprovider"]
