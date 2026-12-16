#!/usr/bin/env bash
# ═════════════════════════════════════════════════════════════════════════════
#  Siting limits in macro-med: Italy at 21 NUTS2 nodes + France, electricity only, 2030.
#  See python/macro_med/PLAN.md.
#
#      bash python/run_macro_med.sh prepare   # LOGIN node: submodule, pixi, checks, NUTS2 limits, config
#      bash python/run_macro_med.sh submit    # one build job, then one solve job per scenario
#      bash python/run_macro_med.sh summary   # table of the finished runs
#
#  Scenarios: baseline (macro-med's own potentials, no siting limit), technical,
#  technical_social, siting_weighted, siting, budget_only. Any of them with a suffix _co2<P>
#  (e.g. siting_co2300) is the same case at a CO2 price of P EUR/t instead of 100 (ES_MM_SKIP_BUILD
#  mode: made from the cut case with reprice_co2.py).
#
#  One case is built (whole Europe, Italy at NUTS2), cut to Italy + France with macro-med's
#  cut_case.py (all other borders removed, the Italy–France exchange optimised), and copied
#  once per scenario; siting_cap.py then writes that scenario's limits.
#
#  Environment (optional):
#      MACROENERGY_PATH  witch-team MacroEnergy.jl checkout (required, as for macro-med). If it is not on
#                        `develop`, its worktree <MACROENERGY_PATH>-develop is used; ES_MM_MACROENERGY_PATH overrides
#      ES_MM_DEPOT       Julia depot for all jobs (default /work/cmcc/$USER/julia_depot)
#      ES_MM_SKIP_BUILD=1  cases already built: install Julia packages once, then solve (no rebuild)
#      ES_MM_TDR=1       reduce to 8 representative weeks (macro-med's crm_tdr8/reduce.jl) before cutting
#      ES_MM_KEEP        zones kept by the cut (default "IT*,FR")
#      ES_MM_CORES / ES_MM_MEM / ES_MM_HOURS   solve job size (default 16 / 100G / 12)
#      CONDA_ENV / ENV_DIR / PY_MODULE         Python env of the siting pipeline (as in run_all.sh)
# ═════════════════════════════════════════════════════════════════════════════
set -eo pipefail

ES_ROOT="${ES_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
export ES_ROOT
MM="$ES_ROOT/external/macro-med"
OUT="$ES_ROOT/derived/macro_med"
CFG="$OUT/italy_siting.yaml"
LIMITS="$OUT/limits"
SCENARIOS="${ES_MM_SCENARIOS:-baseline technical technical_social siting_weighted siting budget_only}"
KEEP="${ES_MM_KEEP:-IT*,FR}"
YEAR=2030
QUEUE="${ES_MM_QUEUE:-p_macro}"; PROJECT="${ES_MM_PROJECT:-0588}"
CORES="${ES_MM_CORES:-16}"; MEM="${ES_MM_MEM:-100G}"; HOURS="${ES_MM_HOURS:-12}"
# Julia depot for every job (build, warm-up, solves); not the shared ~/.julia, which concurrent installs corrupted
DEPOT="${ES_MM_DEPOT:-/work/cmcc/$USER/julia_depot}"
PY_MODULE="${PY_MODULE:-}"; CONDA_ENV="${CONDA_ENV:-}"; ENV_DIR="${ENV_DIR:-$HOME/venvs/energysiting}"

log() { echo "[$(date +%H:%M:%S)] $*"; }

python_env() {
    if [[ -n "$PY_MODULE" ]]; then module load "$PY_MODULE"; fi
    if [[ -n "$CONDA_ENV" ]]; then eval "$(conda shell.bash hook)"; conda activate "$CONDA_ENV"
    else source "$ENV_DIR/bin/activate"; fi
}

branch_of() { git -C "$1" rev-parse --abbrev-ref HEAD 2>/dev/null || echo "?"; }

# These runs need MacroEnergy.jl on `develop`. ES_MM_MACROENERGY_PATH wins; otherwise
# MACROENERGY_PATH if it is on develop; otherwise the worktree of the same repository that has develop
# checked out (git worktree list), or <MACROENERGY_PATH>-develop
# (git -C "$MACROENERGY_PATH" worktree add "$MACROENERGY_PATH-develop" develop), so a checkout
# kept on another branch for other work can stay as it is.
check_depot() {
    mkdir -p "$DEPOT"
    log "Julia depot: $DEPOT"
}

