#!/usr/bin/env python3
"""Analyse NoiseTrend Sierra Chart research runs (SPEC section 18).

Reads run directories ``backtest/runs/noise_trend/*/`` (each with a trades
CSV per SPEC 12.4 and a research summary per SPEC 12.5) and writes
``report.md``, ``report.html`` (self-contained, inline SVG equity curves for
the baseline runs) and ``metrics.json`` into ``--out``.

Standard library only.
"""

import argparse
import csv
import datetime
import html
import json
import math
import os
import random
import sys

BOOTSTRAP_RESAMPLES = 10000
BOOTSTRAP_SEED = 172

PERIODS = (
    ("2020-2023", 2020, 2023),
    ("2024-2025", 2024, 2025),
    ("2026", 2026, 2026),
)

GRID_CHANNELS = (6, 8, 10, 12)
GRID_ERS = (0.30, 0.35, 0.40, 0.45, 0.50)
GRID_TRAILS = ("Off", "2.5", "3.5", "4.5")

# Published numbers of SPEC section 3, hard-coded for the comparison table.
# Every entry carries its source label (S1 and/or S2).
PUBLISHED = {
    "s2_frozen_2020_2023": {"source": "S2", "config": "Frozen (v0)",
                            "period": "2020-2023", "trades": 642,
                            "net_r": 108.80, "profit_factor": 1.345,
                            "max_dd_r": 16.30},
    "s2_frozen_2024_2025": {"source": "S2", "config": "Frozen (v0)",
                            "period": "2024-2025", "trades": 298,
                            "net_r": 45.48, "profit_factor": 1.298,
                            "max_dd_r": 14.71},
    "s2_frozen_2020_2025": {"source": "S2", "config": "Frozen (v0)",
                            "period": "2020-2025", "trades": 940,
                            "net_r": 154.28, "profit_factor": 1.329,
                            "max_dd_r": 16.30},
    "s2_frozen_oos_2026": {"source": "S2", "config": "Frozen (v0)",
                           "period": "2026-01-01 to 2026-11-25", "trades": 131,
                           "net_r": 32.96, "profit_factor": 1.567,
                           "max_dd_r": 11.03},
    "s2_profile": {"source": "S2", "config": "Frozen (v0), 2020-2025",
                   "win_rate": 0.390, "avg_win": 1.70, "avg_loss": 0.82,
                   "note": "2025 made only +5.73R; all six development years positive"},
    "s2_no_trail": {"source": "S2", "config": "Trailing stop removed, 2020-2025",
                    "net_r": 222.44, "profit_factor": 1.412, "max_dd_r": 16.26},
    "s2_no_noise": {"source": "S2", "config": "Noise filter removed, 2020-2025",
                    "net_r": 196.53, "profit_factor": 1.215, "max_dd_r": 35.72},
    "s2_no_er": {"source": "S2", "config": "ER filter removed, 2020-2025",
                 "net_r": 210.46, "profit_factor": 1.274, "max_dd_r": 16.57},
    "s2_no_ema": {"source": "S2", "config": "EMA filter removed, 2020-2025",
                  "net_r": 153.27, "profit_factor": 1.327, "max_dd_r": 16.30},
    "s2_no_noise_er": {"source": "S2", "config": "Noise and ER removed, 2020-2025",
                       "net_r": 118.72, "profit_factor": 1.055, "max_dd_r": 65.04},
    "s2_random_median": {"source": "S2", "config": "200 random-direction controls, 2020-2025",
                         "median_net_r": 37.92, "max_net_r": 154.28,
                         "note": "one of 200 reached +154.28R"},
    "s2_bootstrap": {"source": "S2", "config": "10,000 weekly resamples",
                     "expectancy_lo": 0.075, "expectancy_hi": 0.251,
                     "note": "expectancy interval per trade, in R"},
    "s1_full": {"source": "S1", "config": "Independent rebuild, 2020 to Nov 2026",
                "trades": 1020, "net_r": 197.0, "profit_factor": 1.4,
                "max_dd_r": 21.0, "note": "every year positive"},
    "s1_2020_2025": {"source": "S1", "config": "Independent rebuild, 2020-2025",
                     "net_r": 156.0},
    "s1_2026": {"source": "S1", "config": "Independent rebuild, 2026",
                "net_r": 41.0},
    "s1_no_trail": {"source": "S1", "config": "No trailing stop, 2020 to Nov 2026",
                    "net_r": 270.0, "max_dd_r": 16.0},
    "s1_random": {"source": "S1", "config": "100 random-direction runs",
                  "median_net_r": 60.0, "max_net_r": 131.0,
                  "note": "none reached +197R"},
    "s1_grid": {"source": "S1", "config": "80-combination grid",
                "note": "all positive, worst +120R"},
    "s1_stress": {"source": "S1", "config": "Trade-level profile",
                  "note": "about 40% winners; best 5% of trades carry the profit; "
                          "12 consecutive losses; 304 days between equity highs"},
}


