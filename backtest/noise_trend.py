"""NoiseTrend Python reference simulator.

Implements SPEC (docs/noise-trend/SPEC.md) sections 6-10 and 12.1-12.5
independently from that document. Standard library only.

Public API: load_params, parse_params_text, load_calendar, load_m1_csv,
simulate, write_trades_csv, summarize, plus a CLI.
"""

import argparse
import csv
import re
import sys
from dataclasses import dataclass

MASK64 = (1 << 64) - 1


class SplitMix64:
    """splitmix64 PRNG (spec 9.5)."""

    def __init__(self, seed):
        self.state = seed & MASK64

    def next(self):
        self.state = (self.state + 0x9E3779B97F4A7C15) & MASK64
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
        return (z ^ (z >> 31)) & MASK64


def splitmix64_step(state):
    """One splitmix64 draw: returns (value, new_state)."""
    rng = SplitMix64(state)
    value = rng.next()
    return value, rng.state


@dataclass
class Params:
    # Order matches SPEC section 11.
    ema_len: int = 16
    ema_slope_bars: int = 3
    channel_bars: int = 8
    er_len: int = 20
    atr_len: int = 14
    noise_days: int = 14
    er_min: float = 0.40
    noise_mult: float = 1.0
    rth_open: int = 570
    cash_close: int = 960
    entry_start: int = 580
    entry_end: int = 900
    flat_time: int = 955
    stop_atr: float = 2.0
    trail_on: bool = False
    trail_atr: float = 3.5
    rearm_mode: str = "donchian"
    allow_long: bool = True
    allow_short: bool = True
    direction_mode: str = "normal"
    random_seed: int = 1
    use_ema: bool = True
    use_er: bool = True
    use_noise: bool = True
    slippage_ticks: float = 1.0
    tick_size: float = 0.25
    point_value: float = 20.0
    commission_per_side: float = 0.0
    max_entry_delay_sec: int = 60


PARAM_ORDER = [
    "ema_len", "ema_slope_bars", "channel_bars", "er_len", "er_min",
    "atr_len", "noise_days", "noise_mult", "rth_open", "cash_close",
    "entry_start", "entry_end", "flat_time", "stop_atr", "trail_on",
    "trail_atr", "rearm_mode", "allow_long", "allow_short",
    "direction_mode", "random_seed", "use_ema", "use_er", "use_noise",
    "slippage_ticks", "tick_size", "point_value", "commission_per_side",
    "max_entry_delay_sec",
]

_INT_KEYS = {
    "ema_len", "ema_slope_bars", "channel_bars", "er_len", "atr_len",
    "noise_days", "random_seed", "max_entry_delay_sec",
}
_FLOAT_KEYS = {
    "er_min", "noise_mult", "stop_atr", "trail_atr", "slippage_ticks",
    "tick_size", "point_value", "commission_per_side",
}
_BOOL_KEYS = {
    "trail_on", "allow_long", "allow_short", "use_ema", "use_er",
    "use_noise",
}
_TIME_KEYS = {"rth_open", "cash_close", "entry_start", "entry_end", "flat_time"}

_INT_RE = re.compile(r"^[+-]?\d+$")
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{1,2})$")


def _parse_int(key, value):
    if not _INT_RE.match(value):
        raise ValueError("bad int for %s: %r" % (key, value))
    return int(value)


def _parse_float(key, value):
    try:
        return float(value)
    except ValueError:
        raise ValueError("bad float for %s: %r" % (key, value))


def _parse_bool(key, value):
    if value == "true":
        return True
    if value == "false":
        return False
    raise ValueError("bad bool for %s: %r (want true/false)" % (key, value))