check_macroenergy() {
    local p="${ES_MM_MACROENERGY_PATH:-}"
    if [[ -z "$p" ]]; then
        [[ -n "${MACROENERGY_PATH:-}" ]] || { echo "MACROENERGY_PATH is not set: export it (witch-team MacroEnergy.jl), as macro-med's README says" >&2; exit 1; }
        p="$MACROENERGY_PATH"
        if [[ "$(branch_of "$p")" != develop ]]; then
            # any worktree of the same repository that has develop checked out
            local w; w=$(git -C "$p" worktree list --porcelain 2>/dev/null |
                awk '/^worktree /{d=substr($0,10)} /^branch refs\/heads\/develop$/{print d; exit}')
            if [[ -n "$w" ]]; then p="$w"; elif [[ -d "$p-develop" ]]; then p="$p-develop"; fi
        fi
    fi
    local br; br=$(branch_of "$p")
    if [[ "$br" != develop ]]; then
        echo "MacroEnergy.jl at $p is on '$br', not develop. Make a develop worktree beside it:" >&2
        echo "    git -C $p fetch && git -C $p worktree add $p-develop develop" >&2
        echo "or set ES_MM_MACROENERGY_PATH to a develop checkout." >&2
        exit 1
    fi
    export MACROENERGY_PATH="$p"
    log "MacroEnergy.jl: $MACROENERGY_PATH (develop @ $(git -C "$MACROENERGY_PATH" rev-parse --short HEAD))"
    if [[ -n "$(git -C "$MACROENERGY_PATH" status --porcelain --untracked-files=no 2>/dev/null)" ]]; then
        log "WARNING: $MACROENERGY_PATH has uncommitted changes; the runs will use them"
    fi
}

prepare() {
    cd "$ES_ROOT"
    git submodule update --init external/macro-med
    log "macro-med @ $(git -C "$MM" rev-parse --short HEAD)"
    check_macroenergy
    (cd "$MM" && pixi install)
    mkdir -p "$OUT/nuclear" logs
    sed "s|@ES_ROOT@|$ES_ROOT|g" "$ES_ROOT/python/macro_med/configs/italy_siting.yaml" > "$CFG"
    log "config: $CFG"
    python_env
    export PYTHONPATH="$ES_ROOT/python${PYTHONPATH:+:$PYTHONPATH}"
    python python/macro_med/siting_limits.py
    log "Ready. Submit with: bash python/run_macro_med.sh submit"
}

