"""Tests for noise_trend_report.py and noise_trend_sc.py (DAW-172, SPEC 18).

All fixtures are hand-made or live in temp dirs: no Sierra install, no real
market data. Run from backtest/ as:
  python3 -m unittest discover -s tests -v
"""

import contextlib
import csv
import datetime
import io
import math
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import noise_trend_report as rep
import noise_trend_sc as sc

HEADER = ("id,dir,signal_date,signal_time,entry_date,entry_time,entry,"
          "stop_init,dist,atr,exit_date,exit_time,exit,reason,r_gross,"
          "r_net,mfe_r,mae_r,bars_m1")


def trade_row(i, r_net, signal_date="2021-03-04", exit_date="2021-03-04",
              r_gross=None, reason="stop", direction=1):
    if r_gross is None:
        r_gross = r_net
    return ("%d,%d,%s,10:05,%s,10:06,100.0000,99.0000,50.0000,25.0000,"
            "%s,10:20,101.0000,%s,%.4f,%.6f,%.4f,%.4f,15"
            % (i, direction, signal_date, signal_date, exit_date, reason,
               r_gross, r_net, max(r_gross, 0.0), min(r_gross, 0.0)))


def write_trades_csv(path, rows):
    with open(path, "w", newline="") as fh:
        fh.write(HEADER + "\n")
        fh.write("\n".join(rows) + "\n")


def load_from_rows(rows):
    tmp = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False)
    try:
        tmp.write(HEADER + "\n" + "\n".join(rows) + "\n")
        tmp.close()
        return rep.load_trades(tmp.name)
    finally:
        os.unlink(tmp.name)


class TestMetrics(unittest.TestCase):
    def test_profit_factor_basic(self):
        trades = load_from_rows([trade_row(1, 4.0), trade_row(2, 2.0),
                                 trade_row(3, -2.0), trade_row(4, -2.0)])
        m = rep.compute_metrics(trades)
        self.assertEqual(m["n"], 4)
        self.assertAlmostEqual(m["net_r"], 2.0)
        self.assertAlmostEqual(m["profit_factor"], 1.5)
        self.assertFalse(m["pf_inf"])

    def test_profit_factor_no_losses_is_inf(self):
        trades = load_from_rows([trade_row(1, 1.5), trade_row(2, 0.5)])
        m = rep.compute_metrics(trades)
        self.assertTrue(m["pf_inf"])
        self.assertTrue(math.isinf(m["profit_factor"]))
        self.assertEqual(m["win_rate"], 1.0)
        self.assertEqual(m["avg_loss"], 0.0)

    def test_max_drawdown(self):
        trades = load_from_rows([trade_row(1, 2.0), trade_row(2, -3.0),
                                 trade_row(3, 1.0)])
        m = rep.compute_metrics(trades)
        # equity: 2, -1, 0 -> peak 2, trough -1 -> DD 3
        self.assertAlmostEqual(m["max_dd_r"], 3.0)
        self.assertAlmostEqual(m["net_r"], 0.0)

    def test_losing_streak(self):
        nets = [1.0, -1.0, -2.0, 1.0, -1.0, -1.0, -1.0, 2.0]
        trades = load_from_rows([trade_row(i + 1, v) for i, v in enumerate(nets)])
        m = rep.compute_metrics(trades)
        self.assertEqual(m["losing_streak"], 3)
        self.assertAlmostEqual(m["win_rate"], 3 / 8)

    def test_equity_high_gap_days(self):
        # equity: start 0 (day 1); +5 day 1 -> high; -5 day 2..; +6 day 12 -> high.
        trades = load_from_rows([
            trade_row(1, 5.0, "2021-01-04", "2021-01-04"),
            trade_row(2, -5.0, "2021-01-05", "2021-01-05"),
            trade_row(3, 6.0, "2021-01-15", "2021-01-15"),
        ])
        m = rep.compute_metrics(trades)
        self.assertEqual(m["equity_high_gap_days"], 11)

    def test_top5_removal(self):
        nets = [1.0] * 19 + [100.0]
        trades = load_from_rows([trade_row(i + 1, v) for i, v in enumerate(nets)])
        m = rep.compute_metrics(trades)
        self.assertAlmostEqual(m["net_r"], 119.0)
        # ceil(5% of 20) = 1 trade removed
        self.assertAlmostEqual(m["net_r_no_top5"], 19.0)

    def test_period_split(self):
        trades = load_from_rows([
            trade_row(1, 1.0, "2021-06-01", "2021-06-01"),
            trade_row(2, 2.0, "2024-06-01", "2024-06-01"),
            trade_row(3, 4.0, "2026-02-01", "2026-02-01"),
        ])
        periods = rep.period_metrics(trades)
        self.assertEqual(sorted(periods), ["2020-2023", "2024-2025", "2026"])
        self.assertAlmostEqual(periods["2020-2023"]["net_r"], 1.0)
        self.assertAlmostEqual(periods["2024-2025"]["net_r"], 2.0)
        self.assertAlmostEqual(periods["2026"]["net_r"], 4.0)
        years = rep.year_metrics(trades)
        self.assertEqual(sorted(years), [2021, 2024, 2026])

    def test_empty_trades(self):
        m = rep.compute_metrics([])
        self.assertEqual(m["n"], 0)
        self.assertEqual(m["net_r"], 0.0)
        self.assertEqual(m["losing_streak"], 0)

