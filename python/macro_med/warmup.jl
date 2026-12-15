# Install and precompile, once, the Julia packages macro-med's run.jl uses, so the solve jobs
# can then run in parallel offline (JULIA_PKG_OFFLINE=true) without racing to install the same
# packages into ~/.julia. Same packages as run.jl: MacroEnergy (from MACROENERGY_PATH), JSON,
# MacroEnergySolvers, Gurobi.
#
# It also repairs package folders left half-copied by jobs that installed into ~/.julia at the
# same time: Pkg treats a folder that exists as installed, so `instantiate` never fixes them, and
# loading then fails with "Package X is required but does not seem to be installed".
#
#     julia python/macro_med/warmup.jl <project folder>
using Pkg
# no automatic precompile on add: compile once below, after any damaged folders are repaired
ENV["JULIA_PKG_PRECOMPILE_AUTO"] = "0"
proj = length(ARGS) >= 1 ? ARGS[1] : joinpath(pwd(), "julia_warmup")
mkpath(proj)
Pkg.activate(proj)
path = get(ENV, "MACROENERGY_PATH", "")
isempty(path) && error("MACROENERGY_PATH is not set")
Pkg.develop(PackageSpec(path=path))
Pkg.add(["JSON", "MacroEnergySolvers", "Gurobi"])

"Install folders of this project's packages whose entry file src/<Name>.jl is missing."
function damaged()
    bad = String[]
    for (_, info) in Pkg.dependencies()
        (info.is_tracking_path || info.source === nothing) && continue
        isdir(info.source) || continue
        isfile(joinpath(info.source, "src", info.name * ".jl")) || push!(bad, info.source)
    end
    return bad
end

for round in 1:2
    bad = damaged()
    isempty(bad) && break
    @warn "Reinstalling $(length(bad)) damaged package folder(s)" bad
    foreach(b -> rm(b; recursive=true, force=true), bad)
    Pkg.instantiate()
end
isempty(damaged()) || error("package folders still damaged after reinstalling: $(damaged())")

Pkg.instantiate()
Pkg.precompile()
@eval using MacroEnergy          # fails here, not in five solve jobs, if anything is still wrong
@info "Julia packages ready in ~/.julia (project $proj)"
