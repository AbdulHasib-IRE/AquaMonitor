// sim.cpp - implementation of the world model and the virtual-time scheduler.
#include "sim.h"
#include <algorithm>
#include <cmath>
#include <cstdarg>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <mutex>
#include <random>
#include <thread>

namespace sim {

World W;
static FILE *ev = nullptr, *bf = nullptr;
static std::mt19937_64 rng;

// ------------------------------------------------------------------ scheduler
struct Thread {
  int id; uint64_t wake = 0; bool done = false; std::condition_variable cv; std::thread th;
};
static std::mutex mu;
static std::vector<Thread *> threads;
static uint64_t now = 0;
static int current = 0;
static bool stopping = false;
static thread_local Thread *me = nullptr;

uint64_t now_ms() { return now; }
uint32_t millis32() { return (uint32_t)(now + W.millis_offset); }

static Thread *pick_next() {
  Thread *best = nullptr;
  for (Thread *t : threads)
    if (!t->done && (!best || t->wake < best->wake || (t->wake == best->wake && t->id < best->id))) best = t;
  return best;
}

void sleep_ms(uint32_t ms) {
  std::unique_lock<std::mutex> lk(mu);
  if (stopping && me->id != 0) throw Stop{};
  me->wake = now + ms;
  Thread *nx = pick_next();
  if (nx == me) { now = me->wake; return; }
  now = std::max(now, nx->wake);
  current = nx->id;
  nx->cv.notify_one();
  me->cv.wait(lk, [&] { return current == me->id; });
  if (stopping && me->id != 0) throw Stop{};
  now = std::max(now, me->wake);
}

bool spawn(void (*fn)(void *), const char *, uint32_t, void *arg, int) {
  std::unique_lock<std::mutex> lk(mu);
  Thread *t = new Thread();
  t->id = (int)threads.size();
  t->wake = now;
  threads.push_back(t);
  t->th = std::thread([t, fn, arg] {
    me = t;
    {
      std::unique_lock<std::mutex> l2(mu);
      t->cv.wait(l2, [&] { return current == t->id; });
    }
    bool stopped = stopping;
    if (!stopped) {
      try { fn(arg); } catch (Stop &) {}
    }
    std::unique_lock<std::mutex> l3(mu);
    t->done = true;
    Thread *nx = stopping ? threads[0] : pick_next();
    if (!stopping) now = std::max(now, nx->wake);
    current = nx->id;
    nx->cv.notify_one();
  });
  return true;
}

// ------------------------------------------------------------------ helpers
static double sched_at(const Sched &s, double t) {
  double v = s.front().second;
  for (auto &p : s) { if (p.first <= t) v = p.second; else break; }
  return v;
}
static bool in_win(const Windows &w, double t) {
  for (auto &p : w) if (t >= p.first && t < p.second) return true;
  return false;
}
static bool win_between(const Windows &w, double a, double b) {   // any window overlapping (a, b]
  for (auto &p : w) if (p.first < b && p.second > a) return true;
  return false;
}
static Sched parse_sched(const char *v) {
  Sched s; const char *p = v;
  while (*p) {
    char *e; double t = strtod(p, &e); if (*e != ':') { fprintf(stderr, "bad schedule %s\n", v); exit(2); }
    double x = strtod(e + 1, &e); s.push_back({t, x}); p = (*e == ',') ? e + 1 : e;
  }
  return s;
}
static void logev(const char *type, const char *fmt, ...) __attribute__((format(printf, 2, 3)));
static void logev(const char *type, const char *fmt, ...) {
  if (!ev) return;
  fprintf(ev, "%llu\t%s\t", (unsigned long long)now, type);
  va_list ap; va_start(ap, fmt); vfprintf(ev, fmt, ap); va_end(ap);
  fputc('\n', ev);
}

void init(int argc, char **argv) {
  for (int i = 1; i < argc; ++i) {
    char *eq = strchr(argv[i], '=');
    if (!eq) { fprintf(stderr, "bad arg %s\n", argv[i]); exit(2); }
    std::string k(argv[i], eq - argv[i]); const char *v = eq + 1;
#define NUM(name) else if (k == #name) W.name = strtod(v, nullptr)
    if (k == "out") W.out = v;
    else if (k == "bursts") W.bursts = v;
    else if (k == "seed") W.seed = strtoull(v, nullptr, 10);
    else if (k == "millis_offset") W.millis_offset = strtoull(v, nullptr, 10);
    else if (k == "pin34") W.pin34 = parse_sched(v);
    else if (k == "pin35") W.pin35 = parse_sched(v);
    else if (k == "pin32") W.pin32 = parse_sched(v);
    else if (k == "pin33") W.pin33 = parse_sched(v);
    else if (k == "temp") W.temp = parse_sched(v);
    else if (k == "radio_out") W.radio_out = parse_sched(v);
    else if (k == "ip_out") W.ip_out = parse_sched(v);
    else if (k == "signin_fail") W.signin_fail = parse_sched(v);
    else if (k == "rule_deny") W.rule_deny = parse_sched(v);
    else if (k == "db_root") W.db_root = v;
    NUM(dur_s); NUM(log); NUM(noise_mv); NUM(spike_p); NUM(spike_mv); NUM(adc_fs_mv); NUM(ds_conv_ms);
    NUM(modem_present); NUM(t_begin_ms); NUM(t_mode_ms); NUM(t_ip_ms); NUM(t_wifi_ms); NUM(rtt_ms); NUM(rtt_sigma);
    NUM(k_rtt); NUM(server_ms); NUM(token_life_s); NUM(token_len); NUM(ntp_fail); NUM(ntp_ms); NUM(big_signin);
    else { fprintf(stderr, "unknown key %s\n", k.c_str()); exit(2); }
#undef NUM
  }
  rng.seed(W.seed);
  if (W.log > 0) ev = fopen(W.out.c_str(), "w");
  if (!W.bursts.empty()) bf = fopen(W.bursts.c_str(), "w");
  Thread *t = new Thread(); t->id = 0; threads.push_back(t); me = t; current = 0;
}

void finish() {
  {
    std::unique_lock<std::mutex> lk(mu);
    stopping = true;
    for (Thread *t : threads) {
      if (t->id == 0 || t->done) continue;
      current = t->id;
      t->cv.notify_one();
      me->cv.wait(lk, [&] { return t->done && current == 0; });
    }
  }
  for (Thread *t : threads) if (t->th.joinable()) t->th.join();
  if (ev) fclose(ev);
  if (bf) fclose(bf);
  printf("{\"dur_s\":%.0f,\"samples\":%llu,\"serial_lines\":%llu,\"http\":%llu,\"http_fail\":%llu,\"signins\":%llu,"
         "\"signin_ok\":%llu,\"puts\":%llu,\"writes\":%llu,\"denied\":%llu,\"body_bytes\":%llu,\"url_bytes\":%llu,"
         "\"resp_bytes\":%llu,\"invalid_payload\":%llu,\"adc_bits\":%d,\"adc_atten\":%d}\n",
         W.dur_s, (unsigned long long)W.samples, (unsigned long long)W.serial_lines, (unsigned long long)W.http,
         (unsigned long long)W.http_fail, (unsigned long long)W.signins, (unsigned long long)W.signin_ok,
         (unsigned long long)W.puts, (unsigned long long)W.writes, (unsigned long long)W.denied,
         (unsigned long long)W.body_bytes, (unsigned long long)W.url_bytes, (unsigned long long)W.resp_bytes,
         (unsigned long long)W.invalid_payload, W.adc_bits, W.adc_atten);
}

// ------------------------------------------------------------------ serial
void serial(const char *line) {
  W.serial_lines++;
  bool sample = line[0] == '{';
  if (sample ? W.log >= 2 : W.log >= 1) logev(sample ? "SMP" : "SER", "%s", line);
}

// ------------------------------------------------------------------ ADC
static const Sched &pin_sched(uint8_t pin) {
  switch (pin) { case 34: return W.pin34; case 35: return W.pin35; case 32: return W.pin32; default: return W.pin33; }
}
static double pin_draw(uint8_t pin) {
  double v = sched_at(pin_sched(pin), now / 1000.0);
  if (W.noise_mv > 0) v += std::normal_distribution<double>(0, W.noise_mv)(rng);
  if (W.spike_p > 0 && std::uniform_real_distribution<double>(0, 1)(rng) < W.spike_p)
    v += (std::uniform_int_distribution<int>(0, 1)(rng) ? 1 : -1) * W.spike_mv;
  return std::min(std::max(v, 0.0), W.adc_fs_mv);
}
uint16_t adc_raw(uint8_t pin) {
  double v = pin_draw(pin);
  long r = lround(v * 4095.0 / W.adc_fs_mv);
  return (uint16_t)std::min(std::max(r, 0L), 4095L);
}
static std::map<int, std::vector<double>> burst;
uint32_t adc_mv(uint8_t pin) {
  double v = pin_draw(pin);
  uint32_t mv = (uint32_t)lround(v);
  if (bf) {
    auto &b = burst[pin];
    b.push_back(mv);
    if (b.size() == 21) {
      double mean = 0; for (double x : b) mean += x; mean /= 21.0;
      std::vector<double> s(b); std::sort(s.begin(), s.end());
      fprintf(bf, "%llu,%d,%.1f,%.0f,%.4f,%.0f\n", (unsigned long long)now, pin,
              sched_at(pin_sched(pin), now / 1000.0), s[10], mean, b[0]);
      b.clear();
    }
  }
  return mv;
}

// ------------------------------------------------------------------ DS18B20
bool probe_present() { return sched_at(W.temp, now / 1000.0) > -200; }
float probe_temp() { return (float)sched_at(W.temp, now / 1000.0); }

// ------------------------------------------------------------------ queue
Queue *q_create(size_t, size_t item) { Queue *q = new Queue(); q->item = item; q->buf.resize(item); return q; }
int q_overwrite(Queue *q, const void *item) {
  memcpy(q->buf.data(), item, q->item); q->has = true; q->t_put = now; W.samples++; return 1;
}
int q_peek(Queue *q, void *out, uint32_t ticks) {
  uint32_t waited = 0;
  while (!q->has) { if (waited >= ticks) return 0; sleep_ms(10); waited += 10; }
  memcpy(out, q->buf.data(), q->item); W.last_peek_t = q->t_put; return 1;
}
void q_delete(Queue *q) { delete q; }

// ------------------------------------------------------------------ PPP (SIM800 over UART)
static bool started = false, data_mode = false; static uint64_t ip_since = UINT64_MAX;
static bool coverage() { return !in_win(W.radio_out, now / 1000.0); }
bool ppp_begin(int, int, int, int) {
  if (!W.modem_present) { sleep_ms(W.t_nomodem_ms); return false; }
  sleep_ms(W.t_begin_ms); started = true; data_mode = false; ip_since = UINT64_MAX;
  logev("PPP", "begin"); return true;
}
void ppp_end() { started = false; data_mode = false; ip_since = UINT64_MAX; logev("PPP", "end"); }
bool ppp_attached() { return started && coverage(); }
bool ppp_sync() { sleep_ms(100); return W.modem_present; }
bool ppp_data_mode() { return data_mode; }
bool ppp_has_ip() {
  if (!started || !data_mode || ip_since == UINT64_MAX) return false;
  if (now < ip_since) return false;
  if (win_between(W.radio_out, ip_since / 1000.0, now / 1000.0) || !coverage()) { ip_since = UINT64_MAX; logev("PPP", "link_lost"); return false; }
  return true;
}
bool ppp_set_mode(bool data) {
  if (!started) return false;
  sleep_ms(W.t_mode_ms);
  if (data) {
    if (!coverage()) return false;
    data_mode = true; ip_since = now + W.t_ip_ms; logev("PPP", "data"); return true;
  }
  data_mode = false; ip_since = UINT64_MAX; logev("PPP", "command"); return true;
}

// ------------------------------------------------------------------ Wi-Fi
static uint64_t wifi_at = UINT64_MAX;
void wifi_begin() { wifi_at = coverage() ? now + W.t_wifi_ms : UINT64_MAX; }
bool wifi_up() {
  if (wifi_at == UINT64_MAX || now < wifi_at) return false;
  if (win_between(W.radio_out, wifi_at / 1000.0, now / 1000.0) || !coverage()) { wifi_at = UINT64_MAX; return false; }
  return true;
}
static bool net_up() { return ppp_has_ip() || wifi_up(); }

// ------------------------------------------------------------------ clock
static uint64_t ntp_at = UINT64_MAX;
void ntp_request() { if (!W.ntp_fail && net_up() && ntp_at == UINT64_MAX) ntp_at = now + W.ntp_ms; }
long wall_clock() { return now >= ntp_at ? 1798150000L + (long)(now / 1000) : (long)(now / 1000); }

// ------------------------------------------------------------------ HTTPS endpoints
static std::map<std::string, uint64_t> tokens; static uint64_t token_serial = 0;

static std::vector<std::string> top_keys(const std::string &j) {       // keys of the top-level JSON object
  std::vector<std::string> keys; int depth = 0; bool in_str = false, esc = false; std::string cur; bool expect_key = false;
  for (char c : j) {
    if (in_str) {
      if (esc) { esc = false; cur += c; }
      else if (c == '\\') esc = true;
      else if (c == '"') { in_str = false; if (depth == 1 && expect_key) { keys.push_back(cur); expect_key = false; } }
      else cur += c;
      continue;
    }
    if (c == '"') { in_str = true; cur.clear(); }
    else if (c == '{' || c == '[') { depth++; if (depth == 1) expect_key = true; }
    else if (c == '}' || c == ']') depth--;
    else if (c == ',' && depth == 1) expect_key = true;
  }
  return keys;
}
static bool rule_validate(const std::string &body) {   // .validate of AquaMonitor.rules.json
  auto k = top_keys(body);
  for (const char *need : {"updatedAt", "temperature", "ph", "tds", "turbidity", "mq135"})
    if (std::find(k.begin(), k.end(), need) == k.end()) return false;
  return body.find("\"updatedAt\":{\".sv\":\"timestamp\"}") != std::string::npos;   // server value resolves to a number
}

int https(int method, const std::string &url, const std::string &body, int timeout_ms, int txbuf, std::string &resp) {
  W.http++;
  uint64_t t0 = now; const char *kind = "other"; int status = -1;
  bool signin = url.find("https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=") == 0;
  std::string put_prefix = W.db_root + "/sensors/esp32_01/latest.json?print=silent&auth=";
  bool put = url.find(put_prefix) == 0;
  kind = signin ? "signin" : put ? "put" : "other";
  double rtt = W.rtt_ms * std::exp(std::normal_distribution<double>(0, W.rtt_sigma)(rng));
  uint32_t latency = (uint32_t)lround(W.k_rtt * rtt + W.server_ms);
  if (!net_up()) { sleep_ms(50); }
  else if (in_win(W.ip_out, now / 1000.0) || (int)url.size() + 256 > txbuf) { sleep_ms(timeout_ms); }
  else if (latency >= (uint32_t)timeout_ms || win_between(W.radio_out, now / 1000.0, (now + latency) / 1000.0) ||
           win_between(W.ip_out, now / 1000.0, (now + latency) / 1000.0)) { sleep_ms(timeout_ms); }
  else {
    sleep_ms(latency);
    if (signin) {
      W.signins++;
      bool ok = method == 1 && body.find("\"email\":\"") != std::string::npos && body.find("\"password\":\"") != std::string::npos &&
                body.find("\"returnSecureToken\":true") != std::string::npos && !in_win(W.signin_fail, now / 1000.0);
      if (!ok) { status = 400; resp = "{\"error\":{\"code\":400,\"message\":\"INVALID_LOGIN_CREDENTIALS\"}}"; }
      else {
        char head[64]; snprintf(head, sizeof head, "tok%llu.", (unsigned long long)++token_serial);
        std::string tok(head); tok.append(W.token_len > (int)tok.size() ? W.token_len - tok.size() : 0, 'x');
        tokens[tok] = now; W.signin_ok++; status = 200;
        resp = "{\"kind\":\"identitytoolkit#VerifyPasswordResponse\",";
        if (W.big_signin) { resp += "\"padding\":\""; resp.append(9000, 'p'); resp += "\","; }
        resp += "\"localId\":\"DEVICEUID\",\"email\":\"device@example.com\",\"displayName\":\"\",\"idToken\":\"" + tok +
                "\",\"registered\":true,\"refreshToken\":\"" + std::string(240, 'r') + "\",\"expiresIn\":\"3600\"}";
      }
    } else if (put) {
      W.puts++;
      std::string tok = url.substr(put_prefix.size());
      auto it = tokens.find(tok);
      bool auth = method == 2 && it != tokens.end() && (now - it->second) / 1000.0 < W.token_life_s && !in_win(W.rule_deny, now / 1000.0);
      bool valid = rule_validate(body);
      if (!valid) W.invalid_payload++;
      if (!auth || !valid) { status = 401; resp = "{\"error\":\"Permission denied\"}"; W.denied++; }
      else {
        status = 204; W.writes++; W.body_bytes += body.size(); W.url_bytes += url.size();
        logev("WR", "%llu\t%zu\t%zu", (unsigned long long)W.last_peek_t, body.size(), url.size());
      }
    } else { status = 404; resp = "{\"error\":\"not found\"}"; }
  }
  if (status < 0) W.http_fail++;
  W.resp_bytes += resp.size();
  logev("HTTP", "%s\t%d\t%llu\t%zu\t%zu\t%zu", kind, status, (unsigned long long)t0, url.size(), body.size(), resp.size());
  return status;
}

}  // namespace sim
