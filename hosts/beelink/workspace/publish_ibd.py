#!/usr/bin/env python3
"""Generate comparison charts, summary markdown, and HTML report for live P2P IBD experiments."""

import csv
import datetime
import html
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

import publish as base_publish


def _f(val, default=None):
    if val is None or val == "" or val == "-":
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _i(val, default=0):
    if val is None or val == "" or val == "-":
        return default
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


def fmt_duration(seconds):
    if seconds is None:
        return "—"
    s = float(seconds)
    if s < 60:
        return f"{s:.0f}s"
    h = int(s // 3600)
    m = int((s % 3600) // 60)
    rem = int(round(s % 60))
    if rem == 60:
        m += 1
        rem = 0
    if m == 60:
        h += 1
        m = 0
    if h > 0:
        return f"{h}h {m:02d}m {rem:02d}s"
    return f"{m}m {rem:02d}s"


def series_name(row):
    label = row.get("label") or row.get("branch") or "run"
    sha = (row.get("commit") or "")[:7]
    if sha and sha not in label:
        return f"{label} ({sha})"
    return label


def load_run_stats(base: Path, run_id: str) -> dict | None:
    p = base / "runs" / run_id / "ibd_stats.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text())
    except Exception:
        return None


def assign_colors(rows):
    names = []
    for r in rows:
        n = series_name(r)
        if n not in names:
            names.append(n)
    colors = {}
    idx = 0
    for n in names:
        if n.startswith("master"):
            colors[n] = "#1f77b4"
        else:
            colors[n] = base_publish.PALETTE[idx % len(base_publish.PALETTE)]
            idx += 1
    return colors


def run_stop_height(row, stats_map) -> int:
    st = stats_map.get(row.get("run_id")) if stats_map else None
    if st and st.get("stop_height"):
        return _i(st.get("stop_height"))
    return _i(row.get("height"))


def plot_total_time(charts: Path, rows, stats_map, colors):
    if not rows:
        return
    master_row = next((r for r in rows if series_name(r).startswith("master")), None)
    master_ibd = _f(master_row["ibd_s"]) if master_row else None
    master_stop_h = run_stop_height(master_row, stats_map) if master_row else 0

    fig, ax = plt.subplots(figsize=(12, max(3.2, 0.9 * len(rows) + 1.8)))
    y = np.arange(len(rows))
    labels = []
    stop_heights = []
    header_m, sync_m, flush_m, shut_m = [], [], [], []
    for r in rows:
        h_s = _f(r.get("header_s"), 0.0)
        ibd_s = _f(r.get("ibd_s"), 0.0)
        fl_s = _f(r.get("flush_s"), 0.0)
        sh_s = _f(r.get("shutdown_s"), 0.0)
        net_sync_s = max(0.0, ibd_s - h_s - fl_s)
        header_m.append(h_s / 60.0)
        sync_m.append(net_sync_s / 60.0)
        flush_m.append(fl_s / 60.0)
        shut_m.append(sh_s / 60.0)
        stop_h = run_stop_height(r, stats_map)
        stop_heights.append(stop_h)
        prof = r.get("profile", "")
        meta = f"{prof} · 0 -> {stop_h:,}" if stop_h > 0 else prof
        labels.append(f"{series_name(r)}\n[{meta}]")

    header_m = np.array(header_m)
    sync_m = np.array(sync_m)
    flush_m = np.array(flush_m)
    shut_m = np.array(shut_m)

    ax.barh(y, header_m, color="#94a3b8", label="Header sync")
    ax.barh(y, sync_m, left=header_m, color="#3b82f6", label="Block sync (net)")
    ax.barh(y, flush_m, left=header_m + sync_m, color="#ef4444", label="Periodic flushes")
    ax.barh(y, shut_m, left=header_m + sync_m + flush_m, color="#475569", label="Shutdown flush")

    max_m = float(np.max(header_m + sync_m + flush_m + shut_m)) if len(rows) else 1.0
    for i, r in enumerate(rows):
        ibd_s = _f(r.get("ibd_s"), 0.0)
        wall_s = _f(r.get("wall_s"), ibd_s)
        total_m = (header_m[i] + sync_m[i] + flush_m[i] + shut_m[i])
        stop_h = stop_heights[i]
        suffix = ""
        if master_ibd and not series_name(r).startswith("master") and ibd_s > 0:
            if not master_stop_h or stop_h == master_stop_h:
                suffix = f" ({master_ibd / ibd_s:.2f}x)"
            elif stop_h > 0:
                suffix = f" (to {stop_h:,})"
        txt = f"IBD {fmt_duration(ibd_s)} / wall {fmt_duration(wall_s)}{suffix}"
        ax.text(total_m + max_m * 0.012, i, txt, va="center", fontsize=9)

    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=9)
    ax.invert_yaxis()
    ax.set_xlabel("Elapsed time (minutes)")
    ax.set_xlim(0, max_m * 1.42)
    unique_stops = {h for h in stop_heights if h > 0}
    if len(unique_stops) == 1:
        title = f"Live P2P IBD Time Breakdown (0 -> {next(iter(unique_stops)):,})"
    else:
        title = "Live P2P IBD Time Breakdown (by stop height)"
    ax.set_title(title, pad=28)
    ax.grid(axis="x", linestyle="--", alpha=0.35)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=4, frameon=False, fontsize=8.5)
    fig.tight_layout()
    fig.savefig(charts / "01_total_time.png", dpi=150)
    plt.close(fig)


