#!/usr/bin/env python3
"""Drive NoiseTrend research runs inside Sierra Chart (SPEC section 18).

Research runs execute in Sierra Chart through the Backtest Harness job
protocol. This driver (standard library only) writes one job file per run::

    <sc_root>/Data/bt_harness_job.txt

and the harness answers with ``<job>.result`` lines (``OK ...`` / ``ERR ...``).
After a clean result the driver waits for the study's summary file
``<sc_root>/Data/noisetrend_<tag>.csv.summary.txt`` (``tag=<tag>`` and
``done=1``, newer than the job), then copies the trades CSV and the summary
to ``backtest/runs/noise_trend/<tag>/``.

Parameter keys are those of SPEC section 11; they map to the NoiseTrend
input indices of SPEC 14.2. Inputs 2 and 3 are the live-trading keys and are
never written by this driver.
"""

import argparse
import os
import re
import shutil
import sys
import time

STUDY_SHORT = "NT"
DEFAULT_SC_ROOT = "/home/user/SierraChart/wineprefix/drive_c/SierraChart"
WIN_DATA_DIR = r"C:\SierraChart\Data"
JOB_FILENAME = "bt_harness_job.txt"
LAUNCHER_RESULT_NAME = "noisetrend_launcher.result"
RESULT_SUFFIX = ".result"
RUNS_SUBDIR = os.path.join("runs", "noise_trend")

# Live-trading keys (SPEC 14.2 inputs 2 and 3). Never written. Ever.
FORBIDDEN_INPUTS = (2, 3)

TAG_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\-]*")

# key -> (input index, kind, section-11 default).
# kinds: int, float, bool, hhmm (HH:MM <-> HHMM int), rearm, direction, string.
PARAM_INPUTS = {
    "ema_len": (4, "int", 16),
    "ema_slope_bars": (5, "int", 3),
    "channel_bars": (6, "int", 8),
    "er_len": (7, "int", 20),
    "er_min": (8, "float", 0.40),
    "atr_len": (9, "int", 14),
    "noise_days": (10, "int", 14),
    "noise_mult": (11, "float", 1.0),
    "rth_open": (12, "hhmm", "09:30"),
    "cash_close": (13, "hhmm", "16:00"),
    "entry_start": (14, "hhmm", "09:40"),
    "entry_end": (15, "hhmm", "15:00"),
    "flat_time": (16, "hhmm", "15:55"),
    "stop_atr": (17, "float", 2.0),
    "trail_on": (18, "bool", False),
    "trail_atr": (19, "float", 3.5),
    "rearm_mode": (20, "rearm", "donchian"),
    "allow_long": (21, "bool", True),
    "allow_short": (22, "bool", True),
    "direction_mode": (23, "direction", "normal"),
    "random_seed": (24, "int", 1),
    "use_ema": (25, "bool", True),
    "use_er": (26, "bool", True),
    "use_noise": (27, "bool", True),
    "slippage_ticks": (28, "float", 1.0),
    "commission_per_side": (29, "float", 0.0),
    "max_entry_delay_sec": (34, "int", 60),
    "point_value": (38, "float", 20.0),
}

# Extra settable key that is not a section-11 parameter (input shipped default).
EXTRA_INPUTS = {
    "calendar_file": (35, "string",
                      WIN_DATA_DIR + "\\noise_trend_calendar.csv"),
}

# Fixed non-strategy inputs, always reset to these values.
FIXED_INPUTS = {
    0: ("int", 1),      # Enabled = Yes
    1: ("int", 2),      # Mode = Research
    30: ("int", 0),     # Sizing mode = fixed
    31: ("int", 1),     # Fixed quantity
    32: ("float", 200.0),  # Risk $ per trade
    33: ("int", 10),    # Max quantity
}

REARM_MODES = {"donchian": 0, "noise": 1, "off": 2}
DIRECTION_MODES = {"normal": 0, "random": 1}
BOOL_TRUE = {"true", "1", "yes", "on"}
BOOL_FALSE = {"false", "0", "no", "off"}


