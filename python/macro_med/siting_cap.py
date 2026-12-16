"""Write the siting limits into a built macro-med case (a case-to-case step, like cut_case.py).

For every Italian NUTS2 node in the limits file, tags that node's utility solar (solar_utility,
solar_hsat) and onshore wind (onwind) generators and adds one grouped MaxNewCapacityConstraint
per node and group to the period's system_data.json, the same constraint macro-med's
VRENetAdditionsCap writes per country. The limit is on new build; capacity scheduled to retire
in the period is added on top, so repowering does not use up a region's new land. Rooftop solar
keeps macro-med's own potential. Needs the witch-team MacroEnergy.jl `develop` (grouped
constraints selected by tag).

    python python/macro_med/siting_cap.py CASE_DIR derived/macro_med/limits/siting.csv [--year 2030]

A row with node "IT" is one national limit over all Italian regions together (budget_only).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import pandas as pd

MACRO_MED = Path(__file__).resolve().parents[2] / "external" / "macro-med"
sys.path.insert(0, str(MACRO_MED))
from src.scaling import CAPACITY_SCALING_FACTOR  # noqa: E402

CONSTRAINT = "MaxNewCapacityConstraint"
GROUPS = {"solar": ("solar_utility", "solar_hsat"), "wind": ("onwind",)}


def tag_for(node: str, group: str) -> str:
    return f"siting_cap_{node.lower()}_{group}"


def tag_generators(asset_folder: str, limits: pd.DataFrame) -> dict:
    """Tag each limited node's generators; returns {(node, group): (instances, MW retiring)}."""
    found = {(n, g): [0, 0.0] for n in limits.index for g in GROUPS}
    for group, techs in GROUPS.items():
        for tech in techs:
            path = os.path.join(asset_folder, f"{tech}_generators.json")
            if not os.path.exists(path):
                continue
            with open(path) as f:
                assets = json.load(f)
            changed = False
            for block in assets[tech]:
                for inst in block["instance_data"]:
                    node = str(inst.get("location"))
                    if node not in limits.index:
                        if "IT" in limits.index and node.startswith("IT"):
                            node = "IT"          # one national limit for all Italian regions
                        else:
                            continue
                    tags = inst.get("tags") or []
                    if tag_for(node, group) not in tags:
                        tags.append(tag_for(node, group))
                    inst["tags"] = tags
                    found[(node, group)][0] += 1
                    found[(node, group)][1] += float(inst["edges"]["edge"].get("min_retired_capacity", 0.0))
                    changed = True
            if changed:
                with open(path, "w") as f:
                    json.dump(assets, f, indent=4, default=str)
    return found


def write_constraint(case: str, year: int, groups: dict) -> None:
    path = os.path.join(case, "system_data.json")
    with open(path) as f:
        system_data = json.load(f)
    periods = [p for p in system_data["case"] if p["assets"]["path"] == f"assets_{year}"]
    if len(periods) != 1:
        raise SystemExit(f"{path}: expected one period with assets_{year}, found {len(periods)}")
    periods[0].setdefault("constraints", {}).setdefault(CONSTRAINT, {}).update(groups)
    with open(path, "w") as f:
        json.dump(system_data, f, indent=4, default=str)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("case")
    ap.add_argument("limits", help="CSV with columns node, solar, wind (MW of new build)")
    ap.add_argument("--year", type=int, default=2030)
    a = ap.parse_args()

    limits = pd.read_csv(a.limits, index_col="node")
    found = tag_generators(os.path.join(a.case, f"assets_{a.year}"), limits)
    missing = sorted({n for (n, g), (k, _) in found.items() if k == 0 and g == "wind"} |
                     {n for (n, g), (k, _) in found.items() if k == 0 and g == "solar"})
    if missing:
        raise SystemExit(f"no generators found in the case for node(s) {missing}: check the node names")
    groups, total = {}, {g: 0.0 for g in GROUPS}
    for (node, group), (n, retiring) in found.items():
        mw = float(limits.at[node, group])
        groups[tag_for(node, group)] = {"select": {"all": [tag_for(node, group)]}, "edge": "edge",
                                        "value": CAPACITY_SCALING_FACTOR * (mw + retiring)}
        total[group] += mw
    write_constraint(a.case, a.year, groups)
    print(f"{a.case}: {len(groups)} siting limits written; new build <= solar {total['solar'] / 1000:,.1f} GW, "
          f"wind {total['wind'] / 1000:,.1f} GW (plus scheduled retirements)")


if __name__ == "__main__":
    main()
