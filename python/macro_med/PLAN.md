# Plan: siting limits in macro-med (Italy at NUTS2)

Goal: rerun the four land-limit scenarios from `python/macro_italy` (technical,
technical_social, siting_weighted, siting) in macro-med, with Italy at its 21 NUTS2
regions and the rest of Europe one node per country. Imports then come from the
optimisation instead of a fixed 8 GW link.

Everything below was read from macro-med `main` at the pinned commit (53679ef).

## What macro-med already does

- **Italy at NUTS2.** `SpatialResolution: "italy"` uses the prebuild
  `pypsa-macro-eu-italy-nuts0` (PyPSA-Eur with `administrative: {level: 0, IT: 2}`).
  Italian buses are named by NUTS2 code (`ITC1` … `ITG2`), the same 21 codes our
  pipeline uses. Existing wind and solar come from IRENA refined with Terna 2025 per
  region (`ExistingVRESource: irena`), hydro from Terna (`ExistingHydroSource: terna`).
- **One resource class per region.** The Italy prebuild sets `resource_classes: 1` for
  every renewable, so each region has one `solar_utility`, one `solar_hsat`, one
  `solar_rooftop` and one `onwind` asset, each with a PyPSA-Eur `p_nom_max`. Our
  four capacity-factor classes are not needed: the limit is per region.
- **A ready-made pattern for our limit.** `src/vre_net_additions_cap.py`
  (`VRENetAdditionsCap`) tags a country's solar or wind generators and writes a grouped
  `MaxNewCapacityConstraint` into `system_data.json`. That is exactly the shape of our
  limit (new build, per place, per technology group), only per country instead of per
  NUTS2 region. `src/vre.py`'s `expansion_limit` is the other hook, but it caps total
  capacity per technology and can't group `solar_utility` with `solar_hsat`.
- **MacroEnergy.jl `develop`.** macro-med's `run.jl` loads the witch-team
  MacroEnergy.jl fork on `develop` from `MACROENERGY_PATH`, never the registered
  release. These runs use that; `python/macro_italy` keeps the registered 0.3.0.

## Step 1: limits per NUTS2 region (this repository)

New script `python/macro_med/siting_limits.py`, reusing `cells()` and `calibrate()`
from `python/macro_italy/build_case.py`:

- Sum each 1 km cell's new-build potential by NUTS2 region instead of by zone × class.
- Same four rules: technical (eligible km² × 80 or 8 MW/km²), technical_social (× 0.1),
  siting_weighted (× calibrated probability), siting (national budget shared by
  score × eligible land).
- Write `derived/macro_med/limits/<scenario>.csv` with columns `node, solar, wind`
  (MW of new build) and a summary table and map for the deck.

## Step 2: the new option in macro-med (branch, then pull request)

On a branch `siting-cap` in macro-med, add `src/siting_new_capacity_cap.py`, modelled on
`vre_net_additions_cap.py` and called next to it in `build_model.py`:

```yaml
SitingNewCapacityCap:
  file: /path/to/derived/macro_med/limits/siting.csv   # node, solar, wind (MW new build)
  groups:
    solar: [solar_utility, solar_hsat]   # rooftop keeps its own potential
    wind: [onwind]
```

For each period it tags the named generators at each listed node and writes one grouped
`MaxNewCapacityConstraint` per node and group. Nodes not in the file, including every
other country, keep macro-med's defaults. PyPSA-Eur's `p_nom_max` still applies on top,
so the binding limit is the smaller of the two. About 80 lines plus a check that every
node in the file exists in the case.

The submodule then points at that branch until the pull request is merged.

## Step 3: a slim electricity-only config (this repository)

`python/macro_med/configs/italy_siting.yaml`, merged onto macro-med's defaults, one
per scenario through `SitingNewCapacityCap.file`:

```yaml
PyPSAFiles: /work/cmcc/fp01525/prebuilt_pypsa_models/pypsa-macro-eu-italy-nuts0
SpatialResolution: italy
ModelYears: [2030]
WeatherYear: 2009            # must exist as yr2009/ in the prebuild
AllSectors: false
Heating: false
ElectricVehicles: false
IndustryDemandGenerator: false
HeatDemandGenerator: false
TransportDemandGenerator: false
ExistingVRESource: irena
ExistingHydroSource: terna
TernaProjects: committed
TYNDPExpansionProjects: real
CO2Price: 100
```

Then a baseline case with no `SitingNewCapacityCap` at all: PyPSA-Eur's own technical
potential, which is what macro-med users get today.

## Step 4: running (this repository)

`python/run_macro_med.sh`, same modes as `run_macro.sh`:

- `prepare`: `git submodule update --init`, `pixi install` in `external/macro-med`,
  checks that `MACROENERGY_PATH` is set and its checkout is on `develop`, then
  `siting_limits.py`.
- `build`: `pixi run python build_model.py <config>` once per scenario, from
  `external/macro-med`, cases in `derived/macro_med/<scenario>/`.
- `submit`: one LSF job per case with macro-med's `jobscript.sh` settings
  (`module load gurobi julia/1.12.4`, `julia run.jl` in the case folder).
- `summary`: cost, CO2, Italian new capacity by region, imports by border.

Size: about 55 electricity nodes × 8,760 h. If a full year is too slow, use macro-med's
time-domain reduction (`prepare_tdr.py`, 8 to 12 weeks) or its Benders option.

## Decisions before building

1. **Budget for `siting`.** macro-med's existing fleet is Terna 2025, not 2019, so the
   budget should be PNIEC 2030 minus the 2025 fleet, and only the utility-scale share of
   solar, since rooftop stays separate.
2. **Weather year.** Which `yr<YYYY>/` folders the Italy prebuild has (`ls` on the
   cluster). The e2-mip templates use 2009.
3. **Imports.** macro-med's island-case notes measure 91 TWh net imports into Italy in
   one 2030 run, against 47 TWh observed in 2025. If that holds here, imports may soak up
   part of the siting effect, so the summary should report them per scenario.

## Later: weather uncertainty

Investments shared across weighted operating periods from several weather years give a
two-stage stochastic problem without new MACRO code. `scripts_for_cluster_runs/
weather_year_cases.py` already loops weather years, and Benders keeps the size
manageable.
