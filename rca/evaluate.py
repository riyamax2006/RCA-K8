"""Evaluation campaign: Top-1/Top-3, time to detect/diagnose, per-fault accuracy, baselines, ablation."""
import argparse, json, os, numpy as np
from .sim import simulate, FAULTS, STEP
from .graphrank import rank, ALL
from .baselines import latency_only, trace_only, microrca_style
from .explain import explain
from .topology import POS

METHODS = {
    'Ours (all signals)': lambda e: rank(e),
    'Ours, no metrics': lambda e: rank(e, use=('traces', 'logs', 'events')),
    'Ours, no traces': lambda e: rank(e, use=('metrics', 'logs', 'events')),
    'Ours, no logs': lambda e: rank(e, use=('metrics', 'traces', 'events')),
    'Ours, no events': lambda e: rank(e, use=('metrics', 'traces', 'logs')),
    'Ours (CUSUM detector)': lambda e: rank(e, method='cusum'),
    'Baseline: latency-only': latency_only,
    'Baseline: trace-only': trace_only,
    'Baseline: MicroRCA-style': microrca_style,
}
TABLE_FAULT = ['Ours (all signals)', 'Baseline: latency-only', 'Baseline: trace-only', 'Baseline: MicroRCA-style']


def hit(res, truth, k):
    return truth in [c for c, _ in res['ranked'][:k]]


def run(n_per_fault=30, seed0=1000, out='dashboard'):
    eps = [(f, simulate(f, seed0 + i * 31 + j)) for j, f in enumerate(FAULTS) for i in range(n_per_fault)]
    stats = {m: {'top1': [], 'top3': [], 'ms': [], 'delay': [], 'det': [], 'f': {f: [[], []] for f in FAULTS}} for m in METHODS}
    for f, ep in eps:
        tr = ep['truth']['entity']
        for m, fn in METHODS.items():
            r = fn(ep); s = stats[m]
            h1, h3 = hit(r, tr, 1), hit(r, tr, 3)
            s['top1'].append(h1); s['top3'].append(h3); s['ms'].append(r['ms'])
            s['det'].append(r['detected']); s['delay'].append((r['alarm'] - ep['t0']) * STEP)
            s['f'][f][0].append(h1); s['f'][f][1].append(h3)
    pct = lambda x: round(100 * float(np.mean(x)), 1)
    summary = [{'method': m, 'top1': pct(s['top1']), 'top3': pct(s['top3']), 'diagnose_ms': round(float(np.mean(s['ms'])), 1),
                'detect_s': round(float(np.mean(s['delay'])), 1), 'detect_rate': pct(s['det'])} for m, s in stats.items()]
    per_fault = {m: {f: [pct(stats[m]['f'][f][0]), pct(stats[m]['f'][f][1])] for f in FAULTS} for m in TABLE_FAULT}
    # one explained example per fault type for the dashboard
    examples = []
    for f in FAULTS:
        ep = next(e for ff, e in eps if ff == f)
        r = rank(ep); ex = explain(ep, r); cand = dict(r['ranked'])
        nodes = [{'id': k, 'x': POS[k.split(':')[1]][0], 'y': POS[k.split(':')[1]][1], 'score': round(v, 5),
                  'kind': k.split(':')[0]} for k, v in cand.items()]
        examples.append({'fault': f, 'truth': ep['truth']['entity'], 'ranked': [[k, round(v, 5)] for k, v in r['ranked'][:5]],
                         'nodes': nodes, 'edges': [[a, b] for a, b in ep['calls']],
                         'placement': {s: n for s, n in ep['svc_node'].items()}, 'summary': ex['summary'], 'timeline': ex['timeline']})
    res = {'config': {'episodes': len(eps), 'per_fault': n_per_fault, 'source': 'SIMULATED (validates code, not for the report)'},
           'summary': summary, 'per_fault': per_fault, 'examples': examples}
    os.makedirs(out, exist_ok=True)
    json.dump(res, open(os.path.join(out, 'results.json'), 'w'), indent=1)
    open(os.path.join(out, 'results.js'), 'w').write('window.RESULTS=' + json.dumps(res) + ';')
    return res


def md(res):
    L = [f"Episodes: {res['config']['episodes']} ({res['config']['source']})\n",
         '| Method | Top-1 % | Top-3 % | Detect (s) | Diagnose (ms) |', '|---|---|---|---|---|']
    L += [f"| {r['method']} | {r['top1']} | {r['top3']} | {r['detect_s']} | {r['diagnose_ms']} |" for r in res['summary']]
    L += ['', 'Top-1 % per fault type', '', '| Fault | ' + ' | '.join(res['per_fault']) + ' |', '|---|' + '---|' * len(res['per_fault'])]
    for f in FAULTS:
        L.append(f'| {f} | ' + ' | '.join(str(v[f][0]) for v in res['per_fault'].values()) + ' |')
    return '\n'.join(L)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--n', type=int, default=30); ap.add_argument('--out', default='dashboard'); ap.add_argument('--seed0', type=int, default=20000)
    a = ap.parse_args(); r = run(a.n, seed0=a.seed0, out=a.out); t = md(r); print(t); open('RESULTS_SIMULATED.md', 'w').write(t)
