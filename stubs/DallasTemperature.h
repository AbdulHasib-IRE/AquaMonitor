// Host model of DallasTemperature 4.x as used by the sketch (externally powered probe,
// waitForConversion = true): a present probe holds the bus for the 12-bit conversion time,
// an absent probe returns at once and reads DEVICE_DISCONNECTED_C.
#pragma once
#include "OneWire.h"
#include "sim.h"
#define DEVICE_DISCONNECTED_C -127
class DallasTemperature {
 public:
  explicit DallasTemperature(OneWire *) {}
  void begin() {}
  void requestTemperatures() { if (sim::probe_present()) sim::sleep_ms(sim::W.ds_conv_ms); }
  float getTempCByIndex(uint8_t) { return sim::probe_present() ? sim::probe_temp() : (float)DEVICE_DISCONNECTED_C; }
};
