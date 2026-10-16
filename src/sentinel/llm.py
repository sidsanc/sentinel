"""The one and only place this system talks to a language model.

Every model call in Sentinel goes through `complete()`. Not because of tidiness, but
because there are five things you must do on every call and will forget on some of them:

  1. bound the output (max_tokens) so a runaway generation cannot bankrupt a run
  2. bound the time (timeout) so a hung provider cannot pin a worker forever
  3. fall back to a second model when the first is unavailable
  4. record what it cost, in integer microdollars
  5. wrap it in a span so it shows up in the trace waterfall

LiteLLM is the adapter underneath. It takes "provider/model" strings and speaks to
Anthropic, OpenAI, Ollama and others through one interface, so swapping models is a
config change. In M8 this same function grows task-based routing; nothing that calls it
has to change.
"""

import time
from typing import Any

import litellm
from litellm.exceptions import (
    APIConnectionError,
    AuthenticationError,
    BadRequestError,
    NotFoundError,
    RateLimitError,
    ServiceUnavailableError,
    Timeout,
)
from opentelemetry.trace import SpanKind, Status, StatusCode

from sentinel.config import get_settings
from sentinel.errors import RetriableError, TerminalError
from sentinel.models import LlmResult
from sentinel.telemetry import get_logger, get_tracer

# LiteLLM is chatty on import and will phone home unless told not to.
litellm.telemetry = False
litellm.drop_params = True

# Retrying these is reasonable; the call might succeed next time.
_RETRIABLE = (RateLimitError, Timeout, APIConnectionError, ServiceUnavailableError)
# Retrying these just burns time and money in the same shape.
_TERMINAL = (BadRequestError, AuthenticationError, NotFoundError)

# When every fallback fails, LiteLLM does not re-raise the underlying typed exception.
# It raises a bare `Exception` whose message embeds the last provider error
# (see litellm/litellm_core_utils/fallback_utils.py). Nothing typed survives, so the
# only signal left is the text. These markers classify it back into our two kinds.
#
# This is a heuristic and it is documented as one. It is still far better than letting
# a bare Exception escape as a 500, which is what happened before this existed.
_TERMINAL_MARKERS = (
    "authenticationerror",
    "invalid api key",
    "no api key",
    "badrequesterror",
    "notfounderror",
    "model not found",
    "permissiondenied",
)


def _looks_terminal(message: str) -> bool:
    lowered = message.lower()
    return any(marker in lowered for marker in _TERMINAL_MARKERS)


def _to_microdollars(usd: float | None) -> int:
    """USD float -> integer microdollars. Rounds, never truncates silently."""
    if not usd or usd < 0:
        return 0
    return int(round(usd * 1_000_000))


def _extract_cost(response: Any) -> int:
    """Ask LiteLLM what the call cost.

    Two sources, because LiteLLM populates them inconsistently across providers, and a
    local Ollama model legitimately costs nothing.
    """
    hidden = getattr(response, "_hidden_params", None) or {}
    if isinstance(hidden, dict) and hidden.get("response_cost") is not None:
        return _to_microdollars(float(hidden["response_cost"]))
    try:
        return _to_microdollars(litellm.completion_cost(completion_response=response))
    except Exception:  # noqa: BLE001 - cost is best-effort; a miss must not fail the run
        return 0


async def complete(
    prompt: str,
    *,
    run_id: str,
    system: str | None = None,
    prompt_version: str = "unversioned",
) -> LlmResult:
    """Send one prompt, get one normalised result back.

    Raises RetriableError or TerminalError. Never raises a provider-specific exception,
    so callers never import a provider SDK.
    """
    settings = get_settings()
    log = get_logger().bind(run_id=run_id)

    messages: list[dict[str, str]] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    with get_tracer().start_as_current_span("llm.complete", kind=SpanKind.CLIENT) as span:
        # These attribute names follow the OTel GenAI conventions. See
        # docs/otel-version.md for the version pinned, and why that matters.
        span.set_attribute("gen_ai.system", "litellm")
        span.set_attribute("gen_ai.request.model", settings.primary_model)
        span.set_attribute("gen_ai.request.max_tokens", settings.max_tokens)
        span.set_attribute("sentinel.run_id", run_id)
        # Which prompt produced this. When accuracy moves at M3 you must be able to
        # say whether the prompt changed or the model did; without this you cannot.
        span.set_attribute("sentinel.prompt_version", prompt_version)

        started = time.perf_counter()
        try:
            response = await litellm.acompletion(
                model=settings.primary_model,
                messages=messages,
                max_tokens=settings.max_tokens,
                timeout=settings.model_timeout_s,
                # If the primary is down, LiteLLM transparently tries this next.
                # Kill your primary API key and watch this line earn its keep.
                fallbacks=[settings.fallback_model],
            )
        except _TERMINAL as exc:
            span.set_status(Status(StatusCode.ERROR, str(exc)))
            log.error("llm.terminal", error=str(exc))
            raise TerminalError(
                f"Model call rejected and will not succeed on retry: {exc}"
            ) from exc
        except _RETRIABLE as exc:
            span.set_status(Status(StatusCode.ERROR, str(exc)))
            log.warning("llm.retriable", error=str(exc))
            raise RetriableError(f"Model call failed transiently: {exc}") from exc
        except Exception as exc:  # noqa: BLE001 - the model-call boundary: convert, never leak
            # Reached when every fallback failed and LiteLLM collapsed the typed
            # exception into a bare one. Classify by message and convert; a provider
            # exception must never reach the HTTP layer as an unhandled 500.
            span.set_status(Status(StatusCode.ERROR, str(exc)))
            message = str(exc)
            if _looks_terminal(message):
                log.error("llm.terminal.untyped", error=message)
                raise TerminalError(f"All model attempts failed permanently: {message}") from exc
            log.warning("llm.retriable.untyped", error=message)
            raise RetriableError(f"All model attempts failed: {message}") from exc

        latency_ms = int((time.perf_counter() - started) * 1000)

        usage = getattr(response, "usage", None)
        result = LlmResult(
            # The model that actually answered, which is not always the one requested --
            # that is the whole point of the fallback.
            model=getattr(response, "model", settings.primary_model),
            text=(response.choices[0].message.content or "").strip(),
            prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
            cost_microdollars=_extract_cost(response),
            latency_ms=latency_ms,
        )

        span.set_attribute("gen_ai.response.model", result.model)
        span.set_attribute("gen_ai.usage.input_tokens", result.prompt_tokens)
        span.set_attribute("gen_ai.usage.output_tokens", result.completion_tokens)
        span.set_attribute("sentinel.cost_microdollars", result.cost_microdollars)
        span.set_attribute("sentinel.latency_ms", result.latency_ms)

        log.info(
            "llm.complete",
            model=result.model,
            cost_microdollars=result.cost_microdollars,
            latency_ms=result.latency_ms,
        )
        return result
