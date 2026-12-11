"""Summarise the MACRO Italy runs: system cost and where new capacity goes.

    python python/macro_italy/summarize.py      # → derived/macro_italy/summary.csv, summary_by_zone.csv
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from energysiting import config  # noqa: E402

import os
OUT = config.DERIVED / "macro_italy" / os.environ.get("ES_MACRO_RUN", "v2")
ZONES = ["NORD", "CNOR", "CSUD", "SUD", "SICI", "SARD"]


def results_dir(case):
    # MACRO 0.3 writes <case>/results_NNN/results/*.csv
    cands = sorted([p.parent for p in case.glob("results*/**/capacity.csv")],
                   key=lambda p: p.stat().st_mtime)
    return cands[-1] if cands else None


def tech_of(rid):
    r = str(rid)
    for key, t in (("_solar_existing", "solar (existing)"), ("_solar_c", "solar (new)"),
                   ("_wind_existing", "wind (existing)"), ("_wind_c", "wind (new)"),
                   ("_gas_", "gas"), ("_battery", "battery"), ("_hydro", "hydro"),
                   ("_imports", "imports"), ("_to_", "transmission")):
        if key in r:
            return t
    return "other"


def one(case):
    rd = results_dir(case)
    if rd is None:
        return None
    cap = pd.read_csv(rd / "capacity.csv")
    cap = cap[cap.component_type.astype(str).str.contains("Edge")]
    cap = cap[cap.variable.isin(["capacity", "new_capacity"])]
    cap["tech"] = cap.resource_id.map(tech_of)
    cap["zone"] = cap.resource_id.astype(str).str.split("_").str[0]
    cap.loc[cap.tech == "transmission", "zone"] = cap.resource_id
    cap = cap[~cap.component_id.astype(str).str.contains("charge_edge") |
              cap.component_id.astype(str).str.contains("discharge")]
    cost = None
    for fn in ("undiscounted_costs.csv", "costs.csv"):
        if (rd / fn).exists():
            c = pd.read_csv(rd / fn)
            tot = c[c.variable.astype(str).str.contains("TotalCost")]
            if len(tot):
                cost = float(tot.value.iloc[0])
                break
    co2 = None
    if (rd / "co2_cap_duals.csv").exists():
        co2 = float(pd.read_csv(rd / "co2_cap_duals.csv").CO2_Slack.iloc[0]) / 1e6
    return cap.assign(scenario=case.name), cost, co2


def run():
    rows, by_zone = [], []
    for case in sorted(p for p in OUT.iterdir() if (p / "system_data.json").exists()):
        r = one(case)
        if r is None:
            print(f"  {case.name}: no results yet")
            continue
        cap, cost, co2 = r
        new = cap[cap.variable == "new_capacity"].groupby("tech").value.sum() / 1000
        tot = cap[cap.variable == "capacity"].groupby("tech").value.sum() / 1000
        rows.append({"scenario": case.name, "total_cost_bn_eur": None if cost is None else cost / 1e9,
                     "co2_Mt": co2,
                     **{f"new_{k}_GW": v for k, v in new.items()},
                     **{f"total_{k}_GW": v for k, v in tot.items()}})
        z = cap[(cap.variable == "new_capacity") & cap.tech.isin(["solar (new)", "wind (new)", "battery",
                                                                   "gas", "transmission"])]
        by_zone.append(z.groupby(["tech", "zone"]).value.sum().div(1000).rename(case.name))
    if not rows:
        raise SystemExit("no MACRO results found under derived/macro_italy/*/results*")
    s = pd.DataFrame(rows).set_index("scenario")
    if "technical" in s.index and s.total_cost_bn_eur.notna().all():
        s["cost_vs_technical_pct"] = (s.total_cost_bn_eur / s.loc["technical", "total_cost_bn_eur"] - 1) * 100
    s.round(3).to_csv(OUT / "summary.csv")
    bz = pd.concat(by_zone, axis=1).fillna(0).round(2)
    bz.to_csv(OUT / "summary_by_zone.csv")
    pd.set_option("display.width", 200)
    keep = [c for c in s.columns if c.startswith(("total_cost", "cost_vs", "co2", "new_"))]
    print("\n" + "═" * 70 + "\n  MACRO Italy — preliminary results (GW, bn €/yr)\n" + "═" * 70)
    print(s[keep].round(2).T.to_string())
    print("\nNew capacity by zone (GW):")
    print(bz.to_string())


if __name__ == "__main__":
    run()
