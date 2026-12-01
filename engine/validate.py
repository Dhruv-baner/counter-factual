"""Simulated panels with a KNOWN true effect, used to measure whether the engine is right."""
import json, os, sys, warnings
from multiprocessing import Pool

import numpy as np
import pandas as pd

import engine as E

warnings.filterwarnings("ignore")
TRUE_EFFECT = 0.5


def simulate(seed, pretrend=0.0, het=False, rho=0.0, n_units=60, T=12):
    """Returns (panel, true average effect on treated observations)."""
    rng = np.random.default_rng(seed)
    g = rng.choice([0, 6, 8, 10], size=n_units, p=[0.4, 0.2, 0.2, 0.2])
    ufe = rng.normal(0, 1, n_units)
    tfe = rng.normal(0, 0.5, T).cumsum()
    rows, taus = [], []
    for i in range(n_units):
        e = rng.normal(0, 0.5)
        for t in range(T):
            e = rho * e + rng.normal(0, 0.5) * (np.sqrt(1 - rho ** 2) if rho else 1.0)
            tau = 0.0
            if g[i] > 0 and t >= g[i]:
                tau = (1.5 if g[i] == 6 else 0.2 if g[i] == 10 else 0.6) * (1 + 0.3 * (t - g[i])) if het else TRUE_EFFECT
                taus.append(tau)
            rows.append((i, t, ufe[i] + tfe[t] + e + tau + (pretrend * t if g[i] > 0 else 0.0), g[i]))
    return pd.DataFrame(rows, columns=["unit", "time", "y", "g"]), float(np.mean(taus))


SCENARIOS = {
    "clean":        dict(seed0=0,    kw={}),
    "autocorr":     dict(seed0=4000, kw=dict(rho=0.6)),
    "mild_drift":   dict(seed0=2000, kw=dict(pretrend=0.05)),
    "strong_drift": dict(seed0=1000, kw=dict(pretrend=0.15)),
    "heterogeneous": dict(seed0=3000, kw=dict(het=True)),
}


def _one(args):
    name, s = args
    sc = SCENARIOS[name]
    df, truth = simulate(sc["seed0"] + s, **sc["kw"])
    r = E.run_analysis(df, log_outcome=False, sens_points=9)
    cu = r["sensitivity"]["ci_union"]
    chk = {c["id"]: c["status"] for c in r["checks"]}
    return dict(name=name, truth=truth, att=r["att"], twfe=r["twfe"], covered=r["ci"][0] <= truth <= r["ci"][1],
                twfe_misleading=r["twfe_misleading"], pre=chk["pre_trend"], plc=chk["placebo"], verdict=r["verdict"],
                sens_covered=(cu is not None and cu[0] <= truth <= cu[1]))


def run_scenario(name, n_seeds=80):
    R = pd.DataFrame([_one((name, s)) for s in range(n_seeds)])
    flagged = R.verdict == "assumption_problem"
    miss_unflagged = (~flagged) & (~R.covered)
    return dict(
        n_seeds=n_seeds,
        ci_coverage=float(R.covered.mean()), bias_robust=float((R.att - R.truth).mean()), bias_twfe=float((R.twfe - R.truth).mean()),
        twfe_flagged_misleading=float(R.twfe_misleading.mean()),
        pretrend_fail=float((R.pre == "fail").mean()), pretrend_not_pass=float((R.pre != "pass").mean()),
        placebo_fail=float((R.plc == "fail").mean()),
        verdicts={k: round(float(v), 3) for k, v in R.verdict.value_counts(normalize=True).items()},
        sensitivity_range_covers_truth=float(R.sens_covered.mean()),
        direction_holds_but_ci_misses_truth=float(((R.verdict == "direction_holds") & (~R.covered)).mean()),
        unflagged_but_ci_misses_truth=float(miss_unflagged.mean()),
        unflagged_miss_rescued_by_sensitivity=float(R[miss_unflagged].sens_covered.mean()) if miss_unflagged.any() else None)


if __name__ == "__main__":
    n = int(sys.argv[1]); names = sys.argv[2:] or list(SCENARIOS)
    for name in names:
        res = run_scenario(name, n)
        json.dump(res, open(f"validation_{name}.json", "w"), indent=2)
        print(name, "done", flush=True)
