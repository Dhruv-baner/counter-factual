"""Counterfactual engine v2: staggered difference-in-differences with built-in checks and a
hidden-drift sensitivity analysis.

Design rule: code computes and checks, the LLM only explains (see narrate.py).
Input: a long panel with columns unit, time, y (outcome), g (first treated period; 0 = never).

Methods
- Headline estimate: two-step imputation DiD (Gardner 2021 / Borusyak-Jaravel-Spiess style), clustered by unit.
- Pre-trend test: regress y on unit+time effects plus lead dummies using UNTREATED observations only,
  joint F-test (small-sample corrected, G-1 denominator df) on the leads.
- Placebo: pretend adoption happened 2 periods earlier, using only untreated observations.
- TWFE comparison: informational only (shows when the standard method would mislead).
- Sensitivity: "what if adopting units had a hidden linear drift of delta per period?" Subtract it, re-estimate.
  The set of deltas the pre-period data cannot reject (lead-test p >= 0.10) is the compatible zone.
"""
import warnings

import numpy as np
import pandas as pd
import pyfixest as pf
from scipy import stats

warnings.filterwarnings("ignore")

PRE, POST = 5, 3
P_WARN, P_FAIL = 0.10, 0.05      # F-test p-values: >=0.10 pass, 0.05-0.10 warn, <0.05 fail
TWFE_GAP_SE = 1.0                # TWFE is called misleading if it differs by more than 1 robust SE


def prepare(df, unit="unit", time="time", y="y", g="g"):
    d = df.rename(columns={unit: "unit", time: "time", y: "y", g: "g"})[["unit", "time", "y", "g"]].copy()
    d["g"] = d["g"].fillna(0)
    d["D"] = ((d.g > 0) & (d.time >= d.g)).astype(int)
    d["rel"] = np.where(d.g > 0, d.time - d.g, np.inf)
    return d.reset_index(drop=True)


def _static(d, treat="D"):
    fit = pf.did2s(d, yname="y", first_stage="~ 0 | unit + time",
                   second_stage=f"~ {treat}", treatment=treat, cluster="unit")
    t = fit.tidy().loc[treat]
    return dict(est=float(t["Estimate"]), se=float(t["Std. Error"]), p=float(t["Pr(>|t|)"]),
                lo=float(t["2.5%"]), hi=float(t["97.5%"]))


def _lead_test(d):
    """Pre-trend test on untreated observations only. Returns p (F-test), drift slope and its SE."""
    u = d[d.D == 0].copy()
    u["relw"] = np.where(u.g == 0, -1.0, u.rel.clip(lower=-PRE))
    if (u.relw <= -2).sum() == 0:
        return None
    f = pf.feols("y ~ i(relw, ref=-1.0) | unit + time", data=u, vcov={"CRV1": "unit"})
    names = list(f._coefnames)
    V, b = np.asarray(f._vcov), np.asarray(f.coef())
    idx = [i for i, n in enumerate(names) if float(n.split("::")[1]) <= -2]
    bb, Vi = b[idx], np.linalg.pinv(V[np.ix_(idx, idx)])
    k, G = len(idx), d.unit.nunique()
    W = float(bb @ Vi @ bb)
    p = float(1 - stats.f.cdf(W / k, k, G - 1))
    a = np.array([float(names[i].split("::")[1]) + 1 for i in idx])   # lead k sits at drift*(k+1)
    slope = float(a @ Vi @ bb / (a @ Vi @ a))
    se = float(1 / np.sqrt(a @ Vi @ a))
    return dict(p=p, slope=slope, se=se)


def _event_study(d):
    e = d[(d.g == 0) | (d.rel <= POST)].copy()
    e["relw"] = np.where(e.g == 0, -1.0, e.rel.clip(lower=-PRE))
    fit = pf.did2s(e, yname="y", first_stage="~ 0 | unit + time",
                   second_stage="~ i(relw, ref=-1.0)", treatment="D", cluster="unit")
    t = fit.tidy()
    rows = [dict(rel=int(float(n.split("::")[1])), est=float(t.iloc[i]["Estimate"]), se=float(t.iloc[i]["Std. Error"]),
                 lo=float(t.iloc[i]["2.5%"]), hi=float(t.iloc[i]["97.5%"])) for i, n in enumerate(fit._coefnames)]
    return pd.DataFrame(rows).sort_values("rel").reset_index(drop=True)


def _twfe(d):
    return float(pf.feols("y ~ D | unit + time", data=d, vcov={"CRV1": "unit"}).coef()["D"])


def _placebo(d, shift=2):
    u = d[d.D == 0].copy()
    u["F"] = ((u.g > 0) & (u.time >= u.g - shift)).astype(int)
    if u.F.sum() < 5 or (u.F == 0).sum() < 5:
        return None
    return _static(u, "F")


def _counterfactual(d):
    m = pf.feols("y ~ 0 | unit + time", data=d[d.D == 0])
    d = d.copy()
    d["y0"] = m.predict(newdata=d)
    tr = d[(d.g > 0) & (d.rel >= -PRE) & (d.rel <= POST)]
    return tr.groupby("rel").agg(actual=("y", "mean"), expected=("y0", "mean")).reset_index()


def _status(p):
    return "pass" if p >= P_WARN else ("warn" if p >= P_FAIL else "fail")


def adjust(d, delta):
    """Remove a hypothesised linear drift of `delta` per period from ever-treated units."""
    a = d.copy()
    m = a.g > 0
    a.loc[m, "y"] = a.loc[m, "y"] - delta * (a.loc[m, "time"] - a.time.min())
    return a