def parse_iso_date(text):
    return datetime.date(int(text[0:4]), int(text[5:7]), int(text[8:10]))


def load_trades(path):
    """Read a SPEC 12.4 trades CSV into a list of dicts (file order kept)."""
    trades = []
    with open(path, newline="") as fh:
        for row in csv.DictReader(fh):
            trades.append({
                "id": int(row["id"]),
                "dir": int(row["dir"]),
                "signal_date": parse_iso_date(row["signal_date"]),
                "signal_time": row["signal_time"],
                "exit_date": parse_iso_date(row["exit_date"]),
                "exit_time": row["exit_time"],
                "r_gross": float(row["r_gross"]),
                "r_net": float(row["r_net"]),
                "reason": row["reason"],
            })
    return trades


def load_summary(path):
    """Read a SPEC 12.5 summary file into a dict of strings."""
    out = {}
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if line and "=" in line and not line.startswith("#"):
                key, val = line.split("=", 1)
                out[key.strip()] = val.strip()
    return out


def compute_metrics(trades):
    """Per-run metrics over a trade list (file order = close order)."""
    n = len(trades)
    if n == 0:
        return {"n": 0, "net_r": 0.0, "gross_win": 0.0, "gross_loss": 0.0,
                "profit_factor": 0.0, "pf_inf": False, "max_dd_r": 0.0,
                "win_rate": 0.0, "avg_win": 0.0, "avg_loss": 0.0,
                "losing_streak": 0, "equity_high_gap_days": 0,
                "net_r_no_top5": 0.0, "expectancy": 0.0}
    nets = [t["r_net"] for t in trades]
    gross_win = sum(v for v in nets if v > 0.0)
    gross_loss = sum(v for v in nets if v < 0.0)  # <= 0
    pf_inf = gross_loss == 0.0 and gross_win > 0.0
    profit_factor = float("inf") if pf_inf else (
        gross_win / abs(gross_loss) if gross_loss != 0.0 else 0.0)
    net_r = sum(nets)
    # Max drawdown on trade-close equity, starting at 0 (SPEC 12.5).
    cum, peak, max_dd = 0.0, 0.0, 0.0
    for v in nets:
        cum += v
        peak = max(peak, cum)
        max_dd = max(max_dd, peak - cum)
    wins = [v for v in nets if v > 0.0]
    losses = [v for v in nets if v < 0.0]
    streak, best_streak = 0, 0
    for v in nets:
        if v <= 0.0:  # non-winners extend a losing streak (matches win_rate)
            streak += 1
            best_streak = max(best_streak, streak)
        else:
            streak = 0
    # Longest gap between equity highs, in calendar days. The initial
    # equity of 0 at the first signal date counts as a high; if no new
    # high is ever made, the gap runs to the final exit.
    cum = 0.0
    prev_max = 0.0
    high_dates = [trades[0]["signal_date"]]
    for t in trades:
        cum += t["r_net"]
        if cum > prev_max:
            prev_max = cum
            high_dates.append(t["exit_date"])
    if len(high_dates) >= 2:
        gap = max((b - a).days for a, b in zip(high_dates, high_dates[1:]))
    else:
        gap = (trades[-1]["exit_date"] - high_dates[0]).days
    # Net R without the best 5% of trades (ceil, at least one when n > 0).
    k = int(math.ceil(0.05 * n))
    no_top5 = net_r - sum(sorted(nets, reverse=True)[:k])
    return {"n": n, "net_r": net_r, "gross_win": gross_win,
            "gross_loss": gross_loss, "profit_factor": profit_factor,
            "pf_inf": pf_inf, "max_dd_r": max_dd,
            "win_rate": len(wins) / n,
            "avg_win": sum(wins) / len(wins) if wins else 0.0,
            "avg_loss": sum(losses) / len(losses) if losses else 0.0,
            "losing_streak": best_streak, "equity_high_gap_days": gap,
            "net_r_no_top5": no_top5, "expectancy": net_r / n}

