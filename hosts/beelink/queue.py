#!/usr/bin/env python3
"""Submit and run Bitcoin Core benchmarks in FIFO order."""

import argparse
import fcntl
from pathlib import Path
import re
import sqlite3
import subprocess
import time
from urllib.parse import urlsplit

WORKSPACE = Path("/srv/bench")


def work(db):
    # Keep this lock in the child too. A replacement worker waits for any
    # surviving build or benchmark before claiming the next queue entry.
    with (WORKSPACE / ".queue-worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        db.execute("UPDATE jobs SET state = 'interrupted' WHERE state = 'running'")
        while True:
            job = db.execute(
                "SELECT id, label, revision, repo FROM jobs "
                "WHERE state = 'queued' ORDER BY id LIMIT 1"
            ).fetchone()
            if job is None:
                time.sleep(2)
                continue

            job_id, label, revision, repo = job
            db.execute("UPDATE jobs SET state = 'running' WHERE id = ?", (job_id,))
            print(f"Starting job {job_id} {label} at {revision}", flush=True)
            result = subprocess.run(
                [WORKSPACE / "build-and-run.sh", label, revision, repo],
                cwd=WORKSPACE, pass_fds=(lock.fileno(),), check=False,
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

    # Each queue transition is a single committed statement. A crashed job
    # has an unknown outcome and is left for the operator to resubmit.
    db = sqlite3.connect(WORKSPACE / "queue.sqlite", isolation_level=None)
    db.execute(
        "CREATE TABLE IF NOT EXISTS jobs (id INTEGER PRIMARY KEY, label TEXT NOT NULL, "
        "revision TEXT NOT NULL, repo TEXT NOT NULL, state TEXT NOT NULL, exit_code INTEGER)"
    )
    if args.command == "submit":
        row = db.execute(
            "INSERT INTO jobs(label, revision, repo, state) VALUES (?, ?, ?, 'queued')",
            (args.label, args.revision.lower(), args.repo),
        )
        print(f"Queued job {row.lastrowid} {args.label} at {args.revision.lower()}")
    elif args.command == "status":
        print("ID\tSTATE\tEXIT\tLABEL\tREVISION\tREPO")
        for job_id, state, code, label, revision, repo in db.execute(
            "SELECT id, state, exit_code, label, revision, repo FROM jobs ORDER BY id"
        ):
            print(job_id, state, code if code is not None else "-", label, revision, repo, sep="\t")
    else:
        work(db)


if __name__ == "__main__":
    main()
