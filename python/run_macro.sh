#!/bin/bash
# ═════════════════════════════════════════════════════════════════════════════
#  run_macro.sh — MACRO (MacroEnergy.jl) Italy: technical availability vs realised siting
#
#  Needs the siting pipeline's outputs (derived/py/pred_xg_s.tif, pred_xg_w.tif and the
#  1 km layers in data/processed_data/variables). From the repository root:
#
#      bash python/run_macro.sh prepare   # LOGIN node: Julia + MacroEnergy + HiGHS, OPSD data, build cases
#      bash python/run_macro.sh submit    # batch job: solve the three cases, then summarise
#      bash python/run_macro.sh local     # solve here (small cases / testing)
#      bash python/run_macro.sh summary   # print the summary of finished runs
#
#  Settings (export before running):
#      ES_MACRO_RUN     output folder under derived/macro_italy/ (default v2)
#      ES_MACRO_WEEKS   52 = full year (default); fewer = representative weeks
#      ES_MACRO_SCENARIOS  technical,technical_social,siting_weighted,siting (default; also siting_x2)
#      ES_MACRO_LINK_MAX_GW  new capacity per inter-zonal link (3; -1 = no cap)
#      ES_MACRO_SOLVER  gurobi (default; needs a licence) or highs; ES_MACRO_CROSSOVER=on skips the no-crossover attempt
#      ES_MACRO_CO2_PRICE (€/t, 100)  ES_MACRO_GAS_PRICE (€/MWh_th, 35)
#      ES_MACRO_SOLAR_GW / ES_MACRO_WIND_GW   new-build budget of the siting cases (59 / 17)
#      JULIA_MODULE     module providing julia, if the cluster has one (e.g. "julia/1.11")
#      CONDA_ENV / ENV_DIR / PY_MODULE        as in run_all.sh (Python env of the pipeline)
# ═════════════════════════════════════════════════════════════════════════════

#BSUB -J macro_italy
#BSUB -o logs/macro_italy_%J.out
#BSUB -e logs/macro_italy_%J.err
#BSUB -q p_macro
#BSUB -n 8
#BSUB -P 0588
#BSUB -R "span[ptile=8]"
#BSUB -R "rusage[mem=64G]"
#BSUB -app macro
#BSUB -W 12:00

#SBATCH --job-name=macro_italy
#SBATCH --cpus-per-task=8
#SBATCH --mem=64G
#SBATCH --time=12:00:00
#SBATCH --output=logs/macro_italy_%j.out

set -eo pipefail

PY_MODULE="${PY_MODULE:-}"
CONDA_ENV="${CONDA_ENV:-}"
ENV_DIR="${ENV_DIR:-$HOME/venvs/energysiting}"
JULIA_MODULE="${JULIA_MODULE:-}"
GUROBI_MODULE="${GUROBI_MODULE:-gurobi}"            # the cluster module (your ~/.bashrc loads it; batch jobs do not read ~/.bashrc)
GUROBI_JLL_VERSION="${GUROBI_JLL_VERSION:-12.0.3}"   # Gurobi library version; must match the cluster licence (12.x)

if [[ -n "${LSB_JOBID:-}" || -n "${SLURM_JOB_ID:-}" ]]; then
    IN_JOB=1
    ES_ROOT="${ES_ROOT:?ES_ROOT not set inside the job — submit with: bash python/run_macro.sh submit}"
else
    IN_JOB=0
    ES_ROOT="${ES_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
fi
export ES_ROOT
cd "$ES_ROOT"
export PYTHONPATH="$ES_ROOT/python${PYTHONPATH:+:$PYTHONPATH}"
JPROJ="$ES_ROOT/python/macro_italy/julia"
export ES_MACRO_RUN="${ES_MACRO_RUN:-v2}"
CASES="$ES_ROOT/derived/macro_italy/$ES_MACRO_RUN"

log() { echo "[$(date +%H:%M:%S)] $*"; }

python_env() {
    if [[ -n "$PY_MODULE" ]]; then module load "$PY_MODULE"; fi
    if [[ -n "$CONDA_ENV" ]]; then
        eval "$(conda shell.bash hook)"; conda activate "$CONDA_ENV"
    else
        # shellcheck disable=SC1091
        source "$ENV_DIR/bin/activate"
    fi
}

find_julia() {
    if [[ -n "$JULIA_MODULE" ]]; then
        type module &>/dev/null || source /etc/profile.d/modules.sh 2>/dev/null || true
        module load "$JULIA_MODULE"
    fi
    for d in "$HOME/.juliaup/bin" "$HOME/.local/bin" "$HOME/packages/julias"; do
        [[ -d "$d" ]] && export PATH="$d:$PATH"
    done
    command -v julia &>/dev/null
}

load_gurobi() {
    [[ "${ES_MACRO_SOLVER:-gurobi}" == "gurobi" ]] || return 0
    type module &>/dev/null || source /etc/profile.d/modules.sh 2>/dev/null || true
    # the module sets GRB_LICENSE_FILE (as in macro-med's jobscripts); the solver library itself is
    # Gurobi_jll, pinned to the cluster's major version in prepare
    module load "$GUROBI_MODULE" 2>/dev/null || log "WARNING: could not load module $GUROBI_MODULE"
    log "Gurobi licence: ${GRB_LICENSE_FILE:-not set by the module}"
}

