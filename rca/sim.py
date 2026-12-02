"""Synthetic fault-injection simulator for Online Boutique on Kubernetes.

PURPOSE: lets the whole pipeline (detect -> graph -> rank -> explain -> evaluate) be developed and
tested without a cluster. Numbers produced on simulated data validate the CODE, not the science;
the real results for the report must come from the live-cluster campaign (infra/faults.py + rca/collect.py).
"""
import numpy as np
from .topology import SERVICES, CALLS, NODES, placement

FAULTS = ['pod_kill', 'oom_kill', 'cpu_starvation', 'bad_rollout',
          'dependency_scaled_zero', 'node_drain', 'disk_fill', 'network_delay']
T, T0, STEP = 120, 80, 5      # samples, injection index, seconds per sample
_t = np.arange(T)


def _ar(rng, rel):
    e, z = np.zeros(T), rng.standard_normal(T)
    for i in range(1, T):
        e[i] = 0.5 * e[i - 1] + 0.87 * z[i]
    return rel * e


def _ramp(start, dur, mag):
    return np.clip((_t - start) / max(dur, 1e-9), 0, 1) * mag


def _win(a, b):
    return (_t >= a) & (_t < b)


def _order():
    deps = {s: [b for a, b in CALLS if a == s] for s in SERVICES}
    out, seen = [], set()

    def visit(s):
        if s in seen:
            return
        seen.add(s)
        for c in deps[s]:
            visit(c)
        out.append(s)
    for s in SERVICES:
        visit(s)
    return out, deps