def period_metrics(trades):
    """Metrics per SPEC period (2020-2023, 2024-2025, 2026), only periods with data."""
    out = {}
    for name, y0, y1 in PERIODS:
        sub = [t for t in trades if y0 <= t["signal_date"].year <= y1]
        if sub:
            out[name] = compute_metrics(sub)
    return out


def year_metrics(trades):
    out = {}
    for t in trades:
        out.setdefault(t["signal_date"].year, []).append(t)
    return {y: compute_metrics(ts) for y, ts in sorted(out.items())}


def weekly_blocks(trades):
    """Group r_net values into Monday-start ISO week blocks (signal date)."""
    blocks = {}
    for t in trades:
        iso = t["signal_date"].isocalendar()[:2]
        blocks.setdefault(iso, []).append(t["r_net"])
    return list(blocks.values())


def weekly_bootstrap(trades, resamples=BOOTSTRAP_RESAMPLES, seed=BOOTSTRAP_SEED):
    """Block bootstrap of per-trade expectancy over weekly blocks.

    Each resample draws len(blocks) weeks with replacement and takes the
    mean r_net per trade. Returns (2.5, 97.5) percentiles; fixed seed.
    """
    blocks = weekly_blocks(trades)
    if not blocks:
        return (0.0, 0.0)
    rng = random.Random(seed)
    n = len(blocks)
    means = []
    for _ in range(resamples):
        pool = []
        for _ in range(n):
            pool.extend(blocks[rng.randrange(n)])
        means.append(sum(pool) / len(pool))
    means.sort()
    lo = means[int(0.025 * resamples)]
    hi = means[int(0.975 * resamples)]
    return (lo, hi)


def find_runs(runs_root):
    """Map run tag -> {'trades': csv path, 'summary': summary path}."""
    runs = {}
    if not os.path.isdir(runs_root):
        return runs
    for tag in sorted(os.listdir(runs_root)):
        d = os.path.join(runs_root, tag)
        if not os.path.isdir(d):
            continue
        csvs = sorted(f for f in os.listdir(d)
                      if f.endswith(".csv") and os.path.isfile(os.path.join(d, f)))
        sums = sorted(f for f in os.listdir(d)
                      if (f.endswith(".summary.txt") or f == "summary.txt")
                      and os.path.isfile(os.path.join(d, f)))
        if csvs and sums:
            runs[tag] = {"trades": os.path.join(d, csvs[0]),
                         "summary": os.path.join(d, sums[0])}
    return runs


def classify_suite(tag):
    t = tag.lower()
    if t.startswith("rand_"):
        return "random"
    if t.startswith("grid_"):
        return "grid"
    if t.startswith("cost_"):
        return "costs"
    if t.startswith("abl_") or t.startswith("ablation"):
        return "ablations"
    if t.startswith("base"):
        return "baseline"
    return "other"


