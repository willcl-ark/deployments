#!/usr/bin/env bash
# Usage: run_one.sh <branch_label> <bitcoind_bin> <storage: ssd> <dbcache_MiB> [mem_max: none|4G|8G|...] [cpus: all|0-3|...] [par: 16] [stop_height: 950000]
# Optional env vars:
#   EXTRA_ARGS="..."   Extra bitcoind arguments appended to the command
#   SKIP_PLOT=1        Skip regenerating charts after this run
#   SMOKE=1            Do not append to results.tsv (also automatic if stop_height != 950000)
#   KEEP_DATA=1        Keep chainstate datadir after a successful run
#   PROFILE=name       Profile name for the run (default <storage>-<dbcache>)
#   EXPERIMENT_DIR=... Experiment that records the run (default /srv/bench/baseline)
set -euo pipefail

BASE=/srv/bench
EXPERIMENT_DIR=${EXPERIMENT_DIR:-$BASE/baseline}
BLOCKS=/mnt/data/bitcoin
SEED_INDEX=/mnt/data/seed-index


if [ $# -lt 4 ]; then
    sed -n '2,7p' "$0"
    exit 1
fi

BRANCH=$1
BIN=$(realpath "$2")
STORAGE=$3
DBCACHE=$4
MEM_MAX=${5:-none}
CPUS=${6:-all}
PAR=${7:-16}
STOP=${8:-950000}
EXTRA_ARGS=${EXTRA_ARGS:-}
SMOKE=${SMOKE:-0}
SKIP_PLOT=${SKIP_PLOT:-0}
KEEP_DATA=${KEEP_DATA:-0}

PROFILE=${PROFILE:-$STORAGE-$DBCACHE}

[[ "$BRANCH" =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ && "$PROFILE" =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]] || { echo "Invalid series or profile label" >&2; exit 1; }
[[ "$STORAGE" == ssd && "$DBCACHE" =~ ^[1-9][0-9]*$ && "$CPUS" =~ ^(all|[0-9][0-9,-]*)$ && "$PAR" =~ ^[1-9][0-9]*$ && "$STOP" =~ ^[1-9][0-9]*$ ]] || { echo "Invalid storage, dbcache, CPUs, threads or height" >&2; exit 1; }
mountpoint -q /mnt/data || { echo "Missing benchmark input disk" >&2; exit 1; }

# Linux reports block I/O against the whole device on these plain NVMe partitions.
disk_id() {
    local partition disk
    partition=$(findmnt -n -o SOURCE -T "$1") || return
    disk=$(lsblk -dnro PKNAME "$partition") || return
    lsblk -dnro MAJ:MIN "/dev/${disk:?expected a partition}"
}
CS_MAJMIN=$(disk_id "$BASE")
BLK_MAJMIN=$(disk_id "$BLOCKS")
[[ "$CS_MAJMIN" != "$BLK_MAJMIN" ]] || { echo "Inputs and chainstate share a disk" >&2; exit 1; }

[ -x "$BIN" ] || { echo "Binary not executable: $BIN" >&2; exit 1; }
[ -d "$SEED_INDEX" ] || { echo "Missing seed index: $SEED_INDEX" >&2; exit 1; }
[ -d "$BLOCKS" ] || { echo "Missing blocksdir: $BLOCKS" >&2; exit 1; }

[ -f "$SEED_INDEX/CURRENT" ] && [ -f "$BLOCKS/blocks/blk00000.dat" ] || { echo "Incomplete reference corpus" >&2; exit 1; }
test -s /mnt/data/corpus-id || { echo "Missing corpus-id" >&2; exit 1; }
mkdir -p "$EXPERIMENT_DIR/runs"

# Serialize runs with flock so no two benchmarks ever overlap.
exec 9>"$BASE/.lock"
if ! flock -n 9; then
    echo "Another bench-matrix run holds $BASE/.lock" >&2
    exit 1
fi

# Staged binaries are named after their series, so match their path as well.
if pgrep -x 'bitcoind|bitcoin-node' >/dev/null 2>&1 || pgrep -f "^$BASE/bin/" >/dev/null 2>&1; then
    echo "A Bitcoin Core node is already running" >&2
    exit 1
fi

TS=$(date -u +%Y%m%dT%H%M%SZ)
RUN_ID="${TS}-${BRANCH}-${PROFILE}"
if [ "$STOP" != "950000" ] || [ "$SMOKE" = "1" ]; then
    RUN_ID="${RUN_ID}-h${STOP}"
fi
RUN_DIR="$EXPERIMENT_DIR/runs/$RUN_ID"
mkdir "$RUN_DIR"
DATA_DIR="$RUN_DIR/data"
mkdir -p "$DATA_DIR/blocks" "$DATA_DIR/input/blocks"
# Core locks its blocks directory. Give each run a writable wrapper and
# symlink the reference files so the input corpus remains untouched.
shopt -s nullglob
files=("$BLOCKS"/blocks/{blk*.dat,rev*.dat,xor.dat})
ln -s -- "${files[@]}" "$DATA_DIR/input/blocks/"
cp -r "$SEED_INDEX" "$DATA_DIR/blocks/index"
chmod -R u+rwX "$DATA_DIR/blocks/index"
cp "$BASE/bitcoin.conf" "$DATA_DIR/bitcoin.conf"

# Auto-detect supported branch-specific flags so master, PR 201, utxo-v4, and future branches all work cleanly.
HELP_TXT=$("$BIN" -help-debug 2>&1 || true)
args=(
    -datadir="$DATA_DIR"
    -blocksdir="$DATA_DIR/input"
    -debuglogfile="$RUN_DIR/debug.log"
    -daemon=0
    -printtoconsole=0
    -disablewallet
    -reindex-chainstate
    -stopatheight="$STOP"
    -dbcache="$DBCACHE"
    -par="$PAR"
    -networkactive=0
)
if grep -q -- '-prevoutfetchthreads=' <<<"$HELP_TXT"; then
    args+=(-prevoutfetchthreads="$PAR")
fi
if grep -q -- '-connectwindow=' <<<"$HELP_TXT"; then
    args+=(-connectwindow=64)
fi
if [ -n "$EXTRA_ARGS" ]; then
    read -r -a extra_arr <<<"$EXTRA_ARGS"
    args+=("${extra_arr[@]}")
fi

VER=$("$BIN" -version | head -1)
VER_SHORT=$(echo "$VER" | grep -oE 'v[0-9]+\.[0-9]+\.[0-9]+-[0-9a-f]+(-dirty)?' || echo "$VER")
BIN_SHA=$(sha256sum "$BIN" | awk '{print $1}')

# Files cached by an earlier run are charged to its old cgroup, so they would
# serve this run's reads without counting against its MemoryMax.
sync
/run/wrappers/bin/sudo /run/current-system/sw/bin/sysctl -q vm.drop_caches=3

{
    echo "$VER"
    echo "$BIN_SHA  $BIN"
    echo "branch=$BRANCH profile=$PROFILE storage=$STORAGE dbcache=$DBCACHE mem_max=$MEM_MAX cpus=$CPUS par=$PAR stop=$STOP"
    echo "page_cache=dropped"
    echo "kernel=$(uname -r)"
    echo "corpus=$(cat /mnt/data/corpus-id)"
    echo "devices (major:minor) chainstate=$CS_MAJMIN blocks=$BLK_MAJMIN"
    lsblk -d -o NAME,MAJ:MIN,MODEL,SIZE
    lscpu
    echo "args=${args[*]}"
    echo "governor=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || echo unknown)"
    echo "epp=$(cat /sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference 2>/dev/null || echo unknown)"
    uptime
    free -m | head -2
} > "$RUN_DIR/env.txt"

UNIT_NAME="bench-matrix-${TS}-${BRANCH//[^a-zA-Z0-9_-]/_}-${PROFILE}"
SD_ARGS=(--user --scope -q --unit="$UNIT_NAME" -p IOAccounting=yes -p MemoryAccounting=yes)
# A stopped queue worker must also stop its separate measurement scope.
if [[ ${BENCH_QUEUE_JOB:-0} == 1 ]]; then
    SD_ARGS+=(-p BindsTo=bench-queue.service -p After=bench-queue.service)
fi
if [ "$MEM_MAX" != "none" ]; then
    SD_ARGS+=(-p "MemoryMax=$MEM_MAX" -p MemorySwapMax=0)
fi
if [ "$CPUS" != "all" ]; then
    SD_ARGS+=(-p "AllowedCPUs=$CPUS")
fi

echo "[$(date -u +%H:%M:%SZ)] Starting $RUN_ID (bin=$VER_SHORT storage=$STORAGE dbcache=$DBCACHE mem_max=$MEM_MAX stop=$STOP)"

START_EPOCH=$(date +%s.%N)
systemd-run "${SD_ARGS[@]}" -- "$BIN" "${args[@]}" &
PID=$!
echo "$PID" > "$RUN_DIR/pid"
trap 'kill -TERM "$PID" 2>/dev/null || true' INT TERM

# Wait briefly for systemd-run to place the child into its transient scope.
CGROUP_PATH=""
for _ in $(seq 100); do
    if [ -r "/proc/$PID/cgroup" ]; then
        REL=$(cut -d: -f3 "/proc/$PID/cgroup" 2>/dev/null || true)
        if grep -q "$UNIT_NAME" <<<"$REL"; then
            CGROUP_PATH="/sys/fs/cgroup${REL}"
            break
        fi
    fi
    kill -0 "$PID" 2>/dev/null || break
    sleep 0.05
done
echo "${CGROUP_PATH:-unknown}" > "$RUN_DIR/cgroup"

# Write TSV header and sample every 5 seconds.
SAMPLES="$RUN_DIR/samples.tsv"
printf "t_rel_s\theight\tcg_mem_B\tanon_B\tfile_B\tfile_dirty_B\tcs_rbytes\tcs_wbytes\tcs_rios\tcs_wios\tblk_rbytes\tpgmajfault\trefault_file\tpsi_mem_full\tpsi_io_full\tcs_MB\tcs_files\n" > "$SAMPLES"

(
    LAST_H=0
    while kill -0 "$PID" 2>/dev/null; do
        NOW=$(date +%s.%N)
        T_REL=$(awk -v n="$NOW" -v s="$START_EPOCH" 'BEGIN{printf "%.2f", n-s}')
        H=$(tail -c 24000 "$RUN_DIR/debug.log" 2>/dev/null | grep -a 'UpdateTip:' | tail -1 | grep -oE 'height=[0-9]+' | cut -d= -f2 || true)
        if [ -n "$H" ] && [ "$H" -ge "$LAST_H" ] 2>/dev/null; then
            LAST_H="$H"
        fi
        H="$LAST_H"

        CG_MEM=0; ANON=0; FILE=0; FILE_DIRTY=0; MAJFLT=0; REFAULT=0
        CS_RB=0; CS_WB=0; CS_RI=0; CS_WI=0; BLK_RB=0
        PSI_MEM="0.00"; PSI_IO="0.00"

        if [ -n "$CGROUP_PATH" ] && [ -d "$CGROUP_PATH" ]; then
            CG_MEM=$(cat "$CGROUP_PATH/memory.current" 2>/dev/null || echo 0)
            eval "$(awk '/^(anon|file|file_dirty|workingset_refault_file|pgmajfault) /{printf "%s=%s ",$1,$2}' "$CGROUP_PATH/memory.stat" 2>/dev/null || true)"
            ANON=${anon:-0}; FILE=${file:-0}; FILE_DIRTY=${file_dirty:-0}; MAJFLT=${pgmajfault:-0}; REFAULT=${workingset_refault_file:-0}

            CS_LINE=$(grep "^${CS_MAJMIN} " "$CGROUP_PATH/io.stat" 2>/dev/null || true)
            if [ -n "$CS_LINE" ]; then
                CS_RB=$(grep -oE 'rbytes=[0-9]+' <<<"$CS_LINE" | cut -d= -f2 || echo 0)
                CS_WB=$(grep -oE 'wbytes=[0-9]+' <<<"$CS_LINE" | cut -d= -f2 || echo 0)
                CS_RI=$(grep -oE 'rios=[0-9]+' <<<"$CS_LINE" | cut -d= -f2 || echo 0)
                CS_WI=$(grep -oE 'wios=[0-9]+' <<<"$CS_LINE" | cut -d= -f2 || echo 0)
            fi
            BLK_LINE=$(grep "^${BLK_MAJMIN} " "$CGROUP_PATH/io.stat" 2>/dev/null || true)
            if [ -n "$BLK_LINE" ]; then
                BLK_RB=$(grep -oE 'rbytes=[0-9]+' <<<"$BLK_LINE" | cut -d= -f2 || echo 0)
            fi
            PSI_MEM=$(awk '/^full /{sub(/avg10=/,"",$2); print $2}' "$CGROUP_PATH/memory.pressure" 2>/dev/null || echo "0.00")
            PSI_IO=$(awk '/^full /{sub(/avg10=/,"",$2); print $2}' "$CGROUP_PATH/io.pressure" 2>/dev/null || echo "0.00")
            PSI_MEM=${PSI_MEM:-0.00}; PSI_IO=${PSI_IO:-0.00}
            cp "$CGROUP_PATH/memory.events" "$RUN_DIR/memory.events" 2>/dev/null || true
        fi

        read -r CS_MB CS_FILES < <(find "$DATA_DIR/chainstate" -type f -printf '%s\n' 2>/dev/null | awk '{n++; s+=$1} END {printf "%d %d\n", s/1048576, n+0}')
        CS_MB=${CS_MB:-0}; CS_FILES=${CS_FILES:-0}

        printf "%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n" \
            "$T_REL" "$H" "$CG_MEM" "$ANON" "$FILE" "$FILE_DIRTY" \
            "${CS_RB:-0}" "${CS_WB:-0}" "${CS_RI:-0}" "${CS_WI:-0}" "${BLK_RB:-0}" \
            "$MAJFLT" "$REFAULT" "$PSI_MEM" "$PSI_IO" "$CS_MB" "$CS_FILES" >> "$SAMPLES"
        sleep 5
    done
) &
SAMPLER_PID=$!

set +e
wait "$PID"
RC=$?
while kill -0 "$PID" 2>/dev/null; do
    wait "$PID"
    RC=$?
done
set -e

END_EPOCH=$(date +%s.%N)
# Capture final memory.events & io.stat before scope vanishes (best-effort).
if [ -n "$CGROUP_PATH" ] && [ -r "$CGROUP_PATH/memory.events" ]; then
    cp "$CGROUP_PATH/memory.events" "$RUN_DIR/memory.events" 2>/dev/null || true
fi
wait "$SAMPLER_PID" 2>/dev/null || true
WALL_S=$(awk -v n="$END_EPOCH" -v s="$START_EPOCH" 'BEGIN{printf "%.2f", n-s}')

CS_MIB=$(du -sm "$DATA_DIR/chainstate" 2>/dev/null | cut -f1 || echo 0)
OOM_KILLS=$(awk '/^oom_kill /{print $2}' "$RUN_DIR/memory.events" 2>/dev/null || echo 0)
OOM_KILLS=${OOM_KILLS:-0}
if [ "$RC" = "137" ] && [ "$OOM_KILLS" = "0" ]; then
    if journalctl --user -u "${UNIT_NAME}.scope" -n 20 --no-pager 2>/dev/null | grep -qi 'oom-kill\|OOM killer'; then
        OOM_KILLS=1
    fi
fi

# Extract milestones (every 25k blocks + final height) and flush count/time from debug.log using Python.
python3 - "$RUN_DIR/debug.log" "$RUN_DIR/milestones.tsv" "$RUN_DIR/metrics.env" "$STOP" <<'PYEOF'
import sys, re, datetime

log_path, ms_path, env_path, stop_h = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
t0 = None
last_h = 0
last_t = None
milestones = {}
flush_count = 0
flush_ms_total = 0.0
pr201_flush_count = 0
pr201_flush_s = 0.0
in_pr201_flush = False
pr201_t_start = None
pr201_nonzero = False
compact_count = 0

ts_re = re.compile(r'^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+)Z ')
tip_re = re.compile(r'^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+)Z .*UpdateTip: .* height=(\d+) ')
flush_re = re.compile(r'write coins cache to (?:disk|hashed coinsdb) \((\d+) out of \d+ cached coins\) completed \(([0-9.]+)ms\)')
run_re = re.compile(r'Committed a run of (\d+) changed transaction outputs')

def parse_ts(line):
    m = ts_re.match(line)
    return datetime.datetime.fromisoformat(m.group(1) + '+00:00').timestamp() if m else None

with open(log_path, 'r', errors='ignore') as f:
    for line in f:
        if 'UpdateTip:' in line:
            m = tip_re.match(line)
            if m:
                ts = datetime.datetime.fromisoformat(m.group(1) + '+00:00').timestamp()
                h = int(m.group(2))
                if t0 is None and h == 0:
                    t0 = ts
                    milestones[0] = 0.0
                if t0 is not None:
                    dt = ts - t0
                    last_h = h
                    last_t = dt
                    if h > 0 and h % 25000 == 0 and h not in milestones:
                        milestones[h] = dt
        elif 'write coins cache to ' in line and 'completed' in line:
            m = flush_re.search(line)
            if m and int(m.group(1)) > 0:
                flush_count += 1
                flush_ms_total += float(m.group(2))
        elif 'Writing chainstate to disk: flush mode=' in line:
            in_pr201_flush = True
            pr201_t_start = parse_ts(line)
            pr201_nonzero = False
        elif in_pr201_flush and 'FlushStateToDisk: write block index to disk completed' in line:
            pr201_t_start = parse_ts(line)
        elif in_pr201_flush and 'Coins write-out run landed:' in line:
            t_end = parse_ts(line)
            if pr201_nonzero and pr201_t_start is not None and t_end is not None:
                pr201_flush_count += 1
                pr201_flush_s += max(0.0, t_end - pr201_t_start)
            in_pr201_flush = False
        elif in_pr201_flush and 'Committed a run of ' in line:
            m = run_re.search(line)
            if m and int(m.group(1)) > 0:
                pr201_nonzero = True
            if line.rstrip().endswith(', final'):
                t_end = parse_ts(line)
                if pr201_nonzero and pr201_t_start is not None and t_end is not None:
                    pr201_flush_count += 1
                    pr201_flush_s += max(0.0, t_end - pr201_t_start)
                in_pr201_flush = False
        elif 'Compacted ' in line or 'CompactFull' in line:
            compact_count += 1

if flush_count == 0 and pr201_flush_count > 0:
    flush_count = pr201_flush_count
    flush_ms_total = pr201_flush_s * 1000.0

if t0 is not None and last_h not in milestones:
    milestones[last_h] = last_t

with open(ms_path, 'w') as out:
    out.write("height\tt_connect_s\n")
    for h in sorted(milestones):
        out.write(f"{h}\t{milestones[h]:.3f}\n")

def get_m(h):
    return f"{milestones[h]:.1f}" if h in milestones else "-"

with open(env_path, 'w') as out:
    out.write(f"END_HEIGHT={last_h}\n")
    connect_t = milestones.get(stop_h, last_t)
    out.write(f"CONNECT_S={connect_t:.1f}\n" if connect_t is not None else "CONNECT_S=-\n")
    for h in (300000, 500000, 700000, 800000, 900000, 950000):
        out.write(f"T{h}={get_m(h)}\n")
    out.write(f"FLUSH_COUNT={flush_count}\n")
    out.write(f"FLUSH_TOTAL_S={flush_ms_total / 1000.0:.2f}\n")
PYEOF

# shellcheck disable=SC1090,SC1091
source "$RUN_DIR/metrics.env"

# Compute peak memory and total I/O from samples.tsv.
read -r MAX_ANON_GIB MAX_CG_GIB CS_READ_GB CS_WRITE_GB BLK_READ_GB MAX_MAJFLT < <(
    awk -F'\t' 'NR>1 {
        if ($4 > ma) ma = $4;
        if ($3 > mc) mc = $3;
        if ($7 > cr) cr = $7;
        if ($8 > cw) cw = $8;
        if ($11 > br) br = $11;
        if ($12 > mf) mf = $12;
    } END {
        printf "%.2f %.2f %.2f %.2f %.2f %d\n", ma/1073741824, mc/1073741824, cr/1e9, cw/1e9, br/1e9, mf+0
    }' "$SAMPLES"
)

