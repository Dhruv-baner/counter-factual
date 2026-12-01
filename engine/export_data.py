"""Run the engine and export everything the website needs to site/data.json.
The site does no statistics: every number on the page comes from this file."""
import json, pathlib, sys, warnings
import numpy as np
import pandas as pd
import pyfixest as pf
import engine as E
import validate as V
from report import build_example, VERDICT_LABEL

warnings.filterwarnings("ignore")
def fool_runs(df, slopes=(0.0, 0.01, 0.02, 0.03, 0.04)):
    rows = []
    for sl in slopes:
        r = E.run_analysis(E.inject_pretrend(df, sl) if sl else df, sens_points=13)
        chk = {c["id"]: c for c in r["checks"]}
        rows.append(dict(drift=round(sl * 100, 1), effect=round(r["pct"], 1), lo=round(r["ci_pct"][0], 1), hi=round(r["ci_pct"][1], 1),
                         pre_status=chk["pre_trend"]["status"], pre_p=chk["pre_trend"]["value"],
                         plc_status=chk["placebo"]["status"], plc_p=chk["placebo"]["value"],
                         verdict=r["verdict"], verdict_label=VERDICT_LABEL[r["verdict"]]))
    return rows


if __name__ == "__main__":
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 3000
    castle_meta = dict(
        tab="Castle Doctrine laws", kind="real", unit_word="points", policy_word="law", entity="states", policy="Castle Doctrine laws", outcome_cap="Homicide rates",
        outcome_label="Change in homicide rate since the year before the law", period="year", drift_unit="% per year",
        question="Did Castle Doctrine laws change homicide rates?",
        context="Between 2005 and 2009, 21 US states adopted laws that expand when people may use force in self-defence. The other 29 states never did. We compare the two groups from 2000 to 2010.",
        event_label="Law takes effect", x_title="Years since the law took effect", guess=dict(min=-20, max=20, step=1, unit="%"))
    sim_meta = dict(
        tab="Simulated example", kind="simulated", unit_word="points", policy_word="programme", entity="districts", policy="the training programme", outcome_cap="The productivity index",
        outcome_label="Change in productivity index since the period before the programme", period="period", drift_unit=" points per period",
        question="Did a training programme raise productivity?",
        context="This data is simulated, so the true answer is known. A programme reaches 60 districts in three waves, and it works much better in the first wave than in the last. That is the case where the standard method goes wrong.",
        event_label="Programme starts", x_title="Periods since the programme started", guess=dict(min=-1, max=3, step=0.1, unit=" points"))
    castle_df = E.load_castle()
    cs, cs_r = build_example("castle", castle_meta, castle_df, True)
    cs["fool"] = fool_runs(castle_df)
    sim_df, truth = V.simulate(seed, het=True)
    sm, sm_r = build_example("sim", sim_meta, sim_df, False, truth=truth)
    HERE = pathlib.Path(__file__).parent
    val = json.load(open(HERE / "validation_results.json"))
    pc = lambda x: int(x * 100 + 0.5)
    rows = [("clean", "No hidden problem", False), ("autocorr", "No hidden problem, noise that persists over time", False),
            ("heterogeneous", "No hidden problem, effects differ across places", False),
            ("mild_drift", "Mild hidden drift", True), ("strong_drift", "Strong hidden drift", True)]
    table = [dict(label=l, real=real, raised=pc(val[k]["verdicts"].get("assumption_problem", 0)), covered=pc(val[k]["ci_coverage"]),
                  n=val[k]["n_seeds"]) for k, l, real in rows]
    data = dict(examples=[cs, sm], validation=table)
    json.dump(data, open(HERE.parent / "public" / "data.json", "w"), separators=(",", ":"))
    for e in (cs, sm):
        print(f"[{e['key']}] effect {e['effect']}{e['unit']} range {e['lo']}..{e['hi']} verdict={e['verdict']} zone={e['zone']} breakeven={e['breakeven']} obs_drift={e['observed_drift']}±{e['observed_drift_se']}")
        print("   range over zone:", e["range"], "| standard method:", e["standard"], "| truth:", e.get("truth"))
        print("   answer:", e["answer"])
    print("fool:", [(f["drift"], f["effect"], f["pre_status"], f["plc_status"], f["verdict"]) for f in cs["fool"]])
