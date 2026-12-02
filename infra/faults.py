#!/usr/bin/env python3
"""Fault injector + campaign runner. Appends ground truth to ground_truth.jsonl automatically.
UNTESTED against a live cluster (no Docker in the build sandbox). Week-1 task: dry-run every fault once;
any fault that fails to inject cleanly (e.g. disk_fill on distroless images) is swapped for another.
Usage: python infra/faults.py run --fault oom_kill --target cartservice
       python infra/faults.py campaign --n 200 --hold 90 --recover 90
"""
import argparse, json, random, subprocess, time, datetime
import requests

PROM = 'http://localhost:9090'
MEM_FALLBACK_MI = {'cartservice': 140, 'productcatalogservice': 70, 'recommendationservice': 60,
                   'checkoutservice': 60, 'emailservice': 70, 'adservice': 260}

NS = 'default'
SERVICES = ['frontend', 'checkoutservice', 'cartservice', 'productcatalogservice', 'currencyservice',
            'paymentservice', 'shippingservice', 'emailservice', 'recommendationservice', 'adservice', 'redis-cart']
NODES = ['rca-worker', 'rca-worker2']       # kind names workers rca-worker, rca-worker2, ...
CHAOS_DELAY = """apiVersion: chaos-mesh.org/v1alpha1
kind: NetworkChaos
metadata: {{name: rca-delay, namespace: {ns}}}
spec:
  action: delay
  mode: all
  selector: {{namespaces: [{ns}], labelSelectors: {{app: {t}}}}}
  delay: {{latency: 150ms, jitter: 10ms}}
  duration: 10m
"""


def sh(cmd, stdin=None):
    print('$', cmd)
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, input=stdin)
    if r.returncode:
        raise RuntimeError(f'{cmd}\n{r.stderr}')
    return r.stdout


def undo(t):
    return lambda: sh(f'kubectl rollout undo deploy/{t} -n {NS}')


def f_pod_kill(t, node):
    sh(f'kubectl delete pod -l app={t} --grace-period=0 --force -n {NS}'); return lambda: None


def _oom_limit_mi(t):
    try:
        r = requests.get(f'{PROM}/api/v1/query', params={
            'query': f'sum(container_memory_working_set_bytes{{namespace="{NS}",container="server",pod=~"{t}-[a-z0-9]+-[a-z0-9]+"}})'
        }, timeout=5).json()['data']['result']
        if r:
            ws_mi = float(r[0]['value'][1]) / (1024 * 1024)
            return max(16, int(round(0.55 * ws_mi)))
    except Exception:
        pass
    return max(16, int(round(0.55 * MEM_FALLBACK_MI.get(t, 64))))


def f_oom_kill(t, node):
    m = f'{_oom_limit_mi(t)}Mi'
    sh(f'kubectl set resources deploy/{t} --requests=memory={m} --limits=memory={m} -n {NS}'); return undo(t)


def f_cpu_starvation(t, node):
    sh(f'kubectl set resources deploy/{t} --requests=cpu=10m --limits=cpu=10m -n {NS}'); return undo(t)


def f_bad_rollout(t, node):   # Recreate strategy so the bad image really takes the service down
    sh(f'''kubectl patch deploy/{t} -n {NS} -p '{{"spec":{{"strategy":{{"type":"Recreate","rollingUpdate":null}}}}}}' ''')
    sh(f'kubectl set image deploy/{t} server=busybox:doesnotexist-999 -n {NS}'); return undo(t)


def f_dependency_scaled_zero(t, node):
    sh(f'kubectl scale deploy/{t} --replicas=0 -n {NS}'); return lambda: sh(f'kubectl scale deploy/{t} --replicas=1 -n {NS}')


def f_node_drain(t, node):
    sh(f'kubectl drain {node} --ignore-daemonsets --delete-emptydir-data --force --timeout=60s'); return lambda: sh(f'kubectl uncordon {node}')


def f_disk_fill(t, node):     # needs a shell in the image; distroless images will fail -> swap fault
    sh(f"kubectl exec deploy/{t} -n {NS} -- sh -c 'dd if=/dev/zero of=/tmp/fill bs=1M count=3000'")
    return lambda: sh(f"kubectl exec deploy/{t} -n {NS} -- rm -f /tmp/fill")


def f_network_delay(t, node):
    sh('kubectl apply -f -', stdin=CHAOS_DELAY.format(ns=NS, t=t)); return lambda: sh(f'kubectl delete networkchaos rca-delay -n {NS}')


FAULTS = {k[2:]: v for k, v in globals().items() if k.startswith('f_')}


def run_one(fault, target, node, hold, recover, log='ground_truth.jsonl'):
    start = time.time(); revert = FAULTS[fault](target, node)
    time.sleep(hold); end = time.time(); revert(); time.sleep(recover)
    rec = {'fault': fault, 'target': target, 'node': node if fault == 'node_drain' else None,
           'truth': f'node:{node}' if fault == 'node_drain' else f'svc:{target}',
           'start': datetime.datetime.utcfromtimestamp(start).isoformat() + 'Z', 'start_unix': start, 'end_unix': end}
    open(log, 'a').write(json.dumps(rec) + '\n'); print('logged', rec); return rec


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('run'); r.add_argument('--fault', choices=FAULTS, required=True); r.add_argument('--target', default='cartservice')
    r.add_argument('--node', default=NODES[0]); r.add_argument('--hold', type=int, default=90); r.add_argument('--recover', type=int, default=90)
    c = sub.add_parser('campaign'); c.add_argument('--n', type=int, default=200); c.add_argument('--hold', type=int, default=90)
    c.add_argument('--recover', type=int, default=90); c.add_argument('--faults', default=','.join(FAULTS))
    a = ap.parse_args()
    if a.cmd == 'run':
        run_one(a.fault, a.target, a.node, a.hold, a.recover)
    else:
        names = a.faults.split(',')
        for i in range(a.n):
            f = names[i % len(names)]
            try:
                run_one(f, random.choice(SERVICES), random.choice(NODES), a.hold, a.recover)
            except Exception as e:
                print('FAULT FAILED, skipping (swap it if it keeps failing):', f, e)