def plot_progress_curves(charts: Path, rows, stats_map, colors):
    fig, ax = plt.subplots(figsize=(12, 5.2))
    plotted = False
    for r in rows:
        name = series_name(r)
        st = stats_map.get(r["run_id"])
        xs, ys = [0.0], [0.0]
        if st and st.get("windows"):
            h_s = st.get("header_s", 0.0)
            if h_s > 0:
                xs.append(0.001)
                ys.append(h_s / 60.0)
            for w in st["windows"]:
                xs.append(w["h_end"] / 1000.0)
                ys.append(w["t_s"] / 60.0)
        else:
            for mh, col in ((200, "t200k"), (300, "t300k"), (400, "t400k"), (500, "t500k"),
                            (600, "t600k"), (700, "t700k"), (800, "t800k"), (850, "t850k")):
                tv = _f(r.get(col))
                if tv is not None:
                    xs.append(float(mh))
                    ys.append(tv / 60.0)
        if len(xs) > 1:
            ax.plot(xs, ys, marker="o" if len(xs) <= 12 else None, markersize=4,
                    linewidth=2.2, color=colors[name], label=f"{name} ({fmt_duration(_f(r.get('ibd_s')))})")
            plotted = True
    if not plotted:
        plt.close(fig)
        return
    ax.set_xlabel("Block height (thousands)")
    ax.set_ylabel("Cumulative elapsed time (minutes)")
    ax.set_title("Cumulative IBD Elapsed Time vs Block Height")
    ax.grid(True, linestyle="--", alpha=0.35)
    ax.legend(loc="upper left", frameon=True, fontsize=9)
    fig.tight_layout()
    fig.savefig(charts / "02_progress_curves.png", dpi=150)
    plt.close(fig)


def plot_network_throughput(charts: Path, rows, stats_map, colors):
    fig, ax = plt.subplots(figsize=(12, 5.2))
    plotted = False
    link_caps = set()
    for r in rows:
        st = stats_map.get(r["run_id"])
        if not st or not st.get("windows"):
            continue
        xs = [w["h_end"] / 1000.0 for w in st["windows"] if w.get("rx_bytes", 0) > 0]
        ys = [w["mbps"] for w in st["windows"] if w.get("rx_bytes", 0) > 0]
        if xs:
            name = series_name(r)
            ax.plot(xs, ys, linewidth=2.1, color=colors[name],
                    label=f"{name} (avg {st.get('avg_mbps', 0):.0f} Mbps, peak {st.get('peak_25k_mbps', 0):.0f} Mbps)")
            plotted = True
            link_caps.add(_i(r.get("link_mbps"), 1000))
    if not plotted:
        plt.close(fig)
        return

    for cap in sorted(link_caps):
        tcp_ceil = cap * 0.94
        ax.axhline(tcp_ceil, color="#ef4444", linestyle="--", linewidth=1.3, alpha=0.8,
                   label=f"{cap / 1000:.0f} Gbps TCP ceiling (~{tcp_ceil:.0f} Mbps)")

    ax.set_xlabel("Block height (thousands)")
    ax.set_ylabel("Effective block download rate (Mbps)")
    ax.set_ylim(bottom=0)
    ax2 = ax.twinx()
    y0, y1 = ax.get_ylim()
    ax2.set_ylim(y0 / 8.0, y1 / 8.0)
    ax2.set_ylabel("Effective block download rate (MB/s)")
    ax.set_title("Effective Block Download Throughput per 25k-Block Window")
    ax.grid(True, linestyle="--", alpha=0.35)
    ax.legend(loc="lower right", frameon=True, fontsize=8.5)
    fig.tight_layout()
    fig.savefig(charts / "03_network_throughput.png", dpi=150)
    plt.close(fig)


