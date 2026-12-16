"""New-build limits for Italian solar and onshore wind per NUTS2 region, for macro-med.

Same four rules as python/macro_italy (see its build_case.py), summed by NUTS2 region instead of
by market zone × resource class, because macro-med's Italy prebuild has one resource class per
region:

  technical         eligible km² × 80 MW/km² (solar) or 8 MW/km² (wind)      (Tröndle et al. 2019)
  technical_social  technical × 0.10
  siting_weighted   technical × calibrated probability that the cell gets a plant
  siting            national budget shared out by GBM score × eligible km²
  budget_only       the same national budget as one limit for all of Italy (no regional split)

Budget for `siting` (MW of new build, 2025 → 2030): Terna–Snam DDS 2026 "Best Estimate" 2030
minus Terna's end-2025 fleet. Utility-scale solar 54.1 − 24.5 GW = 29.6 GW; onshore wind
20 GW − 13.5 GW (Terna 2025, 13,494 MW) = 6.5 GW. Override with ES_MM_SOLAR_GW / ES_MM_WIND_GW.

Writes derived/macro_med/limits/<scenario>.csv (node, solar, wind in MW) and summary.csv.

    python python/macro_med/siting_limits.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "macro_italy"))
import build_case as bc  # noqa: E402  (also puts python/ on sys.path for energysiting)
from energysiting import config  # noqa: E402

OUT = config.DERIVED / "macro_med" / "limits"
SOCIAL_SHARE = 0.10
BUDGET_GW = {"solar": float(os.environ.get("ES_MM_SOLAR_GW", "29.6")),
             "wind": float(os.environ.get("ES_MM_WIND_GW", "6.5"))}
SCENARIOS = ("technical", "technical_social", "siting_weighted", "siting")


def limits(frames: dict) -> dict:
    """{scenario: DataFrame(node → solar, wind MW)} over the 21 NUTS2 regions."""
    out = {s: {} for s in SCENARIOS}
    for t, f in frames.items():
        mw = f.km2 * bc.DENSITY[t]
        g = f.assign(mw=mw, mw_p=mw * f.pcal, w=f.p * f.km2).groupby("nuts2")
        tech = g.mw.sum()
        out["technical"][t] = tech
        out["technical_social"][t] = tech * SOCIAL_SHARE
        out["siting_weighted"][t] = g.mw_p.sum()
        w = g.w.sum()
        out["siting"][t] = w / w.sum() * BUDGET_GW[t] * 1000
    ids = list(config.NUTS2_IDS)
    return {s: pd.DataFrame(d).reindex(ids).fillna(0.0).rename_axis("node") for s, d in out.items()}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    frames = bc.cells()
    res = limits(frames)
    rows = []
    for s, df in res.items():
        df.round(1).to_csv(OUT / f"{s}.csv")
        rows.append({"scenario": s, "solar_GW": df.solar.sum() / 1000, "wind_GW": df.wind.sum() / 1000})
        print(f"  {s:17s} solar {df.solar.sum() / 1000:9,.1f} GW   wind {df.wind.sum() / 1000:8,.1f} GW")
    # same national budget as `siting`, but one limit for all of Italy: separates how much from where
    pd.DataFrame({"solar": [BUDGET_GW["solar"] * 1000], "wind": [BUDGET_GW["wind"] * 1000]},
                 index=pd.Index(["IT"], name="node")).to_csv(OUT / "budget_only.csv")
    rows.append({"scenario": "budget_only", "solar_GW": BUDGET_GW["solar"], "wind_GW": BUDGET_GW["wind"]})
    pd.DataFrame(rows).round(2).to_csv(OUT / "summary.csv", index=False)
    wide = pd.concat({s: df for s, df in res.items()}, axis=1)
    wide.columns = [f"{t}_{s}" for s, t in wide.columns]
    (wide / 1000).round(2).to_csv(OUT / "by_region_GW.csv")
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
