"""Baselines: latency-only, trace-only, MicroRCA-style (metrics-only graph over services + hosts)."""
import time
from .detect import series_score, alarm
from .graphrank import rank


def _services(ep, fn):
    t = time.perf_counter()
    ta, det = alarm(ep)
    w0, w1 = max(0, ta - 25), min(ep['T'], ta + 10)
    sc = {'svc:' + s: fn(ep, s, w0, w1) for s in ep['services']}
    return dict(ranked=sorted(sc.items(), key=lambda kv: -kv[1]), alarm=ta, detected=det,
                ms=(time.perf_counter() - t) * 1000)


def latency_only(ep):          # rank services by how much their latency rose
    return _services(ep, lambda e, s, a, b: series_score(e['metrics']['svc:' + s]['latency_p95'], 'latency_p95', a, b, signed='pos')[0])


def trace_only(ep):            # rank services by exclusive span time increase / error spans originating there
    def f(e, s, a, b):
        t = e['traces']['svc:' + s]
        return max(series_score(t['self_ms'], 'self_ms', a, b, signed='pos')[0],
                   series_score(t['err_origin'], 'err_origin', a, b)[0])
    return _services(ep, f)


def microrca_style(ep):        # metrics only, graph of services + hosts, PageRank (no pods/deployments/events)
    return rank(ep, use=('metrics',), graph='svc_node', cause_split=False)
