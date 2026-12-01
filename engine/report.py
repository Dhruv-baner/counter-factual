"""Turns an engine result into the JSON the website draws. Used by the export script and the upload service."""
import numpy as np
import pandas as pd
import pyfixest as pf

import engine as E
import narrate as N

PRE, POST = E.PRE, E.POST
MINUS = "\u2212"
VERDICT_LABEL = {"assumption_problem": "Do not rely on this.", "unclear": "Unclear.",
                 "direction_holds": "The direction holds.", "direction_fragile": "The direction is fragile.", "unassessed": "Not assessed."}


def signed(x, suffix, d=1):
    return f"{'+' if x > 0 else MINUS if x < 0 else ''}{abs(x):.{d}f}{suffix}"


def chart_at(d, delta, log):
    """Observed vs expected change since the year before adoption, for a given assumed hidden drift.
    Both lines share one baseline (the model's expected value in year -1), so the gap equals the estimated effect."""
    da = E.adjust(d, delta)
    m = pf.feols("y ~ 0 | unit + time", data=da[da.D == 0])
    da["y0"] = m.predict(newdata=da)
    tr = d[(d.g > 0) & (d.rel >= -4) & (d.rel <= POST)].copy()
    tr["expected"] = da.loc[tr.index, "y0"] + delta * (tr["time"] - d.time.min())
    base = tr[tr.rel == -1].set_index("unit")["expected"]
    tr["b"] = tr["unit"].map(base)
    tr["actual_chg"] = tr["y"] - tr["b"]
    tr["expected_chg"] = tr["expected"] - tr["b"]
    s = tr.groupby("rel")[["actual_chg", "expected_chg"]].mean().sort_index()
    f = (lambda v: float(np.expm1(v) * 100)) if log else (lambda v: float(v))
    return [int(i) for i in s.index], [round(f(v), 3) for v in s.actual_chg], [round(f(v), 3) for v in s.expected_chg]


def page_copy(r, m):
    f = N.facts(r)
    u = "%" if r["log_outcome"] else " " + m["unit_word"]
    verb = "rose" if f["effect"] > 0 else "fell"
    s1 = (f"{m['outcome_cap']} in the {f['n_treated']} {m['entity']} that adopted {m['policy']} {verb} by about "
          f"{abs(f['effect']):.1f}{u} compared with what we would expect without it.")
    rng = f"{signed(f['lo'], u)} to {signed(f['hi'], u)}"
    s2 = (f"The plausible range runs from {rng}, so the data cannot rule out no effect at all." if f["lo"] < 0 < f["hi"]
          else f"The plausible range is {rng}.")
    s3 = {"unclear": "That is too imprecise to call.",
          "direction_holds": "The direction holds up under every hidden drift the data cannot rule out, but the size is uncertain.",
          "direction_fragile": "As estimated the effect is clear, but its direction flips under a hidden drift the data cannot rule out.",
          "assumption_problem": "Do not rely on this: the data from before the policy do not support the comparison.",
          "unassessed": "The hidden-drift analysis was not run."}[r["verdict"]]
    text = " ".join([s1, s2, s3])
    bad = N.verify_numbers(text, r)
    assert not bad, f"unverified numbers in page copy: {bad}"
    return text


def build_example(key, meta, df, log, grid_n=25, truth=None):
    d = E.prepare(df)
    r = E.run_analysis(df, log_outcome=log, sens_points=grid_n)
    s = r["sensitivity"]
    scale = 100.0 if log else 1.0
    disp = (lambda v: float(np.expm1(v) * 100)) if log else (lambda v: float(v))
    grid = []
    for row in s["grid"]:
        rel, act, exp_ = chart_at(d, row["delta"], log)
        grid.append(dict(drift=round(row["delta"] * scale, 4), est=round(disp(row["est"]), 3), lo=round(disp(row["lo"]), 3),
                         hi=round(disp(row["hi"]), 3), p_lead=round(row["p_lead"], 3) if row["p_lead"] is not None else None,
                         compatible=bool(row["p_lead"] is not None and row["p_lead"] >= E.P_WARN),
                         actual=act, expected=exp_))
    out = dict(
        key=key, tab=meta["tab"], question=meta["question"], context=meta["context"], kind=meta["kind"],
        outcome_label=meta["outcome_label"], event_label=meta["event_label"], x_title=meta["x_title"], is_log=log, unit=("%" if log else " " + meta["unit_word"]), unit_word=meta["unit_word"], policy_word=meta["policy_word"],
        drift_unit=meta["drift_unit"], period=meta["period"], entity=meta["entity"],
        guess=meta["guess"], n_units=r["n_units"], n_treated=r["n_treated"], n_never=r["n_never"],
        effect=round(disp(r["att"]), 2), lo=round(disp(r["ci"][0]), 2), hi=round(disp(r["ci"][1]), 2),
        verdict=r["verdict"], verdict_label=VERDICT_LABEL[r["verdict"]], answer=page_copy(r, meta),
        rel=chart_at(d, 0.0, log)[0],
        grid=grid, zero_index=int(np.argmin([abs(g["drift"]) for g in grid])),
        zone=None if not s["zone"] else [round(s["zone"][0] * scale, 3), round(s["zone"][1] * scale, 3)],
        breakeven=None if s["delta_star"] is None else round(s["delta_star"] * scale, 3),
        observed_drift=None if r["lead_slope"] is None else round(r["lead_slope"] * scale, 3),
        observed_drift_se=None if r["lead_slope_se"] is None else round(r["lead_slope_se"] * scale, 3),
        range=None if not s["est_range"] else [round(disp(s["est_range"][0]), 2), round(disp(s["est_range"][1]), 2)],
        checks=[dict(id=c["id"], status=c["status"], p=c["value"], question=c["question"], why=c["why"]) for c in r["checks"]],
        standard=dict(effect=round(disp(r["twfe"]), 2), misleading=r["twfe_misleading"], gap_se=round(r["twfe_gap_se"], 2)),
        analyst=dict(att=round(r["att"], 4), se=round(r["se"], 4), p=round(r["p"], 4), twfe=round(r["twfe"], 4),
                     K=round(s["K"], 3), event_study=[dict(rel=e["rel"], est=round(e["est"], 4), se=round(e["se"], 4)) for e in r["event_study"]]),
    )
    if truth is not None:
        out["truth"] = round(truth, 2)
    return out, r