def plot_peer_ramp_and_share(charts: Path, rows, stats_map, colors):
    ramp_runs = [(r, stats_map[r["run_id"]]) for r in rows
                 if r["run_id"] in stats_map and stats_map[r["run_id"]].get("peer_ramp")]
    peer_runs = [(r, stats_map[r["run_id"]]) for r in rows
                 if r["run_id"] in stats_map and stats_map[r["run_id"]].get("top_peers")]
    if not ramp_runs and not peer_runs:
        return

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 5.0))
    for r, st in ramp_runs:
        name = series_name(r)
        ts = [pt["t_s"] / 60.0 for pt in st["peer_ramp"]]
        tot = [pt["full"] + pt["block"] for pt in st["peer_ramp"]]
        full = [pt["full"] for pt in st["peer_ramp"]]
        ax1.plot(ts, tot, linewidth=2.2, color=colors[name], label=f"{name} (total outbound)")
        ax1.plot(ts, full, linewidth=1.3, linestyle="--", color=colors[name], alpha=0.75,
                 label=f"{name} (full-relay only)")
    ax1.set_xlabel("Minutes since startup")
    ax1.set_ylabel("Connected outbound peers")
    ax1.set_title("Outbound Peer Ramp (First 20 Minutes)")
    ax1.set_xlim(0, 20)
    ax1.set_ylim(bottom=0)
    ax1.grid(True, linestyle="--", alpha=0.35)
    if ramp_runs:
        ax1.legend(loc="lower right", frameon=True, fontsize=8)

    if peer_runs:
        y = np.arange(len(peer_runs))
        ylabels = []
        cmap = plt.get_cmap("tab10")
        for idx, (r, st) in enumerate(peer_runs):
            ylabels.append(series_name(r))
            total_gb = max(st.get("total_rx_gb", 0.0), sum(p["rx_gb"] for p in st["top_peers"]), 0.001)
            left = 0.0
            top8 = st["top_peers"][:8]
            for j, p in enumerate(top8):
                pct = 100.0 * p["rx_gb"] / total_gb
                ax2.barh(idx, pct, left=left, color=cmap(j % 10), edgecolor="white", linewidth=0.5)
                if pct >= 11:
                    ax2.text(left + pct / 2.0, idx, f"p{p['peer']}\n{pct:.0f}%", ha="center", va="center",
                             color="white", fontsize=7.5, fontweight="bold")
                left += pct
            rest = max(0.0, 100.0 - left)
            if rest > 0.5:
                ax2.barh(idx, rest, left=left, color="#94a3b8", edgecolor="white", linewidth=0.5)
                if rest >= 10:
                    ax2.text(left + rest / 2.0, idx, f"others\n{rest:.0f}%", ha="center", va="center",
                             color="white", fontsize=7.5)
        ax2.set_yticks(y)
        ax2.set_yticklabels(ylabels, fontsize=8.5)
        ax2.invert_yaxis()
        ax2.set_xlim(0, 100)
        ax2.set_xlabel("Share of total block bytes received (%)")
        ax2.set_title("Per-Peer Download Share (Top 8 Peers + Others)")
        ax2.grid(axis="x", linestyle="--", alpha=0.35)

    fig.tight_layout()
    fig.savefig(charts / "04_peer_ramp_and_share.png", dpi=150)
    plt.close(fig)


def plot_p2p_scheduling(charts: Path, rows, stats_map, colors):
    win_runs = [(r, stats_map[r["run_id"]]) for r in rows
                if r["run_id"] in stats_map and stats_map[r["run_id"]].get("windows")]
    if not win_runs:
        return

    fig, axes = plt.subplots(3, 1, figsize=(12, 8.8), sharex=True)
    for r, st in win_runs:
        name = series_name(r)
        xs = [w["h_end"] / 1000.0 for w in st["windows"]]
        axes[0].plot(xs, [w["stalls"] for w in st["windows"]], linewidth=1.9, color=colors[name], label=name)
        axes[1].plot(xs, [w["hedges"] for w in st["windows"]], linewidth=1.9, color=colors[name], label=f"{name} hedges")
        axes[1].plot(xs, [w["pauses"] for w in st["windows"]], linewidth=1.3, linestyle="--", color=colors[name],
                     alpha=0.8, label=f"{name} slow pauses")
        axes[2].plot(xs, [w["gaps_1s_s"] for w in st["windows"]], linewidth=1.9, color=colors[name], label=name)

    axes[0].set_ylabel("Stall events / 25k blks")
    axes[0].set_title("P2P Scheduling Health per 25k-Block Window")
    axes[1].set_ylabel("Hedges & pauses / 25k blks")
    axes[2].set_ylabel("UpdateTip gaps >=1s (s)")
    axes[2].set_xlabel("Block height (thousands)")
    for ax in axes:
        ax.set_ylim(bottom=0)
        ax.grid(True, linestyle="--", alpha=0.35)
        ax.legend(loc="upper right", frameon=True, fontsize=8)
    fig.tight_layout()
    fig.savefig(charts / "05_p2p_scheduling.png", dpi=150)
    plt.close(fig)


