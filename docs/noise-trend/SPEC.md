# NoiseTrend: Noise-Filtered Intraday Trend Strategy for Nasdaq-100 Futures

**Specification and implementation plan for Sierra Chart (ACSIL)**

| | |
|---|---|
| Document | DAW-172 · `docs/noise-trend/SPEC.md` |
| Version | 1.0 · 2026-12-08 |
| Status | Normative for implementation |
| Instrument | NQ / MNQ (CME E-mini / Micro E-mini Nasdaq-100) |
| Platform | Sierra Chart 2975, ACSIL (C++), Wine on Linux |

**Conventions.** MUST, SHOULD and MAY are used as in RFC 2119. Parts II and III are normative: the C++ core, the ACSIL study and the Python reference implement exactly these rules, and any deviation is a bug in the implementation or in this document. All times are New York local time (`America/New_York`, daylight saving aware). "Minute of day" means `hour*60 + minute`. Every bar is stamped with its **start** time and closes at start + period. "M1" is a one-minute bar and "M5" a five-minute bar. Formulas use `X[i]` for the value of series `X` on bar `i`.

---

## Part I — Background (informative)

### 1. Sources

| Id | Source | Used for |
|---|---|---|
| S1 | AlgoVibes, *A Viewer Built a Day Trading Strategy I Couldn't Break* (YouTube, 13:31): transcript and on-screen frames | Independent rebuild on CME NQ data, stress tests, other markets |
| S2 | Viewer document *The Strategy I Couldn't Break: Noise-Filtered Intraday Trend-following Strategy on Nas100* (community post and 32-page PDF "NAS100 strategy & test results", 28 Nov 2026). Only the parts shown in S1 are available | Exact rules, frozen parameters, published results |
| S3 | Zarattini, Aziz & Barbon, *Beat the Market: An Effective Intraday Momentum Strategy for S&P500 ETF (SPY)*, first version 2024-05-10, revised 2025-09-22 | Noise area definition (Section 3 of the paper; verified against the paper text) |
| S4 | Moskowitz, Ooi & Pedersen, *Time Series Momentum* (2012) | Rationale only |
| S5 | Grebenkov & Serror, *Following a Trend with an Exponential Moving Average* (2013/2014) | Rationale only |
| S6 | Sierra Chart documentation: Historical Data Service; Support Board threads 107899 (2026-11-02) and 108192 (2026-12-02); ACSIL headers of version 2975 | Data depth, data licence, API |

### 2. Hypothesis

From S2: an unusually strong, directional move can continue while buying or selling pressure is still being executed, for example a large order worked over the whole day. The strategy measures price behaviour only. S1 adds that the effect shows up on the large-cap indices (NQ, ES) and fails on the Russell 2000.

### 3. Published results

**Frozen configuration of S2** (Python simulation on CFD bid/ask minute quotes, M5 signals, historical spread, 0.25 index points of adverse slippage per fill, no extra commission, 1R = $200 initial risk, drawdown measured on minute closes):

| Period | Role | Trades | Net R | Profit factor | Max drawdown R |
|---|---|---|---|---|---|
| 2020–2023 | Selection (in-sample) | 642 | +108.80 | 1.345 | 16.30 |
| 2024–2025 | Validation | 298 | +45.48 | 1.298 | 14.71 |
| 2020–2025 | Combined | 940 | +154.28 | 1.329 | 16.30 |
| 2026-01-01 → 2026-11-25 | Out-of-sample | 131 | +32.96 | 1.567 | 11.03 |

All six development years were positive; 2025 made only +5.73R. Win rate 39.0 %, average win 1.70R, average loss 0.82R.

**Variants of S2, 2020–2025:**

| Variant | Net R | Profit factor | Max drawdown R |
|---|---|---|---|
| Frozen configuration | +154.28 | 1.329 | 16.30 |
| Original EMA20 / channel 10 baseline, no noise band | +193.18 | 1.153 | 30.46 |
| Noise filter removed | +196.53 | 1.215 | 35.72 |
| ER filter removed | +210.46 | 1.274 | 16.57 |
| EMA filter removed | +153.27 | 1.327 | 16.30 |
| Trailing stop removed (initial stop + session exit) | +222.44 | 1.412 | 16.26 |
| Noise and ER filters removed | +118.72 | 1.055 | 65.04 |

**Robustness reported by S2:** 3,750 configurations searched (EMA, breakout, ER threshold, initial stop, trail, noise filter on/off), selection by the lower-quartile Sharpe ratio of neighbouring configurations on 2020–2023. 243 local neighbours all profitable on both 2020–2023 and 2024–2025 (weakest validation neighbour +18.38R). Slippage 0.5 / 1 point per fill: +135.59R / +107.43R (profit factor 1.284 / 1.219). Entry window shifts: +119.91R to +178.05R. Nine noise lookback/width combinations: +134.03R to +180.68R. ATR period 10 / 14 / 20: +140.62 / +154.28 / +187.51R. ER period 14 / 20 / 28: +158.26 / +154.28 / +135.82R. Breakeven at +1R / +1.5R: +157.15 / +155.80R. Anchored walk-forward 2022–2025: +30.95, +25.69, +39.75, +5.73R. 200 random-direction controls: median +37.92R, one reached +154.28R. 10,000 weekly bootstrap resamples: expectancy interval +0.075R to +0.251R per trade. S2's own caveats: neighbours are correlated and only two thirds were profitable in 2025 alone; the wider grid contained 47 losing configurations in 2024–2025; the CSCV probability of backtest overfitting of the max-Sharpe optimiser was 34.3 %; deflated Sharpe probabilities 69.7 % to 99.9 %. S2's conclusion: "these checks support further investigation rather than proving an edge". The first MT5 port lost money; broker trade-by-trade replication was unfinished.

**Independent rebuild, S1** (CME NQ futures, one-minute data 2020 → November 2026, one tick slippage per fill plus commission):