def simulate(fault, seed, decoys=True):
    rng = np.random.default_rng(seed)
    svc_node = placement(rng)
    order, deps = _order()
    pods = {s: f'{s}-0' for s in SERVICES}
    pod_node = {pods[s]: svc_node[s] for s in SERVICES}
    base_self = {s: rng.uniform(4, 25) for s in SERVICES}
    self_ms = {s: base_self[s] * (1 + _ar(rng, .06)) for s in SERVICES}
    extra = {s: np.zeros(T) for s in SERVICES}
    cpu = {s: rng.uniform(.1, .4) * (1 + _ar(rng, .08)) for s in SERVICES}
    mem = {s: rng.uniform(100, 300) * (1 + _ar(rng, .02)) for s in SERVICES}
    disk = {s: rng.uniform(.1, .2) * (1 + _ar(rng, .02)) for s in SERVICES}
    own_err = {s: np.abs(.003 + .002 * rng.standard_normal(T)) for s in SERVICES}
    avail = {s: np.ones(T) for s in SERVICES}
    restarts = {s: np.zeros(T) for s in SERVICES}
    fatal_x = {s: np.zeros(T) for s in SERVICES}
    errlog_x = {s: np.zeros(T) for s in SERVICES}
    count = {n: sum(1 for s in SERVICES if svc_node[s] == n) for n in NODES}
    n_cpu = {n: .3 * (1 + _ar(rng, .05)) for n in NODES}
    n_mem = {n: .5 * (1 + _ar(rng, .03)) for n in NODES}
    n_disk = {n: .4 * (1 + _ar(rng, .02)) for n in NODES}
    n_pods = {n: np.full(T, float(count[n])) for n in NODES}
    events = []

    def ev(t, kind, obj, typ='Warning'):
        events.append({'t': int(t), 'kind': kind, 'obj': obj, 'type': typ})

    s = str(rng.choice(SERVICES)); n = svc_node[s]; p = pods[s]
    truth = {'fault': fault, 'entity': 'svc:' + s, 'service': s}

    def down(x, a, b):
        avail[x] = np.where(_win(a, b), 0.0, avail[x])

    if fault == 'cpu_starvation':
        self_ms[s] = self_ms[s] * (1 + _ramp(T0, 4, rng.uniform(2, 5)))
        cpu[s] = np.minimum(1.0, cpu[s] * (1 + _ramp(T0, 3, 3)))
        n_cpu[n] = n_cpu[n] + _ramp(T0, 3, .08)
        errlog_x[s] = errlog_x[s] + _ramp(T0, 4, 4)
    elif fault == 'oom_kill':
        k = T0 + int(rng.integers(6, 10))
        mem[s] = mem[s] + _ramp(T0, k - T0, rng.uniform(300, 600)) * (_t < k)
        down(s, k, k + int(rng.integers(5, 9)))
        restarts[s] = restarts[s] + (_t >= k)
        ev(k, 'OOMKilled', 'pod:' + p); ev(k + 3, 'BackOff', 'pod:' + p)
        fatal_x[s] = fatal_x[s] + np.where(_win(k - 1, k + 2), 12, 0)
        self_ms[s] = self_ms[s] * (1 + np.where(_win(k + 6, k + 12), 1.0, 0))
    elif fault == 'pod_kill':
        down(s, T0, T0 + int(rng.integers(4, 8)))
        ev(T0, 'Killing', 'pod:' + p, 'Normal')
    elif fault == 'bad_rollout':
        ev(T0, 'ScalingReplicaSet', 'dep:' + s, 'Normal'); ev(T0 + 2, 'Failed', 'pod:' + p); ev(T0 + 4, 'BackOff', 'pod:' + p)
        down(s, T0 + 2, T)
    elif fault == 'dependency_scaled_zero':
        ev(T0, 'ScalingReplicaSet', 'dep:' + s, 'Normal')
        down(s, T0 + 1, T)
        cpu[s] = np.where(_win(T0 + 1, T), .01, cpu[s]); mem[s] = np.where(_win(T0 + 1, T), 0.0, mem[s])
    elif fault == 'node_drain':
        n = str(rng.choice(NODES)); truth.update(entity='node:' + n, service=None)
        ev(T0, 'NodeNotSchedulable', 'node:' + n, 'Normal')
        for i, x in enumerate([x for x in SERVICES if svc_node[x] == n]):
            k = T0 + 1 + i % 3
            ev(k, 'Killing', 'pod:' + pods[x], 'Normal'); down(x, k, k + int(rng.integers(5, 9)))
        n_pods[n] = np.where(_t >= T0 + 3, 0.0, n_pods[n]); n_cpu[n] = n_cpu[n] * np.where(_t >= T0 + 3, .2, 1)
    elif fault == 'disk_fill':
        disk[s] = disk[s] + _ramp(T0, 12, .7); n_disk[n] = n_disk[n] + _ramp(T0, 12, .25)
        ev(T0 + 12, 'Evicted', 'pod:' + p); down(s, T0 + 12, T0 + 18)
        self_ms[s] = self_ms[s] * (1 + _ramp(T0 + 4, 6, .6))
    elif fault == 'network_delay':
        d = rng.uniform(80, 200)
        extra[s] = extra[s] + _ramp(T0, 2, d); self_ms[s] = self_ms[s] + _ramp(T0, 2, .15 * d)
    else:
        raise ValueError(fault)

    if decoys:   # benign noise: a transient spike elsewhere + unrelated warning / scaling events
        if rng.random() < .6:
            dsv = str(rng.choice([x for x in SERVICES if x != s])); st = int(rng.integers(62, 98))
            self_ms[dsv] = self_ms[dsv] * (1 + _ramp(st, 1, rng.uniform(.6, 1.5)) * (_t < st + 4))
        for _ in range(int(rng.integers(1, 4))):
            ev(rng.integers(30, 115), str(rng.choice(['Unhealthy', 'BackOff'])), 'pod:' + pods[str(rng.choice(SERVICES))])
        if rng.random() < .3:
            ev(rng.integers(60, 110), 'ScalingReplicaSet', 'dep:' + str(rng.choice(SERVICES)), 'Normal')

    # --- propagate through the call graph (callees first) ---
    lat, err = {}, {}
    for x in order:
        l = self_ms[x] + extra[x]
        ok = (1 - own_err[x]) * avail[x]
        for c in deps[x]:
            l = l + .6 * lat[c] * (avail[c] > .5)
            ok = ok * (1 - .7 * err[c])
        lat[x], err[x] = l, 1 - ok

    up = lambda x: avail[x] > .5
    metrics, traces, logs = {}, {}, {}
    for x in SERVICES:
        metrics['svc:' + x] = {'latency_p95': lat[x] * (1 + _ar(rng, .04)) * up(x),
                               'error_rate': err[x] + .002 * np.abs(rng.standard_normal(T)),
                               'cpu': cpu[x], 'mem': mem[x]}
        metrics['pod:' + pods[x]] = {'restarts': restarts[x], 'ready': avail[x], 'cpu': cpu[x], 'mem': mem[x], 'disk': disk[x]}
        traces['svc:' + x] = {'self_ms': self_ms[x] * up(x),
                              'err_origin': np.clip(1 - avail[x] + own_err[x], 0, 1) + .003 * np.abs(rng.standard_normal(T))}
        lam = .5 + 15 * sum(1 - avail[c] for c in deps[x]) + errlog_x[x]
        logs['svc:' + x] = {'errors': rng.poisson(np.maximum(lam, 0)).astype(float),
                            'fatal': rng.poisson(np.maximum(.2 + fatal_x[x], 0)).astype(float)}
    for nd in NODES:
        metrics['node:' + nd] = {'cpu': n_cpu[nd], 'mem': n_mem[nd], 'disk': n_disk[nd], 'pods_running': n_pods[nd]}

    return {'services': SERVICES, 'calls': CALLS, 'nodes': NODES, 'svc_node': svc_node,
            'pods_of': {x: [pods[x]] for x in SERVICES}, 'pod_node': pod_node,
            'metrics': metrics, 'traces': traces, 'logs': logs, 'events': events,
            'T': T, 't0': T0, 'step': STEP, 'truth': truth}
