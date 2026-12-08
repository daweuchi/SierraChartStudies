"""Unit tests for backtest/noise_trend.py (DAW-172).

Hand-built M1 fixtures in code, all expectations hand-computed from SPEC
sections 6-10 and 12. No real market data, no randomness (except the
strategy's own seeded splitmix64 draws, pinned by vector).
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from noise_trend import (  # noqa: E402
    PARAM_ORDER,
    M1Bar,
    Params,
    SplitMix64,
    Trade,
    atr_at,
    channel_at,
    efficiency_ratio,
    ema_alpha,
    ema_step,
    fmt_date,
    fmt_hhmm,
    load_calendar,
    load_m1_csv,
    main,
    noise_band,
    parse_params_text,
    simulate,
    splitmix64_step,
    summarize,
    true_range_at,
    write_trades_csv,
)

D1 = "2026-01-05"  # Monday
D2 = "2026-01-06"
D3 = "2026-01-07"  # Wednesday


def ymd(s):
    y, m, d = s.split("-")
    return int(y) * 10000 + int(m) * 100 + int(d)


def hhmm(s):
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def bar(date, t, o, h=None, l=None, c=None):
    return M1Bar(
        ymd(date), hhmm(t), o,
        h if h is not None else o,
        l if l is not None else o,
        c if c is not None else o,
    )


def flat_day(date, px=100.0, start="09:30", end="15:59", skip=()):
    out = []
    for m in range(hhmm(start), hhmm(end) + 1):
        t = "%02d:%02d" % (m // 60, m % 60)
        if t in skip:
            continue
        out.append(bar(date, t, px))
    return out


def P(**kw):
    """Small-lens test params (validity from the 2nd M5 bar)."""
    d = dict(
        ema_len=2, ema_slope_bars=1, channel_bars=1, er_len=1,
        er_min=0.4, atr_len=1, noise_days=2,
    )
    d.update(kw)
    return Params(**d)


def scenario_a(day=D3):
    """Flat history + slot-1 up spike, fill, stop-out. Returns bars."""
    bars = flat_day(D1) + flat_day(D2)
    bars += flat_day(day, px=100.0, end="09:38")
    bars.append(bar(day, "09:39", 100.0, 101.0, 100.0, 101.0))
    bars.append(bar(day, "09:40", 101.0, 101.5, 100.5, 100.0))
    bars.append(bar(day, "09:41", 100.5, 100.5, 99.0, 99.5))
    bars += flat_day(day, px=99.5, start="09:42")
    return bars


class SplitmixTest(unittest.TestCase):
    def test_vectors_seed_1(self):
        state = 1
        expected = [
            0x910A2DEC89025CC1,
            0xBEEB8DA1658EEC67,
            0xF893A2EEFB32555E,
            0x71C18690EE42C90B,
        ]
        for want in expected:
            out, state = splitmix64_step(state)
            self.assertEqual(out, want)

    def test_vectors_seed_42(self):
        state = 42
        expected = [
            0xBDD732262FEB6E95,
            0x28EFE333B266F103,
            0x47526757130F9F52,
            0x581CE1FF0E4AE394,
        ]
        for want in expected:
            out, state = splitmix64_step(state)
            self.assertEqual(out, want)

    def test_low_bits(self):
        state = 1
        bits = []
        for _ in range(4):
            out, state = splitmix64_step(state)
            bits.append(out & 1)
        self.assertEqual(bits, [1, 1, 0, 1])
        state = 42
        bits = []
        for _ in range(4):
            out, state = splitmix64_step(state)
            bits.append(out & 1)
        self.assertEqual(bits, [1, 1, 0, 0])

    def test_class_matches_function(self):
        rng = SplitMix64(1)
        state = 1
        for _ in range(3):
            self.assertEqual(rng.next(), splitmix64_step(state)[0])
            _, state = splitmix64_step(state)


class ParamsTest(unittest.TestCase):
    def test_defaults(self):
        p = Params()
        self.assertEqual(
            (p.ema_len, p.ema_slope_bars, p.channel_bars, p.er_len,
             p.er_min, p.atr_len, p.noise_days, p.noise_mult),
            (16, 3, 8, 20, 0.40, 14, 14, 1.0),
        )
        self.assertEqual(
            (p.rth_open, p.cash_close, p.entry_start, p.entry_end,
             p.flat_time),
            (570, 960, 580, 900, 955),
        )
        self.assertEqual(
            (p.stop_atr, p.trail_on, p.trail_atr, p.rearm_mode,
             p.allow_long, p.allow_short, p.direction_mode, p.random_seed),
            (2.0, False, 3.5, "donchian", True, True, "normal", 1),
        )
        self.assertEqual(
            (p.use_ema, p.use_er, p.use_noise, p.slippage_ticks, p.tick_size,
             p.point_value, p.commission_per_side, p.max_entry_delay_sec),
            (True, True, True, 1.0, 0.25, 20.0, 0.0, 60),
        )

    def test_parse_all_keys(self):
        text = (
            "ema_len = 2\nema_slope_bars = 1\nchannel_bars = 6\n"
            "er_len = 10\ner_min = 0.3\natr_len = 7\nnoise_days = 5\n"
            "noise_mult = 2.0\nrth_open = 09:30\ncash_close = 16:00\n"
            "entry_start = 09:40\nentry_end = 15:00\nflat_time = 15:55\n"
            "stop_atr = 2.5\ntrail_on = true\ntrail_atr = 3.0\n"
            "rearm_mode = noise\nallow_long = false\nallow_short = false\n"
            "direction_mode = random\nrandom_seed = 7\n"
            "use_ema = false\nuse_er = false\nuse_noise = false\n"
            "slippage_ticks = 2\ntick_size = 0.25\npoint_value = 2.0\n"
            "commission_per_side = 2.5\nmax_entry_delay_sec = 30\n"
            "# a comment\n\n"
        )
        p = parse_params_text(text)
        self.assertEqual(
            (p.ema_len, p.channel_bars, p.er_len, p.er_min, p.atr_len,
             p.noise_days, p.noise_mult),
            (2, 6, 10, 0.3, 7, 5, 2.0),
        )
        self.assertEqual(
            (p.rth_open, p.cash_close, p.entry_start, p.entry_end,
             p.flat_time),
            (570, 960, 580, 900, 955),
        )
        self.assertEqual(
            (p.stop_atr, p.trail_on, p.trail_atr, p.rearm_mode,
             p.allow_long, p.allow_short),
            (2.5, True, 3.0, "noise", False, False),
        )
        self.assertEqual(
            (p.direction_mode, p.random_seed, p.use_ema, p.use_er,
             p.use_noise, p.slippage_ticks, p.point_value,
             p.commission_per_side, p.max_entry_delay_sec),
            ("random", 7, False, False, False, 2.0, 2.0, 2.5, 30),
        )

    def test_missing_keys_take_defaults(self):
        self.assertEqual(parse_params_text("er_min = 0.3\n").er_min, 0.3)
        self.assertEqual(parse_params_text("er_min = 0.3\n").ema_len, 16)

    def test_errors(self):
        with self.assertRaises(ValueError):
            parse_params_text("bogus_key = 1\n")
        with self.assertRaises(ValueError):
            parse_params_text("ema_len = 1.5\n")
        with self.assertRaises(ValueError):
            parse_params_text("no equals sign\n")
        with self.assertRaises(ValueError):
            parse_params_text("trail_on = yes\n")
        with self.assertRaises(ValueError):
            parse_params_text("rearm_mode = sometimes\n")
        with self.assertRaises(ValueError):
            parse_params_text("direction_mode = sideways\n")
        with self.assertRaises(ValueError):
            parse_params_text("flat_time = 25:00\n")
        with self.assertRaises(ValueError):
            parse_params_text("flat_time = 15-55\n")
        with self.assertRaises(ValueError):
            parse_params_text("ema_len = \n")


class CalendarTest(unittest.TestCase):
    def _write(self, directory, text):
        path = os.path.join(directory, "cal.csv")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def test_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(
                tmp,
                "date,type,note\n2026-01-06,holiday,New Year\n"
                "2026-11-27,early_close,Thanksgiving\n",
            )
            cal = load_calendar(path)
        self.assertEqual(cal, {20260106, 20261127})

    def test_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                load_calendar(self._write(tmp, "Date,Type,Note\n"))
            with self.assertRaises(ValueError):
                load_calendar(
                    self._write(tmp, "date,type,note\n2026-01-06,party,x\n"))
            with self.assertRaises(ValueError):
                load_calendar(
                    self._write(tmp, "date,type,note\n2026-13-01,holiday,x\n"))
            with self.assertRaises(ValueError):
                load_calendar(self._write(tmp, ""))


class M1LoaderTest(unittest.TestCase):
    def _write(self, directory, text):
        path = os.path.join(directory, "bars.csv")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def test_load(self):
        text = (
            "DateTime,Open,High,Low,Close,Volume\n"
            "2026-01-05 09:30,100,101,99,100.5,7\n"
            "2026-01-05 09:31,100.5,102,100,101,9\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            bars = load_m1_csv(self._write(tmp, text))
        self.assertEqual(len(bars), 2)
        self.assertEqual(
            (bars[0].ymd, bars[0].minute), (20260105, 570))
        self.assertEqual(
            (bars[0].open, bars[0].high, bars[0].low, bars[0].close),
            (100.0, 101.0, 99.0, 100.5),
        )
        self.assertEqual((bars[1].minute, bars[1].close), (571, 101.0))

    def test_errors(self):
        good = ("DateTime,Open,High,Low,Close,Volume\n"
                "2026-01-05 09:30,100,101,99,100.5,7\n")
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                load_m1_csv(self._write(tmp, "DateTime,Open\n"))
            with self.assertRaises(ValueError):
                load_m1_csv(self._write(
                    tmp, good.replace(
                        "2026-01-05 09:30,100,101,99,100.5,7",
                        "2026-01-05 09:30,100,101,99,100.5")))
            with self.assertRaises(ValueError):
                load_m1_csv(self._write(
                    tmp, good + "2026-01-05 09:30,100,101,99,100,1\n"))
            with self.assertRaises(ValueError):
                load_m1_csv(self._write(
                    tmp, good + "2026-01-04 09:30,100,101,99,100,1\n"))
            with self.assertRaises(ValueError):
                load_m1_csv(self._write(
                    tmp, good.replace("100.5,7", "abc,7")))
            with self.assertRaises(ValueError):
                load_m1_csv(self._write(tmp, ""))


class IndicatorTest(unittest.TestCase):
    def test_ema(self):
        self.assertEqual(ema_alpha(2), 2.0 / 3.0)
        self.assertEqual(ema_step(None, 100.0, 2.0 / 3.0), 100.0)
        self.assertEqual(
            ema_step(100.0, 101.0, 2.0 / 3.0), 100.0 + (2.0 / 3.0) * 1.0)
        self.assertAlmostEqual(
            ema_step(100.0, 101.0, 2.0 / 3.0), 100.666666666667, places=9)

    def test_efficiency_ratio(self):
        closes = [100.0, 101.0, 103.0]
        self.assertEqual(efficiency_ratio(closes, 2, 2), 1.0)
        closes = [100.0, 102.0, 103.0]
        self.assertAlmostEqual(efficiency_ratio(closes, 2, 2), 3.0 / 3.0)
        self.assertEqual(
            efficiency_ratio([100.0, 102.0, 103.0], 2, 1), 1.0)
        self.assertEqual(
            efficiency_ratio([5.0, 5.0, 5.0], 2, 2), 0.0)

    def test_true_range_and_atr(self):
        highs = [10.0, 11.0]
        lows = [9.0, 8.0]
        closes = [9.5, 10.0]
        self.assertEqual(true_range_at(highs, lows, closes, 0), 1.0)
        self.assertEqual(true_range_at(highs, lows, closes, 1), 3.0)
        self.assertEqual(atr_at([1.0, 3.0], 1, 2), 2.0)
        self.assertEqual(atr_at([1.0, 3.0, 5.0], 2, 2), 4.0)

    def test_channel(self):
        highs = [10.0, 12.0, 11.0]
        lows = [9.0, 8.0, 9.0]
        self.assertEqual(channel_at(highs, lows, 2, 2), (12.0, 8.0))
        self.assertEqual(channel_at(highs, lows, 1, 1), (10.0, 9.0))

    def test_noise_band(self):
        upper, lower = noise_band(100.0, 100.0, 0.0, 1.0)
        self.assertEqual((upper, lower), (100.0, 100.0))
        upper, lower = noise_band(100.0, 102.0, 0.005, 1.0)
        self.assertEqual(upper, 102.0 * (1.0 + 0.005))
        self.assertEqual(lower, 100.0 * (1.0 - 0.005))
        upper, lower = noise_band(102.0, 100.0, 0.005, 2.0)
        self.assertEqual(upper, 102.0 * (1.0 + 2.0 * 0.005))
        self.assertEqual(lower, 100.0 * (1.0 - 2.0 * 0.005))

    def test_fmt(self):
        self.assertEqual(fmt_date(20260107), "2026-01-07")
        self.assertEqual(fmt_hhmm(580), "09:40")


class EntryTest(unittest.TestCase):
    def test_long_signal_fill_stop(self):
        trades = simulate(scenario_a(), P(), set())
        self.assertEqual(len(trades), 1)
        t = trades[0]
        self.assertEqual(t.id, 1)
        self.assertEqual(t.dir, 1)
        self.assertEqual(
            (t.signal_ymd, t.signal_minute), (20260107, 580))
        self.assertEqual((t.entry_ymd, t.entry_minute), (20260107, 580))
        # Fill at the 09:40 open plus one tick of slippage.
        self.assertEqual(t.entry, 101.25)
        self.assertEqual(t.stop_init, 99.25)
        self.assertEqual(t.dist, 2.0)
        self.assertEqual(t.atr, 1.0)
        self.assertEqual((t.exit_ymd, t.exit_minute), (20260107, 581))
        self.assertEqual(t.exit, 99.0)
        self.assertEqual(t.reason, "stop")
        self.assertEqual(t.r_gross, -1.125)
        self.assertEqual(t.r_net, -1.125)
        self.assertEqual(t.mfe_r, 0.125)
        self.assertEqual(t.mae_r, -1.125)
        self.assertEqual(t.bars_m1, 2)

    def test_window_edges(self):
        # Spike in slot k of day 3; tau(k) = 575 + 5k.
        for slot, expect in ((0, 0), (1, 1), (64, 1), (65, 0)):
            with self.subTest(slot=slot):
                bars = flat_day(D1) + flat_day(D2)
                day = flat_day(D3)
                idx = 5 * slot + 4
                t = "%02d:%02d" % ((570 + 5 * slot + 4) // 60,
                                   (570 + 5 * slot + 4) % 60)
                day[idx] = bar(D3, t, 100.0, 101.0, 100.0, 101.0)
                tau = 575 + 5 * slot
                if expect:
                    ft = "%02d:%02d" % (tau // 60, tau % 60)
                    fi = tau - 570
                    day[fi] = bar(D3, ft, 100.0)
                    ct = "%02d:%02d" % ((tau + 1) // 60, (tau + 1) % 60)
                    day[fi + 1] = bar(D3, ct, 100.0, 100.0, 98.0, 99.0)
                bars += day
                trades = simulate(bars, P(), set())
                self.assertEqual(len(trades), expect)
                if expect:
                    self.assertEqual(trades[0].signal_minute, tau)
                    self.assertEqual(trades[0].entry, 100.25)

    def test_short_gap_through_stop(self):
        bars = flat_day(D1) + flat_day(D2)
        bars += flat_day(D3, px=100.0, end="09:38")
        bars.append(bar(D3, "09:39", 100.0, 100.0, 99.0, 99.0))
        bars.append(bar(D3, "09:40", 99.0, 99.5, 98.5, 99.0))
        bars.append(bar(D3, "09:41", 102.0, 102.0, 101.0, 101.5))
        bars += flat_day(D3, px=101.5, start="09:42")
        trades = simulate(bars, P(), set())
        self.assertEqual(len(trades), 1)
        t = trades[0]
        self.assertEqual(t.dir, -1)
        self.assertEqual(t.entry, 98.75)
        self.assertEqual(t.stop_init, 100.75)
        self.assertEqual(t.dist, 2.0)
        self.assertEqual(t.atr, 1.0)
        # Gapped through the stop: filled at the open plus slippage.
        self.assertEqual((t.exit_ymd, t.exit_minute), (20260107, 581))
        self.assertEqual(t.exit, 102.25)
        self.assertEqual(t.reason, "stop")
        self.assertEqual(t.r_gross, -1.75)
        self.assertEqual(t.r_net, -1.75)
        self.assertEqual(t.mfe_r, 0.125)
        self.assertEqual(t.mae_r, -1.625)
        self.assertEqual(t.bars_m1, 2)

    def test_time_exit_excludes_exit_bar_from_extremes(self):
        bars = flat_day(D1) + flat_day(D2)
        bars += flat_day(D3, px=100.0, end="09:38")
        bars.append(bar(D3, "09:39", 100.0, 101.0, 100.0, 101.0))
        bars += flat_day(D3, px=101.0, start="09:40", end="15:54")
        bars.append(bar(D3, "15:55", 101.0, 200.0, 50.0, 150.0))
        bars += flat_day(D3, px=150.0, start="15:56")
        trades = simulate(bars, P(), set())
        self.assertEqual(len(trades), 1)
        t = trades[0]
        self.assertEqual(t.entry, 101.25)
        self.assertEqual((t.exit_ymd, t.exit_minute), (20260107, 955))
        self.assertEqual(t.exit, 100.75)
        self.assertEqual(t.reason, "time")
        self.assertEqual(t.r_gross, -0.25)
        # The 15:55 bar is not traded: extremes stay at 101.
        self.assertEqual(t.mfe_r, -0.125)
        self.assertEqual(t.mae_r, -0.125)
        self.assertEqual(t.bars_m1, 375)

    def test_zero_dist_entry_skipped(self):
        trades = simulate(scenario_a(), P(stop_atr=0.0), set())
        self.assertEqual(trades, [])


class TrailTest(unittest.TestCase):
    def _bars(self):
        bars = flat_day(D1) + flat_day(D2)
        bars += flat_day(D3, px=100.0, end="09:38")
        bars.append(bar(D3, "09:39", 100.0, 101.0, 100.0, 101.0))
        # One flat price per slot: 101, 102, 103, 104, 105, 106.
        prices = [101.0, 102.0, 103.0, 104.0, 105.0, 106.0]
        for slot, px in enumerate(prices, start=2):
            start = 570 + 5 * slot
            for m in range(start, start + 5):
                t = "%02d:%02d" % (m // 60, m % 60)
                bars.append(bar(D3, t, px))
        bars.append(bar(D3, "10:10", 104.0, 104.0, 100.0, 100.5))
        bars += flat_day(D3, px=100.5, start="10:11")
        return bars

    def test_trail_tightens_only_and_reason(self):
        params = P(trail_on=True, trail_atr=3.5)
        trades = simulate(self._bars(), params, set())
        self.assertEqual(len(trades), 1)
        t = trades[0]
        self.assertEqual(t.entry, 101.25)
        self.assertEqual(t.stop_init, 99.25)
        # Stop rose 101 -> 101.5 -> 102.5, never loosened, then hit.
        self.assertEqual((t.exit_ymd, t.exit_minute), (20260107, 610))
        self.assertEqual(t.exit, 102.25)
        self.assertEqual(t.reason, "trail")
        self.assertEqual(t.r_gross, 0.5)
        self.assertEqual(t.mfe_r, 2.375)
        self.assertEqual(t.mae_r, -0.625)
        self.assertEqual(t.bars_m1, 31)

    def test_trail_off_uses_stop_reason(self):
        trades = simulate(self._bars(), P(), set())
        self.assertEqual(len(trades), 1)
        t = trades[0]
        # Without the trail the 100.0 low is above the 99.25 stop;
        # the position survives until the 15:55 time exit.
        self.assertEqual(t.reason, "time")
        self.assertEqual((t.exit_ymd, t.exit_minute), (20260107, 955))
        self.assertEqual(t.exit, 100.25)


class RearmTest(unittest.TestCase):
    def _two_spike_day(self, day, second="flat100"):
        bars = flat_day(D1) + flat_day(D2)
        bars += flat_day(day, px=100.0, end="09:38")
        bars.append(bar(day, "09:39", 100.0, 101.0, 100.0, 101.0))
        bars.append(bar(day, "09:40", 101.0, 101.5, 100.5, 100.0))
        bars.append(bar(day, "09:41", 100.5, 100.5, 99.0, 99.5))
        if second == "flat100":
            bars += flat_day(day, px=100.0, start="09:42", end="09:49")
        else:
            bars += flat_day(day, px=99.5, start="09:42", end="09:49")
        # Complete the 09:50 M5 bar: without 09:50-09:53 the 09:54 spike
        # bar is an incomplete M5 (count 1), which cannot signal (9.3).
        bars += flat_day(day, px=99.5, start="09:50", end="09:53")
        bars.append(bar(day, "09:54", 99.5, 102.0, 99.5, 102.0))
        bars.append(bar(day, "09:55", 102.0, 102.5, 101.0, 101.0))
        bars.append(bar(day, "09:56", 101.0, 101.0, 97.0, 98.0))
        bars += flat_day(day, px=98.0, start="09:57")
        return bars

    def test_donchian_rearm_second_trade(self):
        trades = simulate(self._two_spike_day(D3), P(), set())
        self.assertEqual(len(trades), 2)
        first, second = trades
        self.assertEqual(first.entry, 101.25)
        self.assertEqual(first.exit, 99.0)
        self.assertEqual(second.signal_minute, 595)
        self.assertEqual(second.entry, 102.25)
        self.assertEqual(second.stop_init, 97.25)
        self.assertEqual(second.dist, 5.0)
        self.assertEqual(second.atr, 2.5)
        self.assertEqual(second.exit, 97.0)
        self.assertEqual(second.reason, "stop")
        self.assertAlmostEqual(second.r_gross, -1.05)
        self.assertAlmostEqual(second.mfe_r, 0.05)
        self.assertAlmostEqual(second.mae_r, -1.05)
        self.assertEqual(second.bars_m1, 2)

    def test_rearm_off_blocks_second_trade(self):
        trades = simulate(self._two_spike_day(D3), P(rearm_mode="off"), set())
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0].entry, 101.25)

    def test_noise_rearm_inside_band(self):
        trades = simulate(self._two_spike_day(D3), P(rearm_mode="noise"), set())
        self.assertEqual(len(trades), 2)
        self.assertEqual(trades[1].signal_minute, 595)

    def test_noise_no_rearm_outside_band(self):
        bars = self._two_spike_day(D3, second="flat99.5")
        trades = simulate(bars, P(rearm_mode="noise"), set())
        self.assertEqual(len(trades), 1)

    def test_new_date_rearms(self):
        friday = "2026-01-09"
        monday = "2026-01-12"
        bars = flat_day("2026-01-08")
        bars += flat_day(friday, px=100.0, end="09:38")
        bars.append(bar(friday, "09:39", 100.0, 101.0, 100.0, 101.0))
        bars.append(bar(friday, "09:40", 101.0, 101.5, 100.5, 100.0))
        bars.append(bar(friday, "09:41", 100.5, 100.5, 99.0, 99.5))
        bars += flat_day(friday, px=100.0, start="09:42", end="15:57")
        bars += flat_day(monday, px=100.0, start="09:34", end="09:38")
        bars.append(bar(monday, "09:39", 100.0, 101.0, 100.0, 101.0))
        bars.append(bar(monday, "09:40", 101.0, 101.5, 100.5, 100.0))
        bars.append(bar(monday, "09:41", 100.5, 100.5, 99.0, 99.5))
        bars += flat_day(monday, px=99.5, start="09:42")
        params = P(noise_days=1, rearm_mode="off")
        trades = simulate(bars, params, set())
        self.assertEqual(len(trades), 2)
        self.assertEqual(fmt_date(trades[0].signal_ymd), friday)
        self.assertEqual(fmt_date(trades[1].signal_ymd), monday)
        self.assertEqual(trades[1].entry, 101.25)
        self.assertEqual(trades[1].exit, 99.0)


class RandomDirectionTest(unittest.TestCase):
    def _bars(self):
        bars = flat_day(D1) + flat_day(D2)
        bars += flat_day(D3, px=100.0, end="09:38")
        bars.append(bar(D3, "09:39", 100.0, 100.0, 99.0, 99.0))
        bars.append(bar(D3, "09:40", 99.0, 99.5, 98.5, 99.0))
        bars.append(bar(D3, "09:41", 99.0, 99.0, 97.0, 98.0))
        bars += flat_day(D3, px=98.0, start="09:42")
        return bars

    def test_draw_decides_direction(self):
        # The raw setup is short, but splitmix64(seed 1) draws 1 first.
        params = P(direction_mode="random", random_seed=1)
        trades = simulate(self._bars(), params, set())
        self.assertEqual(len(trades), 1)
        t = trades[0]
        self.assertEqual(t.dir, 1)
        self.assertEqual(t.entry, 99.25)
        self.assertEqual(t.stop_init, 97.25)
        self.assertEqual(t.exit, 97.0)
        self.assertEqual(t.reason, "stop")
        self.assertEqual(t.r_gross, -1.125)
        # Drawn dir is +1 (10.6): fav extreme is the 99.5 high of the
        # entry bar, so mfe_r = (99.5 - 99.25) / 2.0 = +0.125, not the
        # short-side value the raw setup would give.
        self.assertEqual(t.mfe_r, 0.125)
        self.assertEqual(t.mae_r, -1.125)
        self.assertEqual(t.bars_m1, 2)

    def test_deterministic(self):
        params = P(direction_mode="random", random_seed=1)
        first = simulate(self._bars(), params, set())
        second = simulate(self._bars(), params, set())
        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)
        self.assertEqual(first[0].entry, second[0].entry)
        self.assertEqual(first[0].exit, second[0].exit)
        self.assertEqual(first[0].dir, second[0].dir)

    def test_disallowed_draw_takes_no_trade(self):
        params = P(direction_mode="random", random_seed=1,
                   allow_long=False, allow_short=True)
        trades = simulate(self._bars(), params, set())
        # The draw is long (+1), which is not allowed: no trade, no crash.
        self.assertEqual(trades, [])


class CommissionTest(unittest.TestCase):
    def test_commission_in_r_net(self):
        params = P(commission_per_side=2.5, point_value=20.0)
        trades = simulate(scenario_a(), params, set())
        self.assertEqual(len(trades), 1)
        t = trades[0]
        self.assertEqual(t.r_gross, -1.125)
        # 2 sides * 2.5 / (2.0 * 20.0) = 0.125 per trade.
        self.assertEqual(t.r_net, -1.25)


class FillAndSessionTest(unittest.TestCase):
    def test_skipped_entry_stays_armed(self):
        bars = flat_day(D1) + flat_day(D2)
        bars += flat_day(D3, px=100.0, end="09:38")
        bars.append(bar(D3, "09:39", 100.0, 101.0, 100.0, 101.0))
        # The 09:40 tau bar is missing: the first signal is skipped.
        bars += flat_day(D3, px=100.0, start="09:41", end="09:48")
        bars.append(bar(D3, "09:49", 100.0, 102.0, 100.0, 102.0))
        bars.append(bar(D3, "09:50", 102.0, 102.5, 101.0, 101.0))
        bars.append(bar(D3, "09:51", 102.0, 102.0, 98.0, 99.0))
        bars += flat_day(D3, px=99.0, start="09:52")
        # rearm_mode off: only the drop can have re-armed the strategy.
        trades = simulate(bars, P(rearm_mode="off"), set())
        self.assertEqual(len(trades), 1)
        t = trades[0]
        self.assertEqual(t.signal_minute, 590)
        self.assertEqual(t.entry, 102.25)
        self.assertEqual(t.stop_init, 98.25)
        self.assertEqual(t.dist, 4.0)
        self.assertEqual(t.atr, 2.0)
        self.assertEqual(t.exit, 98.0)
        self.assertEqual(t.reason, "stop")
        self.assertEqual(t.r_gross, -1.0625)
        self.assertEqual(t.mfe_r, 0.0625)
        self.assertEqual(t.mae_r, -1.0625)
        self.assertEqual(t.bars_m1, 2)

    def test_incomplete_bar_blocks_signal(self):
        # Slot 2 above (missing 09:40) breaks out but is incomplete.
        bars = flat_day(D1) + flat_day(D2)
        bars += flat_day(D3, px=100.0, end="09:38")
        bars.append(bar(D3, "09:39", 100.0, 101.0, 100.0, 101.0))
        bars += flat_day(D3, px=100.0, start="09:41", end="09:43")
        bars.append(bar(D3, "09:44", 100.0, 105.0, 100.0, 105.0))
        bars += flat_day(D3, px=100.0, start="09:45")
        trades = simulate(bars, P(rearm_mode="off"), set())
        self.assertEqual(trades, [])

    def test_end_of_data_exit(self):
        bars = flat_day(D1) + flat_day(D2)
        bars += flat_day(D3, px=100.0, end="09:38")
        bars.append(bar(D3, "09:39", 100.0, 101.0, 100.0, 101.0))
        bars += flat_day(D3, px=101.0, start="09:40", end="10:04")
        bars.append(bar(D3, "10:05", 100.0, 100.0, 100.0, 103.0))
        trades = simulate(bars, P(flat_time=16 * 60), set())
        self.assertEqual(len(trades), 1)
        t = trades[0]
        self.assertEqual(t.entry, 101.25)
        # Exit at the last close with no slippage (not the open).
        self.assertEqual((t.exit_ymd, t.exit_minute), (20260107, 605))
        self.assertEqual(t.exit, 103.0)
        self.assertEqual(t.reason, "eod_data")
        self.assertEqual(t.r_gross, 0.875)
        self.assertEqual(t.mfe_r, -0.125)
        self.assertEqual(t.mae_r, -0.625)
        self.assertEqual(t.bars_m1, 26)

    def test_excluded_day_not_history_or_p(self):
        bars = flat_day(D1, px=100.0)
        day2 = flat_day(D2, px=200.0, end="09:38")
        day2.append(bar(D2, "09:39", 200.0, 201.0, 200.0, 201.0))
        day2.append(bar(D2, "09:40", 201.0, 201.5, 200.5, 200.0))
        day2.append(bar(D2, "09:41", 200.5, 200.5, 199.0, 199.5))
        day2 += flat_day(D2, px=199.5, start="09:42")
        bars += day2
        bars += scenario_a(D3)[len(flat_day(D1)) + len(flat_day(D2)):]
        cal = {ymd(D2)}
        trades = simulate(bars, P(noise_days=1), cal)
        # No trade on the calendared day; day 3 uses day 1 as history/P
        # (8.4-8.6), so its band is U=L=100. The indicators still run
        # over the excluded day's 200-priced bars (6.6), so on day 3 the
        # EMA is falling from ~200: the slot-1 long spike fails the EMA
        # gate (9.4) and the slot-2 close 99.5 breaks short instead.
        # Entry = 09:45 open 99.5 - 0.25 slippage (short).
        self.assertEqual(len(trades), 1)
        self.assertEqual(fmt_date(trades[0].signal_ymd), D3)
        self.assertEqual(trades[0].dir, -1)
        self.assertEqual(trades[0].signal_minute, 585)
        self.assertEqual(trades[0].entry, 99.25)

    def test_same_date_close_rule_a_and_incomplete(self):
        # Slot 6 spikes but misses 10:04, so rule 6.5(a) closes it
        # incomplete (no signal); slot 7 completes and signals.
        bars = flat_day(D1) + flat_day(D2)
        bars += flat_day(D3, px=100.0, end="09:59")
        for t in ("10:00", "10:01", "10:02"):
            bars.append(bar(D3, t, 100.0))
        bars.append(bar(D3, "10:03", 100.0, 102.0, 100.0, 102.0))
        # 10:04 missing.
        for t in ("10:05", "10:06", "10:07", "10:08"):
            bars.append(bar(D3, t, 102.0))
        bars.append(bar(D3, "10:09", 102.0, 103.0, 102.0, 103.0))
        bars.append(bar(D3, "10:10", 103.0, 103.5, 102.5, 103.0))
        bars.append(bar(D3, "10:11", 103.0, 103.0, 101.0, 102.0))
        bars += flat_day(D3, px=102.0, start="10:12", end="10:30")
        trades = simulate(bars, P(), set())
        self.assertEqual(len(trades), 1)
        t = trades[0]
        self.assertEqual(t.signal_minute, 610)
        self.assertEqual(t.entry, 103.25)
        self.assertEqual(t.stop_init, 101.25)
        self.assertEqual(t.dist, 2.0)
        self.assertEqual(t.atr, 1.0)
        self.assertEqual(t.exit, 101.0)
        self.assertEqual(t.reason, "stop")
        self.assertEqual(t.r_gross, -1.125)
        self.assertEqual(t.mfe_r, 0.125)
        self.assertEqual(t.mae_r, -1.125)
        self.assertEqual(t.bars_m1, 2)


class SummarizeTest(unittest.TestCase):
    def test_metrics(self):
        trades = [Trade(r_net=1.0), Trade(r_net=-0.5), Trade(r_net=0.5)]
        s = summarize(trades)
        self.assertEqual(s["trades"], 3)
        self.assertEqual(s["net_r"], 1.0)
        self.assertEqual(s["profit_factor"], 3.0)
        self.assertEqual(s["max_dd_r"], 0.5)
        self.assertAlmostEqual(s["win_rate"], 2.0 / 3.0)

    def test_no_losses_gives_inf(self):
        s = summarize([Trade(r_net=1.0), Trade(r_net=2.0)])
        self.assertEqual(s["profit_factor"], float("inf"))
        self.assertEqual(s["max_dd_r"], 0.0)
        self.assertEqual(s["win_rate"], 1.0)

    def test_empty(self):
        s = summarize([])
        self.assertEqual(
            (s["trades"], s["net_r"], s["max_dd_r"], s["win_rate"]),
            (0, 0.0, 0.0, 0.0),
        )
        self.assertEqual(s["profit_factor"], float("inf"))


class CsvTest(unittest.TestCase):
    def _trades(self):
        t1 = Trade(
            id=1, dir=1, signal_ymd=20260107, signal_minute=580,
            entry_ymd=20260107, entry_minute=580, entry=101.25,
            stop_init=99.25, dist=2.0, atr=1.0, exit_ymd=20260107,
            exit_minute=581, exit=99.0, reason="stop", r_gross=-1.125,
            r_net=-1.125, mfe_r=0.125, mae_r=-1.125, bars_m1=2,
        )
        t2 = Trade(
            id=2, dir=-1, signal_ymd=20260108, signal_minute=580,
            entry_ymd=20260108, entry_minute=580, entry=98.75,
            stop_init=100.75, dist=2.0, atr=1.0, exit_ymd=20260108,
            exit_minute=581, exit=102.25, reason="stop", r_gross=-1.75,
            r_net=-1.75, mfe_r=0.125, mae_r=-1.625, bars_m1=2,
        )
        t3 = Trade(
            id=3, dir=1, signal_ymd=20260109, signal_minute=580,
            entry_ymd=20260109, entry_minute=580, entry=101.25,
            stop_init=99.25, dist=2.0, atr=1.0, exit_ymd=20260109,
            exit_minute=600, exit=103.0, reason="eod_data", r_gross=0.875,
            r_net=0.875, mfe_r=-0.125, mae_r=-0.625, bars_m1=21,
        )
        return [t1, t2, t3]

    def test_exact_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "trades.csv")
            write_trades_csv(self._trades(), path)
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        self.assertEqual(
            text,
            "id,dir,signal_date,signal_time,entry_date,entry_time,entry,"
            "stop_init,dist,atr,exit_date,exit_time,exit,reason,"
            "r_gross,r_net,mfe_r,mae_r,bars_m1\n"
            "1,1,2026-01-07,09:40,2026-01-07,09:40,"
            "101.2500,99.2500,2.0000,1.0000,2026-01-07,09:41,99.0000,stop,"
            "-1.125000,-1.125000,0.125000,-1.125000,2\n"
            "2,-1,2026-01-08,09:40,2026-01-08,09:40,"
            "98.7500,100.7500,2.0000,1.0000,2026-01-08,09:41,102.2500,stop,"
            "-1.750000,-1.750000,0.125000,-1.625000,2\n"
            "3,1,2026-01-09,09:40,2026-01-09,09:40,"
            "101.2500,99.2500,2.0000,1.0000,2026-01-09,10:00,103.0000,"
            "eod_data,0.875000,0.875000,-0.125000,-0.625000,21\n",
        )

    def test_empty_trades_header_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "trades.csv")
            write_trades_csv([], path)
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        self.assertTrue(text.startswith("id,dir,signal_date"))
        self.assertEqual(text.count("\n"), 1)


def bars_csv_text(bars):
    lines = ["DateTime,Open,High,Low,Close,Volume"]
    for b in bars:
        lines.append(
            "%s %s,%s,%s,%s,%s,0" % (
                fmt_date(b.ymd), fmt_hhmm(b.minute),
                b.open, b.high, b.low, b.close,
            )
        )
    return "\n".join(lines) + "\n"


TEST_PARAMS_TEXT = (
    "ema_len = 2\nema_slope_bars = 1\nchannel_bars = 1\ner_len = 1\n"
    "er_min = 0.4\natr_len = 1\nnoise_days = 2\n"
)


class CliTest(unittest.TestCase):
    def test_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            bars_path = os.path.join(tmp, "bars.csv")
            cal_path = os.path.join(tmp, "cal.csv")
            params_path = os.path.join(tmp, "params.txt")
            out_path = os.path.join(tmp, "trades.csv")
            with open(bars_path, "w", encoding="utf-8") as handle:
                handle.write(bars_csv_text(scenario_a()))
            with open(cal_path, "w", encoding="utf-8") as handle:
                handle.write("date,type,note\n")
            with open(params_path, "w", encoding="utf-8") as handle:
                handle.write(TEST_PARAMS_TEXT)
            rc = main([
                "--bars", bars_path, "--calendar", cal_path,
                "--params", params_path, "--out", out_path,
            ])
            self.assertEqual(rc, 0)
            with open(out_path, encoding="utf-8") as handle:
                trades_text = handle.read()
            with open(out_path + ".summary.txt", encoding="utf-8") as handle:
                summary_text = handle.read()
        rows = trades_text.splitlines()
        self.assertEqual(len(rows), 2)
        self.assertEqual(
            rows[1],
            "1,1,2026-01-07,09:40,2026-01-07,09:40,"
            "101.2500,99.2500,2.0000,1.0000,2026-01-07,09:41,99.0000,stop,"
            "-1.125000,-1.125000,0.125000,-1.125000,2",
        )
        lines = summary_text.splitlines()
        self.assertEqual(lines[:12], [
            "tag=pyref",
            "symbol=synthetic",
            "first_date=2026-01-05",
            "last_date=2026-01-07",
            "m1_bars=1170",
            "sessions_full=2",
            "days_tradable=1",
            "trades=1",
            "net_r=-1.125000",
            "profit_factor=0.000000",
            "max_dd_r=1.125000",
            "win_rate=0.000000",
        ])
        params_lines = lines[12:-1]
        self.assertEqual(len(params_lines), len(PARAM_ORDER))
        self.assertEqual(
            [ln.split("=")[0] for ln in params_lines],
            ["param." + key for key in PARAM_ORDER],
        )
        by_key = dict(ln.split("=", 1) for ln in params_lines)
        self.assertEqual(by_key["param.ema_len"], "2")
        self.assertEqual(by_key["param.noise_days"], "2")
        self.assertEqual(by_key["param.rth_open"], "09:30")
        self.assertEqual(by_key["param.flat_time"], "15:55")
        self.assertEqual(by_key["param.trail_on"], "false")
        self.assertEqual(by_key["param.rearm_mode"], "donchian")
        self.assertEqual(by_key["param.tick_size"], "0.25")
        self.assertEqual(lines[-1], "done=1")

    def test_bad_input_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            bars_path = os.path.join(tmp, "bars.csv")
            cal_path = os.path.join(tmp, "cal.csv")
            bad_params = os.path.join(tmp, "bad.txt")
            out_path = os.path.join(tmp, "trades.csv")
            with open(bars_path, "w", encoding="utf-8") as handle:
                handle.write(bars_csv_text(scenario_a()))
            with open(cal_path, "w", encoding="utf-8") as handle:
                handle.write("date,type,note\n")
            with open(bad_params, "w", encoding="utf-8") as handle:
                handle.write("bogus_key = 1\n")
            self.assertEqual(
                main(["--bars", bars_path, "--calendar", cal_path,
                      "--params", bad_params, "--out", out_path]), 2)
            self.assertEqual(
                main(["--bars", os.path.join(tmp, "missing.csv"),
                      "--calendar", cal_path, "--params", bad_params,
                      "--out", out_path]), 2)


if __name__ == "__main__":
    unittest.main()
