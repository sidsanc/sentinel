"""Unit tests for the flag reader (`chaos/flags.py`). GLA-18.

`chaos/probe_check.py` had 33 tests; this file and `chaos/soak.py` had zero,
which is the same shape as the defect that let the missing probe route merge
twice: a requirement living in prose and in no test.

The invariant under test, named so a break-verification has something to point
at (CONSTRAINTS #5): **an unreadable flag state must never be reported as the
quiet baseline.** Flag state IS the ground truth for whether a fault is
injected, so "flagd told us nothing" and "nothing is set" are different facts,
and only the second one is scoreable. `payload.get("flags", [])` collapsed
them, and the report then printed "the demo is at its quiet baseline" over an
empty read.

Everything here runs with no cluster, no network and no fixtures.
"""

from __future__ import annotations

import importlib.util
import json
import pathlib
import sys
from typing import Any

import pytest

# chaos/ is deliberately not a package: it is operational tooling, not library
# code, and it must not acquire an import relationship with src/sentinel.
_FLAGS_PATH = pathlib.Path(__file__).resolve().parents[1] / "chaos" / "flags.py"
_spec = importlib.util.spec_from_file_location("chaos_flags", _FLAGS_PATH)
assert _spec is not None and _spec.loader is not None
flags_mod = importlib.util.module_from_spec(_spec)
sys.modules["chaos_flags"] = flags_mod
_spec.loader.exec_module(flags_mod)

MalformedOfrepResponseError = flags_mod.MalformedOfrepResponseError


def _flag(key: str, variant: str = "off", value: Any = False) -> dict[str, Any]:
    return {"key": key, "variant": variant, "value": value, "reason": "STATIC"}


class _FakeResponse:
    """Enough of an http.client.HTTPResponse for `json.load`."""

    def __init__(self, text: str) -> None:
        self._text = text

    def read(self, *_: object) -> bytes:
        return self._text.encode()

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *_: object) -> None:
        return None


def _serve(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.setattr(flags_mod.urllib.request, "urlopen", lambda *_a, **_k: _FakeResponse(text))


# --------------------------------------------------------------------------
# THE invariant. Restore `payload.get("flags", [])` and the first two fail.
# --------------------------------------------------------------------------


def test_invariant_zero_flags_is_not_the_quiet_baseline() -> None:
    """An empty flag list must not print the reassuring message."""
    lines = "\n".join(flags_mod.render([]))

    assert "is at its quiet baseline" not in lines, (
        "an empty read was reported as the quiet baseline; a run scored against "
        "this would be measuring something nobody can name afterwards"
    )
    assert "NOT the quiet baseline" in lines
    assert "ZERO flags" in lines


def test_invariant_zero_flags_does_not_exit_zero() -> None:
    """Exit 0 means "read the ground truth, nothing injected". Zero flags is neither."""
    assert flags_mod.exit_code_for([]) == flags_mod.EXIT_UNREACHABLE
    assert flags_mod.exit_code_for([]) != flags_mod.EXIT_OK


def test_all_flags_off_is_the_quiet_baseline_and_exits_zero() -> None:
    """The contrast case: this one really is quiet, and must still say so."""
    off = [_flag("kafkaQueueProblems"), _flag("paymentFailure")]

    lines = "\n".join(flags_mod.render(off))

    assert "the demo is at its quiet baseline" in lines
    assert "ZERO flags" not in lines
    assert flags_mod.exit_code_for(off) == flags_mod.EXIT_OK


# --------------------------------------------------------------------------
# read_flags distinguishes "no flags" from "unreadable"
# --------------------------------------------------------------------------


def test_read_flags_parses_a_well_formed_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, json.dumps({"flags": [_flag("a"), _flag("b")]}))

    result = flags_mod.read_flags(9999)

    assert [f["key"] for f in result] == ["a", "b"]


def test_read_flags_accepts_a_genuinely_empty_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """`{"flags": []}` is a real answer -- flagd knows nothing. Not an exception."""
    _serve(monkeypatch, json.dumps({"flags": []}))

    assert flags_mod.read_flags(9999) == []


def test_read_flags_raises_when_the_flags_key_is_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    """The headline bug: this used to return [] and read as "all off"."""
    _serve(monkeypatch, json.dumps({"metadata": {"shape": "changed"}}))

    with pytest.raises(MalformedOfrepResponseError, match="no 'flags' key"):
        flags_mod.read_flags(9999)


@pytest.mark.parametrize("payload", ["[]", '"a string"', "42", "null"])
def test_read_flags_raises_on_a_non_object_payload(
    monkeypatch: pytest.MonkeyPatch, payload: str
) -> None:
    _serve(monkeypatch, payload)

    with pytest.raises(MalformedOfrepResponseError, match="expected a JSON object"):
        flags_mod.read_flags(9999)


def test_read_flags_raises_when_flags_is_not_a_list(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, json.dumps({"flags": {"kafkaQueueProblems": "off"}}))

    with pytest.raises(MalformedOfrepResponseError, match="expected a list"):
        flags_mod.read_flags(9999)


