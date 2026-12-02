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


def latest_by_branch_profile(rows):
    """Keep the most recent successful run per (branch, profile), while preserving order."""
    latest = {}
    branches = []
    for r in rows:
        b = r["branch"]
        p = r["profile"]
        if b not in branches:
            branches.append(b)
        latest[(b, p)] = r
    return branches, latest


def load_failed_runs(base: Path, branches, latest, stop_height):
    failed = {}
    for result_path in sorted((base / "runs").glob("*/result.tsv")):
        if re.search(r"-h[0-9]+$", result_path.parent.name):
            continue  # Short runs are smoke tests.
        with result_path.open(newline="") as f:
            row = next(csv.DictReader(f, delimiter="\t"), None)
        if row is None or (row["rc"] == "0" and int(row["height"]) >= stop_height):
            continue
        key = (row["branch"], row["profile"])
        if key not in latest:
            failed[key] = row
            if row["branch"] not in branches:
                branches.append(row["branch"])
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


def baseline(branches):
    return next((b for b in branches if b == "master" or b.startswith("master-")), None)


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


def plot_total_time(charts: Path, branches, latest, failed, colors):
    present_profiles = [
        p for p in PROFILE_ORDER if any((b, p) in latest or (b, p) in failed for b in branches)
    ]
    if not present_profiles:
        return

    base_b = baseline(branches)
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
        for bar, v, is_fail in zip(bars, vals, fails):
            if is_fail and v > 0:
                bar.set_hatch("//")
                bar.set_alpha(0.55)
                bar.set_edgecolor("#111111")
            if v > 0:
                tag = f"{v:.1f}m (failed)" if (is_fail and narrow) else (f"{v:.1f}m\n(failed)" if is_fail else f"{v:.1f}m")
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
    if base_b is not None:
        base_t = {}
        for p in present_profiles:
            rb, _ = get_entry(latest, failed, base_b, p)
            base_t[p] = float(rb["connect_s"]) if (base_b, p) in latest and rb["connect_s"] != "-" else 0.0
        for i, b in enumerate(branches):
            vals, fails = [], []
            for p in present_profiles:
                r, is_fail = get_entry(latest, failed, b, p)
                tb = base_t[p]
                t = float(r["connect_s"]) if r and r["connect_s"] != "-" else 0.0
                vals.append(tb / t if not is_fail and tb > 0 and t > 0 else 0.0)
                fails.append(is_fail)
            offset = (i - (len(branches) - 1) / 2.0) * width
            bars = ax1.bar(x + offset, vals, width * 0.92, label=b, color=colors[b], alpha=0.9)
            for bar, v, is_fail in zip(bars, vals, fails):
                if is_fail and v > 0:
                    bar.set_hatch("//")
                    bar.set_alpha(0.55)
                    bar.set_edgecolor("#111111")
                if v > 0:
                    vstr = f"{v:.1f}x" if v >= 10.0 else f"{v:.2f}x"
                    tag = f"{vstr} (failed)" if is_fail else vstr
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
        ax1.margins(y=0.26 if narrow else 0.14)
        ax1.set_xticks(x)
        ax1.set_xticklabels(present_profiles, rotation=20, ha="right")
        ax1.set_ylabel(f"Speedup vs {base_b} (higher is faster)")
        ax1.set_title(f"Connect Speedup vs {base_b} (x)")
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

    fig.suptitle("Reindex-Chainstate Hardware Matrix (Height 0 to 950,000; hatched = OOM/failed)", fontsize=13, fontweight="bold", y=0.98)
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


