# Solve one MACRO case with HiGHS:  julia --project=python/macro_italy/julia run_case.jl <case_dir>
using MacroEnergy
using HiGHS

case = abspath(ARGS[1])
threads = parse(Int, get(ENV, "ES_N_JOBS", "1"))
@info "Solving $case with HiGHS (ipm, $threads threads)"
t0 = time()
(c, solution) = run_case(case;
    optimizer = HiGHS.Optimizer,
    optimizer_attributes = ("solver" => "ipm", "run_crossover" => "off",
                            "ipm_optimality_tolerance" => 1e-3, "threads" => threads))
@info "Done in $(round((time() - t0) / 60, digits = 1)) min"
