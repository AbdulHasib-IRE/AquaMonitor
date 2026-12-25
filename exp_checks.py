"""exp_checks.py - scripted behaviour checks of the AquaMonitor firmware on the host bench.
Each check ends in PASS or FAIL with the evidence it read. Output: results/checks.csv, results/payload_sizes.json"""
import csv, json, subprocess, itertools
from pathlib import Path
B = Path(__file__).resolve().parent; R = B / 'results'; R.mkdir(exist_ok=True); (B / 'runs').mkdir(exist_ok=True)
_n = itertools.count()
ALL_BODIES = []

def run(build, **kw):
    out = B / 'runs' / f'chk_{next(_n)}.tsv'
    args = [str(B / 'builds' / build), f'out={out}', 'log=2'] + [f'{k}={v}' for k, v in kw.items()]
    p = subprocess.run(args, capture_output=True, text=True, check=True)
    summ = json.loads(p.stdout.strip().splitlines()[-1])
    ev = []
    for line in out.read_text().splitlines():
        parts = line.split('\t')
        if len(parts) >= 2 and parts[0].isdigit():
            ev.append((int(parts[0]), parts[1], parts[2:]))
    for t, ty, f in ev:
        if ty == 'SMP':
            ALL_BODIES.append(f[0])
    return summ, ev

def ser(ev): return [(t, f[0]) for t, ty, f in ev if ty == 'SER' and f]
def smp(ev): return [(t, json.loads(f[0])) for t, ty, f in ev if ty == 'SMP']
def http(ev): return [(t, f[0], int(f[1]), int(f[2])) for t, ty, f in ev if ty == 'HTTP']   # end, kind, status, start
def wr(ev): return [(t, int(f[0])) for t, ty, f in ev if ty == 'WR']                          # accept time, sample time
def cycles(ev):
    """start time of every upload cycle: the sign-in start when a token is renewed, else the write start"""
    out, prev = [], None
    for _, kind, code, start in http(ev):
        if not (kind == 'put' and prev == 'signin'):
            out.append(start)
        prev = kind if code == 200 else None
    return out
def has(ev, text): return any(text in s for _, s in ser(ev))
def retries(ev): return [int(s.split()[2]) for _, s in ser(ev) if s.startswith('Retrying in')]
def periods(ev): ts = [t for t, _ in smp(ev)]; return sorted(set(b - a for a, b in zip(ts, ts[1:])))

rows = []
def check(cid, name, ok, evidence):
    rows.append({'id': cid, 'check': name, 'result': 'PASS' if ok else 'FAIL', 'evidence': evidence})
    print(f"{cid} {'PASS' if ok else 'FAIL'} {name} | {evidence}")

# C01 shipped sketch
s, ev = run('blank', dur_s=60)
check('C01', 'Blank settings: reports on the serial port only, no network call',
      has(ev, 'Serial-only mode') and s['http'] == 0 and periods(ev) == [5000] and len(smp(ev)) == 12,
      f"{len(smp(ev))} reports in 60 s, period {periods(ev)} ms, HTTPS requests {s['http']}")
# C02 settings validation
res = {}
for b in ('url_http', 'url_path', 'url_char', 'no_key', 'no_apn'):
    s, ev = run(b, dur_s=60); res[b] = has(ev, 'Serial-only mode') and s['http'] == 0
s, ev = run('url_slash', dur_s=200); res['url_slash'] = s['writes'] > 0
check('C02', 'Database URL and credential settings are validated before any upload', all(res.values()),
      'rejected: http scheme, URL with path, illegal character, empty API key, empty APN; trailing slashes trimmed and accepted')
# C03 probe absent
s, ev = run('gprs', dur_s=30, temp='0:-999'); d = smp(ev)[0][1]
check('C03', 'Missing temperature probe: flagged invalid, TDS falls back to 25 C and says so',
      d['temperature'] == {'valid': False} and d['tds']['status'] == 'assumed_25C' and d['tds']['compensation_c'] == 25,
      f"temperature={d['temperature']}, tds.status={d['tds']['status']}, compensation_c={d['tds']['compensation_c']}")
