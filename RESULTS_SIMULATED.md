Episodes: 40 (SIMULATED (validates code, not for the report))

| Method | Top-1 % | Top-3 % | Detect (s) | Diagnose (ms) |
|---|---|---|---|---|
| Ours (all signals) | 95.0 | 100.0 | 24.9 | 8.8 |
| Ours, no metrics | 90.0 | 100.0 | 24.9 | 2.6 |
| Ours, no traces | 87.5 | 97.5 | 24.9 | 5.0 |
| Ours, no logs | 95.0 | 100.0 | 24.9 | 4.9 |
| Ours, no events | 87.5 | 100.0 | 24.9 | 5.6 |
| Ours (CUSUM detector) | 87.5 | 100.0 | 24.9 | 9.3 |
| Baseline: latency-only | 22.5 | 52.5 | 24.9 | 0.4 |
| Baseline: trace-only | 70.0 | 87.5 | 24.9 | 0.6 |
| Baseline: MicroRCA-style | 40.0 | 97.5 | 24.9 | 3.9 |

Top-1 % per fault type

| Fault | Ours (all signals) | Baseline: latency-only | Baseline: trace-only | Baseline: MicroRCA-style |
|---|---|---|---|---|
| pod_kill | 100.0 | 0.0 | 100.0 | 20.0 |
| oom_kill | 100.0 | 80.0 | 100.0 | 40.0 |
| cpu_starvation | 100.0 | 60.0 | 80.0 | 100.0 |
| bad_rollout | 100.0 | 0.0 | 80.0 | 0.0 |
| dependency_scaled_zero | 100.0 | 0.0 | 80.0 | 20.0 |
| node_drain | 100.0 | 0.0 | 0.0 | 100.0 |
| disk_fill | 100.0 | 40.0 | 60.0 | 20.0 |
| network_delay | 60.0 | 0.0 | 60.0 | 20.0 |