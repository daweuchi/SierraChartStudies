#include "noisetrend_core.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

using namespace noisetrend;

static bool read_file(const std::string& path, std::string& out, std::string& err) {
    std::ifstream f(path.c_str(), std::ios::binary);
    if (!f) { err = "cannot open " + path; return false; }
    std::ostringstream ss;
    ss << f.rdbuf();
    out = ss.str();
    return true;
}

static bool write_file(const std::string& path, const std::string& data, std::string& err) {
    std::ofstream f(path.c_str(), std::ios::binary | std::ios::trunc);
    if (!f) { err = "cannot write " + path; return false; }
    f << data;
    if (!f) { err = "cannot write " + path; return false; }
    return true;
}

static std::string trim_s(const std::string& s) {
    std::string::size_type a = 0;
    while (a < s.size() && (s[a] == ' ' || s[a] == '\t' || s[a] == '\r' || s[a] == '\n')) ++a;
    std::string::size_type b = s.size();
    while (b > a && (s[b - 1] == ' ' || s[b - 1] == '\t' || s[b - 1] == '\r' || s[b - 1] == '\n')) --b;
    return s.substr(a, b - a);
}

static bool parse_m1_csv(const std::string& text, std::vector<M1>& bars, std::string& err) {
    bars.clear();
    std::string::size_type pos = 0;
    bool first = true;
    while (pos <= text.size()) {
        std::string::size_type nl = text.find('\n', pos);
        std::string line;
        if (nl == std::string::npos) { line = text.substr(pos); pos = text.size() + 1; }
        else { line = text.substr(pos, nl - pos); pos = nl + 1; }
        if (!line.empty() && line[line.size() - 1] == '\r') line.resize(line.size() - 1);
        if (first) {
            first = false;
            if (trim_s(line).empty()) { err = "empty M1 file"; return false; }
            if (trim_s(line) != "DateTime,Open,High,Low,Close,Volume") { err = "bad M1 header"; return false; }
            continue;
        }
        std::string t = trim_s(line);
        if (t.empty()) continue;
        std::vector<std::string> f;
        std::string cur;
        for (std::string::size_type i = 0; i < t.size(); ++i) {
            if (t[i] == ',') { f.push_back(cur); cur.clear(); }
            else cur.push_back(t[i]);
        }
        f.push_back(cur);
        if (f.size() != 6) { err = "bad M1 row (fields)"; return false; }
        std::string dt = trim_s(f[0]);
        if (dt.size() != 16 || dt[4] != '-' || dt[7] != '-' || dt[10] != ' ' || dt[13] != ':') {
            err = "bad M1 datetime: " + dt; return false;
        }
        for (int k = 0; k < 16; ++k) {
            if (k == 4 || k == 7 || k == 10 || k == 13) continue;
            if (dt[k] < '0' || dt[k] > '9') { err = "bad M1 datetime: " + dt; return false; }
        }
        int y = (dt[0]-'0')*1000 + (dt[1]-'0')*100 + (dt[2]-'0')*10 + (dt[3]-'0');
        int mo = (dt[5]-'0')*10 + (dt[6]-'0');
        int d = (dt[8]-'0')*10 + (dt[9]-'0');
        int h = (dt[11]-'0')*10 + (dt[12]-'0');
        int mi = (dt[14]-'0')*10 + (dt[15]-'0');
        if (mo < 1 || mo > 12 || d < 1 || d > 31 || h > 23 || mi > 59) { err = "bad M1 datetime: " + dt; return false; }
        double o = 0, hh = 0, l = 0, cc = 0;
        int nn = 0;
        if (std::sscanf(trim_s(f[1]).c_str(), "%lf%n", &o, &nn) != 1 || nn != (int)trim_s(f[1]).size()) {
            err = "bad M1 open"; return false;
        }
        if (std::sscanf(trim_s(f[2]).c_str(), "%lf%n", &hh, &nn) != 1 || nn != (int)trim_s(f[2]).size()) {
            err = "bad M1 high"; return false;
        }
        if (std::sscanf(trim_s(f[3]).c_str(), "%lf%n", &l, &nn) != 1 || nn != (int)trim_s(f[3]).size()) {
            err = "bad M1 low"; return false;
        }
        if (std::sscanf(trim_s(f[4]).c_str(), "%lf%n", &cc, &nn) != 1 || nn != (int)trim_s(f[4]).size()) {
            err = "bad M1 close"; return false;
        }
        if (!(o == o) || !(hh == hh) || !(l == l) || !(cc == cc)) { err = "bad M1 price"; return false; }
        M1 b;
        b.ymd = y * 10000 + mo * 100 + d;
        b.minute = h * 60 + mi;
        b.open = o; b.high = hh; b.low = l; b.close = cc;
        bars.push_back(b);
    }
    if (first) { err = "empty M1 file"; return false; }
    return true;
}

