"""Per-signal anomaly detectors: robust z-score (default) and CUSUM change-point."""
import numpy as np

BASE = 60       # first BASE samples are the fault-free reference period
FLOOR = {'error_rate': 0.02, 'ready': 0.2, 'restarts': 0.5, 'errors': 2.0, 'fatal': 1.0,
         'err_origin': 0.02, 'pods_running': 0.5}


def robust_z(x, name='', base=BASE, signed='abs'):
    x = np.asarray(x, float)
    b = x[:base]
    med = np.nanmedian(b)
    mad = 1.4826 * np.nanmedian(np.abs(b - med))
    scale = max(mad, 0.05 * abs(med), FLOOR.get(name, 1e-6))
    z = (x - med) / scale
    return np.maximum(z, 0) if signed == 'pos' else z


def smooth_abs(z):
    a = np.abs(z)
    return np.convolve(a, [0.5, 0.5], mode='full')[:len(a)]   # causal 2-step mean damps single spikes


def series_score(x, name, w0, w1, method='zscore', signed='abs', thr=4.0):
    """Return (score in [0,1], onset index or None) for one series inside the analysis window."""
    a = smooth_abs(robust_z(x, name, signed=signed))
    if method == 'cusum':
        s, c = 0.0, np.zeros(len(a))
        for t in range(len(a)):
            s = max(0.0, s + a[t] - 2.0)
            c[t] = s
        seg, h = c[w0:w1], 8.0
        score = float(np.clip((seg.max() - h) / 40.0, 0, 1))
        idx = np.where(seg > h)[0]
    else:
        seg = a[w0:w1]
        score = float(np.clip((seg.max() - thr) / 12.0, 0, 1))
        idx = np.where(seg > thr)[0]
    return score, (int(w0 + idx[0]) if len(idx) else None)


def alarm(ep):
    """Entry-point alarm: frontend latency or error rate deviates for 2 consecutive samples."""
    m = ep['metrics']['svc:frontend']
    a = np.maximum(smooth_abs(robust_z(m['latency_p95'], 'latency_p95')),
                   smooth_abs(robust_z(m['error_rate'], 'error_rate')))
    hot = a > 5.0
    for t in range(BASE, len(a) - 1):
        if hot[t] and hot[t + 1]:
            return t + 1, True
    return min(len(a) - 1, ep['t0'] + 12), False     # no alarm fired: analyse a default window