class HarnessError(RuntimeError):
    """The harness reported an error, or a wait timed out."""


def validate_tag(tag):
    if not TAG_RE.fullmatch(tag or ""):
        raise ValueError(
            "invalid run tag %r: use letters, digits, '_', '.', '-' (must not be empty)" % (tag,))
    return tag


def parse_bool(text):
    low = text.strip().lower()
    if low in BOOL_TRUE:
        return True
    if low in BOOL_FALSE:
        return False
    raise ValueError("invalid boolean %r (expected true/false)" % (text,))


def parse_hhmm(text):
    """Parse HH:MM (or a bare HHMM int) to the HHMM int the study expects."""
    s = text.strip()
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", s)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
    elif re.fullmatch(r"\d{3,4}", s):
        h, mi = int(s[:-2]), int(s[-2:])
    else:
        raise ValueError("invalid time %r (expected HH:MM)" % (text,))
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        raise ValueError("invalid time %r" % (text,))
    return h * 100 + mi


def parse_value(key, text):
    """Parse a --set value for parameter *key* to its Python value."""
    spec = PARAM_INPUTS.get(key)
    if spec is None and key not in EXTRA_INPUTS:
        known = sorted(list(PARAM_INPUTS) + list(EXTRA_INPUTS))
        raise ValueError("unknown parameter %r (known: %s)" % (key, ", ".join(known)))
    kind = (spec or EXTRA_INPUTS[key])[1]
    if kind == "int":
        try:
            return int(text.strip())
        except ValueError:
            raise ValueError("invalid int for %s: %r" % (key, text))
    if kind == "float":
        try:
            return float(text.strip())
        except ValueError:
            raise ValueError("invalid float for %s: %r" % (key, text))
    if kind == "bool":
        try:
            return parse_bool(text)
        except ValueError:
            raise ValueError("invalid boolean for %s: %r" % (key, text))
    if kind == "hhmm":
        return text.strip()  # canonicalised at encode time
    if kind == "rearm":
        low = text.strip().lower()
        if low not in REARM_MODES:
            raise ValueError("invalid rearm_mode %r (donchian|noise|off)" % (text,))
        return low
    if kind == "direction":
        low = text.strip().lower()
        if low not in DIRECTION_MODES:
            raise ValueError("invalid direction_mode %r (normal|random)" % (text,))
        return low
    return text  # string


def parse_set_arg(arg):
    if "=" not in arg:
        raise ValueError("--set expects key=value, got %r" % (arg,))
    key, text = arg.split("=", 1)
    key = key.strip()
    return key, parse_value(key, text)

def encode_input(kind, value):
    """Encode a Python param value to the study input payload (int/float/str)."""
    if kind in ("int",):
        return int(value)
    if kind == "bool":
        return 1 if value else 0
    if kind == "hhmm":
        return parse_hhmm(str(value)) if isinstance(value, str) else int(value)
    if kind == "rearm":
        return REARM_MODES[value] if isinstance(value, str) else int(value)
    if kind == "direction":
        return DIRECTION_MODES[value] if isinstance(value, str) else int(value)
    if kind == "float":
        return float(value)
    return str(value)


def fmt_float(value):
    return repr(float(value))


def default_params():
    """Section-11 defaults (plus calendar_file) as Python values."""
    out = {k: spec[2] for k, spec in PARAM_INPUTS.items()}
    out.update({k: spec[2] for k, spec in EXTRA_INPUTS.items()})
    return out