def plot_validation_and_flushes(charts: Path, rows, stats_map, colors):
    win_runs = [(r, stats_map[r["run_id"]]) for r in rows
                if r["run_id"] in stats_map and stats_map[r["run_id"]].get("windows")]
    if not win_runs:
        return

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12, 6.8), sharex=True)
    has_bench = False
    for r, st in win_runs:
        name = series_name(r)
        xs = [w["h_end"] / 1000.0 for w in st["windows"] if w.get("connect_ms_avg", 0) > 0]
        ys = [w["connect_ms_avg"] for w in st["windows"] if w.get("connect_ms_avg", 0) > 0]
        if xs:
            ax1.plot(xs, ys, linewidth=1.9, color=colors[name], label=name)
            has_bench = True
        fls = st.get("flushes", [])
        if fls:
            fx = [fl["height"] / 1000.0 for fl in fls]
            fy = [fl["duration_s"] for fl in fls]
            ax2.scatter(fx, fy, s=55, color=colors[name], label=f"{name} ({len(fls)} flushes, {sum(fy):.1f}s)")
            for fl in fls:
                lbl = f"{fl['duration_s']:.1f}s"
                if fl.get("mib"):
                    lbl += f" ({fl['mib']:.0f} MiB)"
                ax2.annotate(lbl, (fl["height"] / 1000.0, fl["duration_s"]),
                             textcoords="offset points", xytext=(6, 4), fontsize=8)

    if not has_bench and not any(st.get("flushes") for _, st in win_runs):
        plt.close(fig)
        return

    ax1.set_ylabel("Avg Connect block (ms/blk)")
    ax1.set_title("Block Validation Time ([bench]) and Periodic Coins Flushes ([coindb])")
    ax1.set_ylim(bottom=0)
    ax1.grid(True, linestyle="--", alpha=0.35)
    if has_bench:
        ax1.legend(loc="upper left", frameon=True, fontsize=8.5)

    ax2.set_ylabel("Flush duration (seconds)")
    ax2.set_xlabel("Block height (thousands)")
    ax2.set_ylim(bottom=0)
    ax2.grid(True, linestyle="--", alpha=0.35)
    handles, _ = ax2.get_legend_handles_labels()
    if handles:
        ax2.legend(loc="upper left", frameon=True, fontsize=8.5)

    fig.tight_layout()
    fig.savefig(charts / "06_validation_and_flushes.png", dpi=150)
    plt.close(fig)


