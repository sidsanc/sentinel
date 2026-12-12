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


def test_invariant_the_gate_certifies_all_six_signals_it_claims_to_watch() -> None:
    """SEN-1. This test is the inversion of the GLA-18 tripwire that preceded it.

    That test asserted the gap deliberately: two ticks alarming on four of the six
    watched signals still PASSED, because only `verdict` and `binding` gated. Its
    docstring said it MUST be inverted in the commit that closes the gap. This is
    that commit, and this is that inversion -- same fixture, opposite assertion.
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

    verdict = soak.evaluate_gate(alarming)

    assert verdict.passed is False
    assert soak.summarise(alarming) is False
    # Not merely "it failed" -- it must fail for each of the four reasons, or a
    # single over-broad condition could masquerade as four working ones.
    assert verdict.signals() == [
        "/api/products",
        "flagd cpu",
        "namespace restarts",
        "opensearch RSS",
        "opensearch restarts",
    ]


# --------------------------------------------------------------------------
# SEN-1: each of the six signals must be able to fail the gate ON ITS OWN.
# One test per signal, each changing exactly one field from a passing tick.
# --------------------------------------------------------------------------


def test_a_clean_soak_passes_and_names_no_failing_signal() -> None:
    """The contrast case. Without it, a gate that always fails looks perfect."""
    verdict = soak.evaluate_gate([_tick(i) for i in range(1, 6)])

    assert verdict.passed is True
    assert verdict.failures == ()


@pytest.mark.parametrize(
    ("signal", "overrides"),
    [
        ("verdict", {"verdict": "INCONCLUSIVE"}),
        ("binding", {"binding": "0.0.0.0:18080"}),
        ("/api/products", {"api_status": "503"}),
        ("flagd cpu", {"flagd_cpu": "500m"}),
        ("opensearch RSS", {"opensearch_mem": "1900Mi"}),
    ],
    ids=["verdict", "binding", "api_products", "flagd_cpu", "opensearch_rss"],
)
def test_invariant_each_signal_fails_the_gate_on_its_own(
    signal: str, overrides: dict[str, Any]
) -> None:
    """One field changed from a passing tick, and the gate must fail for THAT signal.

    Asserting the signal name rather than just `passed is False` is the point: it
    is what stops one over-broad condition from passing itself off as six.
    """
    ticks = [_tick(1), _tick(2, **overrides), _tick(3)]

    verdict = soak.evaluate_gate(ticks)

    assert verdict.passed is False
    assert verdict.signals() == [signal]


@pytest.mark.parametrize(
    ("signal", "overrides"),
    [
        ("namespace restarts", {"namespace_restarts": 2}),
        ("opensearch restarts", {"opensearch_restarts": "2"}),
    ],
    ids=["namespace", "opensearch"],
)
def test_invariant_a_restart_climb_fails_the_gate(signal: str, overrides: dict[str, Any]) -> None:
    """Sixth signal. A climb, because the docstring says "mid-trial"."""
    ticks = [_tick(1), _tick(2, **overrides)]

    verdict = soak.evaluate_gate(ticks)

    assert verdict.passed is False
    assert verdict.signals() == [signal]
    assert "the count rose 0 -> 2" in verdict.failures[0].detail


def test_restarts_that_predate_the_soak_do_not_fail_it() -> None:
    """The counterpart to the climb test, and the reason it is a delta.

    opensearch OOMKilled five times before D-029 raised its limit. A pod carrying
    those restarts into a soak is history. Gating on the absolute count would make
    the baseline permanently uncertifiable without deleting the pod.
    """
    ticks = [_tick(i, opensearch_restarts="5", namespace_restarts=5) for i in range(1, 4)]

    assert soak.evaluate_gate(ticks).passed is True


@pytest.mark.parametrize("marker", ["?", "?multi"], ids=["missing", "ambiguous"])
@pytest.mark.parametrize(
    ("signal", "field"),
    [
        ("flagd cpu", "flagd_cpu"),
        ("opensearch RSS", "opensearch_mem"),
        ("opensearch restarts", "opensearch_restarts"),
    ],
    ids=["flagd_cpu", "opensearch_mem", "opensearch_restarts"],
)
def test_invariant_an_unreadable_gating_signal_fails_the_gate(
    signal: str, field: str, marker: str
) -> None:
    """SEN-1: "make ? a hard failure, not a glyph."

    An unreadable signal is not a quiet one. Before this, `top_pod` could return
    `?` for a missing flagd or opensearch pod and the soak would still certify the
    baseline, because nothing ever compared against the marker.
    """
    ticks = [_tick(1), _tick(2, **{field: marker})]

    verdict = soak.evaluate_gate(ticks)

    assert verdict.passed is False, f"{marker!r} in {field} did not fail the gate"
    assert signal in verdict.signals()
    assert "unreadable" in " ".join(f.detail for f in verdict.failures)


def test_invariant_namespace_restarts_minus_one_is_unreadable_not_a_count() -> None:
    """`namespace_restarts` signals failure as -1 rather than a marker (SEN-7).

    -1 restarts is not a fact about the cluster. Read as a number it is also the
    SMALLEST value in the series, so a delta gate would read a failed kubectl as
    the quietest possible reading.
    """
    ticks = [_tick(1), _tick(2, namespace_restarts=-1)]

    verdict = soak.evaluate_gate(ticks)

    assert verdict.passed is False
    assert verdict.signals() == ["namespace restarts"]
    assert "unreadable" in verdict.failures[0].detail


def test_an_empty_soak_is_not_a_pass() -> None:
    """`all([])` is True, so an empty tick list used to satisfy the old predicate."""
    verdict = soak.evaluate_gate([])

    assert verdict.passed is False
    assert verdict.signals() == ["ticks"]


def test_node_cpu_and_flagd_mem_are_reported_but_do_not_gate() -> None:
    """The two deliberate non-gating signals, pinned so the exception stays explicit.

    Both are host context rather than rig health. If a future change makes either
    gate, this test fails and forces the docstring to be updated with it.
    """
    ticks = [_tick(1), _tick(2, node_cpu="?multi", flagd_mem="?")]

    assert soak.evaluate_gate(ticks).passed is True


def test_the_flagd_cpu_ceiling_is_a_parameter_not_a_hardcoded_constant() -> None:
    """SEN-2 will read the live limit. The gate must already accept it."""
    ticks = [_tick(1, flagd_cpu="300m")]

    assert soak.evaluate_gate(ticks, flagd_cpu_limit_m=500).passed is True
    assert soak.evaluate_gate(ticks, flagd_cpu_limit_m=250).passed is False


def test_cpu_bare_number_is_cores_not_millicores() -> None:
    """Misreading `2` as 2m would make a pinned CPU the quietest tick in the soak."""
    assert soak._cpu_m("487m") == 487
    assert soak._cpu_m("2") == 2000
    assert soak._cpu_m("  3m  ") == 3
    # "1.5m" is no longer junk: decimals became valid when SEN-1's explainer pass
    # showed that rejecting them would turn a readable `cpu: 0.5` limit into a
    # gate failure. Sub-millicore precision rounds, since Kubernetes has none.
    assert soak._cpu_m("1.5m") == 2
    for junk in ("?", "?multi", "", "abc", "-5m", "5mm", "m", "1.2.3"):
        assert soak._cpu_m(junk) is None, junk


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


# --------------------------------------------------------------------------
# Found by the SEN-1 explainer pass: the gate reported a FALLING restart
# counter as having climbed, and _cpu_m rejected valid Kubernetes decimals.
# --------------------------------------------------------------------------


def test_invariant_a_falling_restart_count_is_not_reported_as_a_climb() -> None:
    """min(counts)/max(counts) detects a bad series but cannot say which way.

    A restart counter only resets when the pod is replaced, so a fall is a real
    failure -- but the old wording told the operator the count had climbed 0 -> 5
    when it had in fact fallen 5 -> 0. An inverted fact about the cluster is worse
    than no detail at all, because it sends the reader looking for the wrong event.
    """
    ticks = [
        _tick(1, namespace_restarts=5),
        _tick(2, namespace_restarts=5),
        _tick(3, namespace_restarts=0),
    ]

    verdict = soak.evaluate_gate(ticks)
    detail = verdict.failures[0].detail

    assert verdict.passed is False
    assert verdict.signals() == ["namespace restarts"]
    assert "FELL 5 -> 0" in detail
    assert "replaced mid-soak" in detail
    assert "climbed" not in detail, f"a fall was reported as a climb: {detail!r}"


def test_invariant_cpu_accepts_the_decimal_quantities_kubernetes_allows() -> None:
    """`cpu: 0.5` is an ordinary limit, and SEN-2 will feed the live limit here.

    Rejecting it would not mean "ignored": evaluate_gate turns an unreadable CPU
    reading into a gate FAILURE, so a perfectly valid 0.5 would have failed the
    gate as unreadable.
    """
    assert soak._cpu_m("0.5") == 500
    assert soak._cpu_m("1.5") == 1500
    assert soak._cpu_m("487m") == 487
    assert soak._cpu_m("2") == 2000

    # And a live limit expressed as a decimal must gate, not fail as unreadable.
    ticks = [_tick(1, flagd_cpu="0.5")]
    verdict = soak.evaluate_gate(ticks, flagd_cpu_limit_m=1000)
    assert verdict.passed is True, "a readable 0.5-core reading was treated as unreadable"


def test_invariant_an_unreadable_restart_count_fails_the_gate() -> None:
    """One of the two gating conditions D-032's first break table did not cover."""
    ticks = [_tick(1), _tick(2, opensearch_restarts=soak.MISSING)]

    verdict = soak.evaluate_gate(ticks)

    assert verdict.passed is False
    assert verdict.signals() == ["opensearch restarts"]
    assert "unreadable" in verdict.failures[0].detail


def test_invariant_an_unreadable_opensearch_reading_fails_the_gate() -> None:
    """The other one -- and it guards the component this file was written for."""
    ticks = [_tick(1), _tick(2, opensearch_mem=soak.AMBIGUOUS)]

    verdict = soak.evaluate_gate(ticks)

    assert verdict.passed is False
    assert verdict.signals() == ["opensearch RSS"]
    assert "unreadable" in verdict.failures[0].detail


def test_the_opensearch_threshold_is_injectable_like_the_cpu_one() -> None:
    """SEN-6 tightens this threshold; it must not have to reshape the gate to do it.

    The parameter is named `max_fraction_of_limit`, not `headroom`: it holds the
    fraction of the limit ALLOWED (0.9), which is the complement of the headroom
    (0.1). A caller reading it as headroom would pass 0.1 and invert the gate into
    one that fails every healthy reading.
    """
    ticks = [_tick(1, opensearch_mem="1000Mi")]

    assert soak.evaluate_gate(ticks).passed is True
    assert soak.evaluate_gate(ticks, max_fraction_of_limit=0.4).passed is False
    assert soak.evaluate_gate(ticks, opensearch_limit_mi=1000).passed is False