HEADER="run_id\tbranch\tversion\tprofile\tstorage\tdbcache\tmem_max\tpar\trc\toom_kills\theight\twall_s\tconnect_s\tt300k\tt500k\tt700k\tt800k\tt900k\tt950k\tmax_anon_GiB\tmax_cg_GiB\tcs_read_GB\tcs_write_GB\tblk_read_GB\tpgmajfault\tflushes\tflush_s\tchainstate_MiB"
ROW="${RUN_ID}\t${BRANCH}\t${VER_SHORT}\t${PROFILE}\t${STORAGE}\t${DBCACHE}\t${MEM_MAX}\t${PAR}\t${RC}\t${OOM_KILLS}\t${END_HEIGHT}\t${WALL_S}\t${CONNECT_S}\t${T300000}\t${T500000}\t${T700000}\t${T800000}\t${T900000}\t${T950000}\t${MAX_ANON_GIB}\t${MAX_CG_GIB}\t${CS_READ_GB}\t${CS_WRITE_GB}\t${BLK_READ_GB}\t${MAX_MAJFLT}\t${FLUSH_COUNT}\t${FLUSH_TOTAL_S}\t${CS_MIB}"

printf "%b\n%b\n" "$HEADER" "$ROW" > "$RUN_DIR/result.tsv"
echo -e "$ROW"