def plot_peer_cohort_quality(charts: Path, rows, stats_map, colors):
    pq_runs = [
        (r, stats_map[r["run_id"]])
        for r in rows
        if r["run_id"] in stats_map and stats_map[r["run_id"]].get("peer_quality")
    ]
    if not pq_runs:
        return

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, max(4.2, 0.85 * len(pq_runs) + 1.8)))
    y = np.arange(len(pq_runs))
    ylabels = [series_name(r) for r, _ in pq_runs]

    fast_counts = []
    mid_counts = []
    slow_counts = []
    med_rates = []
    avg_rates = []
    bar_colors = []

    for r, st in pq_runs:
        pq = st["peer_quality"]
        tot = max(0, int(pq.get("downloading_peers", 0)))
        fast = max(0, int(pq.get("peers_ge_50mbps", 0)))
        slow = max(0, int(pq.get("peers_lt_10mbps", 0)))
        mid = max(0, tot - fast - slow)
        fast_counts.append(fast)
        mid_counts.append(mid)
        slow_counts.append(slow)
        med_rates.append(float(pq.get("median_peer_mbps", 0.0)))
        avg_rates.append(_f(r.get("avg_mbps"), 0.0))
        bar_colors.append(colors[series_name(r)])

    fast_arr = np.array(fast_counts)
    mid_arr = np.array(mid_counts)
    slow_arr = np.array(slow_counts)
    tot_arr = fast_arr + mid_arr + slow_arr

    ax1.barh(y, fast_arr, color="#22c55e", edgecolor="white", linewidth=0.6, label="Fast (>= 50 Mbps)")
    ax1.barh(y, mid_arr, left=fast_arr, color="#3b82f6", edgecolor="white", linewidth=0.6, label="Medium (10-50 Mbps)")
    ax1.barh(y, slow_arr, left=fast_arr + mid_arr, color="#ef4444", edgecolor="white", linewidth=0.6, label="Slow (< 10 Mbps)")

    for i in range(len(pq_runs)):
        if fast_arr[i] >= 2:
            ax1.text(fast_arr[i] / 2.0, i, str(fast_arr[i]), ha="center", va="center", color="white", fontsize=8.5, fontweight="bold")
        if mid_arr[i] >= 2:
            ax1.text(fast_arr[i] + mid_arr[i] / 2.0, i, str(mid_arr[i]), ha="center", va="center", color="white", fontsize=8.5, fontweight="bold")
        if slow_arr[i] >= 2:
            ax1.text(fast_arr[i] + mid_arr[i] + slow_arr[i] / 2.0, i, str(slow_arr[i]), ha="center", va="center", color="white", fontsize=8.5, fontweight="bold")
        ax1.text(tot_arr[i] + 0.6, i, f"{tot_arr[i]} peers (med {med_rates[i]:.0f} Mbps)", va="center", ha="left", fontsize=8.2)

    ax1.set_yticks(y)
    ax1.set_yticklabels(ylabels, fontsize=8.5)
    ax1.invert_yaxis()
    ax1.set_xlim(0, max(1, int(tot_arr.max())) * 1.48)
    ax1.set_xlabel("Active downloading peers (>= 10 blocks delivered)")
    ax1.set_title("Peer-Cohort Speed Breakdown", pad=26)
    ax1.grid(axis="x", linestyle="--", alpha=0.35)
    ax1.legend(loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=3, frameon=False, fontsize=8.2)

    # Right panel: median peer throughput vs achieved run average throughput
    ax2.scatter(med_rates, avg_rates, s=110, c=bar_colors, edgecolors="#0f172a", linewidths=1.0, zorder=3)
    x_max = max(med_rates) if med_rates else 50.0
    y_max = max(avg_rates) if avg_rates else 800.0
    # Place labels centered above each point, flipping below if another point shares a close y-band.
    order = sorted(range(len(pq_runs)), key=lambda idx: (avg_rates[idx], med_rates[idx]))
    placed_below = set()
    for pos, i in enumerate(order):
        if pos > 0:
            prev = order[pos - 1]
            if abs(avg_rates[i] - avg_rates[prev]) < 0.14 * max(y_max, 100.0) and prev not in placed_below:
                placed_below.add(prev)
    for i, (r, st) in enumerate(pq_runs):
        name = series_name(r)
        top3 = st["peer_quality"].get("top3_share_pct", 0.0)
        below = i in placed_below
        ha = "center"
        dx_pt = 0
        if med_rates[i] > x_max * 0.88:
            ha = "right"
            dx_pt = -4
        elif med_rates[i] < x_max * 0.12:
            ha = "left"
            dx_pt = 4
        dy_pt = -12 if below else 10
        va = "top" if below else "bottom"
        ax2.annotate(
            f"{name}\n({avg_rates[i]:.0f} Mbps, top-3: {top3:.0f}%)",
            (med_rates[i], avg_rates[i]),
            textcoords="offset points",
            xytext=(dx_pt, dy_pt),
            ha=ha,
            va=va,
            fontsize=8.0,
        )

    ax2.set_xlim(0, max(x_max * 1.22, 10.0))
    ax2.set_ylim(0, max(y_max * 1.24, 100.0))
    ax2.set_xlabel("Median active peer throughput (Mbps)  [peer draw quality]")
    ax2.set_ylabel("Achieved run average throughput (Mbps)")
    ax2.set_title("Peer Draw Quality vs Achieved IBD Throughput", pad=12)
    ax2.grid(True, linestyle="--", alpha=0.35)

    fig.tight_layout()
    fig.savefig(charts / "07_peer_cohort_quality.png", dpi=150)
    plt.close(fig)