| Check | Result |
|---|---|
| 2020–2025 | +156R (S2: +154R) |
| 2020 → Nov 2026 | 1,020 trades, +197R, profit factor 1.4, every year positive, max drawdown 21R |
| 2026 | +41R (S2: +33R) |
| 100 random-direction runs | median +60R, best +131R, none reached +197R |
| 80-combination grid (breakout 6–12, ER 0.3–0.5, trail none to 4.5) | all positive, worst +120R |
| Slippage one full point per fill | still +157R |
| No trailing stop | +270R, max drawdown 16R |
| ES, same rules, 2020 → Oct 2026 | +135R, every year positive |
| YM | +47R, three losing years |
| RTY | −104R, six of seven years negative |

Trade-level profile (S1): about 40 % winners; the median trade is a loss; removing the best 5 % of trades (about 50 in seven years) makes the strategy lose money; 12 consecutive losses; 304 days between two equity highs.

### 4. Data and licensing constraints

These constraints are binding on the design in Part III.

1. **History is included, not bought.** Sierra Chart's CME tick history comes from the CME MDP feed and reaches back to about 2013 (S6). It is part of the existing Sierra Chart data package. Market-by-order depth is not needed: the strategy uses trades only.
2. **Data licence.** Sierra Chart support (S6, 2026-11-02): exchange data may no longer be accessed outside Sierra Chart or exported in any way. Derived information that cannot be back-engineered into the raw data may be exported (2026-12-02). Therefore:
   - all research on real market data runs inside Sierra Chart, in the research mode of the ACSIL study (section 14);
   - only trade lists and summary statistics leave Sierra Chart;
   - the Python reference model (section 15) runs on synthetic data only;
   - the existing `.scid` reader and bar exporter in `backtest/` are not used for this project.
   The ATR figures in section 10.3 were measured before this constraint was known, by reading one `.scid` file directly. They are kept only for the sizing argument and are superseded by the in-Sierra research run.
3. **History depth through Rithmic.** The main Sierra Chart instance connects through Rithmic, whose symbols carry a one-digit year (`NQZ6.CME`). With Rithmic as the connected service, history is limited to about five years (S6). History before late 2021 requires a Sierra Chart instance connected to SC Data or Teton, whose symbols carry a two-digit year (`NQZ16-CME`).
4. **Local state on 2026-12-08:** NQ tick files cover 2024-05-31 → 2026-11-20 and MNQ tick files 2024-05-31 → 2026-12-08, contiguous across the quarterly contracts.

### 5. Changes from the first chat plan

The plan discussed before this document assumed a purchase of pre-2024 data and a Python backtest on exported bars. Both are withdrawn: the data is available through Sierra Chart (section 4.1), and the licence keeps it inside Sierra Chart (section 4.2). The independent cross-check that the Python model was meant to provide is now done on synthetic data (section 16), and every number on real data comes from the same C++ code that trades.

---

## Part II — Strategy specification (normative)

### 6. Instrument, data and time

1. **Instrument.** NQ continuous futures for signals. Execution on MNQ (point value $2) or NQ (point value $20); tick size 0.25 for both.
2. **Input data.** M1 bars of trade prices covering the full Globex session (overnight included). Continuous contract with date-rule rollover, back-adjusted (Sierra Chart `CFCO_DATE_RULE_ROLLOVER_BACK_ADJUSTED`).
3. **Time.** Every bar is converted to New York local time. A bar belongs to the New York calendar date of its start time. Daylight-saving changes happen on Sundays at 02:00 while the market is closed, so no New York timestamp is ambiguous in real data.
4. **M5 aggregation.** The M5 bar with start minute `t` (`t mod 5 = 0`) on date `d` aggregates all M1 bars of date `d` whose start minute lies in `[t, t+5)`: open = open of the first, high = maximum, low = minimum, close = close of the last. The M5 bar exists if at least one M1 bar falls in it, and it is **complete** if all five M1 bars exist.
5. **M5 closing rule.** A pending M5 bar closes, and is evaluated, at the first of these events:
   - (a) an M1 bar arrives whose date differs from the pending bar's date, or whose start minute is `>= t+5`. The pending bar closes **before** the arriving bar is processed;
   - (b) the M1 bar with start minute `t+4` has been added. The bar closes **after** that M1 bar is processed.

   At the end of the data, a pending M5 bar is not evaluated.
6. **Indicator series.** The indicators of section 7 run over every M5 bar in sequence, overnight, weekend gaps and holidays included. There is no session filter.

### 7. Indicators

For M5 bar `i` with close `C`, high `H` and low `L`:

```
EMA        a = 2 / (ema_len + 1)
           EMA[0] = C[0];   EMA[i] = EMA[i-1] + a * (C[i] - EMA[i-1])
Slope      rising  if EMA[i] > EMA[i - ema_slope_bars]
           falling if EMA[i] < EMA[i - ema_slope_bars]
Channel    CH[i] = max(H[i-N] .. H[i-1]),  CL[i] = min(L[i-N] .. L[i-1]),  N = channel_bars
           (the signal bar itself is excluded)
ER         num = |C[i] - C[i-n]|,  den = sum over k = i-n+1 .. i of |C[k] - C[k-1]|,  n = er_len
           ER[i] = num / den,  ER[i] = 0 when den = 0
TR / ATR   TR[0] = H[0] - L[0]
           TR[i] = max(H[i] - L[i], |H[i] - C[i-1]|, |L[i] - C[i-1]|)
           ATR[i] = (TR[i-m+1] + ... + TR[i]) / m,   m = atr_len   (simple average, not Wilder)
```

- **Validity.** Indicators on bar `i` (0-based) are valid only if `i >= max(channel_bars, er_len, atr_len, ema_slope_bars)`.
- **Evaluation order.** Sums are evaluated in increasing index order (oldest first). The two implementations must produce identical doubles for identical inputs.

### 8. Sessions and the noise band

1. **Slots.** The regular session runs from `rth_open` (09:30) to `cash_close` (16:00). `n_slots = (cash_close - rth_open) / 5` = 78. Slot `s` is the M5 bar starting at `rth_open + 5s`, and it closes at `tau(s) = rth_open + 5(s+1)`.
2. **Session record of date d.**
   - `O[d]` = open of the slot-0 bar (09:30).
   - `C[d][s]` = close of slot `s`.
   - The record is **full** if all `n_slots` slot bars exist and are complete, and `d` is not listed in the calendar (8.6).
   - A record is finalised when the first M5 bar of a later date is evaluated.
