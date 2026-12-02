"""Real-cluster collector: Prometheus + Jaeger + Loki + Kubernetes events -> the same episode dict the
detectors/ranker already consume. UNTESTED against a live cluster; adjust queries/labels to your install.

  python -m rca.collect watch-events events.jsonl        # run during the whole campaign
  python -m rca.collect episode --truth ground_truth.jsonl --index 0 --out ep0.json
"""
import datetime, json, re, sys, time
import numpy as np, requests
from .topology import SERVICES, CALLS
NODES = ['rca-worker', 'rca-worker2']   # kind node names for a cluster named 'rca'

PROM, JAEGER, LOKI = 'http://localhost:9090', 'http://localhost:16686', 'http://localhost:3100'
STEP, PRE, POST = 2, 120, 120      # seconds per sample (120//2=60 matches detect.BASE); pre/post seconds around injection
NS = 'default'


def prom_range(q, t0, t1):
    r = requests.get(f'{PROM}/api/v1/query_range', params={'query': q, 'start': t0, 'end': t1, 'step': STEP}, timeout=30).json()
    res = r['data']['result']
    n = int((t1 - t0) // STEP) + 1
    out = np.full(n, np.nan)
    if res:
        for ts, v in res[0]['values']:
            out[int((float(ts) - t0) // STEP)] = float(v)
    return np.nan_to_num(out, nan=0.0)


def _is_err_span(sp):
    if sp.get('status', {}).get('code') in (2, 'STATUS_CODE_ERROR'):
        return True
    return any(a.get('key') == 'error' and a.get('value', {}).get('boolValue') for a in sp.get('attributes', []))


def jaeger_series(svc, t0, t1, n):
    """Per-bucket p95 inclusive latency, mean self-time and error-origin fraction for a service's spans (Jaeger v3 OTLP JSON)."""
    iso = lambda t: datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isoformat()
    r = requests.get(f'{JAEGER}/api/v3/traces', params={
        'query.service_name': svc, 'query.start_time_min': iso(t0), 'query.start_time_max': iso(t1), 'query.num_traces': 1500
    }, timeout=60).json()
    traces = {}
    for rs in r.get('result', {}).get('resourceSpans', []):
        attrs = rs.get('resource', {}).get('attributes', [])
        rsvc = next((a['value'].get('stringValue', '') for a in attrs if a.get('key') == 'service.name'), '')
        for ss in rs.get('scopeSpans', []):
            for sp in ss.get('spans', []):
                dur = (int(sp['endTimeUnixNano']) - int(sp['startTimeUnixNano'])) / 1e6
                item = (rsvc, sp['spanId'], sp.get('parentSpanId', ''), int(sp['startTimeUnixNano']) / 1e9, dur, _is_err_span(sp))
                traces.setdefault(sp['traceId'], []).append(item)
    lat, selfm, errs, tot = [[] for _ in range(n)], [[] for _ in range(n)], np.zeros(n), np.ones(n)
    for spans in traces.values():
        kids = {}
        for item in spans:
            if item[2]:
                kids.setdefault(item[2], []).append(item)
        for rsvc, sid, _, start_s, dur, is_err in spans:
            if rsvc != svc:
                continue
            b = int((start_s - t0) // STEP)
            if not 0 <= b < n:
                continue
            ch = kids.get(sid, [])
            lat[b].append(dur)
            selfm[b].append(max(0.0, dur - sum(c[4] for c in ch)))
            if is_err and not any(c[5] for c in ch):
                errs[b] += 1
            tot[b] += 1
    f = lambda L, fn: np.array([fn(x) if x else 0.0 for x in L])
    return f(lat, lambda x: np.percentile(x, 95)), f(selfm, np.mean), errs / tot


def loki_count(svc, pattern, t0, t1):
    q = f'sum(count_over_time({{app="{svc}"}} |~ "{pattern}" [{STEP}s]))'
    r = requests.get(f'{LOKI}/loki/api/v1/query_range', params={'query': q, 'start': int(t0 * 1e9), 'end': int(t1 * 1e9), 'step': STEP}, timeout=30).json()
    n = int((t1 - t0) // STEP) + 1
    out = np.zeros(n)
    for res in r['data']['result']:
        for ts, v in res['values']:
            i = int((float(ts) - t0) // STEP)
            if 0 <= i < n:
                out[i] = float(v)
    return out


def watch_events(path):
    """Kubernetes events API watcher -> JSONL (kind=reason, obj=pod:/dep:/node: normalized to our entity names)."""
    from kubernetes import client, config, watch
    config.load_kube_config(); v1 = client.CoreV1Api()
    for e in watch.Watch().stream(v1.list_event_for_all_namespaces):
        o = e['object']; k, nm = o.involved_object.kind, o.involved_object.name
        if k == 'Pod':   obj = 'pod:' + re.sub(r'-[a-z0-9]+-[a-z0-9]+$', '', nm) + '-0'
        elif k in ('Deployment', 'ReplicaSet'): obj = 'dep:' + re.sub(r'-[a-z0-9]{6,10}$', '', nm)
        elif k == 'Node': obj = 'node:' + nm
        else: continue
        ts = (o.last_timestamp or o.event_time or o.metadata.creation_timestamp).timestamp()
        open(path, 'a').write(json.dumps({'ts': ts, 'kind': o.reason, 'obj': obj, 'type': o.type}) + '\n')


def build_episode(inject_unix, events_path, truth, node_names=NODES, pre=PRE, post=POST):
    t0, t1 = inject_unix - pre, inject_unix + post
    n = int((t1 - t0) // STEP) + 1
    metrics, traces, logs = {}, {}, {}
    for s in SERVICES:
        pod = f'{s}-0'; sel = f'namespace="{NS}",container!="",pod=~"{s}-[a-z0-9]+-[a-z0-9]+"'
        lat, selfm, errf = jaeger_series(s, t0, t1, n)
        cpu = prom_range(f'sum(rate(container_cpu_usage_seconds_total{{{sel}}}[2m]))', t0, t1)
        mem = prom_range(f'sum(container_memory_working_set_bytes{{{sel}}})/1e6', t0, t1)
        rst = prom_range(f'sum(kube_pod_container_status_restarts_total{{namespace="{NS}",pod=~"{s}-[a-z0-9]+-[a-z0-9]+"}})', t0, t1)
        oom = prom_range(f'sum(kube_pod_container_status_last_terminated_reason{{namespace="{NS}",reason="OOMKilled",pod=~"{s}-[a-z0-9]+-[a-z0-9]+"}})', t0, t1)
        rdy = prom_range(f'sum(kube_pod_status_ready{{namespace="{NS}",condition="true",pod=~"{s}-[a-z0-9]+-[a-z0-9]+"}})', t0, t1)
        metrics['svc:' + s] = {'latency_p95': lat, 'error_rate': errf, 'cpu': cpu, 'mem': mem}
        metrics['pod:' + pod] = {'restarts': rst, 'oom_killed': oom, 'ready': rdy, 'cpu': cpu, 'mem': mem}
        traces['svc:' + s] = {'self_ms': selfm, 'err_origin': errf}
        logs['svc:' + s] = {'errors': loki_count(s, '(?i)error|fail|refused', t0, t1), 'fatal': loki_count(s, '(?i)panic|fatal|oom', t0, t1)}
    node_of = {}
    for r in requests.get(f'{PROM}/api/v1/query', params={'query': f'kube_pod_info{{namespace="{NS}"}}'}).json()['data']['result']:
        m = r['metric']; node_of[re.sub(r'-[a-z0-9]+-[a-z0-9]+$', '', m['pod'])] = m['node']
    for nd in node_names:   # node-exporter 'instance' is an IP, so join to node name via node_uname_info
        J = f'* on(instance) group_left(nodename) node_uname_info{{nodename="{nd}"}}'
        metrics['node:' + nd] = {'cpu': prom_range(f'1-avg(rate(node_cpu_seconds_total{{mode="idle"}}[2m]) {J})', t0, t1),
                                 'mem': prom_range(f'1-avg(node_memory_MemAvailable_bytes/node_memory_MemTotal_bytes {J})', t0, t1),
                                 'disk': prom_range(f'1-avg(node_filesystem_avail_bytes{{mountpoint="/var"}}/node_filesystem_size_bytes{{mountpoint="/var"}} {J})', t0, t1),
                                 'pods_running': prom_range(f'count(kube_pod_info{{node="{nd}"}})', t0, t1)}
    ev = []
    for line in open(events_path):
        e = json.loads(line)
        if t0 <= e['ts'] <= t1:
            ev.append({'t': int((e['ts'] - t0) // STEP), 'kind': e['kind'], 'obj': e['obj'], 'type': e['type']})
    svc_node = {s: node_of.get(s, node_names[0]) for s in SERVICES}
    return {'services': SERVICES, 'calls': CALLS, 'nodes': node_names, 'svc_node': svc_node,
            'pods_of': {s: [f'{s}-0'] for s in SERVICES}, 'pod_node': {f'{s}-0': svc_node[s] for s in SERVICES},
            'metrics': metrics, 'traces': traces, 'logs': logs, 'events': ev, 'T': n, 't0': int(pre // STEP), 'step': STEP,
            'truth': {'fault': truth['fault'], 'entity': truth['truth'], 'service': truth.get('target')}}


if __name__ == '__main__':
    if sys.argv[1] == 'watch-events':
        watch_events(sys.argv[2])
    else:
        import argparse
        ap = argparse.ArgumentParser(); ap.add_argument('cmd'); ap.add_argument('--truth', default='ground_truth.jsonl')
        ap.add_argument('--events', default='events.jsonl'); ap.add_argument('--index', type=int, default=0); ap.add_argument('--out', default='episode.json')
        a = ap.parse_args(); tr = [json.loads(l) for l in open(a.truth)][a.index]
        ep = build_episode(tr['start_unix'], a.events, tr)
        json.dump(ep, open(a.out, 'w'), default=lambda o: o.tolist() if hasattr(o, 'tolist') else o)
        print('wrote', a.out)
