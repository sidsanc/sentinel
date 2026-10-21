"""Confirm the configured model actually exists before anything depends on it.

This exists because of a real incident (see DECISIONS.md D-005/D-006). A model name was
set from memory, "verified" by reading the provider's documentation page, committed, and
was wrong. The provider's docs listed a model its API had already retired.

Two properties made it expensive:

  1. The failure was silent. The fallback absorbed it, so every request still returned
     200 OK with a plausible answer. Only the `model` field in the response revealed it.
  2. Nothing checked. There was no step between "write the model name" and "hope".

This module is that step. It asks the provider's own /models endpoint what exists, which
is authoritative in a way that prose about the API is not.

Run it as `make preflight` locally, and `make preflight-strict` in CI.

`--strict` exists because of what SKIP means. A check that cannot run (no API key, Ollama
not up) is reported as SKIP and exits 0, which is right for a developer without a key. In CI
it is the dangerous case: a clean checkout with no credentials would run the gate, print two
SKIPs and go green having verified nothing -- the exact scenario this module was written for.
In strict mode a check that could not run is a failure.
"""

import asyncio
import os
import sys

import httpx

from sentinel.config import get_settings

# Where each provider publishes the list of models it will actually serve.
# `None` means we have no programmatic way to ask, so the check is skipped rather than
# guessed at -- a skipped check that says so is honest; a fabricated pass is not.
_MODEL_LIST_ENDPOINTS: dict[str, tuple[str, str | None]] = {
    "groq": ("https://api.groq.com/openai/v1/models", "GROQ_API_KEY"),
    "openai": ("https://api.openai.com/v1/models", "OPENAI_API_KEY"),
    "together_ai": ("https://api.together.xyz/v1/models", "TOGETHERAI_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1/models", "OPENROUTER_API_KEY"),
}


def _split(model: str) -> tuple[str, str]:
    """`groq/openai/gpt-oss-120b` -> ("groq", "openai/gpt-oss-120b")."""
    provider, _, rest = model.partition("/")
    return provider, rest


async def _ollama_has(model: str) -> bool | None:
    """Ask the local Ollama daemon. None means it is not reachable."""
    base = os.environ.get("OLLAMA_API_BASE", "http://localhost:11434")
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            r = await client.get(f"{base.rstrip('/')}/api/tags")
            r.raise_for_status()
    except Exception:  # noqa: BLE001 - unreachable is a distinct outcome, not an error
        return None
    # Ollama reports "llama3.2:latest" for what you pulled as "llama3.2".
    names = {m.get("name", "") for m in r.json().get("models", [])}
    return any(n == model or n.startswith(f"{model}:") for n in names)


async def _hosted_has(provider: str, model: str) -> bool | None:
    """Ask a hosted provider. None means we cannot check (no endpoint or no key)."""
    entry = _MODEL_LIST_ENDPOINTS.get(provider)
    if entry is None:
        return None
    url, key_var = entry
    key = os.environ.get(key_var) if key_var else None
    if key_var and not key:
        return None
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(url, headers={"Authorization": f"Bearer {key}"} if key else {})
            r.raise_for_status()
    except Exception:  # noqa: BLE001 - boundary: report as uncheckable, do not crash
        return None
    return any(m.get("id") == model for m in r.json().get("data", []))


async def check(model: str) -> tuple[bool | None, str]:
    """Returns (exists, human-readable detail). `None` means the check was skipped."""
    provider, name = _split(model)
    if provider == "ollama":
        found = await _ollama_has(name)
        if found is None:
            return None, "Ollama is not reachable — cannot verify (is it running?)"
        return found, "present locally" if found else f"not pulled — run: ollama pull {name}"

    found = await _hosted_has(provider, name)
    if found is None:
        return None, f"no way to check '{provider}' (unknown provider, or its API key is unset)"
    return found, "listed by the provider" if found else "NOT listed by the provider"


async def _main(*, strict: bool = False) -> int:
    settings = get_settings()
    worst = 0
    skipped = 0
    failed_present = False
    for label, model in (
        ("primary ", settings.primary_model),
        ("fallback", settings.fallback_model),
    ):
        exists, detail = await check(model)
        if exists is True:
            print(f"  OK    {label}  {model}  ({detail})")
        elif exists is None:
            print(f"  SKIP  {label}  {model}  ({detail})")
            skipped += 1
            if strict:
                worst = 1
        else:
            print(f"  FAIL  {label}  {model}  ({detail})")
            worst = 1
            failed_present = True

    if failed_present:
        print("\nA configured model does not exist. Fix it before running anything else —")
        print("a dead primary is invisible at runtime: the fallback answers and you still")
        print("get 200 OK. See DECISIONS.md D-005.")
    if strict and skipped:
        print(
            f"\nstrict: {skipped} check(s) could not run, which counts as a failure. A green "
            "result must mean the models were actually asked about, not merely not "
            "contradicted. Set the API key / start Ollama, or run without --strict."
        )
    return worst


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main(strict="--strict" in sys.argv[1:])))