def random_suite_stats(runs_data):
    """Median, max and baseline rank per base (v1/v0) over random runs."""
    out = {}
    for base in ("v1", "v0"):
        nets = sorted(v["metrics"]["net_r"] for tag, v in runs_data.items()
                      if classify_suite(tag) == "random" and "_%s_" % base in tag)
        if not nets:
            continue
        base_tag = "baseline_%s" % base
        base_net = runs_data.get(base_tag, {}).get("metrics", {}).get("net_r")
        rank = None
        if base_net is not None:
            rank = sum(1 for v in nets if v <= base_net) / len(nets)
        mid = len(nets) // 2
        median = (nets[mid] if len(nets) % 2 else (nets[mid - 1] + nets[mid]) / 2.0)
        out[base] = {"n": len(nets), "median_net_r": median,
                     "max_net_r": max(nets), "baseline_tag": base_tag,
                     "baseline_net_r": base_net, "baseline_rank": rank}
    return out


def grid_positions(runs_data):
    """Parse grid tags -> {(channel, er, trail): tag}."""
    import re as _re
    pat = _re.compile(r"grid_ch(\d+)_er([0-9.]+)_tr(Off|[0-9.]+)")
    out = {}
    for tag in runs_data:
        m = pat.fullmatch(tag)
        if m:
            out[(int(m.group(1)), float(m.group(2)), m.group(3))] = tag
    return out


def cost_rows(runs_data):
    """Parse cost tags -> sorted rows of (tag, base, slippage, commission, metrics)."""
    import re as _re
    pat = _re.compile(r"cost_(v[01])_sl([0-9.]+)_co([0-9.]+)")
    rows = []
    for tag, v in runs_data.items():
        m = pat.fullmatch(tag)
        if m:
            rows.append((tag, m.group(1), float(m.group(2)), float(m.group(3)),
                         v["metrics"]))
    rows.sort(key=lambda r: (r[1], r[2], r[3]))
    return rows

def fmt_r(value):
    return "%+.2f" % value


def fmt_pf(metrics):
    if metrics["pf_inf"]:
        return "inf"
    return "%.3f" % metrics["profit_factor"]


def metrics_row(tag, m):
    return [tag, str(m["n"]), fmt_r(m["net_r"]), fmt_pf(m),
            "%.2f" % m["max_dd_r"], "%.1f%%" % (100.0 * m["win_rate"]),
            "%.2f" % m["avg_win"], "%.2f" % m["avg_loss"],
            str(m["losing_streak"]), str(m["equity_high_gap_days"]),
            fmt_r(m["net_r_no_top5"])]


METRICS_HEADER = ["run", "trades", "net R", "PF", "max DD R", "win rate",
                  "avg win", "avg loss", "lose streak", "hi gap days",
                  "net R w/o top 5%"]


def md_table(header, rows):
    lines = ["| " + " | ".join(header) + " |",
             "| " + " | ".join("---" for _ in header) + " |"]
    lines.extend("| " + " | ".join(r) + " |" for r in rows)
    return "\n".join(lines)


BOOTSTRAP_EXTRA_CAP = 8


