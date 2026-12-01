# Counterfactual engine

Python code that produces every number on the website. **Code computes and checks; the LLM only explains.**

## Methods
| Step | Method | Why |
|---|---|---|
| Headline effect | Two-step imputation DiD (Gardner 2021; Borusyak-Jaravel-Spiess style), standard errors clustered by unit | Stays valid when adoption is staggered and effects differ across units, where plain TWFE can be badly biased |
| Pre-trend check | Regression with lead dummies on **untreated observations only**; joint F-test with small-sample correction | The imputation estimator's own pre-period estimates are fitted in-sample, so a separate test is cleaner |
| Placebo check | Pretend adoption 2 periods earlier, using untreated observations only | A fake policy date should find nothing |
| TWFE comparison | Standard two-way fixed effects, **informational only** | Shows when the standard method would mislead; it does not lower trust in the robust estimate |
| Sensitivity | Remove a hypothetical straight-line drift from adopting units, re-estimate, repeat over a grid | Passing pre-tests is weak evidence (low power). This shows how large a hidden drift would need to be to erase the effect |

The imputation estimate is linear in the outcome, so the **breakeven drift** is solved exactly. The **compatible zone** is the set of drifts the pre-period data cannot reject (pre-trend p >= 0.10), a rough 90% test-inversion set. It is an intuition aid, not a formal bound (see Rambachan and Roth, 2023, for the formal approach).

## Verdicts
- **Assumption problem:** the pre-trend or placebo check failed. Do not rely on the estimate.
- **Unclear:** the confidence interval includes zero.
- **Direction holds:** clearly nonzero, and the sign survives every compatible drift. The size is still uncertain.
- **Direction fragile:** clearly nonzero as estimated, but the sign flips under a compatible drift.

## Example: Castle Doctrine laws and homicide (real data)
21 adopting states and 29 never-adopting states, 2000 to 2010. Estimated effect on the homicide rate: **+8.3%** (range −3.9% to +22.1%). Verdict: **unclear**. A hidden drift of about 1.5% per year in adopting states would erase the effect, and the pre-period data cannot rule that out. Across the drifts they cannot rule out, the effect ranges from −4.5% to +16.3%. Directionally in line with the published literature (Cheng and Hoekstra, 2013) but imprecise. This version is unweighted, has no covariates, and treats the adoption year as fully treated, so it is not an exact replication.

## Validation: simulated panels with a known true effect (80 panels per scenario, 9-point drift grid)
| Scenario | 95% CI covers truth | Robust bias | TWFE bias | "Assumption problem" raised | Sensitivity range covers truth |
|---|---|---|---|---|---|
| Clean, constant effect | 96% | -0.02 | -0.02 | 13% | 91% |
| Clean, autocorrelated errors | 96% | +0.00 | -0.00 | 20% | 88% |
| Mild hidden drift | 11% | +0.25 | +0.22 | 63% | 91% |
| Strong hidden drift | 0% | +0.72 | +0.63 | 100% | 89% |
| Effects differ across units (no drift) | 100% | +0.00 | -0.32 | 11% | 95% |

- The robust estimator is unbiased even when effects differ across units; TWFE is off by 0.32. The tool flags TWFE as misleading 100% of the time and does **not** blame the robust result.
- On clean data the tool wrongly raises an assumption problem 13% of the time (20% with autocorrelated errors).
- **Weak spot:** under mild hidden drift the estimate is biased about 50%, yet only 63% of panels are flagged. In 33% the verdict says "direction holds" with an overstated size. In 92% of those cases the sensitivity range still contains the truth, which is why the range matters more than the headline number.

## Limitations
- Pre-trend tests have low power; passing them is not evidence of validity (Roth, 2022).
- The sensitivity analysis assumes a **linear** hidden drift. A simultaneous policy, anticipation or spillovers are not testable here.
- Intervals are conservative (too wide) when effects differ across units.
- Validation used simulated panels (60 units, 12 periods, i.i.d. or AR(1) errors).
- Needs a binary, staggered treatment with a never-treated comparison group. Percent effects assume a log outcome.
- `narrate.py` (LLM narration with a number verifier) was tested offline only. The website uses fixed text produced by the same verifier.

## The analysis service (optional)
`app.py` (at the repository root) is a small FastAPI app behind the website's "Try your own data" tab. Vercel detects it automatically and runs it as a Python function; the website itself lives in `public/`, which Vercel serves directly. The page calls the service on its own address, so no extra setup is needed.

| Action | What it does |
|---|---|
| `GET /api/analyze` | Health check. Reports whether the engine loaded (so a broken install explains itself on the upload tab) and whether AI suggestions are switched on. |
| `POST {"action": "map", ...}` | Suggests which column is unit, time, outcome and policy. |
| `POST {"action": "run", ...}` | Checks that the file fits the method and, if it does, runs the analysis. |

How the column suggestion works, in the project's usual order: **the AI proposes, code checks.**
- If `ANTHROPIC_API_KEY` is set, an AI model sees only the column names, 8 sample rows and simple column statistics, and returns a suggestion. It never sees the whole file.
- Its answer is treated as untrusted. It is used only if every chosen name is an exact column of the file; anything else is discarded and simple rules take over. Text in the notes it returns is stripped to plain characters.
- Before anything runs, plain code checks the whole file and explains problems in words: repeated rows, uneven time steps, a policy that switches off, a column that marks groups but not timing, a single treated unit, no comparison group, too few periods before the policy, and so on.

Limits: 4 MB per file, 100,000 rows, 200 columns. The file is processed in memory to produce the answer; the service does not store it and does not log request contents.

Environment variables (both optional): `ANTHROPIC_API_KEY` switches on AI suggestions. `ALLOWED_ORIGIN` restricts which other websites may call the service from a browser (set it to your site's address).

Supported data: a table with one row per unit and period, evenly spaced whole-number periods, a policy that stays on once it starts, and some units that never adopt. Gappy tables run with a warning but are less tested. Other designs (a single treated unit, treatment that switches off, no comparison group) are rejected with an explanation.

### Why two empty stand-in packages
pyfixest declares `maketables` and `seaborn` as dependencies, but only imports them for features this project never uses. Installed in full, the dependency tree is about 568 MB, above Vercel's 500 MB limit for Python functions. `wheels/` (at the repository root) holds two tiny, clearly labelled empty stand-ins, and `requirements.txt` pins everything else, which brings the install to about 345 MB with identical numerical results (checked against the full install).

## Run
```
# from the repository root:  pip install -r engine/requirements-dev.txt
# then, inside engine/:
pytest -q                          # 52 tests
python validate.py 80 clean        # one validation scenario
python export_data.py 3008         # rebuild ../public/data.json for the website
python make_sample.py              # rebuild ../sample_panel.csv
python ../tools/dev_server.py 8000 # preview the website and the service together
python make_readme.py              # rebuild this file
```
Data: Castle Doctrine panel from Scott Cunningham's *Causal Inference: The Mixtape* repository, vendored as `data/castle.csv`.
