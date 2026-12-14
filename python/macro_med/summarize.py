"""Summarise the macro-med siting runs: cost, Italian new capacity by technology and region,
and new Italy–France exchange capacity.

    python python/macro_med/summarize.py derived/macro_med/cases

Reads each case's latest results_*/results/ (MACRO's capacity.csv long format and
undiscounted_costs.csv) and writes summary.csv and new_capacity_by_region.csv next to the cases.
Resource ids follow macro-med's naming (<tech>_<NUTS2>_<class>, e.g. solar_utility_ITC1_0).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pandas as pd

GROUP = {"solar_utility": "solar_utility", "solar_hsat": "solar_utility", "solar_rooftop": "solar_rooftop",
         "onwind": "wind_onshore", "offwind_ac": "wind_offshore", "offwind_dc": "wind_offshore",
         "offwind_float": "wind_offshore"}
IT = re.compile(r"(IT[A-Z]\d)")


def latest_results(case: Path) -> Path | None:
    runs = sorted(case.glob("results_*/results"))
    return runs[-1] if runs else None


def tech_of(rid: str) -> str | None:
    for k in sorted(GROUP, key=len, reverse=True):
        if rid.startswith(k + "_"):
            return GROUP[k]
    return None


def one(case: Path) -> tuple[dict, pd.DataFrame] | None:
    res = latest_results(case)
    if res is None:
        print(f"  {case.name}: no results yet")
        return None
    cap = pd.read_csv(res / "capacity.csv")
    new = cap[cap.variable == "new_capacity"].copy()
    new["node"] = new.resource_id.astype(str).str.extract(IT, expand=False)
    row = {"scenario": case.name}
    cost = pd.read_csv(res / "undiscounted_costs.csv")
    row["total_cost_bn_eur"] = float(cost.iloc[:, -1].sum()) / 1e9
    it = new[new.node.notna()].copy()
    it["tech"] = it.resource_id.map(tech_of)
    vre = it[it.tech.notna()]
    for t, v in vre.groupby("tech").value.sum().items():
        row[f"IT_new_{t}_GW"] = v / 1000
    ty = it[it.tech.isna()].groupby("resource_type").value.sum()
    for t, v in ty.items():
        row[f"IT_new_{t}_GW"] = v / 1000
    link = new[new.resource_id.astype(str).str.contains("FR") & new.resource_id.astype(str).str.contains("IT")]
    row["IT_FR_new_link_GW"] = link.value.sum() / 1000
    by_region = vre.groupby(["node", "tech"]).value.sum().unstack(fill_value=0.0) / 1000
    by_region.columns = [f"{c}_GW" for c in by_region.columns]
    return row, by_region.assign(scenario=case.name)


def main() -> None:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "derived/macro_med/cases")
    rows, regions = [], []
    for case in sorted(p for p in root.iterdir() if p.is_dir()):
        r = one(case)
        if r:
            rows.append(r[0]); regions.append(r[1])
    if not rows:
        sys.exit(f"no finished runs under {root}")
    s = pd.DataFrame(rows).set_index("scenario")
    if "baseline" in s.index:
        s["cost_vs_baseline_pct"] = 100 * (s.total_cost_bn_eur / s.at["baseline", "total_cost_bn_eur"] - 1)
    s.round(3).to_csv(root.parent / "summary.csv")
    pd.concat(regions).round(3).to_csv(root.parent / "new_capacity_by_region.csv")
    with pd.option_context("display.width", 200, "display.max_columns", 30):
        print(s.round(2).T)
    print(f"Wrote {root.parent / 'summary.csv'} and new_capacity_by_region.csv")


if __name__ == "__main__":
    main()