def build_report(runs_root, bootstrap_tags=None):
    """Collect every section of the report; missing suites become notes.

    The 10,000-resample bootstrap runs only for the baseline runs plus at
    most BOOTSTRAP_EXTRA_CAP explicitly selected tags; every other run
    gets "bootstrap": None. Bootstrapping all runs would take far too
    long on the 400-run random suite.
    """
    found = find_runs(runs_root)
    runs_data = {}
    trades_map = {}
    notes = []
    for tag, paths in sorted(found.items()):
        try:
            trades = load_trades(paths["trades"])
        except (OSError, ValueError, KeyError) as exc:
            notes.append("Run %s: could not read trades (%s) -- skipped." % (tag, exc))
            continue
        runs_data[tag] = {"metrics": compute_metrics(trades),
                          "periods": period_metrics(trades),
                          "years": year_metrics(trades),
                          "bootstrap": None}
        trades_map[tag] = trades
    data = {"runs": runs_data, "notes": notes}
    baseline_tags = sorted(t for t in runs_data if classify_suite(t) == "baseline")
    data["baseline_tags"] = baseline_tags
    if not baseline_tags:
        notes.append("Baseline suite: no runs found -- per-period/per-year tables skipped.")
    wanted = list(baseline_tags)
    extra = sorted((set(bootstrap_tags or ()) & set(runs_data)) - set(wanted))
    if len(extra) > BOOTSTRAP_EXTRA_CAP:
        notes.append("Bootstrap: only the first %d of %d selected runs "
                     "bootstrapped." % (BOOTSTRAP_EXTRA_CAP, len(extra)))
        extra = extra[:BOOTSTRAP_EXTRA_CAP]
    for tag in wanted + extra:
        runs_data[tag]["bootstrap"] = weekly_bootstrap(trades_map[tag])
    data["random_stats"] = random_suite_stats(runs_data)
    if not data["random_stats"]:
        notes.append("Random-direction suite: no runs found -- skipped.")
    grid = grid_positions(runs_data)
    if not grid:
        notes.append("Grid suite: no runs found -- skipped.")
    data["grid"] = {",".join(str(v) for v in k): v for k, v in sorted(grid.items())}
    costs = cost_rows(runs_data)
    if not costs:
        notes.append("Costs suite: no runs found -- skipped.")
    data["costs"] = costs
    abls = sorted(t for t in runs_data if classify_suite(t) == "ablations")
    if not abls:
        notes.append("Ablations suite: no runs found -- skipped.")
    data["ablation_tags"] = abls
    return data


def metrics_for_json(m):
    out = dict(m)
    if m["pf_inf"] or math.isinf(m["profit_factor"]):
        out["profit_factor"] = "inf"
    return out


def to_jsonable(data):
    runs = {}
    for tag, v in data["runs"].items():
        boot = v["bootstrap"]
        runs[tag] = {"metrics": metrics_for_json(v["metrics"]),
                     "periods": {k: metrics_for_json(p) for k, p in v["periods"].items()},
                     "years": {str(k): metrics_for_json(p) for k, p in v["years"].items()},
                     "bootstrap": list(boot) if boot is not None else None}
    return {"runs": runs, "notes": data["notes"],
            "baseline_tags": data["baseline_tags"],
            "random_stats": data["random_stats"], "grid": data["grid"],
            "costs": [[r[0], r[1], r[2], r[3], metrics_for_json(r[4])] for r in data["costs"]],
            "ablation_tags": data["ablation_tags"],
            "published": PUBLISHED}


