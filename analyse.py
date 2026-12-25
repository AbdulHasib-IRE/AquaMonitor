"""analyse.py - statistics for the paper from the frozen result files. Output: results/stats.json"""
import json, math
from pathlib import Path
import numpy as np, pandas as pd
from scipy import stats
R = Path(__file__).resolve().parent / 'results'; S = {}

def holm(p):
    p = np.asarray(p, float); order = np.argsort(p); m = len(p); adj = np.empty(m); run = 0.0
    for rank, i in enumerate(order):
        run = max(run, (m - rank) * p[i]); adj[i] = min(1.0, run)
    return adj

def paired(a, b):
    """a - b over seeds: mean difference, 95% CI (t), Cohen's dz, paired t-test p, n; degenerate when all differences are equal"""
    d = np.asarray(a, float) - np.asarray(b, float); n = len(d); m = d.mean(); sd = d.std(ddof=1)
    if sd < 1e-12:
        return {'n': n, 'diff': m, 'ci_lo': m, 'ci_hi': m, 'dz': None, 'p': None, 'degenerate': True, 'n_neg': int((d < 0).sum()), 'n_pos': int((d > 0).sum())}
    h = stats.t.ppf(0.975, n - 1) * sd / math.sqrt(n)
    p = stats.ttest_1samp(d, 0.0).pvalue
    return {'n': n, 'diff': m, 'ci_lo': m - h, 'ci_hi': m + h, 'dz': m / sd, 'p': float(p), 'degenerate': False, 'n_neg': int((d < 0).sum()), 'n_pos': int((d > 0).sum())}

# ------------------------------------------------------------------ checks
c = pd.read_csv(R / 'checks.csv'); S['checks'] = {'n': len(c), 'passed': int((c.result == 'PASS').sum())}
S['payload'] = {k: v for k, v in json.load(open(R / 'payload_sizes.json')).items() if not k.endswith('_body')}

# ------------------------------------------------------------------ filter
f = pd.read_csv(R / 'filter.csv'); rows = []; tests = []
for (sg, sp), g in f.groupby(['sigma_mv', 'spike_p']):
    g = g.sort_values('seed'); row = {'sigma_mv': int(sg), 'spike_p': float(sp), 'bursts_per_seed': int(g.bursts.iloc[0])}
    for est in ('median', 'mean', 'single'):
        row[f'rmse_{est}'] = g[f'rmse_{est}'].mean(); row[f'rmse_{est}_sd'] = g[f'rmse_{est}'].std(ddof=1)
        row[f'maxabs_{est}'] = g[f'maxabs_{est}'].max(); row[f'p_gt5_{est}'] = g[f'p_gt5_{est}'].mean()
    row['med_vs_mean'] = paired(g.rmse_median, g.rmse_mean); row['med_vs_single'] = paired(g.rmse_median, g.rmse_single)
    rows.append(row); tests += [row['med_vs_mean'], row['med_vs_single']]
adj = holm([t['p'] for t in tests])
for t, a in zip(tests, adj): t['p_holm'] = float(a)
S['filter'] = {'conditions': rows, 'n_tests': len(tests), 'identity_bursts': int(f.fw_compared.dropna().sum()),
               'identity_ok': bool((f.fw_equals_model_median.dropna() == 1).all()), 'seeds': int(f.seed.nunique())}

# ------------------------------------------------------------------ healthy day
h = pd.read_csv(R / 'healthy.csv')
S['healthy'] = {k: {'mean': float(h[k].mean()), 'sd': float(h[k].std(ddof=1)), 'min': float(h[k].min()), 'max': float(h[k].max())} for k in h.columns if k != 'seed'}
S['healthy']['seeds'] = len(h)

# ------------------------------------------------------------------ outages
o = pd.read_csv(R / 'outage.csv')
def bin_of(r):
    if r.long: return 'long'
    return 'short' if r.nominal_s <= 300 else 'medium' if r.nominal_s <= 1800 else 'hour'
