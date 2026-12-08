#!/usr/bin/env python3
"""Extract compact IBD stats from a live Bitcoin Core debug.log and import into /srv/bench/ibd."""

import argparse
import csv
import datetime
import gzip
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

RESULTS_COLUMNS = [
    "run_id",
    "label",
    "branch",
    "commit",
    "profile",
    "host",
    "link_mbps",
    "rc",
    "height",
    "wall_s",
    "ibd_s",
    "header_s",
    "shutdown_s",
    "t200k",
    "t300k",
    "t400k",
    "t500k",
    "t600k",
    "t700k",
    "t800k",
    "t850k",
    "blocks_GiB",
    "avg_mbps",
    "peak_25k_mbps",
    "ramp_full8_s",
    "ramp_block1_s",
    "ramp_block_all_s",
    "stalls",
    "stall_disc",
    "pauses",
    "hedges",
    "flushes",
    "flush_s",
    "flags",
]

RE_TS = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?)Z ")
RE_HEIGHT = re.compile(r"height=(\d+)")
RE_PEER = re.compile(r"peer=(\d+)")
RE_RX_BLOCK = re.compile(r"received: block \((\d+) bytes\) peer=(\d+)")
RE_NEW_PEER = re.compile(r"New (outbound-full-relay|block-relay-only) peer connected:.*peer=(\d+)")
RE_CONNECT_BLK = re.compile(r"- Connect block:\s+([0-9.]+)ms")
RE_FLUSH_LANDED = re.compile(r"Coins write-out run landed:.*?\(([0-9.]+) MiB\), settled at height (\d+)")
RE_FLUSH_MASTER = re.compile(r"Flushed .*?(\d+) coins.*?([0-9.]+)ms")
RE_CMD_ARG = re.compile(r'Command-line arg: ([^=]+)="([^"]*)"')
RE_IBD_TARGET = re.compile(r"setting IBD extra block-relay-only peers=true \(target=(\d+)\)")

WINDOW_SIZE = 25000


def parse_iso(ts_str: str) -> float:
    return datetime.datetime.fromisoformat(ts_str + "+00:00").timestamp()


def open_log(path: Path):
    if path.suffix == ".gz":
        return gzip.open(path, "rt", errors="replace")
    return path.open("r", errors="replace")


def parse_results_kv(path: Path | None) -> dict[str, str]:
    kv: dict[str, str] = {}
    if not path or not path.exists():
        return kv
    for line in path.read_text().splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            kv[k.strip()] = v.strip()
    return kv