3. **History.** `Hist(d)` = the `noise_days` (14) most recent full sessions with date earlier than `d`, used oldest first.
4. **Tradable day.** Date `d` is tradable if all of these hold:
   - it is not listed in the calendar;
   - `|Hist(d)| = noise_days`;
   - the slot-0 bar of `d` exists;
   - a previous full session exists.
5. **Noise band** for tradable `d` and slot `s`:

```
m[d][s] = ( sum over j in Hist(d), oldest first, of |C[j][s] / O[j] - 1| ) / noise_days
P[d]    = C[j][n_slots-1] of the most recent full session j < d      (the 16:00 "cash close")
U[d][s] = max(O[d], P[d]) * (1.0 + noise_mult * m[d][s])
L[d][s] = min(O[d], P[d]) * (1.0 - noise_mult * m[d][s])
```

6. **Calendar.** A CSV of dates excluded from trading and from history: CME equity-index holidays, early-close days (13:00 or 13:15 New York) and special closures. The format is in section 12.3. Independently of the calendar, a session that is not full is never used as history or as `P`.

### 9. Entry

1. **Evaluation.** Entries are evaluated when an M5 bar `i` closes (6.5) on date `d`. If its start is an RTH slot, `s` is that slot; otherwise no entry is possible.
2. **Window.** The close time `tau = start + 5` must satisfy `entry_start <= tau < entry_end` (09:40 <= tau < 15:00), and `tau < flat_time`. With the defaults the eligible slots are 1 to 64.
3. **Gates.** All must hold: day `d` is tradable; bar `i` is complete; the indicators are valid; the position is flat; the strategy is **armed** (9.6).
4. **Setups.** All comparisons are strict.

```
long  setup:  [use_ema]   C[i] > EMA[i] and EMA[i] > EMA[i-k]      (k = ema_slope_bars)
              C[i] > CH[i]
              [use_er]    ER[i] > er_min
              [use_noise] C[i] > U[d][s]
              allow_long
short setup:  [use_ema]   C[i] < EMA[i] and EMA[i] < EMA[i-k]
              C[i] < CL[i]
              [use_er]    ER[i] > er_min
              [use_noise] C[i] < L[d][s]
              allow_short
```

   A bracketed condition applies only when its flag is true (all flags default to true; they exist for the ablations of section 18). Both setups cannot hold on the same bar, because `C > CH >= CL`.
5. **Direction.**
   - In `direction_mode = normal`, a long setup gives a long trade and a short setup a short trade.
   - In `direction_mode = random` (the coin-flip control), whenever the gates pass and the **unrestricted** long or short setup holds (both ignoring `allow_long`/`allow_short`), exactly one draw is made: `dir = +1` if `(splitmix64_next(state) & 1) == 1`, otherwise `dir = -1`. The state starts at `random_seed` at the beginning of the run. If the drawn direction is not allowed, no trade is taken, the strategy stays armed, and the draw is consumed.

```
splitmix64_next(state):          (all arithmetic modulo 2^64)
    state = state + 0x9E3779B97F4A7C15
    z = state
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9
    z = (z ^ (z >> 27)) * 0x94D049BB133111EB
    return z ^ (z >> 31)
```

6. **Arming.**
   - **New date.** When an M5 bar is evaluated whose date differs from the previously evaluated M5 bar, `armed = true`, before any other check on that bar.
   - **Entry.** On entry, `armed = false`.
   - **Re-arm.** When an M5 bar closes while flat, the strategy re-arms according to `rearm_mode`:
     - `donchian`: indicators valid and `CL[i] <= C[i] <= CH[i]`;
     - `noise`: day tradable, bar in an RTH slot and `L[d][s] <= C[i] <= U[d][s]`;
     - `off`: only the new-date rule applies.
   - **Order on a closed M5 bar:** (1) session roll and new-date arming, (2) trailing-stop update if in a position (10.2), (3) re-arm check if flat, (4) entry check.
7. **Entry fill, simulation.** The signal creates a pending entry for time `tau` on date `d`. The next M1 bar processed must start exactly at `tau` on date `d`. It fills at that bar's open, plus `dir * slippage_ticks * tick_size`. If that bar does not exist, the entry is skipped and the strategy stays armed. This models the S2 rule "entries delayed more than 60 seconds are skipped".
8. **Entry, live.** A market order is sent when the signal is detected. It is skipped if detection happens more than `max_entry_delay_sec` (60) seconds after `tau`.

### 10. Exits, sizing and accounting

1. **Initial stop.** `dist = stop_atr * ATR[i]`, where `i` is the signal bar. The long stop is `entry - dist` and the short stop `entry + dist`, measured from the fill price including slippage. If `dist <= 0` the entry is skipped.
2. **Trailing stop** (only when `trail_on`). At every M5 evaluation that happens while a position is open:
   - `X` = the highest M1 high (long) or lowest M1 low (short) from the entry M1 bar through the last M1 bar processed;
   - `cand = X - trail_atr * ATR[j]` for a long and `X + trail_atr * ATR[j]` for a short, where `j` is the evaluated bar;
   - stops only tighten: long `stop = max(stop, cand)`, short `stop = min(stop, cand)`;
   - the new stop applies from the next M1 bar.
3. **Simulation, per M1 bar `b`.**
   - (A) Close the pending M5 bar if rule 6.5(a) applies, and run its logic (9.6 order).
   - (B) If an entry is pending: fill it at `b.open` if `b` starts at `tau` on the signal date, otherwise drop it.
   - (C) If in a position and `b.date > entry date` or `b.start >= flat_time`: exit at `b.open - dir * slip`, reason `time`. The bar is not traded further.
   - (D) If still in a position, check the stop, the entry bar included:
     - a long exits if `b.low <= stop`, at `min(stop, b.open) - slip`;
     - a short exits if `b.high >= stop`, at `max(stop, b.open) + slip`;
     - the reason is `trail` if the stop differs from the initial stop, otherwise `stop`.
   - (E) If the position was open at the start of (D), update the favourable and adverse extremes with `b.high` and `b.low`. This also covers a bar that exits at the stop in (D).
   - (F) Add `b` to the pending M5 bar. If rule 6.5(b) applies, close it and run its logic.

   Here `slip = slippage_ticks * tick_size`.
