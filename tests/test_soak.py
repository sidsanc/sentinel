"""Unit tests for the quiet-baseline gate (`chaos/soak.py`). GLA-18.

288 lines of parsing plus the gate predicate, and zero tests. The gate decides
whether the rig is quiet enough to set SLO thresholds against, so every defect
in it propagates into the primary score as an unexplained constant.

Two invariants are under test, named so a break-verification has something to
point at (CONSTRAINTS #5):

1. **A reading that cannot be trusted must not be reported as a number.**
   `splitlines()[0]` silently attributed a reading to whichever pod kubectl
   listed first. Per D-030 every fault injection restarts flagd, so every
   injection has two flagd pods, and BUILD_LOG 2026-11-24 records this identical
   bug one file over (`.items[0]` during a rollout).
2. **Silence about opensearch is never "nothing to report".** The trend report
   returned without printing when fewer than four readings parsed, so a soak in
   which the selector matched nothing looked exactly like a perfectly flat one
   -- for the component that OOMKilled five times.

Everything here runs with no cluster, no network and no fixtures.
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys
from typing import Any

import pytest

# chaos/ is deliberately not a package: it is operational tooling, not library
# code, and it must not acquire an import relationship with src/sentinel.
_SOAK_PATH = pathlib.Path(__file__).resolve().parents[1] / "chaos" / "soak.py"
_spec = importlib.util.spec_from_file_location("chaos_soak", _SOAK_PATH)
assert _spec is not None and _spec.loader is not None
soak = importlib.util.module_from_spec(_spec)
sys.modules["chaos_soak"] = soak
_spec.loader.exec_module(soak)


def _tick(index: int = 1, **overrides: Any) -> Any:
    """A Tick that would pass the gate, with named fields overridden."""
    fields: dict[str, Any] = {
        "tick": index,
        "utc": "00:00:00",
        "verdict": "SUCCESSFUL",
        "probe_exit": 0,
        "api_status": "200",
        "node_cpu": "250m",
        "flagd_cpu": "3m",
        "flagd_mem": "20Mi",
        "opensearch_mem": "900Mi",
        "opensearch_restarts": "0",
        "namespace_restarts": 0,
        "binding": soak.LOOPBACK_BIND,
    }
    fields.update(overrides)
    return soak.Tick(**fields)


def _cluster(monkeypatch: pytest.MonkeyPatch, *, namespaced: str = "", node: str = "") -> Any:
    """A Cluster whose kubectl calls return canned stdout and never run."""
    cluster = soak.Cluster("kubectl", "docker")
    monkeypatch.setattr(cluster, "_kn", lambda *_a: (0, namespaced))
    monkeypatch.setattr(cluster, "_k", lambda *_a: (0, node))
    return cluster


# --------------------------------------------------------------------------
# Invariant 1: an untrustworthy reading is a marker, not a number
# --------------------------------------------------------------------------


def test_invariant_two_matching_pods_is_ambiguous_not_the_first_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mid-rollout flagd has two pods. Reading one of them is worse than nothing."""
    rollout = "flagd-6d9b7c4f8a-aaaaa   3m   21Mi\nflagd-7f8c5d2b1e-bbbbb   7m   44Mi"
    cluster = _cluster(monkeypatch, namespaced=rollout)

    cpu, mem = cluster.top_pod("opentelemetry.io/name=flagd")

    assert (cpu, mem) == (soak.AMBIGUOUS, soak.AMBIGUOUS), (
        "a reading was attributed to one of two pods; it looks like data and is not"
    )
    assert cpu != "3m" and cpu != "7m"


def test_one_matching_pod_reads_normally(monkeypatch: pytest.MonkeyPatch) -> None:
    cluster = _cluster(monkeypatch, namespaced="flagd-6d9b7c4f8a-aaaaa   3m   21Mi")

    assert cluster.top_pod("opentelemetry.io/name=flagd") == ("3m", "21Mi")


