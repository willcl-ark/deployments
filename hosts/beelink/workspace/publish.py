#!/usr/bin/env python3
"""Generate comparison charts, automated analysis, summary markdown, and HTML report for the Beelink benchmark workspace."""

import csv
import datetime
import gzip
import hashlib
import html
import json
from tempfile import TemporaryDirectory
import re
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


PROFILE_ORDER = []
PROFILE_TITLES = {}

PAGE_CSS = """    :root {
      --bg: #0f1117;
      --surface: #171a22;
      --surface-2: #1e222d;
      --border: #282d3a;
      --text: #e6e9ef;
      --muted: #98a2b3;
      --accent: #58a6ff;
      --pos: #3fb950;
      --neg: #f85149;
    }
    @media (prefers-color-scheme: light) {
      :root {
        --bg: #f6f8fa;
        --surface: #ffffff;
        --surface-2: #f3f5f8;
        --border: #d0d7de;
        --text: #1f2328;
        --muted: #656d76;
        --accent: #0969da;
        --pos: #1a7f37;
        --neg: #cf222e;
      }
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      padding: 20px 24px 36px;
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    .wrap { max-width: 1560px; margin: 0 auto; }
    header {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: baseline;
      gap: 12px;
      margin-bottom: 16px;
      padding-bottom: 14px;
      border-bottom: 1px solid var(--border);
    }
    h1 { margin: 0; font-size: 1.45rem; }
    h2 { margin: 0 0 12px 0; font-size: 1.08rem; }
    h3 { margin: 14px 0 6px 0; font-size: 0.98rem; }
    h4 { margin: 12px 0 4px 0; font-size: 0.92rem; color: var(--accent); }
    .section-head {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      margin-bottom: 10px;
    }
    .section-head h2 { margin: 0; }
    .meta { color: var(--muted); font-size: 0.88rem; display: flex; flex-wrap: wrap; gap: 12px; align-items: center; }
    .meta a { color: var(--accent); text-decoration: none; }
    .meta a:hover { text-decoration: underline; }
    .pill {
      display: inline-block;
      padding: 3px 10px;
      border-radius: 999px;
      font-size: 0.82rem;
      border: 1px solid var(--border);
      background: var(--surface);
    }
    .pill.warn { border-color: var(--neg); color: var(--neg); }
    .badge {
      display: inline-block;
      padding: 1px 6px;
      border-radius: 4px;
      font-size: 0.72rem;
      font-weight: 600;
      margin-left: 5px;
      vertical-align: middle;
    }
    .badge.fail { background: rgba(248, 81, 73, 0.18); color: var(--neg); }
    #live-banner {
      margin-bottom: 16px;
      padding: 11px 16px;
      border-radius: 10px;
      border: 1px solid var(--border);
      background: var(--surface);
      font-size: 0.91rem;
      display: none;
    }
    #live-banner.visible { display: block; }
    #live-banner a { color: var(--accent); }
    .dot {
      display: inline-block;
      width: 9px;
      height: 9px;
      border-radius: 50%;
      background: var(--pos);
      margin-right: 8px;
      vertical-align: middle;
    }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 16px 18px;
      margin-bottom: 18px;
    }
    .table-wrap { overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; font-size: 0.87rem; }
    th, td { padding: 7px 10px; border-bottom: 1px solid var(--border); text-align: left; white-space: nowrap; }
    th { color: var(--muted); font-weight: 600; font-size: 0.79rem; text-transform: uppercase; letter-spacing: 0.03em; }
    th.num, td.num { text-align: right; font-variant-numeric: tabular-nums; }
    .muted { color: var(--muted); }
    .pos { color: var(--pos); font-weight: 600; }
    .neg { color: var(--neg); font-weight: 600; }
    code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.85em; }
    .charts-stack {
      display: flex;
      flex-direction: column;
      gap: 20px;
      margin-bottom: 20px;
    }
    .chart-card {
      margin: 0;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      overflow: hidden;
    }
    .chart-card figcaption {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 10px 16px;
      border-bottom: 1px solid var(--border);
      background: var(--surface-2);
      font-weight: 600;
      font-size: 0.94rem;
    }
    .chart-card figcaption a { color: var(--accent); font-weight: 500; font-size: 0.84rem; text-decoration: none; }
    .chart-card figcaption a:hover { text-decoration: underline; }
    .chart-card img { display: block; width: 100%; height: auto; background: #ffffff; }
    .chart-notes {
      border-top: 1px solid var(--border);
      background: var(--surface-2);
    }
    .chart-notes > summary {
      cursor: pointer;
      padding: 9px 16px;
      font-size: 0.85rem;
      font-weight: 500;
      color: var(--muted);
      list-style: none;
      display: flex;
      align-items: center;
      gap: 8px;
      user-select: none;
    }
    .chart-notes > summary::-webkit-details-marker { display: none; }
    .chart-notes > summary::before {
      content: "\\25B8";
      font-size: 0.78rem;
      color: var(--accent);
      transition: transform 0.15s ease;
    }
    .chart-notes[open] > summary::before { transform: rotate(90deg); }
    .chart-notes > summary:hover { color: var(--text); }
    .chart-notes-body {
      padding: 6px 20px 14px 20px;
      border-top: 1px solid var(--border);
      background: var(--surface);
      font-size: 0.9rem;
      line-height: 1.55;
    }
    .chart-notes-body ul, .chart-notes-body ol { margin: 6px 0; padding-left: 20px; }
    .chart-notes-body li { margin-bottom: 6px; }
    .chart-notes-body p { margin: 6px 0; }
    .analysis-toggle { padding: 0; overflow: hidden; }
    .analysis-summary {
      cursor: pointer;
      padding: 13px 18px;
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      list-style: none;
      user-select: none;
      background: var(--surface-2);
    }
    .analysis-summary::-webkit-details-marker { display: none; }
    .analysis-summary .summary-title {
      font-size: 1.02rem;
      font-weight: 600;
      display: inline-flex;
      align-items: center;
      gap: 8px;
    }
    .analysis-summary .summary-title::before {
      content: "\\25B8";
      font-size: 0.85rem;
      color: var(--accent);
      transition: transform 0.15s ease;
    }
    .analysis-toggle[open] > .analysis-summary .summary-title::before { transform: rotate(90deg); }
    .cg-wrap { overflow-x: auto; padding: 12px 14px 14px; }
    .cg-inner { position: relative; min-width: 760px; }
    .cg-svg-layer { position: absolute; top: 0; left: 210px; pointer-events: none; z-index: 2; }
    .cg-rows { position: relative; z-index: 1; }
    .cg-row {
      display: flex; align-items: center; gap: 0;
      border-radius: 5px; padding: 0 8px 0 0;
      font-size: 0.85rem; line-height: 1.2;
    }
    .cg-row:hover { background: rgba(255, 255, 255, 0.035); }
    .cg-row-ref { background: rgba(255, 255, 255, 0.025); }
    .cg-refs {
      width: 210px; flex: 0 0 210px;
      display: flex; justify-content: flex-end; align-items: center; gap: 5px;
      padding-right: 6px; box-sizing: border-box;
    }
    .cg-ref {
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 0.74rem; font-weight: 600;
      padding: 2px 7px; border-radius: 999px; border: 1px solid;
      white-space: nowrap;
    }
    .cg-rail-spacer { flex: 0 0 auto; }
    .cg-msg {
      flex: 1 1 auto; min-width: 0;
      display: flex; align-items: center; gap: 8px;
      padding-left: 8px; white-space: nowrap; overflow: hidden;
    }
    .cg-sha { color: var(--muted); font-size: 0.78rem; flex: 0 0 auto; }
    .cg-text { overflow: hidden; text-overflow: ellipsis; color: var(--text); }
    .cg-row-ref .cg-text { font-weight: 600; }
    .cg-run {
      margin-left: auto; flex: 0 0 auto;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 0.74rem; font-weight: 600;
      color: var(--pos); background: rgba(63, 185, 80, 0.12);
      border: 1px solid rgba(63, 185, 80, 0.35);
      padding: 1px 7px; border-radius: 999px;
    }
    .analysis-summary .summary-hint { font-weight: 400; font-size: 0.84rem; color: var(--muted); }
    .analysis-body { padding: 14px 18px 18px; border-top: 1px solid var(--border); }
    .analysis-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(460px, 1fr));
      gap: 20px;
      margin-top: 8px;
    }
    .analysis-col {
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 14px 16px;
      font-size: 0.9rem;
    }
    .analysis-col .subhead {
      margin: 0 0 10px 0;
      padding-bottom: 6px;
      border-bottom: 1px solid var(--border);
      font-size: 0.86rem;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--muted);
    }
    .analysis-col ul, .analysis-col ol { margin: 6px 0 10px 0; padding-left: 20px; }
    .analysis-col li { margin-bottom: 6px; }
    .analysis-col p { margin: 6px 0 10px 0; }
    .analysis-col blockquote {
      margin: 8px 0;
      padding: 6px 12px;
      border-left: 3px solid var(--accent);
      color: var(--muted);
    }
    .auto-profile { margin-bottom: 12px; }
    .auto-profile h3 { margin: 0 0 6px 0; }
    footer { margin-top: 16px; color: var(--muted); font-size: 0.82rem; }
"""

PALETTE = [
    "#9467bd",
    "#ff7f0e",
    "#17becf",
    "#e377c2",
    "#8c564b",
    "#bcbd22",
    "#0d9488",
    "#6366f1",
]