def build_set_lines(tag, overrides=None, out_win=None, calendar_win=None,
                    study=STUDY_SHORT):
    """SET lines for a run: every input reset to defaults, overrides applied.

    Covers inputs 0, 1 and 4..38 in index order; inputs 2 and 3 (live keys)
    are never written -- attempting to target them raises HarnessError.
    """
    validate_tag(tag)
    params = default_params()
    for key, value in (overrides or {}).items():
        if key in PARAM_INPUTS or key in EXTRA_INPUTS:
            params[key] = value
        else:
            known = sorted(list(PARAM_INPUTS) + list(EXTRA_INPUTS))
            raise ValueError("unknown parameter %r (known: %s)" % (key, ", ".join(known)))
    indexed = {}  # idx -> (verb, payload)
    for key, (idx, kind, _default) in list(PARAM_INPUTS.items()) + list(EXTRA_INPUTS.items()):
        if idx in FORBIDDEN_INPUTS:
            raise HarnessError("refusing to write live input %d" % idx)
        payload = encode_input(kind, params[key])
        verb = "SETSTRING" if kind == "string" else ("SETFLOAT" if kind == "float" else "SETINT")
        indexed[idx] = (verb, payload)
    for idx, (kind, value) in FIXED_INPUTS.items():
        verb = "SETFLOAT" if kind == "float" else "SETINT"
        indexed[idx] = (verb, encode_input(kind, value))
    if calendar_win is not None:
        params["calendar_file"] = calendar_win
    out_path = out_win or (WIN_DATA_DIR + "\\noisetrend_%s.csv" % tag)
    indexed[36] = ("SETSTRING", out_path)
    indexed[37] = ("SETSTRING", tag)
    lines = []
    for idx in sorted(indexed):
        if idx in FORBIDDEN_INPUTS:
            raise HarnessError("refusing to write live input %d" % idx)
        verb, payload = indexed[idx]
        if verb == "SETFLOAT":
            payload = fmt_float(payload)
        lines.append("%s %s %d %s" % (verb, study, idx, payload))
    return lines


def job_text(chart_no, tag, overrides=None, study=STUDY_SHORT,
             out_win=None, calendar_win=None):
    """Full harness job text for one run, ending with RECALC."""
    lines = ["USECHART %d" % int(chart_no), "RESOLVE %s" % study]
    lines.extend(build_set_lines(tag, overrides, out_win, calendar_win, study))
    lines.append("RECALC")
    return "\n".join(lines) + "\n"


def status_job_text():
    return "WHOAMI\nSCAN\n"


def launcher_chart(sc_root):
    """Read the research chart number from the launcher result file."""
    path = os.path.join(sc_root, "Data", LAUNCHER_RESULT_NAME)
    try:
        with open(path) as fh:
            text = fh.read()
    except OSError:
        raise HarnessError(
            "no --chart given and launcher result %r missing" % path)
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("chart="):
            try:
                return int(line.split("=", 1)[1])
            except ValueError:
                pass
    raise HarnessError("launcher result %r has no chart=<n> line" % path)


def resolve_chart(sc_root, chart_arg):
    if chart_arg is not None:
        return int(chart_arg)
    return launcher_chart(sc_root)


def wait_for_path(path, timeout_s, poll_s=1.0, what="file"):
    deadline = time.time() + timeout_s
    while True:
        if os.path.exists(path):
            return
        if time.time() >= deadline:
            raise HarnessError("timed out waiting for %s %r" % (what, path))
        time.sleep(min(poll_s, max(0.05, deadline - time.time())))


def read_result_lines(result_path):
    with open(result_path) as fh:
        return [ln.rstrip("\n") for ln in fh]


def result_errors(lines):
    return [ln for ln in lines if ln.startswith("ERR")]


def wait_for_result(job_path, timeout_s, poll_s=1.0):
    """Wait for <job>.result; raise HarnessError on any ERR line or timeout."""
    result_path = job_path + RESULT_SUFFIX
    wait_for_path(result_path, timeout_s, poll_s, "harness result")
    lines = read_result_lines(result_path)
    errs = result_errors(lines)
    if errs:
        raise HarnessError("harness errors: %s" % "; ".join(errs))
    if not any(ln.startswith("OK") for ln in lines):
        raise HarnessError("harness result %r has no OK line" % result_path)
    return lines


def parse_summary_text(text):
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if line and "=" in line and not line.startswith("#"):
            key, val = line.split("=", 1)
            out[key.strip()] = val.strip()
    return out


