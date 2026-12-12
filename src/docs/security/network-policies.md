---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Network policies
description: Turn on the chart's NetworkPolicies for the manager and provider pods, tune them for your cluster, or write an equivalent set by hand.
---

# Network policies

The chart can render one NetworkPolicy for the manager and one for the provider pods. They limit what a compromised pod can reach. You need them for any Provider that runs with `tls.enabled: false`.

!!! warning "NetworkPolicy does nothing without an enforcing CNI"
    Calico, Cilium, Antrea and Kube-router enforce it. Flannel does not by default.

## What talks to what

| From | To | Port |
|---|---|---|
| Manager | Provider pods, gRPC | 9443 (`spec.runtime.service.port`). Chart-templated providers use 9090. |
| Manager | API server | 443 or 6443 |
| API server | Manager, admission webhooks | 9443, only with `webhooks.enabled` |
| Prometheus | Manager and provider pods, `/metrics` | 8080 |
| Kubelet | Health probes | 8081 on the manager, 8080 on a provider |
| Every pod | DNS | 53 UDP and TCP |
| vSphere provider | vCenter | 443 |
| libvirt provider | Every libvirt host, SSH | 22 |
| Proxmox VE provider | PVE API, and the node over SSH | 8006, 22 |
| Any provider, during a migration | S3 store, NFS server | The store's port, 2049 |

Provider pods need no access to the API server.

## Turn on the chart's policies

```yaml title="values.yaml"
networkPolicy:
  enabled: true
```

This creates `<release>-manager` and `<release>-provider` in the release namespace. Look at them first:

```bash title="Terminal"
helm template virtrigaud virtrigaud/virtrigaud --version {{ chart_version }} \
  --set networkPolicy.enabled=true | grep -B2 -A12 'kind: NetworkPolicy'
```

Everything that is not listed here is then denied:

| Pod | Ingress allowed | Egress allowed |
|---|---|---|
| Manager | Probes on 8081 from anywhere. Metrics on 8080 from `monitoringNamespaceSelector`. Webhook on 9443 from anywhere, when webhooks are on. | DNS, the API server on `apiServerPorts`, provider pods on `providerGRPCPort` |
| Provider | gRPC from the manager pod. Health and metrics on 8080 from anywhere. | DNS, and `hypervisorEgressPorts` |

Health, metrics and webhook ports are open to every source, because a selector cannot match the kubelet or the API server. A provider therefore serves its metrics to the whole cluster, without authentication. To close that, add a policy of your CNI that allows only the nodes and Prometheus.

## Tune them

```yaml title="values.yaml"
networkPolicy:
  enabled: true
  monitoringNamespaceSelector: {matchLabels: {metrics: enabled}}
  dnsNamespaceSelector: {matchLabels: {kubernetes.io/metadata.name: kube-system}}
  dnsPodSelector: {matchLabels: {k8s-app: kube-dns}}
  dnsEgressCIDRs: []
  providerGRPCPort: 9443
  providerNamespaceSelector: {}
  apiServerPorts: [443, 6443]
  apiServerCIDRs: []
  hypervisorEgressPorts: [22, 443, 2049, 8006, 5900, 5901]
  hypervisorEgressCIDRs: []
```

- **Migration storage.** Add the port of your S3 store to `hypervisorEgressPorts` if it is not 443, for example 9000 for MinIO.
- **Metrics.** Label the namespace Prometheus runs in to match `monitoringNamespaceSelector`, even if it is the manager's own namespace. Otherwise scrapes of the manager fail.
- **DNS.** With NodeLocal DNSCache, set `dnsEgressCIDRs`, or DNS fails.
- **Providers in another namespace.** By default the manager reaches providers in the release namespace only. Set `providerNamespaceSelector` to match every namespace with Providers, the release namespace included. The chart's provider policy covers only the release namespace: [write one](#write-the-policies-by-hand) for each of the others.
- **Chart-templated providers.** Override `providerPodSelector` and `providerGRPCPort` (9090), and allow the probe port.
- **Lock down egress.** Set `apiServerCIDRs` to the control plane, and `hypervisorEgressCIDRs` to your hypervisor and storage networks. Users choose the storage endpoint of a `VMMigration`, so this limits where a provider can send a disk. Include every host of a clustered libvirt Provider.
- **Toggles.** Keep `egress.dns` and `egress.kubernetesAPI` on, or the manager stops reconciling. Keep `ingress.webhookIngress` on while webhooks are enabled, or writes to `Provider` objects are refused.

??? note "The render fails and asks for `--reset-then-reuse-values`"
    This happens when you set `networkPolicy.enabled` on a release that was upgraded with `--reuse-values`. Use the flag it names. It needs Helm 3.14 or later.

## Write the policies by hand

In a namespace the chart's policies do not cover, allow what the first table lists. This policy is for a vSphere provider in the manager's namespace:

```yaml title="provider-networkpolicy.yaml"
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: virtrigaud-provider-vsphere
  namespace: virtrigaud-system
spec:
  podSelector:
    matchLabels:
      app.kubernetes.io/managed-by: virtrigaud
      app.kubernetes.io/component: provider
      virtrigaud.io/provider-type: vsphere
  policyTypes: [Ingress, Egress]
  ingress:
    - from:
        - podSelector:
            matchLabels:
              app.kubernetes.io/name: virtrigaud
              app.kubernetes.io/component: manager
      ports: [{protocol: TCP, port: 9443}]
    - ports: [{protocol: TCP, port: 8080}]
  egress:
    - to:
        - namespaceSelector:
            matchLabels: {kubernetes.io/metadata.name: kube-system}
          podSelector:
            matchLabels: {k8s-app: kube-dns}
      ports: [{protocol: UDP, port: 53}, {protocol: TCP, port: 53}]
    - to: [{ipBlock: {cidr: 192.0.2.5/32}}]      # vCenter
      ports: [{protocol: TCP, port: 443}]
```

For a Provider in another namespace, add a `namespaceSelector` for the manager's namespace next to the `podSelector` under `from`. Do not use L7 gRPC rules on Cilium: the traffic is encrypted.

## Verify

Dial a provider's gRPC port from a pod in another namespace. A timeout means that the policy drops the connection. If the port opens, no policy applies.

```bash title="Terminal"
kubectl run -it --rm netcheck --image=nicolaka/netshoot:v0.13 \
  --restart=Never --namespace=default -- \
  nc -zv -w 5 virtrigaud-provider-virtrigaud-system-vsphere-prod.virtrigaud-system.svc.cluster.local 9443
```

Then check that the manager still reaches the provider: `virtrigaud_provider_rpc_requests_total{code="OK"}` must keep rising. A policy that blocks the manager gives `DeadlineExceeded` and, after ten failures, an open [circuit breaker](../operate/resilience.md#circuit-breaker).

## Next

- [Transport security](tls.md): the primary control these policies back up.
- [Observability](../operate/observability.md): scrape the manager through the policy.
- [Resilience](../operate/resilience.md): what the manager does when a provider is unreachable.