# C04 temperature outside TDS compensation range
s, ev = run('gprs', dur_s=30, temp='0:60'); d60 = smp(ev)[0][1]
s, ev = run('gprs', dur_s=30, temp='0:85'); d85 = smp(ev)[0][1]
check('C04', 'Water temperature outside 0-55 C: no TDS estimate is reported',
      d60['tds']['status'] == 'temperature_out_of_range' and 'estimated_ppm' not in d60['tds'] and
      d85['temperature'] == {'valid': True, 'c': 85} and d85['tds']['status'] == 'temperature_out_of_range',
      f"60 C -> {d60['tds']['status']}; 85 C (probe reset value) -> valid={d85['temperature']['valid']}, {d85['tds']['status']}")
# C05 ADC limits
s, ev = run('gprs', dur_s=30, pin34='0:60'); lo = smp(ev)[0][1]['ph']
s, ev = run('gprs', dur_s=30, pin34='0:3300'); hi = smp(ev)[0][1]['ph']
s, ev = run('gprs', dur_s=30, pin34='0:3150'); h2 = smp(ev)[0][1]['ph']
check('C05', 'Pin voltage outside 150-3100 mV or a saturated code: check_adc, no value',
      all(x['status'] == 'check_adc' and x['adc_in_range'] is False and 'value' not in x for x in (lo, hi, h2)),
      f"60 mV -> {lo['status']}; 3150 mV -> {h2['status']}; 3300 mV (code {hi['raw']}) -> {hi['status']}")
# C06 uncalibrated
s, ev = run('gprs_uncal', dur_s=30); d = smp(ev)[0][1]
check('C06', 'Calibration constants left at zero: needs_calibration, electrical values only',
      d['ph']['status'] == 'needs_calibration' and d['turbidity']['status'] == 'needs_calibration' and 'value' not in d['ph'] and 'estimated_ntu' not in d['turbidity'],
      f"ph={d['ph']['status']}, turbidity={d['turbidity']['status']}")
# C07 pH paths
vals = {}
for mv in (1250, 1515, 1600, 1000, 300):
    s, ev = run('gprs', dur_s=30, pin34=f'0:{mv}'); vals[mv] = smp(ev)[0][1]['ph']
check('C07', 'pH: interpolated between buffers, flagged when extrapolated, withheld outside 0-14',
      vals[1250].get('value') == 7 and vals[1250]['status'] == 'ok' and vals[1515].get('value') == 4 and vals[1515]['status'] == 'ok'
      and vals[1600]['status'] == 'extrapolated' and vals[1000]['status'] == 'extrapolated' and vals[300]['status'] == 'outside_range' and 'value' not in vals[300],
      '; '.join(f"{2*mv} mV -> {v.get('value', 'no value')} ({v['status']})" for mv, v in vals.items()))
# C08 turbidity paths
vals = {}
for mv in (2050, 2100, 2000, 2150, 1950):
    s, ev = run('gprs', dur_s=30, pin32=f'0:{mv}'); vals[mv] = smp(ev)[0][1]['turbidity']
check('C08', 'Turbidity: estimate only between the two standards, never extrapolated',
      vals[2050].get('estimated_ntu') == 50 and vals[2100].get('estimated_ntu') == 0 and vals[2000].get('estimated_ntu') == 100
      and vals[2150]['status'] == 'outside_range' and vals[1950]['status'] == 'outside_range' and 'estimated_ntu' not in vals[2150],
      '; '.join(f"{2*mv} mV -> {v.get('estimated_ntu', 'no estimate')} ({v['status']})" for mv, v in vals.items()))
# C09 TDS paths
vals = {}
for mv in (1000, 100, 2200, 2400):
    s, ev = run('gprs', dur_s=30, pin35=f'0:{mv}'); vals[mv] = smp(ev)[0][1]['tds']
