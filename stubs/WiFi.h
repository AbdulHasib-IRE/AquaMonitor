// Host model of the WiFi station calls used by the sketch when USE_SIM800L is 0.
#pragma once
#include "sim.h"
enum { WL_IDLE_STATUS = 0, WL_CONNECTED = 3, WL_DISCONNECTED = 6 };
enum { WIFI_STA = 1 };
class WiFiClass {
 public:
  int status() { return sim::wifi_up() ? WL_CONNECTED : WL_DISCONNECTED; }
  void mode(int) {}
  void begin(const char *, const char *) { sim::wifi_begin(); }
};
extern WiFiClass WiFi;
