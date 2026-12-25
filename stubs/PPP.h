// Host model of the Arduino-ESP32 PPP class (library version 4.0.0 API) for a SIM800 modem.
#pragma once
#include "sim.h"
enum esp_modem_dce_mode_t { ESP_MODEM_MODE_COMMAND, ESP_MODEM_MODE_DATA };
enum ppp_modem_model_t { PPP_MODEM_GENERIC, PPP_MODEM_SIM800 };
class PPPClass {
 public:
  bool setApn(const char *apn) { apn_ = apn; return apn && apn[0]; }
  bool setPins(int8_t tx, int8_t rx) { tx_ = tx; rx_ = rx; return true; }
  bool begin(ppp_modem_model_t, uint8_t uart, int baud) { return sim::ppp_begin(uart, baud, tx_, rx_); }
  void end() { sim::ppp_end(); }
  bool attached() const { return sim::ppp_attached(); }
  bool sync() const { return sim::ppp_sync(); }
  bool hasIP() const { return sim::ppp_has_ip(); }
  bool mode(esp_modem_dce_mode_t m) { return sim::ppp_set_mode(m == ESP_MODEM_MODE_DATA); }
  esp_modem_dce_mode_t mode() const { return sim::ppp_data_mode() ? ESP_MODEM_MODE_DATA : ESP_MODEM_MODE_COMMAND; }
 private:
  const char *apn_ = nullptr; int8_t tx_ = -1, rx_ = -1;
};
extern PPPClass PPP;