submit() {
    cd "$ES_ROOT"
    check_macroenergy
    check_depot
    [[ -f "$CFG" ]] || { echo "$CFG missing: run prepare first" >&2; exit 1; }
    for s in $SCENARIOS; do
        local b="${s%_co2*}"     # <scenario>_co2<P> uses <scenario>'s limits
        [[ "$b" == baseline || -f "$LIMITS/$b.csv" ]] || { echo "$LIMITS/$b.csv missing: run prepare first" >&2; exit 1; }
    done
    mkdir -p logs
    # refuse only if a job for one of THESE scenarios (or a build) is still queued or running
    if command -v bjobs &>/dev/null; then
        local running; running=$(bjobs -w 2>/dev/null | grep -o 'mm-siting-[A-Za-z0-9_]*' || true)
        for s in $SCENARIOS build; do
            if grep -qx "mm-siting-$s" <<< "$running"; then
                echo "mm-siting-$s is still queued or running; wait for it or bkill -J mm-siting-$s 0" >&2
                exit 1
            fi
        done
    fi
    local full="$OUT/full" red="$OUT/full" cut="$OUT/itfr"
    local reduce=""
    if [[ -n "${ES_MM_TDR:-}" ]]; then
        red="$OUT/full-tdr8"
        reduce="rm -rf '$red'; julia scripts_for_cluster_runs/crm_tdr8/reduce.jl '$full' '$red'"
    fi
    local cases=""
    for s in $SCENARIOS; do
        cases+="rm -rf '$OUT/cases/$s'; mkdir -p '$OUT/cases'; cp -r '$cut' '$OUT/cases/$s'"$'\n'
        [[ "$s" == baseline ]] || cases+="pixi run python '$ES_ROOT/python/macro_med/siting_cap.py' '$OUT/cases/$s' '$LIMITS/$s.csv' --year $YEAR"$'\n'
    done
    local prep_out
    if [[ -n "${ES_MM_SKIP_BUILD:-}" ]]; then
        # cases already built: only install the Julia packages once, then solve
        # a scenario not yet copied from the cut case is made here (copy + its limits)
        for s in $SCENARIOS; do
            if [[ ! -f "$OUT/cases/$s/run.jl" ]]; then
                [[ -f "$OUT/itfr/run.jl" ]] || { echo "$OUT/itfr missing: submit without ES_MM_SKIP_BUILD" >&2; exit 1; }
                # <scenario>_co2<P>: the same limits at a CO2 price of P EUR/t (the cut case has 100)
                local base="$s" co2=""
                if [[ "$s" =~ ^(.+)_co2([0-9]+)$ ]]; then base="${BASH_REMATCH[1]}"; co2="${BASH_REMATCH[2]}"; fi
                [[ "$base" == baseline || -f "$LIMITS/$base.csv" ]] || { echo "$LIMITS/$base.csv missing" >&2; exit 1; }
                cp -r "$OUT/itfr" "$OUT/cases/$s"
                [[ "$base" == baseline ]] || (cd "$MM" && pixi run python "$ES_ROOT/python/macro_med/siting_cap.py" "$OUT/cases/$s" "$LIMITS/$base.csv" --year $YEAR)
                [[ -z "$co2" ]] || (cd "$MM" && pixi run python "$ES_ROOT/python/macro_med/reprice_co2.py" "$OUT/cases/$s" "$co2" --year $YEAR)
            fi
        done
        prep_out=$(bsub -J mm-siting-warmup -q "$QUEUE" -P "$PROJECT" -n 2 -W 2:00 -R "span[hosts=1] rusage[mem=16G]" \
            -o "logs/mm_warmup.%J.out" -e "logs/mm_warmup.%J.err" <<WARM
set -eu
export MACROENERGY_PATH="$MACROENERGY_PATH"
module load gurobi julia/1.12.4
export JULIA_PKG_USE_CLI_GIT=true
export JULIA_DEPOT_PATH="$DEPOT:"
julia "$ES_ROOT/python/macro_med/warmup.jl" "$OUT/julia_warmup"
WARM
        )
    else
    prep_out=$(bsub -J mm-siting-build -q "$QUEUE" -P "$PROJECT" -n 2 -W 6:00 -R "span[hosts=1] rusage[mem=32G]" \
        -o "logs/mm_build.%J.out" -e "logs/mm_build.%J.err" <<PREP
set -eu
cd "$MM"
export MACROENERGY_PATH="$MACROENERGY_PATH"
module load gurobi julia/1.12.4
export JULIA_PKG_USE_CLI_GIT=true
export JULIA_DEPOT_PATH="$DEPOT:"
pixi run python build_model.py "$CFG"
$reduce
[ -f "$red/run.jl" ] || cp scripts_for_cluster_runs/run.jl "$red/run.jl"
rm -rf "$cut"
pixi run python scripts_for_cluster_runs/cut_case.py "$red" "$cut" --keep "$KEEP" --year $YEAR
[ -f "$cut/run.jl" ] || cp scripts_for_cluster_runs/run.jl "$cut/run.jl"
$cases
julia "$ES_ROOT/python/macro_med/warmup.jl" "$OUT/julia_warmup"
PREP
    )
    fi
    echo "$prep_out"
    local prep_id; prep_id=$(echo "$prep_out" | sed -n 's/.*<\([0-9]*\)>.*/\1/p')
    for s in $SCENARIOS; do
        bsub -J "mm-siting-$s" -q "$QUEUE" -P "$PROJECT" -app macro -n "$CORES" -W "$HOURS:00" \
            -R "span[hosts=1] rusage[mem=$MEM]" -w "done($prep_id)" \
            -o "logs/mm_$s.%J.out" -e "logs/mm_$s.%J.err" <<SOLVE
set -eu
cd "$OUT/cases/$s"
export MACROENERGY_PATH="$MACROENERGY_PATH"
export OMP_NUM_THREADS=\${LSB_DJOB_NUMPROC:-$CORES}
export OPENBLAS_NUM_THREADS=1
export JULIA_PKG_USE_CLI_GIT=true
export JULIA_PKG_OFFLINE=true        # packages were installed once by the build/warm-up job
# Each solve writes into its own depot, first in the path; the shared depot (where the warm-up installed and
# precompiled everything) is read from but never written to, so parallel solves cannot collide there.
export JULIA_DEPOT_PATH="$OUT/cases/$s/.julia_depot:$DEPOT:"
module load gurobi julia/1.12.4
julia run.jl
SOLVE
    done
    log "Watch: bjobs -w | grep mm-siting    Logs: logs/mm_*.out"
}

case "${1:-}" in
    prepare) prepare ;;
    submit)  submit ;;
    summary) cd "$MM" && pixi run python "$ES_ROOT/python/macro_med/summarize.py" "$OUT/cases" ;;
    *) sed -n 2,26p "$0"; exit 1 ;;
esac
