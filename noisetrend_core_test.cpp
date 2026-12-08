// Self-contained unit tests for noisetrend_core.h. No framework; returns non-zero on failure.
#include <cmath>
#include <cstdio>
#include <string>
#include <vector>

#include "noisetrend_core.h"

static int g_pass = 0, g_fail = 0;
#define CHECK(cond)                                                     \
    do {                                                                \
        if (!(cond)) {                                                  \
            std::printf("FAIL %d: %s\n", __LINE__, #cond);              \
            ++g_fail;                                                   \
        } else {                                                        \
            ++g_pass;                                                   \
        }                                                               \
    } while (0)

static bool near(double a, double b, double eps) { return std::fabs(a - b) <= eps; }

using noisetrend::Calendar;
using noisetrend::DirectionMode;
using noisetrend::ExitReason;
using noisetrend::M1;
using noisetrend::M5Eval;
using noisetrend::Params;
using noisetrend::RearmMode;
using noisetrend::SignalModel;
using noisetrend::Simulator;
using noisetrend::Summary;
using noisetrend::Trade;

static M1 mk(int ymd, int minute, double o, double h, double l, double c) {
    M1 b;
    b.ymd = ymd;
    b.minute = minute;
    b.open = o;
    b.high = h;
    b.low = l;
    b.close = c;
    return b;
}

// Five identical M1 bars -> one complete M5 bar with O/H/L/C.
static void push_m5(std::vector<M1>& v, int ymd, int start, double o, double h, double l,
                    double c) {
    for (int k = 0; k < 5; ++k) v.push_back(mk(ymd, start + k, o, h, l, c));
}

static void push_flat_m5(std::vector<M1>& v, int ymd, int start, double p) {
    push_m5(v, ymd, start, p, p, p, p);
}

// Full RTH session: 78 complete slots at a flat price.
static void full_session(std::vector<M1>& v, int ymd, double price) {
    for (int s = 0; s < 78; ++s) push_flat_m5(v, ymd, 570 + 5 * s, price);
}

static Params tiny_params() {
    Params p;
    p.ema_len = 2;
    p.ema_slope_bars = 1;
    p.channel_bars = 1;
    p.er_len = 1;
    p.atr_len = 1;
    p.noise_days = 1;
    return p;
}

// Feed all bars into a model, collecting every evaluation in order.
static std::vector<M5Eval> feed_all(SignalModel& m, const std::vector<M1>& bars) {
    std::vector<M5Eval> out;
    for (size_t k = 0; k < bars.size(); ++k) {
        M5Eval ev[2];
        int nb = 0;
        int n = m.on_m1(bars[k], ev, nb);
        for (int j = 0; j < n; ++j) out.push_back(ev[j]);
    }
    return out;
}

static void feed_sim(Simulator& s, const std::vector<M1>& bars) {
    for (size_t k = 0; k < bars.size(); ++k) s.on_m1(bars[k]);
}

static void test_params() {
    Params p;
    std::string err;
    CHECK(noisetrend::parse_params("", p, err));
    CHECK(p.ema_len == 16 && p.ema_slope_bars == 3 && p.channel_bars == 8);
    CHECK(p.er_len == 20 && near(p.er_min, 0.40, 1e-12) && p.atr_len == 14);
    CHECK(p.noise_days == 14 && near(p.noise_mult, 1.0, 1e-12));
    CHECK(p.rth_open == 570 && p.cash_close == 960 && p.entry_start == 580);
    CHECK(p.entry_end == 900 && p.flat_time == 955);
    CHECK(near(p.stop_atr, 2.0, 1e-12) && p.trail_on == false && near(p.trail_atr, 3.5, 1e-12));
    CHECK(p.rearm_mode == RearmMode::Donchian && p.allow_long && p.allow_short);
    CHECK(p.direction_mode == DirectionMode::Normal && p.random_seed == 1ULL);
    CHECK(p.use_ema && p.use_er && p.use_noise);
    CHECK(near(p.slippage_ticks, 1.0, 1e-12) && near(p.tick_size, 0.25, 1e-12));
    CHECK(near(p.point_value, 20.0, 1e-12) && near(p.commission_per_side, 0.0, 1e-12));
    CHECK(p.max_entry_delay_sec == 60);

    // Comments, blanks, CRLF, all keys.
    std::string text =
        "# full config\r\n"
        "ema_len = 4\n"
        "ema_slope_bars = 2\n"
        "channel_bars = 6\n"
        "er_len = 10\n"
        "er_min = 0.35\n"
        "atr_len = 7\n"
        "noise_days = 5\n"
        "noise_mult = 1.5\n"
        "rth_open = 09:30\n"
        "cash_close = 16:00\n"
        "entry_start = 09:40\n"
        "entry_end = 15:00\n"
        "flat_time = 15:55\n"
        "stop_atr = 2.5\n"
        "trail_on = true\n"
        "trail_atr = 3.0\n"
        "rearm_mode = noise\n"
        "allow_long = false\n"
        "allow_short = true\n"
        "direction_mode = random\n"
        "random_seed = 123456789012345\n"
        "use_ema = false\n"
        "use_er = true\n"
        "use_noise = false\n"
        "slippage_ticks = 2.0\n"
        "tick_size = 0.25\n"
        "point_value = 2.0\n"
        "commission_per_side = 2.5\n"
        "max_entry_delay_sec = 90\n";
    CHECK(noisetrend::parse_params(text, p, err));
    CHECK(p.ema_len == 4 && p.ema_slope_bars == 2 && p.channel_bars == 6);
    CHECK(p.er_len == 10 && near(p.er_min, 0.35, 1e-12) && p.atr_len == 7);
    CHECK(p.noise_days == 5 && near(p.noise_mult, 1.5, 1e-12));
    CHECK(p.rth_open == 570 && p.cash_close == 960 && p.entry_start == 580);
    CHECK(p.entry_end == 900 && p.flat_time == 955);
    CHECK(near(p.stop_atr, 2.5, 1e-12) && p.trail_on && near(p.trail_atr, 3.0, 1e-12));
    CHECK(p.rearm_mode == RearmMode::Noise && !p.allow_long && p.allow_short);
    CHECK(p.direction_mode == DirectionMode::Random && p.random_seed == 123456789012345ULL);
    CHECK(!p.use_ema && p.use_er && !p.use_noise);
    CHECK(near(p.slippage_ticks, 2.0, 1e-12) && near(p.point_value, 2.0, 1e-12));
    CHECK(near(p.commission_per_side, 2.5, 1e-12) && p.max_entry_delay_sec == 90);

    // Round trip through params_to_text.
    std::string rt = noisetrend::params_to_text(p);
    Params q;
    CHECK(noisetrend::parse_params(rt, q, err));
    CHECK(q.ema_len == p.ema_len && q.ema_slope_bars == p.ema_slope_bars &&
          q.channel_bars == p.channel_bars && q.er_len == p.er_len && q.er_min == p.er_min &&
          q.atr_len == p.atr_len && q.noise_days == p.noise_days &&
          q.noise_mult == p.noise_mult && q.rth_open == p.rth_open &&
          q.cash_close == p.cash_close && q.entry_start == p.entry_start &&
          q.entry_end == p.entry_end && q.flat_time == p.flat_time &&
          q.stop_atr == p.stop_atr && q.trail_on == p.trail_on && q.trail_atr == p.trail_atr &&
          q.rearm_mode == p.rearm_mode && q.allow_long == p.allow_long &&
          q.allow_short == p.allow_short && q.direction_mode == p.direction_mode &&
          q.random_seed == p.random_seed && q.use_ema == p.use_ema && q.use_er == p.use_er &&
          q.use_noise == p.use_noise && q.slippage_ticks == p.slippage_ticks &&
          q.tick_size == p.tick_size && q.point_value == p.point_value &&
          q.commission_per_side == p.commission_per_side &&
          q.max_entry_delay_sec == p.max_entry_delay_sec);

    // Errors.
    CHECK(!noisetrend::parse_params("bogus = 1\n", p, err) && !err.empty());
    CHECK(!noisetrend::parse_params("ema_len = abc\n", p, err));
    CHECK(!noisetrend::parse_params("ema_len = 0\n", p, err));
    CHECK(!noisetrend::parse_params("rth_open = 25:00\n", p, err));
    CHECK(!noisetrend::parse_params("trail_on = yes\n", p, err));
    CHECK(!noisetrend::parse_params("rearm_mode = ema\n", p, err));
    CHECK(!noisetrend::parse_params("direction_mode = sideways\n", p, err));
    CHECK(!noisetrend::parse_params("ema_len 16\n", p, err));
    CHECK(!noisetrend::parse_params("random_seed = -1\n", p, err));
    CHECK(!noisetrend::parse_params("er_min = nan\n", p, err));
}

static void test_calendar() {
    Calendar c;
    std::string err;
    std::string text =
        "date,type,note\r\n"
        "2026-01-01,holiday,New Year\n"
        "2026-11-27,early_close,Thanksgiving Friday\n"
        "2026-07-03,closed,Special\n";
    CHECK(c.load_csv_text(text, err));
    CHECK(c.is_excluded(20260101) && c.is_excluded(20261127) && c.is_excluded(20260703));
    CHECK(!c.is_excluded(20260102));
    CHECK(!c.load_csv_text("Date,Type,Note\n2026-01-01,holiday,x\n", err));
    CHECK(!c.load_csv_text("2026-01-01,holiday,x\n", err));
    CHECK(!c.load_csv_text("date,type,note\n2026-13-01,holiday,x\n", err));
    CHECK(!c.load_csv_text("date,type,note\n01/01/2026,holiday,x\n", err));
    CHECK(!c.load_csv_text("date,type,note\n2026-01-01,vacation,x\n", err));
    CHECK(!c.load_csv_text("date,type,note\n2026-01-01,holiday\n", err));
}

static void test_splitmix() {
    uint64_t s = 1;
    uint64_t o1 = noisetrend::splitmix64_next(s);
    uint64_t o2 = noisetrend::splitmix64_next(s);
    uint64_t o3 = noisetrend::splitmix64_next(s);
    uint64_t o4 = noisetrend::splitmix64_next(s);
    CHECK(o1 == 0x910a2dec89025cc1ULL && o2 == 0xbeeb8da1658eec67ULL);
    CHECK(o3 == 0xf893a2eefb32555eULL && o4 == 0x71c18690ee42c90bULL);
    CHECK(((o1 & 1ULL) == 1) && ((o2 & 1ULL) == 1) && ((o3 & 1ULL) == 0) &&
          ((o4 & 1ULL) == 1));
    s = 42;
    o1 = noisetrend::splitmix64_next(s);
    o2 = noisetrend::splitmix64_next(s);
    o3 = noisetrend::splitmix64_next(s);
    o4 = noisetrend::splitmix64_next(s);
    CHECK(o1 == 0xbdd732262feb6e95ULL && o2 == 0x28efe333b266f103ULL);
    CHECK(o3 == 0x47526757130f9f52ULL && o4 == 0x581ce1ff0e4ae394ULL);
    CHECK(((o1 & 1ULL) == 1) && ((o2 & 1ULL) == 1) && ((o3 & 1ULL) == 0) &&
          ((o4 & 1ULL) == 0));
}

static void test_m5_aggregation() {
    Calendar c;
    SignalModel m(tiny_params(), c);
    std::vector<M1> bars;
    push_m5(bars, 20260105, 570, 101.0, 103.0, 99.0, 102.0);
    std::vector<M5Eval> ev = feed_all(m, bars);
    CHECK(ev.size() == 1);
    CHECK(ev[0].complete && ev[0].ymd == 20260105 && ev[0].start == 570);
    CHECK(near(ev[0].open, 101.0, 1e-9) && near(ev[0].high, 103.0, 1e-9));
    CHECK(near(ev[0].low, 99.0, 1e-9) && near(ev[0].close, 102.0, 1e-9));
    CHECK(ev[0].new_date);

    // Incomplete bar closed by rule 6.5(a) on a gap.
    SignalModel m2(tiny_params(), c);
    std::vector<M1> g;
    g.push_back(mk(20260105, 600, 100, 100, 100, 100));
    g.push_back(mk(20260105, 601, 100, 100, 100, 100));
    g.push_back(mk(20260105, 602, 100, 100, 100, 100));
    g.push_back(mk(20260105, 604, 100, 100, 100, 100));  // skips 603
    M5Eval out[2];
    int nb = 0, n = 0;
    for (size_t k = 0; k < 3; ++k) {
        n = m2.on_m1(g[k], out, nb);
        CHECK(n == 0);
    }
    n = m2.on_m1(g[3], out, nb);
    // 604 lies in [600,605) as minute t+4, so only rule 6.5(b) closes it.
    CHECK(n == 1 && nb == 0);
    CHECK(!out[0].complete && out[0].start == 600);
    CHECK(near(out[0].open, 100.0, 1e-9) && near(out[0].close, 100.0, 1e-9));

    // Real two-evaluation case: a bar at 609 first closes [600,605) by
    // rule 6.5(a), then closes [605,610) by rule 6.5(b) after being added.
    SignalModel m2b(tiny_params(), c);
    for (int k = 0; k < 3; ++k)
        CHECK(m2b.on_m1(mk(20260105, 600 + k, 100, 100, 100, 100), out, nb) == 0);
    n = m2b.on_m1(mk(20260105, 609, 100, 100, 100, 100), out, nb);
    CHECK(n == 2 && nb == 1);
    CHECK(!out[0].complete && out[0].start == 600);
    CHECK(!out[1].complete && out[1].start == 605);

    // Rule 6.5(a) on a date change.
    SignalModel m3(tiny_params(), c);
    std::vector<M1> d;
    d.push_back(mk(20260105, 1436, 100, 100, 100, 100));
    d.push_back(mk(20260105, 1437, 100, 100, 100, 100));
    d.push_back(mk(20260105, 1438, 100, 100, 100, 100));
    for (size_t k = 0; k < 3; ++k) CHECK(m3.on_m1(d[k], out, nb) == 0);
    n = m3.on_m1(mk(20260106, 0, 100, 100, 100, 100), out, nb);
    CHECK(n == 1 && nb == 1);
    CHECK(out[0].ymd == 20260105 && !out[0].complete && out[0].new_date);
    for (int k = 1; k <= 3; ++k) CHECK(m3.on_m1(mk(20260106, k, 100, 100, 100, 100), out, nb) == 0);
    CHECK(m3.on_m1(mk(20260106, 4, 100, 100, 100, 100), out, nb) == 1);
    // Feed minute 0..4 then check the (b)-closed bar of the new date.
    SignalModel m4(tiny_params(), c);
    std::vector<M1> d2;
    for (int k = 0; k < 5; ++k) d2.push_back(mk(20260106, k, 100, 100, 100, 100));
    std::vector<M5Eval> ev4 = feed_all(m4, d2);
    CHECK(ev4.size() == 1 && ev4[0].new_date && ev4[0].complete);
    CHECK(ev4[0].slot == -1);  // overnight, outside RTH
}

static void test_indicators() {
    Calendar c;
    SignalModel m(tiny_params(), c);
    std::vector<M1> bars;
    push_flat_m5(bars, 20260105, 570, 100.0);
    push_flat_m5(bars, 20260105, 575, 102.0);
    push_flat_m5(bars, 20260105, 580, 101.0);
    std::vector<M5Eval> ev = feed_all(m, bars);
    CHECK(ev.size() == 3);
    CHECK(!ev[0].valid && near(ev[0].ema, 100.0, 1e-9));
    CHECK(ev[1].valid);
    double e1 = 100.0 + 2.0 / 3.0 * 2.0;
    CHECK(near(ev[1].ema, e1, 1e-9) && near(ev[1].ema_ref, 100.0, 1e-9));
    CHECK(near(ev[1].ch_high, 100.0, 1e-9) && near(ev[1].ch_low, 100.0, 1e-9));
    CHECK(near(ev[1].er, 1.0, 1e-9) && near(ev[1].atr, 2.0, 1e-9));
    CHECK(ev[1].slot == 1);
    double e2 = e1 + 2.0 / 3.0 * (101.0 - e1);
    CHECK(near(ev[2].ema, e2, 1e-9) && ev[2].ema_ref == ev[1].ema);
    CHECK(near(ev[2].ch_high, 102.0, 1e-9) && near(ev[2].ch_low, 102.0, 1e-9));
    CHECK(near(ev[2].er, 1.0, 1e-9) && near(ev[2].atr, 1.0, 1e-9));
    // Validity rule with default lengths: first 20 bars invalid.
    SignalModel md(Params(), c);
    std::vector<M1> bd;
    for (int s = 0; s < 21; ++s) push_flat_m5(bd, 20260105, 570 + 5 * s, 100.0);
    std::vector<M5Eval> evd = feed_all(md, bd);
    CHECK(evd.size() == 21);
    for (int k = 0; k < 20; ++k) CHECK(!evd[(size_t)k].valid);
    CHECK(evd[20].valid);
}

static void test_noise_band() {
    Params p = tiny_params();
    p.noise_days = 2;
    Calendar c;
    std::string err;
    CHECK(c.load_csv_text("date,type,note\n2026-01-03,holiday,excluded session\n", err));
    SignalModel m(p, c);
    std::vector<M1> bars;
    full_session(bars, 20260101, 100.0);
    // Day 2: slot 0 opens 100, every slot closes 110.
    push_m5(bars, 20260102, 570, 100.0, 112.0, 100.0, 110.0);
    for (int s = 1; s < 78; ++s) push_flat_m5(bars, 20260102, 570 + 5 * s, 110.0);
    // Day 3 is listed in the calendar: full data, but excluded from history and P.
    push_m5(bars, 20260103, 570, 100.0, 124.0, 100.0, 120.0);
    for (int s = 1; s < 78; ++s) push_flat_m5(bars, 20260103, 570 + 5 * s, 120.0);
    // Day 4 probe: slot 0 opens 105.
    push_flat_m5(bars, 20260104, 570, 105.0);
    std::vector<M5Eval> ev = feed_all(m, bars);
    const M5Eval* probe = nullptr;
    for (size_t k = 0; k < ev.size(); ++k)
        if (ev[k].ymd == 20260104 && ev[k].start == 570) probe = &ev[k];
    CHECK(probe != nullptr);
    CHECK(probe->day_tradable);
    // Hist = {day1, day2}: m = (0 + 0.1)/2 = 0.05, P = 110, O = 105.
    CHECK(near(probe->upper, 110.0 * 1.05, 1e-9));
    CHECK(near(probe->lower, 105.0 * 0.95, 1e-9));
    CHECK(m.full_sessions() == 2);   // excluded day 3 is not a full session
    CHECK(m.tradable_days() == 1);   // day 4 only
}

static void test_window_edges() {
    Calendar c;
    SignalModel m(tiny_params(), c);
    std::vector<M1> bars;
    for (int s = 0; s <= 65; ++s) push_flat_m5(bars, 20260105, 570 + 5 * s, 100.0);
    std::vector<M5Eval> ev = feed_all(m, bars);
    const M5Eval* e0 = nullptr;
    const M5Eval* e1 = nullptr;
    const M5Eval* e64 = nullptr;
    const M5Eval* e65 = nullptr;
    for (size_t k = 0; k < ev.size(); ++k) {
        if (ev[k].start == 570) e0 = &ev[k];
        if (ev[k].start == 575) e1 = &ev[k];
        if (ev[k].start == 890) e64 = &ev[k];
        if (ev[k].start == 895) e65 = &ev[k];
    }
    CHECK(e0 && e1 && e64 && e65);
    CHECK(!e0->in_window);  // slot 0: tau 09:35
    CHECK(e1->in_window);   // slot 1: tau 09:40
    CHECK(e64->in_window);  // slot 64: tau 14:55
    CHECK(!e65->in_window);  // slot 65: tau 15:00
}

// Builds bars through the day-2 slot-1 signal close (long breakout).
// Tiny params, noise_days=1, flat day 1 at 100, day-2 slot0 at 100,
// slot 1 M5 = O101 H102 L101 C102 (ATR 2, dist 4, band U=L=100).
static std::vector<M1> long_signal_bars() {
    std::vector<M1> bars;
    full_session(bars, 20260105, 100.0);
    push_flat_m5(bars, 20260106, 570, 100.0);
    bars.push_back(mk(20260106, 575, 101, 101, 101, 101));
    bars.push_back(mk(20260106, 576, 101, 101, 101, 101));
    bars.push_back(mk(20260106, 577, 101, 101, 101, 101));
    bars.push_back(mk(20260106, 578, 101, 101, 101, 101));
    bars.push_back(mk(20260106, 579, 102, 102, 102, 102));
    return bars;
}

static void test_entry_fill_stop() {
    Calendar c;
    Simulator s(tiny_params(), c);
    feed_sim(s, long_signal_bars());
    CHECK(s.position_dir() == 0);  // pending, not yet filled
    CHECK(s.armed());              // armed until the fill
    s.on_m1(mk(20260106, 580, 103, 103, 103, 103));
    CHECK(s.position_dir() == 1);
    CHECK(!s.armed());
    CHECK(near(s.stop(), 99.25, 1e-9));  // 103.25 - 2*2
    s.on_m1(mk(20260106, 581, 100, 100, 95, 97));
    CHECK(s.position_dir() == 0);
    CHECK(!s.armed());  // no M5 bar has closed since the stop exit (SPEC 9.6)
    // Minutes 582-584 close the [580,585) M5 bar at 101, inside its channel
    // (channel_bars=1: prior M5 [575,580) has CL=101, CH=102), so it re-arms.
    for (int m = 582; m <= 584; ++m) s.on_m1(mk(20260106, m, 101, 101, 101, 101));
    CHECK(s.armed());
    const std::vector<Trade>& t = s.trades();
    CHECK(t.size() == 1);
    CHECK(t[0].id == 1 && t[0].dir == 1);
    CHECK(t[0].signal_ymd == 20260106 && t[0].signal_minute == 580);
    CHECK(t[0].entry_ymd == 20260106 && t[0].entry_minute == 580);
    CHECK(near(t[0].entry, 103.25, 1e-9) && near(t[0].stop_init, 99.25, 1e-9));
    CHECK(near(t[0].dist, 4.0, 1e-9) && near(t[0].atr, 2.0, 1e-9));
    CHECK(t[0].exit_ymd == 20260106 && t[0].exit_minute == 581);
    CHECK(near(t[0].exit, 99.0, 1e-9) && t[0].reason == ExitReason::Stop);
    CHECK(near(t[0].r_gross, -1.0625, 1e-9) && near(t[0].r_net, -1.0625, 1e-9));
    CHECK(near(t[0].mfe_r, -0.0625, 1e-9) && near(t[0].mae_r, -2.0625, 1e-9));
    CHECK(t[0].bars_m1 == 2);
}

static void test_skipped_entry() {
    Calendar c;
    Simulator s(tiny_params(), c);
    feed_sim(s, long_signal_bars());
    // The tau minute (580) is missing: next bar starts at 581 -> drop, stays armed.
    s.on_m1(mk(20260106, 581, 100, 100, 100, 100));
    CHECK(s.position_dir() == 0 && s.trades().empty() && s.armed());
}

static void test_short_stop_gap() {
    Calendar c;
    Simulator s(tiny_params(), c);
    std::vector<M1> bars;
    full_session(bars, 20260105, 100.0);
    push_flat_m5(bars, 20260106, 570, 100.0);
    bars.push_back(mk(20260106, 575, 99, 99, 99, 99));
    bars.push_back(mk(20260106, 576, 99, 99, 99, 99));
    bars.push_back(mk(20260106, 577, 99, 99, 99, 99));
    bars.push_back(mk(20260106, 578, 99, 99, 99, 99));
    bars.push_back(mk(20260106, 579, 98, 98, 98, 98));
    feed_sim(s, bars);
    s.on_m1(mk(20260106, 580, 97, 97, 97, 97));
    CHECK(s.position_dir() == -1);
    // Gap through the stop at the open: stop 96.75+4=100.75, open 103.
    s.on_m1(mk(20260106, 581, 103, 104, 102, 103));
    const std::vector<Trade>& t = s.trades();
    CHECK(t.size() == 1 && t[0].dir == -1);
    CHECK(near(t[0].entry, 96.75, 1e-9) && near(t[0].stop_init, 100.75, 1e-9));
    CHECK(near(t[0].exit, 103.25, 1e-9) && t[0].reason == ExitReason::Stop);
    CHECK(near(t[0].r_gross, -1.625, 1e-9));

    // Gap-through on the long side.
    Simulator s2(tiny_params(), c);
    feed_sim(s2, long_signal_bars());
    s2.on_m1(mk(20260106, 580, 103, 103, 103, 103));
    s2.on_m1(mk(20260106, 581, 95, 96, 90, 91));
    const std::vector<Trade>& t2 = s2.trades();
    CHECK(t2.size() == 1 && near(t2[0].exit, 94.75, 1e-9));
    CHECK(t2[0].reason == ExitReason::Stop);
}

static void test_time_exit() {
    Calendar c;
    Simulator s(tiny_params(), c);
    feed_sim(s, long_signal_bars());
    s.on_m1(mk(20260106, 580, 103, 103, 103, 103));
    CHECK(s.position_dir() == 1);
    for (int m = 581; m < 955; ++m) s.on_m1(mk(20260106, m, 103, 103, 103, 103));
    CHECK(s.position_dir() == 1);
    s.on_m1(mk(20260106, 955, 103, 103, 103, 103));
    CHECK(s.position_dir() == 0);
    const std::vector<Trade>& t = s.trades();
    CHECK(t.size() == 1 && t[0].reason == ExitReason::Time);
    CHECK(t[0].exit_minute == 955 && near(t[0].exit, 102.75, 1e-9));
    CHECK(t[0].bars_m1 == 955 - 580);
}

static void test_trail() {
    Calendar c;
    Params p = tiny_params();
    p.trail_on = true;
    p.trail_atr = 1.0;
    Simulator s(p, c);
    feed_sim(s, long_signal_bars());
    s.on_m1(mk(20260106, 580, 103, 103, 103, 103));
    double stop0 = s.stop();
    CHECK(near(stop0, 99.25, 1e-9));
    // Rise to 110 across slot 2; evaluation at 584 tightens to 110 - 8 = 102.
    s.on_m1(mk(20260106, 581, 104, 104, 104, 104));
    s.on_m1(mk(20260106, 582, 106, 106, 106, 106));
    s.on_m1(mk(20260106, 583, 108, 108, 108, 108));
    s.on_m1(mk(20260106, 584, 110, 110, 110, 110));
    double stop1 = s.stop();
    CHECK(near(stop1, 102.0, 1e-9) && stop1 > stop0);
    // The [585,590) evaluation tightens further: atr_len=1, so ATR is the
    // last M5 TR = max(0, |109-110|, |109-110|) = 1; extreme X = 110;
    // candidate = 110 - 1.0 * 1 = 109.
    s.on_m1(mk(20260106, 585, 109, 109, 109, 109));
    s.on_m1(mk(20260106, 586, 109, 109, 109, 109));
    s.on_m1(mk(20260106, 587, 109, 109, 109, 109));
    s.on_m1(mk(20260106, 588, 109, 109, 109, 109));
    s.on_m1(mk(20260106, 589, 109, 109, 109, 109));
    double stop2 = s.stop();
    CHECK(near(stop2, 109.0, 1e-9) && stop2 > stop1);
    // Pullback to the trail: exits with reason trail, not stop.
    s.on_m1(mk(20260106, 590, 105, 106, 100, 101));
    const std::vector<Trade>& t = s.trades();
    CHECK(t.size() == 1 && t[0].reason == ExitReason::Trail);
    CHECK(near(t[0].exit, 104.75, 1e-9));  // min(109, 105) - 0.25
}

static void test_trail_short() {
    Calendar c;
    Params p = tiny_params();
    p.trail_on = true;
    p.trail_atr = 1.0;
    Simulator s(p, c);
    std::vector<M1> bars;
    full_session(bars, 20260105, 100.0);
    push_flat_m5(bars, 20260106, 570, 100.0);
    bars.push_back(mk(20260106, 575, 99, 99, 99, 99));
    bars.push_back(mk(20260106, 576, 99, 99, 99, 99));
    bars.push_back(mk(20260106, 577, 99, 99, 99, 99));
    bars.push_back(mk(20260106, 578, 99, 99, 99, 99));
    bars.push_back(mk(20260106, 579, 98, 98, 98, 98));
    feed_sim(s, bars);
    s.on_m1(mk(20260106, 580, 97, 97, 97, 97));
    CHECK(s.position_dir() == -1);
    double stop0 = s.stop();
    CHECK(near(stop0, 100.75, 1e-9));  // 96.75 + 2*2
    // Fall to 90 across slot 2; evaluation at 584 tightens to 90 + 8 = 98.
    // M5 [580,585) TR = max(97-90, |97-98|, |90-98|) = 8, X = lowest low = 90.
    s.on_m1(mk(20260106, 581, 96, 96, 96, 96));
    s.on_m1(mk(20260106, 582, 94, 94, 94, 94));
    s.on_m1(mk(20260106, 583, 92, 92, 92, 92));
    s.on_m1(mk(20260106, 584, 90, 90, 90, 90));
    double stop1 = s.stop();
    CHECK(near(stop1, 98.0, 1e-9) && stop1 < stop0);
    // Adverse wiggle to 91 (above X=90) cannot loosen the stop; the
    // [585,590) evaluation tightens further: ATR is that M5's TR =
    // max(0, |91-90|, |91-90|) = 1; candidate = 90 + 1.0 * 1 = 91.
    s.on_m1(mk(20260106, 585, 91, 91, 91, 91));
    s.on_m1(mk(20260106, 586, 91, 91, 91, 91));
    s.on_m1(mk(20260106, 587, 91, 91, 91, 91));
    s.on_m1(mk(20260106, 588, 91, 91, 91, 91));
    s.on_m1(mk(20260106, 589, 91, 91, 91, 91));
    double stop2 = s.stop();
    CHECK(near(stop2, 91.0, 1e-9) && stop2 < stop1);
    // Rally through the trail: exits with reason trail, not stop.
    s.on_m1(mk(20260106, 590, 93, 94, 92, 93));
    const std::vector<Trade>& t = s.trades();
    CHECK(t.size() == 1 && t[0].dir == -1 && t[0].reason == ExitReason::Trail);
    CHECK(near(t[0].entry, 96.75, 1e-9) && near(t[0].stop_init, 100.75, 1e-9));
    CHECK(near(t[0].exit, 93.25, 1e-9));  // max(91, 93) + 0.25
}

static void test_helpers() {
    M5Eval e;
    e.valid = true;
    e.ch_low = 90;
    e.ch_high = 110;
    e.close = 100;
    CHECK(noisetrend::rearm_on_close(e, RearmMode::Donchian));
    e.close = 120;
    CHECK(!noisetrend::rearm_on_close(e, RearmMode::Donchian));
    e.valid = false;
    e.close = 100;
    CHECK(!noisetrend::rearm_on_close(e, RearmMode::Donchian));
    e.day_tradable = true;
    e.slot = 5;
    e.lower = 90;
    e.upper = 110;
    e.close = 100;
    CHECK(noisetrend::rearm_on_close(e, RearmMode::Noise));
    e.close = 80;
    CHECK(!noisetrend::rearm_on_close(e, RearmMode::Noise));
    e.slot = -1;
    e.close = 100;
    CHECK(!noisetrend::rearm_on_close(e, RearmMode::Noise));
    e.day_tradable = false;
    e.slot = 5;
    CHECK(!noisetrend::rearm_on_close(e, RearmMode::Noise));
    CHECK(!noisetrend::rearm_on_close(e, RearmMode::Off));
    CHECK(near(noisetrend::trail_candidate(1, 110.0, 8.0, 1.0), 102.0, 1e-9));
    CHECK(near(noisetrend::trail_candidate(-1, 90.0, 8.0, 1.0), 98.0, 1e-9));
    CHECK(near(noisetrend::tighten(1, 100.0, 102.0), 102.0, 1e-9));
    CHECK(near(noisetrend::tighten(1, 100.0, 90.0), 100.0, 1e-9));
    CHECK(near(noisetrend::tighten(-1, 100.0, 90.0), 90.0, 1e-9));
    CHECK(near(noisetrend::tighten(-1, 100.0, 110.0), 100.0, 1e-9));
    CHECK(noisetrend::size_contracts(200.0, 77.3, 2.0, 10) == 1);
    CHECK(noisetrend::size_contracts(600.0, 77.3, 2.0, 10) == 3);
    CHECK(noisetrend::size_contracts(100000.0, 77.3, 2.0, 10) == 10);
    CHECK(noisetrend::size_contracts(10.0, 77.3, 2.0, 10) == 1);
    CHECK(noisetrend::fmt_date(20260106) == "2026-01-06");
    CHECK(noisetrend::fmt_hhmm(580) == "09:40" && noisetrend::fmt_hhmm(0) == "00:00");
    CHECK(noisetrend::fmt_hhmm(955) == "15:55");
    CHECK(std::string(noisetrend::reason_name(ExitReason::Stop)) == "stop");
    CHECK(std::string(noisetrend::reason_name(ExitReason::Trail)) == "trail");
    CHECK(std::string(noisetrend::reason_name(ExitReason::Time)) == "time");
    CHECK(std::string(noisetrend::reason_name(ExitReason::EndOfData)) == "eod_data");
}

static void test_rearm_modes() {
    Calendar c;
    // rearm off: flat after exit stays disarmed until the next date.
    Params p = tiny_params();
    p.rearm_mode = RearmMode::Off;
    Simulator s(p, c);
    feed_sim(s, long_signal_bars());
    s.on_m1(mk(20260106, 580, 103, 103, 103, 103));
    CHECK(!s.armed());
    s.on_m1(mk(20260106, 581, 100, 100, 95, 97));
    CHECK(!s.armed());  // exit, flat, no re-arm in off mode
    for (int m = 582; m <= 589; ++m) s.on_m1(mk(20260106, m, 100, 100, 100, 100));
    CHECK(!s.armed());
    for (int m = 0; m < 5; ++m) s.on_m1(mk(20260107, m, 100, 100, 100, 100));
    // No full evaluation yet on day 3; feed slot 0 fully to force the new-date rule.
    for (int m = 0; m < 5; ++m) s.on_m1(mk(20260107, 570 + m, 100, 100, 100, 100));
    CHECK(s.armed());
    CHECK(s.trades().size() == 1);  // no second entry while disarmed

    // donchian (default): inside-channel close re-arms while flat.
    Simulator s2(tiny_params(), c);
    feed_sim(s2, long_signal_bars());
    s2.on_m1(mk(20260106, 580, 103, 103, 103, 103));
    s2.on_m1(mk(20260106, 581, 100, 100, 95, 97));
    CHECK(s2.trades().size() == 1);
    // Slot 2 all at 100: eval CH/CL = prior (slot 1: H102 L101) -> 100 outside, no re-arm.
    for (int m = 582; m <= 584; ++m) s2.on_m1(mk(20260106, m, 100, 100, 100, 100));
    // Slot 3 all at 100: CH/CL = slot 2 (100/100) -> inside, re-arms.
    for (int m = 585; m <= 589; ++m) s2.on_m1(mk(20260106, m, 100, 100, 100, 100));
    CHECK(s2.armed());
}

static void test_random_determinism() {
    Calendar c;
    Params p = tiny_params();
    p.direction_mode = DirectionMode::Random;
    p.random_seed = 1;
    Simulator a(p, c), b(p, c);
    feed_sim(a, long_signal_bars());
    feed_sim(b, long_signal_bars());
    a.on_m1(mk(20260106, 580, 103, 103, 103, 103));
    b.on_m1(mk(20260106, 580, 103, 103, 103, 103));
    a.on_m1(mk(20260106, 581, 100, 100, 95, 97));
    b.on_m1(mk(20260106, 581, 100, 100, 95, 97));
    CHECK(noisetrend::trades_csv(a.trades()) == noisetrend::trades_csv(b.trades()));
    // Seed 1 first draw is odd -> long on the long raw setup.
    CHECK(a.trades().size() == 1 && a.trades()[0].dir == 1);
}

static void test_commission_eod() {
    Calendar c;
    Params p = tiny_params();
    p.commission_per_side = 2.5;
    Simulator s(p, c);
    feed_sim(s, long_signal_bars());
    s.on_m1(mk(20260106, 580, 103, 103, 103, 103));
    s.on_m1(mk(20260106, 581, 100, 100, 95, 97));
    const std::vector<Trade>& t = s.trades();
    CHECK(t.size() == 1);
    CHECK(near(t[0].r_net, -1.0625 - 5.0 / 80.0, 1e-9));  // 2*2.5/(4*20) = 0.0625

    Simulator s2(tiny_params(), c);
    feed_sim(s2, long_signal_bars());
    s2.on_m1(mk(20260106, 580, 103, 103, 103, 103));
    s2.finish(20260106, 581, 104.5);
    const std::vector<Trade>& t2 = s2.trades();
    CHECK(t2.size() == 1 && t2[0].reason == ExitReason::EndOfData);
    CHECK(near(t2[0].exit, 104.5, 1e-9) && near(t2[0].r_gross, 0.3125, 1e-9));
}

static Trade trade_with_r(double r) {
    Trade t;
    t.r_net = r;
    return t;
}

static void test_summarize() {
    std::vector<Trade> v;
    v.push_back(trade_with_r(2.0));
    v.push_back(trade_with_r(-1.0));
    v.push_back(trade_with_r(-0.5));
    v.push_back(trade_with_r(1.0));
    Summary s = noisetrend::summarize(v);
    CHECK(s.trades == 4 && near(s.net_r, 1.5, 1e-9));
    CHECK(near(s.gross_win, 3.0, 1e-9) && near(s.gross_loss, -1.5, 1e-9));
    CHECK(!s.pf_inf && near(s.profit_factor, 2.0, 1e-9));
    CHECK(near(s.max_dd_r, 1.5, 1e-9) && near(s.win_rate, 0.5, 1e-9));
    std::vector<Trade> w;
    w.push_back(trade_with_r(1.0));
    Summary s2 = noisetrend::summarize(w);
    CHECK(s2.pf_inf && near(s2.win_rate, 1.0, 1e-9));
    std::vector<Trade> u;
    u.push_back(trade_with_r(-1.0));
    u.push_back(trade_with_r(-2.0));
    Summary s3 = noisetrend::summarize(u);
    CHECK(!s3.pf_inf && near(s3.profit_factor, 0.0, 1e-9));
    CHECK(near(s3.max_dd_r, 3.0, 1e-9));
}

static void test_trades_csv() {
    Trade t;
    t.id = 1;
    t.dir = 1;
    t.signal_ymd = 20260106;
    t.signal_minute = 580;
    t.entry_ymd = 20260106;
    t.entry_minute = 580;
    t.entry = 103.25;
    t.stop_init = 99.25;
    t.dist = 4.0;
    t.atr = 2.0;
    t.exit_ymd = 20260106;
    t.exit_minute = 581;
    t.exit = 99.0;
    t.reason = ExitReason::Stop;
    t.r_gross = -1.0625;
    t.r_net = -1.0625;
    t.mfe_r = -0.0625;
    t.mae_r = -2.0625;
    t.bars_m1 = 2;
    std::vector<Trade> v;
    v.push_back(t);
    std::string want =
        "id,dir,signal_date,signal_time,entry_date,entry_time,entry,stop_init,dist,atr,exit_date,"
        "exit_time,exit,reason,r_gross,r_net,mfe_r,mae_r,bars_m1\n"
        "1,1,2026-01-06,09:40,2026-01-06,09:40,103.2500,99.2500,4.0000,2.0000,2026-01-06,09:41,"
        "99.0000,stop,-1.062500,-1.062500,-0.062500,-2.062500,2\n";
    CHECK(noisetrend::trades_csv(v) == want);
    std::vector<Trade> empty;
    CHECK(noisetrend::trades_csv(empty) ==
          "id,dir,signal_date,signal_time,entry_date,entry_time,entry,stop_init,dist,atr,exit_date,"
          "exit_time,exit,reason,r_gross,r_net,mfe_r,mae_r,bars_m1\n");
}

static void test_summary_text() {
    Params p = tiny_params();
    std::vector<Trade> v;
    Trade t = trade_with_r(1.5);
    t.r_gross = 1.5;
    v.push_back(t);
    Summary s = noisetrend::summarize(v);
    std::string txt = noisetrend::summary_text(s, p, "sim", "synthetic", 20260105, 20260106, 780,
                                              2, 1);
    std::vector<std::string> lines;
    size_t pos = 0;
    while (pos < txt.size()) {
        size_t nl = txt.find('\n', pos);
        lines.push_back(txt.substr(pos, nl - pos));
        if (nl == std::string::npos) break;
        pos = nl + 1;
    }
    CHECK(lines.size() == 12 + 29 + 1);
    CHECK(lines[0] == "tag=sim" && lines[1] == "symbol=synthetic");
    CHECK(lines[2] == "first_date=2026-01-05" && lines[3] == "last_date=2026-01-06");
    CHECK(lines[4] == "m1_bars=780" && lines[5] == "sessions_full=2");
    CHECK(lines[6] == "days_tradable=1" && lines[7] == "trades=1");
    CHECK(lines[8] == "net_r=1.500000" && lines[9] == "profit_factor=inf");
    CHECK(lines[10] == "max_dd_r=0.000000" && lines[11] == "win_rate=1.000000");
    CHECK(lines[12] == "param.ema_len=2");
    CHECK(lines[lines.size() - 1] == "done=1");
    // Params block matches params_to_text order with the param. prefix.
    std::string pt = noisetrend::params_to_text(p);
    size_t q = 0, li = 12;
    while (q < pt.size()) {
        size_t nl = pt.find('\n', q);
        std::string pl = (nl == std::string::npos) ? pt.substr(q) : pt.substr(q, nl - q);
        if (!pl.empty()) {
            size_t eq = pl.find('=');
            std::string key = noisetrend::trim_ws(pl.substr(0, eq));
            std::string val = noisetrend::trim_ws(pl.substr(eq + 1));
            CHECK(lines[li] == "param." + key + "=" + val);
            ++li;
        }
        if (nl == std::string::npos) break;
        q = nl + 1;
    }
}

int main() {
    test_params();
    test_calendar();
    test_splitmix();
    test_m5_aggregation();
    test_indicators();
    test_noise_band();
    test_window_edges();
    test_entry_fill_stop();
    test_skipped_entry();
    test_short_stop_gap();
    test_time_exit();
    test_trail();
    test_trail_short();
    test_helpers();
    test_rearm_modes();
    test_random_determinism();
    test_commission_eod();
    test_summarize();
    test_trades_csv();
    test_summary_text();
    std::printf("pass=%d fail=%d\n", g_pass, g_fail);
    return g_fail == 0 ? 0 : 1;
}