install_julia() {
    # 1) juliaup (official installer); 2) jill via pip (uses Python's certificates)
    log "Installing Julia (juliaup)"
    if curl -fsSL --cacert "$(python -m certifi)" https://install.julialang.org | sh -s -- --yes --default-channel release; then
        export PATH="$HOME/.juliaup/bin:$PATH"
    else
        log "juliaup failed — trying jill (pip)"
        pip install -q jill && jill install --confirm --install_dir "$HOME/packages/julias" --symlink_dir "$HOME/.local/bin"
        export PATH="$HOME/.local/bin:$PATH"
    fi
    command -v julia &>/dev/null || { echo "Could not install Julia; set JULIA_MODULE to a cluster module" >&2; exit 1; }
}

prepare() {
    python_env
    log "1/3  Julia + MacroEnergy.jl + HiGHS"
    find_julia || install_julia
    julia --version
    mkdir -p "$JPROJ"
    SSL_CERT_FILE="$(python -m certifi)" JULIA_SSL_CA_ROOTS_PATH="$(python -m certifi)" \
        julia --project="$JPROJ" -e 'using Pkg; Pkg.add(["MacroEnergy", "HiGHS"]); Pkg.precompile();
                                       using MacroEnergy; println("MacroEnergy ", pkgversion(MacroEnergy))'
    if [[ "${ES_MACRO_SOLVER:-gurobi}" == "gurobi" ]]; then
        load_gurobi
        log "Gurobi.jl + Gurobi_jll $GUROBI_JLL_VERSION (as macro-med does on Cassandra)"
        # No licence check here: the cluster licence may serve only the compute nodes.
        # The job checks it and falls back to HiGHS if it is not there.
        GUROBI_JL_USE_GUROBI_JLL=true SSL_CERT_FILE="$(python -m certifi)" JULIA_SSL_CA_ROOTS_PATH="$(python -m certifi)" \
            julia --project="$JPROJ" -e "using Pkg; Pkg.add(\"Gurobi\");
                Pkg.add(PackageSpec(name=\"Gurobi_jll\", version=\"$GUROBI_JLL_VERSION\")); Pkg.build(\"Gurobi\"); Pkg.precompile()"
    fi
    log "2/3  Open Power System Data hourly series (124 MB)"
    python python/macro_italy/build_case.py fetch
    log "3/3  Building the cases"
    python python/macro_italy/build_case.py
    log "Ready. Submit with: bash python/run_macro.sh submit"
}

solve_all() {
    python_env
    find_julia || { echo "julia not found — run prepare on the login node first" >&2; exit 1; }
    export ES_N_JOBS="${LSB_DJOB_NUMPROC:-${SLURM_CPUS_PER_TASK:-$(nproc)}}"
    export JULIA_PKG_OFFLINE=true
    load_gurobi
    ls "$CASES"/*/system_data.json &>/dev/null || { echo "no cases in $CASES — run prepare" >&2; exit 1; }
    failed=""
    for d in "$CASES"/*/; do
        case="$(basename "$d")"
        [[ -f "$d/system_data.json" ]] || continue
        log "Solving $case"
        # one failed case must not stop the others
        julia --project="$JPROJ" python/macro_italy/run_case.jl "$CASES/$case" || { log "FAILED: $case"; failed="$failed $case"; }
    done
    python python/macro_italy/summarize.py || true
    [[ -z "${failed:-}" ]] || log "Cases that did not solve:$failed (see their <case>/<case>.log)"
}

submit() {
    mkdir -p logs
    if command -v bsub &>/dev/null; then
        ES_ROOT="$ES_ROOT" PY_MODULE="$PY_MODULE" CONDA_ENV="$CONDA_ENV" ENV_DIR="$ENV_DIR" \
            JULIA_MODULE="$JULIA_MODULE" ES_MACRO_RUN="$ES_MACRO_RUN" \
            ES_MACRO_SOLVER="${ES_MACRO_SOLVER:-gurobi}" ES_MACRO_CROSSOVER="${ES_MACRO_CROSSOVER:-}" \
            GRB_LICENSE_FILE="${GRB_LICENSE_FILE:-}" bsub < "$ES_ROOT/python/run_macro.sh"
    elif command -v sbatch &>/dev/null; then
        sbatch --export=ALL,ES_ROOT="$ES_ROOT",PY_MODULE="$PY_MODULE",CONDA_ENV="$CONDA_ENV",ENV_DIR="$ENV_DIR",JULIA_MODULE="$JULIA_MODULE",ES_MACRO_RUN="$ES_MACRO_RUN",ES_MACRO_SOLVER="${ES_MACRO_SOLVER:-gurobi}",ES_MACRO_CROSSOVER="${ES_MACRO_CROSSOVER:-}" \
            "$ES_ROOT/python/run_macro.sh"
    else
        echo "Neither bsub nor sbatch found — use: bash python/run_macro.sh local" >&2; exit 1
    fi
    log "Logs: $ES_ROOT/logs/macro_italy_*.out"
}

if [[ "$IN_JOB" == 1 ]]; then
    solve_all
    exit 0
fi

case "${1:-}" in
    prepare) prepare ;;
    submit)  submit ;;
    local)   solve_all ;;
    summary) python_env && python python/macro_italy/summarize.py ;;
    *)       sed -n '2,20p' "$0"; exit 1 ;;
esac