def wait_for_summary(summary_path, tag, job_mtime, timeout_s, poll_s=1.0):
    """Wait until the summary exists, matches *tag*, says done=1 and is newer than the job."""
    deadline = time.time() + timeout_s
    last = "missing"
    while True:
        if os.path.exists(summary_path):
            try:
                with open(summary_path) as fh:
                    data = parse_summary_text(fh.read())
            except OSError:
                data = {}
            mtime = os.path.getmtime(summary_path)
            if data.get("tag") != tag:
                last = "tag mismatch (want %r)" % tag
            elif data.get("done") != "1":
                last = "done != 1"
            elif not (mtime > job_mtime):
                last = "older than the job"
            else:
                return data
        if time.time() >= deadline:
            raise HarnessError(
                "timed out waiting for summary %r: %s" % (summary_path, last))
        time.sleep(min(poll_s, max(0.05, deadline - time.time())))

def run_tag_paths(sc_root, tag):
    base = os.path.join(sc_root, "Data", "noisetrend_%s.csv" % tag)
    return base, base + ".summary.txt"


def run_one(tag, overrides, sc_root, chart_no, runs_root, timeout_s=600.0,
            dry_run=False, study=STUDY_SHORT, out=None):
    """Execute one research run; return a small result dict."""
    out = out or sys.stdout
    text = job_text(chart_no, tag, overrides, study)
    if dry_run:
        out.write(text)
        return {"tag": tag, "dry_run": True}
    job_path = os.path.join(sc_root, "Data", JOB_FILENAME)
    try:
        os.remove(job_path + RESULT_SUFFIX)
    except OSError:
        pass
    with open(job_path, "w") as fh:
        fh.write(text)
    job_mtime = os.path.getmtime(job_path)
    wait_for_result(job_path, timeout_s)
    trades_path, summary_path = run_tag_paths(sc_root, tag)
    wait_for_summary(summary_path, tag, job_mtime, timeout_s)
    dest = os.path.join(runs_root, tag)
    os.makedirs(dest, exist_ok=True)
    shutil.copyfile(trades_path, os.path.join(dest, "trades.csv"))
    shutil.copyfile(summary_path, os.path.join(dest, "summary.txt"))
    out.write("run %s: copied to %s\n" % (tag, dest))
    return {"tag": tag, "dry_run": False, "dest": dest}


def do_status(sc_root, chart_no, timeout_s=600.0, dry_run=False, out=None):
    out = out or sys.stdout
    text = status_job_text()
    if dry_run:
        out.write(text)
        return {"dry_run": True}
    job_path = os.path.join(sc_root, "Data", JOB_FILENAME)
    with open(job_path, "w") as fh:
        fh.write(text)
    for line in wait_for_result(job_path, timeout_s):
        out.write(line + "\n")
    return {"dry_run": False}


# ---- Suites (SPEC section 18) ----

def suite_baseline():
    return [("baseline_v1", {}),
            ("baseline_v0", {"trail_on": True})]


def suite_ablations():
    runs = []
    for base, extra in (("v1", {"trail_on": False}), ("v0", {"trail_on": True})):
        variants = [
            ("noNoise", {"use_noise": False}),
            ("noER", {"use_er": False}),
            ("noEMA", {"use_ema": False}),
            ("noNoise_noER", {"use_noise": False, "use_er": False}),
        ]
        for suffix, var in variants:
            ov = dict(extra)
            ov.update(var)
            runs.append(("abl_%s_%s" % (base, suffix), ov))
    return runs


def suite_grid():
    runs = []
    for ch in (6, 8, 10, 12):
        for er in (0.30, 0.35, 0.40, 0.45, 0.50):
            for trail, trail_atr in (("Off", None), ("2.5", 2.5),
                                     ("3.5", 3.5), ("4.5", 4.5)):
                ov = {"channel_bars": ch, "er_min": er}
                if trail == "Off":
                    ov["trail_on"] = False
                else:
                    ov["trail_on"] = True
                    ov["trail_atr"] = trail_atr
                runs.append(("grid_ch%d_er%.2f_tr%s" % (ch, er, trail), ov))
    return runs