4. **End of data.** A position still open after the last bar exits at the last M1 close with no slippage, reason `eod_data`.
5. **Position rules.** One position at a time. No pyramiding, no reversals, no daily trade limit. Breakeven and take-profit are off.
6. **Accounting.**

```
r_gross = dir * (exit - entry) / dist
r_net   = r_gross - (2 * commission_per_side) / (dist * point_value)
mfe_r   = dir * (favourable extreme - entry) / dist      (>= 0 unless the first bar is adverse)
mae_r   = dir * (adverse extreme - entry) / dist         (<= 0 normally)
bars_m1 = number of M1 bars that were traded in step (D)
```

   Extremes are taken over the bars of step (E). Research results are per contract, in R, independent of quantity.
7. **Live sizing.** `fixed`: `qty = fixed_qty`. `risk`: `qty = floor(risk_dollars / (dist * point_value))`, at least 1 and at most `max_qty`. The live R of a trade is measured on its actual risk `qty * dist * point_value`.

### 11. Parameters

| Key | Default | Meaning |
|---|---|---|
| `ema_len` | 16 | EMA length (M5 bars) |
| `ema_slope_bars` | 3 | EMA slope lookback |
| `channel_bars` | 8 | Breakout channel length |
| `er_len` | 20 | Efficiency-ratio length |
| `er_min` | 0.40 | Minimum ER (strict) |
| `atr_len` | 14 | ATR length (simple average of TR) |
| `noise_days` | 14 | Sessions in the noise band |
| `noise_mult` | 1.0 | Band width multiplier |
| `rth_open` | 09:30 | Regular session open |
| `cash_close` | 16:00 | Cash close (`P`) |
| `entry_start` | 09:40 | First allowed signal close time (inclusive) |
| `entry_end` | 15:00 | Last allowed signal close time (exclusive) |
| `flat_time` | 15:55 | Time exit |
| `stop_atr` | 2.0 | Initial stop in ATR |
| `trail_on` | false | Trailing stop on or off |
| `trail_atr` | 3.5 | Trailing distance in ATR |
| `rearm_mode` | donchian | donchian, noise or off |
| `allow_long` / `allow_short` | true / true | Direction filters |
| `direction_mode` | normal | normal or random |
| `random_seed` | 1 | splitmix64 seed |
| `use_ema` / `use_er` / `use_noise` | true / true / true | Filter switches for ablations |
| `slippage_ticks` | 1.0 | Adverse slippage per fill (simulation) |
| `tick_size` | 0.25 | Tick size |
| `point_value` | 20.0 | Dollars per point (NQ 20, MNQ 2) |
| `commission_per_side` | 0.0 | Dollars per contract per side |
| `max_entry_delay_sec` | 60 | Live entry delay limit |

- **v0** = S2's frozen configuration = defaults with `trail_on = true`.
- **v1** = the candidate to trade = defaults (`trail_on = false`). It is chosen because S1 and S2 both found the session exit better than the trail (+270R vs +197R; +222R vs +154R, with equal or lower drawdown). That choice was made after seeing 2020–2026 results, so data before 2020 is the only clean test of it (section 19).

---

## Part III — Implementation (normative interfaces)

### 12. Components and file formats

| Path | Role |
|---|---|
| `noisetrend_core.h` | Header-only C++17 core with no Sierra Chart dependency: parameters, calendar, M5 aggregation, indicators, sessions and noise band, signals, simulator, sizing, CSV output |
| `noisetrend_core_test.cpp` | Unit tests of the core (`g++ -std=c++17`) |
| `noisetrend_sim.cpp` | Command-line simulator over the core: M1 CSV in, trades CSV out (synthetic data and parity only) |
| `NoiseTrend.cpp` | Self-contained ACSIL source: the core copied verbatim between markers, plus the studies `scsf_NoiseTrend` and `scsf_NoiseTrendLauncher` |
| `tools/sync_noisetrend_core.py` | Copies the core into `NoiseTrend.cpp`; `--check` exits 1 when they differ |
| `backtest/noise_trend.py` | Independent Python reference (standard library only), written from this document, not ported from the C++ |
| `backtest/noise_trend_synth.py` | Deterministic synthetic M1 data generator |
| `backtest/noise_trend_calendar.py`, `backtest/noise_trend_calendar.csv` | Calendar generator and the generated calendar |
| `backtest/noise_trend_parity.py` | Runs the C++ simulator and the Python reference on synthetic data and compares trades |
| `backtest/noise_trend_report.py` | Analysis of trade lists exported by Sierra Chart research runs |
| `backtest/noise_trend_sc.py` | Drives research runs inside Sierra Chart through the Backtest Harness job file |
| `docs/noise-trend/SPEC.md`, `docs/noise-trend/build_pdf.py`, `docs/noise-trend/NoiseTrend-Spec.pdf` | This document and its PDF |

#### 12.1 M1 bar CSV

Header `DateTime,Open,High,Low,Close,Volume`. `DateTime` is `YYYY-MM-DD HH:MM`, the New York start time of the bar, in ascending order. `Volume` is ignored.

#### 12.2 Parameter file

One `key = value` pair per line; `#` starts a comment; blank lines are ignored. Keys are those of section 11. Times are `HH:MM`, booleans `true`/`false`, `rearm_mode` is `donchian|noise|off` and `direction_mode` is `normal|random`. An unknown key or a malformed value is an error. Missing keys take their defaults.

#### 12.3 Calendar CSV

Header `date,type,note`. `date` is `YYYY-MM-DD`, `type` is `holiday`, `early_close` or `closed`, and `note` is free text without commas. A listed date is excluded whatever its type.

#### 12.4 Trades CSV

The header is exactly:

```
id,dir,signal_date,signal_time,entry_date,entry_time,entry,stop_init,dist,atr,exit_date,exit_time,exit,reason,r_gross,r_net,mfe_r,mae_r,bars_m1
```

