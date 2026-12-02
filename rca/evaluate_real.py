#!/usr/bin/env python3
"""Evaluate real-cluster campaign episodes through rank(), 3 baselines, and signal ablation."""
import argparse, glob, json, os, sys
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from rca.graphrank import rank
from rca.baselines import latency_only, trace_only, microrca_style
from rca.explain import explain
from rca.topology import POS

TRACED_SERVICES = {'frontend', 'checkoutservice', 'productcatalogservice',
                   'recommendationservice', 'emailservice', 'paymentservice'}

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
CORE_METHODS = ['Ours (all signals)', 'Baseline: latency-only', 'Baseline: trace-only', 'Baseline: MicroRCA-style']


def _pos(entity):
    name = entity.split(':', 1)[1]
    if name in POS:
        return POS[name]
    if name == 'rca-worker':
        return (330, 490)
    if name == 'rca-worker2':
        return (620, 490)
    return (480, 490)


def hit(res, truth, k):
    return truth in [c for c, _ in res['ranked'][:k]]


def evaluate_real(campaign_dir='campaign', out_dir='results'):
    paths = sorted(glob.glob(os.path.join(ROOT, campaign_dir, 'ep_*.json')))
    if not paths:
        raise RuntimeError(f'No episode files found in {campaign_dir}/ep_*.json')
    eps = [json.load(open(p)) for p in paths]
    faults = sorted({ep['truth']['fault'] for ep in eps})

    stats = {
        m: {
            'top1': [], 'top3': [], 'ms': [], 'delay': [], 'det': [],
            'f': {f: [[], []] for f in faults},
            'traced': [[], []], 'untraced': [[], []],
        }
        for m in METHODS
    }

    for ep in eps:
        tr = ep['truth']['entity']
        f = ep['truth']['fault']
        svc = ep['truth'].get('service') or (tr.split(':', 1)[1] if tr.startswith('svc:') else '')
        grp = 'traced' if svc in TRACED_SERVICES else 'untraced'
        for m, fn in METHODS.items():
            r = fn(ep)
            s = stats[m]
            h1, h3 = hit(r, tr, 1), hit(r, tr, 3)
            s['top1'].append(h1); s['top3'].append(h3); s['ms'].append(r['ms'])
            s['det'].append(r['detected'])
            s['delay'].append((r['alarm'] - ep['t0']) * ep['step'])
            s['f'][f][0].append(h1); s['f'][f][1].append(h3)
            s[grp][0].append(h1); s[grp][1].append(h3)

    pct = lambda x: round(100 * float(np.mean(x)), 1) if x else 0.0
    mean_or_zero = lambda x: round(float(np.mean(x)), 1) if x else 0.0

    summary = [
        {
            'method': m,
            'top1': pct(s['top1']),
            'top3': pct(s['top3']),
            'diagnose_ms': mean_or_zero(s['ms']),
            'detect_s': mean_or_zero(s['delay']),
            'detect_rate': pct(s['det']),
        }
        for m, s in stats.items()
    ]
    per_fault = {m: {f: [pct(stats[m]['f'][f][0]), pct(stats[m]['f'][f][1])] for f in faults} for m in CORE_METHODS}
    traced_vs_untraced = {
        m: {
            'traced': [pct(stats[m]['traced'][0]), pct(stats[m]['traced'][1]), len(stats[m]['traced'][0])],
            'untraced': [pct(stats[m]['untraced'][0]), pct(stats[m]['untraced'][1]), len(stats[m]['untraced'][0])],
        }
        for m in CORE_METHODS
    }

    examples = []
    for f in faults:
        ep = next(e for e in eps if e['truth']['fault'] == f)
        r = rank(ep); ex = explain(ep, r); cand = dict(r['ranked'])
        nodes = [{'id': k, 'x': _pos(k)[0], 'y': _pos(k)[1], 'score': round(v, 5), 'kind': k.split(':')[0]}
                 for k, v in cand.items()]
        examples.append({
            'fault': f,
            'truth': ep['truth']['entity'],
            'ranked': [[k, round(v, 5)] for k, v in r['ranked'][:5]],
            'nodes': nodes,
            'edges': [[a, b] for a, b in ep['calls']],
            'placement': {s: n for s, n in ep['svc_node'].items()},
            'summary': ex['summary'],
            'timeline': ex['timeline'],
        })

    n_traced = sum(1 for ep in eps if (ep['truth'].get('service') or '') in TRACED_SERVICES)
    res = {
        'config': {
            'episodes': len(eps),
            'traced_episodes': n_traced,
            'untraced_episodes': len(eps) - n_traced,
            'faults': faults,
            'source': 'REAL DATA (kind-rca cluster)',
        },
        'summary': summary,
        'per_fault': per_fault,
        'traced_vs_untraced': traced_vs_untraced,
        'examples': examples,
    }

    out_abs = os.path.join(ROOT, out_dir)
    os.makedirs(out_abs, exist_ok=True)
    with open(os.path.join(out_abs, 'results.json'), 'w') as fp:
        json.dump(res, fp, indent=1)
    md_text = render_md(res)
    with open(os.path.join(out_abs, 'results.md'), 'w') as fp:
        fp.write(md_text)
    return res, md_text


def render_md(res):
    cfg = res['config']
    L = [
        f"Episodes: n={cfg['episodes']} (traced={cfg['traced_episodes']}, untraced={cfg['untraced_episodes']}) — {cfg['source']}\n",
        '| Method | Top-1 % | Top-3 % | Detect Rate % | Detect (s) | Diagnose (ms) |',
        '|---|---|---|---|---|---|',
    ]
    L += [f"| {r['method']} | {r['top1']} | {r['top3']} | {r['detect_rate']} | {r['detect_s']} | {r['diagnose_ms']} |"
          for r in res['summary']]
    L += ['', '### Top-1 % / Top-3 % per fault type', '',
          '| Fault | ' + ' | '.join(res['per_fault']) + ' |',
          '|---|' + '---|' * len(res['per_fault'])]
    for f in cfg['faults']:
        vals = [f"{v[f][0]} / {v[f][1]}" for v in res['per_fault'].values()]
        L.append(f"| {f} | " + ' | '.join(vals) + ' |')
    L += ['', '### Traced vs Untraced targets (Top-1 % / Top-3 %)', '',
          '| Method | Traced (n=' + str(cfg['traced_episodes']) + ') | Untraced (n=' + str(cfg['untraced_episodes']) + ') |',
          '|---|---|---|']
    for m, d in res['traced_vs_untraced'].items():
        L.append(f"| {m} | {d['traced'][0]} / {d['traced'][1]} | {d['untraced'][0]} / {d['untraced'][1]} |")
    return '\n'.join(L) + '\n'


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--campaign', default='campaign')
    ap.add_argument('--out', default='results')
    a = ap.parse_args()
    _, md_text = evaluate_real(a.campaign, a.out)
    print(md_text)
