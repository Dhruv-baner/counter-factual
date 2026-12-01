"""Writes ../sample_panel.csv: a simulated panel of regional prices where a price cap is introduced in waves.
The columns are named like a real file would be, and two distractor columns are included on purpose."""
import pathlib
import numpy as np
import pandas as pd


def make(seed=11):
    rng = np.random.default_rng(seed)
    n, years = 40, list(range(2008, 2018))
    cohort = rng.choice([0, 2012, 2014, 2015], size=n, p=[0.45, 0.2, 0.2, 0.15])
    ufe = rng.normal(100, 8, n)
    coastal = rng.integers(0, 2, n)
    pop = rng.integers(50_000, 900_000, n)
    trend = np.linspace(0, 6, len(years)) + rng.normal(0, 0.8, len(years))
    rows, taus = [], []
    for i in range(n):
        for k, yr in enumerate(years):
            on = cohort[i] > 0 and yr >= cohort[i]
            tau = 0.0
            if on:
                base = {2012: -6.0, 2014: -3.5, 2015: -2.0}[cohort[i]]
                tau = base * (1 + 0.2 * (yr - cohort[i]))
                taus.append(tau)
            rows.append(dict(region=f"R{i + 1:02d}", year=yr, avg_price=round(ufe[i] + trend[k] + 1.5 * coastal[i] + tau + rng.normal(0, 1.2), 2),
                             price_cap_active=int(on), coastal=int(coastal[i]), population=int(pop[i])))
    return pd.DataFrame(rows), float(np.mean(taus))


if __name__ == "__main__":
    df, truth = make()
    out = pathlib.Path(__file__).parent.parent / "public" / "sample_panel.csv"
    df.to_csv(out, index=False)
    print(f"wrote {out} ({len(df)} rows). True average effect on treated observations: {truth:.2f}")