class TestBootstrap(unittest.TestCase):
    def _weekly_trades(self):
        # 8 trades across 4 distinct ISO weeks of 2021.
        dates = ["2021-01-04", "2021-01-05", "2021-01-11", "2021-01-12",
                 "2021-01-18", "2021-01-19", "2021-01-25", "2021-01-26"]
        nets = [1.0, -0.5, 2.0, -1.0, 0.5, 1.5, -2.0, 3.0]
        return load_from_rows(
            [trade_row(i + 1, v, d, d) for i, (v, d) in enumerate(zip(nets, dates))])

    def test_deterministic(self):
        trades = self._weekly_trades()
        first = rep.weekly_bootstrap(trades)
        second = rep.weekly_bootstrap(trades)
        self.assertEqual(first, second)
        lo, hi = first
        self.assertLessEqual(lo, hi)

    def test_empty(self):
        self.assertEqual(rep.weekly_bootstrap([]), (0.0, 0.0))


class TestJobText(unittest.TestCase):
    def test_run_job_sets_all_inputs_never_live_keys(self):
        text = sc.job_text(3, "x", {}, study="NT")
        lines = text.splitlines()
        self.assertEqual(lines[0], "USECHART 3")
        self.assertEqual(lines[1], "RESOLVE NT")
        self.assertEqual(lines[-1], "RECALC")
        set_lines = [ln for ln in lines if ln.startswith("SET")]
        idxs = sorted(int(ln.split()[2]) for ln in set_lines)
        self.assertEqual(idxs, [0, 1] + list(range(4, 39)))
        for ln in set_lines:
            parts = ln.split()
            self.assertNotIn(int(parts[2]), sc.FORBIDDEN_INPUTS)
        # Exact lines for representative inputs.
        self.assertIn("SETINT NT 0 1", set_lines)
        self.assertIn("SETINT NT 1 2", set_lines)
        self.assertIn("SETINT NT 4 16", set_lines)
        self.assertIn("SETFLOAT NT 8 0.4", set_lines)
        self.assertIn("SETINT NT 12 930", set_lines)
        self.assertIn("SETINT NT 18 0", set_lines)
        self.assertIn("SETSTRING NT 36 C:\\SierraChart\\Data\\noisetrend_x.csv",
                      set_lines)
        self.assertIn("SETSTRING NT 37 x", set_lines)
        self.assertIn("SETFLOAT NT 38 20.0", set_lines)

    def test_overrides_and_defaults_reset(self):
        # With only channel_bars overridden, every other input still resets
        # to its section-11 default -- runs never inherit state.
        text = sc.job_text(7, "grid_ch6_er0.30_trOff",
                            {"channel_bars": 6, "er_min": 0.30,
                             "trail_on": True, "trail_atr": 2.5,
                             "rearm_mode": "noise",
                             "direction_mode": "random", "random_seed": 17},
                            study="NT")
        set_lines = text.splitlines()
        self.assertIn("SETINT NT 6 6", set_lines)
        self.assertIn("SETFLOAT NT 8 0.3", set_lines)
        self.assertIn("SETINT NT 4 16", set_lines)   # ema_len default
        self.assertIn("SETINT NT 7 20", set_lines)   # er_len default
        self.assertIn("SETINT NT 18 1", set_lines)   # trail_on override
        self.assertIn("SETFLOAT NT 19 2.5", set_lines)
        self.assertIn("SETINT NT 20 1", set_lines)   # rearm noise
        self.assertIn("SETINT NT 23 1", set_lines)   # direction random
        self.assertIn("SETINT NT 24 17", set_lines)
        self.assertIn("SETINT NT 25 1", set_lines)   # use_ema default
        self.assertIn("SETINT NT 1 2", set_lines)     # mode research reset

    def test_hhmm_bool_encoding(self):
        text = sc.job_text(3, "t1", {"rth_open": "09:30", "allow_long": False,
                                      "rearm_mode": "off",
                                      "direction_mode": "normal"})
        self.assertIn("SETINT NT 12 930", text.splitlines())
        self.assertIn("SETINT NT 21 0", text.splitlines())
        self.assertIn("SETINT NT 20 2", text.splitlines())
        self.assertIn("SETINT NT 23 0", text.splitlines())

    def test_invalid_tag_rejected(self):
        with self.assertRaises(ValueError):
            sc.job_text(3, "bad tag!")
        with self.assertRaises(ValueError):
            sc.job_text(3, "../evil")

    def test_unknown_param_rejected(self):
        with self.assertRaises(ValueError):
            sc.job_text(3, "t1", {"input2": 1})

    def test_suite_tags_deterministic(self):
        grid = sc.suite_grid()
        self.assertEqual(len(grid), 80)
        tags = [t for t, _ in grid]
        self.assertIn("grid_ch8_er0.40_trOff", tags)
        self.assertEqual(len(set(tags)), 80)
        self.assertEqual(sc.suite_grid(), grid)  # deterministic
        rnd = sc.suite_random()
        self.assertEqual(len(rnd), 400)
        self.assertIn(("rand_v1_s017",
                       {"direction_mode": "random", "random_seed": 17,
                        "trail_on": False}), rnd)
        costs = sc.suite_costs()
        self.assertEqual(len(costs), 16)
        self.assertEqual(len(sc.suite_baseline()), 2)
        self.assertEqual(len(sc.suite_ablations()), 8)