def write_summary_md(charts: Path, rows):
    lines = ["# Live Mainnet P2P IBD Benchmarks (0 -> 850,000)\n"]
    if not rows:
        lines.append("No completed runs imported yet.\n")
        (charts / "summary.md").write_text("\n".join(lines))
        return
    lines.append("| Run | Profile | IBD Time | Net IBD (excl. flush) | Wall Time | Header | Avg Mbps | Peak 25k Mbps | Block-Relay Ramp | Stalls / Hedges / Pauses | Flushes |")
    lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for r in rows:
        ibd_s = _f(r.get("ibd_s"), 0.0)
        flush_s = _f(r.get("flush_s"), 0.0)
        net_ibd_s = max(0.0, ibd_s - flush_s) if ibd_s else None
        ramp = f"{fmt_duration(_f(r.get('ramp_block1_s')))} -> {fmt_duration(_f(r.get('ramp_block_all_s')))}"
        fl = f"{_i(r.get('flushes'))} ({flush_s:.1f}s)"
        lines.append(
            f"| `{series_name(r)}` | `{r.get('profile', '')}` | {fmt_duration(_f(r.get('ibd_s')))} | "
            f"{fmt_duration(net_ibd_s)} | "
            f"{fmt_duration(_f(r.get('wall_s')))} | {fmt_duration(_f(r.get('header_s')))} | "
            f"{_f(r.get('avg_mbps'), 0.0):.0f} | {_f(r.get('peak_25k_mbps'), 0.0):.0f} | {ramp} | "
            f"{_i(r.get('stalls'))} / {_i(r.get('hedges'))} / {_i(r.get('pauses'))} | {fl} |"
        )
    lines.append("")
    (charts / "summary.md").write_text("\n".join(lines))


def build_auto_snapshot(rows, stats_map):
    items = []
    for r in rows:
        name = series_name(r)
        st = stats_map.get(r["run_id"])
        ibd_s = _f(r.get("ibd_s"), 0.0)
        flush_s = _f(r.get("flush_s"), 0.0)
        shutdown_s = _f(r.get("shutdown_s"), 0.0)
        net_ibd_s = max(0.0, ibd_s - flush_s)
        bullets = [
            f"IBD <code>0 &rarr; {html.escape(str(r.get('height', '')))}</code> in <strong>{fmt_duration(ibd_s)}</strong> (net excl. mid-IBD flushes: <strong>{fmt_duration(net_ibd_s)}</strong>; wall <strong>{fmt_duration(_f(r.get('wall_s')))}</strong>, headers {fmt_duration(_f(r.get('header_s')))}, flushes+shutdown {fmt_duration(flush_s + shutdown_s)}).",
            f"Volume <strong>{_f(r.get('blocks_GiB'), 0.0):.1f} GiB</strong>, average <strong>{_f(r.get('avg_mbps'), 0.0):.0f} Mbps</strong> (peak 25k window {_f(r.get('peak_25k_mbps'), 0.0):.0f} Mbps on {_i(r.get('link_mbps'), 1000)} Mbps link).",
            f"P2P events: <strong>{_i(r.get('stalls')):,}</strong> stalls ({_i(r.get('stall_disc'))} stall disconnects), <strong>{_i(r.get('hedges')):,}</strong> hedges, <strong>{_i(r.get('pauses')):,}</strong> slow-peer pauses.",
        ]
        if st and st.get("peer_quality"):
            pq = st["peer_quality"]
            bullets.append(
                f"Peer cohort: <strong>{pq['downloading_peers']}</strong> active peers "
                f"(<strong>{pq['peers_ge_50mbps']}</strong> &ge;50 Mbps, <strong>{pq['peers_lt_10mbps']}</strong> &lt;10 Mbps, "
                f"median <strong>{pq['median_peer_mbps']:.0f} Mbps</strong>, top-3 share <strong>{pq['top3_share_pct']:.0f}%</strong>)."
            )
        if st and st.get("top_peers"):
            top = st["top_peers"][0]
            tot = max(st.get("total_rx_gb", 0.0), 0.001)
            top3_pct = 100.0 * sum(p["rx_gb"] for p in st["top_peers"][:3]) / tot
            extra = f" (top-3: {top3_pct:.0f}%)" if not st.get("peer_quality") else ""
            bullets.append(
                f"Top peer: <code>peer={top['peer']}</code> ({html.escape(top['type'])}) supplied <strong>{top['rx_gb']:.1f} GB</strong> ({100.0 * top['rx_gb'] / tot:.0f}% of total){extra}."
            )
        if st and st.get("summary", {}).get("opencon_ibd_dials"):
            bullets.append(f"Gated parallel IBD dials: <strong>{st['summary']['opencon_ibd_dials']}</strong> attempts.")
        items.append((name, r.get("profile", ""), bullets))
    return items


