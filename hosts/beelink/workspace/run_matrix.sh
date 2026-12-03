#!/usr/bin/env bash
# Run the active hardware matrix profiles (from profiles.tsv) for one or more branches.
#
# Usage:
#   run_matrix.sh <branch1>=<bin1> [<branch2>=<bin2> ...]
#
# Example (two branches interleaved per profile, fastest-to-slowest):
#   run_matrix.sh pr201=/srv/bench/bin/bitcoind-pr201-d2b8b9b \
#                 utxo-v4=/srv/bench/bin/bitcoind-utxo-v4-d65786d
#
# Example (add a single new branch later):
#   run_matrix.sh utxo-v5=/srv/bench/bin/bitcoind-utxo-v5-abcdef0
#
# Environment overrides:
#   PROFILES="ssd-24000"   Restrict to a subset of profiles from profiles.tsv
#   FORCE=1                         Re-run even if (branch, profile) already has a successful row in results.tsv
#   STOP=950000                     Override stop height (non-950000 runs are treated as smoke tests)
#   EXPERIMENT_DIR=/srv/bench/x     Read profiles.tsv and record runs and results.tsv there instead
set -euo pipefail

BASE=/srv/bench
EXPERIMENT_DIR=${EXPERIMENT_DIR:-$BASE}
PROFILES_FILE="$EXPERIMENT_DIR/profiles.tsv"
FORCE=${FORCE:-0}
STOP_OVERRIDE=${STOP:-}
FILTER_PROFILES=${PROFILES:-}

if [ $# -lt 1 ]; then
    sed -n '2,18p' "$0"
    exit 1
fi

declare -a BRANCHES=()
declare -a BINS=()
for pair in "$@"; do
    b="${pair%%=*}"
    p="${pair#*=}"
    if [ -z "$b" ] || [ -z "$p" ] || [ "$b" = "$p" ]; then
        echo "Expected branch=/path/to/bitcoind, got: $pair" >&2
        exit 1
    fi
    [ -x "$p" ] || { echo "Binary not executable: $p" >&2; exit 1; }
    BRANCHES+=("$b")
    BINS+=("$(realpath "$p")")
done

already_done() {
    local branch="$1" profile="$2"
    [ -f "$EXPERIMENT_DIR/results.tsv" ] || return 1
    awk -F'\t' -v b="$branch" -v p="$profile" 'NR>1 && $2==b && $4==p && $9==0 {found=1} END{exit !found}' "$EXPERIMENT_DIR/results.tsv"
}

profile_selected() {
    local profile="$1"
    [ -z "$FILTER_PROFILES" ] && return 0
    for want in $FILTER_PROFILES; do
        [ "$want" = "$profile" ] && return 0
    done
    return 1
}

status=0
while IFS=$'\t' read -r profile storage dbcache mem_max cpus par stop_height; do
    [ "$profile" = "profile" ] && continue
    [ -z "$profile" ] && continue
    [[ "$profile" == \#* ]] && continue
    profile_selected "$profile" || continue

    use_stop="${STOP_OVERRIDE:-$stop_height}"
    for i in "${!BRANCHES[@]}"; do
        branch="${BRANCHES[$i]}"
        bin="${BINS[$i]}"
        if [ "$FORCE" != "1" ] && [ -z "$STOP_OVERRIDE" ] && already_done "$branch" "$profile"; then
            echo "[$(date -u +%H:%M:%SZ)] Skipping already completed: branch=$branch profile=$profile (set FORCE=1 to re-run)"
            continue
        fi
        echo "=================================================================="
        echo "[$(date -u +%H:%M:%SZ)] Matrix cell: branch=$branch profile=$profile (storage=$storage dbcache=$dbcache mem_max=$mem_max cpus=$cpus par=$par stop=$use_stop)"
        echo "=================================================================="
        PROFILE="$profile" EXPERIMENT_DIR="$EXPERIMENT_DIR" "$BASE/run_one.sh" "$branch" "$bin" "$storage" "$dbcache" "$mem_max" "$cpus" "$par" "$use_stop" || {
            rc=$?
            status=$rc
            echo "[$(date -u +%H:%M:%SZ)] WARNING: run failed for branch=$branch profile=$profile (rc=$rc); continuing matrix" >&2
        }
    done
done < "$PROFILES_FILE"

exit "$status"
