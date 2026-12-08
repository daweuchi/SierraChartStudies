#!/usr/bin/env python3
"""Deterministic synthetic M1 data generator for NoiseTrend (SPEC section 17).

Globex sessions from Sunday 18:00 to Friday 17:00 New York wall time, with
the daily 17:00-18:00 break. Quiet overnight trading; RTH days mix range days
and strong up/down trend days with gap opens so both directions produce
entries. Occasional missing overnight minutes, rare missing RTH minutes
(including sometimes the minute right after an M5 close, to exercise skipped
entries). Calendar holidays have no RTH session (overnight bars only,
00:00-09:30, then the day halts); early-close days stop at 13:15.

Usage:
    python3 backtest/noise_trend_synth.py --seed N --start YYYY-MM-DD \
        --sessions K --out X.csv [--calendar C.csv]

Public API:
    generate(seed, start, sessions, calendar_dates) -> list of
    (stamp, open, high, low, close, volume) tuples, stamp "YYYY-MM-DD HH:MM".

``calendar_dates`` is a dict mapping "YYYY-MM-DD" -> calendar type
(``holiday``/``early_close``/``closed``) or an iterable of date strings
(treated as full holidays). Only the standard library is used.
"""

from __future__ import annotations

import argparse
import csv
import random
from datetime import date, datetime, timedelta

TICK = 0.25
BASE_PRICE = 20000.0
RTH_OPEN = 9 * 60 + 30       # 570
RTH_CLOSE = 16 * 60          # 960
BREAK_START = 17 * 60        # 1020
BREAK_END = 18 * 60          # 1080
EARLY_STOP = 13 * 60 + 15    # 795


def _q(x: float) -> float:
    return round(x / TICK) * TICK


def _parse_calendar_arg(cal) -> dict[str, str]:
    if not cal:
        return {}
    if isinstance(cal, dict):
        return dict(cal)
    return {d: "holiday" for d in cal}


def load_calendar_csv(path: str) -> dict[str, str]:
    """Load a SPEC 12.3 calendar CSV into {date string: type}."""
    out: dict[str, str] = {}
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            out[row["date"]] = row["type"]
    return out


