"""Tests for the NoiseTrend synthetic data generator and calendar rules.

Run:  python3 -m unittest discover -s tests -v   (from backtest/)
"""

import csv
import os
import sys
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from noise_trend_calendar import generate_calendar
from noise_trend_synth import generate

RTH_OPEN = 9 * 60 + 30
RTH_CLOSE = 16 * 60
EARLY_STOP = 13 * 60 + 15


def minutes_of(bars):
    out = []
    for stamp, _o, _h, _l, _c, _v in bars:
        d, hm = stamp.split(" ")
        h, m = hm.split(":")
        out.append((d, int(h) * 60 + int(m)))
    return out


def by_date(bars):
    days: dict[str, list] = {}
    for b in bars:
        days.setdefault(b[0].split(" ")[0], []).append(b)
    return days


class TestDeterminism(unittest.TestCase):
    def test_same_seed_same_bars(self):
        a = generate(1, "2024-01-08", 20, {"2024-01-15": "holiday"})
        b = generate(1, "2024-01-08", 20, {"2024-01-15": "holiday"})
        self.assertEqual(a, b)

    def test_different_seeds_differ(self):
        a = generate(1, "2024-01-08", 20)
        b = generate(2, "2024-01-08", 20)
        self.assertNotEqual(a, b)


class TestBarValidity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bars = generate(3, "2024-01-08", 40)

    def test_ohlc_ordering(self):
        for stamp, o, h, l, c, _v in self.bars:
            self.assertGreaterEqual(h, max(o, c), stamp)
            self.assertLessEqual(l, min(o, c), stamp)

    def test_quarter_point_grid(self):
        for stamp, o, h, l, c, _v in self.bars:
            for v in (o, h, l, c):
                self.assertTrue((v * 4).is_integer(), f"{stamp} {v!r}")

    def test_prices_near_20000(self):
        for _s, o, h, l, c, _v in self.bars:
            for v in (o, h, l, c):
                self.assertGreater(v, 15000.0)
                self.assertLess(v, 25000.0)

    def test_ascending_stamps(self):
        stamps = [b[0] for b in self.bars]
        self.assertEqual(stamps, sorted(stamps))
        self.assertEqual(len(set(stamps)), len(stamps))


