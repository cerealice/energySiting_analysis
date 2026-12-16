"""Change the CO2 price of a built macro-med case without rebuilding it.

macro-med applies a pure CO2 price (no cap) as variable cost on every edge into (+p) or out of (-p)
a priced CO2 sink, and records each edited edge in co2_edge_prices/co2_edge_prices_<year>.csv
(src/co2_edge_pricing.py). This adds sign × (new − old) to each recorded edge's instance-level
variable_om_cost and rewrites the record with the new price. Edges of zones a cut removed are
skipped. COST_SCALING_FACTOR is read from macro-med, as the build applied it.

    python python/macro_med/reprice_co2.py CASE_DIR NEW_PRICE [--year 2030]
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
from src.scaling import COST_SCALING_FACTOR  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("case")
    ap.add_argument("price", type=float, help="new CO2 price, EUR/t")
    ap.add_argument("--year", type=int, default=2030)
    a = ap.parse_args()

    man_path = os.path.join(a.case, "co2_edge_prices", f"co2_edge_prices_{a.year}.csv")
    man = pd.read_csv(man_path)
    old = sorted(set(man.price))
    if len(old) != 1:
        sys.exit(f"{man_path}: more than one price {old}; this script handles a single price")
    old = old[0]
    delta = a.price - old
    asset_dir = os.path.join(a.case, f"assets_{a.year}")
    done, skipped = 0, 0
    for fname, rows in man.groupby("file"):
        path = os.path.join(asset_dir, fname)
        if not os.path.exists(path):
            skipped += len(rows); continue
        with open(path) as f:
            assets = json.load(f)
        want = {(r.instance, r.edge): int(r.sign) for r in rows.itertuples()}
        for blocks in assets.values():
            for block in (blocks if isinstance(blocks, list) else [blocks]):
                if not isinstance(block, dict):
                    continue
                insts = block.get("instance_data") or []
                for inst in ([insts] if isinstance(insts, dict) else insts):
                    for (iid, edge), sign in list(want.items()):
                        if inst.get("id") != iid:
                            continue
                        e = (inst.get("edges") or {}).get(edge)
                        if e is None or "variable_om_cost" not in e:
                            sys.exit(f"{fname}: {iid}.{edge} has no instance variable_om_cost to reprice")
                        e["variable_om_cost"] = float(e["variable_om_cost"]) + sign * COST_SCALING_FACTOR * delta
                        del want[(iid, edge)]
                        done += 1
        skipped += len(want)            # instances the cut removed
        with open(path, "w") as f:
            json.dump(assets, f, indent=4, default=str)
    man["price"] = a.price
    man.to_csv(man_path, index=False)
    print(f"{a.case}: CO2 price {old:g} -> {a.price:g} EUR/t on {done} edges ({skipped} recorded edges not in this case)")


if __name__ == "__main__":
    main()
