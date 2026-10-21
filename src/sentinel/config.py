"""Application settings, from environment variables, in one place.

Nothing in the *request path* reads os.environ, and nothing hardcodes a model name. The
exception is `preflight.py`, which must read provider API keys under the names LiteLLM
uses (`GROQ_API_KEY` and so on) — those are not `SENTINEL_*` settings. That exception is
deliberate and is why preflight is not imported by the API.

The rule exists so that when M9 starts routing cheap models to triage and expensive ones
to synthesis, you change config and not business logic.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="SENTINEL_",
        extra="ignore",
    )

    database_url: str = "postgresql://sentinel:sentinel@localhost:5432/sentinel"

    # Where spans go. Jaeger listens on 4317 for OTLP/gRPC.
    otlp_endpoint: str = "http://localhost:4317"
    service_name: str = "sentinel"
    traces_enabled: bool = True

    # The model layer. Two entries, so failover is real and not theoretical.
    # Both are open weights: the split is large-hosted vs small-local, not open vs closed.
    # Verified against Groq's live /v1/models list, not its docs page — see DECISIONS.md
    # D-006. `make preflight` re-checks this; a dead primary is invisible at runtime
    # because the fallback answers and the request still returns 200.
    primary_model: str = "groq/openai/gpt-oss-120b"
    fallback_model: str = "ollama/llama3.2"

    # Both of these are deliberate. An unbounded generation is a bug, and a call with no
    # timeout will eventually hang a worker in production.
    max_tokens: int = 512
    model_timeout_s: float = 60.0

    # How long one request may hold the claim on an alert before another delivery can take
    # it over. It must exceed the slowest legitimate model call -- the primary timing out
    # and then the fallback running -- or a slow call would be mistaken for a dead one and
    # the alert investigated twice.
    claim_lease_s: float = 180.0

    log_level: str = "INFO"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached so every module sees the same object, and tests can clear the cache."""
    return Settings()
