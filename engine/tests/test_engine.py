import numpy as np
import pytest

import engine as E
import narrate as N
from validate import simulate, TRUE_EFFECT


@pytest.fixture(scope="module")
def castle():
    return E.run_analysis(E.load_castle())


def test_real_data_shape_and_sanity(castle):
    r = castle
    assert (r["n_units"], r["n_treated"], r["n_never"]) == (50, 21, 29)
    assert r["ci"][0] < r["att"] < r["ci"][1]
    assert {c["id"] for c in r["checks"]} == {"pre_trend", "placebo"}


def test_castle_verdict_is_unclear_not_confident(castle):
    assert castle["verdict"] == "unclear"          # CI spans zero: we must not oversell
    assert castle["ci"][0] < 0 < castle["ci"][1]


def test_sensitivity_breakeven_is_exact_because_estimate_is_linear(castle):
    d = E.prepare(E.load_castle())
    s = castle["sensitivity"]
    adj = E._static(E.adjust(d, s["delta_star"]))["est"]
    assert abs(adj) < 1e-6                         # removing the breakeven drift zeroes the estimate


def test_injected_drift_is_called_assumption_problem():
    r = E.run_analysis(E.inject_pretrend(E.load_castle()), with_sensitivity=False)
    assert r["verdict"] == "assumption_problem"


def test_recovers_known_effect_with_nominal_coverage():
    runs = []
    for s in range(20):
        df, truth = simulate(s)
        runs.append((E.run_analysis(df, log_outcome=False, with_sensitivity=False), truth))
    cover = np.mean([r["ci"][0] <= t <= r["ci"][1] for r, t in runs])
    assert cover >= 0.85
    assert abs(np.mean([r["att"] - t for r, t in runs])) < 0.05


def test_heterogeneous_effects_robust_estimator_wins_and_is_not_blamed():
    runs = []
    for s in range(15):
        df, truth = simulate(3000 + s, het=True)
        runs.append((E.run_analysis(df, log_outcome=False, with_sensitivity=False), truth))
    assert abs(np.mean([r["att"] - t for r, t in runs])) < 0.1          # robust: ~unbiased
    assert np.mean([r["twfe"] - t for r, t in runs]) < -0.2             # TWFE: clearly biased
    assert np.mean([r["twfe_misleading"] for r, _ in runs]) >= 0.9      # and the tool says so
    assert np.mean([r["verdict"] == "assumption_problem" for r, _ in runs]) <= 0.2  # TWFE gap must not poison verdict


def test_strong_drift_is_flagged():
    runs = [E.run_analysis(simulate(1000 + s, pretrend=0.15)[0], log_outcome=False, with_sensitivity=False) for s in range(15)]
    assert np.mean([r["verdict"] == "assumption_problem" for r in runs]) >= 0.9


def test_verifier_catches_made_up_numbers(castle):
    good = f"Rose by about {castle['pct']:.1f}% across {castle['n_treated']} states."
    assert N.verify_numbers(good, castle) == []
    assert N.verify_numbers("Rose by about 12.5% across 21 states.", castle) == ["12.5"]


def test_template_narration_passes_verifier_in_both_scenarios(castle):
    stress = E.run_analysis(E.inject_pretrend(E.load_castle()))
    for r in (castle, stress):
        assert N.verify_numbers(N.template_narration(r), r) == []
