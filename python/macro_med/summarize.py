"""Summarise the macro-med siting runs (Italy NUTS2 + France, 2030).

    python python/macro_med/summarize.py derived/macro_med

Reads every <root>/cases/<scenario>/results_*/results (latest); a case named <scenario>_co2<P> is
compared with baseline_co2<P>, the rest with baseline and <root>/limits/<scenario>.csv.
Writes <root>/summary.csv (one row per scenario), <root>/new_capacity_by_region.csv and
<root>/limit_use.csv (new utility solar and onshore wind against each region's siting limit).

Italy = nodes whose code starts with IT (the 21 NUTS2 regions). Energy sums are weighted by
time_weights.csv. CO2 is the fossil CO2 leaving Italian gas, coal and oil plants (co2_edge
flows, t → Mt); captured CO2 is not counted.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pandas as pd

SCEN = ["baseline", "technical", "technical_social", "siting_weighted", "siting", "budget_only"]
NODE = re.compile(r"(?<![A-Z])(IT[A-Z]\d|FR)(?![A-Z0-9])")
TECH = [("solar_utility", "solar utility"), ("solar_hsat", "solar utility"), ("solar_rooftop", "solar rooftop"),
        ("onwind", "onshore wind"), ("offwind", "offshore wind"), ("ror", "run-of-river"),
        ("naturalgas_ccgt_cc", "gas CCS"), ("naturalgas", "gas"), ("coal", "coal"), ("oil", "oil"),
        ("biomass", "biomass"), ("hydrores", "hydro reservoir")]


def node_of(rid: str) -> str | None:
    m = NODE.search(rid.replace("_", " ").replace(" ", "_").replace("_", " "))
    return m.group(1) if m else None


def tech_of(rid: str, rtype: str) -> str:
    if rtype == "Battery":
        return "battery"
    for k, name in TECH:
        if rid.startswith(k):
            return name
    return rtype


def latest(case: Path) -> Path:
    return sorted(case.glob("results_*/results"))[-1]


def one(root: Path, s: str):
    res = latest(root / "cases" / s)
    cap = pd.read_csv(res / "capacity.csv")
    cap["node"] = cap.resource_id.astype(str).map(node_of)
    # power capacity only (edges), not storage MWh
    edges = cap[cap.component_type.str.contains("Edge") & ~cap.resource_type.str.startswith("TransmissionLink")].copy()
    edges = edges.drop_duplicates(["resource_id", "component_id"])
    edges["tech"] = [tech_of(r, t) for r, t in zip(edges.resource_id, edges.resource_type)]
    # batteries: count the discharge edge only
    edges = edges[~((edges.tech == "battery") & edges.component_id.str.contains("charge_edge")
                    & ~edges.component_id.str.contains("discharge"))]
    it = edges[edges.node.fillna("").str.startswith("IT")]

    row = {"scenario": s}
    tot = pd.read_csv(res / "undiscounted_costs.csv")
    row["system_cost_bn"] = float(tot.TotalCost.iloc[0]) / 1e9
    z = pd.read_csv(res / "undiscounted_costs_by_zone.csv")
    itz = z[z.zone.str.match(r"^IT[A-Z]\d") & ~z.zone.str.contains("FR")]
    row["italy_cost_bn"] = itz.Total.sum() / 1e9
    for t, g in it.groupby("tech"):
        row[f"new_{t}_GW"] = g.new_capacity.sum() / 1000
    for t in ("gas",):
        row[f"retired_{t}_GW"] = it[it.tech == t].retired_capacity.sum() / 1000
    links = cap[cap.resource_type.str.startswith("TransmissionLink{Electricity}")]
    row["new_links_IT_GW"] = links[links.resource_id.str.contains("IT")].new_capacity.sum() / 1000

    w = pd.read_csv(res / "time_weights.csv").weight.to_numpy()
    head = pd.read_csv(res / "flows.csv", nrows=0).columns
    imp = [c for c in head if "FR_to_IT" in c]
    gas = [c for c in head if c.startswith("naturalgas") and c.endswith("_elec_edge") and NODE.search(c)
           and NODE.search(c).group(1).startswith("IT")]
    co2 = [c for c in head if c.endswith("_co2_edge") and not c.startswith("biomass") and NODE.search(c)
           and NODE.search(c).group(1).startswith("IT")]
    f = pd.read_csv(res / "flows.csv", usecols=imp + gas + co2)
    fi = f[imp].mul(w, axis=0)
    row["imports_FR_TWh"] = fi.clip(lower=0).to_numpy().sum() / 1e6
    row["exports_to_FR_TWh"] = -fi.clip(upper=0).to_numpy().sum() / 1e6
    row["gas_gen_IT_TWh"] = f[gas].mul(w, axis=0).to_numpy().sum() / 1e6
    row["co2_IT_Mt"] = f[co2].mul(w, axis=0).to_numpy().sum() / 1e6

    vre = it[it.tech.isin(["solar utility", "onshore wind"])]
    by = vre.groupby(["node", "tech"]).new_capacity.sum().unstack(fill_value=0.0)
    base = re.sub(r"_co2\d+$", "", s)
    lim_file = root / "limits" / f"{base}.csv"
    use = None
    if lim_file.exists() and base != "budget_only":
        lim = pd.read_csv(lim_file, index_col="node")
        use = pd.DataFrame({"scenario": s, "solar_new_MW": by.get("solar utility"), "solar_limit_MW": lim.solar,
                            "wind_new_MW": by.get("onshore wind"), "wind_limit_MW": lim.wind}).fillna(0.0)
        use["solar_binding"] = use.solar_new_MW >= 0.99 * use.solar_limit_MW
        use["wind_binding"] = use.wind_new_MW >= 0.99 * use.wind_limit_MW
        row["regions_solar_binding"] = int(use.solar_binding.sum())
        row["regions_wind_binding"] = int(use.wind_binding.sum())
    reg = it.groupby(["node", "tech"]).new_capacity.sum().unstack(fill_value=0.0) / 1000
    return row, reg.assign(scenario=s), use


def main() -> None:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "derived/macro_med")
    rows, regs, uses = [], [], []
    found = sorted(p.name for p in (root / "cases").iterdir() if p.is_dir())
    order = [s for s in SCEN if s in found] + [s for s in found if s not in SCEN]
    for s in order:
        if not (root / "cases" / s).is_dir() or not list((root / "cases" / s).glob("results_*/results")):
            print(f"  {s}: no results"); continue
        r, g, u = one(root, s)
        rows.append(r); regs.append(g)
        if u is not None:
            uses.append(u)
    t = pd.DataFrame(rows).set_index("scenario")
    # each case against the baseline at the same CO2 price (baseline, or baseline_co2<P>)
    co2 = t.index.to_series().str.extract(r"_co2(\d+)$", expand=False).fillna("")
    t["co2_price"] = [int(c) if c else 100 for c in co2]
    ref = ["baseline" + (f"_co2{c}" if c else "") for c in co2]
    for col, out in (("system_cost_bn", "system_cost_vs_baseline_pct"), ("italy_cost_bn", "italy_cost_vs_baseline_pct")):
        t[out] = [100 * (t.at[s, col] / t.at[r, col] - 1) if r in t.index else float("nan")
                  for s, r in zip(t.index, ref)]
    t.round(3).to_csv(root / "summary.csv")
    pd.concat(regs).round(3).to_csv(root / "new_capacity_by_region.csv")
    if uses:
        pd.concat(uses).round(1).to_csv(root / "limit_use.csv")
    with pd.option_context("display.width", 220, "display.max_columns", 40, "display.max_rows", 80):
        print(t.round(2).T)
    print(f"Wrote {root}/summary.csv, new_capacity_by_region.csv, limit_use.csv")


if __name__ == "__main__":
    main()
