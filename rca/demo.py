#!/usr/bin/env python3
"""Live or replay single-episode demo for Cross-Signal RCA on kind-rca."""
import argparse, datetime, json, os, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from infra.faults import FAULTS, NS, NODES
from infra.campaign import check_context, wait_default_ready
from rca.collect import build_episode
from rca.graphrank import rank
from rca.baselines import latency_only, trace_only, microrca_style
from rca.explain import explain
from rca.topology import POS

DEMO_PATH = os.path.join(ROOT, 'demo', 'last_episode.json')
EVENTS_PATH = os.path.join(ROOT, 'events.jsonl')


def _pos(entity):
    name = entity.split(':', 1)[1]
    if name in POS:
        return POS[name]
    if name == 'rca-worker':
        return (330, 490)
    if name == 'rca-worker2':
        return (620, 490)
    return (480, 490)


def _baseline_timeline(ep, name, res):
    if 'records' in res:
        return explain(ep, res)
    top = res['ranked'][0][0]
    sig = 'latency_p95' if 'latency' in name.lower() else 'self_ms / err_origin'
    return {'summary': f'{name} top candidate: {top} (from {sig}).', 'timeline': []}


def analyze(ep):
    methods = {
        'Ours (all signals)': rank(ep),
        'Baseline: latency-only': latency_only(ep),
        'Baseline: trace-only': trace_only(ep),
        'Baseline: MicroRCA-style': microrca_style(ep),
    }
    out = {}
    for m, res in methods.items():
        ex = explain(ep, res) if 'records' in res else _baseline_timeline(ep, m, res)
        print(f'\n=== {m} (alarm={res["alarm"]}, detected={res["detected"]}, {res["ms"]:.1f}ms) ===')
        for i, (cand, sc) in enumerate(res['ranked'][:3], 1):
            mark = ' [TRUTH]' if cand == ep['truth']['entity'] else ''
            print(f'  #{i}: {cand:28s} {sc:.5f}{mark}')
        print('  Summary:', ex['summary'])
        for item in ex['timeline'][:8]:
            sign = '+' if item['t_rel'] >= 0 else ''
            print(f"    {sign}{item['t_rel']}s [{item['role']}] {item['text']}")
        out[m] = {'ranked': [[k, round(v, 5)] for k, v in res['ranked'][:5]], 'summary': ex['summary'], 'timeline': ex['timeline']}

    r_ours = methods['Ours (all signals)']
    cand_map = dict(r_ours['ranked'])
    nodes = [{'id': k, 'x': _pos(k)[0], 'y': _pos(k)[1], 'score': round(v, 5), 'kind': k.split(':')[0]}
             for k, v in cand_map.items()]
    ep['dashboard'] = {
        'fault': ep['truth']['fault'],
        'truth': ep['truth']['entity'],
        'ranked': out['Ours (all signals)']['ranked'],
        'nodes': nodes,
        'edges': [[a, b] for a, b in ep['calls']],
        'placement': {s: n for s, n in ep['svc_node'].items()},
        'summary': out['Ours (all signals)']['summary'],
        'timeline': out['Ours (all signals)']['timeline'],
        'methods': out,
    }
    return ep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--fault', choices=list(FAULTS), default='pod_kill')
    ap.add_argument('--target', default='cartservice')
    ap.add_argument('--hold', type=int, default=45)
    ap.add_argument('--settle', type=int, default=90)
    ap.add_argument('--replay', default=None, help='Path to saved episode JSON to replay without injecting')
    a = ap.parse_args()

    if a.replay:
        ep = json.load(open(a.replay))
        print(f'[demo] replaying {a.replay} (truth={ep["truth"]})')
        analyze(ep)
        return

    check_context()
    wait_default_ready(timeout=60)
    start = time.time()
    revert = FAULTS[a.fault](a.target, NODES[0])
    print(f'[demo] injected {a.fault} on {a.target}; holding {a.hold}s...', flush=True)
    time.sleep(a.hold)
    end = time.time()
    revert()
    wait_default_ready(timeout=150)
    print(f'[demo] recovered; settling {a.settle}s before collecting...', flush=True)
    time.sleep(a.settle)

    rec = {
        'fault': a.fault, 'target': a.target, 'node': None, 'truth': f'svc:{a.target}',
        'start': datetime.datetime.utcfromtimestamp(start).isoformat() + 'Z',
        'start_unix': start, 'end_unix': end,
    }
    ep = build_episode(start, EVENTS_PATH, rec, pre=120, post=120)
    analyze(ep)
    os.makedirs(os.path.dirname(DEMO_PATH), exist_ok=True)
    with open(DEMO_PATH, 'w') as fp:
        json.dump(ep, fp, default=lambda o: o.tolist() if hasattr(o, 'tolist') else o)
    print(f'\n[demo] saved {DEMO_PATH}')


if __name__ == '__main__':
    main()
