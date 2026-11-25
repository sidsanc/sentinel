# Two images from one file.
#
#   dev      what `docker compose` runs: dev dependencies (pytest, ruff, mypy) and the tests,
#            so `make check-docker` works. Never ship this.
#   runtime  what would ship: no dev dependencies, no tests, no compilers' worth of tooling.
#            It is the LAST stage, so a plain `docker build .` produces this one -- the safe
#            default is the one that cannot be mistaken for a development image.
#
# Beyond the usual reproducibility argument, the container is load-bearing on Windows hosts
# where Application Control blocks unsigned native extension DLLs (tiktoken, which LiteLLM
# imports at module load). Inside a Linux container that policy does not apply.

FROM python:3.12-slim AS base

COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PROJECT_ENVIRONMENT=/usr/local

# Not root. Nothing this service does needs it, and a process that can be talked into
# running code (a prompt-injected log line reaching a tool, one day) should not hold it.
RUN useradd --system --create-home --uid 10001 sentinel

WORKDIR /app

# The lockfile is an input to the build, and `--locked` makes a stale one a build failure.
# Without both, every build re-resolves from pyproject's ranges and two clean checkouts can
# end up on different dependency versions, which would quietly break "runs from a clean
# checkout" -- the gate this repo holds every milestone to.
COPY pyproject.toml uv.lock README.md ./
COPY src ./src


FROM base AS dev

# Editable, deliberately. With --no-editable the package is copied into site-packages
# and the ./src bind mount becomes decorative: the container keeps running the
# code baked in at build time. That silently defeats --reload AND makes the invariant
# break-tests pass against stale code, which is a much worse failure than a slow rebuild.
RUN uv sync --locked

COPY migrations ./migrations
COPY tests ./tests
# chaos/ is in pyproject's mypy `files`, so the typecheck gate reads it from here.
# Without this COPY, `make typecheck-docker` failed with "Cannot read file 'chaos'"
# and the strict typecheck of chaos/ had never actually run in the container.
# DEV STAGE ONLY: operational tooling must not ship in runtime.
COPY chaos ./chaos
RUN chown -R sentinel:sentinel /app
USER sentinel

EXPOSE 8000
CMD ["uvicorn", "sentinel.api:app", "--host", "0.0.0.0", "--port", "8000"]


FROM base AS runtime

# --no-dev: no pytest, ruff, mypy or testcontainers in the image that would ship.
RUN uv sync --locked --no-dev

COPY migrations ./migrations
RUN chown -R sentinel:sentinel /app
USER sentinel

EXPOSE 8000
CMD ["uvicorn", "sentinel.api:app", "--host", "0.0.0.0", "--port", "8000"]