| Field | Format |
|---|---|
| `id` | Starts at 1 |
| `dir` | `1` or `-1` |
| Dates | `YYYY-MM-DD` |
| Times | `HH:MM`; `signal_time` is the signal bar's close time `tau` |
| `entry`, `stop_init`, `dist`, `atr`, `exit` | `%.4f` |
| `r_gross`, `r_net`, `mfe_r`, `mae_r` | `%.6f` |
| `reason` | `stop`, `trail`, `time` or `eod_data` |

#### 12.5 Research summary

Written next to the trades file as `<trades path>.summary.txt`, one `key=value` per line, in this order:

- `tag`, `symbol`, `first_date`, `last_date`
- `m1_bars`, `sessions_full`, `days_tradable`
- `trades`, `net_r`, `profit_factor`, `max_dd_r`, `win_rate`
- the parameters prefixed `param.`
- a final line `done=1`

Definitions:
- `profit_factor` = sum of positive `r_net` / |sum of negative `r_net`|, written `inf` if there are no losses;
- `max_dd_r` = largest peak-to-trough fall of the cumulative `r_net` after each trade, starting at 0;
- `win_rate` = share of trades with `r_net > 0`.

### 13. C++ core API

Header-only, C++17, namespace `noisetrend`. Only the standard library is allowed (`<vector> <string> <set> <cstdint> <cmath> <cstdio> <algorithm> <limits>`). There are no `#define` macros, no globals with external linkage beyond inline functions, and no exceptions. Containers live inside classes so that the ACSIL study can hold one engine per chart.

```cpp
namespace noisetrend {

enum class RearmMode     : int { Donchian = 0, Noise = 1, Off = 2 };
enum class DirectionMode : int { Normal = 0, Random = 1 };
enum class ExitReason    : int { None = 0, Stop = 1, Trail = 2, Time = 3, EndOfData = 4 };

struct Params {                      // defaults = section 11; times are NY minute-of-day
    int    ema_len = 16, ema_slope_bars = 3, channel_bars = 8, er_len = 20, atr_len = 14, noise_days = 14;
    double er_min = 0.40, noise_mult = 1.0;
    int    rth_open = 570, cash_close = 960, entry_start = 580, entry_end = 900, flat_time = 955;
    double stop_atr = 2.0;  bool trail_on = false;  double trail_atr = 3.5;
    RearmMode rearm_mode = RearmMode::Donchian;
    bool   allow_long = true, allow_short = true;
    DirectionMode direction_mode = DirectionMode::Normal;  uint64_t random_seed = 1;
    bool   use_ema = true, use_er = true, use_noise = true;
    double slippage_ticks = 1.0, tick_size = 0.25, point_value = 20.0, commission_per_side = 0.0;
    int    max_entry_delay_sec = 60;
};
bool parse_params(const std::string& text, Params& p, std::string& err);   // section 12.2
std::string params_to_text(const Params& p);                                 // same format, all keys

struct Calendar {
    std::set<int> excluded;                                    // YYYYMMDD
    bool is_excluded(int ymd) const;
    bool load_csv_text(const std::string& text, std::string& err);            // section 12.3
};

struct M1 { int ymd; int minute; double open, high, low, close; };   // NY date YYYYMMDD, NY start minute

struct M5Eval {                       // one evaluation per closed M5 bar
    int    ymd = 0, start = 0, slot = -1;                    // slot = -1 outside RTH
    double open = 0, high = 0, low = 0, close = 0;
    bool   complete = false, valid = false, day_tradable = false, in_window = false;
    double ema = 0, ema_ref = 0, ch_high = 0, ch_low = 0, er = 0, atr = 0;
    double upper = 0, lower = 0;                             // meaningful when day_tradable && slot >= 0
    bool   long_setup = false, short_setup = false;          // 9.4 incl. allow_*, excl. flat/armed gates
    bool   long_raw = false, short_raw = false;              // 9.4 ignoring allow_* (random mode)
    bool   new_date = false;                                 // first evaluated bar of its NY date
};

class SignalModel {                   // position-agnostic: bars in, evaluations out
public:
    SignalModel(const Params& p, const Calendar& c);
    // Feed one completed M1 bar (strictly increasing time). Returns 0..2 evaluations, in time
    // order. eval_before() counts evaluations produced by rule 6.5(a), which happened before
    // `b` is processed; the rest were produced by 6.5(b), after `b`.
    int on_m1(const M1& b, M5Eval out[2], int& eval_before);
    int  full_sessions() const;
    int  tradable_days() const;
};

struct Trade {
    int id = 0, dir = 0, signal_ymd = 0, signal_minute = 0, entry_ymd = 0, entry_minute = 0;
    double entry = 0, stop_init = 0, dist = 0, atr = 0;
    int exit_ymd = 0, exit_minute = 0;  double exit = 0;  ExitReason reason = ExitReason::None;
    double r_gross = 0, r_net = 0, mfe_r = 0, mae_r = 0;  int bars_m1 = 0;
};

class Simulator {                     // full research simulation, sections 9-10
public:
    Simulator(const Params& p, const Calendar& c);
    void on_m1(const M1& b);
    void finish(int last_ymd, int last_minute, double last_close);           // 10.4
    const std::vector<Trade>& trades() const;
    const SignalModel& model() const;
    const std::vector<M5Eval>& last_evals() const;           // evaluations from the latest on_m1
    int    position_dir() const;                             // 0 when flat
    double stop() const;
    bool   armed() const;
};

struct Summary { int trades = 0; double net_r = 0, gross_win = 0, gross_loss = 0,
                 profit_factor = 0, max_dd_r = 0, win_rate = 0; bool pf_inf = false; };
Summary summarize(const std::vector<Trade>& t);
std::string trades_csv(const std::vector<Trade>& t);                       // header + rows, section 12.4
std::string fmt_date(int ymd);                                               // YYYY-MM-DD
std::string fmt_hhmm(int minute);                                            // HH:MM
const char* reason_name(ExitReason r);

// helpers shared by the live trading path
uint64_t splitmix64_next(uint64_t& state);
bool   rearm_on_close(const M5Eval& e, RearmMode mode);
double trail_candidate(int dir, double extreme, double atr, double trail_atr);
double tighten(int dir, double current_stop, double candidate);
int    size_contracts(double risk_dollars, double dist, double point_value, int max_qty);

} // namespace noisetrend
```