def plot_progress_curves(base: Path, charts: Path, branches, latest, failed, colors):
    master = baseline(branches)
    has_master = master is not None and len(branches) >= 2 and len(PROFILE_ORDER) <= 3
    if has_master:
        fig, axes_2d = plt.subplots(2, len(PROFILE_ORDER), figsize=(16.5, 9.6), sharex=True, squeeze=False)
        row_specs = [
            (list(axes_2d[0]), branches, ""),
            (list(axes_2d[1]), [b for b in branches if b != master], " (zoomed, excl. master)"),
        ]
    else:
        fig, axes = make_profile_subplots(PROFILE_ORDER)
        row_specs = [(axes, branches, "")]

    for row_idx, (row_axes, row_branches, title_suffix) in enumerate(row_specs):
        is_bottom = (row_idx == len(row_specs) - 1)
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

    fig.suptitle("Cumulative Connect Time vs Block Height (Top: All Branches; Bottom: Zoomed excl. master)" if has_master else "Cumulative Connect Time vs Block Height", fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(charts / "02_progress_curves.png", dpi=160)
    plt.close(fig)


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
            if len(hs) < 2:
                continue
            xs, ys = [], []
            for j in range(1, len(hs)):
                dh = hs[j] - hs[j - 1]
                dt = ts[j] - ts[j - 1]
                if dh >= 1000 and dt > 0:
                    xs.append((hs[j] + hs[j - 1]) / 2000.0)
                    ys.append(dh / dt)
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
        ax.set_ylabel("Throughput (blocks / s, log)")
        ax.set_yscale("log")
        ax.grid(True, which="both", alpha=0.25)
        if not has_data:
            ax.text(0.5, 0.5, "Pending", ha="center", va="center", transform=ax.transAxes, color="gray")

    fig.suptitle("Block Connection Throughput Across Chain Height (25k-block windows)", fontsize=13, fontweight="bold", y=0.98)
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


def plot_memory_usage(base: Path, charts: Path, branches, latest, failed, colors):
    fig, axes = make_profile_subplots(PROFILE_ORDER)
    legend_handles = {}
    for ax, p in zip(axes, PROFILE_ORDER):
        has_data = False
        mem_cap_gb = None
        for b in branches:
            r, is_fail = get_entry(latest, failed, b, p)
            if not r:
                continue
            if r["mem_max"] != "none" and r["mem_max"].endswith("G"):
                mem_cap_gb = float(r["mem_max"][:-1])
            samples = load_samples(base, r["run_id"])
            if not samples:
                continue
            hs = [s["h"] / 1000.0 for s in samples]
            anon = [s["anon_gb"] for s in samples]
            (line,) = ax.plot(
                hs,
                anon,
                label=b,
                color=colors[b],
                linewidth=1.8,
                alpha=0.95,
                zorder=4,
                linestyle="--" if is_fail else "-",
            )
            if b not in legend_handles or not is_fail:
                legend_handles[b] = line
            has_data = True
        if mem_cap_gb is not None:
            ax.axhline(mem_cap_gb, color="black", linestyle=":", linewidth=1.3, zorder=5)
            ax.text(
                0.98,
                mem_cap_gb,
                f"MemoryMax ({mem_cap_gb:.0f}G)",
                transform=ax.get_yaxis_transform(),
                ha="right",
                va="bottom",
                fontsize=8,
                color="#333333",
            )
            ax.set_ylim(0, mem_cap_gb * 1.07)
        ax.set_title(PROFILE_TITLES.get(p, p), fontsize=10)
        ax.set_xlabel("Block height (k)")
        ax.set_ylabel("Anonymous RSS (GiB)")
        ax.grid(True, alpha=0.3)
        if not has_data:
            ax.text(0.5, 0.5, "Pending", ha="center", va="center", transform=ax.transAxes, color="gray")

    fig.suptitle("Anonymous Memory (RSS) vs Block Height (dashed = OOM/failed)", fontsize=13, fontweight="bold", y=0.98)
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
        max_r = 0.0
        for b in branches:
            r, is_fail = get_entry(latest, failed, b, p)
            if not r:
                continue
            samples = load_samples(base, r["run_id"])
            if not samples:
                continue
            pts = [(s["h"] / 1000.0, s["cs_r_gb"]) for s in samples if s["cs_r_gb"] >= 0.05]
            if not pts:
                continue
            xs = [pt[0] for pt in pts]
            ys = [pt[1] for pt in pts]
            max_r = max(max_r, max(ys))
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
        ax.set_ylabel("Cumulative Chainstate Reads (GB, log)")
        ax.set_yscale("log")
        if has_data:
            ax.set_ylim(0.2, max(10.0, max_r * 1.8))
        else:
            ax.text(0.5, 0.5, "No >0.05 GB reads", ha="center", va="center", transform=ax.transAxes, color="gray")
        ax.grid(True, which="both", alpha=0.25)

    fig.suptitle("Cumulative Chainstate Storage Reads vs Block Height (log scale; dashed = OOM/failed)", fontsize=13, fontweight="bold", y=0.98)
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
        (axes[1], "cs_write_GB", "Chainstate Device Writes (GB)", False),
        (axes[2], "flush_s", "Total Coins Flush Time (minutes)", False),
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
                    vals.append(sec / 60.0)
                    raw_secs.append(sec)
                    counts.append(int(float(r["flushes"])))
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
                        lbl = f"{raw_s:.0f}s ({cnt}x)" if raw_s < 60.0 else f"{v:.1f}m ({cnt}x)"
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
            ax.margins(y=0.34 if (key == "flush_s" and narrow) else (0.22 if narrow else 0.12))
            ax.grid(axis="y", alpha=0.3)
        ax.set_xticks(x)
        ax.set_xticklabels(present_profiles, rotation=20, ha="right")
        ax.set_title(title)

    fig.suptitle("Storage I/O Volume & Total Flush Time Across Hardware Matrix (hatched = OOM/failed)", fontsize=13, fontweight="bold", y=0.98)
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

    fig = plt.figure(figsize=(17.2, 5 * len(present_profiles) + 1))
    grid = fig.add_gridspec(len(present_profiles), 3)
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
                lbl = f"{f_gb:.1f}/{tot:.1f}G" if ex_gb >= 1.5 else f"{f_gb:.1f}G"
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
    ax0.set_title("Chainstate Size: Final (solid) + Peak (hatched)")
    ax0.grid(axis="y", alpha=0.3)

    for i, prof in enumerate(present_profiles):
        for col, smooth_win, title in [
            (1, 1, "Per-Flush Duration vs Height"),
            (2, 15, "Per-Flush Duration (15-flush average)"),
        ]:
            ax = fig.add_subplot(grid[i, col])
            has_data = False
            for b in branches:
                r, is_fail = get_entry(latest, failed, b, prof)
                if not r:
                    continue
                fl = load_flushes(base, r["run_id"])
                if not fl:
                    continue
                hs = [f[0] / 1000.0 for f in fl]
                ds = [f[2] for f in fl]
                if smooth_win <= 1 or len(ds) < smooth_win:
                    (line,) = ax.plot(
                        hs,
                        ds,
                        label=b,
                        color=colors[b],
                        linewidth=1.7,
                        alpha=0.92,
                        marker="o",
                        markersize=3.8,
                        linestyle="--" if is_fail else "-",
                        zorder=4,
                    )
                else:
                    ax.scatter(
                        hs,
                        ds,
                        color=colors[b],
                        s=7,
                        alpha=0.28,
                        zorder=2,
                    )
                    # Centered rolling mean
                    half = smooth_win // 2
                    sm_h, sm_d = [], []
                    for idx in range(len(ds)):
                        lo = max(0, idx - half)
                        hi = min(len(ds), idx + half + 1)
                        sm_h.append(hs[idx])
                        sm_d.append(sum(ds[lo:hi]) / (hi - lo))
                    (line,) = ax.plot(
                        sm_h,
                        sm_d,
                        label=b,
                        color=colors[b],
                        linewidth=2.0,
                        alpha=0.95,
                        linestyle="--" if is_fail else "-",
                        zorder=5,
                    )
                if b not in legend_handles:
                    legend_handles[b] = line
                has_data = True
            ax.set_title(f"{title} ({prof})", fontsize=10)
            ax.set_xlabel("Block height (k)")
            ax.set_ylabel("Flush duration (seconds)")
            ax.grid(True, alpha=0.3)
            if not has_data:
                ax.text(0.5, 0.5, "Pending", ha="center", va="center", transform=ax.transAxes, color="gray")

    fig.suptitle("On-Disk Chainstate Peak Footprint & Per-Flush Duration Scaling", fontsize=13, fontweight="bold", y=0.98)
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
    fig.savefig(charts / "07_disk_footprint_and_flushes.png", dpi=160)
    plt.close(fig)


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
            r_kib = (rb / 1024.0 / rios) if rios > 1000 else 0.0
            avg_io = sum(s["psi_io"] for s in srows) / len(srows)
            avg_mem = sum(s["psi_mem"] for s in srows) / len(srows)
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
        ax_iosz.set_title("Average Read Request Size (4 KiB = ideal random page read)")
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
            if tot >= 0.05:
                lbl = f"{io_v:.1f}+{mem_v:.1f}%" if mem_v >= 0.8 else f"{tot:.1f}%"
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
    ax_psi.set_ylabel("Mean Full-Cgroup Stall (% of run)")
    ax_psi.set_title("Mean Stall Pressure: PSI I/O (solid) + PSI Memory Reclaim (red hatch)")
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

    fig.suptitle("Storage Read Efficiency, Cgroup Stall Pressure (PSI), & Page-Cache Thrashing", fontsize=13, fontweight="bold", y=0.985)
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
    fig, axes = plt.subplots(len(PROFILE_ORDER), 2, figsize=(15, 5 * len(PROFILE_ORDER) + 1), squeeze=False)
    legend_handles = {}
    for prof, (ax, ax2) in zip(PROFILE_ORDER, axes):
        plot_stall_and_density_profile(base, prof, ax, ax2, branches, latest, failed, colors, legend_handles)

    fig.suptitle("Live I/O Stall Pressure Over Chain Height & In-Memory UTXO Density", fontsize=13, fontweight="bold", y=0.98)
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
    fig.savefig(charts / "09_stall_curves_and_cache_density.png", dpi=160)
    plt.close(fig)


def plot_stall_and_density_profile(base, prof, ax, ax2, branches, latest, failed, colors, legend_handles):
    bin_w = 50000
    title = f"I/O Stall Pressure vs Height ({prof}, 50k-block bins)"
    has_data = False
    for b in branches:
        r, is_fail = get_entry(latest, failed, b, prof)
        if not r:
            continue
        srows = load_samples(base, r["run_id"])
        if not srows:
            continue
        buckets = {}
        for s in srows:
            bidx = int(s["h"] // bin_w)
            buckets.setdefault(bidx, []).append(s["psi_io"])
        xs, ys = [], []
        for bidx in sorted(buckets):
            if bidx * bin_w >= 950000:
                continue
            xs.append((bidx * bin_w + bin_w / 2.0) / 1000.0)
            ys.append(sum(buckets[bidx]) / len(buckets[bidx]))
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
    ax.set_ylabel("Mean PSI I/O full stall (%)")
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
        ax2.grid(axis="y", alpha=0.3)
    else:
        ax2.text(0.5, 0.5, "Pending", ha="center", va="center", transform=ax2.transAxes, color="gray")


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

    if baseline(branches) and len(branches) >= 2:
        base_b = baseline(branches)
        ordered_b = [base_b] + [b for b in branches if b != base_b]
        present_p = [
            p for p in PROFILE_ORDER if any(get_entry(latest, failed, b, p)[0] is not None for b in ordered_b)
        ]
        if present_p:
            hdr = "| Branch | " + " | ".join(f"`{p}`" for p in present_p) + " |"
            sep = "| --- | " + " | ".join("---:" for _ in present_p) + " |"
            lines += [
                "",
                f"## Connect Time Comparison (baseline: `{base_b}`)",
                "",
                hdr,
                sep,
            ]
            base_t = {}
            for p in present_p:
                r_base, _ = get_entry(latest, failed, base_b, p)
                base_t[p] = float(r_base["connect_s"]) if (base_b, p) in latest and r_base["connect_s"] != "-" else 0.0
            for b in ordered_b:
                cols = []
                for p in present_p:
                    r, is_fail = get_entry(latest, failed, b, p)
                    if not r or r["connect_s"] == "-":
                        cols.append("-")
                        continue
                    t = float(r["connect_s"])
                    tag = " (failed)" if is_fail else ""
                    tb = base_t[p]
                    if b == base_b or tb <= 0 or is_fail:
                        cols.append(f"{t/60.0:.2f}m ({t:.1f}s){tag}")
                    else:
                        pct = (t - tb) / tb * 100.0
                        ratio = tb / t if t > 0 else 0.0
                        cols.append(f"{t/60.0:.2f}m ({pct:+.1f}%, {ratio:.2f}x){tag}")
                b_label = f"`{b}` (baseline)" if b == base_b else f"`{b}`"
                lines.append(f"| {b_label} | " + " | ".join(cols) + " |")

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


def write_html_report(base: Path, charts: Path, branches, latest, failed, profile):
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    chart_cards = [
        ("01_total_time_comparison.png", "Connect Time & Speedup vs master" if baseline(branches) else "Connect and Wall Time"),
        ("02_progress_curves.png", "Cumulative Connect Time vs Height (All + Zoomed)"),
        ("03_block_rate_by_height.png", "Throughput (25k-Block Windows)"),
        ("04_memory_usage.png", "Anonymous Memory (RSS) vs Height"),
        ("05_disk_io_cumulative.png", "Cumulative Chainstate Device Reads (log scale)"),
        ("06_io_and_flushes_summary.png", "Storage I/O Volume & Total Flush Time"),
        ("07_disk_footprint_and_flushes.png", "Peak vs Final Chainstate Size & Per-Flush Scaling"),
        ("08_iops_and_pressure.png", "Read I/O Efficiency, Stall Pressure (PSI), & Page-Cache Refaults"),
        ("09_stall_curves_and_cache_density.png", "Live I/O Stall Pressure & In-Memory UTXO Density"),
    ]

    result_rows_html = []
    for p in PROFILE_ORDER:
        for b in branches:
            r, is_fail = get_entry(latest, failed, b, p)
            if not r:
                continue
            wall_m = float(r["wall_s"]) / 60.0
            conn_s = float(r["connect_s"]) if r["connect_s"] != "-" else 0.0
            conn_m = conn_s / 60.0
            if is_fail:
                badge = f"<span class='badge fail'>OOM (rc={html.escape(str(r['rc']))})</span>" if int(r["oom_kills"]) > 0 else f"<span class='badge fail'>FAIL (rc={html.escape(str(r['rc']))})</span>"
                hs, ts = load_milestones(base, r["run_id"])
                ms = dict(zip(hs, ts))
                t300 = f"{ms[300000]:.1f}" if 300000 in ms else "-"
                t500 = f"{ms[500000]:.1f}" if 500000 in ms else "-"
                t700 = f"{ms[700000]:.1f}" if 700000 in ms else "-"
                t900 = f"{ms[900000]:.1f}" if 900000 in ms else "-"
            else:
                badge = "<span class='badge ok'>OK</span>"
                t300, t500, t700, t900 = r["t300k"], r["t500k"], r["t700k"], r["t900k"]
            samples_for_peak = load_samples(base, r["run_id"])
            end_cs = int(float(r["chainstate_MiB"]))
            peak_cs = max((int(s["cs_mb"]) for s in samples_for_peak), default=end_cs)
            peak_cs = max(peak_cs, end_cs)
            metrics = [
                ("Version", r["version"]),
                ("RAM cap", r["mem_max"]),
                ("Connect time (s)", r["connect_s"]),
                ("Time to 300k / 500k / 700k / 900k (s)", " / ".join((t300, t500, t700, t900))),
                ("Peak anonymous / cgroup memory (GiB)", f"{r['max_anon_GiB']} / {r['max_cg_GiB']}"),
                ("Chainstate reads / writes (GB)", f"{r['cs_read_GB']} / {r['cs_write_GB']}"),
                ("Flush count / time (s)", f"{r['flushes']} / {r['flush_s']}"),
                ("Chainstate end / peak (MiB)", f"{end_cs} / {peak_cs}"),
            ]
            metric_items = "".join(
                f"<div><dt>{name}</dt><dd>{html.escape(value)}</dd></div>"
                for name, value in metrics
            )
            connect_time = f"{conn_m:.2f}m" if r["connect_s"] != "-" else "—"
            result_rows_html.append(
                f"<details class='run{' row-fail' if is_fail else ''}'><summary><span class='run-summary'>"
                f"<span><strong>{html.escape(b)}</strong> {badge}</span>"
                f"<code>{html.escape(p)}</code>"
                f"<span>Wall {wall_m:.2f}m</span><span>Connect {connect_time}</span>"
                f"</span></summary><dl>{metric_items}</dl></details>"
            )

    speedup_section = ""
    if baseline(branches) and len(branches) >= 2:
        base_b = baseline(branches)
        ordered_b = [base_b] + [b for b in branches if b != base_b]
        present_p = [
            p for p in PROFILE_ORDER if any(get_entry(latest, failed, b, p)[0] is not None for b in ordered_b)
        ]
        if present_p:
            base_t = {}
            for p in present_p:
                r_base, _ = get_entry(latest, failed, base_b, p)
                base_t[p] = float(r_base["connect_s"]) if (base_b, p) in latest and r_base["connect_s"] != "-" else 0.0
            srows = []
            for b in ordered_b:
                b_tag = " <span class='muted'>(baseline)</span>" if b == base_b else ""
                tds = [f"<td><strong><code>{html.escape(b)}</code></strong>{b_tag}</td>"]
                for p in present_p:
                    r, is_fail = get_entry(latest, failed, b, p)
                    if not r or r["connect_s"] == "-":
                        tds.append("<td class='num muted'>-</td>")
                        continue
                    t = float(r["connect_s"])
                    fail_tag = " <span class='badge fail'>FAIL</span>" if is_fail else ""
                    tb = base_t[p]
                    if b == base_b or tb <= 0 or is_fail:
                        tds.append(f"<td class='num'><strong>{t/60.0:.2f}m</strong> <span class='muted'>({t:.1f}s)</span>{fail_tag}</td>")
                    else:
                        pct = (t - tb) / tb * 100.0
                        ratio = tb / t if t > 0 else 0.0
                        cls = "pos" if pct < 0 else "neg"
                        tds.append(
                            f"<td class='num'><strong>{t/60.0:.2f}m</strong> "
                            f"<span class='{cls}'>({pct:+.1f}%, {ratio:.2f}x)</span>{fail_tag}</td>"
                        )
                srows.append("<tr>" + "".join(tds) + "</tr>")
            ths = "".join(
                f"<th class='num'>{html.escape(p)}<br><span class='muted' style='font-weight:400;text-transform:none;letter-spacing:0;'>{html.escape(PROFILE_TITLES.get(p, p))}</span></th>"
                for p in present_p
            )
            speedup_section = f"""
            <section class="card">
              <h2>Connect Time Comparison Across Branches (baseline: <code>{html.escape(base_b)}</code>)</h2>
              <div class="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Branch</th>
                      {ths}
                    </tr>
                  </thead>
                  <tbody>
                    {"".join(srows)}
                  </tbody>
                </table>
              </div>
            </section>
            """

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

    commentary_link = '<a href="/commentary.md">commentary.md</a>' if commentary_path.exists() else ""
    results_link = '<a href="/results.tsv">results.tsv</a>' if (base / "results.tsv").exists() else ""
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

    doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Beelink Bitcoin Core Reindex-Chainstate Hardware Matrix (0 &rarr; 950,000)</title>
  <style>
    :root {{
      --bg: #0f1117;
      --surface: #171a22;
      --surface-2: #1e222d;
      --border: #282d3a;
      --text: #e6e9ef;
      --muted: #98a2b3;
      --accent: #58a6ff;
      --pos: #3fb950;
      --neg: #f85149;
      --warn-bg: rgba(248, 81, 73, 0.10);
    }}
    @media (prefers-color-scheme: light) {{
      :root {{
        --bg: #f6f8fa;
        --surface: #ffffff;
        --surface-2: #f3f5f8;
        --border: #d0d7de;
        --text: #1f2328;
        --muted: #656d76;
        --accent: #0969da;
        --pos: #1a7f37;
        --neg: #cf222e;
        --warn-bg: rgba(207, 34, 46, 0.08);
      }}
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 20px 24px 36px;
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    .wrap {{ max-width: 1560px; margin: 0 auto; }}
    header {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: baseline;
      gap: 12px;
      margin-bottom: 16px;
      padding-bottom: 14px;
      border-bottom: 1px solid var(--border);
    }}
    h1 {{ margin: 0; font-size: 1.45rem; }}
    h2 {{ margin: 0 0 12px 0; font-size: 1.08rem; }}
    h3 {{ margin: 14px 0 6px 0; font-size: 0.98rem; }}
    h4 {{ margin: 12px 0 4px 0; font-size: 0.92rem; color: var(--accent); }}
    .section-head {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      margin-bottom: 10px;
    }}
    .section-head h2 {{ margin: 0; }}
    .meta {{ color: var(--muted); font-size: 0.88rem; display: flex; flex-wrap: wrap; gap: 12px; align-items: center; }}
    .meta a {{ color: var(--accent); text-decoration: none; }}
    .meta a:hover {{ text-decoration: underline; }}
    .pill {{
      display: inline-block;
      padding: 3px 10px;
      border-radius: 999px;
      font-size: 0.82rem;
      border: 1px solid var(--border);
      background: var(--surface);
    }}
    .pill.warn {{ border-color: var(--neg); color: var(--neg); }}
    .badge {{
      display: inline-block;
      padding: 1px 6px;
      border-radius: 4px;
      font-size: 0.72rem;
      font-weight: 600;
      margin-left: 5px;
      vertical-align: middle;
    }}
    .badge.ok {{ background: rgba(63, 185, 80, 0.16); color: var(--pos); }}
    .badge.fail {{ background: rgba(248, 81, 73, 0.18); color: var(--neg); }}
    .run {{ border-top: 1px solid var(--border); padding: 8px 0; }}
    .run.row-fail {{ background: var(--warn-bg); }}
    .run summary {{ cursor: pointer; }}
    .run-summary {{
      display: inline-grid;
      width: calc(100% - 1.5em);
      grid-template-columns: minmax(0, 1fr) 9em 8em 9em;
      gap: 2px 12px;
      vertical-align: top;
      overflow-wrap: anywhere;
      font-variant-numeric: tabular-nums;
    }}
    .run dl {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(100%, 16em), 1fr));
      gap: 12px;
      margin: 12px 0 4px 1.5em;
    }}
    .run dt {{ font-size: 0.85em; color: var(--muted); }}
    .run dd {{ margin: 0; overflow-wrap: anywhere; }}
    @media (max-width: 700px) {{
      .run-summary {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    }}
    #live-banner {{
      margin-bottom: 16px;
      padding: 11px 16px;
      border-radius: 10px;
      border: 1px solid var(--border);
      background: var(--surface);
      font-size: 0.91rem;
      display: none;
    }}
    #live-banner.visible {{ display: block; }}
    .dot {{
      display: inline-block;
      width: 9px;
      height: 9px;
      border-radius: 50%;
      background: var(--pos);
      margin-right: 8px;
      vertical-align: middle;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 16px 18px;
      margin-bottom: 18px;
    }}
    .table-wrap {{ overflow-x: auto; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.87rem; }}
    th, td {{ padding: 7px 10px; border-bottom: 1px solid var(--border); text-align: left; white-space: nowrap; }}
    th {{ color: var(--muted); font-weight: 600; font-size: 0.79rem; text-transform: uppercase; letter-spacing: 0.03em; }}
    th.num, td.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
    .muted {{ color: var(--muted); }}
    .pos {{ color: var(--pos); font-weight: 600; }}
    .neg {{ color: var(--neg); font-weight: 600; }}
    code {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.85em; }}
    .charts-stack {{
      display: flex;
      flex-direction: column;
      gap: 20px;
      margin-bottom: 20px;
    }}
    .chart-card {{
      margin: 0;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      overflow: hidden;
    }}
    .chart-card figcaption {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 10px 16px;
      border-bottom: 1px solid var(--border);
      background: var(--surface-2);
      font-weight: 600;
      font-size: 0.94rem;
    }}
    .chart-card figcaption a {{ color: var(--accent); font-weight: 500; font-size: 0.84rem; text-decoration: none; }}
    .chart-card figcaption a:hover {{ text-decoration: underline; }}
    .chart-card img {{ display: block; width: 100%; height: auto; background: #ffffff; }}
    .chart-notes {{
      border-top: 1px solid var(--border);
      background: var(--surface-2);
    }}
    .chart-notes > summary {{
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
    }}
    .chart-notes > summary::-webkit-details-marker {{ display: none; }}
    .chart-notes > summary::before {{
      content: "\\25B8";
      font-size: 0.78rem;
      color: var(--accent);
      transition: transform 0.15s ease;
    }}
    .chart-notes[open] > summary::before {{ transform: rotate(90deg); }}
    .chart-notes > summary:hover {{ color: var(--text); }}
    .chart-notes-body {{
      padding: 6px 20px 14px 20px;
      border-top: 1px solid var(--border);
      background: var(--surface);
      font-size: 0.9rem;
      line-height: 1.55;
    }}
    .chart-notes-body ul, .chart-notes-body ol {{ margin: 6px 0; padding-left: 20px; }}
    .chart-notes-body li {{ margin-bottom: 6px; }}
    .chart-notes-body p {{ margin: 6px 0; }}
    .analysis-toggle {{ padding: 0; overflow: hidden; }}
    .analysis-summary {{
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
    }}
    .analysis-summary::-webkit-details-marker {{ display: none; }}
    .analysis-summary .summary-title {{
      font-size: 1.02rem;
      font-weight: 600;
      display: inline-flex;
      align-items: center;
      gap: 8px;
    }}
    .analysis-summary .summary-title::before {{
      content: "\\25B8";
      font-size: 0.85rem;
      color: var(--accent);
      transition: transform 0.15s ease;
    }}
    .analysis-toggle[open] > .analysis-summary .summary-title::before {{ transform: rotate(90deg); }}
    .analysis-summary .summary-hint {{ font-weight: 400; font-size: 0.84rem; color: var(--muted); }}
    .analysis-body {{ padding: 14px 18px 18px; border-top: 1px solid var(--border); }}
    .analysis-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(460px, 1fr));
      gap: 20px;
      margin-top: 8px;
    }}
    .analysis-col {{
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 14px 16px;
      font-size: 0.9rem;
    }}
    .analysis-col .subhead {{
      margin: 0 0 10px 0;
      padding-bottom: 6px;
      border-bottom: 1px solid var(--border);
      font-size: 0.86rem;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--muted);
    }}
    .analysis-col ul, .analysis-col ol {{ margin: 6px 0 10px 0; padding-left: 20px; }}
    .analysis-col li {{ margin-bottom: 6px; }}
    .analysis-col p {{ margin: 6px 0 10px 0; }}
    .analysis-col blockquote {{
      margin: 8px 0;
      padding: 6px 12px;
      border-left: 3px solid var(--accent);
      color: var(--muted);
    }}
    .auto-profile {{ margin-bottom: 12px; }}
    .auto-profile h3 {{ margin: 0 0 6px 0; }}
    footer {{ margin-top: 16px; color: var(--muted); font-size: 0.82rem; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <h1>Beelink Bitcoin Core Hardware Matrix: <code>-reindex-chainstate</code> (0 &rarr; 950,000)</h1>
      </div>
      <div class="meta">
        <span class="pill">Profiles: <strong>{len(PROFILE_ORDER)}</strong></span>
        <span class="pill">Completed: <strong>{len(latest)}</strong></span>
        {f"<span class='pill warn'>Failed/OOM: <strong>{len(failed)}</strong></span>" if failed else ""}
        <span>Updated: {html.escape(now_utc)}</span>
        <a href="#analysis">Analysis</a>
        {results_link}
        <a href="summary.md">summary.md</a>
        {commentary_link}
      </div>
    </header>

    <div id="live-banner"></div>

    {speedup_section}

    <section class="card">
      <h2>Runs (Latest per Branch &times; Profile)</h2>
      {"".join(result_rows_html) or '<p class="muted">Waiting for the first full run.</p>'}
    </section>

    <section class="charts-stack">
      {"".join(cards_html) or '<div class="card"><h2>Charts</h2><p class="muted">Timing, memory and I/O charts appear after the first full run.</p></div>'}
    </section>

    {analysis_section}

    <footer>
      Beelink · AMD Ryzen AI 9 HX 470 · 32 GiB installed · blocks on Crucial 1 TB · chainstate on Samsung 990 PRO 2 TB.
      Default run options: <code>-dbcache={int(profile["dbcache"])} -par={int(profile["par"])} -stopatheight={int(profile["stop_height"])}</code>.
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
          const pct = (s.progress !== null && s.progress !== undefined)
            ? (s.progress * 100).toFixed(1)
            : Math.min(100, (s.height / s.target_height) * 100).toFixed(1);
          el.className = 'visible';
          el.innerHTML =
            '<span class="dot"></span><strong>Live run:</strong> <code>' + safeId + '</code> ' +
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


def publish(base=Path("/srv/bench"), output=Path("/srv/bench-public")):
    with (base / "profiles.tsv").open(newline="") as f:
        profile = next(csv.DictReader(f, delimiter="\t"))
    branches, latest = latest_by_branch_profile(load_results(base))
    failed = load_failed_runs(base, branches, latest, int(profile["stop_height"]))
    profiles = {r["profile"]: r for r in (*latest.values(), *failed.values())}
    PROFILE_ORDER[:] = sorted(profiles, key=lambda name: -int(profiles[name]["dbcache"]))
    PROFILE_TITLES.clear()
    for name, row in profiles.items():
        PROFILE_TITLES[name] = f'{row["storage"].upper()} | dbcache={row["dbcache"]} MiB'
    master = baseline(branches)
    if master:
        branches.remove(master)
        branches.insert(0, master)
    output.mkdir(parents=True, exist_ok=True)
    # Finish the report before exposing it, with the HTML replaced last.
    with TemporaryDirectory(dir=output) as temp:
        charts = Path(temp)
        if branches:
            colors = branch_colors(branches)
            plot_total_time(charts, branches, latest, failed, colors)
            plot_progress_curves(base, charts, branches, latest, failed, colors)
            plot_interval_throughput(base, charts, branches, latest, failed, colors)
            plot_memory_usage(base, charts, branches, latest, failed, colors)
            plot_disk_io_and_pressure(base, charts, branches, latest, failed, colors)
            plot_flushes_and_io_summary(charts, branches, latest, failed, colors)
            plot_disk_footprint_and_flushes(base, charts, branches, latest, failed, colors)
            plot_iops_and_pressure(base, charts, branches, latest, failed, colors)
            plot_stall_curves_and_cache_density(base, charts, branches, latest, failed, colors)
        write_markdown_summary(charts, branches, latest, failed)
        write_html_report(base, charts, branches, latest, failed, profile)
        for asset in sorted(charts.iterdir(), key=lambda path: path.name == "index.html"):
            asset.chmod(0o644)
            asset.replace(output / asset.name)


if __name__ == "__main__":
    publish(*(Path(arg) for arg in sys.argv[1:]))
