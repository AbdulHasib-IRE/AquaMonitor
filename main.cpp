// main.cpp - runs the AquaMonitor sketch on the host against the world model.
// The sketch file is included as it is; only its "User settings" block is filled per build.
#include <cstdarg>
#include "Arduino.h"
#include "PPP.h"
#include "WiFi.h"
SerialClass Serial; NetworkClass Network; PPPClass PPP; WiFiClass WiFi;
#include SKETCH
int main(int argc, char **argv) {
  sim::init(argc, argv);
  setup();
  while (sim::now_ms() < (uint64_t)(sim::W.dur_s * 1000.0)) loop();
  sim::finish();
  return 0;
}
