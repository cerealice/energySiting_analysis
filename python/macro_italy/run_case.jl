# Solve one MACRO case:  julia --project=python/macro_italy/julia run_case.jl <case_dir>
#
# Solver: ES_MACRO_SOLVER=gurobi (default; needs a Gurobi licence reachable from the compute node:
# a cluster/floating licence via GRB_LICENSE_FILE, or a WLS licence with internet) or highs.
# If Gurobi cannot load or finds no licence, the case falls back to HiGHS with a warning.
#
# Full-year cases are large LPs: an interior-point (barrier) method can stop just short of the
# optimum. Attempt 1 is barrier without crossover (fast); if it does not end optimal, attempt 2
# reruns with crossover, which turns the near-optimal point into an exact optimum.
# ES_MACRO_CROSSOVER=on skips attempt 1.
using MacroEnergy

using HiGHS
SOLVER = lowercase(get(ENV, "ES_MACRO_SOLVER", "gurobi"))
if SOLVER == "gurobi"
    try
        @eval using Gurobi
        Base.invokelatest(() -> Gurobi.Env())          # fails here without a licence
    catch e
        @warn "Gurobi unavailable ($(sprint(showerror, e))) — falling back to HiGHS"
        global SOLVER = "highs"
    end
end

case = abspath(ARGS[1])
threads = parse(Int, get(ENV, "ES_N_JOBS", "1"))
tol = parse(Float64, get(ENV, "ES_MACRO_IPM_TOL", "1e-4"))

function attempt(crossover::Bool)
    if SOLVER == "gurobi"
        opt = Base.invokelatest(() -> Gurobi.Optimizer)
        attrs = ("Method" => 2, "Crossover" => crossover ? -1 : 0, "BarConvTol" => min(tol, 1e-6),
                 "Threads" => threads)
    else
        opt = HiGHS.Optimizer
        attrs = ("solver" => "ipm", "run_crossover" => crossover ? "on" : "off",
                 "ipm_optimality_tolerance" => tol, "primal_feasibility_tolerance" => 1e-6,
                 "dual_feasibility_tolerance" => 1e-6, "threads" => threads)
    end
    run_case(case; optimizer = opt, optimizer_attributes = attrs)
end

plan = get(ENV, "ES_MACRO_CROSSOVER", "") == "on" ? [true] : [false, true]
ok = false
for crossover in plan
    label = "$(SOLVER) barrier" * (crossover ? " + crossover" : ", no crossover")
    @info "Solving $case with $label ($threads threads)"
    t0 = time()
    try
        Base.invokelatest(attempt, crossover)
        global ok = true
        @info "Optimal ($label) in $(round((time() - t0) / 60, digits = 1)) min"
        break
    catch e
        @warn "Attempt '$label' did not end optimal after $(round((time() - t0) / 60, digits = 1)) min" exception = (e, catch_backtrace())
    end
end
ok || exit(1)