def extract_stats(
    log_path: Path,
    results_kv: dict[str, str],
    *,
    label: str,
    branch: str,
    commit: str,
    profile: str,
    host: str,
    link_mbps: int,
    stop_height: int,
    blocks_gib: float | None,
    flags_override: str | None,
) -> dict:
    start_ts: float | None = parse_iso(results_kv["start"].rstrip("Z")) if "start" in results_kv else None
    end_ts: float | None = parse_iso(results_kv["end"].rstrip("Z")) if "end" in results_kv else None
    first_ts: float | None = None
    last_ts: float | None = None

    cmd_args: dict[str, str] = {}
    block_relay_target = 2
    max_height = 0
    milestones: dict[int, float] = {}
    t_first_block: float | None = None
    t_stop_height: float | None = None

    # Per-25k window accumulators keyed by window end height (25000, 50000, ...)
    win_end_t: dict[int, float] = {}
    win_rx_bytes: defaultdict[int, int] = defaultdict(int)
    win_stalls: defaultdict[int, int] = defaultdict(int)
    win_hedges: defaultdict[int, int] = defaultdict(int)
    win_pauses: defaultdict[int, int] = defaultdict(int)
    win_gaps_count: defaultdict[int, int] = defaultdict(int)
    win_gaps_s: defaultdict[int, float] = defaultdict(float)
    win_connect_ms_sum: defaultdict[int, float] = defaultdict(float)
    win_connect_ms_n: defaultdict[int, int] = defaultdict(int)
    win_flush_s: defaultdict[int, float] = defaultdict(float)

    prev_tip_ts: float | None = None
    gap_hist: Counter[str] = Counter()

    # Peer tracking
    peer_types: dict[int, str] = {}
    active_full: set[int] = set()
    active_block: set[int] = set()
    peer_rx_bytes: defaultdict[int, int] = defaultdict(int)
    peer_rx_blocks: defaultdict[int, int] = defaultdict(int)
    peer_first_rx: dict[int, float] = {}
    peer_last_rx: dict[int, float] = {}
    peer_ramp_events: list[tuple[float, int, int]] = []
    ramp_full8_s: float | None = None
    ramp_block1_s: float | None = None
    ramp_block_all_s: float | None = None

    # Flush tracking
    flush_start_ts: float | None = None
    flush_start_height: int = 0
    flush_mode: str = ""
    flushes: list[dict] = []

    stalls_total = 0
    stall_disc_total = 0
    pauses_total = 0
    hedges_total = 0
    opencon_ibd_dials = 0
    total_rx_bytes = 0

    def drop_active_peer(line: str, rel_s: float) -> None:
        m_p = RE_PEER.search(line)
        if not m_p:
            return
        pid = int(m_p.group(1))
        changed = False
        if pid in active_full:
            active_full.discard(pid)
            changed = True
        if pid in active_block:
            active_block.discard(pid)
            changed = True
        if changed and rel_s <= 1800:
            peer_ramp_events.append((rel_s, len(active_full), len(active_block)))

    with open_log(log_path) as f:
        for line in f:
            m_ts = RE_TS.match(line)
            if not m_ts:
                continue
            ts = parse_iso(m_ts.group(1))
            if first_ts is None:
                first_ts = ts
                if start_ts is None:
                    start_ts = ts
            last_ts = ts
            rel_s = ts - start_ts

            if "Command-line arg:" in line:
                m_arg = RE_CMD_ARG.search(line)
                if m_arg:
                    cmd_args[m_arg.group(1)] = m_arg.group(2)
                continue

            if "setting IBD extra block-relay-only peers=true" in line:
                m_tgt = RE_IBD_TARGET.search(line)
                if m_tgt:
                    block_relay_target = int(m_tgt.group(1))
                continue

            if "[opencon-ibd]" in line and "trying " in line:
                opencon_ibd_dials += 1

            cur_win = ((max_height // WINDOW_SIZE) + 1) * WINDOW_SIZE

            if "UpdateTip: new best=" in line:
                m_h = RE_HEIGHT.search(line)
                if m_h:
                    h = int(m_h.group(1))
                    if h > max_height:
                        max_height = h
                    if t_first_block is None and h >= 1:
                        t_first_block = rel_s
                    if t_stop_height is None and h >= stop_height:
                        t_stop_height = rel_s
                    for mh in (200000, 300000, 400000, 500000, 600000, 700000, 800000, 850000):
                        if mh not in milestones and h >= mh:
                            milestones[mh] = rel_s
                    w = ((h - 1) // WINDOW_SIZE + 1) * WINDOW_SIZE if h > 0 else WINDOW_SIZE
                    win_end_t[w] = rel_s
                    if prev_tip_ts is not None:
                        dt = ts - prev_tip_ts
                        if dt >= 0.5:
                            if dt >= 10:
                                gap_hist[">=10s"] += 1
                            elif dt >= 5:
                                gap_hist["5-10s"] += 1
                            elif dt >= 2:
                                gap_hist["2-5s"] += 1
                            elif dt >= 1:
                                gap_hist["1-2s"] += 1
                            else:
                                gap_hist["0.5-1s"] += 1
                            if dt >= 1.0:
                                win_gaps_count[w] += 1
                                win_gaps_s[w] += dt
                    prev_tip_ts = ts
            elif "received: block (" in line:
                m_rx = RE_RX_BLOCK.search(line)
                if m_rx:
                    nbytes = int(m_rx.group(1))
                    pid = int(m_rx.group(2))
                    total_rx_bytes += nbytes
                    peer_rx_bytes[pid] += nbytes
                    peer_rx_blocks[pid] += 1
                    if pid not in peer_first_rx:
                        peer_first_rx[pid] = ts
                    peer_last_rx[pid] = ts
                    win_rx_bytes[cur_win] += nbytes
            elif "Stall started" in line:
                stalls_total += 1
                win_stalls[cur_win] += 1
            elif "Peer is stalling block download" in line:
                stall_disc_total += 1
                drop_active_peer(line, rel_s)
            elif "Pausing IBD block requests from slow peer" in line:
                pauses_total += 1
                win_pauses[cur_win] += 1
            elif "Hedging frontier block" in line or "Hedging block " in line:
                hedges_total += 1
                win_hedges[cur_win] += 1
            elif "peer connected:" in line:
                m_np = RE_NEW_PEER.search(line)
                if m_np:
                    ctype = m_np.group(1)
                    pid = int(m_np.group(2))
                    peer_types[pid] = ctype
                    if ctype == "outbound-full-relay":
                        active_full.add(pid)
                        if ramp_full8_s is None and len(active_full) >= 8:
                            ramp_full8_s = rel_s
                    else:
                        active_block.add(pid)
                        if ramp_block1_s is None and len(active_block) >= 1:
                            ramp_block1_s = rel_s
                        if ramp_block_all_s is None and len(active_block) >= block_relay_target:
                            ramp_block_all_s = rel_s
                    if rel_s <= 1800:
                        peer_ramp_events.append((rel_s, len(active_full), len(active_block)))
            elif (
                "Cleared nodestate for peer=" in line
                or "disconnecting peer=" in line
                or "rotating slow temporary IBD helper peer=" in line
                or "disconnecting extra " in line
            ):
                drop_active_peer(line, rel_s)
            elif "- Connect block:" in line:
                m_cb = RE_CONNECT_BLK.search(line)
                if m_cb:
                    win_connect_ms_sum[cur_win] += float(m_cb.group(1))
                    win_connect_ms_n[cur_win] += 1
            elif "Writing chainstate to disk:" in line:
                m_mode = re.search(r"flush mode=(\w+)", line)
                flush_mode = m_mode.group(1) if m_mode else "UNKNOWN"
            elif "Starting a coins write-out run:" in line:
                flush_start_ts = ts
                flush_start_height = max_height
            elif "Coins write-out run landed:" in line:
                m_fl = RE_FLUSH_LANDED.search(line)
                if m_fl and flush_start_ts is not None:
                    dur = ts - flush_start_ts
                    mib = float(m_fl.group(1))
                    fh = int(m_fl.group(2))
                    is_shutdown = t_stop_height is not None and rel_s > t_stop_height
                    if not is_shutdown:
                        flushes.append({
                            "t_s": round(flush_start_ts - start_ts, 2),
                            "height": fh,
                            "duration_s": round(dur, 2),
                            "mib": round(mib, 1),
                            "mode": flush_mode or "PERIODIC",
                        })
                        w = ((fh - 1) // WINDOW_SIZE + 1) * WINDOW_SIZE if fh > 0 else WINDOW_SIZE
                        win_flush_s[w] += dur
                    flush_start_ts = None
            elif "Flushed" in line and "coins" in line and "ms" in line:
                m_fm = RE_FLUSH_MASTER.search(line)
                if m_fm:
                    dur = float(m_fm.group(2)) / 1000.0
                    is_shutdown = t_stop_height is not None and rel_s > t_stop_height
                    if not is_shutdown and dur >= 0.5:
                        flushes.append({
                            "t_s": round(rel_s, 2),
                            "height": max_height,
                            "duration_s": round(dur, 2),
                            "mib": 0.0,
                            "mode": flush_mode or "FLUSH",
                        })
                        win_flush_s[cur_win] += dur

    assert start_ts is not None and last_ts is not None, f"No timestamped lines found in {log_path}"
    if end_ts is None:
        end_ts = last_ts

    wall_s = float(results_kv["elapsed_seconds"]) if "elapsed_seconds" in results_kv else (end_ts - start_ts)
    ibd_s = t_stop_height if t_stop_height is not None else (prev_tip_ts - start_ts if prev_tip_ts else wall_s)
    header_s = t_first_block or 0.0
    shutdown_s = max(0.0, wall_s - ibd_s)

    # Build 25k-block window series up to stop_height
    windows = []
    prev_t = header_s
    peak_25k_mbps = 0.0
    for h_end in range(WINDOW_SIZE, stop_height + 1, WINDOW_SIZE):
        if h_end not in win_end_t:
            continue
        t_s = win_end_t[h_end]
        dt_s = max(0.001, t_s - prev_t)
        rxb = win_rx_bytes[h_end]
        mbps = (rxb * 8.0) / dt_s / 1e6
        if mbps > peak_25k_mbps:
            peak_25k_mbps = mbps
        n_cb = win_connect_ms_n[h_end]
        windows.append({
            "h_end": h_end,
            "t_s": round(t_s, 2),
            "dt_s": round(dt_s, 2),
            "rx_bytes": rxb,
            "mbps": round(mbps, 1),
            "stalls": win_stalls[h_end],
            "hedges": win_hedges[h_end],
            "pauses": win_pauses[h_end],
            "gaps_1s_count": win_gaps_count[h_end],
            "gaps_1s_s": round(win_gaps_s[h_end], 2),
            "connect_ms_avg": round(win_connect_ms_sum[h_end] / n_cb, 3) if n_cb else 0.0,
            "flush_s": round(win_flush_s[h_end], 2),
        })
        prev_t = t_s

    # Sample peer ramp on a 15-second grid from 0..1200s
    peer_ramp = []
    ev_idx = 0
    cur_f, cur_b = 0, 0
    for t_grid in range(0, 1201, 15):
        while ev_idx < len(peer_ramp_events) and peer_ramp_events[ev_idx][0] <= t_grid:
            _, cur_f, cur_b = peer_ramp_events[ev_idx]
            ev_idx += 1
        peer_ramp.append({"t_s": t_grid, "full": cur_f, "block": cur_b})

    def peer_active_mbps(pid: int) -> float:
        span = max(1.0, peer_last_rx.get(pid, 0.0) - peer_first_rx.get(pid, 0.0))
        return (peer_rx_bytes[pid] * 8.0) / span / 1e6

    top_peers = []
    for pid, rxb in sorted(peer_rx_bytes.items(), key=lambda kv: kv[1], reverse=True)[:15]:
        top_peers.append({
            "peer": pid,
            "type": peer_types.get(pid, "unknown"),
            "rx_gb": round(rxb / 1e9, 3),
            "avg_mbps": round(peer_active_mbps(pid), 1),
        })

    active_peer_rates = sorted(
        peer_active_mbps(pid)
        for pid, nblk in peer_rx_blocks.items()
        if nblk >= 10
    )
    if active_peer_rates:
        mid = len(active_peer_rates) // 2
        median_peer_mbps = (
            active_peer_rates[mid]
            if len(active_peer_rates) % 2 == 1
            else 0.5 * (active_peer_rates[mid - 1] + active_peer_rates[mid])
        )
    else:
        median_peer_mbps = 0.0
    top3_bytes = sum(rxb for _, rxb in sorted(peer_rx_bytes.items(), key=lambda kv: kv[1], reverse=True)[:3])
    peer_quality = {
        "downloading_peers": len(active_peer_rates),
        "peers_ge_50mbps": sum(1 for pid, rxb in peer_rx_bytes.items() if rxb >= 100_000_000 and peer_active_mbps(pid) >= 50.0),
        "peers_lt_10mbps": sum(1 for r in active_peer_rates if r < 10.0),
        "median_peer_mbps": round(median_peer_mbps, 1),
        "top3_share_pct": round((100.0 * top3_bytes / total_rx_bytes) if total_rx_bytes > 0 else 0.0, 1),
    }

    if blocks_gib is None:
        blocks_gib = total_rx_bytes / (1024 ** 3)
    avg_mbps = (total_rx_bytes * 8.0 / ibd_s / 1e6) if ibd_s > 0 else 0.0

    keep_flags = ("dbcache", "blockcache", "par", "prevoutfetchthreads", "connectwindow")
    if flags_override is not None:
        flags = flags_override
    else:
        flags = " ".join(f"-{k}={cmd_args[k]}" for k in keep_flags if k in cmd_args)

    start_iso = results_kv.get("start") or datetime.datetime.fromtimestamp(start_ts, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    end_iso = results_kv.get("end") or datetime.datetime.fromtimestamp(end_ts, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ts_slug = start_iso.replace("-", "").replace(":", "")
    short_sha = commit[:11] if commit else "unknown"
    run_id = f"{ts_slug}-{label}-{short_sha}-{profile}"

    flush_s_total = sum(fl["duration_s"] for fl in flushes)
    rc = int(results_kv.get("exit_code", "0"))

    return {
        "run_id": run_id,
        "label": label,
        "branch": branch,
        "commit": commit,
        "profile": profile,
        "host": host,
        "link_mbps": link_mbps,
        "rc": rc,
        "start_iso": start_iso,
        "end_iso": end_iso,
        "stop_height": stop_height,
        "height": max_height,
        "wall_s": round(wall_s, 2),
        "ibd_s": round(ibd_s, 2),
        "header_s": round(header_s, 2),
        "shutdown_s": round(shutdown_s, 2),
        "milestones": {str(k): round(v, 2) for k, v in sorted(milestones.items())},
        "blocks_gib": round(blocks_gib, 2),
        "total_rx_gb": round(total_rx_bytes / 1e9, 2),
        "avg_mbps": round(avg_mbps, 1),
        "peak_25k_mbps": round(peak_25k_mbps, 1),
        "flags": flags,
        "windows": windows,
        "peer_ramp": peer_ramp,
        "top_peers": top_peers,
        "peer_quality": peer_quality,
        "flushes": flushes,
        "gap_hist": dict(gap_hist),
        "summary": {
            "stalls": stalls_total,
            "stall_disc": stall_disc_total,
            "pauses": pauses_total,
            "hedges": hedges_total,
            "flushes": len(flushes),
            "flush_s": round(flush_s_total, 2),
            "opencon_ibd_dials": opencon_ibd_dials,
            "ramp_full8_s": round(ramp_full8_s, 1) if ramp_full8_s is not None else None,
            "ramp_block1_s": round(ramp_block1_s, 1) if ramp_block1_s is not None else None,
            "ramp_block_all_s": round(ramp_block_all_s, 1) if ramp_block_all_s is not None else None,
        },
    }


def stats_to_tsv_row(stats: dict) -> dict[str, str]:
    ms = stats.get("milestones", {})
    s = stats.get("summary", {})

    def fmt(val):
        return "-" if val is None else str(val)

    return {
        "run_id": stats["run_id"],
        "label": stats["label"],
        "branch": stats["branch"],
        "commit": stats["commit"],
        "profile": stats["profile"],
        "host": stats["host"],
        "link_mbps": str(stats["link_mbps"]),
        "rc": str(stats.get("rc", 0)),
        "height": str(stats["height"]),
        "wall_s": f"{stats['wall_s']:.2f}",
        "ibd_s": f"{stats['ibd_s']:.2f}",
        "header_s": f"{stats['header_s']:.2f}",
        "shutdown_s": f"{stats['shutdown_s']:.2f}",
        "t200k": fmt(ms.get("200000")),
        "t300k": fmt(ms.get("300000")),
        "t400k": fmt(ms.get("400000")),
        "t500k": fmt(ms.get("500000")),
        "t600k": fmt(ms.get("600000")),
        "t700k": fmt(ms.get("700000")),
        "t800k": fmt(ms.get("800000")),
        "t850k": fmt(ms.get("850000")),
        "blocks_GiB": f"{stats['blocks_gib']:.2f}",
        "avg_mbps": f"{stats['avg_mbps']:.1f}",
        "peak_25k_mbps": f"{stats['peak_25k_mbps']:.1f}",
        "ramp_full8_s": fmt(s.get("ramp_full8_s")),
        "ramp_block1_s": fmt(s.get("ramp_block1_s")),
        "ramp_block_all_s": fmt(s.get("ramp_block_all_s")),
        "stalls": str(s.get("stalls", 0)),
        "stall_disc": str(s.get("stall_disc", 0)),
        "pauses": str(s.get("pauses", 0)),
        "hedges": str(s.get("hedges", 0)),
        "flushes": str(s.get("flushes", 0)),
        "flush_s": f"{s.get('flush_s', 0.0):.2f}",
        "flags": stats.get("flags", ""),
    }


def import_stats_into_experiment(stats: dict, exp_dir: Path) -> None:
    run_dir = exp_dir / "runs" / stats["run_id"]
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "ibd_stats.json").write_text(json.dumps(stats, indent=2) + "\n")

    tsv_path = exp_dir / "results.tsv"
    existing_rows: list[dict[str, str]] = []
    if tsv_path.exists():
        with tsv_path.open(newline="") as f:
            existing_rows = [r for r in csv.DictReader(f, delimiter="\t") if r.get("run_id") != stats["run_id"]]
    existing_rows.append(stats_to_tsv_row(stats))

    tmp = tsv_path.with_suffix(".tsv.tmp")
    with tmp.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=RESULTS_COLUMNS, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(existing_rows)
    tmp.replace(tsv_path)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--log", type=Path, help="Path to debug.log (or debug.log.gz) to parse")
    ap.add_argument("--results", type=Path, help="Optional path to runner results.txt (key=value)")
    ap.add_argument("--from-json", type=Path, help="Import an already-extracted ibd_stats.json")
    ap.add_argument("--label", default="ibd", help="Short series label (e.g. master, pr201, ibd-net-opt)")
    ap.add_argument("--branch", default="ibd-net-opt", help="Git branch name")
    ap.add_argument("--commit", default="", help="Git commit SHA (overrides results.txt if set)")
    ap.add_argument("--profile", default="runner-1g", help="Profile name in experiments/ibd/profiles.tsv")
    ap.add_argument("--host", default="runner-root", help="Host where IBD ran")
    ap.add_argument("--link-mbps", type=int, default=1000, help="NIC link speed in Mbps")
    ap.add_argument("--stop-height", type=int, default=850000, help="Target stop height")
    ap.add_argument("--blocks-gib", type=float, default=None, help="Override blocksdir size in GiB")
    ap.add_argument("--flags", default=None, help="Override recorded CLI flags")
    ap.add_argument("--output-json", type=Path, help="Write extracted ibd_stats.json to this path")
    ap.add_argument("--import-into", type=Path, help="Experiment directory (e.g. /srv/bench/ibd) to import into")
    args = ap.parse_args()

    if args.from_json:
        stats = json.loads(args.from_json.read_text())
    else:
        if not args.log:
            ap.error("Provide either --log or --from-json")
        results_kv = parse_results_kv(args.results)
        commit = args.commit or results_kv.get("commit", "")
        stats = extract_stats(
            args.log,
            results_kv,
            label=args.label,
            branch=args.branch,
            commit=commit,
            profile=args.profile,
            host=args.host,
            link_mbps=args.link_mbps,
            stop_height=args.stop_height,
            blocks_gib=args.blocks_gib,
            flags_override=args.flags,
        )

    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(json.dumps(stats, indent=2) + "\n")
        print(f"Wrote {args.output_json} ({stats['run_id']})", file=sys.stderr)

    if args.import_into:
        import_stats_into_experiment(stats, args.import_into)
        print(f"Imported {stats['run_id']} into {args.import_into}", file=sys.stderr)

    if not args.output_json and not args.import_into:
        print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
