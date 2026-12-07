# Operating the Beelink benchmark machine

Start Codex here on the workstation. Run the commands below from this directory.
Benchmark jobs run on Beelink as `will`. Use `just ssh` for an interactive
shell in `/srv/bench`. Update this guide whenever the commands, profile,
storage layout or publishing workflow change.

## Submit and monitor

Resolve the requested revision before submitting. Use `master` for the upstream
baseline and a descriptive label for each candidate. The job appends the short
commit hash to the label. To compare the current heads, submit each once.

```sh
just queue master "$(git ls-remote https://github.com/bitcoin/bitcoin refs/heads/master | cut -f1)"
just queue pr201 "$(gh pr view 201 --repo bitcoin-dev-tools/benchcoin --json headRefOid --jq .headRefOid)" https://github.com/bitcoin-dev-tools/benchcoin
just status
just logs
```

To queue the current commit of a Bitcoin Core checkout on the workstation, run
`just queue-local my-feature /path/to/checkout`. Commit any edits you want to
measure first. When asked to benchmark a local branch, locate its checkout with
`git -C /home/will/src/core/bitcoin/bitcoin worktree list`, verify the branch,
commit and working tree status, then run the recipe and report the job ID and
SHA. If there are uncommitted edits, check
which changes the user wants measured before submitting.

The first push transfers the commit and its history to a private
bare repository at `/srv/bench/local.git` on Beelink. Later pushes reuse those
objects. Each queued commit has its own ref, so you can amend the branch or
disconnect the workstation once submission finishes. Results and series labels
appear on the usual public dashboard.

The worker runs jobs in submission order. Queued jobs persist in
`/srv/bench/queue.sqlite` across logouts and reboots. Submit while a previous
job is building or measuring. If a reboot interrupts a running job, check its
logs before resubmitting. Resubmission measures again using the verified staged
binary. Compare the same corpus, toolchain and flags. Alternate baseline and
candidate for repeats and report their count and spread. Keep profiling and other builds off
the machine while timing a run.

Follow a running node from the workstation with
`ssh -t will@beelink 'tail -F /srv/bench/baseline/runs/RUN_ID/debug.log'`
(replace `RUN_ID` with the directory name, and `baseline` with the job's
experiment). Finished logs are compressed. Use
`zcat baseline/runs/RUN_ID/debug.log.gz | tail` after `just ssh`. For failures
inspect the journal, `runs/RUN_ID/result.tsv` and `memory.events`. Check
`oom_kill` before attributing exit 137 to memory pressure.

Runs continue offline if Beelink loses its network. Its AQC113 Ethernet card
has dropped its link under load without recovering. The minutely
`ethernet-watchdog` service rebinds the card's driver after two checks without
a link, and logs the card's temperature otherwise. Read
`journalctl -u ethernet-watchdog` after an outage.

## What runs

The worker builds the exact commit on Beelink using pinned Bix Clang with
ccache, Ninja and `RelWithDebInfo`. The build enables IPC and embedded ASMap
and disables bench, tests and ZMQ. Check `bin/<series>.build` and
`bin/<series>.cmake` for provenance. Inspect cache reuse from the workstation.

```sh
ssh will@beelink 'cd /srv/bench && nix develop ./profiles/bix-clang-eef14ae --command ccache -s'
```

Each queued job rebuilds mainnet chainstate offline from genesis to height
950,000 once for every profile of one experiment. An experiment is a directory
under `/srv/bench` with its own `profiles.tsv`, `runs/`, `results.tsv`,
`commentary.md`, `chart_notes.md` and page. `experiments/NAME/` here holds its
`profiles.tsv` and a one-line `description`, which a switch links into
`/srv/bench/NAME/`. Every page links to
https://benchmarks.fish.foo/experiments/, which lists each experiment with its
description and run count. Jobs go to `baseline` unless they name another
experiment. Measure new branches there. Anything that changes the profiles,
flags or hardware belongs in a new experiment: add `experiments/NAME/` with both
files and deploy before queuing.

`baseline` runs all of its profiles with `-par=16` and no swap: `ssd-24000`
(`-dbcache=24000`, uncapped memory), `ssd-4000` (`-dbcache=4000`, 8G
`MemoryMax`) and `ssd-450` (`-dbcache=450`, 4G `MemoryMax`). Its profile names
omit the cap, so remove uncapped runs from a capped profile rather than mixing
them. A profile's `cpus` column pins its runs to those CPUs through
`AllowedCPUs`, and `all` leaves them unpinned. `resources` measures
`-dbcache=4000` under 8G and 16G caps on 4, 8 and 12 cores. Every cell keeps
the four Zen 5 cores (CPUs 0-3) and adds Zen 5c cores (CPUs 4-11), one thread
per core, with `-par` and `-prevoutfetchthreads` equal to the core count.

To run some profiles only, pass them after the repository, and name any other
experiment after them, for example
`just queue master "$sha" https://github.com/bitcoin/bitcoin "ssd-4000 ssd-450"`
or `just queue master "$sha" https://github.com/bitcoin/bitcoin "" resources`.
Start full runs only through the queue. A NixOS switch starts the worker, and
`run_matrix.sh` started by hand would contend with it for the benchmark lock.
The Ryzen AI 9 HX 470 has 32 GiB installed, of which 4 GiB is reserved for
graphics. `run_one.sh` sets `-prevoutfetchthreads` to the profile's `par` and
enables `-connectwindow=64` when the binary supports them. Give changed flags a distinct series label.
Check the flush parser against the logs when testing a new coins DB backend.

