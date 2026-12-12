---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Metrics, alerts and logs
description: Scrape the manager and provider metrics, turn on the chart's starter alerts and dashboard, and find the signals that are conditions rather than metrics.
---

# Metrics, alerts and logs

The manager and each provider pod serve Prometheus metrics. The chart can render a `ServiceMonitor`, four starter alerts and a Grafana dashboard for the manager. Some signals that matter, such as a held call, are conditions on objects and have no metric: they are [listed below](#signals-that-are-not-metrics).

## Turn on scraping, alerts and the dashboard

```yaml title="values.yaml"
observability:
  prometheus:
    enabled: true
    serviceMonitor:
      enabled: true
      labels: {}           # for example release: kube-prometheus-stack
    prometheusRule:
      enabled: true
      labels: {}
  grafana:
    enabled: true
    dashboards:
      enabled: true
```

All of these are off by default. The `ServiceMonitor` and the `PrometheusRule` render only if the cluster has the `monitoring.coreos.com/v1` API. With `helm template`, pass `--api-versions monitoring.coreos.com/v1`. The dashboard, "VirtRigaud: Operator Overview", is a plain ConfigMap labelled `grafana_dashboard: "1"`.

| Alert | Fires when |
|---|---|
| `VirtRigaudManagerDown` (critical) | No `virtrigaud_build_info` for 5 minutes |
| `VirtRigaudProviderCircuitBreakerOpen` | A breaker is open for 5 minutes |
| `VirtRigaudHighReconcileErrorRate` | More than 20% of the reconciles of a `kind` fail, for 15 minutes |
| `VirtRigaudProviderRPCErrors` | More than 10% of the calls of a method are not `OK`, for 10 minutes |

Check the endpoint by hand. The Service is `<release>-manager`:

```bash title="Terminal"
kubectl port-forward -n virtrigaud-system svc/virtrigaud-manager 8080:8080 &
curl -s http://localhost:8080/metrics | grep '^virtrigaud_build_info'
```

If you use the chart's [network policies](../security/network-policies.md), label the monitoring namespace to match `networkPolicy.monitoringNamespaceSelector`, or the scrape is blocked.

### Scrape the providers

The chart's objects cover the manager only. The libvirt, vSphere and Proxmox VE provider pods serve `/metrics` on port 8080, over plain HTTP and without authentication. Add a `ServiceMonitor` that selects the `metrics` port of the Services labelled `app.kubernetes.io/component: provider` and `app.kubernetes.io/managed-by: virtrigaud`.

## Secure the metrics endpoint

The manager serves `/metrics` over HTTP, unauthenticated, by default. Restrict who can reach port 8080 with a network policy.

With the flag `--metrics-secure=true` the manager serves HTTPS and asks for a Kubernetes bearer token whose holder may `get` the `/metrics` non-resource URL. The chart has no value for the flag, and its `ServiceMonitor` scrapes plain HTTP. So:

1. Add the flag to the manager Deployment's `args`.
2. Replace the `ServiceMonitor` with your own, with `bearerTokenFile` and `tlsConfig`.
3. Grant Prometheus's ServiceAccount a `ClusterRole` with `nonResourceURLs: ["/metrics"]` and verb `get`.

## Signals worth an alert

Add these to the starter alerts when you run a regulated or multi-tenant installation. The last one needs the providers scraped.

```yaml title="rules.yaml"
- alert: VMOperationErrorRateHigh
  expr: |
    sum by (provider) (rate(virtrigaud_vm_operations_total{outcome="error"}[5m]))
      / sum by (provider) (rate(virtrigaud_vm_operations_total[5m])) > 0.1
  for: 10m
- alert: CRDsOlderThanManager
  expr: virtrigaud_manager_vm_crd_security_features{state="missing"} == 1
- alert: ImageArtifactConflict
  expr: increase(virtrigaud_image_prepare_artifact_total{outcome="conflict"}[1h]) > 0
- alert: LibvirtHostGuardRefusal
  expr: increase(virtrigaud_provider_host_guard_refusals_total[1h]) > 0
```

How to read the rest:

- `virtrigaud_circuit_breaker_failures_total` rises while the breaker is closed: the provider fails now and then. Ten failures in a row [open the breaker](resilience.md#circuit-breaker).
- `virtrigaud_errors_total{reason="provider-resolve"}` rises: VMs cannot reach their Provider. It is missing, its pod is not running, or its TLS Secret lacks a key.
- `virtrigaud_provider_rpc_requests_total{code="Unavailable"}` rises while the breaker is `2`: the breaker is refusing calls, and they count here. A clustered libvirt provider also answers `Unavailable` for one unreachable host, which does not open the breaker.

```promql title="PromQL"
# p95 Create latency per provider type (calls over ~16 s fall in the +Inf bucket)
histogram_quantile(0.95,
  sum by (le, provider_type) (rate(virtrigaud_provider_rpc_latency_seconds_bucket{method="Create"}[5m])))

# Top error reasons in the last 10 minutes
topk(5, sum by (reason) (rate(virtrigaud_errors_total[10m])))
```

Every family and label is in the [metrics reference](../reference/metrics.md).

## Signals that are not metrics

To alert on these, use the custom-resource state of `kube-state-metrics`. What each VM reason means and how to fix it is in [Troubleshooting](troubleshooting.md).

| Object | Watch for |
|---|---|
| `VirtualMachine` | `Ready=False` with `ProviderConflict`, `ConsumerNotAllowed`, `CreateOutcomeUnknown`, `CreateBackoff`, `ValidationError`, `DiskSizeExceedsLimit` or `HostUnavailable` |
| `VirtualMachine` | `DeleteBlocked=True`: a delete is held with its finalizer |
| `VMSnapshot`, `VMMigration` | `Ready=False` with a reason that ends in `OutcomeUnknown` |
| `Provider` | `ProviderAvailable=False`, `DeploymentNotReady`: no pod is ready. Normal for a moment during a rollout. |
| `Provider` | `TLSConfigured=False`: plaintext, or no TLS decision |
| `Provider` | `DeleteBlocked=True`, `ProviderInUse`: objects still need it |
| `Host` | An old `status.lastHeartbeatTime`: the inventory sync is not running |

`ProviderAvailable=True` says that the provider pod is ready. It does not say that the hypervisor answers: use the breaker gauge and the VMs' `Ready` conditions for that.

A VM that is `Ready=False` while no error metric moves is usually held on purpose.

## Logs

- **Manager.** Console format, development mode. Change it with the flags `--zap-log-level`, `--zap-encoder` and `--zap-devel=false` in the Deployment's `args`. The manager does not read the `VIRTRIGAUD_LOG_*` and `VIRTRIGAUD_TRACING_*` entries of `manager.env`, nor the chart's `observability.tracing` values.
- **Providers.** Set `spec.runtime.logLevel` (`debug`, `info`, `warn`, `error`) and `spec.runtime.logFormat` (`text`, `json`) on the Provider. The provider's log holds the details that conditions leave out, such as which tenant owns a conflicting VM.
- **Never logged.** Credentials, TLS keys and cloud-init payloads do not reach logs, events or status. Image URLs and the staging location of a migration are replaced by placeholders.
- **Warnings to search for.** `insecureSkipVerify` set on a Provider, TLS explicitly disabled, and a CRD security feature that is missing or not verified.

## Next

- [Metrics reference](../reference/metrics.md): every family, label and bucket.
- [Resilience](resilience.md): the circuit breaker and held calls.
- [Troubleshooting](troubleshooting.md): from a symptom to a fix.