def _parse_time(key, value):
    m = _TIME_RE.match(value)
    if not m:
        raise ValueError("bad time for %s: %r (want HH:MM)" % (key, value))
    hh, mm = int(m.group(1)), int(m.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise ValueError("bad time for %s: %r (want HH:MM)" % (key, value))
    return hh * 60 + mm


def _parse_key(key, value):
    if key in _INT_KEYS:
        return _parse_int(key, value)
    if key in _FLOAT_KEYS:
        return _parse_float(key, value)
    if key in _BOOL_KEYS:
        return _parse_bool(key, value)
    if key in _TIME_KEYS:
        return _parse_time(key, value)
    if key == "rearm_mode":
        if value not in ("donchian", "noise", "off"):
            raise ValueError("bad rearm_mode: %r" % (value,))
        return value
    if key == "direction_mode":
        if value not in ("normal", "random"):
            raise ValueError("bad direction_mode: %r" % (value,))
        return value
    raise ValueError("unknown param key: %r" % (key,))


def parse_params_text(text):
    """Parse a 12.2 param file body. Unknown key or bad value -> ValueError."""
    p = Params()
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if "=" not in line:
            raise ValueError("line %d: expected key = value" % lineno)
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        setattr(p, key, _parse_key(key, value))
    return p


def load_params(path):
    with open(path, "r", encoding="utf-8") as f:
        return parse_params_text(f.read())

_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_CAL_TYPES = {"holiday", "early_close", "closed"}


def parse_ymd(text):
    m = _DATE_RE.match(text)
    if not m:
        raise ValueError("bad date: %r (want YYYY-MM-DD)" % (text,))
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= mo <= 12 and 1 <= d <= 31):
        raise ValueError("bad date: %r" % (text,))
    return y * 10000 + mo * 100 + d


