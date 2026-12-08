#!/usr/bin/env python3
"""Parity check: C++ simulator vs Python reference on synthetic data (SPEC 16).

Compiles ``noisetrend_sim.cpp`` (repo root, ``g++ -std=c++17 -O2``) into a
temp dir (or uses ``--sim PATH``), generates synthetic datasets with
``noise_trend_synth.py`` (>=20 seeds x >=80 sessions), writes one params file
per variant (SPEC 12.2 format), runs both CLIs::

    noisetrend_sim --bars X.csv --calendar C.csv --params P.txt --out trades.csv
    python3 backtest/noise_trend.py --bars X.csv --calendar C.csv --params P.txt --out trades.csv

and compares the trades CSVs row by row (integer/text fields exact, float
fields within 1e-6). Prints a per-variant table and exits 1 on any mismatch
(showing the first differing rows of each failing case). Also fails when a
variant produces zero trades over all seeds. Both runs use the generated
``backtest/noise_trend_calendar.csv``. Only the standard library is used.
"""

from __future__ import annotations

import argparse
import csv
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CALENDAR_DEFAULT = os.path.join(HERE, "noise_trend_calendar.csv")
SYNTH = os.path.join(HERE, "noise_trend_synth.py")
PY_REF = os.path.join(HERE, "noise_trend.py")
SIM_SRC = os.path.join(ROOT, "noisetrend_sim.cpp")

# (variant name, {params key: value}); missing keys take SPEC 11 defaults.
VARIANTS: list[tuple[str, dict]] = [
    ("v1", {}),
    ("v0", {"trail_on": True}),
    ("random-seed1", {"direction_mode": "random", "random_seed": 1}),
    ("random-seed7", {"direction_mode": "random", "random_seed": 7}),
    ("rearm-noise", {"rearm_mode": "noise"}),
    ("rearm-off", {"rearm_mode": "off"}),
    ("no-noise", {"use_noise": False}),
    ("no-er", {"use_er": False}),
    ("short-off", {"allow_short": False}),
    ("ch6-er03", {"channel_bars": 6, "er_min": 0.3}),
]

FLOAT_FIELDS = {"entry", "stop_init", "dist", "atr", "exit",
                "r_gross", "r_net", "mfe_r", "mae_r"}
TOL = 1e-6


def fmt_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def write_params(params: dict, path: str) -> None:
    with open(path, "w") as f:
        for k, v in params.items():
            f.write(f"{k} = {fmt_value(v)}\n")


def run(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"command failed ({r.returncode}): {' '.join(cmd)}\n"
                           f"--- stdout ---\n{r.stdout}\n--- stderr ---\n{r.stderr}")


def compare_trades(a_path: str, b_path: str) -> list[str]:
    """Return a list of human-readable differences (empty when identical)."""
    with open(a_path, newline="") as f:
        a_rows = list(csv.DictReader(f))
    with open(b_path, newline="") as f:
        b_rows = list(csv.DictReader(f))
    diffs: list[str] = []
    if len(a_rows) != len(b_rows):
        diffs.append(f"row count differs: cpp={len(a_rows)} py={len(b_rows)}")
        return diffs
    for i, (ra, rb) in enumerate(zip(a_rows, b_rows)):
        lineno = i + 2  # header is line 1
        if set(ra) != set(rb):
            return diffs + [f"line {lineno}: columns differ: "
                            f"cpp={sorted(ra)} py={sorted(rb)}"]
        for k in ra:
            va, vb = ra[k], rb[k]
            if k in FLOAT_FIELDS:
                try:
                    fa, fb = float(va), float(vb)
                except ValueError:
                    return diffs + [f"line {lineno} col {k}: non-float "
                                    f"cpp={va!r} py={vb!r}"]
                if abs(fa - fb) > TOL:
                    return diffs + [f"line {lineno} col {k}: cpp={va!r} "
                                    f"py={vb!r} (|diff|={abs(fa - fb):.3g} > 1e-6)"]
            elif va != vb:
                return diffs + [f"line {lineno} col {k}: cpp={va!r} py={vb!r}"]
    return diffs


def main() -> int:
    ap = argparse.ArgumentParser(description="C++ vs Python parity on synthetic data.")
    ap.add_argument("--seeds", type=int, default=20)
    ap.add_argument("--sessions", type=int, default=80)
    ap.add_argument("--start", default="2024-01-08",
                    help="First session window start (YYYY-MM-DD)")
    ap.add_argument("--sim", default=None, help="Prebuilt noisetrend_sim binary")
    ap.add_argument("--calendar", default=CALENDAR_DEFAULT)
    args = ap.parse_args()

    work = tempfile.mkdtemp(prefix="noise_trend_parity_")
    print(f"work dir: {work}")
    if args.sim:
        sim = args.sim
    else:
        sim = os.path.join(work, "noisetrend_sim")
        run(["g++", "-std=c++17", "-O2", "-o", sim, SIM_SRC])
        print(f"compiled {SIM_SRC}")

    # Datasets.
    bars_paths: list[str] = []
    for seed in range(1, args.seeds + 1):
        out = os.path.join(work, f"bars-s{seed}.csv")
        run([sys.executable, SYNTH, "--seed", str(seed), "--start", args.start,
             "--sessions", str(args.sessions), "--out", out,
             "--calendar", args.calendar])
        bars_paths.append(out)
    print(f"generated {len(bars_paths)} datasets x {args.sessions} sessions")

    # Params files.
    params_paths: dict[str, str] = {}
    for name, params in VARIANTS:
        p = os.path.join(work, f"params-{name}.txt")
        write_params(params, p)
        params_paths[name] = p

    failures = 0
    print(f"{'variant':<14}{'datasets':>10}{'trades':>10}{'mismatches':>12}")
    for name, _ in VARIANTS:
        n_trades = 0
        n_bad = 0
        first_diffs: list[str] = []
        for si, bars in enumerate(bars_paths, start=1):
            cpp_out = os.path.join(work, f"tr-{name}-s{si}-cpp.csv")
            py_out = os.path.join(work, f"tr-{name}-s{si}-py.csv")
            run([sim, "--bars", bars, "--calendar", args.calendar,
                 "--params", params_paths[name], "--out", cpp_out])
            run([sys.executable, PY_REF, "--bars", bars, "--calendar", args.calendar,
                 "--params", params_paths[name], "--out", py_out])
            with open(cpp_out, newline="") as f:
                n_trades += sum(1 for _ in f) - 1
            diffs = compare_trades(cpp_out, py_out)
            if diffs:
                n_bad += 1
                if not first_diffs:
                    first_diffs = [f"[{name} seed={si}] {d}" for d in diffs[:5]]
        print(f"{name:<14}{args.seeds:>10}{n_trades:>10}{n_bad:>12}")
        if n_trades == 0:
            print(f"  FAIL {name}: zero trades over all seeds "
                  f"(signals are not exercised)")
            failures += 1
        for d in first_diffs:
            print(f"  DIFF {d}")
        if n_bad:
            failures += 1
    if failures:
        print(f"PARITY FAILED ({failures} failing variants)")
        return 1
    print("PARITY OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
