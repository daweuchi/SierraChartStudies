#!/usr/bin/env python3
"""RTH exclusion calendar for US equity index futures (NoiseTrend).

Generates the calendar CSV of SPEC 8.6 / 12.3: rows ``date,type,note`` with
``type`` in ``holiday`` / ``early_close`` / ``closed``. A listed date is
excluded from trading and from noise-band history whatever its type.

Rules (computed, no third-party libraries):
  - NYSE full holidays with weekend observance (Saturday -> Friday before,
    Sunday -> Monday after), except New Year's Day on a Saturday, which is
    NOT observed on Dec 31: New Year's Day, MLK Day (3rd Mon Jan),
    Presidents Day (3rd Mon Feb), Good Friday (Easter computus),
    Memorial Day (last Mon May), Juneteenth from 2022, Independence Day,
    Labor Day (1st Mon Sep), Thanksgiving (4th Thu Nov), Christmas.
  - Early closes: day after Thanksgiving; Dec 24 when Mon-Thu;
    Jul 3 when Mon-Thu.
  - Special closures: 2012-10-29/30 (Hurricane Sandy), 2018-12-05
    (G.H.W. Bush), 2025-01-09 (Carter).

Weekend dates of an actual holiday are not listed; only the observed
weekday is (except the New Year Saturday case, which lists nothing).
Precedence on collision: closed > holiday > early_close.
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import date, timedelta
from pathlib import Path

CLOSED = "closed"
HOLIDAY = "holiday"
EARLY_CLOSE = "early_close"

_PRECEDENCE = {EARLY_CLOSE: 1, HOLIDAY: 2, CLOSED: 3}

SPECIAL_CLOSURES = {
    date(2012, 10, 29): "Hurricane Sandy",
    date(2012, 10, 30): "Hurricane Sandy",
    date(2018, 12, 5): "National day of mourning George H W Bush",
    date(2025, 1, 9): "National day of mourning Jimmy Carter",
}


def _easter_sunday(year: int) -> date:
    """Anonymous Gregorian computus."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month = (h + ell - 7 * m + 114) // 31
    day = ((h + ell - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """n-th `weekday` (Monday=0) of the month."""
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    if month == 12:
        last = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        last = date(year, month + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _observed(actual: date, shift_saturday: bool = True) -> date | None:
    """Weekend observance: Sat -> Friday, Sun -> Monday, else None."""
    if actual.weekday() == 5:  # Saturday
        return actual - timedelta(days=1) if shift_saturday else None
    if actual.weekday() == 6:  # Sunday
        return actual + timedelta(days=1)
    return None


def generate_calendar(start_year: int = 2010,
                      end_year: int = 2030) -> list[tuple[str, str, str]]:
    """Return sorted unique [(date, type, note)] rows.

    ``date`` is an ISO ``YYYY-MM-DD`` string, ``type`` is ``holiday``,
    ``early_close`` or ``closed``. Covers start_year..end_year inclusive.
    """
    if start_year > end_year:
        raise ValueError("start year must not exceed end year")
    entries: dict = {}

    def add(day: date, typ: str, note: str) -> None:
        if not (start_year <= day.year <= end_year):
            # Observed days may fall outside the range; still keep them if
            # the holiday itself is in range (caller filters by range below).
            pass
        prev = entries.get(day)
        if prev is None or _PRECEDENCE[typ] > _PRECEDENCE[prev[0]]:
            entries[day] = (typ, note)

    def add_holiday(actual: date, note: str, shift_saturday: bool = True) -> None:
        if actual.weekday() < 5:
            add(actual, HOLIDAY, note)
        else:
            obs = _observed(actual, shift_saturday)
            if obs is not None:
                add(obs, HOLIDAY, note + " (observed)")

    for year in range(start_year, end_year + 1):
        new_year = date(year, 1, 1)
        # New Year's Day: a Saturday is NOT shifted back to Dec 31.
        if new_year.weekday() < 5:
            add(new_year, HOLIDAY, "New Year's Day")
        else:
            obs = _observed(new_year, shift_saturday=False)
            if obs is not None:
                add(obs, HOLIDAY, "New Year's Day (observed)")
        add(_nth_weekday(year, 1, 0, 3), HOLIDAY, "Martin Luther King Jr Day")
        add(_nth_weekday(year, 2, 0, 3), HOLIDAY, "Presidents Day")
        add(_easter_sunday(year) - timedelta(days=2), HOLIDAY, "Good Friday")
        add(_last_weekday(year, 5, 0), HOLIDAY, "Memorial Day")
        if year >= 2022:
            add_holiday(date(year, 6, 19), "Juneteenth National Independence Day")
        add_holiday(date(year, 7, 4), "Independence Day")
        add(_nth_weekday(year, 9, 0, 1), HOLIDAY, "Labor Day")
        thanksgiving = _nth_weekday(year, 11, 3, 4)
        add(thanksgiving, HOLIDAY, "Thanksgiving Day")
        add(thanksgiving + timedelta(days=1), EARLY_CLOSE, "Day after Thanksgiving")
        add_holiday(date(year, 12, 25), "Christmas Day")
        xmas_eve = date(year, 12, 24)
        if xmas_eve.weekday() < 4:  # Mon-Thu
            add(xmas_eve, EARLY_CLOSE, "Christmas Eve")
        july3 = date(year, 7, 3)
        if july3.weekday() < 4:  # Mon-Thu (Jul 4 is Tue-Fri)
            add(july3, EARLY_CLOSE, "Early close before Independence Day")

    for day, note in SPECIAL_CLOSURES.items():
        if start_year <= day.year <= end_year:
            add(day, CLOSED, note)

    return [(d.isoformat(), t, n) for d, (t, n) in sorted(entries.items())
            if start_year <= d.year <= end_year]


def write_csv(rows: list[tuple[str, str, str]], path: str) -> None:
    """Write SPEC 12.3 calendar rows (header date,type,note)."""
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "type", "note"])
        w.writerows(rows)


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate the NoiseTrend RTH exclusion calendar.")
    ap.add_argument("--start", type=int, default=2010)
    ap.add_argument("--end", type=int, default=2030)
    ap.add_argument("--out", default=str(Path(__file__).with_name("noise_trend_calendar.csv")))
    args = ap.parse_args()
    rows = generate_calendar(args.start, args.end)
    write_csv(rows, args.out)
    print(f"wrote {len(rows)} rows to {args.out}")


if __name__ == "__main__":
    main()
