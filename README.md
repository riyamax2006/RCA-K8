# Cross-Signal Root Cause Analyzer for Kubernetes Microservices

RVCE Experiential Learning project (Phase-II).
Team: Riya K Sujay (1RV24CD042), Ananth Karanth (1RV24CD006), Yadhu Vamshi (1RV24CS323)

When a microservice app on Kubernetes degrades, engineers manually correlate metrics, traces, logs and
Kubernetes events. This project fuses all four signals into one infrastructure-aware graph
(services, deployments, pods, nodes), ranks root-cause candidates with personalized PageRank, and
explains the top cause as a causal timeline.

## Results (real data: 24 injections on a local kind cluster)

| Method | Top-1 % | Top-3 % |
|---|---|---|
| Ours (all signals) | 95.8 | 100.0 |
| Baseline: MicroRCA-style | 33.3 | 87.5 |
| Baseline: latency-only | 8.3 | 25.0 |
| Baseline: trace-only | 8.3 | 20.8 |

- 4 fault types (pod kill, OOMKill, CPU starvation, dependency scaled to zero) x 6 target services.
- The full tables (per fault, traced vs untraced targets, ablation) are in `results/results.md`.
- Figures are in `results/figures/`.
- The sample is small (n = 24), so confidence intervals are wide. Report n with every number.
- Removing traces or logs did not change Top-1; removing metrics or events cost about 4 points.
  The signals are partly redundant on these faults.

Any older numbers from simulated data are NOT results and must not be quoted.

## Folder layout

| Path | What it is |
|---|---|
| `rca/` | detectors (robust z-score, CUSUM), graph, ranking, explanation, collector (`collect.py`), evaluation (`evaluate_real.py`), demo (`demo.py`) |
| `infra/` | fault injector (`faults.py`), campaign runner (`campaign.py`), modified Dockerfiles (`images/`) |
| `campaign/` | ground truth (`ground_truth.jsonl`) and one collected episode per injection (`ep_XXX.json`) |
| `results/` | `results.md`, `results.json`, `figures/` |
| `demo/` | `last_episode.json`, a saved real episode used for replay |
| `dashboard/` | web dashboard |
| `BASELINE_CHANGES.md` | every change made to the stock Online Boutique setup |

## Testbed

- kind cluster (1 control plane + 2 workers) on Docker Desktop, about 9.7 GiB, arm64
- Online Boutique v0.10.7 with a load generator
- Prometheus (metrics), Loki (logs), Jaeger v2 in-memory (traces), Kubernetes events watcher
- `currencyservice` and `paymentservice` run on custom Node 22 images (the stock Node 24 images restarted
  repeatedly under tracing). The modified Dockerfiles are in `infra/images/`. `currencyservice` has tracing turned off.

## Run the demo (no cluster needed)

```
python3 rca/demo.py --replay demo/last_episode.json
python3 -m http.server 8000
```

Open http://localhost:8000/dashboard/ in a browser. Run the server from the project root folder.

## Re-run the campaign (needs the kind cluster running)

```
python3 infra/campaign.py          # resumable; writes campaign/ep_XXX.json
python3 rca/evaluate_real.py       # writes results/results.md and results/results.json
```

Do not run `kubectl apply` on the original Online Boutique manifests: it would overwrite the Node 22
images and probe changes listed in `BASELINE_CHANGES.md`.

## Limitations

- kind nodes share one VM, so node metrics look alike; only 2 workers.
- `currencyservice` is untraced; there are no traces for cartservice, shippingservice, adservice or redis-cart.
- No pod disk metric on kind, so disk-fill faults were dropped; node drain and network delay were not run.
- kubectl-injected faults emit Kubernetes events on the target, which favours event-based evidence.
- Episodes run back to back on one cluster, so one recovery can overlap the next baseline window.
- Pod names are collapsed (the killed and the replacement pod share one ID).