class TestGlobexHours(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bars = generate(4, "2024-01-08", 30)
        cls.mins = minutes_of(cls.bars)

    def test_daily_break_empty(self):
        for d, m in self.mins:
            self.assertFalse(17 * 60 <= m < 18 * 60, f"{d} {m}")

    def test_no_saturday_bars(self):
        for d, _m in self.mins:
            y, mo, dy = int(d[0:4]), int(d[5:7]), int(d[8:10])
            self.assertNotEqual(date(y, mo, dy).weekday(), 5, d)

    def test_sunday_only_evening(self):
        for d, m in self.mins:
            y, mo, dy = int(d[0:4]), int(d[5:7]), int(d[8:10])
            if date(y, mo, dy).weekday() == 6:
                self.assertGreaterEqual(m, 18 * 60, d)

    def test_friday_no_evening(self):
        for d, m in self.mins:
            y, mo, dy = int(d[0:4]), int(d[5:7]), int(d[8:10])
            if date(y, mo, dy).weekday() == 4:
                self.assertLess(m, 18 * 60, d)


class TestCalendarSessions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cal = {
            "2024-11-28": "holiday",      # Thanksgiving
            "2024-11-29": "early_close",  # day after
        }
        cls.bars = generate(5, "2024-11-18", 15, cls.cal)
        cls.days = by_date(cls.bars)

    def test_holiday_has_no_rth_bars(self):
        for stamp, _o, _h, _l, _c, _v in self.days.get("2024-11-28", []):
            m = int(stamp[11:13]) * 60 + int(stamp[14:16])
            self.assertFalse(RTH_OPEN <= m < RTH_CLOSE, stamp)

    def test_holiday_overnight_halts_before_rth(self):
        day = self.days.get("2024-11-28", [])
        self.assertTrue(day, "holiday should keep its overnight bars")
        for stamp, _o, _h, _l, _c, _v in day:
            m = int(stamp[11:13]) * 60 + int(stamp[14:16])
            self.assertLess(m, RTH_OPEN, stamp)

    def test_early_close_stops_at_1315(self):
        day = self.days.get("2024-11-29", [])
        self.assertTrue(day, "early-close day should still have bars")
        for stamp, _o, _h, _l, _c, _v in day:
            m = int(stamp[11:13]) * 60 + int(stamp[14:16])
            self.assertFalse(EARLY_STOP <= m < 18 * 60, stamp)
        rth = [b for b in day
               if RTH_OPEN <= int(b[0][11:13]) * 60 + int(b[0][14:16]) < RTH_CLOSE]
        self.assertTrue(rth, "early-close day should keep a morning session")

    def test_missing_rth_tau_minute_occurs(self):
        # Over a few seeds, the minute right after an M5 close (start % 5 == 0)
        # is sometimes absent inside RTH, exercising skipped entries.
        found = False
        for seed in range(5, 10):
            bars = generate(seed, "2024-11-18", 15, self.cal)
            seen: dict[str, set[int]] = {}
            for stamp, _o, _h, _l, _c, _v in bars:
                d = stamp[:10]
                m = int(stamp[11:13]) * 60 + int(stamp[14:16])
                seen.setdefault(d, set()).add(m)
            for d, ms in seen.items():
                if d in self.cal:
                    continue
                for tau in range(RTH_OPEN + 5, RTH_CLOSE, 5):
                    if tau not in ms:
                        found = True
        self.assertTrue(found, "no missing RTH tau minute across seeds 5-9")


class TestCalendarRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rows: dict[str, str] = {}
        for year in (2021, 2022, 2024, 2025, 2026):
            for d, t, _n in generate_calendar(year, year):
                rows[d] = t
        cls.types = rows

    def assertType(self, d, t):
        self.assertEqual(self.types.get(d), t, d)

    def test_known_dates(self):
        self.assertType("2024-11-29", "early_close")
        self.assertType("2024-12-24", "early_close")
        self.assertType("2025-07-03", "early_close")
        self.assertType("2026-07-03", "holiday")
        self.assertType("2021-12-24", "holiday")
        self.assertType("2022-06-20", "holiday")
        self.assertType("2025-01-09", "closed")
        self.assertType("2024-03-29", "holiday")

    def test_no_dec31_for_saturday_new_year(self):
        # 2021-12-31 is a Friday but must NOT be a holiday: Jan 1 2022 was a
        # Saturday and the Saturday rule does not shift back to Dec 31.
        self.assertNotIn("2021-12-31", self.types)

    def test_thanksgiving_friday_always_early(self):
        for year in (2021, 2022, 2024, 2025, 2026):
            thu = date(year, 11, 1)
            while thu.weekday() != 3:
                thu += timedelta(days=1)
            thu += timedelta(weeks=3)
            fri = (thu + timedelta(days=1)).isoformat()
            self.assertEqual(self.types.get(fri), "early_close", fri)

    def test_sorted_unique(self):
        rows = generate_calendar(2010, 2030)
        ds = [d for d, _t, _n in rows]
        self.assertEqual(ds, sorted(ds))
        self.assertEqual(len(set(ds)), len(ds))

    def test_generated_csv_matches(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "noise_trend_calendar.csv")
        with open(path, newline="") as f:
            csv_rows = {r["date"]: r["type"] for r in csv.DictReader(f)}
        for d in ("2024-11-29", "2024-12-24", "2025-07-03", "2026-07-03",
                  "2021-12-24", "2022-06-20", "2025-01-09", "2024-03-29"):
            self.assertEqual(csv_rows.get(d), self.types.get(d), d)


class TestDstCoverage(unittest.TestCase):
    def test_range_spans_dst_change(self):
        # 2024 DST starts 2024-03-10; the window must cover both sides.
        bars = generate(6, "2024-02-20", 30)
        days = sorted(by_date(bars))
        self.assertLess(days[0], "2024-03-10")
        self.assertGreater(days[-1], "2024-03-10")


if __name__ == "__main__":
    unittest.main()