# Compress debug.log to save SSD space while keeping full logs inspectable.
gzip -f "$RUN_DIR/debug.log"

if [ "$RC" = "0" ] && [ "$END_HEIGHT" -ge "$STOP" ] && [ "$STOP" = "950000" ] && [ "$SMOKE" != "1" ]; then
    if [ ! -f "$EXPERIMENT_DIR/results.tsv" ]; then
        printf "%b\n" "$HEADER" > "$EXPERIMENT_DIR/results.tsv"
    fi
    printf "%b\n" "$ROW" >> "$EXPERIMENT_DIR/results.tsv"
    if [ "$KEEP_DATA" != "1" ]; then
        rm -rf -- "$DATA_DIR"
    fi
    echo "[$(date -u +%H:%M:%SZ)] Completed and recorded $RUN_ID (wall=${WALL_S}s connect=${CONNECT_S}s)"
else
    echo "[$(date -u +%H:%M:%SZ)] NOT recorded in results.tsv (rc=$RC height=$END_HEIGHT stop=$STOP smoke=$SMOKE)"
    if [ "$SMOKE" = "1" ] && [ "$RC" = "0" ] && [ "$KEEP_DATA" != "1" ]; then
        rm -rf -- "$DATA_DIR"
    fi
fi

if [ "$SKIP_PLOT" != "1" ] && [ "$STOP" = "950000" ] && [ "$SMOKE" != "1" ]; then
    /run/current-system/sw/bin/python3 "$BASE/publish.py" "$EXPERIMENT_DIR"
fi
[ "$END_HEIGHT" -ge "$STOP" ] || exit 1
exit "$RC"
