"""Build MACRO (MacroEnergy.jl) cases for Italy: technical availability vs realised siting.

Six nodes, the Italian market zones of 2019 (NORD, CNOR, CSUD, SUD, SICI, SARD),
electricity only, one year. Everything is shared between scenarios except how much
NEW solar and wind each zone may build, per resource class:

  technical   Tröndle et al. (2019)-type technical potential: eligible land
              (open-field PV: farmland, grass/shrub, bare land, slope < 10°;
              onshore wind: the same plus forest, slope < 20°; Natura 2000 excluded)
              × 80 MW/km² (PV) or 8 MW/km² (wind). Practically unbounded.
  siting      The same eligible land weighted by the GBM siting probability
              (derived/py/pred_xg_<s|w>.tif): the national new-build budget
              (PNIEC-scale additions over the 2019 fleet) is shared out across
              zones and resource classes in proportion to Σ p·eligible area,
              i.e. new capacity goes where plants are actually built.
  siting_x2   As siting with twice the budget (how binding is the budget?).
  technical_social   technical × 10 % (Tröndle et al.'s 'technical-social' potential).
  siting_weighted    each cell's eligible land × its CALIBRATED siting probability (the GBM
              score shifted so that probabilities over Italy add up to the number of 1 km cells
              that got a plant in 2017–2025), × power density.
Default set: technical, technical_social, siting_weighted, siting (ES_MACRO_SCENARIOS).
Default time: the full year, 52 weeks × 168 h (ES_MACRO_WEEKS). Links cost ~75 k€/MW-yr onshore,
~135 k€/MW-yr subsea, with at most 3 GW of new capacity per link (ES_MACRO_LINK_MAX_GW).

Resource classes: in each zone the eligible cells are split into ES_MACRO_CLASSES
(default 4) quantile bins of the 1 km capacity factor (Global Solar Atlas PVOUT/8760,
Global Wind Atlas IEC-II CF). Each class is one VRE asset whose hourly availability is
the zone's 2019 generation shape (Open Power System Data, ENTSO-E) rescaled to the
class's mean capacity factor.

All other inputs are deliberately simple and documented in README.md: zonal 2019
load (OPSD), 2019 fleet by zone (approximate, from Terna statistics), gas at a flat
price, a carbon price, batteries and inter-zonal transmission expandable at a cost.

Run from the repository root:
    python python/macro_italy/build_case.py            # writes derived/macro_italy/<scenario>/
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from energysiting import config, raster  # noqa: E402

RUN = os.environ.get("ES_MACRO_RUN", "v2")                     # cases go to derived/macro_italy/<RUN>/
OUT = config.DERIVED / "macro_italy" / RUN
RAW = config.RAW / "opsd"
OPSD_URL = ("https://data.open-power-system-data.org/time_series/2020-10-06/"
            "time_series_60min_singleindex.csv")
OPSD = RAW / "time_series_60min_singleindex.csv"
YEAR = 2019
N_CLASSES = int(os.environ.get("ES_MACRO_CLASSES", "4"))
REP_WEEKS = int(os.environ.get("ES_MACRO_WEEKS", "52"))      # 52 = full year (8760 h); e.g. 12 = typical weeks
DEMAND_SCALE = float(os.environ.get("ES_MACRO_DEMAND_SCALE", "1.0"))
CO2_PRICE = float(os.environ.get("ES_MACRO_CO2_PRICE", "100"))   # €/t
GAS_PRICE = float(os.environ.get("ES_MACRO_GAS_PRICE", "35"))    # €/MWh_th

ZONES = ["NORD", "CNOR", "CSUD", "SUD", "SICI", "SARD"]
# NUTS-2 → market zone (2019 configuration; approximate at the borders)
ZONE_OF = {"ITC1": "NORD", "ITC2": "NORD", "ITC3": "NORD", "ITC4": "NORD",
           "ITH1": "NORD", "ITH2": "NORD", "ITH3": "NORD", "ITH4": "NORD", "ITH5": "NORD",
           "ITI1": "CNOR", "ITI2": "CNOR", "ITI3": "CNOR",
           "ITI4": "CSUD", "ITF1": "CSUD", "ITF3": "CSUD",
           "ITF2": "SUD", "ITF4": "SUD", "ITF5": "SUD", "ITF6": "SUD",
           "ITG1": "SICI", "ITG2": "SARD"}

DENSITY = {"solar": 80.0, "wind": 8.0}          # MW per km² of eligible land (Tröndle et al. 2019)
SLOPE_MAX = {"solar": 10.0, "wind": 20.0}       # degrees
LAND = {"solar": ["lulc_agricultural", "lulc_grassland", "lulc_shrubland", "lulc_sparselyvegetated"],
        "wind": ["lulc_agricultural", "lulc_grassland", "lulc_shrubland", "lulc_sparselyvegetated",
                 "lulc_forest"]}
# New-build budget for the siting scenarios, GW over the 2019 fleet: PNIEC (2024)
# targets ~80 GW solar and ~28 GW wind by 2030, vs ~21 and ~11 GW installed in 2019.
BUDGET_GW = {"solar": float(os.environ.get("ES_MACRO_SOLAR_GW", "59")),
             "wind": float(os.environ.get("ES_MACRO_WIND_GW", "17"))}
# scenario → how the new-build limit of each zone × resource class is set (see limit())
ALL_SCENARIOS = ("technical", "technical_social", "siting_weighted", "siting", "siting_x2")
SCENARIOS = [s.strip() for s in os.environ.get(
    "ES_MACRO_SCENARIOS", "technical,technical_social,siting_weighted,siting").split(",") if s.strip()]
SOCIAL_SHARE = float(os.environ.get("ES_MACRO_SOCIAL_SHARE", "0.10"))   # Tröndle "technical-social": 10 %

# ── 2019 fleet by zone, MW (approximate, Terna regional statistics aggregated) ─────
EXISTING = {
    "solar": {"NORD": 9300, "CNOR": 1900, "CSUD": 3400, "SUD": 4000, "SICI": 1400, "SARD": 900},
    "wind": {"NORD": 120, "CNOR": 150, "CSUD": 2000, "SUD": 5300, "SICI": 1900, "SARD": 1100},
    "gas": {"NORD": 24000, "CNOR": 4000, "CSUD": 8000, "SUD": 6000, "SICI": 3500, "SARD": 500},
    "hydro": {"NORD": 16500, "CNOR": 600, "CSUD": 2200, "SUD": 1500, "SICI": 700, "SARD": 500},
}
HYDRO_CF = 0.24                       # ≈ 47 TWh/yr on 22 GW
IMPORT_MW, IMPORT_PRICE = 8000, 70.0  # northern interconnectors, €/MWh
# Inter-zonal links: existing MW (approximate Terna limits), expansion cost €/MW-yr, loss
# Expansion cost: ~1 M€/MW onshore HVDC/AC corridor, ~1.8 M€/MW subsea (Tyrrhenian Link scale),
# annualised at 7 % over 40 years (≈ 75 / 135 k€/MW-yr). New capacity per link capped at
# ES_MACRO_LINK_MAX_GW (3 GW by 2030, Terna-development-plan scale); ES_MACRO_LINK_MAX_GW=-1: no cap.
LINKS = [("NORD", "CNOR", 4000, 75000, 0.01), ("CNOR", "CSUD", 2800, 75000, 0.01),
         ("CSUD", "SUD", 5000, 75000, 0.01), ("SUD", "SICI", 1100, 135000, 0.02),
         ("CSUD", "SARD", 900, 135000, 0.02), ("CNOR", "SARD", 300, 135000, 0.02),
         ("SICI", "SARD", 0, 135000, 0.02)]
LINK_MAX_NEW = float(os.environ.get("ES_MACRO_LINK_MAX_GW", "3")) * 1000
# Annualised costs (€/MW-yr or €/MWh-yr; 7 % WACC) — 2030 indicative values
COST = {"solar": dict(inv=42900, fom=10000, vom=0.0),
        "wind": dict(inv=111500, fom=30000, vom=0.0),
        "ccgt": dict(inv=72500, fom=20000, vom=3.0, heat_rate=1.75, co2=0.202),
        "batt_power": dict(inv=16500, fom=3000), "batt_energy": dict(inv=22000, fom=3000)}


# ── inputs ────────────────────────────────────────────────────────────────────
def fetch():
    """Login node: download the OPSD hourly time series (124 MB)."""
    if OPSD.exists():
        print(f"  ok        {OPSD.relative_to(config.ROOT)}")
        return
    import shutil
    import subprocess

    import requests
    OPSD.parent.mkdir(parents=True, exist_ok=True)
    tmp = OPSD.with_suffix(".part")
    # The OPSD server's certificate chain fails Python's (certifi) check on some clusters:
    # try certifi, then the system CA bundles (which carry any institutional CA), then curl/wget.
    bundles = [True] + [b for b in ("/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/certs/ca-certificates.crt",
                                    "/etc/ssl/cert.pem") if Path(b).exists()]
    for verify in bundles:
        try:
            with requests.get(OPSD_URL, stream=True, timeout=600, verify=verify) as r:
                r.raise_for_status()
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
            tmp.replace(OPSD)
            print(f"  downloaded {OPSD.relative_to(config.ROOT)} (CA: {'certifi' if verify is True else verify})")
            return
        except requests.exceptions.SSLError as e:
            print(f"  certificate check failed with {'certifi' if verify is True else verify}: {e.__class__.__name__}")
    for cmd in (["curl", "-fL", "--retry", "3", "-o", str(tmp), OPSD_URL],
                ["wget", "-O", str(tmp), OPSD_URL]):
        if shutil.which(cmd[0]) and subprocess.run(cmd).returncode == 0:
            tmp.replace(OPSD)
            print(f"  downloaded {OPSD.relative_to(config.ROOT)} with {cmd[0]}")
            return
    raise SystemExit(
        f"Could not download the OPSD time series (certificate problem).\n"
        f"Download it in a browser: {OPSD_URL}\n"
        f"and copy it to {OPSD} (e.g. with scp), then rerun: bash python/run_macro.sh prepare")


def hourly():
    """2019 zonal load and solar/wind generation shapes (8760 h, UTC)."""
    cols = ["utc_timestamp"] + [f"IT_{z}_{v}" for z in ZONES for v in
                                ("load_actual_entsoe_transparency", "solar_generation_actual",
                                 "wind_onshore_generation_actual")]
    cols += ["IT_solar_generation_actual", "IT_wind_onshore_generation_actual"]
    head = pd.read_csv(OPSD, nrows=0).columns
    d = pd.read_csv(OPSD, usecols=[c for c in cols if c in head], parse_dates=["utc_timestamp"])
    d = d[d.utc_timestamp.dt.year == YEAR].reset_index(drop=True).iloc[:8760]
    d = d.interpolate(limit_direction="both")
    out = {}
    for z in ZONES:
        load = d.get(f"IT_{z}_load_actual_entsoe_transparency")
        if load is None or load.isna().all():
            raise SystemExit(f"OPSD has no {YEAR} load for {z}")
        out[("load", z)] = load.to_numpy() * DEMAND_SCALE
        for t, col in (("solar", "solar_generation_actual"), ("wind", "wind_onshore_generation_actual")):
            s = d.get(f"IT_{z}_{col}")
            if s is None or s.isna().all() or s.sum() <= 0:
                s = d[f"IT_{col}"]                                  # national shape as fallback
            s = s.clip(lower=0).to_numpy()
            out[(t, z)] = s / s.mean()                              # mean 1
    if len(d) != 8760:
        raise SystemExit(f"OPSD {YEAR}: {len(d)} hours, expected 8760")
    return out


def cells():
    """Per 1 km cell: zone, eligible km² and capacity factor per tech, siting probability."""
    import geopandas as gpd
    from energysiting.setup._geo import rasterize
    b = raster.read(config.BASE_RASTER)
    valid = np.isfinite(b.band())
    idx = raster.nuts2_index()
    zone = np.full(idx.shape, "", dtype=object)
    nuts2 = np.full(idx.shape, "", dtype=object)
    for k, rid in enumerate(config.NUTS2_IDS):
        zone[idx == k] = ZONE_OF[rid]
        nuts2[idx == k] = rid
    V = config.VAR_PATH
    slope = raster.read(V / "slope.tif").band()
    shp = (config.RAW / "eea_v_3035_100_k_natura2000_p_2024_v01_r00" / "SHP"
           / "Natura2000_end2024_epsg3035.shp")
    nat = gpd.read_file(shp)
    nat = nat[nat["SITECODE"].str.startswith("IT")].to_crs(config.EPSG)
    protected = rasterize(nat, b.grid, fill=0.0) > 0
    cf = {"solar": raster.read(V / "solar_capacity.tif").band() / 8760.0,       # PVOUT kWh/kWp/yr
          "wind": raster.read(V / "wind_capacity.tif").band()}                 # GWA CF (0–1)
    p = {"solar": raster.read(config.OUT / "pred_xg_s.tif").band(),
         "wind": raster.read(config.OUT / "pred_xg_w.tif").band()}
    inz = valid & (zone != "")
    pcal = {t: calibrate(p[t], inz, config.DERIVED / f"{t}_hull_existing.tif", t) for t in p}
    km2 = (b.grid.res / 1000.0) ** 2
    frames = {}
    for t in ("solar", "wind"):
        share = sum(np.nan_to_num(raster.read(V / f"{l}.tif").band()) for l in LAND[t])
        elig = np.clip(share, 0, 1) * (np.nan_to_num(slope, nan=90) < SLOPE_MAX[t]) * ~protected * km2
        ok = valid & (zone != "") & np.isfinite(cf[t]) & (elig > 0)
        frames[t] = pd.DataFrame({"zone": zone[ok], "nuts2": nuts2[ok], "km2": elig[ok], "cf": cf[t][ok],
                                  "p": np.nan_to_num(p[t][ok], nan=0.0), "pcal": pcal[t][ok]})
        f = frames[t]
        print(f"  {t}: eligible {f.km2.sum():,.0f} km² → technical potential "
              f"{f.km2.sum() * DENSITY[t] / 1000:,.0f} GW; mean CF {np.average(f.cf, weights=f.km2):.3f}")
    return frames


def calibrate(p, inz, presence_tif, t):
    """Turn the GBM score (trained with ~1 background point per plant) into a probability that a
    1 km cell got a plant in 2017–2025: shift the score's log-odds by one constant so that the
    probabilities over all Italian cells add up to the number of cells that did get one."""
    pres = np.nan_to_num(raster.read(presence_tif).band()) > 0
    n = int((pres & inz).sum())
    q = np.clip(np.nan_to_num(p[inz], nan=0.0), 1e-4, 1 - 1e-4)
    lo, hi, lp = -30.0, 5.0, np.log(q / (1 - q))
    for _ in range(100):
        d = (lo + hi) / 2
        lo, hi = (d, hi) if (1 / (1 + np.exp(-(lp + d)))).sum() < n else (lo, d)
    out = np.zeros(p.shape, dtype="float64")
    out[inz] = 1 / (1 + np.exp(-(lp + d)))
    print(f"  {t}: calibrated to {n:,} plant cells of {inz.sum():,} (log-odds shift {d:.2f}, "
          f"mean probability {out[inz].mean():.4f})")
    return out


def classes(f, t):
    """Quantile classes of CF per zone: capacity (technical, siting share) and mean CF."""
    rows = []
    for z, g in f.groupby("zone"):
        q = pd.qcut(g.cf.rank(method="first"), N_CLASSES, labels=False) if len(g) >= N_CLASSES \
            else pd.Series(0, index=g.index)
        for c, h in g.groupby(q):
            rows.append(dict(zone=z, cls=int(c) + 1, tech_mw=h.km2.sum() * DENSITY[t],
                             cf=np.average(h.cf, weights=h.km2),
                             siting_w=(h.p * h.km2).sum(),
                             weighted_mw=(h.pcal * h.km2).sum() * DENSITY[t],
                             cf_existing=np.average(h.cf, weights=h.p * h.km2 + 1e-12)))
    df = pd.DataFrame(rows)
    df["siting_share"] = df.siting_w / df.siting_w.sum()
    return df


# ── MACRO JSON pieces (structure copied from MacroEnergyExamples electricity_3zone) ──
def vre(id_, zone, avail_header, inv, fom, vom, existing, max_cap, can_expand=True, can_retire=False):
    return {"id": id_, "edges": {"edge": {
        "can_retire": can_retire, "max_capacity": max_cap, "can_expand": can_expand,
        "constraints": {"CapacityConstraint": True} | ({"MaxCapacityConstraint": True} if max_cap >= 0 else {}),
        "min_capacity": 0, "commodity": "Electricity", "fixed_om_cost": fom,
        "end_vertex": f"elec_{zone}", "investment_cost": inv, "variable_om_cost": vom,
        "capacity_size": 1,
        "availability": {"timeseries": {"header": avail_header, "path": "system/vre_availability.csv"}},
        "existing_capacity": existing}}}


def limit(scenario, r, t):
    """New-build limit (MW) of one zone × resource class."""
    if scenario == "technical":                     # Tröndle-type technical potential
        return float(r.tech_mw)
    if scenario == "technical_social":              # × usable share (Tröndle 'technical-social')
        return float(r.tech_mw) * SOCIAL_SHARE
    if scenario == "siting_weighted":               # each cell × calibrated probability of a plant
        return float(r.weighted_mw)
    mult = {"siting": 1.0, "siting_x2": 2.0}[scenario]   # national budget shared out by score × land
    return float(r.siting_share) * BUDGET_GW[t] * 1000 * mult


def build(scenario, hrs, cl, outdir):
    case = outdir / scenario
    (case / "system").mkdir(parents=True, exist_ok=True)
    (case / "assets").mkdir(exist_ok=True)
    (case / "settings").mkdir(exist_ok=True)
    avail, vre_inst = {}, []

    for t in ("solar", "wind"):
        c = cl[t]
        for z in ZONES:
            # existing fleet: one asset per zone at the p-weighted CF (where plants are)
            cz = c[c.zone == z]
            cf_ex = float(np.average(cz.cf_existing, weights=cz.siting_w + 1e-12)) if len(cz) else 0.15
            h = f"{z}_{t}_existing"
            avail[h] = np.clip(hrs[(t, z)] * cf_ex, 0, 1)
            vre_inst.append(vre(h, z, h, 0, COST[t]["fom"], COST[t]["vom"], EXISTING[t][z], -1,
                                can_expand=False, can_retire=False))
            for _, r in cz.iterrows():
                h = f"{z}_{t}_c{r.cls}"
                avail[h] = np.clip(hrs[(t, z)] * r.cf, 0, 1)
                cap = round(limit(scenario, r, t), 1)
                vre_inst.append(vre(h, z, h, COST[t]["inv"], COST[t]["fom"], COST[t]["vom"], 0, cap))
    for z in ZONES:
        h = f"{z}_hydro"
        avail[h] = np.full(8760, HYDRO_CF)
        vre_inst.append(vre(h, z, h, 0, 0, 0, EXISTING["hydro"][z], -1, can_expand=False))
    avail["NORD_imports"] = np.full(8760, 0.9)
    vre_inst.append(vre("NORD_imports", "NORD", "NORD_imports", 0, 0, IMPORT_PRICE, IMPORT_MW, -1,
                        can_expand=False))

    vre_json = {"VRE": {"type": "VRE", "global_data": {
        "transforms": {"timedata": "Electricity"},
        "edges": {"edge": {"unidirectional": True, "has_capacity": True, "commodity": "Electricity"}}},
        "instance_data": vre_inst}}

    cc = COST["ccgt"]
    thermal = {"ThermalPower": {"type": "ThermalPower", "global_data": {
        "transforms": {"constraints": {"BalanceConstraint": True}},
        "edges": {"co2_edge": {"unidirectional": True, "has_capacity": False},
                  "elec_edge": {"unidirectional": True, "has_capacity": True},
                  "fuel_edge": {"unidirectional": True, "has_capacity": False}}},
        "instance_data": [{
            "id": f"{z}_gas_ccgt",
            "transforms": {"timedata": "NaturalGas", "fuel_consumption": cc["heat_rate"],
                           "emission_rate": cc["co2"]},
            "edges": {"co2_edge": {"end_vertex": "co2_sink_IT", "commodity": "CO2"},
                      "elec_edge": {"can_retire": True, "max_capacity": -1, "can_expand": True,
                                    "constraints": {"CapacityConstraint": True},
                                    "min_capacity": 0, "commodity": "Electricity",
                                    "fixed_om_cost": cc["fom"], "uc": False,
                                    "end_vertex": f"elec_{z}", "investment_cost": cc["inv"],
                                    "variable_om_cost": cc["vom"], "capacity_size": 1,
                                    "availability": [1], "existing_capacity": EXISTING["gas"][z]},
                      "fuel_edge": {"start_vertex": "IT_NG", "commodity": "NaturalGas"}}}
            for z in ZONES]}}

    bp, be = COST["batt_power"], COST["batt_energy"]
    storage = {"elec_stor": {"type": "Battery", "global_data": {
        "storage": {"commodity": "Electricity"},
        "edges": {"discharge_edge": {"unidirectional": True, "commodity": "Electricity"},
                  "charge_edge": {"unidirectional": True, "commodity": "Electricity"}}},
        "instance_data": [{
            "id": f"{z}_battery",
            "storage": {"min_storage_level": 0, "can_retire": True, "max_capacity": -1,
                        "can_expand": True,
                        "constraints": {"StorageCapacityConstraint": True,
                                        "StorageMaxDurationConstraint": True,
                                        "StorageSymmetricCapacityConstraint": True,
                                        "BalanceConstraint": True,
                                        "StorageMinDurationConstraint": True},
                        "max_duration": 10, "min_capacity": 0, "fixed_om_cost": be["fom"],
                        "long_duration": False, "max_storage_level": 1, "charge_discharge_ratio": 1,
                        "investment_cost": be["inv"], "loss_fraction": 0, "capacity_size": 1,
                        "min_duration": 1, "existing_capacity": 0},
            "edges": {"discharge_edge": {"can_retire": True, "max_capacity": -1, "can_expand": True,
                                         "constraints": {"StorageDischargeLimitConstraint": True,
                                                         "CapacityConstraint": True},
                                         "min_capacity": 0, "fixed_om_cost": bp["fom"],
                                         "end_vertex": f"elec_{z}", "investment_cost": bp["inv"],
                                         "variable_om_cost": 0.15, "has_capacity": True,
                                         "efficiency": 0.92, "capacity_size": 1, "existing_capacity": 0},
                      "charge_edge": {"can_retire": False, "max_capacity": 0, "can_expand": False,
                                      "constraints": {}, "start_vertex": f"elec_{z}", "min_capacity": 0,
                                      "fixed_om_cost": 0, "investment_cost": 0, "variable_om_cost": 0.15,
                                      "has_capacity": False, "efficiency": 0.92, "capacity_size": 1,
                                      "existing_capacity": 0}}}
            for z in ZONES]}}

    transmission = {"transmission": {"type": "TransmissionLink", "global_data": {
        "transforms": {},
        "edges": {"transmission_edge": {"unidirectional": False, "has_capacity": True,
                                        "commodity": "Electricity"}}},
        "instance_data": [{
            "id": f"{a}_to_{b_}",
            "edges": {"transmission_edge": {
                "can_retire": False,
                "constraints": {"CapacityConstraint": True} | (
                    {"MaxCapacityConstraint": True} if LINK_MAX_NEW >= 0 else {}),
                "start_vertex": f"elec_{a}", "end_vertex": f"elec_{b_}",
                "loss_fraction": loss, "can_expand": True,
                "max_capacity": ex + LINK_MAX_NEW if LINK_MAX_NEW >= 0 else -1,
                "existing_capacity": ex, "investment_cost": inv}}}
            for a, b_, ex, inv, loss in LINKS]}}

    for name, obj in (("vre", vre_json), ("thermal", thermal), ("storage", storage),
                      ("transmission", transmission)):
        (case / "assets" / f"{name}.json").write_text(json.dumps(obj, indent=1))

    # nodes, demand, prices, CO2
    nodes = {"nodes": [
        {"type": "Electricity",
         "global_data": {"constraints": {"MaxNonServedDemandConstraint": True,
                                         "MaxNonServedDemandPerSegmentConstraint": True,
                                         "BalanceConstraint": True},
                         "max_nsd": [1, 0.04, 0.024, 0.003], "time_interval": "Electricity",
                         "price_nsd": [5000, 4500, 2750, 1000]},
         "instance_data": [{"id": f"elec_{z}", "demand": {"timeseries": {
             "header": f"elec_demand_{z}", "path": "system/demand.csv"}}} for z in ZONES]},
        {"type": "NaturalGas", "global_data": {"time_interval": "NaturalGas"},
         "instance_data": [{"id": "IT_NG", "supply": {"segment1": {"price": {"timeseries": {
             "header": "IT_NG", "path": "system/fuel_prices.csv"}}}}}]},
        {"type": "CO2",
         "global_data": {"time_interval": "CO2",
                         "price_unmet_policy": {"CO2CapConstraint": CO2_PRICE},
                         "constraints": {"BalanceConstraint": False}},
         "instance_data": [{"id": "co2_sink_IT", "constraints": {"CO2CapConstraint": True},
                            "rhs_policy": {"CO2CapConstraint": 0}}]}]}
    (case / "system" / "nodes.json").write_text(json.dumps(nodes, indent=1))
    (case / "system" / "commodities.json").write_text(json.dumps(
        {"commodities": ["Electricity", "NaturalGas", "CO2"]}, indent=1))

    demand = pd.DataFrame({f"elec_demand_{z}": hrs[("load", z)] for z in ZONES})
    prices = pd.DataFrame({"IT_NG": np.full(8760, GAS_PRICE)})
    avail = pd.DataFrame(avail)
    weeks, pmap = rep_weeks(demand, avail)
    hours = (np.concatenate([np.arange(w * 168, (w + 1) * 168) for w in weeks]) if pmap is not None
             else np.arange(8760))
    for df, fn in ((demand, "demand.csv"), (prices, "fuel_prices.csv"), (avail, "vre_availability.csv")):
        df.iloc[hours].round(5).to_csv(case / "system" / fn, index=False)
    td = {"HoursPerTimeStep": {"NaturalGas": 1, "Electricity": 1, "CO2": 1},
          "NumberOfSubperiods": len(weeks),
          "HoursPerSubperiod": {"NaturalGas": 168, "Electricity": 168, "CO2": 168},
          "TotalHoursModeled": 8760}
    if len(weeks) < 52:
        pmap.to_csv(case / "system" / "Period_map.csv", index=False)
        td["SubPeriodMap"] = {"path": "system/Period_map.csv"}
    (case / "system" / "time_data.json").write_text(json.dumps(td, indent=1))

    (case / "system_data.json").write_text(json.dumps({"case": [{
        "commodities": {"path": "system/commodities.json"},
        "locations": {"path": "system/locations.json"},
        "settings": {"path": "settings/macro_settings.json"},
        "assets": {"path": "assets"},
        "time_data": {"path": "system/time_data.json"},
        "nodes": {"path": "system/nodes.json"}}],
        "settings": {"path": "settings/case_settings.json"}}, indent=1))
    (case / "settings" / "macro_settings.json").write_text(json.dumps(
        {"ConstraintScaling": True, "OutputLayout": "long"}, indent=1))
    (case / "settings" / "case_settings.json").write_text(json.dumps(
        {"SolutionAlgorithm": "Monolithic"}, indent=1))
    return case


def rep_weeks(demand, avail):
    """Representative weeks: k-means on weekly profiles, medoid week per cluster."""
    n = 52
    if REP_WEEKS >= n:
        return list(range(n)), None
    from sklearn.cluster import KMeans
    X = pd.concat([demand / demand.max(), avail.filter(regex="_(solar|wind)_existing$")], axis=1)
    W = np.stack([X.iloc[w * 168:(w + 1) * 168].to_numpy().ravel() for w in range(n)])
    km = KMeans(REP_WEEKS, n_init=20, random_state=config.SEED).fit(W)
    reps = []
    for k in range(REP_WEEKS):
        members = np.where(km.labels_ == k)[0]
        d = ((W[members] - km.cluster_centers_[k]) ** 2).sum(1)
        reps.append(int(members[np.argmin(d)]))
    order = sorted(range(REP_WEEKS), key=lambda k: reps[k])
    weeks = [reps[k] for k in order]
    pos = {k: i for i, k in enumerate(order)}
    pmap = pd.DataFrame({"Period_Index": np.arange(1, n + 1),
                         "Rep_Period": [reps[km.labels_[w]] + 1 for w in range(n)],
                         "Rep_Period_Index": [pos[km.labels_[w]] + 1 for w in range(n)]})
    return weeks, pmap


def run():
    config.ensure_dirs()
    if not OPSD.exists():
        raise SystemExit("OPSD time series missing — run `bash python/run_macro.sh prepare` on the login node")
    for t in ("s", "w"):
        if not (config.OUT / f"pred_xg_{t}.tif").exists():
            raise SystemExit(f"{config.OUT / f'pred_xg_{t}.tif'} missing — run the siting pipeline first")
    hrs = hourly()
    fr = cells()
    cl = {t: classes(fr[t], t) for t in ("solar", "wind")}
    OUT.mkdir(parents=True, exist_ok=True)
    pd.concat([cl[t].assign(tech=t) for t in cl]).to_csv(OUT / "resource_classes.csv", index=False)
    meta = dict(run=RUN, scenarios=SCENARIOS, social_share=SOCIAL_SHARE, link_max_new_mw=LINK_MAX_NEW,
                links=LINKS, year=YEAR, classes=N_CLASSES, rep_weeks=REP_WEEKS, demand_scale=DEMAND_SCALE,
                co2_price=CO2_PRICE, gas_price=GAS_PRICE, budget_gw=BUDGET_GW,
                demand_twh=float(sum(hrs[("load", z)].sum() for z in ZONES) / 1e6))
    (OUT / "build_info.json").write_text(json.dumps(meta, indent=1))
    print(f"  demand {meta['demand_twh']:.0f} TWh/yr")
    bad = [s for s in SCENARIOS if s not in ALL_SCENARIOS]
    if bad:
        raise SystemExit(f"ES_MACRO_SCENARIOS: unknown {bad}; choose from {ALL_SCENARIOS}")
    av = []
    for t in cl:
        for sc in SCENARIOS:
            c = cl[t].assign(mw=[limit(sc, r, t) for _, r in cl[t].iterrows()])
            av.append(c.groupby("zone").mw.sum().div(1000).rename((t, sc)))
    av = pd.concat(av, axis=1).T
    av["Italy"] = av.sum(axis=1)
    av.round(1).to_csv(OUT / "availability_by_scenario.csv")
    print("\n  New-build limits by scenario (GW):\n" + av.round(1).to_string())
    for sc in SCENARIOS:
        print(f"  built {build(sc, hrs, cl, OUT).relative_to(config.ROOT)}")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "fetch":
        fetch()
    else:
        run()
