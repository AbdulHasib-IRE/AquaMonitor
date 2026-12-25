# AquaMonitor firmware and host test bench

Firmware of the AquaMonitor pond water-quality node (ESP32-WROOM-32, SIM800L GPRS modem, Firebase Realtime
Database) together with the host test bench that runs the unmodified sketch on a workstation, and the result
files the bench produced.

All results in `results/` are host-test results or values derived from datasheets and listed prices.
None of them was measured on the hardware.

## Contents

| File | What it is |
|---|---|
| `AquaMonitor.ino` | The firmware. All credentials and calibration constants are blank. |
| `AquaMonitor.rules.json` | Realtime Database rules for the device path. |
| `AquaMonitor-Bangladesh-Parts.xlsx` | Bill of materials with listed prices (BDT). |
| `stubs/` | Replacement headers for the Arduino core, OneWire, DallasTemperature, PPP, WiFi and the HTTP client. |
| `sim.cpp`, `main.cpp` | Virtual 32-bit millisecond clock, two-task scheduler, modelled modem, database, converter and probe. |
| `build.py` | Makes the configured copies of the sketch and compiles them; checks that the logic below the settings block is unchanged. |
| `exp_checks.py` | 25 scripted behaviour checks. |
| `exp_runs.py` | Filter study, healthy-day runs, outage runs, closed-form check, soak runs, sensitivity series, transfer sweep. |
| `exp_fix.py` | One-line correction of the temperature validity test, run beside the project firmware on the same inputs. |
| `analyse.py` | Means, 95% intervals, paired tests, Holm correction, effect sizes, equivalence test. |
| `budgets.py` | Power, energy, data and cost budgets. |
| `results/` | Frozen output of the scripts above. |

## Settings to fill in before flashing

`APN`, `WIFI_SSID`, `WIFI_PASSWORD`, `FIREBASE_API_KEY`, `DEVICE_EMAIL`, `DEVICE_PASSWORD`, the database
address and the calibration constants at the top of `AquaMonitor.ino`. Keep them out of any public copy.

## Running the bench

Requirements: g++ 13 or newer, Python 3.10 or newer with `numpy`, `scipy`, `pandas` and `openpyxl`,
and ArduinoJson 7.3.2 placed in this folder:

```
git clone --branch v7.3.2 --depth 1 https://github.com/bblanchon/ArduinoJson.git
python3 build.py
python3 exp_checks.py
python3 exp_runs.py
python3 exp_fix.py
python3 analyse.py
python3 budgets.py
```

`exp_runs.py` accepts the names of single experiments (`filter healthy outage closed soak sens transfer`).
Every run is seeded, so the files in `results/` are reproduced exactly; `payload_sizes.json` may name a
different example among the reports of maximum length.

The bench talks to no network and to no third-party account; the database address in the test builds is a placeholder.

## Licence

MIT, see `LICENSE`.
