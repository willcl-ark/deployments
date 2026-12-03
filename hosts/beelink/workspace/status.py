#!/usr/bin/env python3
"""Serve live measurements for the Beelink benchmark dashboard."""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

WORKSPACE = Path("/srv/bench")
PUBLIC = Path("/srv/bench-public")


def active_target(run):
    # The runner leaves its PID on disk. A reused PID must still belong to
    # the process with this run's private datadir.
    try:
        pid = int((run / "pid").read_text())
        args = (Path("/proc") / str(pid) / "cmdline").read_bytes().split(b"\0")
        if os.fsencode(f"-datadir={run}/data") in args:
            for arg in args:
                if arg.startswith(b"-stopatheight="):
                    return int(arg.split(b"=", 1)[1])
    except (OSError, ValueError):
        pass
    return None


def last_sample(run):
    # Read only the end of the file, including the previous complete row
    # when a new sample is being appended.
    try:
        with (run / "samples.tsv").open("rb") as source:
            source.seek(max(0, os.fstat(source.fileno()).st_size - 4096))
            lines = source.read().split(b"\n")[:-1]
    except FileNotFoundError:
        lines = []
    for line in reversed(lines):
        fields = line.split(b"\t")
        if len(fields) == 17 and fields[1].isdigit():
            return {
                "t_rel_s": float(fields[0]),
                "height": int(fields[1]),
                "cg_gib": int(fields[2]) / 2**30,
                "anon_gib": int(fields[3]) / 2**30,
                "cs_r_gb": int(fields[6]) / 1e9,
                "cs_w_gb": int(fields[7]) / 1e9,
                "psi_mem_full": float(fields[13]),
                "psi_io_full": float(fields[14]),
            }
    return dict.fromkeys(("t_rel_s", "height", "cg_gib", "anon_gib", "cs_r_gb",
                          "cs_w_gb", "psi_mem_full", "psi_io_full"), 0)


def read_status():
    # Each page reloads when any report changes, so one value serves them all.
    reports = [*PUBLIC.glob("index.html"), *PUBLIC.glob("*/index.html")]
    mtime = max((report.stat().st_mtime for report in reports), default=0)
    for run in sorted(WORKSPACE.glob("*/runs/*"), key=lambda run: run.name, reverse=True):
        if (run / "result.tsv").exists():
            continue
        target = active_target(run)
        if target:
            sample = last_sample(run)
            return {"active": True, "report_mtime": mtime, "run_id": run.name,
                    "experiment": run.parent.parent.name,
                    "target_height": target, "progress": min(1, sample["height"] / target),
                    **sample}
    return {"active": False, "report_mtime": mtime}


class StatusHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.partition("?")[0] != "/api/status.json":
            self.send_error(404)
            return
        payload = json.dumps(read_status()).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    do_HEAD = do_GET


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8081), StatusHandler).serve_forever()