s, ev = run('gprs_tdsraw', dur_s=30); raw = smp(ev)[0][1]['tds']
check('C09', 'TDS: estimate inside 0-1000 ppm, module and ADC limits flagged, voltage-only mode available',
      vals[1000].get('estimated_ppm') == 367 and vals[100]['status'] == 'check_adc_or_module' and vals[2200]['status'] == 'outside_range'
      and vals[2400]['status'] == 'check_adc_or_module' and raw['status'] == 'voltage_only' and 'estimated_ppm' not in raw,
      '; '.join(f"{mv} mV -> {v.get('estimated_ppm', 'no estimate')} ({v['status']})" for mv, v in vals.items()) + f"; curve off -> {raw['status']}")
# C11 sign-in failure
s, ev = run('gprs', dur_s=1500, signin_fail='0:600')
h = http(ev); first_put = min((st for _, k, c, st in h if k == 'put'), default=None)
check('C11', 'Rejected sign-in: no database write is attempted, retries back off, upload resumes afterwards',
      has(ev, 'Firebase sign-in failed (HTTP 400)') and first_put is not None and first_put >= 600000 and s['writes'] > 0 and retries(ev)[:4] == [15, 30, 60, 120],
      f"{sum(1 for _, k, c, _ in h if k == 'signin' and c == 400)} rejected sign-ins, retry delays {retries(ev)} s, first write request at {first_put/1000:.1f} s")
# C12 write denied
s, ev = run('gprs', dur_s=900, rule_deny='300:420')
h = http(ev); den = [st for _, k, c, st in h if k == 'put' and c == 401]
later_signin = [st for _, k, c, st in h if k == 'signin' and st > den[0]] if den else []
check('C12', 'HTTP 401 on write: the token is dropped and a fresh sign-in precedes the next write',
      bool(den) and has(ev, 'Access denied') and bool(later_signin) and s['signin_ok'] >= 2 and wr(ev)[-1][0] > 420000,
      f"{len(den)} denied writes, {s['signin_ok']} sign-ins in 900 s, last accepted write at {wr(ev)[-1][0]/1000:.1f} s")
# C13 back-off sequence
s, ev = run('gprs', dur_s=3600, radio_out='0:1000000')
check('C13', 'Retry delay doubles from 15 s and is capped at 300 s', retries(ev)[:8] == [15, 30, 60, 120, 240, 300, 300, 300],
      f"delays {retries(ev)} s over one hour without coverage")
# C14 reset after success
s, ev = run('gprs', dur_s=4200, radio_out='600:1500,3000:3300')
rt = [(t, int(x.split()[2])) for t, x in ser(ev) if x.startswith('Retrying in')]
second = [d for t, d in rt if t >= 3000000]
check('C14', 'A successful upload resets the retry delay to 15 s', bool(second) and second[0] == 15 and max(d for t, d in rt if t < 3000000) > 15,
      f"first outage delays {[d for t, d in rt if t < 3000000]} s; second outage starts at {second[:3]} s")
# C15/C16/C17 healthy day
s, ev = run('gprs', dur_s=86400, noise_mv=3, seed=7)
h = http(ev); puts = [st for _, k, c, st in h if k == 'put']; cy = cycles(ev); gaps = sorted(set(b - a for a, b in zip(cy[1:], cy[2:])))
acc = [t for t, _ in wr(ev)]; wgap = [b - a for a, b in zip(acc, acc[1:])]
ages = [st - smpt for (_, smpt), st in zip(wr(ev), puts)]
check('C15', 'Each upload carries the newest report (single-slot queue)', max(ages) <= 6010,
      f"age of the report at request start: max {max(ages)} ms over {len(ages)} uploads")
check('C16', 'An upload cycle starts every 60 s while the link is healthy', gaps == [60000],
      f"cycle start intervals {gaps} ms over 24 h; accepted writes arrive {min(wgap)/1000:.1f} to {max(wgap)/1000:.1f} s apart")
check('C17', 'One sign-in serves 55 min of uploads and no expired token is ever sent', s['denied'] == 0 and s['signin_ok'] == 26,
      f"{s['signin_ok']} sign-ins and {s['writes']} accepted writes in 24 h, {s['denied']} denied")