def render_markdown(data):
    L = ["# NoiseTrend research report", ""]
    for note in data["notes"]:
        L.append("> Note: %s" % note)
    if data["notes"]:
        L.append("")
    L.append("## Per-run metrics")
    L.append("")
    if data["runs"]:
        L.append(md_table(METRICS_HEADER,
                          [metrics_row(t, v["metrics"]) for t, v in sorted(data["runs"].items())]))
    else:
        L.append("No runs found.")
    L.append("")
    for tag in data["baseline_tags"]:
        v = data["runs"][tag]
        L.append("## Baseline %s: periods and years" % tag)
        L.append("")
        if v["periods"]:
            L.append(md_table(METRICS_HEADER,
                              [metrics_row(p, m) for p, m in v["periods"].items()]))
            L.append("")
        if v["years"]:
            L.append(md_table(METRICS_HEADER,
                              [metrics_row(str(y), m) for y, m in v["years"].items()]))
            L.append("")
        lo, hi = v["bootstrap"]
        L.append("Weekly block bootstrap of expectancy (%d resamples, seed %d): "
                 "mean R per trade in [%.3f, %.3f] (2.5/97.5 percentiles)."
                 % (BOOTSTRAP_RESAMPLES, BOOTSTRAP_SEED, lo, hi))
        L.append("")
    if data["random_stats"]:
        L.append("## Random-direction distribution")
        L.append("")
        rows = []
        for base, s in sorted(data["random_stats"].items()):
            rank = ("%.3f" % s["baseline_rank"]) if s["baseline_rank"] is not None else "n/a"
            rows.append([base, str(s["n"]), fmt_r(s["median_net_r"]),
                         fmt_r(s["max_net_r"]), s["baseline_tag"],
                         fmt_r(s["baseline_net_r"]) if s["baseline_net_r"] is not None else "n/a",
                         rank])
        L.append(md_table(["base", "n", "median net R", "max net R",
                           "normal run", "normal net R", "rank"], rows))
        L.append("")
        L.append("Rank = share of random runs with net R at or below the matching "
                 "normal-direction run.")
        L.append("")
    if data["grid"]:
        runs = data["runs"]
        L.append("## Grid summary")
        L.append("")
        nets = [(t, runs[data["grid"][k]]["metrics"]["net_r"]) for k, t in data["grid"].items()]
        prof = sum(1 for _, v in nets if v > 0)
        worst = min(nets, key=lambda p: p[1])
        best = max(nets, key=lambda p: p[1])
        L.append("Profitable: %d of %d. Worst: %s (%s). Best: %s (%s)."
                 % (prof, len(nets), worst[0], fmt_r(worst[1]), best[0], fmt_r(best[1])))
        L.append("")
        for trail in GRID_TRAILS:
            L.append("### Trail %s (net R by channel x ER)" % trail)
            L.append("")
            header = ["ch \\ ER"] + ["%.2f" % e for e in GRID_ERS]
            rows = []
            for ch in GRID_CHANNELS:
                row = [str(ch)]
                for er in GRID_ERS:
                    tag = data["grid"].get("%d,%g,%s" % (ch, er, trail))
                    row.append(fmt_r(runs[tag]["metrics"]["net_r"]) if tag else "n/a")
                rows.append(row)
            L.append(md_table(header, rows))
            L.append("")
    if data["costs"]:
        L.append("## Costs")
        L.append("")
        rows = [[r[0], r[1], "%g" % r[2], "%g" % r[3]] + metrics_row("", r[4])[1:]
                for r in data["costs"]]
        L.append(md_table(["run", "base", "slip ticks", "comm $/side"] + METRICS_HEADER[1:], rows))
        L.append("")
    if data["ablation_tags"]:
        L.append("## Ablations")
        L.append("")
        L.append(md_table(METRICS_HEADER,
                          [metrics_row(t, data["runs"][t]["metrics"])
                           for t in data["ablation_tags"]]))
        L.append("")
    L.append("## Comparison with published numbers (SPEC section 3)")
    L.append("")
    rows = []
    for key, p in PUBLISHED.items():
        rows.append([key, p.get("source", ""), p.get("config", ""),
                     p.get("period", p.get("note", "")),
                     str(p.get("trades", "n/a")),
                     fmt_r(p["net_r"]) if "net_r" in p else "n/a",
                     ("%.3f" % p["profit_factor"]) if "profit_factor" in p else "n/a",
                     ("%.2f" % p["max_dd_r"]) if "max_dd_r" in p else "n/a"])
    L.append(md_table(["key", "src", "config", "period/note", "trades",
                       "net R", "PF", "max DD R"], rows))
    L.append("")
    for tag in data["baseline_tags"]:
        m = data["runs"][tag]["metrics"]
        L.append("Ours, %s (data actually available): %d trades, net %s, PF %s, "
                 "max DD %.2fR, win rate %.1f%%."
                 % (tag, m["n"], fmt_r(m["net_r"]), fmt_pf(m),
                    m["max_dd_r"], 100.0 * m["win_rate"]))
    L.append("")
    return "\n".join(L)


CSS = ("body{font-family:sans-serif;max-width:70em;margin:2em auto;padding:0 1em;}"
       "table{border-collapse:collapse;margin:1em 0;}th,td{border:1px solid #999;"
       "padding:.25em .6em;text-align:right;}th:first-child,td:first-child{text-align:left;}"
       "th{background:#eee;}svg{border:1px solid #ccc;background:#fafafa;}"
       "blockquote{color:#555;border-left:3px solid #ccc;padding-left:1em;}")


