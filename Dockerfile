# One image, used for both running the API and running the tests.
#
# Beyond the usual reproducibility argument, this image is load-bearing on Windows hosts
# where Application Control blocks unsigned native extension DLLs (tiktoken, which
# LiteLLM imports at module load). Inside a Linux container that policy does not apply.

FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PROJECT_ENVIRONMENT=/usr/local

WORKDIR /app

# Dependencies first, so editing source does not invalidate the dependency layer.
COPY pyproject.toml README.md ./
COPY src ./src
# Editable, deliberately. With --no-editable the package is copied into site-packages
# and the ./src bind mount below becomes decorative: the container keeps running the
# code baked in at build time. That silently defeats --reload AND makes the invariant
# break-tests pass against stale code, which is a much worse failure than a slow rebuild.
RUN uv sync

COPY migrations ./migrations
COPY tests ./tests

EXPOSE 8000

CMD ["uvicorn", "sentinel.api:app", "--host", "0.0.0.0", "--port", "8000"]