def test_no_matching_pod_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    cluster = _cluster(monkeypatch, namespaced="")

    assert cluster.top_pod("opentelemetry.io/name=flagd") == (soak.MISSING, soak.MISSING)


def test_a_short_row_is_missing_not_an_index_error(monkeypatch: pytest.MonkeyPatch) -> None:
    cluster = _cluster(monkeypatch, namespaced="flagd-6d9b7c4f8a-aaaaa")

    assert cluster.top_pod("x") == (soak.MISSING, soak.MISSING)


def test_invariant_two_nodes_is_ambiguous(monkeypatch: pytest.MonkeyPatch) -> None:
    """Same defect as top_pod had: `k3d --agents 1` would have broken this."""
    cluster = _cluster(
        monkeypatch, node="server-0  250m  3%  1200Mi  30%\nagent-0  90m  1%  800Mi  20%"
    )

    assert cluster.node_cpu() == soak.AMBIGUOUS


def test_one_node_reads_normally(monkeypatch: pytest.MonkeyPatch) -> None:
    cluster = _cluster(monkeypatch, node="k3d-sentinel-server-0  250m  3%  1200Mi  30%")

    assert cluster.node_cpu() == "250m"


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        ("one   1m   2Mi", ["one", "1m", "2Mi"]),
        ("  one   1m   2Mi  \n\n", ["one", "1m", "2Mi"]),
        ("", None),
        ("\n  \n", None),
        ("a 1m 2Mi\nb 3m 4Mi", None),
    ],
)
def test_single_row_returns_none_unless_exactly_one_row(
    output: str, expected: list[str] | None
) -> None:
    assert soak._single_row(output) == expected


# --------------------------------------------------------------------------
# Invariant 2: unreadable opensearch readings are announced, never dropped
# --------------------------------------------------------------------------


def test_invariant_an_entirely_unreadable_soak_says_so_loudly(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Every reading "?" -- e.g. the selector stopped matching after a chart bump."""
    ticks = [_tick(i, opensearch_mem=soak.MISSING) for i in range(1, 11)]

    soak._report_opensearch_trend(ticks)
    out = capsys.readouterr().out

    assert "NO usable opensearch memory reading" in out, (
        "an entire soak with no opensearch reading printed nothing, which reads "
        "identically to a flat, healthy trend"
    )
    assert "0/10 readings parsed" in out
    assert "OOMKilled" in out


def test_ambiguous_readings_are_counted_as_unreadable(
    capsys: pytest.CaptureFixture[str],
) -> None:
    ticks = [_tick(1, opensearch_mem=soak.AMBIGUOUS), *[_tick(i) for i in range(2, 6)]]

    soak._report_opensearch_trend(ticks)
    out = capsys.readouterr().out

    assert "4/5 readings parsed" in out
    assert "1 reading(s) unreadable" in out
    assert soak.AMBIGUOUS in out


def test_too_few_readings_claims_no_trend(capsys: pytest.CaptureFixture[str]) -> None:
    ticks = [_tick(1), _tick(2, opensearch_mem="?"), _tick(3, opensearch_mem="?")]

    soak._report_opensearch_trend(ticks)
    out = capsys.readouterr().out

    assert "no trend is claimed" in out
    assert "Mi/tick" not in out


def test_a_climbing_series_is_reported_as_postponed_not_fixed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The overclaim this file exists to prevent."""
    rising = ["900Mi", "980Mi", "1060Mi", "1150Mi", "1240Mi"]
    ticks = [_tick(i, opensearch_mem=mem) for i, mem in enumerate(rising, start=1)]

    soak._report_opensearch_trend(ticks)
    out = capsys.readouterr().out

    assert "NOT FIXED, POSTPONED" in out
    assert f"above the OLD {soak.OLD_OPENSEARCH_LIMIT_MI}Mi limit" in out


def test_a_flat_series_is_reported_as_flat(capsys: pytest.CaptureFixture[str]) -> None:
    ticks = [_tick(i, opensearch_mem="900Mi") for i in range(1, 8)]

    soak._report_opensearch_trend(ticks)
    out = capsys.readouterr().out

    assert "trend flat" in out
    assert "NOT FIXED" not in out


# --------------------------------------------------------------------------
# _mi parses a Kubernetes quantity, not just the one format kubectl prints today
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("900Mi", 900),
        ("1Gi", 1024),
        ("1.5Gi", 1536),
        ("2048Ki", 2),
        ("1Ti", 1024 * 1024),
        ("1048576", 1),  # a bare quantity is bytes
        ("0", 0),
        ("  900Mi  ", 900),
        ("900.0Mi", 900),
    ],
)
def test_mi_parses_every_quantity_form(value: str, expected: int) -> None:
    assert soak._mi(value) == expected