`NoiseTrend.cpp` carries the body of `noisetrend_core.h` verbatim between the lines `// BEGIN noisetrend_core.h (generated by tools/sync_noisetrend_core.py, do not edit)` and `// END noisetrend_core.h`. Include lines and the include guard are not copied: the `.cpp` includes the needed standard headers itself. The file stays self-contained so that `bundle.py` and Sierra Chart Remote Build keep working.

### 14. ACSIL study

#### 14.1 Chart

- **Bars.** One-minute bars. Any chart time zone: every bar time is converted to New York with `sc.ConvertDateTimeFromChartTimeZone(t, TIMEZONE_NEW_YORK)`.
- **Session.** 24-hour session, so all Globex bars are loaded.
- **Contract.** Continuous contract, date-rule rollover, back-adjusted.
- **Bar-period check.** The study logs an error and does nothing if the bar period is not one minute.

#### 14.2 `scsf_NoiseTrend` inputs

Input indices are **append-only** once shipped.

| Idx | Name | Type, default | Maps to |
|---|---|---|---|
| 0 | Enabled | Yes/No, Yes | |
| 1 | Mode | Int, 0 (0 Signals, 1 Trade, 2 Research) | |
| 2 | Send orders to broker (live) | Yes/No, No | live key 1 |
| 3 | Live confirmation (type LIVE) | String, empty | live key 2 |
| 4 | EMA length | Int, 16 | `ema_len` |
| 5 | EMA slope bars | Int, 3 | `ema_slope_bars` |
| 6 | Channel bars | Int, 8 | `channel_bars` |
| 7 | ER length | Int, 20 | `er_len` |
| 8 | ER minimum | Float, 0.40 | `er_min` |
| 9 | ATR length | Int, 14 | `atr_len` |
| 10 | Noise sessions | Int, 14 | `noise_days` |
| 11 | Noise width multiplier | Float, 1.0 | `noise_mult` |
| 12 | RTH open HHMM | Int, 930 | `rth_open` |
| 13 | Cash close HHMM | Int, 1600 | `cash_close` |
| 14 | Entry window start HHMM | Int, 940 | `entry_start` |
| 15 | Entry window end HHMM | Int, 1500 | `entry_end` |
| 16 | Flat time HHMM | Int, 1555 | `flat_time` |
| 17 | Initial stop ATR | Float, 2.0 | `stop_atr` |
| 18 | Trailing stop | Yes/No, No | `trail_on` |
| 19 | Trail ATR | Float, 3.5 | `trail_atr` |
| 20 | Re-arm mode | Int, 0 (0 donchian, 1 noise, 2 off) | `rearm_mode` |
| 21 | Allow long | Yes/No, Yes | `allow_long` |
| 22 | Allow short | Yes/No, Yes | `allow_short` |
| 23 | Direction mode | Int, 0 (0 normal, 1 random) | `direction_mode` |
| 24 | Random seed | Int, 1 | `random_seed` |
| 25 | Use EMA filter | Yes/No, Yes | `use_ema` |
| 26 | Use ER filter | Yes/No, Yes | `use_er` |
| 27 | Use noise filter | Yes/No, Yes | `use_noise` |
| 28 | Slippage ticks per fill (research) | Float, 1.0 | `slippage_ticks` |
| 29 | Commission per side $ (research) | Float, 0.0 | `commission_per_side` |
| 30 | Sizing mode | Int, 0 (0 fixed, 1 risk) | |
| 31 | Fixed quantity | Int, 1 | |
| 32 | Risk $ per trade | Float, 200 | |
| 33 | Max quantity | Int, 10 | |
| 34 | Max entry delay seconds | Int, 60 | `max_entry_delay_sec` |
| 35 | Calendar file | String, `C:\SierraChart\Data\noise_trend_calendar.csv` | |
| 36 | Research output file | String, `C:\SierraChart\Data\noisetrend_research.csv` | |
| 37 | Research tag | String, `default` | |
| 38 | Point value override (0 = from symbol) | Float, 0 | `point_value` |

`tick_size` comes from `sc.TickSize`. The point value is `sc.CurrencyValuePerTick / sc.TickSize` unless input 38 is set.

#### 14.3 Subgraphs

Subgraph indices are append-only.

| Idx | Name | Draw style |
|---|---|---|
| 0 | EMA | line |
| 1 | Noise upper | dashed line |
| 2 | Noise lower | dashed line |
| 3 | Channel high | ignore |
| 4 | Channel low | ignore |
| 5 | ER | ignore |
| 6 | ATR | ignore |
| 7 | Long signal | arrow up |
| 8 | Short signal | arrow down |
| 9 | Stop | dash |
| 10 | Cumulative R (research) | ignore |

Values are written on the M1 bar on which the M5 bar closed, and carried forward on the bars after it.

#### 14.4 Modes

- **Signals (0).** Evaluate and plot. No orders are sent and no files written.
- **Research (2).**
  - On a full recalculation, feed every closed M1 bar (index 0 to `ArraySize-2`) into a `Simulator`, then call `finish`.
  - Write the trades CSV (12.4) to input 36 and then the summary (12.5) to `<input 36>.summary.txt`. The summary is written last; it is the completion marker that drivers wait for.
  - Log one summary line with `sc.AddMessageToLog`.
  - Never send orders.
  - Output is written once per full recalculation. Later live bar updates in research mode do nothing.
  - The calendar is read from input 35 at the start of each full recalculation. If the file is missing, the study logs an error and treats the calendar as empty: the data-driven full-session rule still applies, but early-close days are not excluded from trading.
