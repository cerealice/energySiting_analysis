# Install and precompile, once, the Julia packages macro-med's run.jl uses, so the solve jobs
# can then run in parallel offline (JULIA_PKG_OFFLINE=true) without racing to install the same
# packages into ~/.julia. Same packages as run.jl: MacroEnergy (from MACROENERGY_PATH), JSON,
# MacroEnergySolvers, Gurobi.
#
#     julia python/macro_med/warmup.jl <project folder>
using Pkg
proj = length(ARGS) >= 1 ? ARGS[1] : joinpath(pwd(), "julia_warmup")
mkpath(proj)
Pkg.activate(proj)
path = get(ENV, "MACROENERGY_PATH", "")
isempty(path) && error("MACROENERGY_PATH is not set")
Pkg.develop(PackageSpec(path=path))
Pkg.add(["JSON", "MacroEnergySolvers", "Gurobi"])
Pkg.instantiate()
Pkg.precompile()
@info "Julia packages ready in ~/.julia (project $proj)"