def fmt_date(ymd):
    return "%04d-%02d-%02d" % (ymd // 10000, (ymd // 100) % 100, ymd % 100)


def fmt_hhmm(minute):
    return "%02d:%02d" % (minute // 60, minute % 60)


def load_calendar(path):
    """Load a 12.3 calendar CSV. Returns a set of excluded YYYYMMDD ints."""
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    lines = [ln.strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    if not lines or lines[0] != "date,type,note":
        raise ValueError("bad calendar header (want date,type,note)")
    out = set()
    for lineno, row in enumerate(lines[1:], 2):
        parts = row.split(",", 2)
        if len(parts) < 2:
            raise ValueError("line %d: bad calendar row" % lineno)
        ymd = parse_ymd(parts[0].strip())
        if parts[1].strip() not in _CAL_TYPES:
            raise ValueError("line %d: bad calendar type" % lineno)
        out.add(ymd)
    return out


@dataclass
class M1Bar:
    ymd: int
    minute: int  # NY start minute of day
    open: float
    high: float
    low: float
    close: float


def _parse_hhmm(text, what):
    m = _TIME_RE.match(text)
    if not m:
        raise ValueError("bad %s: %r" % (what, text))
    hh, mm = int(m.group(1)), int(m.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise ValueError("bad %s: %r" % (what, text))
    return hh * 60 + mm


def load_m1_csv(path):
    """Load a 12.1 M1 CSV. Returns a list of M1Bar in file order."""
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        rows = [r for r in reader]
    rows = [r for r in rows if r and any(c.strip() for c in r)]
    if not rows:
        raise ValueError("empty M1 file")
    if [c.strip() for c in rows[0]] != [
            "DateTime", "Open", "High", "Low", "Close", "Volume"]:
        raise ValueError("bad M1 header")
    bars = []
    prev_stamp = None
    for lineno, r in enumerate(rows[1:], 2):
        if len(r) < 6:
            raise ValueError("line %d: short M1 row" % lineno)
        stamp = r[0].strip().split(" ")
        if len(stamp) != 2:
            raise ValueError("line %d: bad DateTime" % lineno)
        ymd = parse_ymd(stamp[0])
        minute = _parse_hhmm(stamp[1], "time")
        try:
            o, h, l, c = (float(r[1]), float(r[2]), float(r[3]),
                           float(r[4]))
        except ValueError:
            raise ValueError("line %d: bad M1 price" % lineno)
        stamp = (ymd, minute)
        if prev_stamp is not None and stamp <= prev_stamp:
            raise ValueError("line %d: bars not in ascending order" % lineno)
        prev_stamp = stamp
        bars.append(M1Bar(ymd, minute, o, h, l, c))
    return bars


@dataclass
class Trade:
    id: int = 0
    dir: int = 0
    signal_ymd: int = 0
    signal_minute: int = 0  # tau
    entry_ymd: int = 0
    entry_minute: int = 0
    entry: float = 0.0
    stop_init: float = 0.0
    dist: float = 0.0
    atr: float = 0.0
    exit_ymd: int = 0
    exit_minute: int = 0
    exit: float = 0.0
    reason: str = ""
    r_gross: float = 0.0
    r_net: float = 0.0
    mfe_r: float = 0.0
    mae_r: float = 0.0
    bars_m1: int = 0


# --- Indicator helpers (spec section 7, sums oldest first) ---

def ema_alpha(ema_len):
    return 2.0 / (ema_len + 1)


def ema_step(prev_ema, close, alpha):
    if prev_ema is None:
        return close
    return prev_ema + alpha * (close - prev_ema)


def channel_at(highs, lows, i, n):
    """(max H[i-n..i-1], min L[i-n..i-1]); signal bar excluded."""
    ch = highs[i - n]
    for k in range(i - n + 1, i):
        if highs[k] > ch:
            ch = highs[k]
    cl = lows[i - n]
    for k in range(i - n + 1, i):
        if lows[k] < cl:
            cl = lows[k]
    return ch, cl


def efficiency_ratio(closes, i, n):
    num = abs(closes[i] - closes[i - n])
    den = 0.0
    for k in range(i - n + 1, i + 1):
        den += abs(closes[k] - closes[k - 1])
    if den == 0:
        return 0.0
    return num / den


def true_range_at(highs, lows, closes, i):
    if i == 0:
        return highs[0] - lows[0]
    return max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]),
               abs(lows[i] - closes[i - 1]))


def atr_at(trs, i, m):
    s = 0.0
    for k in range(max(0, i - m + 1), i + 1):
        s += trs[k]
    return s / m


def noise_band(o_today, p_prev, m, noise_mult):
    """(U, L) from spec 8.5 using the exact written expression forms."""
    mx = o_today if o_today >= p_prev else p_prev
    mn = p_prev if o_today >= p_prev else o_today
    t = noise_mult * m
    return mx * (1.0 + t), mn * (1.0 - t)

@dataclass
class M5Eval:
    ymd: int = 0
    start: int = 0
    slot: int = -1  # -1 outside RTH
    open: float = 0.0
    high: float = 0.0
    low: float = 0.0
    close: float = 0.0
    complete: bool = False
    valid: bool = False
    day_tradable: bool = False
    in_window: bool = False
    ema: float = 0.0
    ema_ref: float = 0.0
    ch_high: float = 0.0
    ch_low: float = 0.0
    er: float = 0.0
    atr: float = 0.0
    upper: float = 0.0
    lower: float = 0.0
    long_setup: bool = False
    short_setup: bool = False
    long_raw: bool = False
    short_raw: bool = False
    new_date: bool = False


class _Engine:
    """Full research simulator: M5 aggregation, sessions, signals, fills."""

    def __init__(self, params, calendar):
        self.p = params
        self.cal = calendar
        self.n_slots = (params.cash_close - params.rth_open) // 5
        self.alpha = ema_alpha(params.ema_len)
        self._pend = None
        self._H = []
        self._L = []
        self._C = []
        self._TR = []
        self._ema = 0.0
        self._emas = []
        self.evals = []
        self._slots = {}
        self._finalized = set()
        self._full = []  # [(ymd, O, [closes])] in date order
        self._prev_eval_ymd = None
        self.tradable_dates = set()
        self.armed = True
        self._rng = SplitMix64(params.random_seed)
        self.pos = None
        self._pending_entry = None
        self.trades = []
        self.last_evals = []
        self._last_ymd = None
        self._last_minute = None
        self._last_close = 0.0

    def slot_of(self, start):
        if (self.p.rth_open <= start < self.p.cash_close
                and (start - self.p.rth_open) % 5 == 0):
            return (start - self.p.rth_open) // 5
        return -1

    def tau_in_window(self, start):
        tau = start + 5
        return (self.p.entry_start <= tau < self.p.entry_end
                and tau < self.p.flat_time)

    def _finalize(self, ymd):
        if ymd in self._finalized:
            return
        self._finalized.add(ymd)
        if ymd in self.cal:
            return
        data = self._slots.get(ymd, {})
        closes = []
        for s in range(self.n_slots):
            rec = data.get(s)
            if rec is None or not rec[2]:
                return
            closes.append(rec[1])
        self._full.append((ymd, data[0][0], closes))

    def _hist(self):
        if len(self._full) < self.p.noise_days:
            return []
        return self._full[len(self._full) - self.p.noise_days:]

    def _day_tradable(self, ymd):
        if ymd in self.cal:
            return False
        if len(self._full) < self.p.noise_days or not self._full:
            return False
        data = self._slots.get(ymd, {})
        if 0 not in data:
            return False
        return True

    def _band(self, ymd, slot):
        hist = self._hist()
        o = self._slots[ymd][0][0]
        p_prev = self._full[-1][2][self.n_slots - 1]
        m = 0.0
        for (_hymd, ho, hcloses) in hist:
            m += abs(hcloses[slot] / ho - 1)
        m = m / self.p.noise_days
        return noise_band(o, p_prev, m, self.p.noise_mult)

    def _close_eval(self, pend):
        p = self.p
        e = M5Eval(
            ymd=pend["ymd"], start=pend["start"], open=pend["open"],
            high=pend["high"], low=pend["low"], close=pend["close"],
            complete=(pend["count"] == 5))
        e.slot = self.slot_of(e.start)
        e.in_window = (e.slot >= 0 and self.tau_in_window(e.start))
        self._H.append(e.high)
        self._L.append(e.low)
        self._C.append(e.close)
        i = len(self._C) - 1
        if i == 0:
            self._ema = e.close
        else:
            self._ema = ema_step(self._ema, e.close, self.alpha)
        e.ema = self._ema
        self._emas.append(self._ema)
        vmax = max(p.channel_bars, p.er_len, p.atr_len, p.ema_slope_bars)
        e.valid = i >= vmax
        if i >= p.channel_bars:
            e.ch_high, e.ch_low = channel_at(self._H, self._L, i,
                                             p.channel_bars)
        if i >= p.er_len:
            e.er = efficiency_ratio(self._C, i, p.er_len)
        self._TR.append(true_range_at(self._H, self._L, self._C, i))
        e.atr = atr_at(self._TR, i, p.atr_len)
        if i >= p.ema_slope_bars:
            e.ema_ref = self._emas[i - p.ema_slope_bars]
        # (1) session roll and new-date arming (9.6).
        if self._prev_eval_ymd is None:
            self._prev_eval_ymd = e.ymd
        elif e.ymd != self._prev_eval_ymd:
            self._finalize(self._prev_eval_ymd)
            self._prev_eval_ymd = e.ymd
            self.armed = True
            e.new_date = True
        if e.slot >= 0:
            self._slots.setdefault(e.ymd, {})[e.slot] = (
                e.open, e.close, e.complete)
        e.day_tradable = self._day_tradable(e.ymd)
        if e.day_tradable:
            self.tradable_dates.add(e.ymd)
        if e.day_tradable and e.slot >= 0:
            e.upper, e.lower = self._band(e.ymd, e.slot)
        # (2) trailing-stop update if in a position (10.2).
        if self.pos is not None:
            self._trail(e)
        # (3) re-arm check if flat.
        elif self._rearm_ok(e):
            self.armed = True
        # (4) entry check.
        if self.pos is None:
            self._entry(e, i)
        self.evals.append(e)
        return e

    def _rearm_ok(self, e):
        mode = self.p.rearm_mode
        if mode == "off":
            return False
        if mode == "donchian":
            return (e.valid and e.ch_low <= e.close <= e.ch_high)
        return (e.day_tradable and e.slot >= 0
                and e.lower <= e.close <= e.upper)

    def _setups(self, e):
        p = self.p
        if p.use_ema:
            long_ema = e.close > e.ema and e.ema > e.ema_ref
            short_ema = e.close < e.ema and e.ema < e.ema_ref
        else:
            long_ema, short_ema = True, True
        long_ch = e.close > e.ch_high
        short_ch = e.close < e.ch_low
        long_er = (e.er > p.er_min) if p.use_er else True
        short_er = long_er
        if p.use_noise:
            long_n = e.close > e.upper
            short_n = e.close < e.lower
        else:
            long_n, short_n = True, True
        long_raw = long_ema and long_ch and long_er and long_n
        short_raw = short_ema and short_ch and short_er and short_n
        return long_raw, short_raw

    def _entry(self, e, i):
        p = self.p
        e.long_raw, e.short_raw = self._setups(e)
        e.long_setup = e.long_raw and p.allow_long
        e.short_setup = e.short_raw and p.allow_short
        if e.slot < 0 or not e.in_window:
            return
        if not (e.day_tradable and e.complete and e.valid):
            return
        if not self.armed:
            return
        if p.direction_mode == "random":
            if not (e.long_raw or e.short_raw):
                return
            direction = 1 if (self._rng.next() & 1) == 1 else -1
            if direction == 1 and not p.allow_long:
                return
            if direction == -1 and not p.allow_short:
                return
        else:
            if e.long_setup:
                direction = 1
            elif e.short_setup:
                direction = -1
            else:
                return
        dist = p.stop_atr * e.atr
        if dist <= 0:
            return
        self._pending_entry = {
            "ymd": e.ymd, "tau": e.start + 5, "dir": direction,
            "atr": e.atr, "dist": dist,
        }
        self.armed = False

    def _trail(self, e):
        p = self.p
        if not p.trail_on:
            return
        pos = self.pos
        if pos["fav"] is None:
            return
        if pos["dir"] == 1:
            cand = pos["fav"] - p.trail_atr * e.atr
            if cand > pos["stop"]:
                pos["stop"] = cand
        else:
            cand = pos["fav"] + p.trail_atr * e.atr
            if cand < pos["stop"]:
                pos["stop"] = cand

    def _open_position(self, b, pe):
        p = self.p
        slip = p.slippage_ticks * p.tick_size
        entry = b.open + pe["dir"] * slip
        if pe["dir"] == 1:
            stop = entry - pe["dist"]
        else:
            stop = entry + pe["dist"]
        self.pos = {
            "dir": pe["dir"], "entry": entry, "stop": stop,
            "stop_init": stop, "dist": pe["dist"], "atr": pe["atr"],
            "entry_ymd": b.ymd, "entry_minute": b.minute,
            "signal_ymd": pe["ymd"], "signal_minute": pe["tau"],
            "fav": None, "adv": None, "bars": 0,
        }

    def _close_position(self, b, exit_px, reason):
        p = self.p
        pos = self.pos
        self.pos = None
        dist = pos["dist"]
        r_gross = pos["dir"] * (exit_px - pos["entry"]) / dist
        r_net = r_gross - (2 * p.commission_per_side) / (
            dist * p.point_value)
        fav = pos["fav"] if pos["fav"] is not None else pos["entry"]
        adv = pos["adv"] if pos["adv"] is not None else pos["entry"]
        mfe = pos["dir"] * (fav - pos["entry"]) / dist
        mae = pos["dir"] * (adv - pos["entry"]) / dist
        t = Trade(
            id=len(self.trades) + 1, dir=pos["dir"],
            signal_ymd=pos["signal_ymd"],
            signal_minute=pos["signal_minute"],
            entry_ymd=pos["entry_ymd"],
            entry_minute=pos["entry_minute"], entry=pos["entry"],
            stop_init=pos["stop_init"], dist=dist, atr=pos["atr"],
            exit_ymd=b.ymd, exit_minute=b.minute, exit=exit_px,
            reason=reason, r_gross=r_gross, r_net=r_net, mfe_r=mfe,
            mae_r=mae, bars_m1=pos["bars"])
        self.trades.append(t)

    def on_m1(self, b):
        """Feed one M1 bar. Returns the number of M5 evaluations (0-2)."""
        p = self.p
        out = []
        # (A) close the pending M5 bar if rule 6.5(a) applies.
        if self._pend is not None and (
                b.ymd != self._pend["ymd"]
                or b.minute >= self._pend["start"] + 5):
            out.append(self._close_eval(self._pend))
            self._pend = None
        # (B) pending entry fill.
        if self._pending_entry is not None:
            pe = self._pending_entry
            self._pending_entry = None
            if b.ymd == pe["ymd"] and b.minute == pe["tau"]:
                self._open_position(b, pe)
            else:
                self.armed = True
        # (C) time exit.
        if self.pos is not None and (
                b.ymd > self.pos["entry_ymd"]
                or b.minute >= p.flat_time):
            slip = p.slippage_ticks * p.tick_size
            self._close_position(b, b.open - self.pos["dir"] * slip,
                                 "time")
        else:
            # (D) stop check (entry bar included) and (E) extremes.
            # The position is open at the start of (D), so this bar
            # counts even when it exits at the stop.
            if self.pos is not None:
                pos = self.pos
                slip = p.slippage_ticks * p.tick_size
                if pos["fav"] is None:
                    if pos["dir"] == 1:
                        pos["fav"], pos["adv"] = b.high, b.low
                    else:
                        pos["fav"], pos["adv"] = b.low, b.high
                else:
                    if pos["dir"] == 1:
                        if b.high > pos["fav"]:
                            pos["fav"] = b.high
                        if b.low < pos["adv"]:
                            pos["adv"] = b.low
                    else:
                        if b.low < pos["fav"]:
                            pos["fav"] = b.low
                        if b.high > pos["adv"]:
                            pos["adv"] = b.high
                pos["bars"] += 1
                if pos["dir"] == 1 and b.low <= pos["stop"]:
                    px = pos["stop"] if pos["stop"] < b.open else b.open
                    reason = ("trail" if pos["stop"] != pos["stop_init"]
                              else "stop")
                    self._close_position(b, px - slip, reason)
                elif pos["dir"] == -1 and b.high >= pos["stop"]:
                    px = pos["stop"] if pos["stop"] > b.open else b.open
                    reason = ("trail" if pos["stop"] != pos["stop_init"]
                              else "stop")
                    self._close_position(b, px + slip, reason)
        # (F) add to the pending M5 bar; rule 6.5(b) closes it.
        if self._pend is None:
            self._pend = {
                "ymd": b.ymd, "start": (b.minute // 5) * 5,
                "open": b.open, "high": b.high, "low": b.low,
                "close": b.close, "count": 1,
            }
        else:
            self._pend["high"] = max(self._pend["high"], b.high)
            self._pend["low"] = min(self._pend["low"], b.low)
            self._pend["close"] = b.close
            self._pend["count"] += 1
        if b.minute == self._pend["start"] + 4:
            out.append(self._close_eval(self._pend))
            self._pend = None
        self.last_evals = out
        return len(out)

    def finish(self):
        """End of data (10.4): exit an open position at the last close."""
        if self.pos is not None:
            self._close_position(
                _BarRef(self._last_ymd, self._last_minute),
                self._last_close, "eod_data")

    def run(self, bars):
        for b in bars:
            self._last_ymd, self._last_minute = b.ymd, b.minute
            self._last_close = b.close
            self.on_m1(b)
        self._pending_entry = None
        self.finish()
        return self.trades


class _BarRef:
    def __init__(self, ymd, minute):
        self.ymd = ymd
        self.minute = minute


def simulate(bars, params, calendar):
    """Run the simulation. Returns a list of Trade."""
    return _Engine(params, calendar).run(bars)


def simulate_full(bars, params, calendar):
    """Run and also return run stats for the 12.5 summary."""
    eng = _Engine(params, calendar)
    trades = eng.run(bars)
    if bars:
        first = bars[0].ymd
        last = bars[-1].ymd
    else:
        first = last = 0
    stats = {
        "m1_bars": len(bars),
        "sessions_full": len(eng._full),
        "days_tradable": len(eng.tradable_dates),
        "first_date": fmt_date(first) if bars else "",
        "last_date": fmt_date(last) if bars else "",
    }
    return trades, stats

TRADES_HEADER = ("id,dir,signal_date,signal_time,entry_date,entry_time,"
                   "entry,stop_init,dist,atr,exit_date,exit_time,exit,"
                   "reason,r_gross,r_net,mfe_r,mae_r,bars_m1")


def trade_row(t):
    return "%d,%d,%s,%s,%s,%s,%.4f,%.4f,%.4f,%.4f,%s,%s,%.4f,%s,%.6f,%.6f,%.6f,%.6f,%d" % (
        t.id, t.dir, fmt_date(t.signal_ymd), fmt_hhmm(t.signal_minute),
        fmt_date(t.entry_ymd), fmt_hhmm(t.entry_minute), t.entry,
        t.stop_init, t.dist, t.atr, fmt_date(t.exit_ymd),
        fmt_hhmm(t.exit_minute), t.exit, t.reason, t.r_gross, t.r_net,
        t.mfe_r, t.mae_r, t.bars_m1)


def write_trades_csv(trades, path):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(TRADES_HEADER + "\n")
        for t in trades:
            f.write(trade_row(t) + "\n")


def summarize(trades):
    """Metrics per 12.5 over a trade list."""
    nets = [t.r_net for t in trades]
    net = 0.0
    for x in nets:
        net += x
    gross_win = 0.0
    for x in nets:
        if x > 0:
            gross_win += x
    gross_loss = 0.0
    for x in nets:
        if x < 0:
            gross_loss += x
    if gross_loss == 0:
        profit_factor = float("inf")
    else:
        profit_factor = gross_win / abs(gross_loss)
    cum = 0.0
    peak = 0.0
    max_dd = 0.0
    for x in nets:
        cum += x
        if cum > peak:
            peak = cum
        dd = peak - cum
        if dd > max_dd:
            max_dd = dd
    wins = 0
    for x in nets:
        if x > 0:
            wins += 1
    return {
        "trades": len(trades),
        "net_r": net,
        "profit_factor": profit_factor,
        "max_dd_r": max_dd,
        "win_rate": (wins / len(trades)) if trades else 0.0,
    }


def _fmt_param(key, params):
    v = getattr(params, key)
    if key in _TIME_KEYS:
        return fmt_hhmm(v)
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def format_summary_text(stats, summ, params):
    lines = [
        "tag=pyref",
        "symbol=synthetic",
        "first_date=%s" % stats["first_date"],
        "last_date=%s" % stats["last_date"],
        "m1_bars=%d" % stats["m1_bars"],
        "sessions_full=%d" % stats["sessions_full"],
        "days_tradable=%d" % stats["days_tradable"],
        "trades=%d" % summ["trades"],
        "net_r=%.6f" % summ["net_r"],
        "profit_factor=%s" % (
            "inf" if summ["profit_factor"] == float("inf")
            else "%.6f" % summ["profit_factor"]),
        "max_dd_r=%.6f" % summ["max_dd_r"],
        "win_rate=%.6f" % summ["win_rate"],
    ]
    for key in PARAM_ORDER:
        lines.append("param.%s=%s" % (key, _fmt_param(key, params)))
    lines.append("done=1")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="NoiseTrend reference simulator")
    ap.add_argument("--bars", required=True)
    ap.add_argument("--calendar", required=True)
    ap.add_argument("--params", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--summary", required=False, default=None)
    args = ap.parse_args(argv)
    try:
        params = load_params(args.params)
        calendar = load_calendar(args.calendar)
        bars = load_m1_csv(args.bars)
    except (ValueError, OSError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    trades, stats = simulate_full(bars, params, calendar)
    summ = summarize(trades)
    try:
        write_trades_csv(trades, args.out)
        summary_path = args.summary or (args.out + ".summary.txt")
        with open(summary_path, "w", encoding="utf-8",
                  newline="\n") as f:
            f.write(format_summary_text(stats, summ, params))
    except OSError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
