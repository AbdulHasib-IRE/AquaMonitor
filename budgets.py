"""budgets.py - derived timing, data, energy and cost budgets. Every input is a datasheet value (cited in the paper),
a bench result, the project's bill of materials, or a stated assumption. Output: results/budgets.json"""
import json, openpyxl, math
from pathlib import Path
R = Path(__file__).resolve().parent / 'results'; S = json.load(open(R / 'stats.json')); B = {}

# ---- timing (firmware constants + DS18B20 maximum conversion time)
conv, chan = 750, 2 + 21 * 3
B['timing'] = {'ds18b20_conv_ms': conv, 'per_channel_ms': chan, 'cycle_ms': conv + 4 * chan, 'period_ms': 5000,
               'duty_pct': 100 * (conv + 4 * chan) / 5000, 'adc_reads_per_report': 4 * (1 + 2 * 21), 'reports_per_upload': 12,
               'cycle_no_probe_ms': 4 * chan}

# ---- application-layer data volume (bench, healthy day, 10 seeds)
h = S['healthy']; tok = 930; url = h['url_bytes']['mean']
body_day = h['body_bytes_day']['mean']; url_day = h['url_bytes_day']['mean']; resp_day = h['resp_bytes_day']['mean']
signin_req_day = 26 * (89 + 97)            # 26 sign-ins: 89-byte body + 97-byte URL (bench log)
tot = body_day + url_day + resp_day + signin_req_day
B['data'] = {'token_len_assumed': tok, 'url_fixed_bytes': url - tok, 'url_bytes': url, 'body_bytes_mean': h['body_bytes_mean']['mean'],
             'body_kb_day': body_day / 1000, 'url_kb_day': url_day / 1000, 'signin_kb_day': (resp_day + signin_req_day) / 1000,
             'total_mb_day': tot / 1e6, 'total_mb_30d': tot * 30 / 1e6, 'url_share_pct': 100 * url_day / tot, 'token_share_pct': 100 * (tok * 1440) / tot,
             'uploads_day': 1440, 'signins_day': 26}

# ---- energy (datasheet figures; lower bound because unlisted loads are left out)
def load(esp_ma, heater_w, turb_ma, tds_ma, eta_boost, modem_data_ma, duty):
    p5 = {'ESP32 (CPU on, radio off)': 5.0 * esp_ma / 1000, 'MQ-135 heater': heater_w, 'Turbidity sensor': 5.0 * turb_ma / 1000,
          'TDS board': 5.0 * tds_ma / 1000, 'DS18B20': 3.3 * 1.0 / 1000 * 0.75 / 5.0}
    modem_ma = 13.42 * (1 - duty) + modem_data_ma * duty
    comp = {k: v / eta_boost for k, v in p5.items()}; comp['SIM800L modem'] = 3.8 * modem_ma / 1000
    comp['_boost_loss'] = sum(p5.values()) * (1 / eta_boost - 1)
    return comp, sum(v for k, v in comp.items() if not k.startswith('_')), modem_ma
duty = (h['put_latency_mean_s']['mean'] * 1440 + 26 * h['put_latency_mean_s']['mean']) / 86400
nom, p_nom, modem_nom = load(49, 25 / 30, 40, 4.5, 0.85, 320.78, duty)
lo, p_lo, _ = load(30, 25 / 33, 40, 3.0, 0.93, 211.45, duty)
hi, p_hi, _ = load(68, 0.95, 40, 6.0, 0.80, 395.49, duty)
batt_wh = 2.6 * 3.7
E = {'modem_duty_pct': 100 * duty, 'modem_avg_ma': modem_nom, 'nominal_w': p_nom, 'low_w': p_lo, 'high_w': p_hi,
     'nominal_wh_day': 24 * p_nom, 'low_wh_day': 24 * p_lo, 'high_wh_day': 24 * p_hi, 'battery_wh': batt_wh,
     'autonomy_h': batt_wh / p_nom, 'autonomy_h_lo': batt_wh / p_hi, 'autonomy_h_hi': batt_wh / p_lo,
     'components_w': {k: v for k, v in nom.items() if not k.startswith('_')}, 'boost_loss_w': nom['_boost_loss'],
     'share_pct': {k: 100 * v / p_nom for k, v in nom.items() if not k.startswith('_')},
     'eta_harvest': 0.70, 'eta_boost': 0.85, 'heater_nominal_w': 25 / 30}