def generate(seed: int, start: str, sessions: int,
             calendar_dates=None) -> list[tuple]:
    """Generate synthetic M1 bars.

    ``start`` is "YYYY-MM-DD"; ``sessions`` counts weekday (Mon-Fri) dates,
    advancing past weekends. Returns ``(stamp, open, high, low, close,
    volume)`` tuples in ascending time order.
    """
    rng = random.Random(seed)
    cal = _parse_calendar_arg(calendar_dates)
    day = datetime.strptime(start, "%Y-%m-%d").date()
    dates: list[date] = []
    while len(dates) < sessions:
        if day.weekday() < 5:
            dates.append(day)
        day += timedelta(days=1)

    bars: list[tuple] = []
    price = _q(BASE_PRICE + rng.uniform(-200.0, 200.0))

    def emit(d: date, minute: int, o: float, c: float, spread: float, vol_lo: int,
             vol_hi: int) -> None:
        nonlocal price
        o = _q(o)
        c = _q(c)
        wick_up = _q(abs(rng.gauss(0.0, spread)))
        wick_dn = _q(abs(rng.gauss(0.0, spread)))
        h = max(o, c) + wick_up
        l = min(o, c) - wick_dn
        stamp = f"{d.isoformat()} {minute // 60:02d}:{minute % 60:02d}"
        bars.append((stamp, o, h, l, c, rng.randint(vol_lo, vol_hi)))
        price = c

    prev_friday_close: float | None = None
    for idx, d in enumerate(dates):
        ctype = cal.get(d.isoformat())
        is_holiday = ctype in ("holiday", "closed")
        is_early = ctype == "early_close"
        # Sunday evening session opens a Monday (or a week starting mid-range).
        if d.weekday() == 0:
            sunday = d - timedelta(days=1)
            if idx == 0 or dates[idx - 1].weekday() == 4:
                if idx == 0:
                    price = _q(price + rng.uniform(-15.0, 15.0))
                elif prev_friday_close is not None:
                    price = _q(prev_friday_close + rng.uniform(-40.0, 40.0))
                for minute in range(BREAK_END, 24 * 60):
                    if rng.random() < 0.01:
                        continue
                    emit(sunday, minute, price,
                         price + rng.gauss(0.0, 0.75), 0.5, 20, 80)
        if idx == 0 and d.weekday() != 0:
            # First session starts mid-week: jog the opening print.
            price = _q(price + rng.uniform(-10.0, 10.0))
        day_type = rng.choices(["range", "up", "down"], weights=[0.5, 0.25, 0.25])[0]
        rth_end = RTH_CLOSE
        if is_holiday:
            rth_end = -1  # no RTH bars at all
        elif is_early:
            rth_end = EARLY_STOP
        # Gap at the RTH open on trend days.
        gap = 0.0
        if not is_holiday:
            if day_type == "up":
                gap = rng.uniform(10.0, 40.0)
            elif day_type == "down":
                gap = rng.uniform(-40.0, -10.0)
            else:
                gap = rng.uniform(-6.0, 6.0)
        # Build the minute plan for this date: normal days trade around the
        # clock except the 17:00-18:00 break; early-close days halt at 13:15
        # and resume for the evening session; holidays emit overnight bars
        # only (no bars at/after 09:30) and halt for the rest of the day.
        minutes: list[int] = []
        for minute in range(0, 24 * 60):
            if BREAK_START <= minute < BREAK_END:
                continue
            if d.weekday() == 4 and minute >= BREAK_END:
                continue  # no Friday evening session
            if is_holiday:
                if minute >= RTH_OPEN:
                    continue  # no RTH session: overnight only, halt at 09:30
            elif is_early:
                if EARLY_STOP <= minute < BREAK_END:
                    continue
            minutes.append(minute)
        # Walk the minutes in order.
        # Precompute the RTH drift path for trend days.
        drift_path: dict[int, float] = {}
        if not is_holiday and rth_end > RTH_OPEN:
            n_rth = rth_end - RTH_OPEN
            if day_type == "up":
                total = rng.uniform(120.0, 280.0)
            elif day_type == "down":
                total = rng.uniform(-280.0, -120.0)
            else:
                total = 0.0
            for k in range(n_rth):
                frac = (k + 1) / n_rth
                drift_path[RTH_OPEN + k] = total * frac
        rth_anchor = 0.0
        for minute in minutes:
            is_rth = RTH_OPEN <= minute < RTH_CLOSE and not is_holiday and minute < rth_end
            if minute == RTH_OPEN and not is_holiday:
                price = _q(price + gap)
                rth_anchor = price
            if is_rth and day_type == "range":
                pull = (rth_anchor - price) * 0.02
                move = rng.gauss(0.0, 1.6) + pull
            elif is_rth:
                target = rth_anchor + drift_path.get(minute, 0.0)
                move = (target - price) * 0.15 + rng.gauss(0.0, 1.8)
            else:
                move = rng.gauss(0.0, 0.75)
            # Missing minutes: occasional overnight, rare in RTH, and
            # sometimes the minute right after an M5 close (start % 5 == 0).
            if not is_rth:
                if rng.random() < 0.01:
                    continue
            else:
                if minute % 5 == 0:
                    if minute == RTH_OPEN:
                        pass  # keep slot-0 open so days stay tradable
                    elif rng.random() < 0.003:
                        continue
                elif rng.random() < 0.0002:
                    continue
            spread = 1.0 if is_rth else 0.5
            emit(d, minute, price, price + move, spread,
                 80 if is_rth else 20, 400 if is_rth else 80)
        if d.weekday() == 4:
            prev_friday_close = price
    return bars


def write_csv(bars: list[tuple], path: str) -> None:
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["DateTime", "Open", "High", "Low", "Close", "Volume"])
        for stamp, o, h, l, c, v in bars:
            w.writerow([stamp, f"{o:.2f}", f"{h:.2f}", f"{l:.2f}", f"{c:.2f}", v])


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate synthetic NoiseTrend M1 data.")
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--start", required=True, help="YYYY-MM-DD")
    ap.add_argument("--sessions", type=int, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--calendar", default=None)
    args = ap.parse_args()
    cal = load_calendar_csv(args.calendar) if args.calendar else None
    bars = generate(args.seed, args.start, args.sessions, cal)
    write_csv(bars, args.out)
    print(f"wrote {len(bars)} bars to {args.out}")


if __name__ == "__main__":
    main()