class TestMainDryRun(unittest.TestCase):
    def _run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            sc.main(argv)
        return out.getvalue()

    def test_main_run_dry_run_after_subcommand(self):
        # Acceptance form: shared options AFTER the subcommand, no chart
        # and no launcher file -> placeholder chart, never needs Sierra.
        text = self._run_main(["run", "--tag", "x", "--dry-run"])
        lines = text.splitlines()
        self.assertTrue(lines[0].startswith("USECHART "))
        self.assertEqual(lines[-1], "RECALC")
        self.assertTrue(text.endswith("RECALC\n"))
        self.assertNotIn(" NT 2 ", text)
        self.assertNotIn(" NT 3 ", text)
        set_lines = [ln for ln in lines if ln.startswith("SET")]
        idxs = sorted(int(ln.split()[2]) for ln in set_lines)
        self.assertEqual(idxs, [0, 1] + list(range(4, 39)))

    def test_main_dry_run_before_subcommand_with_chart(self):
        text = self._run_main(["--dry-run", "--chart", "3",
                               "run", "--tag", "x"])
        lines = text.splitlines()
        self.assertEqual(lines[0], "USECHART 3")
        self.assertEqual(lines[-1], "RECALC")
        self.assertNotIn(" NT 2 ", text)
        self.assertNotIn(" NT 3 ", text)


class TestHarnessWait(unittest.TestCase):
    def _sc_root(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.makedirs(os.path.join(tmp.name, "Data"))
        return tmp.name

    def _write(self, path, text):
        with open(path, "w") as fh:
            fh.write(text)

    def test_result_and_summary_flow(self):
        sc_root = self._sc_root()
        job_path = os.path.join(sc_root, "Data", sc.JOB_FILENAME)
        self._write(job_path, "USECHART 3\nRECALC\n")
        # Simulate the harness answering ...
        self._write(job_path + sc.RESULT_SUFFIX, "OK whoami harness-1\nOK recalc\n")
        lines = sc.wait_for_result(job_path, timeout_s=5.0)
        self.assertTrue(any(ln.startswith("OK") for ln in lines))
        # ... and the study writing its summary afterwards.
        summary_path = os.path.join(sc_root, "Data", "noisetrend_t9.csv.summary.txt")
        self._write(summary_path,
                    "tag=t9\nsymbol=NQ\ntrades=3\nnet_r=1.5\ndone=1\n")
        data = sc.wait_for_summary(summary_path, "t9",
                                    os.path.getmtime(job_path), timeout_s=5.0)
        self.assertEqual(data["tag"], "t9")
        self.assertEqual(data["done"], "1")

    def test_err_result_raises(self):
        sc_root = self._sc_root()
        job_path = os.path.join(sc_root, "Data", sc.JOB_FILENAME)
        self._write(job_path, "USECHART 3\nRECALC\n")
        self._write(job_path + sc.RESULT_SUFFIX, "OK whoami\nERR bad input 4\n")
        with self.assertRaises(sc.HarnessError):
            sc.wait_for_result(job_path, timeout_s=5.0)

    def test_stale_summary_rejected(self):
        sc_root = self._sc_root()
        job_path = os.path.join(sc_root, "Data", sc.JOB_FILENAME)
        summary_path = os.path.join(sc_root, "Data", "noisetrend_old.csv.summary.txt")
        # Summary from an older run exists BEFORE the new job is written.
        self._write(summary_path, "tag=old\ndone=1\n")
        self._write(job_path, "USECHART 3\nRECALC\n")
        with self.assertRaises(sc.HarnessError):
            sc.wait_for_summary(summary_path, "old",
                                os.path.getmtime(job_path), timeout_s=0.5)


if __name__ == "__main__":
    unittest.main()
