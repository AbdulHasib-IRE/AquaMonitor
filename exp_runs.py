"""exp_runs.py - load, outage, soak, filter, sensitivity and transfer runs on the host bench.
Usage: python3 exp_runs.py [filter healthy outage closed soak sens transfer]   (default: all)
Every run is one process of a bench build with a fixed seed; results go to results/*.csv."""
import csv, json, subprocess, sys, random, math, os
from multiprocessing import Pool
from pathlib import Path
import numpy as np
B = Path(__file__).resolve().parent; R = B / 'results'; RUN = B / 'runs'; R.mkdir(exist_ok=True); RUN.mkdir(exist_ok=True)
SEEDS10 = list(range(1, 11)); SEEDS5 = list(range(1, 6))

def run(tag, build, log=1, bursts=False, **kw):
    out = RUN / f'{tag}.tsv'
    args = [str(B / 'builds' / build), f'out={out}', f'log={log}'] + [f'{k}={v}' for k, v in kw.items()]
    if bursts: args.append(f'bursts={RUN / (tag + ".bursts.csv")}')
    p = subprocess.run(args, capture_output=True, text=True, check=True)
    summ = json.loads(p.stdout.strip().splitlines()[-1])
    ev = []
    if log:
        for line in out.read_text().splitlines():
            parts = line.split('\t')
            if len(parts) >= 2 and parts[0].isdigit(): ev.append((int(parts[0]), parts[1], parts[2:]))
        out.unlink()
    return summ, ev