# --------------------------------------------------------------------------
# An unreadable variant is ACTIVE, never assumed quiet
# --------------------------------------------------------------------------


def test_partition_puts_non_off_variants_in_active() -> None:
    active, quiet = flags_mod.partition_flags(
        [_flag("live", variant="on"), _flag("sleeping", variant="off")]
    )

    assert [f["key"] for f in active] == ["live"]
    assert [f["key"] for f in quiet] == ["sleeping"]


def test_invariant_a_flag_with_no_variant_counts_as_active() -> None:
    """Unreadable is not quiet.

    Treating a missing variant as off would under-report injected faults, and
    an under-reported fault on the no-op arm is invisible: nobody is
    intervening there, so nothing contradicts the wrong reading.
    """
    active, quiet = flags_mod.partition_flags([{"key": "mystery"}])

    assert [f["key"] for f in active] == ["mystery"]
    assert quiet == []


def test_partition_sorts_both_halves_by_key() -> None:
    """Dicts are not orderable; `sorted()` without a key raises TypeError."""
    active, quiet = flags_mod.partition_flags(
        [
            _flag("zulu", variant="on"),
            _flag("alpha", variant="on"),
            _flag("yankee"),
            _flag("bravo"),
        ]
    )

    assert [f["key"] for f in active] == ["alpha", "zulu"]
    assert [f["key"] for f in quiet] == ["bravo", "yankee"]


# --------------------------------------------------------------------------
# A malformed entry must not take the whole report down
# --------------------------------------------------------------------------


def test_flag_key_survives_a_missing_key() -> None:
    """`format(None, '36')` raises TypeError, which crashed the report.

    mypy --strict cannot see it: the payload is dict[str, Any] because it came
    off the wire.
    """
    assert flags_mod.flag_key({"variant": "on"}) == flags_mod.NO_KEY_PLACEHOLDER
    assert flags_mod.flag_key({"key": "real"}) == "real"
    assert flags_mod.flag_key({"key": 7}) == "7"


def test_render_does_not_raise_on_a_keyless_flag() -> None:
    lines = "\n".join(flags_mod.render([{"variant": "on"}, _flag("ok")]))

    assert flags_mod.NO_KEY_PLACEHOLDER in lines
    assert "live injected faults (1)" in lines


def test_render_lists_active_flags_before_the_off_roster() -> None:
    lines = flags_mod.render([_flag("quiet"), _flag("loud", variant="on", value=True)])
    body = "\n".join(lines)

    assert body.index("NOT OFF") < body.index("off (1)")
    assert "loud" in body


# --------------------------------------------------------------------------
# Argument handling, now argparse like probe_check.py and soak.py
# --------------------------------------------------------------------------


def test_help_is_not_a_usage_error() -> None:
    """`--help` used to hit the catch-all reject and exit 3."""
    with pytest.raises(SystemExit) as caught:
        flags_mod.main(["--help"])

    assert caught.value.code == 0


def test_invariant_a_bad_argument_is_usage_not_unreachable() -> None:
    """argparse exits 2 by default, and 2 here means "flag state unreadable".

    Left alone, a typo would be reported as a broken cluster. `probe_check.py`
    pins the same distinction with the comment "Reporting it as 2 would blame
    the cluster for a typo." Asserting only `!= 0` is what let the collision
    through, so this asserts the exact code.
    """
    with pytest.raises(SystemExit) as caught:
        flags_mod.main(["--inject-everything"])

    assert caught.value.code == flags_mod.EXIT_USAGE, (
        "a typo was reported with the exit code that means the cluster is unreadable"
    )
    assert caught.value.code != flags_mod.EXIT_UNREACHABLE


def test_read_flags_raises_when_an_entry_is_not_an_object(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`{"flags": ["a"]}` passes every container check, then dies in flag_key.

    AttributeError: 'str' object has no attribute 'get' -- the same class of bug
    as the one read_flags exists to stop, one level down.
    """
    _serve(monkeypatch, json.dumps({"flags": [_flag("real"), "not-a-flag", 42]}))

    with pytest.raises(MalformedOfrepResponseError, match="non-object entr"):
        flags_mod.read_flags(9999)


def test_read_flags_accepts_a_list_of_objects(monkeypatch: pytest.MonkeyPatch) -> None:
    """The contrast case, so the element check cannot be over-tightened."""
    _serve(monkeypatch, json.dumps({"flags": [_flag("a"), {}]}))

    assert len(flags_mod.read_flags(9999)) == 2


def test_missing_kubectl_is_a_usage_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Operator error is exit 3; blaming the cluster for it would be exit 2."""
    monkeypatch.setattr(flags_mod.shutil, "which", lambda _name: None)

    assert flags_mod.main([]) == flags_mod.EXIT_USAGE


def test_exit_codes_are_stable() -> None:
    assert flags_mod.EXIT_OK == 0
    assert flags_mod.EXIT_UNREACHABLE == 2
    assert flags_mod.EXIT_USAGE == 3