For a manual 50,000-block smoke check, use an idle worker and an existing
staged binary. Set `series` to its filename after `just ssh`. Set
`EXPERIMENT_DIR` and `PROFILE` to check another experiment's profile.

```sh
SMOKE=1 ./run_one.sh "$series" "bin/$series" ssd 24000 none all 16 50000
SMOKE=1 EXPERIMENT_DIR=/srv/bench/resources PROFILE=8g-4c ./run_one.sh "$series" "bin/$series" ssd 4000 8G 0-3 4 50000
```

Smoke checks stay out of the full results table. Manual experiments can use
`EXTRA_ARGS="-coinsdb=hashed"` on revisions supporting that backend. Preserve each runner script
until its process exits.

## Corpus and results

The Crucial 1 TB disk holds `/mnt/data/bitcoin/blocks` and `/mnt/data/seed-index`.
Both trees belong to `will` because Core opens the last block and undo files for
writing during shutdown. Preserve this reference corpus. When replacing it,
use matching block, undo, XOR key and index files from one stopped archival
node or consistent snapshot, verify the SHA-256 manifest and update
`/mnt/data/corpus-id` with the source, height, tip and index version.

The Samsung 990 PRO holds `/srv/bench`. Paths under `runs/` below are
relative to an experiment directory. Each `runs/<id>/data` gets a fresh
seed index and chainstate. The runner drops the page cache before starting
bitcoind, so files cached by an earlier run cannot serve reads outside a run's
memory cap. Never drop it during a run. Successful runs discard the datadir
unless `KEEP_DATA=1`. `env.txt` records the binary, flags, device mapping and
corpus.
Keep `results.tsv` append-only. Record exclusions in `runs/<id>/notes.md`.

Compare `connect_s` (first to final UpdateTip) and `wall_s` (through shutdown).
Use the 25k-block milestones and five-second cgroup samples to locate a
difference. Compare anonymous memory with total memory including page cache,
chainstate I/O with block reads, and inspect major faults, PSI stalls, flush
count/time and final chainstate size before attributing a speedup.

## Publish and analyse

Beelink serves https://benchmarks.fish.foo/ through nginx and a
systemd-managed Cloudflare Tunnel. Live progress comes from `/api/status.json`.
Full runs regenerate their experiment's chart PNGs, summary and page, in
`/srv/bench-public` for the baseline at https://benchmarks.fish.foo/ and in
`/srv/bench-public/NAME` for any other at https://benchmarks.fish.foo/NAME/.
The report discovers cache profiles from recorded runs, including one-off
settings such as `ssd-8000`. The comparison table groups cache profiles by the
binary SHA-256 recorded in `env.txt`, lists options beyond those shared by
every run, and shows the count and range of repeated runs. See `results.tsv`
for milestones and resource usage. The charts use one colour per commit
across cache profiles and show the latest successful run for each commit and
profile. The first publish after a run reads its `debug.log.gz` for about 30
seconds and caches bench stage times, inputs and LevelDB stalls per 25k
blocks in `runs/<id>/log_stats.json`. Delete that file after changing what
`publish.py` extracts.
Keep the single-column charts and collapsible notes. Put public findings in
each experiment's `commentary.md`, such as `/srv/bench/baseline/commentary.md`,
and per-chart interpretations in its `chart_notes.md` under `## filename.png`
headings. After editing, regenerate that page between measurements.

```sh
ssh will@beelink '/run/current-system/sw/bin/python3 /srv/bench/publish.py /srv/bench/baseline'
```

## Live P2P IBD experiment (`ibd`)

Live mainnet P2P IBD runs (such as `0 -> 850,000` on `runner-root`) publish under
`https://benchmarks.fish.foo/ibd/` via `experiments/ibd/` (`kind = live-ibd`),
`workspace/import_ibd_run.py`, and `workspace/publish_ibd.py`. `publish.py`
delegates to `publish_ibd.py` automatically when `kind` contains `live-ibd`.

To benchmark a new build and add it to the `ibd` charts:

1. Start from an empty datadir and blocksdir on `runner-root` (wipe `peers.dat`
   and `anchors.dat` too) and run with `-debug=net -debug=coindb -debug=bench
   -logthreadnames=1 -logtimemicros=1 -shrinkdebugfile=0` and a `results.txt`
   recording `start`, `commit`, `end`, `elapsed_seconds`, and `exit_code`.
2. Before wiping `debug.log` after completion, run from this directory:

```sh
just import-ibd <label> <branch>
```

That streams `workspace/import_ibd_run.py` to `runner-root`, extracts a compact
`ibd_stats.json` (~40 KB, per-25k-block windows, peer ramp, top peer byte share,
stalls/hedges/pauses, `[bench]` connect times, and `[coindb]` flushes), imports
it into `/srv/bench/ibd/runs/<run_id>/ibd_stats.json` plus
`/srv/bench/ibd/results.tsv` on Beelink, and republishes `/srv/bench-public/ibd/`.

Edit `/srv/bench/ibd/commentary.md` or `/srv/bench/ibd/chart_notes.md` and run
`just publish-ibd` to refresh narrative notes without re-importing.