def sensitivity(d, base, lead, n=13):
    """Hidden-drift sensitivity. The estimate is linear in delta, so the breakeven is solved exactly."""
    probe = 0.01
    est1 = _static(adjust(d, probe))["est"]
    K = (base["est"] - est1) / probe
    delta_star = base["est"] / K if abs(K) > 1e-9 else None
    se_s = lead["se"] if lead else 0.01
    slope = lead["slope"] if lead else 0.0
    half = max(3.0 * se_s, 1.3 * abs(delta_star) if delta_star else 0.0)
    # Dense where the pre-period data can tell drifts apart (around the observed drift), sparse out to the breakeven.
    # Spacing on the scale of the breakeven alone can step right over a narrow compatible zone.
    grid = np.unique(np.round(np.concatenate([np.linspace(slope - 4 * se_s, slope + 4 * se_s, max(n, 5)),
                                              np.linspace(-half, half, 9), [0.0]]), 12))
    rows = []
    for dl in grid:
        da = adjust(d, float(dl))
        s = _static(da)
        lt = _lead_test(da)
        rows.append(dict(delta=float(dl), est=s["est"], lo=s["lo"], hi=s["hi"], p_lead=lt["p"] if lt else None))
    ps = np.array([r["p_lead"] if r["p_lead"] is not None else np.nan for r in rows])
    zone = None
    if np.isfinite(ps).any() and np.nanmax(ps) >= P_WARN:
        c = int(np.nanargmax(ps)); lo_i = hi_i = c
        while lo_i - 1 >= 0 and ps[lo_i - 1] >= P_WARN: lo_i -= 1
        while hi_i + 1 < len(rows) and ps[hi_i + 1] >= P_WARN: hi_i += 1
        zone = [rows[lo_i]["delta"], rows[hi_i]["delta"]]
        inside = rows[lo_i:hi_i + 1]
        est_range = [min(r["est"] for r in inside), max(r["est"] for r in inside)]
        ci_union = [min(r["lo"] for r in inside), max(r["hi"] for r in inside)]
    else:
        est_range = ci_union = None
    return dict(grid=rows, K=float(K), delta_star=None if delta_star is None else float(delta_star),
                zone=zone, est_range=est_range, ci_union=ci_union)


def run_analysis(df, log_outcome=True, with_sensitivity=True, sens_points=13, **cols):
    d = prepare(df, **cols)
    base = _static(d)
    lead = _lead_test(d)
    twfe = _twfe(d)
    plc = _placebo(d)
    checks = [
        dict(id="pre_trend", status="warn" if lead is None else _status(lead["p"]),
             value=None if lead is None else round(lead["p"], 3),
             question="Were adopting and non-adopting units already moving apart before the policy?",
             why="If they were already drifting apart, the 'effect' may just be that drift."),
        dict(id="placebo", status="warn" if plc is None else _status(plc["p"]),
             value=None if plc is None else round(plc["p"], 3),
             question="Does an effect show up if we pretend the policy started 2 periods earlier?",
             why="A fake policy date should find nothing. If it finds an effect, something else is going on."),
    ]
    gap = abs(twfe - base["est"]) / base["se"] if base["se"] > 0 else 0.0
    sens = sensitivity(d, base, lead, sens_points) if with_sensitivity else None

    spans_zero = base["lo"] < 0 < base["hi"]
    if any(c["status"] == "fail" for c in checks) or (sens is not None and sens["zone"] is None):
        verdict = "assumption_problem"   # a check failed, or no straight-line drift fits the pre-period data
    elif spans_zero:
        verdict = "unclear"
    elif sens and sens["est_range"]:
        same = np.sign(sens["est_range"][0]) == np.sign(sens["est_range"][1]) == np.sign(base["est"])
        verdict = "direction_holds" if same else "direction_fragile"
    else:
        verdict = "unassessed"   # sensitivity analysis was skipped, so no claim about robustness

    out = dict(
        n_units=int(d.unit.nunique()), n_treated=int(d[d.g > 0].unit.nunique()), n_never=int(d[d.g == 0].unit.nunique()),
        log_outcome=log_outcome,
        att=base["est"], se=base["se"], ci=[base["lo"], base["hi"]], p=base["p"],
        twfe=twfe, twfe_gap_se=float(gap), twfe_misleading=bool(gap > TWFE_GAP_SE),
        checks=checks, caution=any(c["status"] == "warn" for c in checks),
        lead_slope=None if lead is None else lead["slope"], lead_slope_se=None if lead is None else lead["se"],
        sensitivity=sens, verdict=verdict,
        event_study=_event_study(d).round(4).to_dict("records"),
        counterfactual=_counterfactual(d).round(4).to_dict("records"),
    )
    if log_outcome:
        out["pct"] = float(np.expm1(base["est"]) * 100)
        out["ci_pct"] = [float(np.expm1(base["lo"]) * 100), float(np.expm1(base["hi"]) * 100)]
    return out


def load_castle(path=None):
    import pathlib
    c = pd.read_csv(path or pathlib.Path(__file__).parent / "data" / "castle.csv")
    return c.rename(columns={"sid": "unit", "year": "time", "l_homicide": "y", "effyear": "g"})[["unit", "time", "y", "g"]]


def inject_pretrend(df, slope=0.03):
    """Tool test: make ever-treated units drift upward, violating parallel trends."""
    d = df.copy()
    d["g"] = d["g"].fillna(0)
    d.loc[d.g > 0, "y"] += slope * (d.loc[d.g > 0, "time"] - d.time.min())
    return d
