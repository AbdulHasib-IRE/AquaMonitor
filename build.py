"""build.py - make configured copies of the sketch and compile each for the host bench.
Only the 'User settings' block is edited (as a user would); ablation builds also change the
retry policy lines. Every replacement asserts exactly one match."""
import re, subprocess, sys, hashlib
from pathlib import Path
HERE = Path(__file__).resolve().parent
SRC = (HERE / 'AquaMonitor.ino').read_text()
OUT = HERE / 'builds'; OUT.mkdir(exist_ok=True)
DB = 'https://example-default-rtdb.asia-southeast1.firebasedatabase.app'

def sub1(text, old, new):
    assert text.count(old) == 1, (old, text.count(old))
    return text.replace(old, new)

def settings(text, **kw):
    for name, val in kw.items():
        pat = {
            'USE_SIM800L': (r'#define USE_SIM800L 1 ', f'#define USE_SIM800L {val} '),
            'APN': ('const char APN[]             = "";', f'const char APN[]             = "{val}";'),
            'WIFI_SSID': ('const char WIFI_SSID[]       = "";', f'const char WIFI_SSID[]       = "{val}";'),
            'WIFI_PASSWORD': ('const char WIFI_PASSWORD[]   = "";', f'const char WIFI_PASSWORD[]   = "{val}";'),
            'DATABASE_URL': ('const char DATABASE_URL[]    = "";', f'const char DATABASE_URL[]    = "{val}";'),
            'FIREBASE_API_KEY': ('const char FIREBASE_API_KEY[]= "";', f'const char FIREBASE_API_KEY[]= "{val}";'),
            'DEVICE_EMAIL': ('const char DEVICE_EMAIL[]    = "";', f'const char DEVICE_EMAIL[]    = "{val}";'),
            'DEVICE_PASSWORD': ('const char DEVICE_PASSWORD[] = "";', f'const char DEVICE_PASSWORD[] = "{val}";'),
            'PH': ('const float PH_A = 7.00f, PH_A_MV = 0;\nconst float PH_B = 4.00f, PH_B_MV = 0;', val),
            'TURB': ('const float TURB_A_NTU = 0,   TURB_A_MV = 0;\nconst float TURB_B_NTU = 100, TURB_B_MV = 0;', val),
            'TDS_SEN0244': ('const bool TDS_SEN0244 = true;', f'const bool TDS_SEN0244 = {val};'),
        }[name]
        text = sub1(text, pat[0], pat[1])
    return text

CRED = dict(DATABASE_URL=DB, FIREBASE_API_KEY='PLACEHOLDER_WEB_API_KEY', DEVICE_EMAIL='device@example.com', DEVICE_PASSWORD='placeholder-password')
# Illustrative calibration constants (bench only): pH 7.00 at 2500 mV and pH 4.00 at 3030 mV;
# turbidity 0 NTU at 4200 mV and 100 NTU at 4000 mV. Status logic does not depend on these values.
CAL = dict(PH='const float PH_A = 7.00f, PH_A_MV = 2500;\nconst float PH_B = 4.00f, PH_B_MV = 3030;',
           TURB='const float TURB_A_NTU = 0,   TURB_A_MV = 4200;\nconst float TURB_B_NTU = 100, TURB_B_MV = 4000;')
RETRY_OLD = 'backoffMs = backoffMs < 150000 ? backoffMs * 2 : 300000;'
BUILDS = {
    'blank': lambda t: t,                                             # as shipped
    'gprs': lambda t: settings(t, APN='internet', **CRED, **CAL),     # configured, GPRS
    'gprs_uncal': lambda t: settings(t, APN='internet', **CRED),      # configured, calibration left at zero
    'gprs_tdsraw': lambda t: settings(t, APN='internet', TDS_SEN0244='false', **CRED, **CAL),
    'wifi': lambda t: settings(t, USE_SIM800L='0', WIFI_SSID='bench-ssid', WIFI_PASSWORD='bench-pass', **CRED, **CAL),
    'url_http': lambda t: settings(t, APN='internet', **{**CRED, 'DATABASE_URL': DB.replace('https://', 'http://')}, **CAL),
    'url_path': lambda t: settings(t, APN='internet', **{**CRED, 'DATABASE_URL': DB + '/sensors'}, **CAL),
    'url_char': lambda t: settings(t, APN='internet', **{**CRED, 'DATABASE_URL': DB.replace('example-default', 'exa mple')}, **CAL),
    'url_slash': lambda t: settings(t, APN='internet', **{**CRED, 'DATABASE_URL': DB + '//'}, **CAL),
    'no_apn': lambda t: settings(t, **CRED, **CAL),
    'no_key': lambda t: settings(t, APN='internet', **{**CRED, 'FIREBASE_API_KEY': ''}, **CAL),
    # ablation builds of the retry policy (same sketch, one line changed)
    # correction build: the temperature child is valid only inside the range the TDS compensation uses (one line changed)
    'temp_bound': lambda t: sub1(settings(t, APN='internet', **CRED, **CAL), 't >= -55 && t <= 125', 't >= 0 && t <= 55'),
    'retry_fixed15': lambda t: sub1(settings(t, APN='internet', **CRED, **CAL), RETRY_OLD, 'backoffMs = 15000;'),
    'retry_fixed300': lambda t: sub1(sub1(settings(t, APN='internet', **CRED, **CAL), RETRY_OLD, 'backoffMs = 300000;'),
                                     'uint32_t backoffMs = 15000;', 'uint32_t backoffMs = 300000;').replace('backoffMs = 15000;\n      uint32_t elapsed', 'backoffMs = 300000;\n      uint32_t elapsed'),
}
FLAGS = ['-std=gnu++17', '-O2', '-pthread', '-Istubs', '-IArduinoJson/src', '-DARDUINO=10819',
         '-DARDUINOJSON_ENABLE_ARDUINO_STREAM=0', '-DARDUINOJSON_ENABLE_ARDUINO_PRINT=0', '-DARDUINOJSON_ENABLE_PROGMEM=0',
         '-DARDUINOJSON_ENABLE_STD_STRING=0', '-DARDUINOJSON_ENABLE_STD_STREAM=0', '-Wall', '-Wno-unused-function']
names = sys.argv[1:] or list(BUILDS)
subprocess.run(['g++', *FLAGS, '-c', 'sim.cpp', '-o', 'builds/sim.o'], check=True)
for n in names:
    code = BUILDS[n](SRC)
    # the logic below the settings block must be byte-identical to the project file unless it is an ablation build
    tail = lambda s: s.split('// -------------------- End user settings --------------------')[1]
    same = tail(code) == tail(SRC)
    (OUT / f'{n}.ino').write_text(code)
    r = subprocess.run(['g++', *FLAGS, f'-DSKETCH="builds/{n}.ino"', '-x', 'c++', 'main.cpp', '-x', 'none', 'builds/sim.o', '-o', f'builds/{n}'],
                       capture_output=True, text=True)
    print(f"{n:16s} logic_identical={same} rc={r.returncode} {r.stderr.strip()[:1500]}")
print('sketch sha256', hashlib.sha256(SRC.encode()).hexdigest()[:16])