def writes(ev): return [(t, int(f[0]), int(f[1]), int(f[2])) for t, ty, f in ev if ty == 'WR']
def https(ev): return [(t, f[0], int(f[1]), int(f[2])) for t, ty, f in ev if ty == 'HTTP']
def retry_lines(ev): return [(t, int(f[0].split()[2])) for t, ty, f in ev if ty == 'SER' and f and f[0].startswith('Retrying in')]
def save(name, rows):
    with open(R / name, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    print(name, len(rows), 'rows')

# ---------------------------------------------------------------- E2 filter
def _filter_job(a):
    sigma, p, seed = a
    tag = f'flt_{sigma}_{p}_{seed}'
    summ, ev = run(tag, 'gprs', log=2 if seed == 1 else 0, bursts=True, dur_s=2500, seed=seed, noise_mv=sigma, spike_p=p, spike_mv=200,
                   pin34='0:1250', pin35='0:1000', pin32='0:2050', pin33='0:600', radio_out='0:1000000')
    bf = RUN / f'{tag}.bursts.csv'
    d = np.loadtxt(bf, delimiter=','); bf.unlink()
    truth, med, mean, single = d[:, 2], d[:, 3], d[:, 4], d[:, 5]
    row = {'sigma_mv': sigma, 'spike_p': p, 'seed': seed, 'bursts': len(d)}
    for name, est in (('median', med), ('mean', mean), ('single', single)):
        e = est - truth
        row[f'rmse_{name}'] = float(np.sqrt(np.mean(e ** 2))); row[f'maxabs_{name}'] = float(np.max(np.abs(e)))
        row[f'p_gt5_{name}'] = float(np.mean(np.abs(e) > 5))
    # identity check: the firmware's adc_mV equals the median of the 21 draws the model produced
    if seed == 1:
        fw = []
        for t, ty, f in ev:
            if ty == 'SMP':
                j = json.loads(f[0]); fw += [j['ph']['adc_mV'], j['tds']['adc_mV'], j['turbidity']['adc_mV'], j['mq135']['adc_mV']]
        n = min(len(fw), len(med)); row['fw_equals_model_median'] = int(np.array_equal(np.array(fw[:n]), med[:n])); row['fw_compared'] = n
    else:
        row['fw_equals_model_median'] = ''; row['fw_compared'] = ''
    return row

def exp_filter(pool):
    jobs = [(s, p, seed) for s in (2, 5, 10) for p in (0, 0.01, 0.05, 0.10, 0.20) for seed in SEEDS10]
    save('filter.csv', pool.map(_filter_job, jobs))

# ---------------------------------------------------------------- E3 healthy day
def _healthy_job(seed):
    summ, ev = run(f'hl_{seed}', 'gprs', dur_s=86400, seed=seed, noise_mv=3)
    w = writes(ev); acc = np.array([t for t, *_ in w]); age = np.array([t - s for t, s, *_ in w]) / 1000.0
    gap = np.diff(acc) / 1000.0; h = https(ev); lat = np.array([e - st for e, k, c, st in h if k == 'put']) / 1000.0
    return {'seed': seed, 'writes': len(w), 'signins': summ['signin_ok'], 'denied': summ['denied'], 'http_fail': summ['http_fail'],
            'gap_mean_s': gap.mean(), 'gap_sd_s': gap.std(ddof=1), 'gap_min_s': gap.min(), 'gap_max_s': gap.max(),
            'age_mean_s': age.mean(), 'age_p95_s': np.percentile(age, 95), 'age_max_s': age.max(),
            'put_latency_mean_s': lat.mean(), 'body_bytes_mean': np.mean([b for *_, b, u in w]), 'url_bytes': w[0][3],
            'body_bytes_day': summ['body_bytes'], 'url_bytes_day': summ['url_bytes'], 'resp_bytes_day': summ['resp_bytes']}

def exp_healthy(pool): save('healthy.csv', pool.map(_healthy_job, SEEDS10))

# ---------------------------------------------------------------- E4 outages
# Dense sweep: outage length 30 s to 60 min in 15 s steps, and long outages of 2 h plus a uniform draw over one retry cycle.
# The outage start is uniform over one 60 s upload cycle; the same seed gives every policy the same outage.
def _outage_job(a):
    kind, d_s, policy, seed, long_run = a
    rnd = random.Random(seed * 100003 + int(d_s * 10) + (7 if long_run else 0))
    start = 3600 + rnd.uniform(0, 60)
    dur = d_s + (rnd.uniform(0, 360.1) if long_run else 0.0)
    end = start + dur
    summ, ev = run(f'out_{kind}_{d_s}_{policy}_{seed}_{int(long_run)}', policy, dur_s=end + 1500, seed=seed,
                   **{('radio_out' if kind == 'radio' else 'ip_out'): f'{start:.3f}:{end:.3f}'})
    w = [t / 1000.0 for t, *_ in writes(ev)]
    before = max(t for t in w if t <= start); after = min(t for t in w if t >= end)
    fails = [t for t, d in retry_lines(ev) if start <= t / 1000.0 <= after]
    tmo = sum(1 for e, k, c, st in https(ev) if c == -1)
    return {'kind': kind, 'nominal_s': d_s, 'long': int(long_run), 'outage_s': round(dur, 3), 'policy': policy, 'seed': seed,
            'recovery_s': round(after - end, 3), 'gap_s': round(after - before, 3), 'failed_attempts': len(fails), 'timed_out_requests': tmo}

def exp_outage(pool):
    pol = ('gprs', 'retry_fixed15', 'retry_fixed300')
    jobs = [(k, d, p, s, False) for k in ('radio', 'ip') for d in range(30, 3601, 15) for p in pol for s in SEEDS10]
    jobs += [(k, 7200, p, s, True) for k in ('radio', 'ip') for p in pol for s in range(1, 401)]
    save('outage.csv', pool.map(_outage_job, jobs, chunksize=64))

# ---------------------------------------------------------------- closed-form check of the bench (steady-state recovery delay)
def _closed_job(seed):
    rnd = random.Random(90000 + seed); start = 3600 + rnd.uniform(0, 600); end = start + 7200 + rnd.uniform(0, 360.1)
    summ, ev = run(f'cf_{seed}', 'gprs', dur_s=end + 1200, seed=seed, radio_out=f'{start:.3f}:{end:.3f}')
    after = min(t / 1000.0 for t, *_ in writes(ev) if t / 1000.0 >= end)
    return {'seed': seed, 'recovery_s': after - end}

def exp_closed(pool):
    rows = pool.map(_closed_job, list(range(1, 401)))
    save('closed_form_runs.csv', rows)
    r = np.array([x['recovery_s'] for x in rows])
    a, b = 60.1, 300.0                                    # failed attempt (60 s attach wait + 0.1 s modem probe) and capped delay
    lat = 5 * 800 * math.exp(0.35 ** 2 / 2) + 150         # mean HTTPS exchange, ms
    conn = 1.0 + 3.0 + 0.125 + 2 * lat / 1000.0           # mode switch, IP wait, mean polling granularity, sign-in + write
    expect = (b / (a + b)) * (b / 2) + (a / (a + b)) * 0.5 + conn
    out = {'n': len(r), 'bench_mean_s': float(r.mean()), 'bench_sd_s': float(r.std(ddof=1)),
           'bench_ci95_lo': float(r.mean() - 1.96 * r.std(ddof=1) / math.sqrt(len(r))), 'bench_ci95_hi': float(r.mean() + 1.96 * r.std(ddof=1) / math.sqrt(len(r))),
           'closed_form_s': expect, 'attempt_s': a, 'delay_s': b, 'connect_s': conn}
    json.dump(out, open(R / 'closed_form.json', 'w'), indent=1); print(out)

# ---------------------------------------------------------------- E5 soak
def _soak_job(a):
    mode, seed = a
    days = 60; kw = {}
    if mode == 'outages':
        rnd = random.Random(5000 + seed); t = 0; wins = []
        while True:
            t += rnd.expovariate(2 / 86400.0)             # two outages per day on average
            d = rnd.expovariate(1 / 600.0)                # mean duration 10 min
            if t + d > days * 86400 - 3600: break
            wins.append((t, t + d)); t += d
        kw['radio_out'] = ','.join(f'{a:.1f}:{b:.1f}' for a, b in wins)
        out_s = sum(b - a for a, b in wins)
    else:
        wins = []; out_s = 0.0
    summ, ev = run(f'soak_{mode}_{seed}', 'gprs', dur_s=days * 86400, seed=seed, noise_mv=3, **kw)
    w = np.array([t for t, *_ in writes(ev)]) / 1000.0; gap = np.diff(w)
    roll = 2 ** 32 / 1000.0
    near = w[(w > roll - 600) & (w < roll + 600)]
    return {'mode': mode, 'seed': seed, 'days': days, 'samples': summ['samples'], 'writes': len(w), 'signins': summ['signin_ok'],
            'denied': summ['denied'], 'http_fail': summ['http_fail'], 'outages': len(wins), 'outage_s': out_s,
            'max_gap_s': float(gap.max()), 'writes_20min_around_rollover': int(len(near)), 'last_write_s': float(w[-1]),
            'expected_writes_full': days * 1440}

def exp_soak(pool): save('soak.csv', pool.map(_soak_job, [(m, s) for m in ('plain', 'outages') for s in SEEDS5]))

# ---------------------------------------------------------------- E6 sensitivity to the link model
def _sens_job(a):
    name, val, seed = a
    kw = {'rtt_ms': 800, 'k_rtt': 5, 'token_len': 930}; kw[name] = val
    summ, ev = run(f'sens_{name}_{val}_{seed}', 'gprs', dur_s=21600, seed=seed, noise_mv=3, **kw)
    w = writes(ev)
    row = {'param': name, 'value': val, 'seed': seed, 'writes': len(w), 'http_fail': summ['http_fail'], 'expected': 360}
    if w:
        age = np.array([t - s for t, s, *_ in w]) / 1000.0
        row.update(age_mean_s=float(age.mean()), age_max_s=float(age.max()), url_bytes=w[0][3])
    else:
        row.update(age_mean_s='', age_max_s='', url_bytes='')
    return row

def exp_sens(pool):
    jobs = [('rtt_ms', v, s) for v in (200, 400, 800, 1600, 3200, 6400, 9600) for s in SEEDS5]
    jobs += [('k_rtt', v, s) for v in (3, 5, 8) for s in SEEDS5]
    jobs += [('token_len', v, s) for v in (600, 930, 1500, 3000, 4000) for s in SEEDS5]
    save('sensitivity.csv', pool.map(_sens_job, jobs))

# ---------------------------------------------------------------- E7 transfer functions through the real firmware
def exp_transfer(pool):
    rows = []
    def sweep(chan, pin, values, temp, build='gprs'):
        sched = ','.join(f'{i * 5}:{v}' for i, v in enumerate(values))
        summ, ev = run(f'tr_{chan}_{temp}', build, log=2, dur_s=len(values) * 5, temp=f'0:{temp}', radio_out='0:1000000', **{pin: sched})
        smp = [(t, json.loads(f[0])) for t, ty, f in ev if ty == 'SMP']
        assert len(smp) == len(values), (len(smp), len(values))
        for (t, j), v in zip(smp, values):
            c = j[chan]
            rows.append({'channel': chan, 'temp_c': temp, 'pin_mv': v, 'raw': c['raw'], 'adc_mv': c['adc_mV'], 'sensor_mv': c['sensor_mV'],
                         'in_range': int(c['adc_in_range']), 'status': c.get('status', ''),
                         'value': c.get('value', c.get('estimated_ppm', c.get('estimated_ntu', ''))), 'bytes': len(json.dumps(j, separators=(',', ':')))})
    for temp in range(0, 56, 5):
        sweep('tds', 'pin35', list(range(0, 2501, 1)), temp)
    sweep('ph', 'pin34', list(range(0, 3301, 1)), 25)
    sweep('turbidity', 'pin32', list(range(1900, 2201, 1)), 25)
    save('transfer.csv', rows)

if __name__ == '__main__':
    todo = sys.argv[1:] or ['filter', 'healthy', 'outage', 'closed', 'soak', 'sens', 'transfer']
    with Pool(2) as pool:
        for name in todo:
            globals()['exp_' + name](pool)
