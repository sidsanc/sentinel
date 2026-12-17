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
    """The contrast case: this one really is quiet, and must still say so.

    `expected_floor=2` is passed explicitly because this fixture is two flags,
    not a chart. Before SEN-3 the fixture size did not matter and this test read
    as "two flags, both off, therefore quiet" -- which is the very inference SEN-3
    exists to stop. The floor is now part of the claim, so the test states it
    rather than relying on a default that would make it pass for the wrong reason.
    """
    off = [_flag("kafkaQueueProblems"), _flag("paymentFailure")]

    lines = "\n".join(flags_mod.render(off, expected_floor=2))

    assert "the demo is at its quiet baseline" in lines
    assert "ZERO flags" not in lines
    assert flags_mod.exit_code_for(off, expected_floor=2) == flags_mod.EXIT_OK


def test_the_two_flag_fixture_is_not_a_baseline_against_the_real_floor() -> None:
    """The other half of the test above, and the reason it had to change.

    Two flags off out of an eighteen-flag chart is a partial load. Without this,
    `expected_floor=2` above could be read as a workaround for a strict gate
    rather than as a statement that the fixture is not a chart.
    """
    off = [_flag("kafkaQueueProblems"), _flag("paymentFailure")]

    assert flags_mod.exit_code_for(off) == flags_mod.EXIT_UNREACHABLE
    assert "the demo is at its quiet baseline" not in "\n".join(flags_mod.render(off))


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


# --------------------------------------------------------------------------
# SEN-3: a SHORT flag list is not a quiet baseline either.
#
# Zero flags was already handled. The subtle case is three flags out of an
# eighteen-flag chart: every flag that loaded IS off, so the reassuring sentence
# is literally true of what was read, and says nothing about the fifteen that
# did not load -- one of which is `adFailure`.
# --------------------------------------------------------------------------


def _quiet_chart() -> list[dict[str, Any]]:
    """A full, all-off install: exactly what BUILD_LOG recorded on 2026-11-23."""
    return [_flag(f"flag{i:02d}") for i in range(flags_mod.EXPECTED_FLAG_FLOOR)]


def test_invariant_a_short_flag_list_does_not_exit_zero() -> None:
    """Restore `return EXIT_OK if flags else EXIT_UNREACHABLE` and this fails."""
    assert flags_mod.exit_code_for(_quiet_chart()[:3]) == flags_mod.EXIT_UNREACHABLE
    assert flags_mod.exit_code_for(_quiet_chart()) == flags_mod.EXIT_OK


def test_invariant_a_short_flag_list_is_not_called_the_quiet_baseline() -> None:
    """The report must not print the all-clear sentence over a partial answer.

    Asserting on the sentence rather than on a warning existing: the warning sits
    above the roster, and the sentence is the line a human skims for.
    """
    lines = flags_mod.render(_quiet_chart()[:3])

    assert not any("the demo is at its quiet baseline" in line for line in lines)
    assert any("15 flag(s) did NOT load" in line for line in lines)
    assert any("none OF THE 3 THAT LOADED" in line for line in lines)


def test_a_full_chart_still_gets_the_quiet_baseline_sentence() -> None:
    """The counterpart. Suppressing the sentence always would be the opposite lie."""
    lines = flags_mod.render(_quiet_chart())

    assert any("the demo is at its quiet baseline" in line for line in lines)
    assert not any("did NOT load" in line for line in lines)


def test_a_count_above_the_floor_is_not_a_failure() -> None:
    """It is a FLOOR. A chart bump that adds flags is not a broken install."""
    extra = [*_quiet_chart(), _flag("newFlagFromAChartBump")]

    assert flags_mod.exit_code_for(extra) == flags_mod.EXIT_OK
    assert not any("did NOT load" in line for line in flags_mod.render(extra))


def test_the_flag_floor_is_injectable_like_the_soaks_ceilings_are() -> None:
    """Pinned so a test can exercise the comparison without pinning the chart count."""
    three = _quiet_chart()[:3]

    assert flags_mod.exit_code_for(three, expected_floor=3) == flags_mod.EXIT_OK
    assert flags_mod.exit_code_for(three, expected_floor=4) == flags_mod.EXIT_UNREACHABLE
    assert not any("did NOT load" in line for line in flags_mod.render(three, expected_floor=3))


def test_a_live_flag_is_readable_state_not_a_read_failure() -> None:
    """A flag that is ON exits 0 here, deliberately.

    This exit code answers "could flag state be read?", not "is the baseline
    quiet?". During an injection a live flag is the CORRECT state and `make
    flags` must not start failing then. Judging it against the quiet baseline is
    `chaos/soak.py`'s job, where it is a gate; this is a diagnostic. Without this
    test the distinction is a comment, and the next reader tightens it.

    NOT named `test_invariant_*`: it asserts the ABSENCE of a condition, so there
    is nothing to neutralise and it can never be watched going red. CONSTRAINTS
    #5 reserves that prefix for tests that have been. Found by the explainer pass.
    """
    injected = [*_quiet_chart()[:-1], _flag("adFailure", variant="on", value=True)]

    assert flags_mod.exit_code_for(injected) == flags_mod.EXIT_OK
    assert any("live injected faults" in line for line in flags_mod.render(injected))


# --------------------------------------------------------------------------
# The --json envelope, which chaos/soak.py reads at tick 0.
# --------------------------------------------------------------------------