def load_results(base: Path):
    tsv = base / "results.tsv"
    if not tsv.exists():
        return []
    rows = []
    with open(tsv, newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            if r.get("rc") != "0":
                continue
            rows.append(r)
    return rows


def chart_series(rows):
    """Choose one legend label per clean Git revision reported by bitcoind."""
    labels = {}
    series = {}
    for row in sorted(rows, key=lambda row: not is_master(row["branch"])):
        branch = row["branch"]
        version = re.fullmatch(r"v\d+\.\d+\.\d+-([0-9a-f]{7,40})", row["version"])
        if version:
            revision = version[1]
            prefix = branch.removesuffix("-" + revision).removesuffix("-dbcache" + row["dbcache"])
            series[row["run_id"]] = labels.setdefault(revision, f"{prefix}-{revision}")
        else:
            series[row["run_id"]] = branch
    return series


def index_runs(successes, failures, series=None):
    branches = []
    latest = {}
    failed = {}
    for rows, index in ((successes, latest), (failures, failed)):
        for row in rows:
            branch = series[row["run_id"]] if series is not None else row["branch"]
            key = (branch, row["profile"])
            if index is failed and key in latest:
                continue
            index[key] = row
            if branch not in branches:
                branches.append(branch)
    branches.sort(key=lambda b: not is_master(b))
    return branches, latest, failed


def load_failed_runs(base: Path, stop_height):
    failed = []
    for result_path in sorted((base / "runs").glob("*/result.tsv")):
        if re.search(r"-h[0-9]+$", result_path.parent.name):
            continue  # Short runs are smoke tests.
        with result_path.open(newline="") as f:
            row = next(csv.DictReader(f, delimiter="\t"), None)
        if row is not None and (row["rc"] != "0" or int(row["height"]) < stop_height):
            failed.append(row)
    return failed


def load_milestones(base: Path, run_id: str):
    p = base / "runs" / run_id / "milestones.tsv"
    if not p.exists():
        return [], []
    hs, ts = [], []
    with open(p, newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            hs.append(int(r["height"]))
            ts.append(float(r["t_connect_s"]))
    return hs, ts


def load_samples(base: Path, run_id: str):
    """Load 5s cgroup samples, clamping transient height=0 readings during flushes."""
    p = base / "runs" / run_id / "samples.tsv"
    if not p.exists():
        return []
    out = []
    max_h = 0
    with open(p, newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            try:
                raw_h = int(r["height"])
                if raw_h == 0 and max_h > 0:
                    h = max_h
                else:
                    if raw_h > max_h:
                        max_h = raw_h
                    h = max_h
                out.append({
                    "t": float(r["t_rel_s"]),
                    "h": h,
                    "cg_gb": float(r["cg_mem_B"]) / 1073741824.0,
                    "anon_gb": float(r["anon_B"]) / 1073741824.0,
                    "file_gb": float(r["file_B"]) / 1073741824.0,
                    "cs_r_gb": float(r["cs_rbytes"]) / 1e9,
                    "cs_w_gb": float(r["cs_wbytes"]) / 1e9,
                    "cs_rios": float(r.get("cs_rios", 0) or 0),
                    "cs_wios": float(r.get("cs_wios", 0) or 0),
                    "blk_r_gb": float(r["blk_rbytes"]) / 1e9,
                    "dirty_gb": float(r["file_dirty_B"]) / 1073741824.0,
                    "majflt": float(r["pgmajfault"]),
                    "refault": float(r.get("refault_file", 0) or 0),
                    "psi_io": float(r["psi_io_full"]),
                    "psi_mem": float(r["psi_mem_full"]),
                    "cs_mb": float(r["cs_MB"]),
                    "cs_files": int(float(r.get("cs_files", 0) or 0)),
                })
            except (ValueError, KeyError):
                continue
    return out


def load_flushes(base: Path, run_id: str):
    """Return list of (height, coins, flush_s) per nonzero flush, cached in flushes.tsv."""
    run_dir = base / "runs" / run_id
    cache_path = run_dir / "flushes.tsv"
    if cache_path.exists():
        out = []
        with open(cache_path, newline="") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                out.append((int(r["height"]), int(r["coins"]), float(r["flush_s"])))
        return out

    log_gz = run_dir / "debug.log.gz"
    log_raw = run_dir / "debug.log"
    if not log_gz.exists() and not log_raw.exists():
        return []

    ts_re = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+)Z ")
    h_re = re.compile(r"UpdateTip:.*? height=(\d+) ")
    flush_re = re.compile(r"write coins cache to (?:disk|hashed coinsdb) \((\d+) out of \d+ cached coins\) completed \(([0-9.]+)ms\)")
    run_re = re.compile(r"Committed a run of (\d+) changed transaction outputs")

    def parse_ts(line):
        m = ts_re.match(line)
        return datetime.datetime.fromisoformat(m.group(1) + "+00:00").timestamp() if m else None

    std_flushes = []
    pr201_flushes = []
    cur_h = 0
    in_pr201 = False
    t_start = None
    coins_acc = 0

    opener = (lambda p: gzip.open(p, "rt", errors="ignore")) if log_gz.exists() else (lambda p: open(p, "r", errors="ignore"))
    src = log_gz if log_gz.exists() else log_raw
    with opener(src) as f:
        for line in f:
            if "UpdateTip:" in line:
                m = h_re.search(line)
                if m:
                    cur_h = int(m.group(1))
            elif "write coins cache to " in line and "completed" in line:
                m = flush_re.search(line)
                if m and int(m.group(1)) > 0:
                    std_flushes.append((cur_h, int(m.group(1)), float(m.group(2)) / 1000.0))
            elif "Writing chainstate to disk: flush mode=" in line:
                in_pr201 = True
                t_start = parse_ts(line)
                coins_acc = 0
            elif in_pr201 and "FlushStateToDisk: write block index to disk completed" in line:
                t_start = parse_ts(line)
            elif in_pr201 and "Committed a run of " in line:
                m = run_re.search(line)
                if m:
                    coins_acc += int(m.group(1))
                if line.rstrip().endswith(", final"):
                    t_end = parse_ts(line)
                    if coins_acc > 0 and t_start is not None and t_end is not None:
                        pr201_flushes.append((cur_h, coins_acc, max(0.0, t_end - t_start)))
                    in_pr201 = False
            elif in_pr201 and "Coins write-out run landed:" in line:
                t_end = parse_ts(line)
                if coins_acc > 0 and t_start is not None and t_end is not None:
                    pr201_flushes.append((cur_h, coins_acc, max(0.0, t_end - t_start)))
                in_pr201 = False

    out = std_flushes if std_flushes else pr201_flushes
    try:
        with open(cache_path, "w") as wf:
            wf.write("height\tcoins\tflush_s\n")
            for h, c, s in out:
                wf.write(f"{h}\t{c}\t{s:.4f}\n")
    except OSError:
        pass
    return out


def load_cache_density(base: Path, run_id: str):
    """Return {height, reported_mib, txo} near height 949k from debug.log.gz, cached in cache_density.json."""
    run_dir = base / "runs" / run_id
    cache_path = run_dir / "cache_density.json"
    if cache_path.exists():
        try:
            return json.loads(cache_path.read_text())
        except Exception:
            pass

    log_gz = run_dir / "debug.log.gz"
    log_raw = run_dir / "debug.log"
    if not log_gz.exists() and not log_raw.exists():
        return None

    tip_re = re.compile(r"UpdateTip:.*? height=(\d+) .*?cache=([0-9.]+)MiB\((\d+)txo\)")
    chosen = None
    last_seen = None
    opener = (lambda p: gzip.open(p, "rt", errors="ignore")) if log_gz.exists() else (lambda p: open(p, "r", errors="ignore"))
    src = log_gz if log_gz.exists() else log_raw
    with opener(src) as f:
        for line in f:
            if "UpdateTip:" not in line:
                continue
            m = tip_re.search(line)
            if not m:
                continue
            h = int(m.group(1))
            rec = {"height": h, "reported_mib": float(m.group(2)), "txo": int(m.group(3))}
            last_seen = rec
            if h == 949000:
                chosen = rec
                break
    res = chosen or last_seen
    if res:
        try:
            cache_path.write_text(json.dumps(res))
        except OSError:
            pass
    return res


LOG_WINDOW = 25000


def load_log_stats(base: Path, run_id: str):
    """Summarise debug.log per 25k-block window, cached in log_stats.json.

    Returns bench stage seconds keyed by stage name, verified inputs, LevelDB
    write stalls and compaction output per window.
    """
    run_dir = base / "runs" / run_id
    cache_path = run_dir / "log_stats.json"
    if cache_path.exists():
        return json.loads(cache_path.read_text())
    log_gz = run_dir / "debug.log.gz"
    if not log_gz.exists():
        return None

    bench_re = re.compile(r"\[bench\] +- ([^:]+): ([0-9.]+)ms")
    tip_re = re.compile(r"UpdateTip:.*? height=(\d+) ")
    txins_re = re.compile(r"Verify (\d+) txins")
    compacted_re = re.compile(r"Compacted .* => (\d+) bytes")
    stats = {"window": LOG_WINDOW, "stages": {}, "txins": {}, "l0_stalls": {}, "memtable_stalls": {},
             "compacted_bytes": {}}

    def add(name, window, value):
        stats[name][window] = stats[name].get(window, 0) + value

    height = 0
    with gzip.open(log_gz, "rt", errors="ignore") as f:
        for line in f:
            window = str(max(height - 1, 0) // LOG_WINDOW)
            if "[bench]" in line:
                m = bench_re.search(line)
                if not m:
                    continue
                stage = re.sub(r"\d+", "N", m[1].strip())
                times = stats["stages"].setdefault(stage, {})
                times[window] = times.get(window, 0.0) + float(m[2]) / 1000.0
                if stage == "Verify N txins":
                    add("txins", window, int(txins_re.search(line)[1]))
            elif "UpdateTip:" in line:
                m = tip_re.search(line)
                if m:
                    height = int(m[1])
            elif "[leveldb]" in line:
                if "Too many L0 files; waiting" in line:
                    add("l0_stalls", window, 1)
                elif "memtable full; waiting" in line:
                    add("memtable_stalls", window, 1)
                elif "Compacted " in line:
                    m = compacted_re.search(line)
                    if m:
                        add("compacted_bytes", window, int(m[1]))
    cache_path.write_text(json.dumps(stats))
    return stats


def with_failure_note(title, failed, mark):
    return f"{title} ({mark} = OOM/failed)" if failed else title


def is_master(branch):
    return branch == "master" or branch.startswith("master-")


def profile_baselines(latest):
    """Use the first successful master series with a connect time in each profile."""
    baselines = {}
    for (branch, profile), row in latest.items():
        if is_master(branch) and row["connect_s"] != "-":
            baselines.setdefault(profile, (branch, float(row["connect_s"])))
    return baselines


def make_profile_subplots(profiles):
    if len(profiles) <= 3:
        fig, axes = plt.subplots(1, len(profiles), figsize=(16.5, 5.6), sharex=True)
        return fig, list(np.atleast_1d(axes))
    nrows = (len(profiles) + 2) // 3
    fig, axes = plt.subplots(nrows, 3, figsize=(16, 4.5 * nrows), sharex=True)
    for ax in axes.flat[len(profiles):]:
        ax.remove()
    return fig, list(axes.flat[:len(profiles)])


def branch_colors(branches):
    colors = {}
    used = set()
    palette = iter(PALETTE)
    for branch in branches:
        if branch.startswith("master-") or branch == "master":
            color = "#4b5563"
        elif branch.startswith("pr201-") or branch == "pr201":
            color = "#d62728"
        else:
            color = None
        if color is None or color in used:
            color = next(palette, None)
        if color is None:
            # More series than palette entries. Probe RGB values on collision.
            rgb = int.from_bytes(hashlib.sha256(branch.encode()).digest()[:3], "big")
            color = f"#{rgb:06x}"
            while color in used or color in ("#4b5563", "#d62728"):
                rgb = (rgb + 1) % (1 << 24)
                color = f"#{rgb:06x}"
        colors[branch] = color
        used.add(color)
    return colors


def get_entry(latest, failed, b, p):
    """Return (row_dict, is_failed) for plotting both completed and OOM/failed runs."""
    if (b, p) in latest:
        return latest[(b, p)], False
    if (b, p) in failed:
        return failed[(b, p)], True
    return None, False


def run_times(successes, series):
    """Return every successful connect time per (series, profile), for repeat ranges."""
    times = {}
    for row in successes:
        times.setdefault((series[row["run_id"]], row["profile"]), []).append(float(row["connect_s"]) / 60.0)
    return times


def plot_total_time(charts: Path, branches, latest, failed, colors, times):
    present_profiles = [
        p for p in PROFILE_ORDER if any((b, p) in latest or (b, p) in failed for b in branches)
    ]
    if not present_profiles:
        return

    baselines = profile_baselines(latest)
    fig, axes = plt.subplots(1, 2, figsize=(15.5, 6.1), sharey=False)
    x = np.arange(len(present_profiles))
    width = 0.84 / max(1, len(branches))
    narrow = len(branches) >= 5
    legend_handles = {}

    # Panel 1: Connect Time (minutes)
    ax0 = axes[0]
    for i, b in enumerate(branches):
        vals, fails = [], []
        for p in present_profiles:
            r, is_fail = get_entry(latest, failed, b, p)
            v = float(r["connect_s"]) / 60.0 if r and r["connect_s"] != "-" else 0.0
            vals.append(v)
            fails.append(is_fail)
        offset = (i - (len(branches) - 1) / 2.0) * width
        bars = ax0.bar(x + offset, vals, width * 0.92, label=b, color=colors[b], alpha=0.9)
        legend_handles[b] = bars[0]
        for bar, p in zip(bars, present_profiles):
            repeat = times.get((b, p), [])
            if len(repeat) > 1:
                mid = bar.get_x() + bar.get_width() / 2.0
                ax0.vlines(mid, min(repeat), max(repeat), color="#111111", linewidth=1.2, zorder=5)
                ax0.hlines([min(repeat), max(repeat)], mid - bar.get_width() / 6, mid + bar.get_width() / 6, color="#111111", linewidth=1.2, zorder=5)
        for bar, v, is_fail, p in zip(bars, vals, fails, present_profiles):
            if is_fail and v > 0:
                bar.set_hatch("//")
                bar.set_alpha(0.55)
                bar.set_edgecolor("#111111")
            if v > 0:
                tag = f"{v:.1f}m (failed)" if (is_fail and narrow) else (f"{v:.1f}m\n(failed)" if is_fail else f"{v:.1f}m")
                repeat = times.get((b, p), [])
                if len(repeat) > 1:
                    tag += f" (n={len(repeat)})"
                ax0.annotate(
                    tag,
                    xy=(bar.get_x() + bar.get_width() / 2.0, v),
                    xytext=(0, 3),
                    textcoords="offset points",
                    ha="center",
                    va="bottom",
                    fontsize=7.2 if narrow else 8,
                    rotation=90 if narrow else 0,
                )
    ax0.margins(y=0.24 if narrow else 0.12)
    ax0.set_xticks(x)
    ax0.set_xticklabels(present_profiles, rotation=20, ha="right")
    ax0.set_ylabel("Minutes (lower is faster)")
    ax0.set_title("Connect Time to Height 950,000 (minutes)")
    ax0.grid(axis="y", alpha=0.3)

    # Panel 2: Speedup vs master (higher is faster), or wall time if master is absent
    ax1 = axes[1]
    if baselines:
        def best(branch):
            done = [(float(r["connect_s"]), p) for (b, p), r in latest.items() if b == branch and r["connect_s"] != "-"]
            return min(done, default=(0.0, None))

        master_best = min((best(b) for b in branches if is_master(b) and best(b)[1]), default=(0.0, None))
        candidates = [b for b in branches if not is_master(b)]
        x_speed = np.arange(len(present_profiles) + 1)
        speed_width = 0.84 / max(1, len(candidates))
        for i, b in enumerate(candidates):
            vals, fails, notes = [], [], []
            for p in present_profiles:
                r, is_fail = get_entry(latest, failed, b, p)
                _, tb = baselines.get(p, (None, 0.0))
                t = float(r["connect_s"]) if r and r["connect_s"] != "-" else 0.0
                vals.append(tb / t if not is_fail and tb > 0 and t > 0 else 0.0)
                fails.append(is_fail)
                notes.append("")
            t, p = best(b)
            vals.append(master_best[0] / t if t > 0 and master_best[0] > 0 else 0.0)
            fails.append(False)
            notes.append(f"\n({p})" if p else "")
            offset = (i - (len(candidates) - 1) / 2.0) * speed_width
            bars = ax1.bar(x_speed + offset, vals, speed_width * 0.92, label=b, color=colors[b], alpha=0.9)
            for bar, v, is_fail, note in zip(bars, vals, fails, notes):
                if is_fail and v > 0:
                    bar.set_hatch("//")
                    bar.set_alpha(0.55)
                    bar.set_edgecolor("#111111")
                if v > 0:
                    vstr = f"{v:.1f}x" if v >= 10.0 else f"{v:.2f}x"
                    tag = f"{vstr} (failed)" if is_fail else vstr + note
                    ax1.annotate(
                        tag,
                        xy=(bar.get_x() + bar.get_width() / 2.0, v),
                        xytext=(0, 3),
                        textcoords="offset points",
                        ha="center",
                        va="bottom",
                        fontsize=7.2 if narrow else 8,
                        rotation=90 if narrow else 0,
                    )
        ax1.axhline(1.0, color="#4b5563", linestyle=":", linewidth=1.2)
        ax1.axvline(len(present_profiles) - 0.5, color="#9ca3af", linewidth=1.0)
        ax1.margins(y=0.26 if narrow else 0.18)
        ax1.set_xticks(x_speed)
        ax1.set_xticklabels(present_profiles + [f"fastest of each\n(master: {master_best[1]})"], rotation=20, ha="right")
        ax1.set_ylabel("Speedup vs master (higher is faster)")
        ax1.set_title("Connect Speedup vs Master (dotted line = master)")
        ax1.grid(axis="y", alpha=0.3)
    else:
        for i, b in enumerate(branches):
            vals, fails = [], []
            for p in present_profiles:
                r, is_fail = get_entry(latest, failed, b, p)
                v = float(r["wall_s"]) / 60.0 if r and r["wall_s"] != "-" else 0.0
                vals.append(v)
                fails.append(is_fail)
            offset = (i - (len(branches) - 1) / 2.0) * width
            bars = ax1.bar(x + offset, vals, width * 0.92, label=b, color=colors[b], alpha=0.9)
            for bar, v, is_fail in zip(bars, vals, fails):
                if is_fail and v > 0:
                    bar.set_hatch("//")
                    bar.set_alpha(0.55)
                    bar.set_edgecolor("#111111")
                if v > 0:
                    tag = f"{v:.1f}m (failed)" if is_fail else f"{v:.1f}m"
                    ax1.annotate(
                        tag,
                        xy=(bar.get_x() + bar.get_width() / 2.0, v),
                        xytext=(0, 3),
                        textcoords="offset points",
                        ha="center",
                        va="bottom",
                        fontsize=7.2 if narrow else 8,
                        rotation=90 if narrow else 0,
                    )
        ax1.margins(y=0.24 if narrow else 0.12)
        ax1.set_xticks(x)
        ax1.set_xticklabels(present_profiles, rotation=20, ha="right")
        ax1.set_ylabel("Minutes (lower is faster)")
        ax1.set_title("Total Wall Time incl. Final Flush (minutes)")
        ax1.grid(axis="y", alpha=0.3)

    fig.suptitle(with_failure_note("Reindex-Chainstate Connect Time to Height 950,000", failed, "hatched"), fontsize=13, fontweight="bold", y=0.98)
    ordered_labels = [b for b in branches if b in legend_handles]
    fig.legend(
        [legend_handles[b] for b in ordered_labels],
        ordered_labels,
        loc="upper center",
        bbox_to_anchor=(0.5, 0.935),
        ncol=min(len(ordered_labels), 8),
        fontsize=8.5,
        frameon=True,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.87])
    fig.savefig(charts / "01_total_time_comparison.png", dpi=160)
    plt.close(fig)


def cpu_count(cpus):
    """Count the CPUs in a list such as 0-3,8."""
    count = 0
    for part in cpus.split(","):
        first, _, last = part.partition("-")
        count += int(last or first) - int(first) + 1
    return count


def plot_resource_scaling(base: Path, charts: Path, branches, latest, colors):
    """Plot connect time against the number of pinned CPUs, one line per memory cap."""
    minutes = {}
    for (branch, profile), row in latest.items():
        cpus = run_cpus(base, row)
        if cpus != "all" and row["connect_s"] != "-":
            minutes[branch, row["mem_max"], cpu_count(cpus)] = float(row["connect_s"]) / 60.0
    cores = sorted({n for _, _, n in minutes})
    if len(cores) < 2:
        return
    caps = sorted({cap for _, cap, _ in minutes}, key=lambda cap: float(re.sub(r"\D", "", cap) or "inf"))
    styles = dict(zip(caps, ["-", "--", ":", "-."]))
    master = next((b for b in branches if is_master(b)), None)
    candidates = [b for b in branches if b != master]
    shown = [b for b in branches if any(key[0] == b for key in minutes)]
    fig, axes = plt.subplots(1, len(shown) + bool(master and candidates), figsize=(16.5, 5.4))
    for ax, branch in zip(axes, shown):
        for cap in caps:
            points = sorted((n, m) for (b, c, n), m in minutes.items() if b == branch and c == cap)
            if points:
                ax.plot(*zip(*points), styles[cap], marker="o", color=colors[branch], label=f"{cap} memory cap")
                for n, m in points:
                    ax.annotate(f"{m:.1f}m", (n, m), xytext=(0, 5), textcoords="offset points", ha="center", fontsize=8)
        ax.set_title(f"{branch}: connect time", fontsize=10)
        ax.set_ylabel("Minutes (lower is faster)")
        ax.set_ylim(0, 1.15 * max(m for (b, _, _), m in minutes.items() if b == branch))
    if master and candidates:
        ax = axes[-1]
        for branch in candidates:
            for cap in caps:
                points = sorted((n, minutes[master, cap, n] / m) for (b, c, n), m in minutes.items()
                                if b == branch and c == cap and (master, cap, n) in minutes)
                if points:
                    ax.plot(*zip(*points), styles[cap], marker="o", color=colors[branch], label=f"{branch}, {cap} memory cap")
                    for n, x in points:
                        ax.annotate(f"{x:.1f}x", (n, x), xytext=(0, 5), textcoords="offset points", ha="center", fontsize=8)
        ax.set_title(f"Speedup vs {master}", fontsize=10)
        ax.set_ylabel("Times faster than master")
        ax.set_ylim(0, 1.15 * max((line.get_ydata().max() for line in ax.get_lines()), default=1))
    for ax in axes:
        ax.set_xticks(cores)
        ax.set_xlabel("Pinned CPUs, one thread per core")
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(charts / "00_resource_scaling.png", dpi=160)
    plt.close(fig)


def plot_progress_curves(base: Path, charts: Path, branches, latest, failed, colors):
    candidates = [b for b in branches if not is_master(b)]
    baselines = profile_baselines(latest)
    has_master = 0 < len(candidates) < len(branches) and len(PROFILE_ORDER) <= 3
    if has_master:
        fig, axes_2d = plt.subplots(2, len(PROFILE_ORDER), figsize=(16.5, 9.6), sharex=True, squeeze=False)
        row_specs = [(list(axes_2d[0]), branches, "")]
        plot_window_speedup(base, list(axes_2d[1]), candidates, latest, failed, colors, baselines)
    else:
        fig, axes = make_profile_subplots(PROFILE_ORDER)
        row_specs = [(axes, branches, "")]

    for row_idx, (row_axes, row_branches, title_suffix) in enumerate(row_specs):
        is_bottom = not has_master and row_idx == len(row_specs) - 1
        for ax, p in zip(row_axes, PROFILE_ORDER):
            has_data = False
            for b in row_branches:
                r, is_fail = get_entry(latest, failed, b, p)
                if not r:
                    continue
                hs, ts = load_milestones(base, r["run_id"])
                if hs:
                    suffix = " [failed]" if is_fail else ""
                    c_min = float(r["connect_s"]) / 60.0 if r["connect_s"] != "-" else ts[-1] / 60.0
                    ax.plot(
                        [h / 1000.0 for h in hs],
                        [t / 60.0 for t in ts],
                        label=f"{b} ({c_min:.1f}m{suffix})",
                        color=colors[b],
                        linewidth=2.0,
                        linestyle="--" if is_fail else "-",
                    )
                    has_data = True
            ax.set_title(PROFILE_TITLES.get(p, p) + title_suffix, fontsize=10)
            if is_bottom:
                ax.set_xlabel("Block height (k)")
            ax.set_ylabel("Elapsed connect time (min)")
            ax.grid(True, alpha=0.3)
            if has_data:
                ax.legend(fontsize=7.8, loc="upper left")
            else:
                ax.text(0.5, 0.5, "Pending", ha="center", va="center", transform=ax.transAxes, color="gray")

    fig.suptitle("Cumulative Connect Time (Top) and Speedup vs Master per 25k Blocks (Bottom)" if has_master else "Cumulative Connect Time vs Block Height", fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(charts / "02_progress_curves.png", dpi=160)
    plt.close(fig)


def plot_window_speedup(base, axes, candidates, latest, failed, colors, baselines):
    for ax, p in zip(axes, PROFILE_ORDER):
        master = latest.get((baselines.get(p, (None, 0))[0], p))
        master_ms = dict(zip(*load_milestones(base, master["run_id"]))) if master else {}
        has_data = False
        for b in candidates:
            r, is_fail = get_entry(latest, failed, b, p)
            if not r or not master_ms:
                continue
            hs, ts = load_milestones(base, r["run_id"])
            xs, ys = [], []
            for j in range(1, len(hs)):
                lo, hi = hs[j - 1], hs[j]
                if hi - lo < 1000 or lo not in master_ms or hi not in master_ms or ts[j] <= ts[j - 1]:
                    continue
                xs.append((lo + hi) / 2000.0)
                ys.append((master_ms[hi] - master_ms[lo]) / (ts[j] - ts[j - 1]))
            if xs:
                ax.plot(xs, ys, color=colors[b], linewidth=1.8, marker="o", markersize=2.5,
                        linestyle="--" if is_fail else "-", label=b)
                has_data = True
        ax.axhline(1.0, color="#4b5563", linestyle=":", linewidth=1.2)
        ax.set_title(f"{PROFILE_TITLES.get(p, p)}: speedup per 25k blocks", fontsize=10)
        ax.set_xlabel("Block height (k)")
        ax.set_ylabel("Master time / candidate time (x)")
        ax.set_ylim(bottom=0)
        ax.grid(True, alpha=0.3)
        if has_data:
            ax.legend(fontsize=7.8, loc="upper left")
        else:
            ax.text(0.5, 0.5, "Pending", ha="center", va="center", transform=ax.transAxes, color="gray")


def plot_interval_throughput(base: Path, charts: Path, branches, latest, failed, colors):
    fig, axes = make_profile_subplots(PROFILE_ORDER)
    legend_handles = {}
    for ax, p in zip(axes, PROFILE_ORDER):
        has_data = False
        for b in branches:
            r, is_fail = get_entry(latest, failed, b, p)
            if not r:
                continue
            hs, ts = load_milestones(base, r["run_id"])
            stats = load_log_stats(base, r["run_id"])
            if len(hs) < 2 or not stats:
                continue
            xs, ys = [], []
            for j in range(1, len(hs)):
                dh = hs[j] - hs[j - 1]
                dt = ts[j] - ts[j - 1]
                inputs = stats["txins"].get(str(hs[j - 1] // LOG_WINDOW), 0)
                if dh >= 1000 and dt > 0 and inputs > 0:
                    xs.append((hs[j] + hs[j - 1]) / 2000.0)
                    ys.append(inputs / dt / 1e6)
            if xs:
                (line,) = ax.plot(
                    xs,
                    ys,
                    label=b,
                    color=colors[b],
                    linewidth=1.8,
                    linestyle="--" if is_fail else "-",
                    marker="o",
                    markersize=2.5,
                )
                if b not in legend_handles or not is_fail:
                    legend_handles[b] = line
                has_data = True
        ax.set_title(PROFILE_TITLES.get(p, p), fontsize=10)
        ax.set_xlabel("Block height (k)")
        ax.set_ylabel("Inputs connected (millions / s, log)")
        ax.set_yscale("log")
        ax.grid(True, which="both", alpha=0.25)
        if not has_data:
            ax.text(0.5, 0.5, "Pending", ha="center", va="center", transform=ax.transAxes, color="gray")

    fig.suptitle("Transaction Inputs Connected per Second (25k-block windows)", fontsize=13, fontweight="bold", y=0.98)
    if legend_handles:
        ordered_labels = [b for b in branches if b in legend_handles]
        fig.legend(
            [legend_handles[b] for b in ordered_labels],
            ordered_labels,
            loc="upper center",
            bbox_to_anchor=(0.5, 0.935),
            ncol=min(len(ordered_labels), 8),
            fontsize=8.5,
            frameon=True,
        )
    fig.tight_layout(rect=[0, 0, 1, 0.87])
    fig.savefig(charts / "03_block_rate_by_height.png", dpi=160)
    plt.close(fig)


def ram_gib(base: Path, row):
    """Return the memory visible to Linux from the free -m line in env.txt."""
    try:
        env = (base / "runs" / row["run_id"] / "env.txt").read_text()
    except FileNotFoundError:
        return None
    match = re.search(r"^Mem:\s+(\d+)", env, re.M)
    return int(match[1]) / 1024.0 if match else None


def plot_memory_usage(base: Path, charts: Path, branches, latest, failed, colors):
    fig, axes = make_profile_subplots(PROFILE_ORDER)
    legend_handles = {}
    for ax, p in zip(axes, PROFILE_ORDER):
        has_data = False
        mem_cap_gb = None
        ram = None
        dbcache_gb = None
        for b in branches:
            r, is_fail = get_entry(latest, failed, b, p)
            if not r:
                continue
            if r["mem_max"] != "none" and r["mem_max"].endswith("G"):
                mem_cap_gb = float(r["mem_max"][:-1])
            ram = ram or ram_gib(base, r)
            dbcache_gb = float(r["dbcache"]) / 1024.0
            samples = load_samples(base, r["run_id"])
            if not samples:
                continue
            hs = [s["h"] / 1000.0 for s in samples]
            (line,) = ax.plot(hs, [s["anon_gb"] for s in samples], label=b, color=colors[b], linewidth=1.8,
                              zorder=4, linestyle="--" if is_fail else "-")
            ax.plot(hs, [s["cg_gb"] for s in samples], color=colors[b], linewidth=1.2, alpha=0.4, zorder=3,
                    linestyle="--" if is_fail else "-")
            if b not in legend_handles or not is_fail:
                legend_handles[b] = line
            has_data = True
        for value, label in ((mem_cap_gb, "MemoryMax"), (ram, "RAM visible to Linux"), (dbcache_gb, "dbcache")):
            if value is None:
                continue
            ax.axhline(value, color="black", linestyle=":", linewidth=1.2, zorder=5)
            ax.text(0.02, value, f"{label} ({value:.1f} GiB)", transform=ax.get_yaxis_transform(),
                    ha="left", va="bottom", fontsize=8, color="#333333")
        ax.set_ylim(0, max(ax.get_ylim()[1], (ram or 0) * 1.08))
        ax.set_title(PROFILE_TITLES.get(p, p), fontsize=10)
        ax.set_xlabel("Block height (k)")
        ax.set_ylabel("GiB")
        ax.grid(True, alpha=0.3)
        if not has_data:
            ax.text(0.5, 0.5, "Pending", ha="center", va="center", transform=ax.transAxes, color="gray")

    fig.suptitle(with_failure_note("Memory vs Block Height (solid: anonymous memory; faint: plus page cache)", failed, "dashed"), fontsize=13, fontweight="bold", y=0.98)
    if legend_handles:
        ordered_labels = [b for b in branches if b in legend_handles]
        fig.legend(
            [legend_handles[b] for b in ordered_labels],
            ordered_labels,
            loc="upper center",
            bbox_to_anchor=(0.5, 0.935),
            ncol=min(len(ordered_labels), 8),
            fontsize=8.5,
            frameon=True,
        )
    fig.tight_layout(rect=[0, 0, 1, 0.87])
    fig.savefig(charts / "04_memory_usage.png", dpi=160)
    plt.close(fig)


def plot_disk_io_and_pressure(base: Path, charts: Path, branches, latest, failed, colors):
    fig, axes = make_profile_subplots(PROFILE_ORDER)
    legend_handles = {}
    for ax, p in zip(axes, PROFILE_ORDER):
        has_data = False
        for b in branches:
            r, is_fail = get_entry(latest, failed, b, p)
            if not r:
                continue
            samples = load_samples(base, r["run_id"])
            if not samples:
                continue
            xs = [s["h"] / 1000.0 for s in samples]
            ys = [s["cs_r_gb"] for s in samples]
            ax.annotate(f"{ys[-1]:.1f} GB" if ys[-1] < 100 else f"{ys[-1]:.0f} GB", xy=(xs[-1], ys[-1]),
                        xytext=(-4, 4), textcoords="offset points", ha="right", va="bottom", fontsize=8)
            (line,) = ax.plot(
                xs,
                ys,
                label=b,
                color=colors[b],
                linewidth=1.8,
                linestyle="--" if is_fail else "-",
            )
            if b not in legend_handles or not is_fail:
                legend_handles[b] = line
            has_data = True
        ax.set_title(PROFILE_TITLES.get(p, p), fontsize=10)
        ax.set_xlabel("Block height (k)")
        ax.set_ylabel("Cumulative chainstate reads (GB)")
        ax.set_ylim(bottom=0)
        if not has_data:
            ax.text(0.5, 0.5, "Pending", ha="center", va="center", transform=ax.transAxes, color="gray")
        ax.grid(True, alpha=0.3)

    fig.suptitle(with_failure_note("Cumulative Chainstate Device Reads vs Block Height", failed, "dashed"), fontsize=13, fontweight="bold", y=0.98)
    if legend_handles:
        ordered_labels = [b for b in branches if b in legend_handles]
        fig.legend(
            [legend_handles[b] for b in ordered_labels],
            ordered_labels,
            loc="upper center",
            bbox_to_anchor=(0.5, 0.935),
            ncol=min(len(ordered_labels), 8),
            fontsize=8.5,
            frameon=True,
        )
    fig.tight_layout(rect=[0, 0, 1, 0.87])
    fig.savefig(charts / "05_disk_io_cumulative.png", dpi=160)
    plt.close(fig)


def plot_flushes_and_io_summary(charts: Path, branches, latest, failed, colors):
    present_profiles = [
        p for p in PROFILE_ORDER if any((b, p) in latest or (b, p) in failed for b in branches)
    ]
    if not present_profiles:
        return

    fig, axes = plt.subplots(1, 3, figsize=(17, 6.0))
    x = np.arange(len(present_profiles))
    width = 0.84 / max(1, len(branches))
    narrow = len(branches) >= 5
    legend_handles = {}

    specs = [
        (axes[0], "cs_read_GB", "Chainstate Device Reads (GB, log)", True),
        (axes[1], "cs_write_GB", "Chainstate Device Writes (GB; multiple of final chainstate size)", False),
        (axes[2], "flush_s", "Wall Time Spent Flushing Coins (%)", False),
    ]

    for ax, key, title, is_log in specs:
        max_v = 0.0
        for i, b in enumerate(branches):
            vals, fails, counts, raw_secs = [], [], [], []
            for p in present_profiles:
                r, is_fail = get_entry(latest, failed, b, p)
                if not r:
                    vals.append(0.0)
                    fails.append(False)
                    counts.append(0)
                    raw_secs.append(0.0)
                    continue
                if key == "flush_s":
                    sec = float(r["flush_s"])
                    vals.append(sec / float(r["wall_s"]) * 100.0)
                    raw_secs.append(sec)
                    counts.append(int(float(r["flushes"])))
                elif key == "cs_write_GB":
                    v = float(r[key])
                    vals.append(v)
                    raw_secs.append(v / (float(r["chainstate_MiB"]) * 1048576 / 1e9))
                    counts.append(0)
                else:
                    v = float(r[key])
                    vals.append(v if (not is_log or v >= 0.3) else 0.0)
                    raw_secs.append(v)
                    counts.append(0)
                fails.append(is_fail)
            if vals:
                max_v = max(max_v, max(vals))
            offset = (i - (len(branches) - 1) / 2.0) * width
            bars = ax.bar(x + offset, vals, width * 0.92, label=b, color=colors[b], alpha=0.9)
            if b not in legend_handles:
                legend_handles[b] = bars[0]
            for bar, v, is_fail, cnt, raw_s in zip(bars, vals, fails, counts, raw_secs):
                if is_fail and v > 0:
                    bar.set_hatch("//")
                    bar.set_alpha(0.55)
                    bar.set_edgecolor("#111111")
                if v > 0:
                    if key == "flush_s":
                        duration = f"{raw_s:.0f}s" if raw_s < 60.0 else f"{raw_s / 60.0:.1f}m"
                        lbl = f"{v:.0f}%\n{duration}, {cnt} flush{'es' if cnt != 1 else ''}"
                    elif key == "cs_write_GB":
                        lbl = f"{v:.0f} GB\n{raw_s:.0f}x"
                    else:
                        lbl = f"{v:.0f}" if v >= 100 else f"{v:.1f}"
                    ax.annotate(
                        lbl,
                        xy=(bar.get_x() + bar.get_width() / 2.0, v),
                        xytext=(0, 3),
                        textcoords="offset points",
                        ha="center",
                        va="bottom",
                        fontsize=6.8 if narrow else 7.5,
                        rotation=90 if narrow else 0,
                    )
        if is_log:
            ax.set_yscale("log")
            ax.set_ylim(0.2, max(10.0, max_v * 6.0))
            ax.grid(axis="y", which="both", alpha=0.25)
        else:
            ax.margins(y=0.34 if narrow else 0.2)
            ax.grid(axis="y", alpha=0.3)
        ax.set_xticks(x)
        ax.set_xticklabels(present_profiles, rotation=20, ha="right")
        ax.set_title(title)

    fig.suptitle(with_failure_note("Chainstate I/O Volume & Time Spent Flushing", failed, "hatched"), fontsize=13, fontweight="bold", y=0.98)
    ordered_labels = [b for b in branches if b in legend_handles]
    fig.legend(
        [legend_handles[b] for b in ordered_labels],
        ordered_labels,
        loc="upper center",
        bbox_to_anchor=(0.5, 0.935),
        ncol=min(len(ordered_labels), 8),
        fontsize=8.5,
        frameon=True,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.87])
    fig.savefig(charts / "06_io_and_flushes_summary.png", dpi=160)
    plt.close(fig)


def plot_disk_footprint_and_flushes(base: Path, charts: Path, branches, latest, failed, colors):
    present_profiles = [
        p for p in PROFILE_ORDER if any((b, p) in latest or (b, p) in failed for b in branches)
    ]
    if not present_profiles:
        return

    fig_height = 4.2 * len(present_profiles) + 1.6
    fig = plt.figure(figsize=(17.2, fig_height))
    grid = fig.add_gridspec(len(present_profiles), 2, width_ratios=[1, 2])
    legend_handles = {}
    narrow = len(branches) >= 5

    # Panel 1: On-Disk Chainstate Size (GiB): Final (solid) + Peak Mid-Run Overhead (hatched cap)
    ax0 = fig.add_subplot(grid[:, 0])
    x = np.arange(len(present_profiles))
    width = 0.84 / max(1, len(branches))
    for i, b in enumerate(branches):
        finals, extras, fails = [], [], []
        for p in present_profiles:
            r, is_fail = get_entry(latest, failed, b, p)
            if not r:
                finals.append(0.0)
                extras.append(0.0)
                fails.append(False)
                continue
            end_gb = float(r["chainstate_MiB"]) / 1024.0
            samples = load_samples(base, r["run_id"])
            peak_gb = max((s["cs_mb"] / 1024.0 for s in samples), default=end_gb)
            peak_gb = max(peak_gb, end_gb)
            finals.append(end_gb)
            extras.append(max(0.0, peak_gb - end_gb))
            fails.append(is_fail)
        offset = (i - (len(branches) - 1) / 2.0) * width
        bars_end = ax0.bar(x + offset, finals, width * 0.92, label=b, color=colors[b], alpha=0.9)
        bars_ext = ax0.bar(
            x + offset,
            extras,
            width * 0.92,
            bottom=finals,
            color=colors[b],
            alpha=0.28,
            hatch="///",
            edgecolor=colors[b],
            linewidth=0.6,
        )
        legend_handles[b] = bars_end[0]
        for bar_e, f_gb, ex_gb, is_fail in zip(bars_end, finals, extras, fails):
            if is_fail and f_gb > 0:
                bar_e.set_hatch("//")
                bar_e.set_alpha(0.55)
                bar_e.set_edgecolor("#111111")
            tot = f_gb + ex_gb
            if tot > 0:
                lbl = f"{f_gb:.1f}/{tot:.1f}G"
                ax0.annotate(
                    lbl,
                    xy=(bar_e.get_x() + bar_e.get_width() / 2.0, tot),
                    xytext=(0, 3),
                    textcoords="offset points",
                    ha="center",
                    va="bottom",
                    fontsize=6.8 if narrow else 7.5,
                    rotation=90 if narrow else 0,
                )
    ax0.margins(y=0.28 if narrow else 0.14)
    ax0.set_xticks(x)
    ax0.set_xticklabels(present_profiles, rotation=20, ha="right")
    ax0.set_ylabel("Chainstate Disk Size (GiB)")
    ax0.set_title("Chainstate Size: Final / Peak (hatched)")
    ax0.grid(axis="y", alpha=0.3)

    for i, prof in enumerate(present_profiles):
        ax = fig.add_subplot(grid[i, 1])
        has_data = False
        sizes = []
        for b in branches:
            r, is_fail = get_entry(latest, failed, b, prof)
            if not r:
                continue
            fl = load_flushes(base, r["run_id"])
            if not fl:
                continue
            ax.scatter([f[0] / 1000.0 for f in fl], [f[2] for f in fl], color=colors[b], s=18, alpha=0.6,
                       edgecolors="white", linewidths=0.5, marker="x" if is_fail else "o", zorder=4)
            sizes.append(f"{b}: {len(fl)} flush{'es' if len(fl) != 1 else ''}, median {np.median([f[1] for f in fl]) / 1e6:.1f}M coins")
            has_data = True
        ax.text(0.01, 0.98, "\n".join(sizes), transform=ax.transAxes, ha="left", va="top", fontsize=8)
        ax.set_title(f"{PROFILE_TITLES.get(prof, prof)}: each flush", fontsize=10)
        ax.set_xlabel("Block height (k)")
        ax.set_ylabel("Flush duration (seconds)")
        ax.set_ylim(0, ax.get_ylim()[1] * 1.25)
        ax.grid(True, alpha=0.3)
        if not has_data:
            ax.text(0.5, 0.5, "Pending", ha="center", va="center", transform=ax.transAxes, color="gray")

    fig.suptitle("On-Disk Chainstate Size & Duration of Each Flush", fontsize=13, fontweight="bold",
                 y=1 - 0.25 / fig_height)
    ordered_labels = [b for b in branches if b in legend_handles]
    fig.legend(
        [legend_handles[b] for b in ordered_labels],
        ordered_labels,
        loc="upper center",
        bbox_to_anchor=(0.5, 1 - 0.6 / fig_height),
        ncol=min(len(ordered_labels), 8),
        fontsize=8.5,
        frameon=True,
    )
    fig.tight_layout(rect=[0, 0, 1, 1 - 1.1 / fig_height])
    fig.savefig(charts / "07_disk_footprint_and_flushes.png", dpi=160)
    plt.close(fig)


def stall_seconds(samples, key):
    """Approximate stalled seconds per sample from the 10-second PSI average."""
    return [s[key] / 100.0 * (s["t"] - prev["t"]) for prev, s in zip(samples, samples[1:])]


def plot_iops_and_pressure(base: Path, charts: Path, branches, latest, failed, colors):
    present_profiles = [
        p for p in PROFILE_ORDER if any((b, p) in latest or (b, p) in failed for b in branches)
    ]
    io_profiles = present_profiles
    if not present_profiles:
        return

    fig, axes_2d = plt.subplots(2, 2, figsize=(16.5, 9.6))
    ax_rios, ax_iosz = axes_2d[0]
    ax_psi, ax_ref = axes_2d[1]
    narrow = len(branches) >= 5
    width = 0.84 / max(1, len(branches))
    legend_handles = {}

    # Precompute sample summary stats per (b, p)
    stats = {}
    for p in present_profiles:
        for b in branches:
            r, is_fail = get_entry(latest, failed, b, p)
            if not r:
                continue
            srows = load_samples(base, r["run_id"])
            if not srows:
                continue
            last = srows[-1]
            rios = last["cs_rios"]
            rb = last["cs_r_gb"] * 1e9
            r_kib = (rb / 1024.0 / rios) if rb >= 1e9 else 0.0
            avg_io = sum(stall_seconds(srows, "psi_io"))
            avg_mem = sum(stall_seconds(srows, "psi_mem"))
            ref_m = last["refault"] / 1e6
            stats[(b, p)] = {
                "rios_m": rios / 1e6,
                "r_kib": r_kib,
                "psi_io": avg_io,
                "psi_mem": avg_mem,
                "ref_m": ref_m,
                "is_fail": is_fail,
            }

    # Panel 1: Total chainstate read operations (millions).
    if io_profiles:
        x_io = np.arange(len(io_profiles))
        for i, b in enumerate(branches):
            vals = [stats[(b, p)]["rios_m"] if (b, p) in stats else 0.0 for p in io_profiles]
            fails = [stats[(b, p)]["is_fail"] if (b, p) in stats else False for p in io_profiles]
            offset = (i - (len(branches) - 1) / 2.0) * width
            bars = ax_rios.bar(x_io + offset, vals, width * 0.92, label=b, color=colors[b], alpha=0.9)
            legend_handles[b] = bars[0]
            for bar, v, is_fail in zip(bars, vals, fails):
                if is_fail and v > 0:
                    bar.set_hatch("//")
                    bar.set_alpha(0.55)
                    bar.set_edgecolor("#111111")
                if v > 0:
                    ax_rios.annotate(
                        f"{v:.0f}M",
                        xy=(bar.get_x() + bar.get_width() / 2.0, v),
                        xytext=(0, 3),
                        textcoords="offset points",
                        ha="center",
                        va="bottom",
                        fontsize=7.2 if narrow else 8,
                        rotation=90 if narrow else 0,
                    )
        ax_rios.margins(y=0.22)
        ax_rios.set_xticks(x_io)
        ax_rios.set_xticklabels(io_profiles)
        ax_rios.set_ylabel("Read I/Os (millions, lower is fewer)")
        ax_rios.set_title("Total Chainstate Read I/O Operations (millions)")
        ax_rios.grid(axis="y", alpha=0.3)

        # Panel 2: Average Read Request Size (KiB/op, log)
        max_kib = 0.0
        for i, b in enumerate(branches):
            vals = [stats[(b, p)]["r_kib"] if (b, p) in stats else 0.0 for p in io_profiles]
            fails = [stats[(b, p)]["is_fail"] if (b, p) in stats else False for p in io_profiles]
            if vals:
                max_kib = max(max_kib, max(vals))
            offset = (i - (len(branches) - 1) / 2.0) * width
            bars = ax_iosz.bar(x_io + offset, vals, width * 0.92, label=b, color=colors[b], alpha=0.9)
            for bar, v, is_fail in zip(bars, vals, fails):
                if is_fail and v > 0:
                    bar.set_hatch("//")
                    bar.set_alpha(0.55)
                    bar.set_edgecolor("#111111")
                if v > 0:
                    lbl = f"{v:.0f}K" if v >= 20 else f"{v:.1f}K"
                    ax_iosz.annotate(
                        lbl,
                        xy=(bar.get_x() + bar.get_width() / 2.0, v),
                        xytext=(0, 3),
                        textcoords="offset points",
                        ha="center",
                        va="bottom",
                        fontsize=7.2 if narrow else 8,
                        rotation=90 if narrow else 0,
                    )
        ax_iosz.set_ylim(2.0, max(100.0, max_kib * 2.4))
        ax_iosz.set_yscale("log")
        ax_iosz.set_xticks(x_io)
        ax_iosz.set_xticklabels(io_profiles)
        ax_iosz.set_ylabel("Avg Read Size (KiB / I/O, log)")
        ax_iosz.set_title("Average Read Request Size (runs reading at least 1 GB)")
        ax_iosz.grid(axis="y", which="both", alpha=0.25)

    # Panel 3: Full-Cgroup Stall Time (psi_io_full solid + psi_mem_full hatched top)
    x_all = np.arange(len(present_profiles))
    for i, b in enumerate(branches):
        ios = [stats[(b, p)]["psi_io"] if (b, p) in stats else 0.0 for p in present_profiles]
        mems = [stats[(b, p)]["psi_mem"] if (b, p) in stats else 0.0 for p in present_profiles]
        fails = [stats[(b, p)]["is_fail"] if (b, p) in stats else False for p in present_profiles]
        offset = (i - (len(branches) - 1) / 2.0) * width
        bars_io = ax_psi.bar(x_all + offset, ios, width * 0.92, label=b, color=colors[b], alpha=0.9)
        ax_psi.bar(
            x_all + offset,
            mems,
            width * 0.92,
            bottom=ios,
            color="#dc2626",
            alpha=0.45,
            hatch="xxx",
            edgecolor="#991b1b",
            linewidth=0.5,
        )
        if b not in legend_handles:
            legend_handles[b] = bars_io[0]
        for bar, io_v, mem_v, is_fail in zip(bars_io, ios, mems, fails):
            if is_fail and io_v > 0:
                bar.set_hatch("//")
                bar.set_alpha(0.55)
                bar.set_edgecolor("#111111")
            tot = io_v + mem_v
            if tot >= 0.5:
                lbl = f"{io_v:.0f}+{mem_v:.0f}s" if mem_v >= 0.05 * tot else f"{tot:.0f}s"
                ax_psi.annotate(
                    lbl,
                    xy=(bar.get_x() + bar.get_width() / 2.0, tot),
                    xytext=(0, 3),
                    textcoords="offset points",
                    ha="center",
                    va="bottom",
                    fontsize=6.6 if narrow else 7.5,
                    rotation=90 if narrow else 0,
                )
    ax_psi.margins(y=0.30)
    ax_psi.set_xticks(x_all)
    ax_psi.set_xticklabels(present_profiles)
    ax_psi.set_ylabel("Seconds fully stalled (approx.)")
    ax_psi.set_title("Stall Time: PSI I/O (solid) + PSI Memory Reclaim (red hatch)")
    ax_psi.grid(axis="y", alpha=0.3)

    # Panel 4: Page-Cache Refaults (workingset_refault_file, millions, log)
    max_ref = 0.0
    for i, b in enumerate(branches):
        vals = [stats[(b, p)]["ref_m"] if ((b, p) in stats and stats[(b, p)]["ref_m"] >= 0.1) else 0.0 for p in present_profiles]
        fails = [stats[(b, p)]["is_fail"] if (b, p) in stats else False for p in present_profiles]
        if vals:
            max_ref = max(max_ref, max(vals))
        offset = (i - (len(branches) - 1) / 2.0) * width
        bars = ax_ref.bar(x_all + offset, vals, width * 0.92, label=b, color=colors[b], alpha=0.9)
        for bar, v, is_fail in zip(bars, vals, fails):
            if is_fail and v > 0:
                bar.set_hatch("//")
                bar.set_alpha(0.55)
                bar.set_edgecolor("#111111")
            if v > 0:
                lbl = f"{v/1000:.1f}B" if v >= 1000 else (f"{v:.0f}M" if v >= 10 else f"{v:.1f}M")
                ax_ref.annotate(
                    lbl,
                    xy=(bar.get_x() + bar.get_width() / 2.0, v),
                    xytext=(0, 3),
                    textcoords="offset points",
                    ha="center",
                    va="bottom",
                    fontsize=6.8 if narrow else 7.5,
                    rotation=90 if narrow else 0,
                )
    ax_ref.set_ylim(0.08, max(100.0, max_ref * 5.0))
    ax_ref.set_yscale("log")
    ax_ref.set_xticks(x_all)
    ax_ref.set_xticklabels(present_profiles)
    ax_ref.set_ylabel("File Page Refaults (millions, log)")
    ax_ref.set_title("OS Page-Cache Thrashing (workingset_refault_file)")
    ax_ref.grid(axis="y", which="both", alpha=0.25)

    fig.suptitle("Storage Read Efficiency, Cgroup Stall Time (PSI), & Page-Cache Thrashing", fontsize=13, fontweight="bold", y=0.985)
    ordered_labels = [b for b in branches if b in legend_handles]
    fig.legend(
        [legend_handles[b] for b in ordered_labels],
        ordered_labels,
        loc="upper center",
        bbox_to_anchor=(0.5, 0.952),
        ncol=min(len(ordered_labels), 8),
        fontsize=8.5,
        frameon=True,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.91])
    fig.savefig(charts / "08_iops_and_pressure.png", dpi=160)
    plt.close(fig)


def plot_stall_curves_and_cache_density(base: Path, charts: Path, branches, latest, failed, colors):
    fig_height = 5 * len(PROFILE_ORDER) + 1
    fig, axes = plt.subplots(len(PROFILE_ORDER), 2, figsize=(15, fig_height), squeeze=False)
    legend_handles = {}
    for prof, (ax, ax2) in zip(PROFILE_ORDER, axes):
        plot_stall_and_density_profile(base, prof, ax, ax2, branches, latest, failed, colors, legend_handles)

    fig.suptitle("I/O Stall Time Over Chain Height & In-Memory UTXO Density", fontsize=13, fontweight="bold",
                 y=1 - 0.25 / fig_height)
    if legend_handles:
        ordered_labels = [b for b in branches if b in legend_handles]
        fig.legend(
            [legend_handles[b] for b in ordered_labels],
            ordered_labels,
            loc="upper center",
            bbox_to_anchor=(0.5, 1 - 0.6 / fig_height),
            ncol=min(len(ordered_labels), 8),
            fontsize=8.5,
            frameon=True,
        )
    fig.tight_layout(rect=[0, 0, 1, 1 - 1.1 / fig_height])
    fig.savefig(charts / "09_stall_curves_and_cache_density.png", dpi=160)
    plt.close(fig)


def plot_stall_and_density_profile(base, prof, ax, ax2, branches, latest, failed, colors, legend_handles):
    bin_w = 50000
    title = f"I/O Stall Time per 50k Blocks ({prof})"
    has_data = False
    for b in branches:
        r, is_fail = get_entry(latest, failed, b, prof)
        if not r:
            continue
        srows = load_samples(base, r["run_id"])
        if not srows:
            continue
        buckets = {}
        for s, stalled in zip(srows[1:], stall_seconds(srows, "psi_io")):
            bidx = int(s["h"] // bin_w)
            buckets.setdefault(bidx, []).append(stalled)
        xs, ys = [], []
        for bidx in sorted(buckets):
            if bidx * bin_w >= 950000:
                continue
            xs.append((bidx * bin_w + bin_w / 2.0) / 1000.0)
            ys.append(sum(buckets[bidx]))
        if xs:
            (line,) = ax.plot(
                xs,
                ys,
                label=b,
                color=colors[b],
                linewidth=1.9,
                alpha=0.95,
                linestyle="--" if is_fail else "-",
                marker="o",
                markersize=3.0,
                zorder=4,
            )
            if b not in legend_handles or not is_fail:
                legend_handles[b] = line
            has_data = True
    ax.set_title(title, fontsize=10)
    ax.set_xlabel("Block height (k)")
    ax.set_ylabel("Seconds fully stalled on I/O (approx.)")
    ax.grid(True, alpha=0.3)
    if not has_data:
        ax.text(0.5, 0.5, "Pending", ha="center", va="center", transform=ax.transAxes, color="gray")

    # In-memory UTXO density near the end of the run.
    dens_branches, rep_b, ovh_b = [], [], []
    for b in branches:
        r, _ = get_entry(latest, failed, b, prof)
        if not r:
            continue
        cd = load_cache_density(base, r["run_id"])
        if not cd or cd.get("txo", 0) <= 0:
            continue
        txo = float(cd["txo"])
        rep = (float(cd["reported_mib"]) * 1048576.0) / txo
        # Peak anon RSS in bytes divided by txo at height 949k
        actual = (float(r["max_anon_GiB"]) * 1073741824.0) / txo
        # Keep bar non-negative even if reported slightly exceeds anon (e.g. master flush accounting)
        solid = min(rep, actual)
        extra = max(0.0, actual - solid)
        dens_branches.append(b)
        rep_b.append(solid)
        ovh_b.append(extra)

    if dens_branches:
        x_d = np.arange(len(dens_branches))
        bar_cols = [colors[b] for b in dens_branches]
        bars_rep = ax2.bar(x_d, rep_b, 0.68, color=bar_cols, alpha=0.9)
        ax2.bar(
            x_d,
            ovh_b,
            0.68,
            bottom=rep_b,
            color=bar_cols,
            alpha=0.28,
            hatch="///",
            edgecolor=bar_cols,
            linewidth=0.7,
        )
        for idx, (bar, rb, ob) in enumerate(zip(bars_rep, rep_b, ovh_b)):
            tot = rb + ob
            lbl = f"{tot:.0f}B\n({rb:.0f}+{ob:.0f})" if ob >= 5 else f"{tot:.0f}B"
            ax2.annotate(
                lbl,
                xy=(bar.get_x() + bar.get_width() / 2.0, tot),
                xytext=(0, 3),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=7.2,
            )
        ax2.margins(y=0.22)
        ax2.set_xticks(x_d)
        ax2.set_xticklabels(dens_branches, rotation=32, ha="right", fontsize=8)
        ax2.set_ylabel("Bytes per UTXO (lower is denser)")
        ax2.set_title(f"UTXO Cache Density ({prof}, h≈949k)", fontsize=10)
        ax2.text(0.99, 0.98, "solid: coins cache reported by bitcoind\nhatched: rest of peak anonymous memory",
                 transform=ax2.transAxes, ha="right", va="top", fontsize=8)
        ax2.grid(axis="y", alpha=0.3)
    else:
        ax2.text(0.5, 0.5, "Pending", ha="center", va="center", transform=ax2.transAxes, color="gray")


STAGE_GROUPS = [
    ("Load block from disk", "#257de0", ["Load block from disk"]),
    ("Sanity checks", "#f47230", ["Sanity checks"]),
    ("Connect transactions", "#00b894", ["Connect N transactions"]),
    ("Wait for script checks", "#f2a600", []),
    ("Write or queue undo data", "#ee7fac", ["Write undo data", "Queue undo data"]),
    ("Flush block changes into coins cache", "#008a17", ["Flush"]),
    ("Other measured stages", "#6a4ce2", ["Fork checks", "Index writing", "Writing chainstate",
                                          "Connect postprocess", "Confirm"]),
    ("Not attributed to a stage", "#b8bcc6", []),
]


def stage_shares(stats, stop_height):
    """Split each window's Connect block time into stage groups, as fractions."""
    stages = stats["stages"]
    windows = sorted((w for w in stages.get("Connect block", {}) if int(w) * stats["window"] < stop_height), key=int)

    def total(names, window):
        return sum(stages.get(name, {}).get(window, 0.0) for name in names)

    xs, rows = [], []
    for window in windows:
        block = total(["Connect block"], window)
        if block <= 0:
            continue
        parts = []
        for label, _, names in STAGE_GROUPS:
            if label == "Wait for script checks":
                parts.append(max(0.0, total(["Verify N txins"], window) - total(["Connect N transactions"], window)))
            elif label == "Not attributed to a stage":
                parts.append(max(0.0, block - sum(parts)))
            else:
                parts.append(total(names, window))
        xs.append((int(window) + 0.5) * stats["window"] / 1000.0)
        rows.append([part / block for part in parts])
    return xs, rows


def plot_stage_breakdown(base: Path, charts: Path, branches, latest, failed, stop_height):
    fig_height = 3.6 * len(PROFILE_ORDER) + 1.6
    fig, axes = plt.subplots(len(PROFILE_ORDER), len(branches), figsize=(7.5 * len(branches), fig_height),
                             sharex=True, sharey=True, squeeze=False)
    for row_axes, p in zip(axes, PROFILE_ORDER):
        for ax, b in zip(row_axes, branches):
            r, _ = get_entry(latest, failed, b, p)
            stats = load_log_stats(base, r["run_id"]) if r else None
            xs, rows = stage_shares(stats, stop_height) if stats else ([], [])
            ax.set_title(f"{b} · {PROFILE_TITLES.get(p, p)}", fontsize=10)
            if not xs:
                ax.text(0.5, 0.5, "No bench log", ha="center", va="center", transform=ax.transAxes, color="gray")
                continue
            ax.stackplot(xs, np.array(rows).T * 100.0, colors=[color for _, color, _ in STAGE_GROUPS],
                         edgecolor="white", linewidth=0.5)
            summed = sum(stats["stages"]["Connect block"].values())
            ax.text(0.99, 0.03, f"Connect block summed over blocks: {summed:,.0f}s\nconnect wall time: {float(r['connect_s']):,.0f}s",
                    transform=ax.transAxes, ha="right", va="bottom", fontsize=8,
                    bbox={"facecolor": "white", "alpha": 0.8, "edgecolor": "none"})
            ax.set_ylim(0, 100)
            ax.set_ylabel("% of Connect block time")
            ax.grid(True, alpha=0.3)
    for ax in axes[-1]:
        ax.set_xlabel("Block height (k)")
    handles = [plt.Rectangle((0, 0), 1, 1, color=color) for _, color, _ in STAGE_GROUPS]
    fig.legend(handles, [label for label, _, _ in STAGE_GROUPS], loc="upper center",
               bbox_to_anchor=(0.5, 1 - 0.55 / fig_height), ncol=4, fontsize=8.5, frameon=True)
    fig.suptitle("Where Block Connection Time Goes (-debug=bench, 25k-block windows)", fontsize=13,
                 fontweight="bold", y=1 - 0.2 / fig_height)
    fig.tight_layout(rect=[0, 0, 1, 1 - 1.3 / fig_height])
    fig.savefig(charts / "10_stage_breakdown.png", dpi=160)
    plt.close(fig)


def plot_height_rows(base: Path, charts: Path, branches, latest, failed, colors, fname, title, rows):
    """Plot one row per metric and one column per profile against block height.

    Each row is (label, series) where series(base, run_id) returns (heights, values).
    """
    fig_height = 3.4 * len(rows) + 1.6
    fig, axes = plt.subplots(len(rows), len(PROFILE_ORDER), figsize=(5.5 * len(PROFILE_ORDER), fig_height),
                             sharex=True, squeeze=False)
    legend_handles = {}
    for row_axes, (label, series) in zip(axes, rows):
        for ax, p in zip(row_axes, PROFILE_ORDER):
            for b in branches:
                r, is_fail = get_entry(latest, failed, b, p)
                xs, ys = series(base, r["run_id"]) if r else ([], [])
                if xs:
                    (line,) = ax.plot([x / 1000.0 for x in xs], ys, color=colors[b], linewidth=1.5,
                                      linestyle="--" if is_fail else "-")
                    legend_handles.setdefault(b, line)
            ax.set_title(f"{PROFILE_TITLES.get(p, p)}: {label}", fontsize=10)
            ax.set_ylim(bottom=0)
            ax.grid(True, alpha=0.3)
    for ax in axes[-1]:
        ax.set_xlabel("Block height (k)")
    ordered_labels = [b for b in branches if b in legend_handles]
    fig.legend([legend_handles[b] for b in ordered_labels], ordered_labels, loc="upper center",
               bbox_to_anchor=(0.5, 1 - 0.55 / fig_height), ncol=min(len(ordered_labels), 8), fontsize=8.5,
               frameon=True)
    fig.suptitle(with_failure_note(title, failed, "dashed"), fontsize=13, fontweight="bold", y=1 - 0.2 / fig_height)
    fig.tight_layout(rect=[0, 0, 1, 1 - 1.1 / fig_height])
    fig.savefig(charts / fname, dpi=160)
    plt.close(fig)


def log_window_series(stop_height, *keys, scale=1.0):
    """Sum log counters per window, folding blocks connected past the stop height into the last window."""
    def series(base, run_id):
        stats = load_log_stats(base, run_id)
        if not stats:
            return [], []
        count = -(-stop_height // stats["window"])
        values = [0.0] * count
        for key in keys:
            for window, value in stats[key].items():
                values[min(int(window), count - 1)] += value * scale
        return [(w + 0.5) * stats["window"] for w in range(count)], values
    return series


def sample_series(value, rate=False, smooth=6):
    """Return a sampled value, or its rate per second, as a rolling mean over samples."""
    def series(base, run_id):
        samples = load_samples(base, run_id)
        if rate:
            pairs = [(s["h"], (value(s) - value(prev)) / (s["t"] - prev["t"]))
                     for prev, s in zip(samples, samples[1:]) if s["t"] > prev["t"]]
        else:
            pairs = [(s["h"], value(s)) for s in samples]
        ys = [v for _, v in pairs]
        smoothed = [sum(ys[max(0, i - smooth + 1):i + 1]) / len(ys[max(0, i - smooth + 1):i + 1]) for i in range(len(ys))]
        return [h for h, _ in pairs], smoothed
    return series


def build_auto_analysis(base: Path, branches, latest, failed):
    """Generate automatic per-profile observations from completed and failed runs."""
    items = []
    for p in PROFILE_ORDER:
        entries = []
        for b in branches:
            r, is_fail = get_entry(latest, failed, b, p)
            if r:
                entries.append((b, r, is_fail))
        if not entries:
            continue

        notes = []
        for b, r, is_fail in entries:
            samples = load_samples(base, r["run_id"])
            hs, ts = load_milestones(base, r["run_id"])
            ms = dict(zip(hs, ts))
            conn_s = float(r["connect_s"]) if r["connect_s"] != "-" else 0.0
            wall_s = float(r["wall_s"])
            anon = float(r["max_anon_GiB"])
            cg = float(r["max_cg_GiB"])
            cs_r = float(r["cs_read_GB"])
            cs_w = float(r["cs_write_GB"])
            file_peak = max((s["file_gb"] for s in samples), default=0.0)
            file_tail = samples[-10]["file_gb"] if len(samples) >= 10 else (samples[-1]["file_gb"] if samples else 0.0)

            mem_cap = r["mem_max"]
            cap_note = ""
            if mem_cap != "none" and mem_cap.endswith("G"):
                cap_g = float(mem_cap[:-1])
                headroom = max(0.0, cap_g - anon)
                cap_note = f" ({headroom:.2f} GiB headroom under {mem_cap} cap)"

            split_parts = []
            if 300000 in ms:
                split_parts.append(f"0-300k: {ms[300000]:.1f}s")
            if 300000 in ms and 700000 in ms:
                split_parts.append(f"300k-700k: {ms[700000] - ms[300000]:.1f}s")
            if 700000 in ms and 950000 in ms:
                split_parts.append(f"700k-950k: {ms[950000] - ms[700000]:.1f}s")
            split_str = f" [{', '.join(split_parts)}]" if split_parts else ""

            if is_fail:
                rc = r.get("rc", "?")
                reason = "kernel OOM kill" if int(r.get("oom_kills", 0)) > 0 else f"exit rc={rc}"
                notes.append(
                    f"<strong>{html.escape(b)} FAILED ({html.escape(reason)})</strong> at height {html.escape(str(r.get('height', '?')))}: "
                    f"connect {conn_s/60.0:.1f}m, wall {wall_s/60.0:.1f}m{split_str}; "
                    f"peak anon {anon:.2f} GiB{cap_note}; chainstate I/O {cs_r:.1f} GB read / {cs_w:.1f} GB write."
                )
            else:
                flush_tail = max(0.0, wall_s - conn_s)
                notes.append(
                    f"<strong>{html.escape(b)}</strong>: connect {conn_s/60.0:.2f}m ({conn_s:.1f}s), "
                    f"wall {wall_s/60.0:.2f}m (outside connect window ~{flush_tail:.1f}s){split_str}; "
                    f"peak anon {anon:.2f} GiB{cap_note}, peak file cache {file_peak:.2f} GiB (late ~{file_tail:.2f} GiB); "
                    f"chainstate I/O {cs_r:.1f} GB read / {cs_w:.1f} GB write."
                )

        if len(entries) >= 2:
            ok_entries = [(b, r) for b, r, f in entries if not f and r["connect_s"] != "-"]
            if len(ok_entries) >= 2:
                ok_sorted = sorted(ok_entries, key=lambda x: float(x[1]["connect_s"]))
                w_b, w_r = ok_sorted[0]
                s_b, s_r = ok_sorted[-1]
                tw, ts = float(w_r["connect_s"]), float(s_r["connect_s"])
                ratio = ts / tw if tw > 0 else 1.0
                pct = (ts - tw) / ts * 100.0 if ts > 0 else 0.0
                notes.append(
                    f"<strong>Fastest:</strong> <code>{html.escape(w_b)}</code> ({tw/60.0:.2f}m) beats "
                    f"<code>{html.escape(s_b)}</code> ({ts/60.0:.2f}m) by {ts - tw:.1f}s ({ratio:.3f}x, {pct:.1f}% less connect time)."
                )
            elif len(ok_entries) >= 1 and len(ok_entries) < len(entries):
                ok_names = ", ".join(f"<code>{html.escape(b)}</code>" for b, _ in ok_entries)
                fail_names = ", ".join(f"<code>{html.escape(b)}</code>" for b, _, f in entries if f)
                notes.append(
                    f"<strong>Outcome:</strong> {ok_names} completed cleanly while {fail_names} failed."
                )

        items.append((p, PROFILE_TITLES.get(p, p), notes))
    return items


def render_inline_md(text: str) -> str:
    """Minimal safe inline markdown renderer (code, bold, italic, links)."""
    escaped = html.escape(text)
    code_spans = []

    def save_code(m):
        code_spans.append(f"<code>{m.group(1)}</code>")
        return f"\x00CODE{len(code_spans) - 1}\x00"

    escaped = re.sub(r"`([^`]+)`", save_code, escaped)
    escaped = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+|/[^)\s]+)\)", r'<a href="\2" target="_blank" rel="noopener">\1</a>', escaped)
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", escaped)
    for idx, span in enumerate(code_spans):
        escaped = escaped.replace(f"\x00CODE{idx}\x00", span)
    return escaped


def render_commit_graph_html(base: Path, badge_fn=None, subtitle: str = "Benchmarked tips highlighted") -> str:
    graph_path = base / "commit_graph.json"
    if not graph_path.exists():
        return ""
    try:
        data = json.loads(graph_path.read_text())
    except Exception:
        return ""
    lanes = data.get("lanes", [])
    commits = data.get("commits", [])
    if not lanes or not commits:
        return ""

    row_h = 32
    lane_w = 24
    pad_x = 16
    svg_w = pad_x * 2 + lane_w * max(1, len(lanes) - 1)
    svg_h = row_h * len(commits)

    sha_to_idx = {c["sha"]: i for i, c in enumerate(commits)}
    lane_colors = [l.get("color", "#58a6ff") for l in lanes]

    svg_edges = []
    svg_nodes = []

    for i, c in enumerate(commits):
        lane = c.get("lane", 0)
        cx = pad_x + lane * lane_w
        cy = i * row_h + row_h // 2
        color = lane_colors[lane % len(lane_colors)]

        parent_sha = c.get("parent")
        if parent_sha and parent_sha in sha_to_idx:
            pi = sha_to_idx[parent_sha]
            plane = commits[pi].get("lane", 0)
            px = pad_x + plane * lane_w
            py = pi * row_h + row_h // 2
            if plane == lane:
                svg_edges.append(
                    f'<line x1="{cx}" y1="{cy}" x2="{px}" y2="{py}" stroke="{color}" stroke-width="2.5" stroke-linecap="round"/>'
                )
            else:
                bend_y = py - row_h * 0.75
                svg_edges.append(
                    f'<path d="M {cx} {cy} L {cx} {bend_y:.1f} C {cx} {py:.1f}, {px} {bend_y:.1f}, {px} {py}" '
                    f'fill="none" stroke="{color}" stroke-width="2.5" stroke-linecap="round"/>'
                )

    for i, c in enumerate(commits):
        lane = c.get("lane", 0)
        cx = pad_x + lane * lane_w
        cy = i * row_h + row_h // 2
        color = lane_colors[lane % len(lane_colors)]
        has_refs = bool(c.get("refs"))
        r_outer = 6.5 if has_refs else 4.2
        if has_refs:
            svg_nodes.append(
                f'<circle cx="{cx}" cy="{cy}" r="{r_outer}" fill="{color}" stroke="#0d1117" stroke-width="2.2"/>'
            )
        else:
            svg_nodes.append(
                f'<circle cx="{cx}" cy="{cy}" r="{r_outer}" fill="#0d1117" stroke="{color}" stroke-width="2.2"/>'
            )

    svg_html = (
        f'<svg class="cg-svg" width="{svg_w}" height="{svg_h}" viewBox="0 0 {svg_w} {svg_h}" '
        f'xmlns="http://www.w3.org/2000/svg">{"".join(svg_edges)}{"".join(svg_nodes)}</svg>'
    )

    row_divs = []
    for c in commits:
        sha = c["sha"]
        lane = c.get("lane", 0)
        color = lane_colors[lane % len(lane_colors)]
        refs = c.get("refs", [])
        msg = c.get("msg", "")
        pills_html = "".join(
            f'<span class="cg-ref" style="border-color:{color};color:{color};background:{color}1a">{html.escape(ref)}</span>'
            for ref in refs
        )
        badge_text = badge_fn(sha) if badge_fn else ""
        run_badge = f'<span class="cg-run">{html.escape(badge_text)}</span>' if badge_text else ""
        row_cls = "cg-row cg-row-ref" if refs else "cg-row"
        row_divs.append(
            f'<div class="{row_cls}" style="height:{row_h}px">'
            f'<div class="cg-refs">{pills_html}</div>'
            f'<div class="cg-rail-spacer" style="width:{svg_w}px"></div>'
            f'<div class="cg-msg"><code class="cg-sha">{html.escape(sha[:7])}</code> '
            f'<span class="cg-text">{html.escape(msg)}</span>{run_badge}</div>'
            f'</div>'
        )

    return f"""
    <details class="card analysis-toggle" id="commit-graph" open>
      <summary class="analysis-summary">
        <span class="summary-title">Branch &amp; Commit Graph <span class="summary-hint">(click to toggle)</span></span>
        <span class="meta">{html.escape(subtitle)}</span>
      </summary>
      <div class="cg-wrap">
        <div class="cg-inner">
          <div class="cg-svg-layer">{svg_html}</div>
          <div class="cg-rows">{"".join(row_divs)}</div>
        </div>
      </div>
    </details>"""


def render_markdown_to_html(md_text: str) -> str:
    """Clean stdlib markdown-to-HTML for commentary.md (headings, lists, quotes, paragraphs)."""
    lines = md_text.splitlines()
    out = []
    in_ul = False
    in_ol = False
    para = []

    def flush_para():
        if para:
            out.append(f"<p>{render_inline_md(' '.join(para))}</p>")
            para.clear()

    def close_lists():
        nonlocal in_ul, in_ol
        if in_ul:
            out.append("</ul>")
            in_ul = False
        if in_ol:
            out.append("</ol>")
            in_ol = False

    for raw in lines:
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            flush_para()
            close_lists()
            continue
        if stripped.startswith("### "):
            flush_para()
            close_lists()
            out.append(f"<h4>{render_inline_md(stripped[4:])}</h4>")
        elif stripped.startswith("## "):
            flush_para()
            close_lists()
            out.append(f"<h3>{render_inline_md(stripped[3:])}</h3>")
        elif stripped.startswith("# "):
            flush_para()
            close_lists()
            out.append(f"<h3>{render_inline_md(stripped[2:])}</h3>")
        elif stripped.startswith("> "):
            flush_para()
            close_lists()
            out.append(f"<blockquote>{render_inline_md(stripped[2:])}</blockquote>")
        elif re.match(r"^[-*] ", stripped):
            flush_para()
            if in_ol:
                out.append("</ol>")
                in_ol = False
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{render_inline_md(stripped[2:])}</li>")
        elif re.match(r"^\d+\. ", stripped):
            flush_para()
            if in_ul:
                out.append("</ul>")
                in_ul = False
            if not in_ol:
                out.append("<ol>")
                in_ol = True
            out.append(f"<li>{render_inline_md(re.sub(r'^\d+\.\s+', '', stripped))}</li>")
        else:
            close_lists()
            para.append(stripped)

    flush_para()
    close_lists()
    return "\n".join(out)


def write_markdown_summary(charts: Path, branches, latest, failed):
    lines = [
        "# Benchmark Matrix Summary (Height 0 to 950,000)",
        "",
        "| Profile | Branch | Status | Version | Wall (m) | Connect (m) | Connect (s) | Peak Anon (GiB) | Peak Cgroup (GiB) | CS Read (GB) | CS Write (GB) | Flushes | Flush (s) | Chainstate (MiB) |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for p in PROFILE_ORDER:
        for b in branches:
            r, is_fail = get_entry(latest, failed, b, p)
            if not r:
                continue
            wall_m = float(r["wall_s"]) / 60.0
            conn_s = float(r["connect_s"]) if r["connect_s"] != "-" else 0.0
            conn_m = conn_s / 60.0
            status = f"failed/rc={r['rc']}" if is_fail else "OK"
            lines.append(
                f"| `{p}` | `{b}` | {status} | `{r['version']}` | {wall_m:.2f} | {conn_m:.2f} | {conn_s:.1f} | "
                f"{r['max_anon_GiB']} | {r['max_cg_GiB']} | {r['cs_read_GB']} | {r['cs_write_GB']} | "
                f"{r['flushes']} | {r['flush_s']} | {r['chainstate_MiB']} |"
            )

    baselines = profile_baselines(latest)
    if baselines and len(branches) >= 2:
        present_p = [
            p for p in PROFILE_ORDER if any(get_entry(latest, failed, b, p)[0] is not None for b in branches)
        ]
        if present_p:
            hdr = "| Branch | " + " | ".join(f"`{p}`" for p in present_p) + " |"
            sep = "| --- | " + " | ".join("---:" for _ in present_p) + " |"
            lines += [
                "",
                "## Connect Time Comparison Against Master Within Each Profile",
                "",
                hdr,
                sep,
            ]
            for b in branches:
                cols = []
                for p in present_p:
                    r, is_fail = get_entry(latest, failed, b, p)
                    if not r or r["connect_s"] == "-":
                        cols.append("-")
                        continue
                    t = float(r["connect_s"])
                    tag = " (failed)" if is_fail else ""
                    base_branch, tb = baselines.get(p, (None, 0.0))
                    if b == base_branch:
                        tag = " (baseline)"
                    if tag or tb <= 0:
                        cols.append(f"{t/60.0:.2f}m ({t:.1f}s){tag}")
                    else:
                        pct = (t - tb) / tb * 100.0
                        ratio = tb / t if t > 0 else 0.0
                        cols.append(f"{t/60.0:.2f}m ({pct:+.1f}%, {ratio:.2f}x){tag}")
                lines.append(f"| `{b}` | " + " | ".join(cols) + " |")

    (charts / "summary.md").write_text("\n".join(lines) + "\n")


def load_chart_notes(base: Path):
    """Parse chart_notes.md into {filename: markdown_body} keyed by '## <filename>'."""
    p = base / "chart_notes.md"
    if not p.exists():
        return {}
    notes = {}
    cur_key = None
    buf = []
    for raw in p.read_text().splitlines():
        if raw.startswith("## "):
            if cur_key is not None:
                notes[cur_key] = "\n".join(buf).strip()
            cur_key = raw[3:].strip()
            buf = []
        elif cur_key is not None:
            buf.append(raw)
    if cur_key is not None:
        notes[cur_key] = "\n".join(buf).strip()
    return notes


def recorded_binary(base, row):
    try:
        with (base / "runs" / row["run_id"] / "env.txt").open() as env:
            env.readline()  # Version banner precedes the sha256sum line.
            match = re.fullmatch(r"([0-9a-f]{64})  (/[^\n]+)\n?", env.readline())
    except FileNotFoundError:
        match = None
    if match:
        return match[1], Path(match[2]).name
    return None, row["branch"]


def run_flags(base, row):
    """Return the recorded bitcoind arguments except per-run paths and profile settings."""
    try:
        env = (base / "runs" / row["run_id"] / "env.txt").read_text()
    except FileNotFoundError:
        return []
    match = re.search(r"^args=(.*)$", env, re.M)
    per_run = ("-datadir=", "-blocksdir=", "-debuglogfile=", "-dbcache=", "-par=", "-prevoutfetchthreads=")
    return [arg for arg in (match[1].split() if match else []) if not arg.startswith(per_run)]


def run_cpus(base, row):
    """Return the CPU set a run was pinned to, or all."""
    try:
        env = (base / "runs" / row["run_id"] / "env.txt").read_text()
    except FileNotFoundError:
        return "all"
    match = re.search(r" cpus=(\S+)", env)
    return match[1] if match else "all"


def connect_cell(row, failed, baseline):
    tag = " <span class='badge fail'>FAIL</span>" if failed else ""
    if row["connect_s"] == "-":
        return "—" + tag
    seconds = float(row["connect_s"])
    result = f"<strong>{seconds / 60:.2f}m</strong>"
    branch, reference = baseline
    if row["branch"] == branch and not failed:
        tag = " <span class='muted'>(baseline)</span>"
    if tag or reference <= 0 or seconds <= 0:
        return f"{result} <span class='muted'>({seconds:.1f}s)</span>{tag}"
    pct = (seconds / reference - 1) * 100
    cls = "pos" if pct < 0 else "neg"
    return f"{result} <span class='{cls}'>({pct:+.1f}%, {reference / seconds:.2f}x)</span>"


def experiment_names(base: Path):
    """Return every experiment beside this one, baseline first."""
    return sorted((path.parent.name for path in base.parent.glob("*/profiles.tsv")),
                  key=lambda name: (name != "baseline", name))


def write_experiments_index(base: Path, site: Path):
    """List every experiment with its description and progress at /experiments/."""
    rows = []
    for name in experiment_names(base):
        experiment = base.parent / name
        description_path = experiment / "description"
        description = description_path.read_text().strip() if description_path.exists() else ""
        with (experiment / "profiles.tsv").open(newline="") as f:
            profiles = sum(1 for _ in csv.DictReader(f, delimiter="\t"))
        results = experiment / "results.tsv"
        updated = (datetime.datetime.fromtimestamp(results.stat().st_mtime, datetime.timezone.utc)
                   .strftime("%Y-%m-%d %H:%M UTC") if results.exists() else "—")
        href = "/" if name == "baseline" else f"/{name}/"
        rows.append(f"<tr><td><a href='{href}'><code>{html.escape(name)}</code></a></td>"
                    f"<td>{html.escape(description)}</td><td class='num'>{profiles}</td>"
                    f"<td class='num'>{len(load_results(experiment))}</td><td class='num'>{updated}</td></tr>")

    doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Beelink Benchmark Experiments</title>
  <style>
{PAGE_CSS}  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <h1>Bitcoin Core <code>-reindex-chainstate</code> experiments on Beelink</h1>
    </header>
    <section class="card">
      <div class="table-wrap">
        <table>
          <thead><tr><th>Experiment</th><th>What it measures</th><th class='num'>Profiles</th>
          <th class='num'>Runs</th><th class='num'>Last result</th></tr></thead>
          <tbody>{"".join(rows)}</tbody>
        </table>
      </div>
      <p class="muted">New branches run in <code>baseline</code>. Runs that change its profiles, flags or hardware get an experiment of their own.</p>
    </section>
  </div>
</body>
</html>
"""
    target = site / "experiments"
    target.mkdir(exist_ok=True)
    staged = target / "index.html.tmp"
    staged.write_text(doc)
    staged.chmod(0o644)
    staged.replace(target / "index.html")


def write_html_report(base: Path, charts: Path, branches, latest, failed, successes):
    experiment = "" if base.name == "baseline" else f": {html.escape(base.name)} experiment"
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    chart_cards = [
        ("00_resource_scaling.png", "Connect Time & Speedup vs Pinned CPUs"),
        ("01_total_time_comparison.png", "Connect Time & Speedup vs master" if profile_baselines(latest) else "Connect and Wall Time"),
        ("02_progress_curves.png", "Cumulative Connect Time & Speedup per 25k Blocks"),
        ("03_block_rate_by_height.png", "Inputs per Second (25k-Block Windows)"),
        ("04_memory_usage.png", "Memory and Page Cache vs Height"),
        ("05_disk_io_cumulative.png", "Cumulative Chainstate Device Reads"),
        ("06_io_and_flushes_summary.png", "Chainstate I/O Volume & Time Spent Flushing"),
        ("07_disk_footprint_and_flushes.png", "Chainstate Size & Duration of Each Flush"),
        ("08_iops_and_pressure.png", "Read I/O Efficiency, Stall Time (PSI), & Page-Cache Refaults"),
        ("09_stall_curves_and_cache_density.png", "I/O Stall Time Over Height & In-Memory UTXO Density"),
        ("10_stage_breakdown.png", "Where Block Connection Time Goes"),
        ("11_leveldb_write_path.png", "LevelDB Write Stalls & Compaction"),
        ("12_storage_activity.png", "Block Reads, Writeback & Chainstate Size"),
    ]

    def binary_key(row):
        digest, name = recorded_binary(base, row)
        return digest or ("series", row["branch"]), name

    repeats = {}
    for row in successes:
        key, _ = binary_key(row)
        repeats.setdefault((key, row["profile"]), []).append(float(row["connect_s"]))

    binary_names = {}
    binary_cells = {}
    binary_flags = {}
    binary_best = {}
    all_flags = []
    baselines = profile_baselines(latest)
    for branch in branches:
        for profile_name in PROFILE_ORDER:
            row, failed_run = get_entry(latest, failed, branch, profile_name)
            if row is None:
                continue
            key, name = binary_key(row)
            binary_names.setdefault(key, name)
            flags = run_flags(base, row)
            all_flags.append(flags)
            binary_flags.setdefault(key, set()).update(flags)
            cell = binary_cells.setdefault(key, {}).setdefault(profile_name, [])
            cell.append((branch, connect_cell(row, failed_run, baselines.get(profile_name, (None, 0)))))
            if not failed_run and row["connect_s"] != "-":
                seconds = float(row["connect_s"])
                if key not in binary_best or seconds < binary_best[key][0]:
                    binary_best[key] = (seconds, profile_name, is_master(branch))

    common_flags = [arg for arg in (all_flags[0] if all_flags else []) if all(arg in flags for flags in all_flags)]
    master_best = min((best for best in binary_best.values() if best[2]), default=None)

    def best_cell(key):
        if key not in binary_best:
            return "—"
        seconds, profile_name, master = binary_best[key]
        result = f"<strong>{seconds / 60:.2f}m</strong> <span class='muted'>{html.escape(profile_name)}</span>"
        if master or master_best is None:
            return result + (" <span class='muted'>(baseline)</span>" if master else "")
        return result + f" <span class='pos'>({master_best[0] / seconds:.2f}x)</span>"

    comparison_rows = []
    for key, cells in binary_cells.items():
        name = html.escape(binary_names[key])
        if list(binary_names.values()).count(binary_names[key]) > 1 and isinstance(key, str):
            name += f" ({key[:12]})"
        extra = " ".join(arg for arg in sorted(binary_flags[key]) if arg not in common_flags)
        extra_html = f"<br><span class='muted'><code>{html.escape(extra)}</code></span>" if extra else ""
        tds = [f"<td><strong><code>{name}</code></strong>{extra_html}</td>"]
        for profile_name in PROFILE_ORDER:
            entries = cells.get(profile_name, [])
            values = [f"{html.escape(label)}: {value}" if len(entries) > 1 else value
                      for label, value in entries]
            times = repeats.get((key, profile_name), [])
            if len(times) > 1:
                values.append(f"<span class='muted'>n={len(times)}, {min(times):.0f}–{max(times):.0f}s</span>")
            tds.append("<td class='num'>" + ("<br>".join(values) or "—") + "</td>")
        tds.append(f"<td class='num'>{best_cell(key)}</td>")
        comparison_rows.append("<tr>" + "".join(tds) + "</tr>")
    headers = "".join(f"<th class='num'>{html.escape(p)}</th>" for p in PROFILE_ORDER)
    headers += "<th class='num'>Best profile</th>"
    comparison_table = f"""
      <div class="table-wrap">
        <table>
          <thead><tr><th>Binary</th>{headers}</tr></thead>
          <tbody>{"".join(comparison_rows)}</tbody>
        </table>
      </div>""" if comparison_rows else "<p class='muted'>Waiting for the first full run.</p>"

    auto_items = build_auto_analysis(base, branches, latest, failed)
    auto_blocks = []
    for p, title, notes in auto_items:
        lis = "".join(f"<li>{n}</li>" for n in notes)
        auto_blocks.append(
            f"<div class='auto-profile'><h3><code>{html.escape(p)}</code> <span class='muted'>{html.escape(title)}</span></h3><ul>{lis}</ul></div>"
        )
    auto_html = "\n".join(auto_blocks)

    commentary_path = base / "commentary.md"
    commentary_html = ""
    if commentary_path.exists():
        commentary_html = render_markdown_to_html(commentary_path.read_text())

    commentary_link = '<a href="commentary.md">commentary.md</a>' if commentary_path.exists() else ""
    results_link = '<a href="results.tsv">results.tsv</a>' if (base / "results.tsv").exists() else ""
    analysis_section = f"""
    <details class="card analysis-toggle" id="analysis">
      <summary class="analysis-summary">
        <span class="summary-title">Live Analysis &amp; Engineering Commentary <span class="summary-hint">(click to expand)</span></span>
        <span class="meta">
          {commentary_link}
        </span>
      </summary>
      <div class="analysis-body">
        <div class="analysis-grid">
          <div class="analysis-col">
            <h3 class="subhead">Per-Profile Snapshot</h3>
            {auto_html if auto_html else "<p class='muted'>Waiting for first completed run.</p>"}
          </div>
          <div class="analysis-col commentary-md">
            <h3 class="subhead">Engineering Notes</h3>
            {commentary_html if commentary_html else "<p class='muted'>No commentary notes yet.</p>"}
          </div>
        </div>
      </div>
    </details>
    """

    chart_notes = load_chart_notes(base)
    cards_html = []
    for fname, title in chart_cards:
        fpath = charts / fname
        if fpath.exists():
            bust = int(fpath.stat().st_mtime)
            note_md = chart_notes.get(fname, "")
            note_block = ""
            if note_md:
                note_html = render_markdown_to_html(note_md)
                note_block = (
                    f"<details class='chart-notes'>"
                    f"<summary>Click to show analysis</summary>"
                    f"<div class='chart-notes-body'>{note_html}</div>"
                    f"</details>"
                )
            cards_html.append(
                f"""
                <figure class="chart-card">
                  <figcaption>
                    <span>{html.escape(title)}</span>
                    <a href="{html.escape(fname)}?v={bust}" target="_blank" rel="noopener">Open PNG</a>
                  </figcaption>
                  <img src="{html.escape(fname)}?v={bust}" alt="{html.escape(title)}" loading="lazy">
                  {note_block}
                </figure>
                """
            )

    def baseline_badge(sha: str) -> str:
        prefix = sha[:7]
        parts = []
        for p in PROFILE_ORDER:
            matched = next(
                (r for (b, prof), r in latest.items() if prof == p and (prefix in b or prefix in (r.get("version") or ""))),
                None,
            )
            if matched and matched.get("connect_s"):
                try:
                    mins = float(matched["connect_s"]) / 60.0
                    short_p = p.replace("ssd-", "")
                    parts.append(f"{short_p}: {mins:.1f}m")
                except ValueError:
                    pass
        return " · ".join(parts)

    commit_graph_html = render_commit_graph_html(
        base,
        badge_fn=baseline_badge,
        subtitle="Benchmarked commits show connect time by profile",
    )

    doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Bitcoin Core Reindex-Chainstate Benchmarks on Beelink{experiment} (0 &rarr; 950,000)</title>
  <style>
{PAGE_CSS}  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <h1>Bitcoin Core <code>-reindex-chainstate</code> benchmarks on Beelink{experiment} (0 &rarr; 950,000)</h1>
      </div>
      <div class="meta">
        <span class="pill">Profiles: <strong>{len(PROFILE_ORDER)}</strong></span>
        <span class="pill">Completed: <strong>{len(latest)}</strong></span>
        {f"<span class='pill warn'>Failed/OOM: <strong>{len(failed)}</strong></span>" if failed else ""}
        <span>Updated: {html.escape(now_utc)}</span>
        <a href="#analysis">Analysis</a>
        <a href="/experiments/">Experiments</a>
        {results_link}
        <a href="summary.md">summary.md</a>
        {commentary_link}
      </div>
    </header>

    <div id="live-banner"></div>

    <section class="card">
      <h2>Connect time by binary and cache profile</h2>
      {comparison_table}
      <p class="muted">Speedups compare against master in the same profile. The last column compares each binary in its fastest profile with master in its fastest. Cells with repeats show the latest run, the run count and the range.</p>
    </section>

    <section class="charts-stack">
      {"".join(cards_html) or '<div class="card"><h2>Charts</h2><p class="muted">Timing, memory and I/O charts appear after the first full run.</p></div>'}
    </section>

    {analysis_section}

    {commit_graph_html}

    <footer>
      Beelink · AMD Ryzen AI 9 HX 470 · 32 GiB installed · blocks on Crucial 1 TB · chainstate on Samsung 990 PRO 2 TB.
      Options shared by every run: <code>{html.escape(" ".join(common_flags))}</code>. Each profile sets <code>-dbcache</code> and <code>-par</code>, and <code>-prevoutfetchthreads</code> to match where the binary supports it; extra options appear under each binary.
    </footer>
  </div>
  <script>
    let initialReportMtime = null;
    async function pollStatus() {{
      try {{
        const res = await fetch('/api/status.json', {{ cache: 'no-store' }});
        if (!res.ok) return;
        const s = await res.json();
        if (s.report_mtime) {{
          if (initialReportMtime === null) {{
            initialReportMtime = s.report_mtime;
          }} else if (s.report_mtime !== initialReportMtime) {{
            window.location.reload();
            return;
          }}
        }}
        const el = document.getElementById('live-banner');
        if (s.active) {{
          const runLabel = document.createElement('span');
          runLabel.textContent = s.run_id;
          const safeId = runLabel.innerHTML;
          runLabel.textContent = s.experiment;
          const safeExperiment = runLabel.innerHTML;
          const experimentHref = s.experiment === 'baseline' ? '/' : '/' + encodeURIComponent(s.experiment) + '/';
          const pct = (s.progress !== null && s.progress !== undefined)
            ? (s.progress * 100).toFixed(1)
            : Math.min(100, (s.height / s.target_height) * 100).toFixed(1);
          el.className = 'visible';
          el.innerHTML =
            '<span class="dot"></span><strong>Live run in <a href="' + experimentHref + '">' + safeExperiment + '</a>:</strong> <code>' + safeId + '</code> ' +
            '&middot; height <strong>' + s.height.toLocaleString() + '</strong> / ' + s.target_height.toLocaleString() + ' (' + pct + '% progress) ' +
            '&middot; elapsed <strong>' + (s.t_rel_s / 60).toFixed(1) + 'm</strong> ' +
            '&middot; mem anon <strong>' + s.anon_gib.toFixed(2) + ' GiB</strong> / cgroup <strong>' + s.cg_gib.toFixed(2) + ' GiB</strong> ' +
            '&middot; CS I/O R <strong>' + s.cs_r_gb.toFixed(1) + ' GB</strong> / W <strong>' + s.cs_w_gb.toFixed(1) + ' GB</strong> ' +
            '&middot; PSI io <strong>' + s.psi_io_full.toFixed(1) + '%</strong>';
        }} else {{
          el.className = '';
        }}
      }} catch (_) {{}}
    }}
    pollStatus();
    setInterval(pollStatus, 15000);
    document.querySelectorAll('a[href="#analysis"]').forEach(a => {{
      a.addEventListener('click', () => {{
        const d = document.getElementById('analysis');
        if (d) d.open = true;
      }});
    }});
  </script>
</body>
</html>
"""
    (charts / "index.html").write_text(doc)


def publish(base=Path("/srv/bench/baseline"), output=None):
    kind_path = base / "kind"
    if kind_path.exists() and kind_path.read_text().strip() == "live-ibd":
        import publish_ibd
        return publish_ibd.publish(base, output)
    # The baseline is the site root, and any other experiment publishes under /NAME/.
    output = output or Path("/srv/bench-public") / ("" if base.name == "baseline" else base.name)
    with (base / "profiles.tsv").open(newline="") as f:
        listed = [row["profile"] for row in csv.DictReader(f, delimiter="\t")]
        f.seek(0)
        profile = next(csv.DictReader(f, delimiter="\t"))
    successes = load_results(base)
    failures = load_failed_runs(base, int(profile["stop_height"]))
    series = chart_series(successes + failures)
    branches, latest, failed = index_runs(successes, failures, series)
    profiles = {r["profile"]: r for r in (*latest.values(), *failed.values())}
    # Listed profiles keep their file order, so an experiment can lay out its
    # grid. One-off profiles follow, largest cache first.
    PROFILE_ORDER[:] = [name for name in listed if name in profiles] + sorted(
        (name for name in profiles if name not in listed), key=lambda name: -int(profiles[name]["dbcache"]))
    PROFILE_TITLES.clear()
    one_storage = len({row["storage"] for row in profiles.values()}) == 1
    for name, row in profiles.items():
        storage = "" if one_storage else f'{row["storage"].upper()} | '
        cap = "" if row["mem_max"] == "none" else f', {row["mem_max"]} memory cap'
        cpus = run_cpus(base, row)
        pinned = "" if cpus == "all" else f", CPUs {cpus}"
        PROFILE_TITLES[name] = f'{storage}dbcache={row["dbcache"]} MiB{cap}{pinned}, -par={row["par"]}'
    output.mkdir(parents=True, exist_ok=True)
    # Finish the report before exposing it, with the HTML replaced last.
    with TemporaryDirectory(dir=output) as temp:
        charts = Path(temp)
        if branches:
            colors = branch_colors(branches)
            plot_resource_scaling(base, charts, branches, latest, colors)
            plot_total_time(charts, branches, latest, failed, colors, run_times(successes, series))
            plot_progress_curves(base, charts, branches, latest, failed, colors)
            plot_interval_throughput(base, charts, branches, latest, failed, colors)
            plot_memory_usage(base, charts, branches, latest, failed, colors)
            plot_disk_io_and_pressure(base, charts, branches, latest, failed, colors)
            plot_flushes_and_io_summary(charts, branches, latest, failed, colors)
            plot_disk_footprint_and_flushes(base, charts, branches, latest, failed, colors)
            plot_iops_and_pressure(base, charts, branches, latest, failed, colors)
            plot_stall_curves_and_cache_density(base, charts, branches, latest, failed, colors)
            stop = int(profile["stop_height"])
            plot_stage_breakdown(base, charts, branches, latest, failed, stop)
            plot_height_rows(base, charts, branches, latest, failed, colors, "11_leveldb_write_path.png",
                             "LevelDB Write Stalls & Compaction per 25k Blocks", [
                                 ("write stalls (L0 + memtable waits)", log_window_series(stop, "l0_stalls", "memtable_stalls")),
                                 ("compaction output (GB)", log_window_series(stop, "compacted_bytes", scale=1e-9)),
                             ])
            plot_height_rows(base, charts, branches, latest, failed, colors, "12_storage_activity.png",
                             "Block Reads, Writeback & Chainstate Size vs Height (30s rolling means)", [
                                 ("block device reads (GB/s)", sample_series(lambda s: s["blk_r_gb"], rate=True)),
                                 ("dirty page cache (GiB)", sample_series(lambda s: s["dirty_gb"])),
                                 ("chainstate on disk (GiB)", sample_series(lambda s: s["cs_mb"] / 1024.0, smooth=1)),
                             ])
        write_markdown_summary(charts, branches, latest, failed)
        write_html_report(base, charts, *index_runs(successes, failures), successes)
        for asset in sorted(charts.iterdir(), key=lambda path: path.name == "index.html"):
            asset.chmod(0o644)
            asset.replace(output / asset.name)
    write_experiments_index(base, output if base.name == "baseline" else output.parent)


if __name__ == "__main__":
    publish(*(Path(arg) for arg in sys.argv[1:]))
