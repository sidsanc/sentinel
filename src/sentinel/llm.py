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


# Providers whose models run on this machine. Free is a fact for these, not a gap in the
# data, so it is recorded as 0 with source "local" instead of being looked up.
_LOCAL_PROVIDERS = frozenset({"ollama", "ollama_chat"})


def _provider_of(model: str) -> str:
    """`groq/openai/gpt-oss-120b` -> "groq". A bare name has no provider: ""."""
    return model.partition("/")[0] if "/" in model else ""


def _answering_provider(response: Any, requested: str) -> str:
    """Which provider actually produced this response.

    Recorded from real calls (tests/recorded.py), because the signals disagree by path:

      * Groq, the primary: `custom_llm_provider` is None, `model` has its prefix stripped,
        and `litellm_model_name` is the model that was requested -- which did answer.
      * Ollama, the fallback: `custom_llm_provider` is "ollama", `model` keeps its prefix,
        and `litellm_model_name` is STILL the requested primary -- which did not.

    So `custom_llm_provider` wins when present, and the requested name is only trusted
    when it is absent.
    """
    hidden = getattr(response, "_hidden_params", None) or {}
    named = hidden.get("custom_llm_provider") if isinstance(hidden, dict) else None
    if named:
        return str(named)
    requested_name = hidden.get("litellm_model_name") if isinstance(hidden, dict) else None
    return _provider_of(str(requested_name or requested))


def _without_provider(model: str) -> str:
    """`groq/openai/gpt-oss-120b` -> "openai/gpt-oss-120b"; a bare name is unchanged."""
    return model.partition("/")[2] if "/" in model else model


def _fallback_used(answered: str, provider: str, primary: str, fallback: str) -> bool:
    """Did the fallback answer, rather than the primary?

    Not decidable by comparing the requested and answered model names, which is what
    "check the model field" amounted to: the Groq primary answers "openai/gpt-oss-120b" to a
    request for "groq/openai/gpt-oss-120b", so a healthy primary differs from its own request
    by a prefix every time. Two signals instead, from the shapes in tests/recorded.py:

      * the answering provider is not the primary's provider (Groq -> Ollama), or
      * the answered name is the fallback's and not the primary's (same-provider fallback).
    """
    primary_names = {primary, _without_provider(primary)}
    fallback_names = {fallback, _without_provider(fallback)}
    if provider and provider != _provider_of(primary):
        return True
    return answered in fallback_names and answered not in primary_names


def _extract_cost(response: Any, provider: str) -> tuple[int | None, str]:
    """What the call cost, and where that number came from: (microdollars, source).

    `None` means we could not tell. It is deliberately not 0: this used to return 0 on any
    failure, which made "unknown" and "free" the same number, so a model with no price entry
    looked free and every budget summed from the column undercounted.
    """
    if provider in _LOCAL_PROVIDERS:
        return 0, "local"
    hidden = getattr(response, "_hidden_params", None) or {}
    if isinstance(hidden, dict) and hidden.get("response_cost") is not None:
        return _to_microdollars(float(hidden["response_cost"])), "litellm"
    try:
        cost = litellm.completion_cost(completion_response=response)
    except Exception:  # noqa: BLE001 - cost is best-effort; a miss must not fail the run
        return None, "unknown"
    if cost is None:
        return None, "unknown"
    return _to_microdollars(float(cost)), "litellm"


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

        choice = response.choices[0]
        text = (choice.message.content or "").strip()
        finish_reason = getattr(choice, "finish_reason", None)

        # An empty answer is not a hypothesis. Reasoning models spend completion tokens
        # thinking before they answer (36 of 46 in a recorded call), so a small max_tokens
        # can leave nothing to say; storing that as a success would put a blank in the
        # ledger that looks like a result.
        if not text:
            span.set_attribute("sentinel.finish_reason", str(finish_reason))
            if finish_reason == "length":
                # Retrying with the same budget gives the same empty answer.
                log.error("llm.empty.length", max_tokens=settings.max_tokens)
                raise TerminalError(
                    "The model used its whole max_tokens budget before answering "
                    f"(finish_reason=length, max_tokens={settings.max_tokens}). "
                    "Raise SENTINEL_MAX_TOKENS; retrying with the same budget cannot help."
                )
            log.warning("llm.empty", finish_reason=finish_reason)
            raise RetriableError(
                f"Model returned an empty completion (finish_reason={finish_reason})"
            )

        usage = getattr(response, "usage", None)
        provider = _answering_provider(response, settings.primary_model)
        cost_microdollars, cost_source = _extract_cost(response, provider)
        answered = str(getattr(response, "model", settings.primary_model))
        fallback_used = _fallback_used(
            answered, provider, settings.primary_model, settings.fallback_model
        )
        result = LlmResult(
            # The model that actually answered, which is not always the one requested --
            # that is the whole point of the fallback.
            model=getattr(response, "model", settings.primary_model),
            text=text,
            prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
            cost_microdollars=cost_microdollars,
            cost_source=cost_source,
            latency_ms=latency_ms,
            finish_reason=finish_reason,
            fallback_used=fallback_used,
        )

        span.set_attribute("gen_ai.response.model", result.model)
        span.set_attribute("gen_ai.usage.input_tokens", result.prompt_tokens)
        span.set_attribute("gen_ai.usage.output_tokens", result.completion_tokens)
        # Unknown is not 0, so an unknown cost sets no value rather than a false one.
        if result.cost_microdollars is not None:
            span.set_attribute("sentinel.cost_microdollars", result.cost_microdollars)
        span.set_attribute("sentinel.cost_source", result.cost_source)
        # Explicit, because comparing request and response model names cannot tell a healthy
        # primary from a dead one. See _fallback_used.
        span.set_attribute("sentinel.fallback_used", result.fallback_used)
        span.set_attribute("sentinel.latency_ms", result.latency_ms)
        if result.finish_reason:
            span.set_attribute("sentinel.finish_reason", result.finish_reason)

        if result.fallback_used:
            # A 200 that hides a dead primary is the failure D-005 was. Say it out loud.
            log.warning(
                "llm.fallback",
                requested=settings.primary_model,
                answered=result.model,
            )
        if result.finish_reason == "length":
            log.warning("llm.truncated", max_tokens=settings.max_tokens)
        if result.cost_source == "unknown":
            log.warning("llm.cost.unknown", model=result.model)

        log.info(
            "llm.complete",
            model=result.model,
            cost_microdollars=result.cost_microdollars,
            cost_source=result.cost_source,
            fallback_used=result.fallback_used,
            latency_ms=result.latency_ms,
        )
        return result