def _json_envelope(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], payload: str
) -> tuple[int, dict[str, Any]]:
    monkeypatch.setattr(flags_mod.shutil, "which", lambda _name: "/usr/bin/kubectl")
    monkeypatch.setattr(flags_mod, "_free_port", lambda: 18016)

    class _Forward:
        stderr = None

        def poll(self) -> None:
            return None

        def terminate(self) -> None:
            return None

        def wait(self, timeout: float = 0.0) -> int:
            return 0

    monkeypatch.setattr(flags_mod.subprocess, "Popen", lambda *_a, **_k: _Forward())
    monkeypatch.setattr(flags_mod.time, "sleep", lambda _s: None)
    _serve(monkeypatch, payload)

    code = flags_mod.main(["--json"])
    out = capsys.readouterr().out
    return code, json.loads(out)


def test_json_envelope_carries_the_floor_so_no_reader_keeps_its_own_copy(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The chart's flag count is defined once, here, and travels with the data.

    A reader holding its own 18 could drift from this one without either side
    being obviously wrong -- which is SEN-2's whole complaint, one file over.
    """
    code, envelope = _json_envelope(monkeypatch, capsys, json.dumps({"flags": _quiet_chart()}))

    assert code == flags_mod.EXIT_OK
    assert envelope == {"total": 18, "active": [], "expected_floor": 18}


def test_json_envelope_decides_active_here_rather_than_shipping_the_rule(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A flag with NO variant is active, and the envelope must already say so.

    `partition_flags` treats an unreadable variant as ACTIVE on purpose. A reader
    re-deriving that from the raw list would write `variant == "on"` and silently
    invert it, so the split is decided here and shipped as a verdict.
    """
    chart: list[dict[str, Any]] = [
        *_quiet_chart()[:-2],
        _flag("adFailure", variant="on", value=True),
        {"key": "cartFailure", "value": True, "reason": "STATIC"},  # no variant at all
    ]

    code, envelope = _json_envelope(monkeypatch, capsys, json.dumps({"flags": chart}))

    assert code == flags_mod.EXIT_OK
    assert envelope["active"] == ["adFailure", "cartFailure"]
    assert envelope["total"] == 18


def test_json_output_is_the_only_thing_on_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The human report is suppressed, not interleaved: stdout has to parse.

    `_json_envelope` would raise JSONDecodeError if the report leaked, but that
    failure would read as a bug in the test rather than in the contract.
    """
    monkeypatch.setattr(flags_mod.shutil, "which", lambda _name: "/usr/bin/kubectl")
    monkeypatch.setattr(flags_mod, "_free_port", lambda: 18016)

    class _Forward:
        stderr = None

        def poll(self) -> None:
            return None

        def terminate(self) -> None:
            return None

        def wait(self, timeout: float = 0.0) -> int:
            return 0

    monkeypatch.setattr(flags_mod.subprocess, "Popen", lambda *_a, **_k: _Forward())
    monkeypatch.setattr(flags_mod.time, "sleep", lambda _s: None)
    _serve(monkeypatch, json.dumps({"flags": _quiet_chart()}))

    flags_mod.main(["--json"])

    assert capsys.readouterr().out.count("\n") == 1


def test_invariant_duplicate_entries_cannot_clear_the_floor() -> None:
    """Eighteen copies of one flag is one flag, not a chart. SEN-3 explainer pass.

    Before `distinct_keys` the floor counted ENTRIES, so this payload exited 0 and
    printed "Every flag is off; the demo is at its quiet baseline" -- confirmed by
    running it. The count was right and the roster was one flag wide.
    """
    duplicated = [_flag("adFailure") for _ in range(flags_mod.EXPECTED_FLAG_FLOOR)]

    assert flags_mod.distinct_keys(duplicated) == 1
    assert flags_mod.exit_code_for(duplicated) == flags_mod.EXIT_UNREACHABLE
    assert not any(
        "the demo is at its quiet baseline" in line for line in flags_mod.render(duplicated)
    )


def test_invariant_keyless_entries_cannot_clear_the_floor() -> None:
    """Eighteen anonymous entries is not eighteen flags either.

    They collapse onto NO_KEY_PLACEHOLDER and count as one between them, which is
    the useful direction: a payload of entries flagd would not name cannot reach
    the floor. Also exited 0 with the quiet sentence before `distinct_keys`.
    """
    anonymous: list[dict[str, Any]] = [
        {"variant": "off", "value": False} for _ in range(flags_mod.EXPECTED_FLAG_FLOOR)
    ]

    assert flags_mod.distinct_keys(anonymous) == 1
    assert flags_mod.exit_code_for(anonymous) == flags_mod.EXIT_UNREACHABLE
    assert not any(
        "the demo is at its quiet baseline" in line for line in flags_mod.render(anonymous)
    )


def test_the_floor_counts_distinct_flags_not_entries() -> None:
    """The contrast case: eighteen DIFFERENT flags, all off, really is a baseline."""
    chart = _quiet_chart()

    assert flags_mod.distinct_keys(chart) == flags_mod.EXPECTED_FLAG_FLOOR
    assert flags_mod.exit_code_for(chart) == flags_mod.EXIT_OK
    assert any("the demo is at its quiet baseline" in line for line in flags_mod.render(chart))