def write_html(base: Path, charts: Path, rows, stats_map):
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    master_ibd = next((_f(r["ibd_s"]) for r in rows if series_name(r).startswith("master")), None)

    tr_html = []
    for r in rows:
        name = html.escape(series_name(r))
        flags = html.escape(r.get("flags", ""))
        ibd_s = _f(r.get("ibd_s"))
        flush_s = _f(r.get("flush_s"), 0.0)
        net_ibd_s = max(0.0, ibd_s - flush_s) if ibd_s is not None else None
        speedup = ""
        if master_ibd and not series_name(r).startswith("master") and ibd_s:
            speedup = f" <span class='pos'>({master_ibd / ibd_s:.2f}x)</span>"
        ramp_b1 = fmt_duration(_f(r.get("ramp_block1_s")))
        ramp_all = fmt_duration(_f(r.get("ramp_block_all_s")))
        flags_line = f"<br><span class='muted'><code>{flags}</code></span>" if flags else ""
        tr_html.append(
            f"<tr>"
            f"<td><strong><code>{name}</code></strong>{flags_line}</td>"
            f"<td><code>{html.escape(r.get('profile', ''))}</code></td>"
            f"<td class='num'><strong>{fmt_duration(ibd_s)}</strong>{speedup}</td>"
            f"<td class='num'>{fmt_duration(net_ibd_s)}</td>"
            f"<td class='num'>{fmt_duration(_f(r.get('wall_s')))}</td>"
            f"<td class='num'>{fmt_duration(_f(r.get('header_s')))}</td>"
            f"<td class='num'>{_f(r.get('avg_mbps'), 0.0):.0f} Mbps</td>"
            f"<td class='num'>{_f(r.get('peak_25k_mbps'), 0.0):.0f} Mbps</td>"
            f"<td class='num'>{ramp_b1} / {ramp_all}</td>"
            f"<td class='num'>{_i(r.get('stalls')):,} / {_i(r.get('hedges')):,} / {_i(r.get('pauses')):,}</td>"
            f"<td class='num'>{_i(r.get('flushes'))} ({flush_s:.1f}s)</td>"
            f"</tr>"
        )

    table_html = f"""
      <div class="table-wrap">
        <table>
          <thead><tr>
            <th>Revision</th><th>Profile</th><th class="num">IBD (0&rarr;850k)</th><th class="num">Net IBD</th><th class="num">Wall</th>
            <th class="num">Headers</th><th class="num">Avg RX</th><th class="num">Peak 25k RX</th>
            <th class="num">1st / All Block-Relay</th><th class="num">Stalls / Hedges / Pauses</th>
            <th class="num">Flushes</th>
          </tr></thead>
          <tbody>{"".join(tr_html)}</tbody>
        </table>
      </div>""" if tr_html else "<p class='muted'>Waiting for the first imported live IBD run.</p>"

    chart_cards = [
        ("01_total_time.png", "Live IBD Wall & Stage Time Breakdown"),
        ("02_progress_curves.png", "Cumulative IBD Elapsed Time vs Height"),
        ("03_network_throughput.png", "Effective Block Download Throughput (25k-Block Windows)"),
        ("04_peer_ramp_and_share.png", "Outbound Peer Ramp & Per-Peer Download Share"),
        ("05_p2p_scheduling.png", "P2P Stalls, Frontier Hedges, Slow-Peer Pauses & Tip Gaps"),
        ("06_validation_and_flushes.png", "Block Validation Time & Periodic Coins Flushes"),
        ("07_peer_cohort_quality.png", "Peer-Cohort Quality & Speed Distribution"),
    ]
    chart_notes = base_publish.load_chart_notes(base)
    cards_html = []
    for fname, title in chart_cards:
        fpath = charts / fname
        if fpath.exists():
            bust = int(fpath.stat().st_mtime)
            note_md = chart_notes.get(fname, "")
            note_block = ""
            if note_md:
                note_html = base_publish.render_markdown_to_html(note_md)
                note_block = (
                    f"<details class='chart-notes'><summary>Click to show analysis</summary>"
                    f"<div class='chart-notes-body'>{note_html}</div></details>"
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
                </figure>"""
            )

    auto_blocks = []
    for name, prof, bullets in build_auto_snapshot(rows, stats_map):
        lis = "".join(f"<li>{b}</li>" for b in bullets)
        auto_blocks.append(f"<div class='auto-profile'><h3><code>{html.escape(name)}</code> <span class='muted'>{html.escape(prof)}</span></h3><ul>{lis}</ul></div>")
    auto_html = "\n".join(auto_blocks)

    commentary_path = base / "commentary.md"
    commentary_html = base_publish.render_markdown_to_html(commentary_path.read_text()) if commentary_path.exists() else ""
    commentary_link = '<a href="commentary.md">commentary.md</a>' if commentary_path.exists() else ""
    results_link = '<a href="results.tsv">results.tsv</a>' if (base / "results.tsv").exists() else ""
    run_by_sha = {}
    for r in rows:
        sha = (r.get("commit") or "").strip()
        if sha:
            for n in (7, 11, len(sha)):
                run_by_sha[sha[:n]] = r

    def ibd_badge(sha: str) -> str:
        run = run_by_sha.get(sha) or run_by_sha.get(sha[:11]) or run_by_sha.get(sha[:7])
        if not run:
            return ""
        return f"{fmt_duration(_f(run.get('ibd_s')))} · {_f(run.get('avg_mbps'), 0.0):.0f} Mbps"

    commit_graph_html = base_publish.render_commit_graph_html(
        base,
        badge_fn=ibd_badge,
        subtitle="Benchmarked tips highlighted with live IBD time",
    )

    doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Bitcoin Core Live P2P IBD Benchmarks ({html.escape(base.name)} experiment)</title>
  <style>
{base_publish.PAGE_CSS}  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <h1>Bitcoin Core live P2P IBD benchmarks: <code>{html.escape(base.name)}</code> experiment (0 &rarr; 850,000)</h1>
      </div>
      <div class="meta">
        <span class="pill">Runs: <strong>{len(rows)}</strong></span>
        <span>Updated: {html.escape(now_utc)}</span>
        <a href="#analysis">Analysis</a>
        <a href="/experiments/">Experiments</a>
        {results_link}
        <a href="summary.md">summary.md</a>
        {commentary_link}
      </div>
    </header>

    <section class="card">
      <h2>Live mainnet P2P IBD runs</h2>
      {table_html}
      <p class="muted">Runs start from an empty datadir (no <code>peers.dat</code> or <code>anchors.dat</code>) on public mainnet peers. Because live P2P peer draw varies between runs, check the per-peer download share chart alongside wall times.</p>
    </section>

    {commit_graph_html}

    <section class="charts-stack">
      {"".join(cards_html) or '<div class="card"><h2>Charts</h2><p class="muted">Charts appear after the first run with <code>ibd_stats.json</code> is imported.</p></div>'}
    </section>

    <details class="card analysis-toggle" id="analysis">
      <summary class="analysis-summary">
        <span class="summary-title">Run Snapshot &amp; Engineering Commentary <span class="summary-hint">(click to expand)</span></span>
        <span class="meta">{commentary_link}</span>
      </summary>
      <div class="analysis-body">
        <div class="analysis-grid">
          <div class="analysis-col">
            <h3 class="subhead">Per-Run Snapshot</h3>
            {auto_html or "<p class='muted'>Waiting for first completed run.</p>"}
          </div>
          <div class="analysis-col commentary-md">
            <h3 class="subhead">Engineering Notes</h3>
            {commentary_html or "<p class='muted'>No commentary notes yet.</p>"}
          </div>
        </div>
      </div>
    </details>

    <footer>
      runner-root &middot; 16-core &middot; 62 GiB RAM &middot; 1 Gbps Ethernet &middot; chainstate on Micron NVMe &middot; blocks on Samsung NVMe.
    </footer>
  </div>
  <script>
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


def publish(base: Path, output: Path | None = None):
    output = output or Path("/srv/bench-public") / base.name
    rows = base_publish.load_results(base)
    stats_map = {}
    for r in rows:
        st = load_run_stats(base, r["run_id"])
        if st:
            stats_map[r["run_id"]] = st

    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temp:
        charts = Path(temp)
        if rows:
            colors = assign_colors(rows)
            plot_total_time(charts, rows, stats_map, colors)
            plot_progress_curves(charts, rows, stats_map, colors)
            plot_network_throughput(charts, rows, stats_map, colors)
            plot_peer_ramp_and_share(charts, rows, stats_map, colors)
            plot_p2p_scheduling(charts, rows, stats_map, colors)
            plot_validation_and_flushes(charts, rows, stats_map, colors)
            plot_peer_cohort_quality(charts, rows, stats_map, colors)
        write_summary_md(charts, rows)
        write_html(base, charts, rows, stats_map)
        for asset in sorted(charts.iterdir(), key=lambda p: p.name == "index.html"):
            asset.chmod(0o644)
            asset.replace(output / asset.name)
    base_publish.write_experiments_index(base, output.parent)
