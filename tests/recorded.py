"""LiteLLM response shapes, recorded from real calls rather than imagined.

The model is always faked in tests -- but a fake invented from memory is how the dead-model
incident (D-005) went unnoticed: the code path that mattered had only ever run against
something the author believed a response looked like. These were captured on 2026-10-21
from live calls, then reduced to the fields `sentinel.llm` reads.

Two facts about them that are easy to get wrong, and that the tests rely on:

  * The Groq primary reports `custom_llm_provider = None` and strips the provider prefix
    from `model` ("openai/gpt-oss-120b", not "groq/openai/gpt-oss-120b").
  * The Ollama fallback keeps its prefix ("ollama/llama3.2"), sets
    `custom_llm_provider = "ollama"`, and still reports the *requested* primary in
    `litellm_model_name` -- the model that did not answer.

If LiteLLM changes these, regenerate by making a real call and printing
`response.model`, `response._hidden_params` and `response.choices[0].finish_reason`.
"""

from types import SimpleNamespace
from typing import Any


def response(
    *,
    model: str,
    content: str | None,
    finish_reason: str = "stop",
    prompt_tokens: int = 77,
    completion_tokens: int = 46,
    hidden: dict[str, Any] | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        model=model,
        choices=[
            SimpleNamespace(finish_reason=finish_reason, message=SimpleNamespace(content=content))
        ],
        usage=SimpleNamespace(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens),
        _hidden_params=hidden if hidden is not None else {},
    )


def groq_primary(*, content: str | None = "ok", finish_reason: str = "stop") -> SimpleNamespace:
    """The primary answered. Cost is a real, small, non-zero float."""
    return response(
        model="openai/gpt-oss-120b",
        content=content,
        finish_reason=finish_reason,
        hidden={
            "custom_llm_provider": None,
            "response_cost": 3.915e-05,
            "litellm_model_name": "groq/openai/gpt-oss-120b",
            "api_base": "https://api.groq.com/openai/v1",
        },
    )


def ollama_fallback(*, content: str | None = "ok", finish_reason: str = "stop") -> SimpleNamespace:
    """The primary was dead and the local fallback answered. Free, and says so."""
    return response(
        model="ollama/llama3.2",
        content=content,
        finish_reason=finish_reason,
        hidden={
            "custom_llm_provider": "ollama",
            "response_cost": 0.0,
            # Note: still the model that did NOT answer.
            "litellm_model_name": "groq/does-not-exist-xyz",
            "api_base": "https://api.groq.com/openai/v1",
        },
    )


def no_cost_information(*, content: str | None = "ok") -> SimpleNamespace:
    """A hosted model LiteLLM has no price for: neither source can say what it cost."""
    return response(
        model="some-new-model",
        content=content,
        hidden={"custom_llm_provider": None, "litellm_model_name": "groq/some-new-model"},
    )


# --- NOT RECORDED -------------------------------------------------------------------------
# Everything above came from real calls. This one is constructed, because reproducing it
# needs an OpenAI key. It exists to cover one case: a cross-provider fallback whose answering
# model is a dated variant of the configured name ("gpt-4o-mini" -> "gpt-4o-mini-2024-07-18"),
# so the name cannot match and only the provider can say it was the fallback. The dated-name
# behaviour is OpenAI's documented one; the hidden-params shape is assumed to follow Ollama's.
# Replace with a real capture the first time an OpenAI key is available.


def synthetic_openai_dated_fallback(*, content: str | None = "ok") -> SimpleNamespace:
    return response(
        model="gpt-4o-mini-2024-07-18",
        content=content,
        hidden={
            "custom_llm_provider": "openai",
            "response_cost": 1.2e-05,
            "litellm_model_name": "groq/openai/gpt-oss-120b",
        },
    )