- **Trade (1).**
  - **Bar handling.** Rebuilds the `SignalModel` from history on a full recalculation without acting. It acts only on the newest closed M1 bar, and only when not in a full recalculation.
  - **Arming and stops.** Tracks arming exactly as 9.6. "Flat" means the Sierra Chart position quantity is 0 and no entry order is working. The trailing stop uses the helpers of section 13.
  - **Entry.** On a signal: a market order with an attached stop at `dist` points from the fill (`Stop1Offset`). Quantity per 10.7.
  - **Trail.** `sc.ModifyOrder` on the attached stop's internal order id, tightening only.
  - **Time exit.** At or after `flat_time`, on every update while the position is not flat: `sc.FlattenAndCancelAllOrders()`, plus one alert per day.
  - **Updates.** `sc.UpdateAlways = 1`.
  - **Live switch.** Orders go to the broker only if input 2 is Yes **and** input 3 equals `LIVE`; otherwise `sc.SendOrdersToTradeService = false` (Sierra Chart trade simulation).
  - **Delay.** Signals detected more than input 34 seconds after `tau` (measured with `sc.GetCurrentDateTime()` converted to New York) are skipped and logged.

#### 14.5 `scsf_NoiseTrendLauncher`

Opens the research chart and installs the study, so that no manual chart set-up is needed after a one-time bootstrap.

