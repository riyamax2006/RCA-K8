#!/usr/bin/env bash
# UNTESTED here (no Docker in the build sandbox). Run on your machine; fix versions as needed.
# Needs: docker, kind, kubectl, helm. Give Docker Desktop ~12-16 GB RAM (Week-1 risk check).
set -euo pipefail
kind create cluster --name rca --config infra/kind-config.yaml
kubectl apply -f https://raw.githubusercontent.com/GoogleCloudPlatform/microservices-demo/main/release/kubernetes-manifests.yaml

helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo add grafana https://grafana.github.io/helm-charts
helm repo add jaegertracing https://jaegertracing.github.io/helm-charts
helm repo update

kubectl create ns monitoring --dry-run=client -o yaml | kubectl apply -f -
helm install kps prometheus-community/kube-prometheus-stack -n monitoring \
  --set alertmanager.enabled=false --set grafana.enabled=false                # Prometheus + kube-state-metrics + cAdvisor (slim)
helm install loki grafana/loki-stack -n monitoring --set promtail.enabled=true # Loki + Promtail
helm install jaeger jaegertracing/jaeger -n monitoring \
  --set jaeger.enabled=true --set jaeger.replicas=1                            # Single-pod Jaeger v2 all-in-one (in-memory)

# TODO (Week 1): enable tracing in Online Boutique. The services read ENABLE_TRACING / COLLECTOR_SERVICE_ADDR
# style env vars -- confirm the exact variables and the OTel-collector component in the microservices-demo repo docs,
# then point the collector at Jaeger. Verify: Jaeger UI shows frontend -> checkout -> payment traces.
echo "Port-forwards: kubectl -n monitoring port-forward svc/kps-kube-prometheus-stack-prometheus 9090  |  svc/loki 3100  |  svc/jaeger 16686"