o['bin'] = o.apply(bin_of, axis=1)
BINS = {'short': '0.5-5 min', 'medium': '5-30 min', 'hour': '30-60 min', 'long': '2 h and longer'}
out = {'bins': BINS, 'summary': [], 'tests': []}; tests = []
for kind in ('radio', 'ip'):
    for b in BINS:
        g = o[(o.kind == kind) & (o.bin == b)]
        per = g.groupby(['policy', 'seed'])[['recovery_s', 'failed_attempts', 'timed_out_requests']].mean().reset_index()
        for pol in ('gprs', 'retry_fixed15', 'retry_fixed300'):
            x = per[per.policy == pol].sort_values('seed'); n = len(x)
            ent = {'kind': kind, 'bin': b, 'policy': pol, 'n_seeds': n, 'n_runs': int((g.policy == pol).sum())}
            for m in ('recovery_s', 'failed_attempts', 'timed_out_requests'):
                v = x[m].values; hh = stats.t.ppf(0.975, n - 1) * v.std(ddof=1) / math.sqrt(n)
                ent[m] = {'mean': float(v.mean()), 'ci_lo': float(v.mean() - hh), 'ci_hi': float(v.mean() + hh), 'max_run': float(g[g.policy == pol][m].max())}
            out['summary'].append(ent)
        base = per[per.policy == 'gprs'].sort_values('seed')
        for other in ('retry_fixed15', 'retry_fixed300'):
            oth = per[per.policy == other].sort_values('seed')
            for m in ('recovery_s', 'failed_attempts'):
                t = paired(base[m].values, oth[m].values); t.update(kind=kind, bin=b, versus=other, metric=m); out['tests'].append(t); tests.append(t)
# equivalence of the doubling policy and the fixed 300 s delay on recovery time (TOST, margin +-30 s = 10% of the cap)
MARGIN = 30.0
for t in tests:
    if t['versus'] == 'retry_fixed300' and t['metric'] == 'recovery_s' and t['bin'] in ('hour', 'long') and not t['degenerate']:
        n = t['n']; se = (t['ci_hi'] - t['ci_lo']) / 2 / stats.t.ppf(0.975, n - 1)
        p_lo = 1 - stats.t.cdf((t['diff'] + MARGIN) / se, n - 1); p_hi = stats.t.cdf((t['diff'] - MARGIN) / se, n - 1)
        t['tost_margin_s'] = MARGIN; t['tost_p'] = float(max(p_lo, p_hi))
        h90 = stats.t.ppf(0.95, n - 1) * se; t['ci90_lo'] = t['diff'] - h90; t['ci90_hi'] = t['diff'] + h90
real = [t for t in tests if not t['degenerate']]
for t, a in zip(real, holm([t['p'] for t in real])): t['p_holm'] = float(a)
out['n_tests'] = len(real); out['n_degenerate'] = len(tests) - len(real); out['n_runs'] = len(o)
# curve for the figure: mean recovery and attempts per outage length
cur = o[o.long == 0].groupby(['kind', 'policy', 'nominal_s'])[['recovery_s', 'failed_attempts', 'timed_out_requests']].agg(['mean', 'min', 'max'])
cur.columns = ['_'.join(c) for c in cur.columns]; cur.reset_index().to_csv(R / 'outage_curve.csv', index=False)
S['outage'] = out
S['closed_form'] = json.load(open(R / 'closed_form.json'))

# ------------------------------------------------------------------ soak
s = pd.read_csv(R / 'soak.csv'); pl = s[s['mode'] == 'plain']; ou = s[s['mode'] == 'outages'].copy()
ou['lost_min'] = ou.expected_writes_full - ou.writes; ou['outage_min'] = ou.outage_s / 60.0
ou['delivered_pct'] = 100 * ou.writes / ou.expected_writes_full; ou['outage_pct'] = 100 * ou.outage_s / (ou.days * 86400)
S['soak'] = {'days': int(s.days.iloc[0]), 'seeds': len(pl), 'samples_per_run': int(pl.samples.iloc[0]),
             'plain': {'writes_each': sorted(set(int(x) for x in pl.writes)), 'signins_each': sorted(set(int(x) for x in pl.signins)),
                       'denied': int(pl.denied.sum()), 'http_fail': int(pl.http_fail.sum()), 'max_gap_s': float(pl.max_gap_s.max()),
                       'writes_around_rollover': sorted(set(int(x) for x in pl.writes_20min_around_rollover))},
             'outages': {'n_outages_min': int(ou.outages.min()), 'n_outages_max': int(ou.outages.max()),
                         'outage_pct_mean': float(ou.outage_pct.mean()), 'outage_pct_min': float(ou.outage_pct.min()), 'outage_pct_max': float(ou.outage_pct.max()),
                         'delivered_pct_mean': float(ou.delivered_pct.mean()), 'delivered_pct_min': float(ou.delivered_pct.min()), 'delivered_pct_max': float(ou.delivered_pct.max()),
                         'lost_min_mean': float(ou.lost_min.mean()), 'outage_min_mean': float(ou.outage_min.mean()),
                         'extra_lost_min_per_outage': float(((ou.lost_min - ou.outage_min) / ou.outages).mean()),
                         'denied': int(ou.denied.sum()), 'max_gap_s': float(ou.max_gap_s.max()), 'writes_min': int(ou.writes.min()), 'writes_max': int(ou.writes.max())}}

