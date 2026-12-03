#!/usr/bin/env python3
"""Submit and run Bitcoin Core benchmarks in FIFO order."""

import argparse
import fcntl
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import time
from urllib.parse import urlsplit

WORKSPACE = Path("/srv/bench")


def experiment_dir(name):
    return WORKSPACE if name == "main" else WORKSPACE / name


def work(db):
    # Keep this lock in the child too. A replacement worker waits for any
    # surviving build or benchmark before claiming the next queue entry.
    with (WORKSPACE / ".queue-worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        db.execute("UPDATE jobs SET state = 'interrupted' WHERE state = 'running'")
        while True:
            job = db.execute(
                "SELECT id, label, revision, repo, profiles, experiment FROM jobs "
                "WHERE state = 'queued' ORDER BY id LIMIT 1"
            ).fetchone()
            if job is None:
                time.sleep(2)
                continue

            job_id, label, revision, repo, profiles, experiment = job
            db.execute("UPDATE jobs SET state = 'running' WHERE id = ?", (job_id,))
            print(f"Starting job {job_id} {label} at {revision} for {profiles or 'all profiles'} "
                  f"in {experiment}", flush=True)
            # run_matrix.sh runs every profile when PROFILES is empty.
            result = subprocess.run(
                [WORKSPACE / "build-and-run.sh", label, revision, repo],
                cwd=WORKSPACE, pass_fds=(lock.fileno(),), check=False,
                env={**os.environ, "PROFILES": profiles,
                     "EXPERIMENT_DIR": str(experiment_dir(experiment))},
            )
            state = "done" if result.returncode == 0 else "failed"
            db.execute(
                "UPDATE jobs SET state = ?, exit_code = ? WHERE id = ?",
                (state, result.returncode, job_id),
            )
            print(f"Job {job_id} {state} (exit {result.returncode})", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    submit = commands.add_parser("submit")
    submit.add_argument("label")
    submit.add_argument("revision")
    submit.add_argument("--repo", default="https://github.com/bitcoin/bitcoin")
    submit.add_argument("--profiles", default="", help="space-separated profiles to run; default all")
    submit.add_argument("--experiment", default="main", help="directory under /srv/bench, or main")
    commands.add_parser("status")
    commands.add_parser("work")
    args = parser.parse_args()
    if args.command == "submit":
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", args.label):
            parser.error("Use a series label containing letters, digits, '.', '_' or '-'.")
        if not re.fullmatch(r"[a-fA-F0-9]{40}", args.revision):
            parser.error("Use a full 40-character Git commit ID.")
        url = urlsplit(args.repo)
        if args.repo != str(WORKSPACE / "local.git") and (
            url.scheme != "https" or not url.hostname or url.username or url.password
        ):
            parser.error("Use an HTTPS repository URL without credentials or /srv/bench/local.git.")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", args.experiment) or not (
            experiment_dir(args.experiment) / "profiles.tsv"
        ).exists():
            parser.error(f"No experiment {args.experiment} with a profiles.tsv under {WORKSPACE}.")
        with (experiment_dir(args.experiment) / "profiles.tsv").open() as f:
            known = {line.split("\t")[0] for line in f if not line.startswith(("profile\t", "#"))}
        if unknown := set(args.profiles.split()) - known:
            parser.error(f"Unknown profiles {' '.join(sorted(unknown))}; profiles.tsv has {' '.join(sorted(known))}.")

    # Each queue transition is a single committed statement. A crashed job
    # has an unknown outcome and is left for the operator to resubmit.
    db = sqlite3.connect(WORKSPACE / "queue.sqlite", isolation_level=None)
    db.execute(
        "CREATE TABLE IF NOT EXISTS jobs (id INTEGER PRIMARY KEY, label TEXT NOT NULL, "
        "revision TEXT NOT NULL, repo TEXT NOT NULL, state TEXT NOT NULL, exit_code INTEGER, "
        "profiles TEXT NOT NULL, experiment TEXT NOT NULL)"
    )
    if args.command == "submit":
        row = db.execute(
            "INSERT INTO jobs(label, revision, repo, state, profiles, experiment) "
            "VALUES (?, ?, ?, 'queued', ?, ?)",
            (args.label, args.revision.lower(), args.repo, " ".join(args.profiles.split()),
             args.experiment),
        )
        print(f"Queued job {row.lastrowid} {args.label} at {args.revision.lower()} in {args.experiment}")
    elif args.command == "status":
        print("ID\tSTATE\tEXIT\tLABEL\tREVISION\tREPO\tEXPERIMENT\tPROFILES")
        for job_id, state, code, label, revision, repo, experiment, profiles in db.execute(
            "SELECT id, state, exit_code, label, revision, repo, experiment, profiles FROM jobs ORDER BY id"
        ):
            print(job_id, state, code if code is not None else "-", label, revision, repo,
                  experiment, profiles or "all", sep="\t")
    else:
        work(db)


if __name__ == "__main__":
    main()
