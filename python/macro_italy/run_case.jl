# Solve one MACRO case with HiGHS:  julia --project=python/macro_italy/julia run_case.jl <case_dir>
#
# Full-year cases are large LPs: the interior-point method can stall just short of the
# optimum ("kHighsModelStatusUnknown", primal feasible, dual infeasible). Attempt 1 is
# interior point without crossover (fast); if it does not end optimal, attempt 2 reruns
# with crossover, which turns the near-optimal point into an exact optimum.
using MacroEnergy
using HiGHS

case = abspath(ARGS[1])
threads = parse(Int, get(ENV, "ES_N_JOBS", "1"))
tol = parse(Float64, get(ENV, "ES_MACRO_IPM_TOL", "1e-4"))
attempts = [("ipm, no crossover", "off"), ("ipm + crossover", "on")]
if get(ENV, "ES_MACRO_CROSSOVER", "") == "on"
    attempts = attempts[2:2]
end
ok = false
for (label, crossover) in attempts
    @info "Solving $case with HiGHS ($label, tol $tol, $threads threads)"
    t0 = time()
    try
        run_case(case;
            optimizer = HiGHS.Optimizer,
            optimizer_attributes = ("solver" => "ipm", "run_crossover" => crossover,
                                    "ipm_optimality_tolerance" => tol,
                                    "primal_feasibility_tolerance" => 1e-6,
                                    "dual_feasibility_tolerance" => 1e-6,
                                    "threads" => threads))
        global ok = true
        @info "Optimal ($label) in $(round((time() - t0) / 60, digits = 1)) min"
        break
    catch e
        @warn "Attempt '$label' did not end optimal after $(round((time() - t0) / 60, digits = 1)) min" exception = (e, catch_backtrace())
    end
end
ok || exit(1)
