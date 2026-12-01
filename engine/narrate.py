"""LLM narration with a hard number check. The model sees only the facts dict, never raw data."""
import json
import re

import numpy as np

MODEL = "claude-sonnet-5-5"
SMALL_OK = {"1", "2", "3", "5", "95", "100"}  # wording numbers ("2 periods", "95% interval")

VERDICT_LINE = {
    "unassessed": "The sensitivity analysis was not run, so nothing is claimed about how the result holds up.",
    "assumption_problem": "The data from before the policy do not support the comparison (a check failed, or no steady drift fits them), so this estimate should not be relied on as the effect of the policy.",
    "unclear": "The effect is too imprecise to call, and the assumption checks do not show a red flag; passing them does not prove the assumptions hold.",
    "direction_holds": "The effect is clearly different from zero and keeps its direction across the hidden drifts the data cannot rule out, but its size is still uncertain.",
    "direction_fragile": "The effect is clearly different from zero as estimated, but its direction flips under hidden drifts the data cannot rule out, so treat it as fragile.",
}
CHECK_PHRASE = {
    "pre_trend": "adopting and comparison units were already moving apart before the policy",
    "placebo": "a pretend policy date two periods early still produced an apparent effect",
}


def _pct(r, x):
    return float(np.expm1(x) * 100) if r["log_outcome"] else float(x)


def facts(r):
    """Every number the narration may use, in display units. Single source of truth for text AND verifier."""
    f = dict(effect=_pct(r, r["att"]), lo=_pct(r, r["ci"][0]), hi=_pct(r, r["ci"][1]),
             n_units=r["n_units"], n_treated=r["n_treated"], n_never=r["n_never"],
             verdict=r["verdict"], log_outcome=r["log_outcome"], twfe_misleading=r["twfe_misleading"],
             twfe_effect=_pct(r, r["twfe"]),
             concerns=[c["id"] for c in r["checks"] if c["status"] in ("warn", "fail")])
    s = r.get("sensitivity")
    if s:
        scale = 100.0 if r["log_outcome"] else 1.0   # drift shown as % per period for log outcomes
        if s["delta_star"] is not None:
            f["breakeven_drift"] = abs(s["delta_star"]) * scale
            f["breakeven_in_zone"] = bool(s["zone"] and s["zone"][0] <= s["delta_star"] <= s["zone"][1])
        if s["est_range"]:
            f["range_lo"], f["range_hi"] = _pct(r, s["est_range"][0]), _pct(r, s["est_range"][1])
    for c in r["checks"]:
        if c["value"] is not None:
            f[f"p_{c['id']}"] = c["value"]
    return f


def allowed_numbers(f):
    out = set(SMALL_OK)
    for k, v in f.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            for d in (0, 1, 2, 3):
                out.add(f"{abs(v):.{d}f}")
    return out


def numbers_in(text):
    return [n.lstrip("-") for n in re.findall(r"-?\d+(?:\.\d+)?", text)]


def verify_numbers(text, r):
    ok = allowed_numbers(facts(r))
    return [n for n in numbers_in(text) if n not in ok]


def template_narration(r, outcome="the outcome", policy="the policy"):
    f = facts(r)
    u = "%" if r["log_outcome"] else " units"
    word = "rose" if f["effect"] > 0 else "fell"
    lines = [f"In the {f['n_treated']} units that adopted {policy}, {outcome} {word} by about "
             f"{abs(f['effect']):.1f}{u} relative to what we would expect without it "
             f"(plausible range {f['lo']:.1f}{u} to {f['hi']:.1f}{u}, compared against {f['n_never']} units that never adopted)."]
    if f["lo"] < 0 < f["hi"]:
        lines.append("That range includes zero, so the data cannot rule out no effect at all.")
    lines.append(VERDICT_LINE[f["verdict"]])
    if "breakeven_drift" in f:
        du = "% per period" if r["log_outcome"] else " units per period"
        tail = "and the pre-period data cannot rule out drifts that large" if f.get("breakeven_in_zone") \
            else "but the pre-period data argue against a drift that large"
        lines.append(f"A hidden drift of about {f['breakeven_drift']:.1f}{du} in adopting units would erase the estimate, {tail}.")
    if "range_lo" in f and f["verdict"] != "assumption_problem":
        lines.append(f"Allowing for drifts the pre-period cannot rule out, the effect could be anywhere from {f['range_lo']:.1f}{u} to {f['range_hi']:.1f}{u}.")
    if f["concerns"]:
        lines.append("What raised concern: " + "; ".join(CHECK_PHRASE[c] for c in f["concerns"]) + ".")
    if f["twfe_misleading"]:
        lines.append(f"The standard method would have given a misleading answer here ({f['twfe_effect']:.1f}{u}); the robust estimate above is the one to use.")
    return " ".join(lines)


SYSTEM = ("You explain causal-analysis results to a non-technical reader in 5 short sentences or fewer. "
          "Use ONLY numbers that appear in the facts JSON; never compute or round new numbers. "
          "Verdict meanings: assumption_problem = do not rely on the estimate; unclear = too imprecise to call, "
          "and passing checks does not prove assumptions hold; direction_holds = clear effect that survives plausible hidden drifts; "
          "direction_fragile = clear as estimated but flips under plausible hidden drifts. "
          "Never say 'proves' or 'caused' for any verdict. If the range includes zero say the data cannot rule out no effect. No bullet points.")


def narrate(r, client=None, outcome="the outcome", policy="the policy", tries=3):
    """Returns (text, source). Falls back to the template if no client or verification keeps failing."""
    if client is None:
        return template_narration(r, outcome, policy), "template"
    feedback = ""
    for _ in range(tries):
        msg = client.messages.create(
            model=MODEL, max_tokens=400, system=SYSTEM,
            messages=[{"role": "user", "content": f"Outcome: {outcome}. Policy: {policy}.\nFacts JSON:\n"
                       + json.dumps(facts(r)) + feedback}])
        text = msg.content[0].text.strip()
        bad = verify_numbers(text, r)
        if not bad:
            return text, "llm"
        feedback = f"\nYour last draft used numbers not in the facts: {bad}. Rewrite using only numbers in the facts JSON."
    return template_narration(r, outcome, policy), "template-fallback"
