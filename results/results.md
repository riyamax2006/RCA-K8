Episodes: n=24 (traced=16, untraced=8) — REAL DATA (kind-rca cluster)

| Method | Top-1 % | Top-3 % | Detect Rate % | Detect (s) | Diagnose (ms) |
|---|---|---|---|---|---|
| Ours (all signals) | 95.8 | 100.0 | 62.5 | 25.2 | 11.7 |
| Ours, no metrics | 91.7 | 95.8 | 62.5 | 25.2 | 2.7 |
| Ours, no traces | 95.8 | 100.0 | 62.5 | 25.2 | 5.3 |
| Ours, no logs | 95.8 | 100.0 | 62.5 | 25.2 | 5.3 |
| Ours, no events | 91.7 | 91.7 | 62.5 | 25.2 | 6.5 |
| Ours (CUSUM detector) | 87.5 | 100.0 | 62.5 | 25.2 | 9.6 |
| Baseline: latency-only | 8.3 | 25.0 | 62.5 | 25.2 | 0.4 |
| Baseline: trace-only | 8.3 | 20.8 | 62.5 | 25.2 | 0.7 |
| Baseline: MicroRCA-style | 33.3 | 87.5 | 62.5 | 25.2 | 4.3 |

### Top-1 % / Top-3 % per fault type

| Fault | Ours (all signals) | Baseline: latency-only | Baseline: trace-only | Baseline: MicroRCA-style |
|---|---|---|---|---|
| cpu_starvation | 83.3 / 100.0 | 16.7 / 16.7 | 16.7 / 16.7 | 16.7 / 83.3 |
| dependency_scaled_zero | 100.0 / 100.0 | 0.0 / 0.0 | 0.0 / 0.0 | 16.7 / 83.3 |
| oom_kill | 100.0 / 100.0 | 0.0 / 33.3 | 0.0 / 16.7 | 50.0 / 100.0 |
| pod_kill | 100.0 / 100.0 | 16.7 / 50.0 | 16.7 / 50.0 | 50.0 / 83.3 |

### Traced vs Untraced targets (Top-1 % / Top-3 %)

| Method | Traced (n=16) | Untraced (n=8) |
|---|---|---|
| Ours (all signals) | 100.0 / 100.0 | 87.5 / 100.0 |
| Baseline: latency-only | 12.5 / 37.5 | 0.0 / 0.0 |
| Baseline: trace-only | 12.5 / 31.2 | 0.0 / 0.0 |
| Baseline: MicroRCA-style | 43.8 / 100.0 | 12.5 / 62.5 |
