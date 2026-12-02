# Baseline Changes from Stock Setup

This document records every deviation from the stock Online Boutique (`GoogleCloudPlatform/microservices-demo` `v0.10.7`) and initial `infra/setup.sh` configuration on the local `kind-rca` cluster (10 GiB Docker Desktop VM).

## 1. Cluster & Monitoring Infrastructure (`infra/kind-config.yaml`, `infra/setup.sh`)

- **Cluster size reduced (3 nodes -> 2 workers + 1 control-plane):**
  - Edited `infra/kind-config.yaml` to use `1` `control-plane` and `2` `worker` nodes (`rca-worker`, `rca-worker2`) instead of `3` workers.
  - Updated `NODES = ['rca-worker', 'rca-worker2']` in `infra/faults.py` and `rca/collect.py` (`rca/topology.py` left unchanged for the simulator).
  - Cluster created with:
    ```bash
    kind create cluster --name rca --config infra/kind-config.yaml
    ```
- **Slimmed `kube-prometheus-stack` (Alertmanager and Grafana disabled):**
  ```bash
  helm install kps prometheus-community/kube-prometheus-stack -n monitoring \
    --set alertmanager.enabled=false --set grafana.enabled=false
  ```
- **Loki + Promtail:**
  ```bash
  helm install loki grafana/loki-stack -n monitoring --set promtail.enabled=true
  ```
- **Jaeger v2 (`v2.23.0`, chart `v4.20.1`) single-pod all-in-one (in-memory, `max_traces: 100000`):**
  ```bash
  helm install jaeger jaegertracing/jaeger -n monitoring \
    --set jaeger.enabled=true --set jaeger.replicas=1
  ```
  - Note: Jaeger v2 exposes OTLP gRPC on `jaeger.monitoring.svc.cluster.local:4317`, UI/API on `svc/jaeger` port `16686`, and uses `/api/v3/services` and `/api/v3/traces` (OTLP JSON) instead of the v1 `/api/traces` API.
- **Chaos Mesh deferred:**
  - Removed Chaos Mesh from `infra/setup.sh` for now; will be installed separately when testing `network_delay`.

## 2. Online Boutique (`default` namespace) Changes

Base manifest applied:
```bash
kubectl apply -f https://raw.githubusercontent.com/GoogleCloudPlatform/microservices-demo/main/release/kubernetes-manifests.yaml
```

### A. `cartservice` Memory Limit Increased (`128Mi` -> `256Mi`)
- **Reason:** Stock `128Mi` limit caused an `OOMKilled` (`Exit Code 137`) restart during baseline startup.
- **Command:**
  ```bash
  kubectl set resources deploy/cartservice -n default --limits=memory=256Mi
  ```

### B. OpenTelemetry Tracing Enabled on 6 Services (`currencyservice` disabled under Option B)
- **Reason:** Stock manifests have tracing disabled; initially enabled `ENABLE_TRACING=1` / `COLLECTOR_SERVICE_ADDR=jaeger.monitoring.svc.cluster.local:4317` on 7 services per `kustomize/components/google-cloud-operations/kustomization.yaml`. However, `currencyservice` repeatedly froze and failed liveness probes even with `OTEL_TRACES_SAMPLER_ARG=0.2` and `500m`/`384Mi` limits, so tracing was disabled on `currencyservice` (`ENABLE_TRACING=0`). Active traced services: `frontend`, `checkoutservice`, `emailservice`, `paymentservice` (20% sampled), `productcatalogservice`, `recommendationservice`. (`currencyservice`, `cartservice`, `shippingservice`, `adservice`, and `redis-cart` emit no traces.)
- **Commands:**
  ```bash
  for svc in frontend checkoutservice emailservice paymentservice productcatalogservice recommendationservice; do
    kubectl set env deploy/$svc -n default \
      ENABLE_TRACING=1 \
      COLLECTOR_SERVICE_ADDR=jaeger.monitoring.svc.cluster.local:4317 \
      OTEL_SERVICE_NAME=$svc
  done
  ```

### C. `currencyservice` & `paymentservice` Custom `node:22-alpine` Images, Probes, Sampling, and CPU Limits Removed (Manual Fix)
- **Reason:** Stock `v0.10.7` images (Node `v24.18.1` + `@grpc/grpc-js` `1.14.4` on `linux/arm64`) suffered severe CFS CPU throttling and prolonged event-loop freezes/gRPC liveness probe timeouts (`Exit Code 137`), even with `ENABLE_TRACING=0` on `currencyservice` (`RESTARTS: 8`) and `0.2` sampling on `paymentservice` (`RESTARTS: 1`).
- **Manual changes applied & verified:**
  - Rebuilt `currencyservice:node22` and `paymentservice:node22` locally from `microservices-demo` `v0.10.7` with a modified `Dockerfile` on `node:22-alpine`, loaded via `kind load docker-image --name rca`, and updated deployment images.
  - Removed `resources.limits.cpu` on both deployments (`currencyservice` retains `requests: cpu=100m, memory=64Mi` and `limits: memory=384Mi`; `paymentservice` retains `requests: cpu=100m, memory=64Mi` and `limits: memory=128Mi`).
  - Retained relaxed `grpc` liveness and readiness probes on both `currencyservice` (port `7000`) and `paymentservice` (port `50051`): `initialDelaySeconds: 20, timeoutSeconds: 5, periodSeconds: 15, failureThreshold: 5`.
  - Retained `20%` trace sampling on `paymentservice` (`ENABLE_TRACING=1`, `OTEL_TRACES_SAMPLER=traceidratio`, `OTEL_TRACES_SAMPLER_ARG=0.2`) and `ENABLE_TRACING=0` on `currencyservice`.
  - `loadgenerator` kept at stock defaults: `USERS=10`, `RATE=1` (original default in `v0.10.7` manifest).
