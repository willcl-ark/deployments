# Beelink benchmark workspace

Work as `will` in `/srv/bench`. Measure a fresh, offline reindex of mainnet
chainstate to height 950,000. This host starts a new result series. A series
label identifies one commit, build and set of runtime flags.

## Prepare the input once

The secondary 1 TB disk at `/mnt/data` holds the reference corpus.
The faster OS disk holds source, binaries, logs and each run's new chainstate.
Before copying anything, verify both mounts with `lsblk -o NAME,MODEL,SERIAL,SIZE,MOUNTPOINTS`.
Check free space against the source sizes. Copy only these inputs from one
cleanly stopped archival node or consistent snapshot containing height 950,000:

- `bitcoin/blocks/blk*.dat`, the matching `rev*.dat`, and `xor.dat` if present.
- The matching block index directory as `seed-index/`, including its `CURRENT`
  and referenced LevelDB files.

Keep the corpus root-owned and readable by `will`. Record the source, height,
tip hash, index version and checksum manifest in `corpus-id` or in files it
references. Verify the file checksums after copying. The runner records the
contents of `corpus-id` with every measurement. Give a changed corpus a new
identity. Each run copies the seed index to its datadir and creates a private
blocks directory with links to the corpus so Bitcoin Core can take its locks.

## Build one revision

Build outside timed runs. Enter the pinned Bix GCC shell. Keep its profile
on disk so the staged executable's runtime dependencies survive Nix GC.

```bash
cd /srv/bench
mkdir -p src bin builds profiles
git clone https://github.com/bitcoin/bitcoin src/bitcoin  # first checkout only
bix=github:bitcoin-dev-tools/bix/eef14aeccfca9af88ab2a60487e71ab5fdcb123e
nix develop --profile "$PWD/profiles/bix-eef14ae" "$bix#default"
```

Choose the revision explicitly. Use a clean worktree and these flags for
both the baseline and candidate. Keep the commit, compiler and configure
flags beside each staged binary.

```bash
cd /srv/bench
commit=$(git -C src/bitcoin rev-parse HEAD)
label=baseline-${commit:0:12}
git -C src/bitcoin worktree add --detach "/srv/bench/src/$label" "$commit"
cmake -S "src/$label" -B "builds/$label" -G Ninja \
  -DCMAKE_BUILD_TYPE=RelWithDebInfo -DBUILD_BENCH=OFF -DBUILD_TESTS=OFF \
  -DENABLE_IPC=ON -DWITH_EMBEDDED_ASMAP=ON -DWITH_ZMQ=OFF
cmake --build "builds/$label" --target bitcoind -j4
install -m755 "builds/$label/bin/bitcoind" "bin/$label"
cp "builds/$label/CMakeCache.txt" "bin/$label.cmake"
{ echo "$commit"; c++ --version; sha256sum "bin/$label"; } > "bin/$label.build"
```

## Measure

Run a short smoke test first. Check the final height and verify the sample
file contains plausible cgroup memory and disk counters. Cgroup accounting
needs a user systemd session. Avoid builds, unrelated disk work, profiling
and agent inference during timed runs.

```bash
cd /srv/bench
SMOKE=1 ./run_one.sh "$label" "bin/$label" ssd 24000 none 16 50000
./run_matrix.sh "$label=bin/$label"
```

Run all revisions with the `ssd-24000` profile: a 24,000 MiB database cache,
16 script-check threads and no cgroup memory limit. Use the same settings for
smoke tests. `EXTRA_ARGS="-coinsdb=hashed"` adds a backend
flag if the revision supports it. Give that experiment its own series label.

A lock serializes timed runs. The matrix skips completed label/profile pairs.
For repeats, alternate baseline and candidate and set `FORCE=1`. Keep failed
runs for diagnosis. Append successful full-height results to `results.tsv`;
record exclusions and reasons in `runs/<id>/notes.md`.

## Interpret and publish

Inspect `runs/<id>/env.txt`, `result.tsv`, `samples.tsv`, `milestones.tsv`,
`memory.events` (when available), and `debug.log.gz`. Samples are five seconds
apart. Compare runs of the same profile, corpus and toolchain. Use connect
time for block validation and wall time for the whole process. Check I/O,
memory pressure, flushes and milestone times before attributing a speedup.
Report repeat count and spread. Keep instrumented runs in a separate series.

The dashboard on Beelink tracks live progress from the current run and renders
comparison charts after each full trial. It reads only this host's results.
Write public analysis in `/srv/bench/commentary.md` and optional per-chart notes
in `chart_notes.md` using a `## filename.png` heading. To regenerate the charts,
summary and page, run `/run/current-system/sw/bin/python3 /srv/bench/publish.py`.
Inspect the report at `http://127.0.0.1:8080/` and live progress at
`/api/status.json`. nginx, the status service and the Cloudflare Tunnel run
under systemd. The public site is https://bitcoin-core-benchmarks.fish.foo/.
