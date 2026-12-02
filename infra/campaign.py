#!/usr/bin/env python3
"""Real-cluster fault-injection campaign runner (resumable, fault-tolerant).

Order:
  1. Group 1 (4 faults x 4 targets = 16 injections, shuffled with seed 0):
     cartservice, productcatalogservice, recommendationservice, checkoutservice
  2. Group 2 (4 faults x 2 targets = 8 injections, shuffled with seed 0):
     emailservice, adservice

Usage:
  python3 infra/campaign.py --targets cartservice --limit 4   # smoke test
  python3 infra/campaign.py                                   # full campaign (resumes)
"""
import argparse, datetime, json, os, random, subprocess, sys, time, traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from infra.faults import FAULTS, NS, NODES
from rca.collect import build_episode

FAULTS_LIST = ['pod_kill', 'oom_kill', 'cpu_starvation', 'dependency_scaled_zero']
GROUP1 = ['cartservice', 'productcatalogservice', 'recommendationservice', 'checkoutservice']
GROUP2 = ['emailservice', 'adservice']
EVENTS_PATH = os.path.join(ROOT, 'events.jsonl')
CAMPAIGN_DIR = os.path.join(ROOT, 'campaign')
TRUTH_PATH = os.path.join(CAMPAIGN_DIR, 'ground_truth.jsonl')


def _sh(cmd):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f'{cmd}\n{r.stderr.strip()}')
    return r.stdout.strip()


def check_context():
    ctx = _sh('kubectl config current-context')
    if ctx != 'kind-rca':
        raise RuntimeError(f'Expected kubectl context kind-rca, got {ctx!r}')
    print(f'[campaign] verified kubectl context: {ctx}', flush=True)


def wait_default_ready(timeout=150):
    t_end = time.time() + timeout
    while time.time() < t_end:
        raw = _sh(f'kubectl get pods -n {NS} -o json')
        items = json.loads(raw).get('items', [])
        not_ready = []
        for p in items:
            nm = p['metadata']['name']
            if p['metadata'].get('deletionTimestamp'):
                not_ready.append(f'{nm}(Terminating)')
                continue
            phase = p.get('status', {}).get('phase', '')
            cs = p.get('status', {}).get('containerStatuses', [])
            if phase != 'Running' or not cs or not all(c.get('ready') for c in cs):
                not_ready.append(f'{nm}({phase})')
        if items and not not_ready:
            return True
        time.sleep(5)
    raise TimeoutError(f'Pods not all Ready within {timeout}s: {not_ready}')


def build_schedule(targets_filter=None):
    rng = random.Random(0)
    g1 = [(f, t) for t in GROUP1 for f in FAULTS_LIST]
    rng.shuffle(g1)
    g2 = [(f, t) for t in GROUP2 for f in FAULTS_LIST]
    rng.shuffle(g2)
    sched = g1 + g2
    if targets_filter:
        allowed = set(targets_filter)
        sched = [(f, t) for f, t in sched if t in allowed]
    return sched


def load_completed():
    done_pairs, next_idx = set(), 0
    if os.path.exists(TRUTH_PATH):
        for line in open(TRUTH_PATH):
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            idx = rec.get('index', next_idx)
            ep_path = os.path.join(CAMPAIGN_DIR, f'ep_{idx:03d}.json')
            if os.path.exists(ep_path) and os.path.getsize(ep_path) > 0:
                done_pairs.add((rec['fault'], rec['target']))
            next_idx = max(next_idx, idx + 1)
    return done_pairs, next_idx


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--hold', type=int, default=45)
    ap.add_argument('--settle', type=int, default=90)
    ap.add_argument('--ready-timeout', type=int, default=150)
    ap.add_argument('--pre', type=int, default=120)
    ap.add_argument('--post', type=int, default=120)
    ap.add_argument('--limit', type=int, default=None)
    ap.add_argument('--targets', default=None, help='Comma-separated target subset (e.g. cartservice)')
    ap.add_argument('--faults', default=None, help='Comma-separated fault subset')
    a = ap.parse_args()

    check_context()
    os.makedirs(CAMPAIGN_DIR, exist_ok=True)
    if not os.path.exists(EVENTS_PATH):
        raise RuntimeError(f'Missing {EVENTS_PATH}; start watch-events first.')

    targets_filter = a.targets.split(',') if a.targets else None
    sched = build_schedule(targets_filter)
    if a.faults:
        allowed_f = set(a.faults.split(','))
        sched = [(f, t) for f, t in sched if f in allowed_f]

    done_pairs, next_idx = load_completed()
    pending = [(f, t) for f, t in sched if (f, t) not in done_pairs]
    if a.limit is not None:
        pending = pending[:a.limit]

    print(f'[campaign] schedule={len(sched)}, already_done={len(done_pairs)}, to_run={len(pending)}, next_idx={next_idx}', flush=True)

    for k, (fault, target) in enumerate(pending):
        idx = next_idx
        print(f'\n[campaign] === ({k + 1}/{len(pending)}) idx={idx:03d} fault={fault} target={target} ===', flush=True)
        revert = None
        try:
            wait_default_ready(timeout=60)
            start = time.time()
            revert = FAULTS[fault](target, NODES[0])
            print(f'[campaign] injected at {datetime.datetime.utcfromtimestamp(start).isoformat()}Z; holding {a.hold}s...', flush=True)
            time.sleep(a.hold)
            end = time.time()
            revert()
            revert = None
            t_rev = time.time()
            wait_default_ready(timeout=a.ready_timeout)
            rec_s = round(time.time() - t_rev, 1)
            print(f'[campaign] all default pods Ready in {rec_s}s; settling {a.settle}s...', flush=True)
            time.sleep(a.settle)

            rec = {
                'index': idx,
                'fault': fault,
                'target': target,
                'node': None,
                'truth': f'svc:{target}',
                'start': datetime.datetime.utcfromtimestamp(start).isoformat() + 'Z',
                'start_unix': start,
                'end_unix': end,
                'recovery_s': rec_s,
            }
            ep = build_episode(start, EVENTS_PATH, rec, pre=a.pre, post=a.post)
            ep_path = os.path.join(CAMPAIGN_DIR, f'ep_{idx:03d}.json')
            with open(ep_path, 'w') as fp:
                json.dump(ep, fp, default=lambda o: o.tolist() if hasattr(o, 'tolist') else o)
            with open(TRUTH_PATH, 'a') as fp:
                fp.write(json.dumps(rec) + '\n')
            next_idx += 1
            print(f'[campaign] saved {ep_path} (T={ep["T"]}, events={len(ep["events"])})', flush=True)
        except Exception as e:
            print(f'[campaign] ERROR on {fault}/{target}: {e}', flush=True)
            traceback.print_exc()
            if revert is not None:
                try:
                    revert()
                except Exception as re_err:
                    print(f'[campaign] revert failed: {re_err}', flush=True)
            try:
                wait_default_ready(timeout=a.ready_timeout)
            except Exception as w_err:
                print(f'[campaign] wait_ready failed after error: {w_err}', flush=True)


if __name__ == '__main__':
    main()