@pytest.mark.parametrize("value", ["?", "?multi", "", "   ", "Mi", "900Xi", "-5Mi", "nine"])
def test_mi_returns_none_for_what_it_cannot_read(value: str) -> None:
    assert soak._mi(value) is None


def test_mi_used_to_drop_gibibytes_silently() -> None:
    """The regression guard: `^\\d+Mi$` matched none of these.

    Silent exclusion, not an error -- the reading simply left the trend.
    """
    assert soak._mi("1Gi") is not None
    assert soak._mi("2048Ki") is not None


# --------------------------------------------------------------------------
# The gate predicate
# --------------------------------------------------------------------------


def test_gate_passes_a_fully_quiet_soak() -> None:
    assert soak.summarise([_tick(i) for i in range(1, 6)]) is True


def test_gate_fails_on_a_single_inconclusive() -> None:
    """One flaky instrument reading in a quiet baseline fails the gate.

    A flaky instrument biases both arms toward "not recovered" (D-028), and
    INCONCLUSIVE is never recovery (PLAN 11.4).
    """
    ticks = [_tick(1), _tick(2, verdict="INCONCLUSIVE"), _tick(3)]

    assert soak.summarise(ticks) is False


def test_gate_fails_on_a_single_failed() -> None:
    assert soak.summarise([_tick(1), _tick(2, verdict="FAILED")]) is False


def test_gate_fails_when_a_verdict_could_not_be_parsed() -> None:
    """PARSE_FAIL is not SUCCESSFUL, so it must not pass."""
    assert soak.summarise([_tick(1, verdict="PARSE_FAIL")]) is False


def test_invariant_gate_fails_if_the_lb_ever_left_loopback() -> None:
    """It silently bound 0.0.0.0 once; that is the whole reason this is gated."""
    ticks = [_tick(1), _tick(2, binding="0.0.0.0:18080"), _tick(3)]

    assert soak.summarise(ticks) is False


def test_gate_fails_when_the_binding_could_not_be_read() -> None:
    """ "?" is not loopback. An unreadable binding must not certify loopback."""
    assert soak.summarise([_tick(1, binding=soak.MISSING)]) is False


# --------------------------------------------------------------------------
# The known gap, pinned so GLA-15 shows up as a behaviour change
# --------------------------------------------------------------------------


def test_gate_currently_ignores_four_of_its_six_signals_see_gla15() -> None:
    """Documents the gap rather than leaving it to prose.

    The module docstring lists six signals; only `verdict` and `binding` gate.
    These ticks are alarming on the other four and still PASS today:

      /api/products  503 on both ticks
      flagd cpu      750m, ABOVE the 500m limit D-029 sets (not just near it)
      opensearch RSS 2040Mi, 8Mi under the 2048Mi limit it OOMKills against
      restarts       0 -> 3 across the two ticks, so a delta-based gate sees it
                     too, not only an absolute-threshold one

    Two ticks, deliberately: the docstring describes restarts as "an unprompted
    restart mid-trial", which is a delta. A single tick has no delta, so a
    one-tick fixture would leave a correctly-implemented restart gate green and
    this tripwire would not fire for it.

    When GLA-15 widens the predicate this test MUST start failing. That is the
    point: it is a tripwire on a known gap, not an endorsement of it. Invert it
    in the same commit that closes GLA-15.
    """
    alarming = [
        _tick(
            1,
            api_status="503",
            flagd_cpu="750m",
            opensearch_mem="2040Mi",
            opensearch_restarts="0",
            namespace_restarts=0,
        ),
        _tick(
            2,
            api_status="503",
            flagd_cpu="750m",
            opensearch_mem="2040Mi",
            opensearch_restarts="3",
            namespace_restarts=3,
        ),
    ]

    assert soak.summarise(alarming) is True, (
        "the gate got stricter -- if this is GLA-15, invert this test; "
        "if it is not, the gate changed by accident"
    )


