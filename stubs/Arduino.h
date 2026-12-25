// Host replacement for the Arduino-ESP32 core, used only by the test bench.
// Time is a virtual millisecond counter; millis() is 32 bits wide as on the ESP32.
#pragma once
#include <time.h>
#include <cmath>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <cctype>
#include <string>
#include "sim.h"

using std::isfinite;
typedef uint8_t byte;

class String {
  std::string s_;
 public:
  String() {}
  String(const char *p) : s_(p ? p : "") {}
  String(const std::string &p) : s_(p) {}
  String &operator=(const char *p) { s_ = p ? p : ""; return *this; }
  const char *c_str() const { return s_.c_str(); }
  unsigned int length() const { return (unsigned int)s_.size(); }
  bool concat(const char *p) { if (p) s_ += p; return true; }
  bool concat(const char *p, unsigned int n) { if (p) s_.append(p, n); return true; }
  String &operator+=(const char *p) { concat(p); return *this; }
  String &operator+=(const String &o) { s_ += o.s_; return *this; }
  String &operator+=(char c) { s_ += c; return *this; }
  char operator[](unsigned int i) const { return i < s_.size() ? s_[i] : 0; }
  void trim() {
    size_t a = 0, b = s_.size();
    while (a < b && isspace((unsigned char)s_[a])) ++a;
    while (b > a && isspace((unsigned char)s_[b - 1])) --b;
    s_ = s_.substr(a, b - a);
  }
  bool startsWith(const char *p) const { return s_.rfind(p, 0) == 0; }
  bool endsWith(const char *p) const {
    size_t n = strlen(p);
    return s_.size() >= n && s_.compare(s_.size() - n, n, p) == 0;
  }
  void remove(unsigned int i) { if (i < s_.size()) s_.erase(i); }
  friend String operator+(const String &a, const char *b) { String r(a); r.concat(b); return r; }
  friend String operator+(const String &a, const String &b) { String r(a); r.s_ += b.s_; return r; }
  const std::string &std() const { return s_; }
};

struct SerialClass {
  void begin(unsigned long) {}
  void println(const char *p) { sim::serial(p); }
  void println(const String &p) { sim::serial(p.c_str()); }
  void printf(const char *fmt, ...) __attribute__((format(printf, 2, 3))) {
    char buf[2048];
    va_list ap; va_start(ap, fmt); vsnprintf(buf, sizeof buf, fmt, ap); va_end(ap);
    size_t n = strlen(buf);
    while (n && (buf[n - 1] == '\n' || buf[n - 1] == '\r')) buf[--n] = 0;
    sim::serial(buf[0] == '\n' ? buf + 1 : buf);
  }
};
extern SerialClass Serial;

inline uint32_t millis() { return sim::millis32(); }
inline void delay(uint32_t ms) { sim::sleep_ms(ms); }
inline void yield() {}
inline bool isAlphaNumeric(int c) { return isalnum(c) != 0; }

enum adc_attenuation_t { ADC_0db, ADC_2_5db, ADC_6db, ADC_11db };
inline void analogReadResolution(uint8_t bits) { sim::W.adc_bits = bits; }
inline void analogSetAttenuation(adc_attenuation_t a) { sim::W.adc_atten = (int)a; }
inline uint16_t analogRead(uint8_t pin) { return sim::adc_raw(pin); }
inline uint32_t analogReadMilliVolts(uint8_t pin) { return sim::adc_mv(pin); }

// ---- FreeRTOS subset used by the sketch
typedef sim::Queue *QueueHandle_t;
typedef void *TaskHandle_t;
typedef int BaseType_t;
typedef uint32_t TickType_t;
#define pdTRUE 1
#define pdPASS 1
#define pdMS_TO_TICKS(x) ((TickType_t)(x))
inline QueueHandle_t xQueueCreate(size_t len, size_t item) { return sim::q_create(len, item); }
inline BaseType_t xQueueOverwrite(QueueHandle_t q, const void *item) { return sim::q_overwrite(q, item); }
inline BaseType_t xQueuePeek(QueueHandle_t q, void *out, TickType_t ticks) { return sim::q_peek(q, out, ticks); }
inline void vQueueDelete(QueueHandle_t q) { sim::q_delete(q); }
inline BaseType_t xTaskCreate(void (*fn)(void *), const char *name, uint32_t stack, void *arg, int prio, TaskHandle_t *h) {
  (void)h; return sim::spawn(fn, name, stack, arg, prio) ? pdPASS : 0;
}

struct NetworkClass { bool begin() { return true; } };
extern NetworkClass Network;

// ---- clock used for certificate date checks
#define CONFIG_MBEDTLS_HAVE_TIME_DATE 1
inline time_t sim_time_fn(time_t *) { return sim::wall_clock(); }
#define time(x) sim_time_fn(x)
inline void configTime(long, int, const char *, const char *) { sim::ntp_request(); }
