"""exp_fix.py - the one-line temperature correction against the project firmware, same bench, same inputs.
Writes results/tempfix.json."""
import json, subprocess
from pathlib import Path
B = Path(__file__).resolve().parent; R = B / 'results'; (B / 'runs').mkdir(exist_ok=True)

def run(build, tag, **kw):
    out = B / 'runs' / f'fix_{build}_{tag}.tsv'
    p = subprocess.run([str(B / 'builds' / build), f'out={out}', 'log=2'] + [f'{k}={v}' for k, v in kw.items()],
                       capture_output=True, text=True, check=True)
    summ = json.loads(p.stdout.strip().splitlines()[-1])
    smp = [l.split('\t')[2] for l in out.read_text().splitlines() if '\tSMP\t' in l]
    return summ, smp

res = {'in_range': [], 'out_of_range': []}
same = total = 0
for t in list(range(0, 56, 5)):                      # the twelve temperatures of the transfer sweep
    _, a = run('gprs', f't{t}', dur_s=600, temp=f'0:{t}'); _, b = run('temp_bound', f't{t}', dur_s=600, temp=f'0:{t}')
    assert len(a) == len(b) and len(a) > 100
    total += len(a); same += sum(x == y for x, y in zip(a, b))
    res['in_range'].append({'temp_c': t, 'reports': len(a), 'identical': sum(x == y for x, y in zip(a, b))})
res['in_range_reports'] = total; res['in_range_identical'] = same
for t, name in ((-5, 'below range'), (60, 'above range'), (85, 'power-on value'), (-999, 'probe absent')):
    row = {'temp_c': t, 'case': name}
    for build in ('gprs', 'temp_bound'):
        _, s = run(build, f'o{t}', dur_s=30, temp=f'0:{t}'); d = json.loads(s[0])
        row[build] = {'temperature': d['temperature'], 'tds_status': d['tds']['status'], 'tds_value': 'estimated_ppm' in d['tds'],
                      'compensation_c': d['tds'].get('compensation_c')}
    res['out_of_range'].append(row)
for build in ('gprs', 'temp_bound'):                 # a day with the probe at its power-on value: does the database still accept?
    summ, s = run(build, 'day85', dur_s=86400, temp='0:85', seed=1)
    res[f'day85_{build}'] = {k: summ[k] for k in summ if isinstance(summ[k], (int, float))}
json.dump(res, open(R / 'tempfix.json', 'w'), indent=1)
print(json.dumps({k: res[k] for k in ('in_range_reports', 'in_range_identical')}))
for r in res['out_of_range']: print(r)
print(res['day85_gprs']); print(res['day85_temp_bound'])
