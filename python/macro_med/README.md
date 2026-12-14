# Siting limits in macro-med

macro-med (witch-team/macro-med) is included as a git submodule in `external/macro-med`,
pinned to a commit of its `capacity-reserve-margin` branch (`main` plus `cut_case.py`). It builds MacroEnergy.jl cases from a PyPSA-Eur
prebuild and, with `SpatialResolution: "italy"`, models Italy as 21 NUTS2 nodes and the
rest of Europe one node per country, so imports come out of the optimisation.

The plan is to replace macro-med's new-build limits for Italian utility solar and onshore
wind with the four rules from `python/macro_italy` (technical, technical_social,
siting_weighted, siting), aggregated to NUTS2 × resource class.

## Running

```bash
bash python/run_macro_med.sh prepare   # login node
bash python/run_macro_med.sh submit
bash python/run_macro_med.sh summary
```

See PLAN.md for what each step does and the choices behind it.

## Getting the submodule (cluster)

macro-med is private: clone it with the same SSH key you use for macro-med itself.

```bash
cd /work/cmcc/$USER/AI4E          # this repository
git pull
git submodule update --init external/macro-med
cd external/macro-med && pixi install
```

`git clone --recurse-submodules` does the same for a fresh clone. On a machine that
uses HTTPS for GitHub, point the submodule there once:

```bash
git config submodule.external/macro-med.url https://github.com/witch-team/macro-med.git
git submodule update --init external/macro-med
```

macro-med's own setup still applies (see `external/macro-med/README.md`): Julia 1.12.4,
the witch-team MacroEnergy.jl fork on `develop` in `MACROENERGY_PATH`, Gurobi via
`module load gurobi`, and the shared prebuilds in `/work/cmcc/fp01525/prebuilt_pypsa_models/`.

## Updating the pinned macro-med

```bash
cd external/macro-med && git fetch && git checkout <commit or origin/main>
cd ../.. && git add external/macro-med && git commit -m "Bump macro-med"
```

Changes we need inside macro-med go on a branch there (and a pull request to witch-team),
never as uncommitted edits in the submodule.