def suite_random():
    runs = []
    for base in ("v1", "v0"):
        for seed in range(1, 201):
            ov = {"direction_mode": "random", "random_seed": seed,
                  "trail_on": (base == "v0")}
            runs.append(("rand_%s_s%03d" % (base, seed), ov))
    return runs


def suite_costs():
    runs = []
    for base in ("v1", "v0"):
        for slip in (0, 1, 2, 4):
            for comm in (0.0, 2.50):
                ov = {"slippage_ticks": float(slip),
                      "commission_per_side": comm,
                      "trail_on": (base == "v0")}
                runs.append(("cost_%s_sl%g_co%g" % (base, slip, comm), ov))
    return runs


SUITES = {
    "baseline": suite_baseline,
    "ablations": suite_ablations,
    "grid": suite_grid,
    "random": suite_random,
    "costs": suite_costs,
}


def run_suite(name, sc_root, chart_no, runs_root, timeout_s=600.0,
              dry_run=False, limit=None, resume=False, out=None):
    out = out or sys.stdout
    runs = SUITES[name]()
    if limit is not None:
        runs = runs[:int(limit)]
    results = []
    for tag, ov in runs:
        if resume and not dry_run:
            dest = os.path.join(runs_root, tag)
            if (os.path.isfile(os.path.join(dest, "trades.csv"))
                    and os.path.isfile(os.path.join(dest, "summary.txt"))):
                out.write("run %s: skipped (already present)\n" % tag)
                results.append({"tag": tag, "skipped": True})
                continue
        results.append(run_one(tag, ov, sc_root, chart_no, runs_root,
                               timeout_s, dry_run, out=out))
    return results


def default_runs_root():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, RUNS_SUBDIR)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Drive NoiseTrend Sierra Chart research runs (SPEC 18).")
    ap.add_argument("--sc-root", default=DEFAULT_SC_ROOT)
    ap.add_argument("--chart", type=int, default=None,
                    help="research chart number (default: launcher result file)")
    ap.add_argument("--timeout", type=float, default=600.0)
    ap.add_argument("--dry-run", action="store_true",
                    help="print the job text without writing it")
    ap.add_argument("--runs-dir", default=None)
    # Shared options accepted both before and after the subcommand. The
    # subparser copies use SUPPRESS defaults so values given before the
    # subcommand stand unless overridden after it.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--sc-root", default=argparse.SUPPRESS)
    common.add_argument("--chart", type=int, default=argparse.SUPPRESS)
    common.add_argument("--timeout", type=float, default=argparse.SUPPRESS)
    common.add_argument("--dry-run", action="store_true",
                        default=argparse.SUPPRESS)
    common.add_argument("--runs-dir", default=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", parents=[common],
                   help="WHOAMI+SCAN the harness")
    p_run = sub.add_parser("run", parents=[common], help="execute one run")
    p_run.add_argument("--tag", required=True)
    p_run.add_argument("--set", action="append", default=[],
                       help="key=value overrides (repeatable)")
    p_suite = sub.add_parser("suite", parents=[common],
                             help="execute a predefined suite")
    p_suite.add_argument("suite", choices=sorted(SUITES))
    p_suite.add_argument("--limit", type=int, default=None)
    p_suite.add_argument("--resume", action="store_true")
    args = ap.parse_args(argv)
    runs_root = args.runs_dir or default_runs_root()
    try:
        chart_no = resolve_chart(args.sc_root, args.chart)
    except HarnessError as exc:
        if not args.dry_run:
            raise
        sys.stderr.write("warning: %s; dry-run uses chart 0\n" % exc)
        chart_no = 0
    if args.cmd == "status":
        do_status(args.sc_root, chart_no, args.timeout, args.dry_run)
    elif args.cmd == "run":
        overrides = {}
        for item in args.set:
            key, value = parse_set_arg(item)
            overrides[key] = value
        run_one(args.tag, overrides, args.sc_root, chart_no, runs_root,
                args.timeout, args.dry_run)
    elif args.cmd == "suite":
        run_suite(args.suite, args.sc_root, chart_no, runs_root,
                  args.timeout, args.dry_run, args.limit, args.resume)


if __name__ == "__main__":
    main()
