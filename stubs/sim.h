// sim.h - world model and virtual-time scheduler of the AquaMonitor host test bench.
// Every parameter below is a stated modelling assumption (see bench_settings in the paper).
#pragma once
#include <cstdint>
#include <cstddef>
#include <string>
#include <vector>
#include <utility>

namespace sim {

typedef std::vector<std::pair<double, double>> Sched;   // (time s, value) step function
typedef std::vector<std::pair<double, double>> Windows; // [start s, end s)

struct World {
  // run control
  double dur_s = 600; uint64_t seed = 1; int log = 1; std::string out = "events.tsv", bursts = "";
  uint64_t millis_offset = 0;
  // ADC model
  int adc_bits = 0, adc_atten = -1;
  Sched pin34{{0, 1250}}, pin35{{0, 1000}}, pin32{{0, 2000}}, pin33{{0, 600}}; // pin mV
  double noise_mv = 0, spike_p = 0, spike_mv = 200, adc_fs_mv = 3300;
  // DS18B20 model (value <= -200 means probe absent)
  Sched temp{{0, 25.0}}; uint32_t ds_conv_ms = 750;
  // modem / PPP model
  bool modem_present = true; uint32_t t_begin_ms = 1000, t_mode_ms = 1000, t_ip_ms = 3000, t_nomodem_ms = 1500;
  Windows radio_out, ip_out;
  // Wi-Fi model
  uint32_t t_wifi_ms = 4000;
  // HTTPS / Firebase model
  double rtt_ms = 800, rtt_sigma = 0.35; int k_rtt = 5; uint32_t server_ms = 150;
  double token_life_s = 3600; int token_len = 930;
  Windows signin_fail, rule_deny; bool ntp_fail = false; uint32_t ntp_ms = 1500; bool big_signin = false;
  std::string db_root = "https://example-default-rtdb.asia-southeast1.firebasedatabase.app";
  // counters
  uint64_t samples = 0, serial_lines = 0, http = 0, http_fail = 0, signins = 0, signin_ok = 0, puts = 0, writes = 0,
           denied = 0, body_bytes = 0, url_bytes = 0, resp_bytes = 0, invalid_payload = 0;
  uint64_t last_peek_t = 0;
};
extern World W;

struct Queue { size_t item = 0; std::vector<char> buf; bool has = false; uint64_t t_put = 0; };

// scheduler
struct Stop {};
void init(int argc, char **argv);
void finish();
uint64_t now_ms();
uint32_t millis32();
void sleep_ms(uint32_t ms);
bool spawn(void (*fn)(void *), const char *name, uint32_t stack, void *arg, int prio);
// devices
void serial(const char *line);
uint16_t adc_raw(uint8_t pin);
uint32_t adc_mv(uint8_t pin);
bool probe_present();
float probe_temp();
Queue *q_create(size_t len, size_t item);
int q_overwrite(Queue *q, const void *item);
int q_peek(Queue *q, void *out, uint32_t ticks);
void q_delete(Queue *q);
bool ppp_begin(int uart, int baud, int tx, int rx);
void ppp_end();
bool ppp_attached();
bool ppp_sync();
bool ppp_has_ip();
bool ppp_set_mode(bool data);
bool ppp_data_mode();
bool wifi_up();
void wifi_begin();
long wall_clock();
void ntp_request();
int https(int method, const std::string &url, const std::string &body, int timeout_ms, int txbuf, std::string &resp);

}  // namespace sim