# ------------------------------------------------------------------ sensitivity
se = pd.read_csv(R / 'sensitivity.csv')
S['sensitivity'] = [{'param': p, 'value': float(v), 'writes_mean': float(g.writes.mean()), 'expected': 360, 'http_fail_mean': float(g.http_fail.mean()),
                     'age_mean_s': float(pd.to_numeric(g.age_mean_s, errors='coerce').mean()), 'age_max_s': float(pd.to_numeric(g.age_max_s, errors='coerce').max()),
                     'seeds': len(g)} for (p, v), g in se.groupby(['param', 'value'])]

# ------------------------------------------------------------------ transfer curves through the firmware
t = pd.read_csv(R / 'transfer.csv'); tr = {'tds': [], 'rows': len(t)}
for T, g in t[t.channel == 'tds'].groupby('temp_c'):
    ok = g[g.status == 'using_probe']; step = np.diff(ok.value.values.astype(float))
    tr['tds'].append({'temp_c': int(T), 'ppm_min': float(ok.value.min()), 'ppm_max': float(ok.value.max()), 'mv_min': int(ok.pin_mv.min()), 'mv_max': int(ok.pin_mv.max()),
                      'step_ppm_max': float(step.max()), 'step_ppm_mean': float(step.mean()), 'limit_high': 'ppm_cap' if ok.pin_mv.max() < 2300 else 'module_voltage_cap'})
# cross-check of the firmware output against the published curve evaluated in float32
g = t[(t.channel == 'tds') & (t.status == 'using_probe')]
v = (g.sensor_mv.values.astype(np.float32) * np.float32(0.001) * np.float32(1.0)) / (np.float32(1.0) + np.float32(0.02) * (g.temp_c.values.astype(np.float32) - np.float32(25.0)))
ppm = ((np.float32(133.42) * v - np.float32(255.86)) * v + np.float32(857.39)) * v * np.float32(0.5)
tr['tds_crosscheck'] = {'n': int(len(g)), 'max_abs_diff_ppm': float(np.max(np.abs(np.rint(ppm) - g.value.values.astype(float))))}
ph = t[t.channel == 'ph']; okp = ph[ph.status.isin(['ok', 'extrapolated'])]
tr['ph'] = {'counts': ph.status.value_counts().to_dict(), 'ok_pin_mv': [int(ph[ph.status == 'ok'].pin_mv.min()), int(ph[ph.status == 'ok'].pin_mv.max())],
            'valued_pin_mv': [int(okp.pin_mv.min()), int(okp.pin_mv.max())], 'step_ph_per_pin_mv': float(np.abs(np.diff(okp.value.values.astype(float))).mean()),
            'step_ph_max': float(np.abs(np.diff(okp.value.values.astype(float))).max())}
tu = t[t.channel == 'turbidity']; okt = tu[tu.status == 'ok']
tr['turbidity'] = {'counts': tu.status.value_counts().to_dict(), 'ok_pin_mv': [int(okt.pin_mv.min()), int(okt.pin_mv.max())],
                   'step_ntu_per_pin_mv': float(np.abs(np.diff(okt.value.values.astype(float))).mean())}
tr['bytes'] = [int(t.bytes.min()), int(t.bytes.max())]
S['transfer'] = tr
json.dump(S, open(R / 'stats.json', 'w'), indent=1)
print('stats.json written;', 'outage tests', out['n_tests'], 'degenerate', out['n_degenerate'])