int main(int argc, char** argv) {
    std::string bars_path, cal_path, params_path, out_path, summary_path;
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        if (a == "--bars" && i + 1 < argc) bars_path = argv[++i];
        else if (a == "--calendar" && i + 1 < argc) cal_path = argv[++i];
        else if (a == "--params" && i + 1 < argc) params_path = argv[++i];
        else if (a == "--out" && i + 1 < argc) out_path = argv[++i];
        else if (a == "--summary" && i + 1 < argc) summary_path = argv[++i];
        else {
            std::fprintf(stderr, "unknown argument: %s\n", a.c_str());
            std::fprintf(stderr, "usage: noisetrend_sim --bars X.csv --calendar C.csv --params P.txt --out trades.csv [--summary S.txt]\n");
            return 2;
        }
    }
    if (bars_path.empty() || cal_path.empty() || params_path.empty() || out_path.empty()) {
        std::fprintf(stderr, "usage: noisetrend_sim --bars X.csv --calendar C.csv --params P.txt --out trades.csv [--summary S.txt]\n");
        return 2;
    }
    std::string bars_text, cal_text, params_text, err;
    if (!read_file(bars_path, bars_text, err)) { std::fprintf(stderr, "error: %s\n", err.c_str()); return 2; }
    if (!read_file(cal_path, cal_text, err)) { std::fprintf(stderr, "error: %s\n", err.c_str()); return 2; }
    if (!read_file(params_path, params_text, err)) { std::fprintf(stderr, "error: %s\n", err.c_str()); return 2; }
    std::vector<M1> bars;
    if (!parse_m1_csv(bars_text, bars, err)) { std::fprintf(stderr, "error: %s\n", err.c_str()); return 2; }
    Params p;
    if (!parse_params(params_text, p, err)) { std::fprintf(stderr, "error: params: %s\n", err.c_str()); return 2; }
    Calendar c;
    if (!c.load_csv_text(cal_text, err)) { std::fprintf(stderr, "error: calendar: %s\n", err.c_str()); return 2; }
    Simulator sim(p, c);
    for (std::string::size_type i = 0; i < bars.size(); ++i) sim.on_m1(bars[i]);
    if (!bars.empty()) sim.finish(bars.back().ymd, bars.back().minute, bars.back().close);
    if (!write_file(out_path, trades_csv(sim.trades()), err)) {
        std::fprintf(stderr, "error: %s\n", err.c_str()); return 2;
    }
    if (!summary_path.empty()) {
        Summary s = summarize(sim.trades());
        int first_ymd = bars.empty() ? 0 : bars.front().ymd;
        int last_ymd = bars.empty() ? 0 : bars.back().ymd;
        long nb = (long)bars.size();
        std::string st = summary_text(s, p, "sim", "synthetic", first_ymd, last_ymd, nb,
            sim.model().full_sessions(), sim.model().tradable_days());
        if (!write_file(summary_path, st, err)) { std::fprintf(stderr, "error: %s\n", err.c_str()); return 2; }
    }
    return 0;
}