- **Commands:**
  ```bash
  # Images loaded into kind and deployed:
  kind load docker-image currencyservice:node22 paymentservice:node22 --name rca
  kubectl set image deploy/currencyservice -n default server=currencyservice:node22
  kubectl set image deploy/paymentservice -n default server=paymentservice:node22

  # Remove CPU limits (keeping CPU requests and memory limits):
  kubectl patch deploy/currencyservice -n default --type=json -p='[{"op":"remove","path":"/spec/template/spec/containers/0/resources/limits/cpu"}]'
  kubectl patch deploy/paymentservice -n default --type=json -p='[{"op":"remove","path":"/spec/template/spec/containers/0/resources/limits/cpu"}]'

  # Relaxed gRPC probes (both currencyservice:7000 and paymentservice:50051):
  for svc in currencyservice paymentservice; do
    kubectl patch deploy/$svc -n default --type=strategic -p '{"spec":{"template":{"spec":{"containers":[{"name":"server","livenessProbe":{"initialDelaySeconds":20,"timeoutSeconds":5,"periodSeconds":15,"failureThreshold":5},"readinessProbe":{"initialDelaySeconds":20,"timeoutSeconds":5,"periodSeconds":15,"failureThreshold":5}}]}}}}'
  done

  # Tracing & sampling:
  kubectl set env deploy/paymentservice -n default \
    OTEL_TRACES_SAMPLER=traceidratio OTEL_TRACES_SAMPLER_ARG=0.2
  kubectl set env deploy/currencyservice -n default \
    ENABLE_TRACING=0 OTEL_TRACES_SAMPLER- OTEL_TRACES_SAMPLER_ARG-
  ```

### D. Normal Baseline Telemetry Notes
- `paymentservice` spans reach Jaeger with an empty `parentSpanId` (though sharing the trace's `traceId`).
- `paymentservice` logs an `UnacceptedCreditCard [Error]: Sorry, we cannot process visa_electron credit cards. Only VISA or MasterCard is accepted.` stack trace during normal `loadgenerator` traffic as expected baseline behavior.

## 3. FINAL BASELINE Verification (`2026-12-01 16:12 UTC`)
- **Result: PASS (Stable)**
- **`default` (12 pods) & `monitoring` (11 pods):** All `Running` and `Ready`, **`0` restarts** across all 23 pods (`currencyservice` and `paymentservice` up `30m` with `0` restarts).
- **`frontend` Jaeger 10-minute check (`jaeger_series` + `/api/v3/traces`):** `total_spans=14539`, **`err_spans=0`**, `max_bucket_err_frac=0.0000`, `buckets_ge_1pct=0/121`.
- **Jaeger `/api/v3/services`:** `paymentservice` active (`31` own spans in last 10m); `currencyservice` still listed from historical ring-buffer traces (`0` own spans in last 10m because `ENABLE_TRACING=0`).

### E. Deployment Strategy Patched to `Recreate` on 6 Target Deployments
- **Reason:** Prevent old healthy replicas from staying alive and masking `oom_kill`, `cpu_starvation`, or `bad_rollout` fault injections. (`currencyservice`, `paymentservice`, and `frontend` were NOT modified.)
- **Command:**
  ```bash
  for s in cartservice productcatalogservice recommendationservice checkoutservice emailservice adservice; do
    kubectl patch deploy/$s -n default -p '{"spec":{"strategy":{"type":"Recreate","rollingUpdate":null}}}'
  done
  ```

### F. Collector Metric Adjustments (`rca/collect.py`)
- Added `oom_killed` (`kube_pod_container_status_last_terminated_reason{reason="OOMKilled"}`) next to `restarts` under `pod:<pod>`.
- Changed `rate(...[30s])` to `[2m]` for `container_cpu_usage_seconds_total` and `node_cpu_seconds_total` (matching Prometheus's 30s scrape interval).
- Changed `node` disk `mountpoint="/"` to `mountpoint="/var"` (the exposed `ext4` mount on `kind` nodes).
- Dropped `pod` `disk` (`container_fs_usage_bytes`), as that metric does not exist in cAdvisor on this `kind`/`containerd` cluster.