def equity_svg(trades, width=560, height=160):
    cum, pts = 0.0, [0.0]
    for t in trades:
        cum += t["r_net"]
        pts.append(cum)
    lo, hi = min(pts), max(pts)
    span = (hi - lo) or 1.0
    n = len(pts) - 1 or 1
    coords = []
    for i, v in enumerate(pts):
        x = 10.0 + (width - 20.0) * i / n
        y = 10.0 + (height - 20.0) * (1.0 - (v - lo) / span)
        coords.append("%.1f,%.1f" % (x, y))
    zero_y = 10.0 + (height - 20.0) * (1.0 - (0.0 - lo) / span)
    return ("<svg width=\"%d\" height=\"%d\">"
            "<line x1=\"10\" y1=\"%.1f\" x2=\"%d\" y2=\"%.1f\" stroke=\"#bbb\"/>"
            "<polyline fill=\"none\" stroke=\"#06c\" stroke-width=\"1.5\" points=\"%s\"/>"
            "</svg>" % (width, height, zero_y, width - 10, zero_y, " ".join(coords)))


def html_table(header, rows):
    cells = lambda row, tag: "".join("<%s>%s</%s>" % (tag, html.escape(c), tag) for c in row)
    return ("<table><tr>%s</tr>%s</table>"
            % (cells(header, "th"),
               "".join("<tr>%s</tr>" % cells(r, "td") for r in rows)))