| Idx | Name | Type, default |
|---|---|---|
| 0 | Run (set No then Yes to run again) | Yes/No, Yes |
| 1 | Symbol (empty = this chart's symbol) | String, empty |
| 2 | Days to load | Int, 1900 |
| 3 | Bar period minutes | Int, 1 |
| 4 | Continuous futures option | Int, 3 (`CFCO_DATE_RULE_ROLLOVER_BACK_ADJUSTED`) |
| 5 | Chart time zone (empty = New York) | String, empty |
| 6 | NoiseTrend DLL.function | String, `NoiseTrend_64.scsf_NoiseTrend` |
| 7 | Mode for the added study | Int, 2 |
| 8 | Research output file | String, `C:\SierraChart\Data\noisetrend_research.csv` |
| 9 | Research tag | String, `default` |
| 10 | Add Backtest Harness to this chart | Yes/No, Yes |
| 11 | Harness DLL.function | String, `BacktestHarness_64.scsf_BacktestHarness` |
| 12 | Result file | String, `C:\SierraChart\Data\noisetrend_launcher.result` |

Behaviour when Run is Yes and it has not yet run since Run was last No:

1. Call `sc.OpenChartOrGetChartReference` with:
   - the symbol;
   - `IntradayBarPeriodType = IBPT_DAYS_MINS_SECS` and length 60 times input 3;
   - `DaysToLoad`;
   - `ContinuousFuturesContractOption`;
   - `ChartTimeZone` (the POSIX string of `TIMEZONE_NEW_YORK` when input 5 is empty);
   - a 24-hour session, with `LoadWeekendData = 1`.
2. Add the NoiseTrend study to that chart with `sc.AddStudyToChart` (short name `NT`) and set inputs 1, 36 and 37.
3. If input 10 is Yes and no study with short name `BTH` exists on this chart, add the Backtest Harness with short name `BTH`.
4. Write the result file:

```
chart=<n>
nt_study=<id or 0 if pending>
harness=<added|present|skipped>
done=1
```

### 15. Python reference

`backtest/noise_trend.py`, standard library only, implements sections 6 to 10 independently from this document. It must not be written by translating the C++ code.

- **Python API:** `load_params(path)`, `load_calendar(path)`, `load_m1_csv(path)`, `simulate(bars, params, calendar) -> list[Trade]`, `write_trades_csv(trades, path)` and `summarize(trades)`.
- **Command line:** `python3 backtest/noise_trend.py --bars X.csv --calendar C.csv --params P.txt --out trades.csv [--summary S.txt]`.
- **C++ simulator:** `noisetrend_sim --bars X.csv --calendar C.csv --params P.txt --out trades.csv [--summary S.txt]` produces byte-compatible output.

### 16. Parity procedure

`backtest/noise_trend_parity.py`:

1. Compiles `noisetrend_sim.cpp`.
2. Generates synthetic datasets with `noise_trend_synth.py` (section 17), at least 20 seeds of at least 80 sessions each.
3. Runs both implementations for each of these parameter variants:
   - v1 (defaults);
   - v0 (`trail_on = true`);
   - `direction_mode = random` with two seeds;
   - `rearm_mode = noise`, and `rearm_mode = off`;
   - `use_noise = false`, and `use_er = false`;
   - `allow_short = false`;
   - `channel_bars = 6` with `er_min = 0.3`.
4. Compares the trades files row by row: integer and text fields exactly, float fields within `1e-6`.
5. Prints a table and exits 1 on any difference, showing the first differing row of each failing case.

### 17. Synthetic data

`backtest/noise_trend_synth.py --seed N --start YYYY-MM-DD --sessions K --out X.csv [--calendar C.csv]` produces deterministic M1 bars:

- **Session structure.** Globex sessions from Sunday 18:00 to Friday 17:00 New York, with the daily 17:00–18:00 break.
- **Prices.** Prices on a 0.25 grid around 20,000.
- **Day types.** Quiet overnight trading; RTH days mixing range days and strong up and down trend days, so that both directions produce signals; gap opens.
- **Edge cases.**
  - occasional missing minutes overnight;
  - rare missing minutes inside RTH, so that incomplete bars and skipped entries are exercised;
  - holidays without an RTH session;
  - early-close days that stop at 13:15;
  - at least one daylight-saving change inside the range.

The holiday and early-close days it creates must match the calendar it is given.

### 18. Research in Sierra Chart

`backtest/noise_trend_sc.py` writes Backtest Harness job files (`C:\SierraChart\Data\bt_harness_job.txt`; verbs `USECHART`, `RESOLVE`, `SETINT`, `SETFLOAT`, `SETSTRING`, `RECALC`, `SCAN`, `WHOAMI`) and waits for the `.result` file. For each run it then waits for the summary file with `tag=<run tag>` and `done=1`, and copies the trades and summary to `backtest/runs/noise_trend/<tag>/`, which git does not track. Parameters map to the input indices of 14.2. Predefined suites:

| Suite | Runs |
|---|---|
| `baseline` | v1 and v0 |
| `ablations` | v0 and v1, each without the noise filter, without ER, without EMA, and without noise and ER |
| `grid` | `channel_bars` ∈ {6, 8, 10, 12} × `er_min` ∈ {0.30, 0.35, 0.40, 0.45, 0.50} × trail ∈ {off, 2.5, 3.5, 4.5} = 80 runs |
| `random` | v1 and v0 with `direction_mode = random`, seeds 1–200 |
| `costs` | v1 and v0 with slippage 0, 1, 2 and 4 ticks per fill, commission $0 and $2.50 per side (NQ) |

`backtest/noise_trend_report.py` reads those directories and writes `report.md`, `report.html` and `metrics.json`. It contains:

- per-period tables (2020–2023, 2024–2025, 2026, limited to the data actually available) and per-year tables;
- trades, net R, profit factor, max drawdown in R, win rate, average win and loss, longest losing streak, longest gap between equity highs in days, and the result without the best 5 % of trades;
- a 10,000-resample weekly block bootstrap of expectancy (fixed seed);
- the random-direction distribution (median, maximum, rank of the real run);
- the grid summary (share profitable, worst), the cost table and the ablation table;
- a comparison with section 3.

### 19. Validation gates

| Gate | Check | Pass condition |
|---|---|---|
| G1 | Core unit tests | All pass |
| G2 | Python unit tests | All pass |
| G3 | Parity (section 16) | Identical trades in every case |
| G4 | `tools/sync_noisetrend_core.py --check` | Exit 0 |
| G5 | `sierra-build-studies NoiseTrend.cpp` against the 2975 headers, the DLL verifier, and `bundle.py` | Builds, verifies, bundles |
| G6 | Research run on real data | Implementation sanity only: no entry outside the window, no position across 15:55, each exit reason present, 100–200 trades per year |
| G7 | Replay | A Sierra Chart replay in Trade mode (simulation) produces the same entries as Research mode on the same days |
| G8 | Pre-2020 run | One run of v1 with frozen parameters on data before 2020, done once, after G1–G7 |

Profitability is a finding, not a gate: a losing result on new data is a valid outcome and is reported as such.

---

## Part IV — Operations and risk (informative)

### 20. Deployment

- **Development and research.** `NoiseTrend.cpp` is built as a standalone `NoiseTrend_64.dll` with `~/SierraChart/bin/sierra-build-studies`, so the loaded `AllStudies_64.dll` is not disturbed. It is also added to `bundle.py`'s default sources for the normal deploy path.
- **One-time bootstrap.** Add *NoiseTrend Launcher* to any chart. It opens the research chart and adds the Backtest Harness, and all later runs are file driven.
- **Forward test.** Trade mode in Sierra Chart trade simulation on a one-minute MNQ chart, with the live keys off. Every simulated fill is compared with a Research-mode run over the same days.
- **Live trading.** Requires the owner's explicit decision, the two live keys (14.4), and a chosen risk per trade (10.7).

### 21. Sizing

1. **Granularity.** $200 per trade, S2's research unit, cannot be traded on futures without large rounding error.
2. **Sample.** NQZ6, 2026-08-27 → 2026-11-20, 3,803 M5 bars inside the entry window over 60 sessions:

| Percentile | ATR14 points | 2×ATR stop points | $ per MNQ | $ per NQ |
|---|---|---|---|---|
| 10th | 18.5 | 37.0 | 74 | 739 |
| 25th | 26.9 | 53.7 | 107 | 1,074 |
| Median | 38.6 | 77.3 | 155 | 1,546 |
| 75th | 53.0 | 106.0 | 212 | 2,120 |
| 90th | 76.5 | 153.0 | 306 | 3,061 |

3. **Rounding.**
   - At $200, rounding down gives zero MNQ contracts in 29 % of bars, and those are the high-volatility days that carry the profit.
   - Forcing at least one contract puts the actual risk between 0.60R and 1.53R (10th to 90th percentile).
   - At $600 the actual risk is 0.69R to 0.98R; at $1,000 it is 0.82R to 0.99R.
4. **Starting point.** Forward testing starts with a fixed 1 MNQ, with R measured on actual risk.

### 22. What trading it is like

- About 40 % of trades win and the median trade loses. The profit comes from a few trend days.
- Missing a handful of those days, through manual overrides or an outage, removes a year's result. The strategy must run unattended every day, and the 15:55 exit and the stop handling get the most testing.
- Historical stress, in R: 12 consecutive losses, drawdowns of 16–21R, 304 days without a new equity high. At 1 MNQ and the median risk of about $155 per R, that is a drawdown of roughly $2.5k to $3.3k.

### 23. Decisions on ambiguous points

| Point | Decision | Reason |
|---|---|---|
| Clock of the 09:40–15:00 window | Signal bar close time, which is also the entry time | S2: "Entry: market order after the completed signal. Window: 09:40 inclusive to 15:00 exclusive" |
| Noise band "clock time" | Close time of the signal bar; slot closes in history | Matches S3's move from the open to HH:MM |
| "Inside-channel close" for re-arming | Close within the 8-bar Donchian range | S2 calls the breakout range a channel ("EMA20/channel10 baseline"); the noise variant is selectable |
| Stop anchor | Fill price including slippage; ATR of the signal bar | Makes 1R the real risk |
| Trail extreme | M1 extremes since entry; ATR of the latest M5 bar | S2: "behind the post-entry bid extreme", updated on M5 boundaries |
| Bid candles, bid/ask stop execution | Trade prices; exchange-held stop orders | CFD artefacts that do not exist on futures |
| "Previous full session" | `P` = 16:00 close of the latest full session; early-close days never count | Literal reading of S2 |
| Holidays and early closes | Calendar file for trading; data-driven full-session rule for history | An early close cannot be detected live from data |
| Overnight history | All Globex M5 bars feed the indicators | S2: "including overnight indicator history" |
| Rolls | Date-rule, back-adjusted continuous contract | The band compares percentage moves, so adjustment barely changes the comparison |
| Variant to trade | v1, without the trail | Both S1 and S2 found it better; to be confirmed before 2020 |

### 24. Items that need the owner

1. **History before late 2021.** A Sierra Chart instance on SC Data or Teton (two-digit-year symbols) for the pre-2021 and pre-2020 runs (section 4.3). Changing data services is done in Sierra Chart's settings.
2. **Live trading.** The decision to go live with real orders, and the risk per trade.
