# MACRO Italy: technical availability vs realised siting (preliminary)

A deliberately small MacroEnergy.jl capacity-expansion model of the Italian power
system, used to ask one question: **how much does the plan change if new solar and
wind can only go where plants are actually built, instead of anywhere technically
available?**

```bash
bash python/run_macro.sh prepare   # login node: Julia, MacroEnergy.jl, HiGHS, OPSD data, build cases
bash python/run_macro.sh submit    # batch job: solve 3 cases + summary
bash python/run_macro.sh summary   # print derived/macro_italy/summary.csv again
```

## Scenarios (only the new-build limits of solar and wind differ)

| case | new solar / wind allowed per zone and resource class |
|---|---|
| `technical` | eligible land × power density (Tröndle et al. 2019 rules: PV on farmland, grass/shrub, bare land with slope < 10°; wind also on forest, slope < 20°; Natura 2000 excluded; 80 MW/km² PV, 8 MW/km² wind). In practice unbounded. |
| `siting` | national budget (59 GW solar, 17 GW wind over the 2019 fleet, i.e. PNIEC-scale to 2030) shared out in proportion to Σ (GBM siting probability × eligible km²) |
| `siting_x2` | as `siting` with twice the budget |

Each zone has `ES_MACRO_CLASSES` (4) resource classes per technology: quantile bins of the
1 km capacity factor (Global Solar Atlas PVOUT/8760; Global Wind Atlas IEC-II CF).
Hourly availability = the zone's 2019 generation shape (OPSD/ENTSO-E) rescaled to the
class mean CF.

## Fixed assumptions (all approximate; change in `build_case.py`)

- Nodes: the six 2019 market zones NORD, CNOR, CSUD, SUD, SICI, SARD (NUTS-2 mapped to zones).
- Demand: 2019 zonal load (OPSD), × `ES_MACRO_DEMAND_SCALE` (1.0).
- 2019 fleet by zone (Terna statistics, rounded): solar 21 GW, wind 10.6 GW, gas 46 GW,
  hydro 22 GW at a flat 24 % capacity factor; 8 GW of imports into NORD at 70 €/MWh.
- Gas 35 €/MWh_th, carbon price 100 €/t (CO2 cap of 0 with a 100 €/t penalty).
- New CCGT, batteries (1–10 h) and inter-zonal links can be built; existing link limits
  roughly as Terna's (NORD–CNOR 4 GW, CNOR–CSUD 2.8, CSUD–SUD 5, SUD–SICI 1.1,
  CSUD–SARD 0.9, CNOR–SARD 0.3).
- Annualised 2030 costs at 7 %: PV 42.9 k€/MW-yr + 10 k€ FOM; onshore wind 111.5 k€ + 30 k€;
  CCGT 72.5 k€ + 20 k€; battery 16.5 k€/MW + 22 k€/MWh.
- 12 representative weeks (k-means, `ES_MACRO_WEEKS=52` for the full year); linear
  (no unit commitment); HiGHS interior point.

These are placeholders for a first number, not a calibrated Italian model.

## Solver: Gurobi by default, HiGHS as fallback

```bash
# As in macro-med: run_macro.sh installs Gurobi.jl with Gurobi_jll pinned to 12.0.3 (the
# cluster's licence is for Gurobi 12) and loads `module load gurobi` in the job, which sets
# GRB_LICENSE_FILE. The licence is only checked inside the job (it may not serve login nodes).
bash python/run_macro.sh prepare   # installs Gurobi.jl, checks the licence
bash python/run_macro.sh submit
# without a licence: ES_MACRO_SOLVER=highs ES_MACRO_CROSSOVER=on bash python/run_macro.sh submit
```

Gurobi.jl brings the solver library itself; only the licence is needed. If the job's compute
node cannot get a licence, each case falls back to HiGHS with a warning in its log. A free academic
*named-user* licence is tied to one machine and will not work on compute nodes; use the
cluster's licence, or an academic WLS licence (needs internet from the compute node).
