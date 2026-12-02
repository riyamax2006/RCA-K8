"""Evidence fusion + personalized-PageRank ranking over the infrastructure-aware graph."""
import time
import networkx as nx
from .detect import series_score, alarm
from .topology import build_graph

ALL = ('metrics', 'traces', 'logs', 'events')
SRC_W = {'metrics': .9, 'traces': .9, 'logs': .7, 'events': 1.0}
SYMPTOM = {'latency_p95', 'error_rate'}   # inherited by callers: seed the walk, but are not own-cause evidence
EVENT_W = {'OOMKilled': 1.0, 'Evicted': 1.0, 'NodeNotReady': 1.0, 'NodeHasDiskPressure': .8, 'Failed': .8,
           'FailedScheduling': .8, 'BackOff': .5, 'Killing': .6, 'ScalingReplicaSet': .5,
           'NodeNotSchedulable': .6, 'Unhealthy': .3}


def records(ep, use, w0, w1, method='zscore'):
    R = []
    for src in ('metrics', 'traces', 'logs'):
        if src in use:
            for ent, ser in ep[src].items():
                for name, x in ser.items():
                    sc, on = series_score(x, name, w0, w1, method)
                    R.append(dict(entity=ent, source=src, name=name, score=sc, onset=on))
    if 'events' in use:
        for e in ep['events']:
            if w0 <= e['t'] <= w1:
                R.append(dict(entity=e['obj'], source='events', name=e['kind'],
                              score=EVENT_W.get(e['kind'], .2), onset=e['t']))
    return R


def entity_evidence(R):
    per = {}
    for r in R:
        per.setdefault(r['entity'], {}).setdefault(r['source'], []).append(r['score'])
    a = {}
    for ent, d in per.items():
        p = 1.0
        for src, v in d.items():
            m = min(1.0, sum(v)) if src == 'events' else max(v)
            p *= 1 - SRC_W[src] * m          # noisy-OR across signal types
        a[ent] = 1 - p
    return a


def fold_to_candidates(score):
    """Deployments and pods are folded into their service; nodes stay separate candidates."""
    cand = {}
    for n, v in score.items():
        kind, name = n.split(':', 1)
        if kind in ('svc', 'dep', 'pod'):
            key = 'svc:' + (name.rsplit('-', 1)[0] if kind == 'pod' else name)
            cand[key] = max(cand.get(key, 0.0), v)
        else:
            cand[n] = v
    return sorted(cand.items(), key=lambda kv: -kv[1])


def rank(ep, use=ALL, graph='full', method='zscore', alpha=.85, cause_split=True):
    t_start = time.perf_counter()
    ta, det = alarm(ep)
    w0, w1 = max(0, ta - 25), min(ep['T'], ta + 10)
    R = records(ep, use, w0, w1, method)
    a_all = entity_evidence(R)                       # symptoms + causes -> where the walk starts
    a_own = entity_evidence([r for r in R if not (cause_split and r['source'] == 'metrics' and r['name'] in SYMPTOM)])
    G = build_graph(ep, graph)
    H = nx.DiGraph()
    for u, v in G.edges:                             # forward = toward dependencies; weak back-edges let mass bounce
        H.add_edge(u, v, weight=1.0)
        if not H.has_edge(v, u):
            H.add_edge(v, u, weight=.2)
    pers = {n: a_all.get(n, 0.0) + 1e-3 for n in H}
    ppr = nx.pagerank(H, alpha=alpha, personalization=pers, weight='weight')
    score = {n: ppr[n] * (a_own.get(n, 0.0) + .05) for n in H}
    if cause_split:                                  # a node is blamed only if failures are spread over the pods it hosts
        for nd in ep['nodes']:
            pods = [p for p, n in ep['pod_node'].items() if n == nd]
            cover = sum(1 for p in pods if a_own.get('pod:' + p, 0) > .3 or a_own.get('svc:' + p.rsplit('-', 1)[0], 0) > .3)
            score['node:' + nd] *= cover / max(1, len(pods))
    return dict(ranked=fold_to_candidates(score), alarm=ta, detected=det, records=R, a=a_all, score=score,
                window=(w0, w1), ms=(time.perf_counter() - t_start) * 1000)