# what-if scenarios (derived, not implemented in the firmware)
def scen(esp_ma, heater, turb_ma):
    c, p, _ = load(esp_ma, 25 / 30 if heater else 0.0, turb_ma, 4.5, 0.85, 320.78, duty); return p
esp_sleep = 49 * (B['timing']['cycle_ms'] / 5000) + 0.8 * (1 - B['timing']['cycle_ms'] / 5000)
sc = {'A as built': p_nom, 'B heater off': scen(49, False, 40), 'C heater off, light sleep between reports': scen(esp_sleep, False, 40),
      'D as C, sensors powered only while sampling': scen(esp_sleep, False, 40 * B['timing']['cycle_ms'] / 5000)}
E['scenarios_w'] = sc; E['scenarios_wh_day'] = {k: 24 * v for k, v in sc.items()}; E['esp_sleep_avg_ma'] = esp_sleep
E['harvest_5w_wh_day'] = {str(H): 5 * H * 0.70 for H in (3, 4, 5)}
E['panel_needed_w'] = {k: {str(H): 24 * v / (H * 0.70) for H in (3, 4, 5)} for k, v in sc.items()}
E['coverage_5w_pct'] = {k: {str(H): 100 * 5 * H * 0.70 / (24 * v) for H in (3, 4, 5)} for k, v in sc.items()}
E['battery_14h_wh'] = {k: 14 * v for k, v in sc.items()}; E['battery_14h_ah'] = {k: 14 * v / 3.7 for k, v in sc.items()}
B['energy'] = E

# ---- cost from the project's bill of materials (listed shop prices, price check 25 Dec 2026)
wb = openpyxl.load_workbook(Path(__file__).resolve().parent / 'AquaMonitor-Bangladesh-Parts.xlsx'); ws = wb.active
items = []; sect = None
for r in ws.iter_rows(min_row=1, values_only=True):
    if r[0] == 'x': sect = r[1]; continue
    if sect and isinstance(r[2], (int, float)) and isinstance(r[5], (int, float)):
        packs = math.ceil(r[2] / r[3]); items.append({'section': sect, 'item': r[1], 'needed': r[2], 'per_pack': r[3], 'packs': packs, 'pack_bdt': r[5], 'cost_bdt': packs * r[5], 'shop': r[8], 'note': r[10]})
RATE = 125.1290   # Bangladesh Bank reference rate, 22 December 2026 (operation till 5 PM)
sec = {}
for it in items: sec[it['section']] = sec.get(it['section'], 0) + it['cost_bdt']
names = list(sec); core = sec[names[0]] + sec[names[1]]; total = sum(sec.values())
GROUP = {'Controller': ['ESP32'], 'Water sensors': ['pH meter', 'TDS', 'turbidity', 'DS18B20'], 'Gas sensor': ['MQ-135'],
         'Cellular link': ['SIM800L', 'SIM'], 'Solar supply': ['Solar panel', 'CN3791', '18650 Li-ion cell', 'MT3608', 'capacitor', 'protection board', 'battery holder'],
         'Passives and wiring': ['resistor', 'wire', 'jumper', 'prototype board']}
grp = {g: 0.0 for g in GROUP}; unmatched = []
for it in items:
    if it['section'] == names[2]: continue
    g = next((g for g, keys in GROUP.items() if any(k.lower() in it['item'].lower() for k in keys)), None)
    if g is None: unmatched.append(it['item'])
    else: grp[g] += it['cost_bdt']
assert not unmatched, unmatched
assert abs(sum(grp.values()) - core) < 1e-6
B['cost'] = {'rate_bdt_per_usd': RATE, 'rate_date': '22 December 2026', 'sections_bdt': sec, 'station_bdt': core, 'station_usd': core / RATE,
             'with_optional_bdt': total, 'with_optional_usd': total / RATE, 'optional_bdt': sec[names[2]], 'n_items': len(items),
             'groups_bdt': grp, 'groups_pct': {g: 100 * v / core for g, v in grp.items()}, 'items': items,
             'water_sensors_pct': 100 * grp['Water sensors'] / core}
json.dump(B, open(R / 'budgets.json', 'w'), indent=1)
print(json.dumps({k: v for k, v in B.items() if k != 'cost'}, indent=1)[:3800]); c = B['cost']
print({k: c[k] for k in ('sections_bdt', 'station_bdt', 'station_usd', 'with_optional_bdt', 'with_optional_usd', 'groups_bdt', 'groups_pct', 'n_items')})
