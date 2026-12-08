#pragma once

// NoiseTrend core: NQ intraday trend strategy (DAW-172).
// Header-only C++17, standard library only, namespace noisetrend.
// Implements SPEC docs/noise-trend/SPEC.md sections 6-10 and 12.2-12.5
// with the API of section 13. Formatting uses snprintf (no iostreams)
// so the ACSIL build stays light.

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <limits>
#include <set>
#include <string>
#include <vector>

namespace noisetrend {

enum class RearmMode : int { Donchian = 0, Noise = 1, Off = 2 };
enum class DirectionMode : int { Normal = 0, Random = 1 };
enum class ExitReason : int { None = 0, Stop = 1, Trail = 2, Time = 3, EndOfData = 4 };

struct Params {  // defaults = SPEC section 11; times are NY minute-of-day
    int ema_len = 16, ema_slope_bars = 3, channel_bars = 8, er_len = 20, atr_len = 14,
        noise_days = 14;
    double er_min = 0.40, noise_mult = 1.0;
    int rth_open = 570, cash_close = 960, entry_start = 580, entry_end = 900, flat_time = 955;
    double stop_atr = 2.0;
    bool trail_on = false;
    double trail_atr = 3.5;
    RearmMode rearm_mode = RearmMode::Donchian;
    bool allow_long = true, allow_short = true;
    DirectionMode direction_mode = DirectionMode::Normal;
    uint64_t random_seed = 1;
    bool use_ema = true, use_er = true, use_noise = true;
    double slippage_ticks = 1.0, tick_size = 0.25, point_value = 20.0, commission_per_side = 0.0;
    int max_entry_delay_sec = 60;
};

inline std::string trim_ws(const std::string& s) {
    size_t a = 0, b = s.size();
    while (a < b && (s[a] == ' ' || s[a] == '\t' || s[a] == '\r' || s[a] == '\n')) ++a;
    while (b > a && (s[b - 1] == ' ' || s[b - 1] == '\t' || s[b - 1] == '\r' || s[b - 1] == '\n'))
        --b;
    return s.substr(a, b - a);
}

inline bool parse_int_str(const std::string& s, int& v) {
    if (s.empty()) return false;
    size_t i = 0;
    bool neg = false;
    if (s[0] == '+' || s[0] == '-') {
        neg = (s[0] == '-');
        i = 1;
        if (s.size() == 1U) return false;
    }
    long acc = 0;
    for (; i < s.size(); ++i) {
        if (s[i] < '0' || s[i] > '9') return false;
        acc = acc * 10 + (s[i] - '0');
        if (!neg && acc > 2147483647L) return false;
        if (neg && acc > 2147483648L) return false;
    }
    long r = neg ? -acc : acc;
    v = (int)r;
    return true;
}

inline bool parse_double_str(const std::string& s, double& v) {
    if (s.empty()) return false;
    const char* beg = s.c_str();
    char* end = nullptr;
    double d = std::strtod(beg, &end);
    if (end == beg || *end != '\0') return false;
    if (!std::isfinite(d)) return false;
    v = d;
    return true;
}

inline bool parse_u64_str(const std::string& s, uint64_t& v) {
    if (s.empty()) return false;
    uint64_t acc = 0;
    for (char ch : s) {
        if (ch < '0' || ch > '9') return false;
        unsigned digit = (unsigned)(ch - '0');
        if (acc > ((std::numeric_limits<uint64_t>::max)() - digit) / 10ULL) return false;
        acc = acc * 10ULL + digit;
    }
    v = acc;
    return true;
}

inline bool parse_bool_str(const std::string& s, bool& v) {
    if (s == "true") {
        v = true;
        return true;
    }
    if (s == "false") {
        v = false;
        return true;
    }
    return false;
}

// HH:MM (1-2 digit hour, 2 digit minute) -> minute of day.
inline bool parse_hhmm(const std::string& s, int& minute) {
    size_t c = s.find(':');
    if (c == std::string::npos) return false;
    std::string h = s.substr(0, c), m = s.substr(c + 1);
    if (h.empty() || h.size() > 2U || m.size() != 2U) return false;
    for (char ch : h)
        if (ch < '0' || ch > '9') return false;
    for (char ch : m)
        if (ch < '0' || ch > '9') return false;
    int hh = (h.size() == 2U) ? (h[0] - '0') * 10 + (h[1] - '0') : (h[0] - '0');
    int mm = (m[0] - '0') * 10 + (m[1] - '0');
    if (hh < 0 || hh > 23 || mm < 0 || mm > 59) return false;
    minute = hh * 60 + mm;
    return true;
}

inline bool parse_params(const std::string& text, Params& p, std::string& err) {
    err.clear();
    Params q;
    size_t pos = 0;
    int lineno = 0;
    while (pos <= text.size()) {
        size_t nl = text.find('\n', pos);
        std::string line = (nl == std::string::npos) ? text.substr(pos) : text.substr(pos, nl - pos);
        pos = (nl == std::string::npos) ? text.size() + 1 : nl + 1;
        ++lineno;
        size_t hash = line.find('#');
        if (hash != std::string::npos) line.erase(hash);
        line = trim_ws(line);
        if (line.empty()) continue;
        size_t eq = line.find('=');
        if (eq == std::string::npos) {
            err = "line " + std::to_string(lineno) + ": missing '='";
            return false;
        }
        std::string key = trim_ws(line.substr(0, eq));
        std::string val = trim_ws(line.substr(eq + 1));
        if (key.empty() || val.empty()) {
            err = "line " + std::to_string(lineno) + ": bad key/value";
            return false;
        }
        bool ok = false;
        int iv = 0;
        double dv = 0;
        if (key == "ema_len")
            ok = parse_int_str(val, iv) && iv >= 1 && (q.ema_len = iv, true);
        else if (key == "ema_slope_bars")
            ok = parse_int_str(val, iv) && iv >= 1 && (q.ema_slope_bars = iv, true);
        else if (key == "channel_bars")
            ok = parse_int_str(val, iv) && iv >= 1 && (q.channel_bars = iv, true);
        else if (key == "er_len")
            ok = parse_int_str(val, iv) && iv >= 1 && (q.er_len = iv, true);
        else if (key == "er_min")
            ok = parse_double_str(val, dv) && (q.er_min = dv, true);
        else if (key == "atr_len")
            ok = parse_int_str(val, iv) && iv >= 1 && (q.atr_len = iv, true);
        else if (key == "noise_days")
            ok = parse_int_str(val, iv) && iv >= 1 && (q.noise_days = iv, true);
        else if (key == "noise_mult")
            ok = parse_double_str(val, dv) && (q.noise_mult = dv, true);
        else if (key == "rth_open")
            ok = parse_hhmm(val, iv) && (q.rth_open = iv, true);
        else if (key == "cash_close")
            ok = parse_hhmm(val, iv) && (q.cash_close = iv, true);
        else if (key == "entry_start")
            ok = parse_hhmm(val, iv) && (q.entry_start = iv, true);
        else if (key == "entry_end")
            ok = parse_hhmm(val, iv) && (q.entry_end = iv, true);
        else if (key == "flat_time")
            ok = parse_hhmm(val, iv) && (q.flat_time = iv, true);
        else if (key == "stop_atr")
            ok = parse_double_str(val, dv) && (q.stop_atr = dv, true);
        else if (key == "trail_on")
            ok = parse_bool_str(val, q.trail_on);
        else if (key == "trail_atr")
            ok = parse_double_str(val, dv) && (q.trail_atr = dv, true);
        else if (key == "rearm_mode")
            ok = (val == "donchian" && (q.rearm_mode = RearmMode::Donchian, true)) ||
                 (val == "noise" && (q.rearm_mode = RearmMode::Noise, true)) ||
                 (val == "off" && (q.rearm_mode = RearmMode::Off, true));
        else if (key == "allow_long")
            ok = parse_bool_str(val, q.allow_long);
        else if (key == "allow_short")
            ok = parse_bool_str(val, q.allow_short);
        else if (key == "direction_mode")
            ok = (val == "normal" && (q.direction_mode = DirectionMode::Normal, true)) ||
                 (val == "random" && (q.direction_mode = DirectionMode::Random, true));
        else if (key == "random_seed")
            ok = parse_u64_str(val, q.random_seed);
        else if (key == "use_ema")
            ok = parse_bool_str(val, q.use_ema);
        else if (key == "use_er")
            ok = parse_bool_str(val, q.use_er);
        else if (key == "use_noise")
            ok = parse_bool_str(val, q.use_noise);
        else if (key == "slippage_ticks")
            ok = parse_double_str(val, dv) && (q.slippage_ticks = dv, true);
        else if (key == "tick_size")
            ok = parse_double_str(val, dv) && (q.tick_size = dv, true);
        else if (key == "point_value")
            ok = parse_double_str(val, dv) && (q.point_value = dv, true);
        else if (key == "commission_per_side")
            ok = parse_double_str(val, dv) && (q.commission_per_side = dv, true);
        else if (key == "max_entry_delay_sec")
            ok = parse_int_str(val, iv) && iv >= 0 && (q.max_entry_delay_sec = iv, true);
        else {
            err = "line " + std::to_string(lineno) + ": unknown key '" + key + "'";
            return false;
        }
        if (!ok) {
            err = "line " + std::to_string(lineno) + ": bad value for '" + key + "'";
            return false;
        }
    }
    p = q;
    return true;
}

inline std::string fmt_double_g(double v) {
    char b[64];
    std::snprintf(b, sizeof b, "%.17g", v);
    return std::string(b);
}

inline std::string fmt_hhmm(int minute) {
    char b[32];
    std::snprintf(b, sizeof b, "%02d:%02d", minute / 60, minute % 60);
    return std::string(b);
}

inline std::string params_to_text(const Params& p) {
    std::string s;
    s += "ema_len = " + std::to_string(p.ema_len) + "\n";
    s += "ema_slope_bars = " + std::to_string(p.ema_slope_bars) + "\n";
    s += "channel_bars = " + std::to_string(p.channel_bars) + "\n";
    s += "er_len = " + std::to_string(p.er_len) + "\n";
    s += "er_min = " + fmt_double_g(p.er_min) + "\n";
    s += "atr_len = " + std::to_string(p.atr_len) + "\n";
    s += "noise_days = " + std::to_string(p.noise_days) + "\n";
    s += "noise_mult = " + fmt_double_g(p.noise_mult) + "\n";
    s += "rth_open = " + fmt_hhmm(p.rth_open) + "\n";
    s += "cash_close = " + fmt_hhmm(p.cash_close) + "\n";
    s += "entry_start = " + fmt_hhmm(p.entry_start) + "\n";
    s += "entry_end = " + fmt_hhmm(p.entry_end) + "\n";
    s += "flat_time = " + fmt_hhmm(p.flat_time) + "\n";
    s += "stop_atr = " + fmt_double_g(p.stop_atr) + "\n";
    s += std::string("trail_on = ") + (p.trail_on ? "true" : "false") + "\n";
    s += "trail_atr = " + fmt_double_g(p.trail_atr) + "\n";
    s += std::string("rearm_mode = ") +
         (p.rearm_mode == RearmMode::Donchian
              ? "donchian"
              : (p.rearm_mode == RearmMode::Noise ? "noise" : "off")) +
         "\n";
    s += std::string("allow_long = ") + (p.allow_long ? "true" : "false") + "\n";
    s += std::string("allow_short = ") + (p.allow_short ? "true" : "false") + "\n";
    s += std::string("direction_mode = ") +
         (p.direction_mode == DirectionMode::Normal ? "normal" : "random") + "\n";
    char seedb[64];
    std::snprintf(seedb, sizeof seedb, "%llu", (unsigned long long)p.random_seed);
    s += std::string("random_seed = ") + seedb + "\n";
    s += std::string("use_ema = ") + (p.use_ema ? "true" : "false") + "\n";
    s += std::string("use_er = ") + (p.use_er ? "true" : "false") + "\n";
    s += std::string("use_noise = ") + (p.use_noise ? "true" : "false") + "\n";
    s += "slippage_ticks = " + fmt_double_g(p.slippage_ticks) + "\n";
    s += "tick_size = " + fmt_double_g(p.tick_size) + "\n";
    s += "point_value = " + fmt_double_g(p.point_value) + "\n";
    s += "commission_per_side = " + fmt_double_g(p.commission_per_side) + "\n";
    s += "max_entry_delay_sec = " + std::to_string(p.max_entry_delay_sec) + "\n";
    return s;
}

struct Calendar {
    std::set<int> excluded;  // YYYYMMDD
    bool is_excluded(int ymd) const { return excluded.find(ymd) != excluded.end(); }
    bool load_csv_text(const std::string& text, std::string& err) {
        err.clear();
        std::set<int> out;
        bool have_header = false;
        size_t pos = 0;
        int lineno = 0;
        while (pos <= text.size()) {
            size_t nl = text.find('\n', pos);
            std::string line =
                (nl == std::string::npos) ? text.substr(pos) : text.substr(pos, nl - pos);
            pos = (nl == std::string::npos) ? text.size() + 1 : nl + 1;
            ++lineno;
            if (!line.empty() && line.back() == '\r') line.pop_back();
            if (trim_ws(line).empty()) continue;
            if (!have_header) {
                if (line != "date,type,note") {
                    err = "line " + std::to_string(lineno) + ": missing header 'date,type,note'";
                    return false;
                }
                have_header = true;
                continue;
            }
            size_t c1 = line.find(',');
            size_t c2 = (c1 == std::string::npos) ? std::string::npos : line.find(',', c1 + 1);
            if (c1 == std::string::npos || c2 == std::string::npos ||
                line.find(',', c2 + 1) != std::string::npos) {
                err = "line " + std::to_string(lineno) + ": want 3 fields 'date,type,note'";
                return false;
            }
            std::string ds = trim_ws(line.substr(0, c1));
            std::string ty = trim_ws(line.substr(c1 + 1, c2 - c1 - 1));
            if (ds.size() != 10U || ds[4] != '-' || ds[7] != '-') {
                err = "line " + std::to_string(lineno) + ": bad date '" + ds + "'";
                return false;
            }
            for (size_t k = 0; k < ds.size(); ++k) {
                if (k == 4 || k == 7) continue;
                if (ds[k] < '0' || ds[k] > '9') {
                    err = "line " + std::to_string(lineno) + ": bad date '" + ds + "'";
                    return false;
                }
            }
            int y = (ds[0] - '0') * 1000 + (ds[1] - '0') * 100 + (ds[2] - '0') * 10 + (ds[3] - '0');
            int m = (ds[5] - '0') * 10 + (ds[6] - '0');
            int d = (ds[8] - '0') * 10 + (ds[9] - '0');
            if (m < 1 || m > 12 || d < 1 || d > 31) {
                err = "line " + std::to_string(lineno) + ": bad date '" + ds + "'";
                return false;
            }
            if (ty != "holiday" && ty != "early_close" && ty != "closed") {
                err = "line " + std::to_string(lineno) + ": bad type '" + ty + "'";
                return false;
            }
            out.insert(y * 10000 + m * 100 + d);
        }
        if (!have_header) {
            err = "missing header 'date,type,note'";
            return false;
        }
        excluded = out;
        return true;
    }
};

struct M1 {
    int ymd = 0;
    int minute = 0;
    double open = 0, high = 0, low = 0, close = 0;
};  // NY date YYYYMMDD, NY start minute

struct M5Eval {  // one evaluation per closed M5 bar
    int ymd = 0, start = 0, slot = -1;  // slot = -1 outside RTH
    double open = 0, high = 0, low = 0, close = 0;
    bool complete = false, valid = false, day_tradable = false, in_window = false;
    double ema = 0, ema_ref = 0, ch_high = 0, ch_low = 0, er = 0, atr = 0;
    double upper = 0, lower = 0;  // meaningful when day_tradable && slot >= 0
    bool long_setup = false, short_setup = false;  // 9.4 incl. allow_*, excl. flat/armed gates
    bool long_raw = false, short_raw = false;      // 9.4 ignoring allow_* (random mode)
    bool new_date = false;  // first evaluated bar of its NY date
};

// helpers shared by the live trading path (defined before first use inside Simulator)
inline uint64_t splitmix64_next(uint64_t& state) {
    state = state + 0x9E3779B97F4A7C15ULL;
    uint64_t z = state;
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

inline bool rearm_on_close(const M5Eval& e, RearmMode mode) {
    if (mode == RearmMode::Donchian)
        return e.valid && e.ch_low <= e.close && e.close <= e.ch_high;
    if (mode == RearmMode::Noise)
        return e.day_tradable && e.slot >= 0 && e.lower <= e.close && e.close <= e.upper;
    return false;
}

inline double trail_candidate(int dir, double extreme, double atr, double trail_atr) {
    return (dir > 0) ? extreme - trail_atr * atr : extreme + trail_atr * atr;
}

inline double tighten(int dir, double current_stop, double candidate) {
    if (dir > 0) return candidate > current_stop ? candidate : current_stop;
    return candidate < current_stop ? candidate : current_stop;
}

inline int size_contracts(double risk_dollars, double dist, double point_value, int max_qty) {
    if (dist > 0 && point_value > 0 && risk_dollars > 0) {
        double raw = risk_dollars / (dist * point_value);
        if (raw >= (double)max_qty) return max_qty;
        int q = (int)std::floor(raw);
        if (q < 1) q = 1;
        if (q > max_qty) q = max_qty;
        return q;
    }
    int q = 1;
    if (q > max_qty) q = max_qty;
    return q;
}

class SignalModel {  // position-agnostic: bars in, evaluations out
public:
    SignalModel(const Params& p, const Calendar& c) : p_(p), cal_(c) {
        n_slots_ = (p_.cash_close - p_.rth_open) / 5;
        if (n_slots_ < 1) n_slots_ = 1;
    }
    // Feed one completed M1 bar (strictly increasing time). Returns 0..2 evaluations, in time
    // order. eval_before() counts evaluations produced by rule 6.5(a), which happened before
    // `b` is processed; the rest were produced by 6.5(b), after `b`.
    int on_m1(const M1& b, M5Eval out[2], int& eval_before) {
        int n = 0;
        eval_before = 0;
        if (pend_.open && (b.ymd != pend_.ymd || b.minute >= pend_.start + 5)) {
            out[n++] = finalize();
            eval_before = n;
        }
        if (!pend_.open) {
            pend_.open = true;
            pend_.ymd = b.ymd;
            pend_.start = (b.minute / 5) * 5;
            pend_.count = 0;
        }
        if (pend_.count == 0 || b.ymd != pend_.ymd || b.minute < pend_.start ||
            b.minute >= pend_.start + 5) {
            // Not in the pending window (only reachable on violated input order);
            // re-anchor so the stream stays well-defined.
            pend_.ymd = b.ymd;
            pend_.start = (b.minute / 5) * 5;
            pend_.count = 0;
        }
        if (pend_.count == 0) {
            pend_.o = b.open;
            pend_.h = b.high;
            pend_.l = b.low;
            pend_.c = b.close;
            pend_.count = 1;
        } else {
            if (b.high > pend_.h) pend_.h = b.high;
            if (b.low < pend_.l) pend_.l = b.low;
            pend_.c = b.close;
            ++pend_.count;
        }
        if (b.minute == pend_.start + 4) out[n++] = finalize();
        return n;
    }
    int full_sessions() const { return (int)full_dates_.size(); }
    int tradable_days() const { return (int)tradable_dates_.size(); }

private:
    struct Bar {
        int ymd = 0, start = 0, count = 0;
        double o = 0, h = 0, l = 0, c = 0;
    };
    struct SessionAcc {
        int ymd = 0;
        bool has_slot0 = false;
        double open0 = 0;
        std::vector<double> closes;
        std::vector<char> has, complete;
    };
    struct Pend {
        bool open = false;
        int ymd = 0, start = 0, count = 0;
        double o = 0, h = 0, l = 0, c = 0;
    };

    int slot_of(int start) const {
        int d = start - p_.rth_open;
        if (d < 0 || d % 5 != 0) return -1;
        int s = d / 5;
        if (s >= n_slots_) return -1;
        return s;
    }
    static bool record_full(const SessionAcc& s, const Calendar& cal, int n_slots) {
        if (cal.is_excluded(s.ymd)) return false;
        for (int k = 0; k < n_slots; ++k)
            if (!s.has[k] || !s.complete[k]) return false;
        return true;
    }
    void history(int d, std::vector<const SessionAcc*>& out) const {
        out.clear();
        for (size_t i = sessions_.size(); i-- > 0;) {
            if (sessions_[i].ymd >= d) continue;
            if (!record_full(sessions_[i], cal_, n_slots_)) continue;
            out.push_back(&sessions_[i]);
            if ((int)out.size() >= p_.noise_days) break;
        }
        std::reverse(out.begin(), out.end());  // oldest first
    }
    bool any_full_before(int d) const {
        // full_dates_ is sorted ascending: some entry is < d iff the first one is.
        return !full_dates_.empty() && full_dates_.front() < d;
    }
    bool slot0_exists(int ymd) const {
        for (size_t i = sessions_.size(); i-- > 0;) {
            if (sessions_[i].ymd != ymd) continue;
            return sessions_[i].has_slot0;
        }
        return false;
    }
    bool is_tradable(int ymd) const {
        if (cal_.is_excluded(ymd)) return false;
        std::vector<const SessionAcc*> hist;
        history(ymd, hist);
        if ((int)hist.size() != p_.noise_days) return false;
        if (!slot0_exists(ymd)) return false;
        if (!any_full_before(ymd)) return false;
        return true;
    }

    M5Eval finalize() {
        Bar bar;
        bar.ymd = pend_.ymd;
        bar.start = pend_.start;
        bar.count = pend_.count;
        bar.o = pend_.o;
        bar.h = pend_.h;
        bar.l = pend_.l;
        bar.c = pend_.c;
        pend_.open = false;
        series_.push_back(bar);
        size_t i = series_.size() - 1;

        double a = 2.0 / (double)(p_.ema_len + 1);
        double ema = (i == 0) ? bar.c : ema_.back() + a * (bar.c - ema_.back());
        ema_.push_back(ema);
        double tr = 0;
        if (i == 0) {
            tr = bar.h - bar.l;
        } else {
            double t1 = bar.h - bar.l;
            double t2 = std::fabs(bar.h - series_[i - 1].c);
            double t3 = std::fabs(bar.l - series_[i - 1].c);
            tr = t1;
            if (t2 > tr) tr = t2;
            if (t3 > tr) tr = t3;
        }
        tr_.push_back(tr);
        atr_sum_ += tr;
        if (i >= (size_t)p_.atr_len) atr_sum_ -= tr_[i - (size_t)p_.atr_len];
        double atr = atr_sum_ / (double)p_.atr_len;
        double dc = (i == 0) ? 0.0 : std::fabs(bar.c - series_[i - 1].c);
        er_dsum_ += dc;
        if (i > (size_t)p_.er_len) er_dsum_ -= std::fabs(series_[i - (size_t)p_.er_len].c -
                                                        series_[i - (size_t)p_.er_len - 1].c);
        double er = 0;
        if (i >= (size_t)p_.er_len) {
            double num = std::fabs(bar.c - series_[i - (size_t)p_.er_len].c);
            er = (er_dsum_ == 0.0) ? 0.0 : num / er_dsum_;
        }
        er_.push_back(er);
        double chh = 0, chl = 0;
        if (i >= (size_t)p_.channel_bars) {
            chh = series_[i - (size_t)p_.channel_bars].h;
            chl = series_[i - (size_t)p_.channel_bars].l;
            for (size_t k = i - (size_t)p_.channel_bars + 1; k < i; ++k) {
                if (series_[k].h > chh) chh = series_[k].h;
                if (series_[k].l < chl) chl = series_[k].l;
            }
        }
        size_t need =
            (size_t)(std::max)((std::max)(p_.channel_bars, p_.er_len),
                                (std::max)(p_.atr_len, p_.ema_slope_bars));
        bool valid = i >= need;

        int slot = slot_of(bar.start);
        if (slot >= 0) {
            SessionAcc* s = nullptr;
            if (!sessions_.empty() && sessions_.back().ymd == bar.ymd) {
                s = &sessions_.back();
            } else {
                SessionAcc ns;
                ns.ymd = bar.ymd;
                ns.closes.assign((size_t)n_slots_, 0.0);
                ns.has.assign((size_t)n_slots_, 0);
                ns.complete.assign((size_t)n_slots_, 0);
                sessions_.push_back(ns);
                s = &sessions_.back();
            }
            s->closes[(size_t)slot] = bar.c;
            s->has[(size_t)slot] = 1;
            s->complete[(size_t)slot] = (bar.count == 5) ? 1 : 0;
            if (slot == 0) {
                s->has_slot0 = true;
                s->open0 = bar.o;
            }
            if (record_full(*s, cal_, n_slots_) &&
                (full_dates_.empty() || full_dates_.back() != s->ymd))
                full_dates_.push_back(s->ymd);
        }

        M5Eval e;
        e.ymd = bar.ymd;
        e.start = bar.start;
        e.slot = slot;
        e.open = bar.o;
        e.high = bar.h;
        e.low = bar.l;
        e.close = bar.c;
        e.complete = (bar.count == 5);
        e.valid = valid;
        e.day_tradable = is_tradable(bar.ymd);
        int tau = bar.start + 5;
        e.in_window = (tau >= p_.entry_start && tau < p_.entry_end && tau < p_.flat_time);
        e.ema = ema;
        if (valid) {
            e.ema_ref = ema_[(size_t)i - (size_t)p_.ema_slope_bars];
            e.ch_high = chh;
            e.ch_low = chl;
            e.er = er;
            e.atr = atr;
        }
        if (e.day_tradable) tradable_dates_.insert(bar.ymd);
        if (e.day_tradable && slot >= 0) {
            std::vector<const SessionAcc*> hist;
            history(bar.ymd, hist);
            double m = 0;
            const SessionAcc* cur = nullptr;
            for (size_t k = sessions_.size(); k-- > 0;) {
                if (sessions_[k].ymd == bar.ymd) {
                    cur = &sessions_[k];
                    break;
                }
            }
            for (size_t k = 0; k < hist.size(); ++k) {
                double o = hist[k]->open0;
                double t = (o == 0.0) ? 0.0 : std::fabs(hist[k]->closes[(size_t)slot] / o - 1.0);
                m += t;
            }
            m /= (double)p_.noise_days;
            double pv = hist.back()->closes[(size_t)n_slots_ - 1];
            double od = cur ? cur->open0 : 0.0;
            double hi = od > pv ? od : pv;
            double lo = od < pv ? od : pv;
            e.upper = hi * (1.0 + p_.noise_mult * m);
            e.lower = lo * (1.0 - p_.noise_mult * m);
        }
        e.new_date = (!have_eval_ || bar.ymd != last_eval_ymd_);
        have_eval_ = true;
        last_eval_ymd_ = bar.ymd;

        bool emaL = !p_.use_ema || (e.close > e.ema && e.ema > e.ema_ref);
        bool emaS = !p_.use_ema || (e.close < e.ema && e.ema < e.ema_ref);
        bool brkL = e.close > e.ch_high;
        bool brkS = e.close < e.ch_low;
        bool erOK = !p_.use_er || (e.er > p_.er_min);
        bool nzL = !p_.use_noise || (e.close > e.upper);
        bool nzS = !p_.use_noise || (e.close < e.lower);
        bool base =
            (slot >= 0 && e.in_window && e.day_tradable && e.complete && e.valid);
        e.long_raw = base && emaL && brkL && erOK && nzL;
        e.short_raw = base && emaS && brkS && erOK && nzS;
        e.long_setup = e.long_raw && p_.allow_long;
        e.short_setup = e.short_raw && p_.allow_short;
        return e;
    }

    Params p_;
    Calendar cal_;
    int n_slots_ = 78;
    Pend pend_;
    std::vector<Bar> series_;
    std::vector<double> ema_, tr_, er_;
    double atr_sum_ = 0, er_dsum_ = 0;
    std::vector<SessionAcc> sessions_;
    std::vector<int> full_dates_;
    std::set<int> tradable_dates_;
    bool have_eval_ = false;
    int last_eval_ymd_ = 0;
};

struct Trade {
    int id = 0, dir = 0, signal_ymd = 0, signal_minute = 0, entry_ymd = 0, entry_minute = 0;
    double entry = 0, stop_init = 0, dist = 0, atr = 0;
    int exit_ymd = 0, exit_minute = 0;
    double exit = 0;
    ExitReason reason = ExitReason::None;
    double r_gross = 0, r_net = 0, mfe_r = 0, mae_r = 0;
    int bars_m1 = 0;
};

class Simulator {  // full research simulation, sections 9-10
public:
    Simulator(const Params& p, const Calendar& c) : p_(p), model_(p, c), rng_(p.random_seed) {}
    void on_m1(const M1& b) {
        last_evals_.clear();
        M5Eval out[2];
        int nb = 0;
        int n = model_.on_m1(b, out, nb);
        // (A) Close the pending M5 bar if rule 6.5(a) applies, and run its logic.
        for (int k = 0; k < nb; ++k) {
            last_evals_.push_back(out[k]);
            process_eval(out[k]);
        }
        // (B) Pending entry: fill at b.open if b starts at tau on the signal date, else drop.
        if (pend_) {
            if (b.ymd == pend_date_ && b.minute == pend_tau_) {
                double slip = p_.slippage_ticks * p_.tick_size;
                pos_dir_ = pend_dir_;
                entry_ = b.open + (double)pend_dir_ * slip;
                entry_ymd_ = b.ymd;
                entry_minute_ = b.minute;
                dist_ = pend_dist_;
                atr_ = pend_atr_;
                signal_ymd_ = pend_sig_ymd_;
                signal_minute_ = pend_sig_min_;
                stop_ = (pos_dir_ > 0) ? entry_ - dist_ : entry_ + dist_;
                fav_ = b.high;
                adv_ = b.low;
                nbars_ = 0;
                trailed_ = false;
                armed_ = false;
            }
            pend_ = false;
        }
        // (C) Time exit: held past the entry date, or at/after flat_time.
        if (pos_dir_ != 0 && (b.ymd > entry_ymd_ || b.minute >= p_.flat_time)) {
            double slip = p_.slippage_ticks * p_.tick_size;
            close_trade(b.ymd, b.minute, b.open - (double)pos_dir_ * slip, ExitReason::Time);
        } else {
            // (D) Stop check, the entry bar included.
            if (pos_dir_ != 0) {
                ++nbars_;
                double slip = p_.slippage_ticks * p_.tick_size;
                bool hit = false;
                double px = 0;
                if (pos_dir_ > 0 && b.low <= stop_) {
                    px = (stop_ < b.open ? stop_ : b.open) - slip;
                    hit = true;
                } else if (pos_dir_ < 0 && b.high >= stop_) {
                    px = (stop_ > b.open ? stop_ : b.open) + slip;
                    hit = true;
                }
                // (E) Extremes over the bars of step (D), exit bars included.
                if (pos_dir_ > 0) {
                    if (b.high > fav_) fav_ = b.high;
                    if (b.low < adv_) adv_ = b.low;
                } else {
                    if (b.low < fav_) fav_ = b.low;
                    if (b.high > adv_) adv_ = b.high;
                }
                if (hit) close_trade(b.ymd, b.minute, px, trailed_ ? ExitReason::Trail : ExitReason::Stop);
            }
        }
        // (F) Add b to the pending M5 bar; if rule 6.5(b) applies, close it and run its logic.
        for (int k = nb; k < n; ++k) {
            last_evals_.push_back(out[k]);
            process_eval(out[k]);
        }
    }
    void finish(int last_ymd, int last_minute, double last_close) {  // 10.4
        pend_ = false;
        if (pos_dir_ != 0)
            close_trade(last_ymd, last_minute, last_close, ExitReason::EndOfData);
    }
    const std::vector<Trade>& trades() const { return trades_; }
    const SignalModel& model() const { return model_; }
    const std::vector<M5Eval>& last_evals() const { return last_evals_; }  // from latest on_m1
    int position_dir() const { return pos_dir_; }                         // 0 when flat
    double stop() const { return stop_; }
    bool armed() const { return armed_; }

private:
    void start_pending(int dir, const M5Eval& e) {
        double dist = p_.stop_atr * e.atr;
        if (!(dist > 0)) return;  // skipped, stays armed
        pend_ = true;
        pend_dir_ = dir;
        pend_tau_ = e.start + 5;
        pend_date_ = e.ymd;
        pend_dist_ = dist;
        pend_atr_ = e.atr;
        pend_sig_ymd_ = e.ymd;
        pend_sig_min_ = e.start + 5;
    }
    void process_eval(const M5Eval& e) {
        // 9.6 order: (1) session roll and new-date arming, (2) trailing update if in a
        // position, (3) re-arm check if flat, (4) entry check.
        if (e.new_date) armed_ = true;
        if (pos_dir_ != 0) {
            if (p_.trail_on) {
                double ext = fav_;
                double cand = trail_candidate(pos_dir_, ext, e.atr, p_.trail_atr);
                double ns = tighten(pos_dir_, stop_, cand);
                if (ns != stop_) {
                    stop_ = ns;
                    trailed_ = true;
                }
            }
        } else {
            if (rearm_on_close(e, p_.rearm_mode)) armed_ = true;
        }
        if (pos_dir_ != 0 || !armed_) return;
        if (p_.direction_mode == DirectionMode::Normal) {
            if (e.long_setup)
                start_pending(1, e);
            else if (e.short_setup)
                start_pending(-1, e);
        } else {
            if (e.long_raw || e.short_raw) {
                int dir = (splitmix64_next(rng_) & 1ULL) ? 1 : -1;
                if (dir > 0 && p_.allow_long)
                    start_pending(1, e);
                else if (dir < 0 && p_.allow_short)
                    start_pending(-1, e);
                // Drawn direction not allowed: no trade, stays armed, draw consumed.
            }
        }
    }
    void close_trade(int ymd, int minute, double px, ExitReason reason) {
        Trade t;
        t.id = next_id_++;
        t.dir = pos_dir_;
        t.signal_ymd = signal_ymd_;
        t.signal_minute = signal_minute_;
        t.entry_ymd = entry_ymd_;
        t.entry_minute = entry_minute_;
        t.entry = entry_;
        t.stop_init = (pos_dir_ > 0) ? entry_ - dist_ : entry_ + dist_;
        t.dist = dist_;
        t.atr = atr_;
        t.exit_ymd = ymd;
        t.exit_minute = minute;
        t.exit = px;
        t.reason = reason;
        t.r_gross = (double)pos_dir_ * (px - entry_) / dist_;
        double denom = dist_ * p_.point_value;
        double comm = (denom > 0) ? (2.0 * p_.commission_per_side) / denom : 0.0;
        t.r_net = t.r_gross - comm;
        t.mfe_r = (double)pos_dir_ * (fav_ - entry_) / dist_;
        t.mae_r = (double)pos_dir_ * (adv_ - entry_) / dist_;
        t.bars_m1 = nbars_;
        trades_.push_back(t);
        pos_dir_ = 0;
    }

    Params p_;
    SignalModel model_;
    uint64_t rng_;  // splitmix64 state, seeded once per Simulator
    int pos_dir_ = 0;
    double entry_ = 0, stop_ = 0, dist_ = 0, atr_ = 0, fav_ = 0, adv_ = 0;
    int entry_ymd_ = 0, entry_minute_ = 0, signal_ymd_ = 0, signal_minute_ = 0;
    int nbars_ = 0;
    bool trailed_ = false;
    bool armed_ = true;
    bool pend_ = false;
    int pend_dir_ = 0, pend_tau_ = 0, pend_date_ = 0;
    double pend_dist_ = 0, pend_atr_ = 0;
    int pend_sig_ymd_ = 0, pend_sig_min_ = 0;
    std::vector<Trade> trades_;
    std::vector<M5Eval> last_evals_;
    int next_id_ = 1;
};

struct Summary {
    int trades = 0;
    double net_r = 0, gross_win = 0, gross_loss = 0, profit_factor = 0, max_dd_r = 0,
           win_rate = 0;
    bool pf_inf = false;
};
inline Summary summarize(const std::vector<Trade>& t) {
    Summary s;
    s.trades = (int)t.size();
    double peak = 0, cum = 0;
    int wins = 0;
    for (size_t k = 0; k < t.size(); ++k) {
        s.net_r += t[k].r_net;
        if (t[k].r_net > 0) {
            s.gross_win += t[k].r_net;
            ++wins;
        } else if (t[k].r_net < 0) {
            s.gross_loss += t[k].r_net;
        }
        cum += t[k].r_net;
        if (peak - cum > s.max_dd_r) s.max_dd_r = peak - cum;
        if (cum > peak) peak = cum;
    }
    if (s.gross_loss == 0.0) {
        s.pf_inf = true;
        s.profit_factor = 0.0;
    } else {
        s.profit_factor = s.gross_win / (-s.gross_loss);
    }
    if (!t.empty()) s.win_rate = (double)wins / (double)t.size();
    return s;
}

inline std::string fmt_date(int ymd) {  // YYYYMMDD -> YYYY-MM-DD
    char b[32];
    std::snprintf(b, sizeof b, "%04d-%02d-%02d", ymd / 10000, (ymd / 100) % 100, ymd % 100);
    return std::string(b);
}

inline const char* reason_name(ExitReason r) {
    switch (r) {
        case ExitReason::Stop: return "stop";
        case ExitReason::Trail: return "trail";
        case ExitReason::Time: return "time";
        case ExitReason::EndOfData: return "eod_data";
        default: return "none";
    }
}

inline std::string fmt_price(double v) {
    char b[512];
    std::snprintf(b, sizeof b, "%.4f", v);
    return std::string(b);
}

inline std::string fmt_r(double v) {
    char b[512];
    std::snprintf(b, sizeof b, "%.6f", v);
    return std::string(b);
}

inline std::string trades_csv(const std::vector<Trade>& t) {  // header + rows, section 12.4
    std::string s =
        "id,dir,signal_date,signal_time,entry_date,entry_time,entry,stop_init,dist,atr,exit_date,"
        "exit_time,exit,reason,r_gross,r_net,mfe_r,mae_r,bars_m1\n";
    for (size_t k = 0; k < t.size(); ++k) {
        const Trade& tr = t[k];
        s += std::to_string(tr.id) + "," + std::to_string(tr.dir) + "," +
             fmt_date(tr.signal_ymd) + "," + fmt_hhmm(tr.signal_minute) + "," +
             fmt_date(tr.entry_ymd) + "," + fmt_hhmm(tr.entry_minute) + "," +
             fmt_price(tr.entry) + "," + fmt_price(tr.stop_init) + "," + fmt_price(tr.dist) +
             "," + fmt_price(tr.atr) + "," + fmt_date(tr.exit_ymd) + "," +
             fmt_hhmm(tr.exit_minute) + "," + fmt_price(tr.exit) + "," + reason_name(tr.reason) +
             "," + fmt_r(tr.r_gross) + "," + fmt_r(tr.r_net) + "," + fmt_r(tr.mfe_r) + "," +
             fmt_r(tr.mae_r) + "," + std::to_string(tr.bars_m1) + "\n";
    }
    return s;
}

inline std::string summary_text(const Summary& s, const Params& p, const std::string& tag,
                                const std::string& symbol, int first_ymd, int last_ymd,
                                long m1_bars, int sessions_full, int days_tradable) {
    std::string out;
    out += "tag=" + tag + "\n";
    out += "symbol=" + symbol + "\n";
    out += "first_date=" + fmt_date(first_ymd) + "\n";
    out += "last_date=" + fmt_date(last_ymd) + "\n";
    char nb[64];
    std::snprintf(nb, sizeof nb, "%ld", m1_bars);
    out += std::string("m1_bars=") + nb + "\n";
    out += "sessions_full=" + std::to_string(sessions_full) + "\n";
    out += "days_tradable=" + std::to_string(days_tradable) + "\n";
    out += "trades=" + std::to_string(s.trades) + "\n";
    out += "net_r=" + fmt_r(s.net_r + 0.0) + "\n";
    out += std::string("profit_factor=") + (s.pf_inf ? "inf" : fmt_r(s.profit_factor)) + "\n";
    out += "max_dd_r=" + fmt_r(s.max_dd_r + 0.0) + "\n";
    out += "win_rate=" + fmt_r(s.win_rate + 0.0) + "\n";
    std::string pt = params_to_text(p);
    size_t pos = 0;
    while (pos < pt.size()) {
        size_t nl = pt.find('\n', pos);
        std::string line = (nl == std::string::npos) ? pt.substr(pos) : pt.substr(pos, nl - pos);
        if (!line.empty()) {
            size_t eq = line.find('=');
            std::string key = trim_ws(line.substr(0, eq));
            std::string val = trim_ws(line.substr(eq + 1));
            out += "param." + key + "=" + val + "\n";
        }
        if (nl == std::string::npos) break;
        pos = nl + 1;
    }
    out += "done=1\n";
    return out;
}

}  // namespace noisetrend