# C18 clock
s, ev = run('gprs', dur_s=600, ntp_fail=1)
check('C18', 'No clock, no TLS: uploads wait until network time is available', has(ev, 'Clock sync failed') and s['http'] == 0,
      f"HTTPS requests {s['http']}, retry delays {retries(ev)} s")
# C19 modem absent
s, ev = run('gprs', dur_s=600, modem_present=0)
check('C19', 'Modem absent or unpowered: reported, sampling continues', has(ev, 'No modem link') and periods(ev) == [5000] and s['http'] == 0,
      f"report period {periods(ev)} ms, {len(smp(ev))} reports in 600 s")
# C20 task independence
s, ev = run('gprs', dur_s=3600, radio_out='300:3000')
check('C20', 'Sampling period is unaffected while the uploader blocks on the network', periods(ev) == [5000],
      f"report period {periods(ev)} ms across a 45 min outage, {len(smp(ev))} reports in 3600 s")
# C21 oversized response
s, ev = run('gprs', dur_s=300, big_signin=1)
check('C21', 'Sign-in response above the 8192-byte capture limit is rejected, not parsed in part', has(ev, 'invalid sign-in response') and s['puts'] == 0,
      f"writes attempted {s['puts']}")
# C22 millisecond counter rollover
s, ev = run('gprs', dur_s=10800, millis_offset=2**32 - 3600000)
cy = cycles(ev); gaps = sorted(set(b - a for a, b in zip(cy[1:], cy[2:])))
check('C22', '32-bit millisecond counter rollover does not disturb sampling, uploads or token renewal',
      gaps == [60000] and periods(ev) == [5000] and s['denied'] == 0 and s['signin_ok'] == 4,
      f"rollover at 3600 s; cycle start intervals {gaps} ms, report period {periods(ev)} ms, {s['signin_ok']} sign-ins in 3 h")
# C23 Wi-Fi build
s, ev = run('wifi', dur_s=600)
check('C23', 'Wi-Fi build uploads through the same path', has(ev, 'Wi-Fi connected.') and s['writes'] >= 9, f"{s['writes']} accepted writes in 600 s")
# C24 IP path outage
s, ev = run('gprs', dur_s=1800, ip_out='600:900')
h = http(ev); fails = [(st, e) for e, k, c, st in h if c == -1]
check('C24', 'Unreachable server with the link up: the request times out after 45 s and is retried',
      bool(fails) and all(e - st == 45000 for st, e in fails) and has(ev, 'HTTPS error') and wr(ev)[-1][0] > 900000,
      f"{len(fails)} timed-out requests of 45.0 s each, retry delays {retries(ev)} s")
# C25 ADC configuration
check('C25', 'ADC configured for 12 bits and 11 dB attenuation at start-up', s['adc_bits'] == 12 and s['adc_atten'] == 3, f"resolution {s['adc_bits']} bits, attenuation code {s['adc_atten']}")
# C10 payload across every state produced above
REQ = ['updatedAt', 'temperature', 'ph', 'tds', 'turbidity', 'mq135']
uniq = sorted(set(ALL_BODIES), key=len)
ok = all(len(b) <= 1023 and all(k in json.loads(b) for k in REQ) for b in uniq)
check('C10', 'Every report is valid JSON, fits the 1024-byte buffer and carries the six children the database rule requires', ok,
      f"{len(ALL_BODIES)} reports, {len(uniq)} distinct, {len(uniq[0])} to {len(uniq[-1])} bytes")
rows.sort(key=lambda r: r['id'])
with open(R / 'checks.csv', 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=['id', 'check', 'result', 'evidence']); w.writeheader(); w.writerows(rows)
json.dump({'n_reports': len(ALL_BODIES), 'n_distinct': len(uniq), 'min_bytes': len(uniq[0]), 'max_bytes': len(uniq[-1]),
           'min_body': uniq[0], 'max_body': uniq[-1]}, open(R / 'payload_sizes.json', 'w'), indent=1)
print(sum(r['result'] == 'PASS' for r in rows), 'of', len(rows), 'pass')
