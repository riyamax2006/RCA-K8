"""Turn the top-ranked candidate into a time-ordered causal timeline a human can verify."""
import networkx as nx
from .topology import CALLS

PHRASE = {'latency_p95': 'latency', 'error_rate': 'error rate', 'cpu': 'CPU', 'mem': 'memory', 'restarts': 'restart count',
          'ready': 'readiness', 'disk': 'disk usage', 'pods_running': 'running pods', 'self_ms': 'span self-time',
          'err_origin': 'error spans originating here', 'errors': 'error logs', 'fatal': 'fatal/panic logs'}


def explain(ep, res):
    top = res['ranked'][0][0]
    kind, name = top.split(':', 1)
    ta, step = res['alarm'], ep['step']
    if kind == 'svc':
        cause = {top, 'dep:' + name} | {'pod:' + p for p in ep['pods_of'][name]} | {'node:' + ep['svc_node'][name]}
        Gc = nx.DiGraph([('svc:' + a, 'svc:' + b) for a, b in CALLS])
        effect = set(nx.ancestors(Gc, top)) if top in Gc else set()
    else:
        hosted = [s for s in ep['services'] if ep['svc_node'][s] == name]
        cause = {top} | {'pod:' + p for s in hosted for p in ep['pods_of'][s]}
        effect = {'svc:' + s for s in hosted}
    items, seen = [], set()
    for r in sorted(res['records'], key=lambda r: (r['onset'] is None, r['onset'])):
        if r['onset'] is None or r['score'] < .25 or r['entity'] not in cause | effect:
            continue
        key = (r['entity'], r['name'])
        if key in seen:
            continue
        seen.add(key)
        role = 'cause' if r['entity'] in cause else 'effect'
        text = (f"Kubernetes event {r['name']} on {r['entity']}" if r['source'] == 'events'
                else f"{PHRASE.get(r['name'], r['name'])} anomaly on {r['entity']} ({r['source']})")
        items.append({'t_rel': (r['onset'] - ta) * step, 'role': role, 'text': text})
    items.sort(key=lambda i: i['t_rel'])
    causes = [i['text'] for i in items if i['role'] == 'cause'][:4]
    effects = [i['text'] for i in items if i['role'] == 'effect'][:1]
    summary = f"Most likely root cause: {top}. " + ('Sequence: ' + ' -> '.join(causes + effects) if items else 'No corroborating timeline found.')
    return {'summary': summary, 'timeline': items}