def render_html(data, runs_root):
    L = ["<html><head><meta charset=\"utf-8\"><title>NoiseTrend research report</title>",
         "<style>%s</style></head><body>" % CSS,
         "<h1>NoiseTrend research report</h1>"]
    for note in data["notes"]:
        L.append("<blockquote>Note: %s</blockquote>" % html.escape(note))
    L.append("<h2>Per-run metrics</h2>")
    if data["runs"]:
        L.append(html_table(METRICS_HEADER,
                            [metrics_row(t, v["metrics"]) for t, v in sorted(data["runs"].items())]))
    else:
        L.append("<p>No runs found.</p>")
    for tag in data["baseline_tags"]:
        v = data["runs"][tag]
        L.append("<h2>Baseline %s: periods and years</h2>" % html.escape(tag))
        if v["periods"]:
            L.append(html_table(METRICS_HEADER,
                                [metrics_row(p, m) for p, m in v["periods"].items()]))
        if v["years"]:
            L.append(html_table(METRICS_HEADER,
                                [metrics_row(str(y), m) for y, m in v["years"].items()]))
        lo, hi = v["bootstrap"]
        L.append("<p>Weekly block bootstrap of expectancy (%d resamples, seed %d): "
                 "mean R per trade in [%.3f, %.3f] (2.5/97.5 percentiles).</p>"
                 % (BOOTSTRAP_RESAMPLES, BOOTSTRAP_SEED, lo, hi))
        try:
            trades = load_trades(find_runs(runs_root)[tag]["trades"])
            L.append("<h3>Equity curve (trade-close, R): %s</h3>" % html.escape(tag))
            L.append(equity_svg(trades))
        except (OSError, ValueError, KeyError):
            L.append("<p>Equity curve unavailable for %s.</p>" % html.escape(tag))
    if data["random_stats"]:
        rows = []
        for base, s in sorted(data["random_stats"].items()):
            rank = ("%.3f" % s["baseline_rank"]) if s["baseline_rank"] is not None else "n/a"
            rows.append([base, str(s["n"]), fmt_r(s["median_net_r"]),
                         fmt_r(s["max_net_r"]), s["baseline_tag"],
                         fmt_r(s["baseline_net_r"]) if s["baseline_net_r"] is not None else "n/a",
                         rank])
        L.append("<h2>Random-direction distribution</h2>")
        L.append(html_table(["base", "n", "median net R", "max net R",
                             "normal run", "normal net R", "rank"], rows))
        L.append("<p>Rank = share of random runs with net R at or below the matching "
                 "normal-direction run.</p>")
    if data["grid"]:
        runs = data["runs"]
        L.append("<h2>Grid summary</h2>")
        nets = [(t, runs[data["grid"][k]]["metrics"]["net_r"]) for k, t in data["grid"].items()]
        prof = sum(1 for _, v in nets if v > 0)
        worst = min(nets, key=lambda p: p[1])
        best = max(nets, key=lambda p: p[1])
        L.append("<p>Profitable: %d of %d. Worst: %s (%s). Best: %s (%s).</p>"
                 % (prof, len(nets), html.escape(worst[0]), fmt_r(worst[1]),
                    html.escape(best[0]), fmt_r(best[1])))
        for trail in GRID_TRAILS:
            header = ["ch \\ ER"] + ["%.2f" % e for e in GRID_ERS]
            rows = []
            for ch in GRID_CHANNELS:
                row = [str(ch)]
                for er in GRID_ERS:
                    tag = data["grid"].get("%d,%g,%s" % (ch, er, trail))
                    row.append(fmt_r(runs[tag]["metrics"]["net_r"]) if tag else "n/a")
                rows.append(row)
            L.append("<h3>Trail %s</h3>" % html.escape(trail))
            L.append(html_table(header, rows))
    if data["costs"]:
        rows = [[r[0], r[1], "%g" % r[2], "%g" % r[3]] + metrics_row("", r[4])[1:]
                for r in data["costs"]]
        L.append("<h2>Costs</h2>")
        L.append(html_table(["run", "base", "slip ticks", "comm $/side"] + METRICS_HEADER[1:], rows))
    if data["ablation_tags"]:
        L.append("<h2>Ablations</h2>")
        L.append(html_table(METRICS_HEADER,
                            [metrics_row(t, data["runs"][t]["metrics"])
                             for t in data["ablation_tags"]]))
    L.append("<h2>Comparison with published numbers (SPEC section 3)</h2>")
    rows = []
    for key, p in PUBLISHED.items():
        rows.append([key, p.get("source", ""), p.get("config", ""),
                     p.get("period", p.get("note", "")),
                     str(p.get("trades", "n/a")),
                     fmt_r(p["net_r"]) if "net_r" in p else "n/a",
                     ("%.3f" % p["profit_factor"]) if "profit_factor" in p else "n/a",
                     ("%.2f" % p["max_dd_r"]) if "max_dd_r" in p else "n/a"])
    L.append(html_table(["key", "src", "config", "period/note", "trades",
                         "net R", "PF", "max DD R"], rows))
    for tag in data["baseline_tags"]:
        m = data["runs"][tag]["metrics"]
        L.append("<p>Ours, %s (data actually available): %d trades, net %s, PF %s, "
                 "max DD %.2fR, win rate %.1f%%.</p>"
                 % (html.escape(tag), m["n"], fmt_r(m["net_r"]), fmt_pf(m),
                    m["max_dd_r"], 100.0 * m["win_rate"]))
    L.append("</body></html>")
    return "\n".join(L)


def default_runs_root():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, "runs", "noise_trend")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Analyse NoiseTrend research runs (SPEC 18).")
    ap.add_argument("--runs", default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    runs_root = args.runs or default_runs_root()
    out_dir = args.out or os.path.join(os.path.dirname(runs_root), "noise_trend_report")
    data = build_report(runs_root)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "metrics.json"), "w") as fh:
        json.dump(to_jsonable(data), fh, indent=2)
        fh.write("\n")
    with open(os.path.join(out_dir, "report.md"), "w") as fh:
        fh.write(render_markdown(data))
    with open(os.path.join(out_dir, "report.html"), "w") as fh:
        fh.write(render_html(data, runs_root))
    sys.stdout.write("wrote report.md, report.html, metrics.json to %s (%d runs)\n"
                     % (out_dir, len(data["runs"])))


if __name__ == "__main__":
    main()