def test_exit_codes_are_stable() -> None:
    """Callers branch on these; 1 is a gate failure, 3 is operator error."""
    assert soak.EXIT_OK == 0
    assert soak.EXIT_GATE_FAILED == 1
    assert soak.EXIT_USAGE == 3


@pytest.mark.parametrize("argv", [["--ticks", "0"], ["--interval", "-1"]])
def test_argument_validation_returns_usage_exit(argv: list[str]) -> None:
    assert soak.main(argv) == soak.EXIT_USAGE


# --------------------------------------------------------------------------
# D-031 rule 3 applies to node cpu too, not only to opensearch
# --------------------------------------------------------------------------


def test_invariant_unreadable_node_cpu_is_announced_not_dropped(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The marker must not make the node-cpu line vanish.

    Before AMBIGUOUS existed, a multi-node cluster printed a wrong-but-present
    number. A filter-only implementation would make the line disappear instead
    -- one silent failure traded for another, which is precisely what D-031
    rule 3 forbids.
    """
    ticks = [_tick(1), _tick(2, node_cpu=soak.AMBIGUOUS), _tick(3, node_cpu=soak.MISSING)]

    soak.summarise(ticks)
    out = capsys.readouterr().out

    assert "unreadable on some ticks" in out, "the unreadable node readings vanished silently"
    assert soak.AMBIGUOUS in out
    assert "1/3 parsed" in out


def test_an_entirely_unreadable_node_cpu_series_says_so(
    capsys: pytest.CaptureFixture[str],
) -> None:
    ticks = [_tick(i, node_cpu=soak.AMBIGUOUS) for i in range(1, 4)]

    soak.summarise(ticks)
    out = capsys.readouterr().out

    assert "NO usable node CPU reading" in out


# --------------------------------------------------------------------------
# Every read names its context. There is an incident behind this one.
# --------------------------------------------------------------------------


def test_invariant_every_read_names_the_k3d_context(monkeypatch: pytest.MonkeyPatch) -> None:
    """Starting Docker Desktop silently repoints kubectl's current context.

    That is how the demo once got installed onto the wrong cluster, and it
    happened again in this very session: bringing Docker Desktop up moved the
    current context to `docker-desktop`. Relying on the current context is
    therefore not a theoretical risk. Every argv must carry --context.
    """
    seen: list[list[str]] = []
    monkeypatch.setattr(soak, "_run", lambda argv, timeout=120.0: (seen.append(argv), (0, ""))[1])
    cluster = soak.Cluster("kubectl", "docker")

    cluster.top_pod("opentelemetry.io/name=flagd")
    cluster.node_cpu()
    cluster.namespace_restarts()
    cluster.opensearch_restarts()

    assert seen, "no kubectl call was made"
    for argv in seen:
        assert "--context" in argv, f"a read did not name its context: {argv}"
        assert argv[argv.index("--context") + 1] == soak.CONTEXT
    # The namespaced reads must also pin the namespace.
    namespaced = [argv for argv in seen if "top" not in argv or "pod" in argv]
    for argv in namespaced:
        assert "-n" in argv and soak.NAMESPACE in argv, f"not namespaced: {argv}"
