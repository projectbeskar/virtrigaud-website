---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Helm values
description: The Helm chart values an operator may need to set for VirtRigaud, grouped by what they control, with defaults.
---

# Helm values

The values of the `virtrigaud` chart that an operator may need. How to install is in [Install VirtRigaud](../start/install.md). To print them all:

```bash title="Terminal"
helm show values virtrigaud/virtrigaud --version {{ chart_version }}
```

## Images and registry

| Value | Default | Effect |
|---|---|---|
| `global.imageRegistry` | `ghcr.io` | Registry for the manager image and for the chart's optional provider Deployments. |
| `global.imagePullSecrets` | `[]` | Pull secrets of the manager pod. |
| `manager.image.repository`, `.tag` | `virtrigaud/virtrigaud/manager`, `{{ version }}` | Manager image, below the registry. |
| `manager.image.pullPolicy` | `IfNotPresent` | Pull policy of the manager. |
| `crdUpgrade.image.repository`, `.tag` | `ghcr.io/virtrigaud/virtrigaud/kubectl`, `{{ version }}` | Image of the CRD Job. It does not use `global.imageRegistry`, so a mirror must set it too. |

The image of a provider is not a chart value. It is `spec.runtime.image` on the Provider, and a chart upgrade does not change it.

## Manager

| Value | Default | Effect |
|---|---|---|
| `manager.replicaCount` | `1` | Manager replicas, with leader election. Use `2` with webhooks. |
| `manager.resources` | requests 100m, 128Mi; limits 500m, 512Mi | CPU and memory. |
| `manager.securityContext`, `manager.podSecurityContext` | non-root, UID 65532, read-only root file system, `RuntimeDefault` seccomp | Container and pod security context. |
| `manager.serviceAccount.create`, `.name`, `.annotations` | `true`, empty, `{}` | The manager's ServiceAccount. |
| `manager.nodeSelector`, `.tolerations`, `.affinity` | empty | Scheduling of the manager pod. |
| `manager.env` | three `VIRTRIGAUD_*` entries | Extra environment. The manager does not read the three default entries: set its log level with [flags](../operate/observability.md#logs). |
| `manager.volumes`, `.volumeMounts`, `.tmpSizeLimit` | empty, empty, `128Mi` | Extra volumes, and the size limit of `/tmp`. |
| `manager.clientQPS`, `manager.clientBurst` | `20`, `40` | Rate limit of the manager's own Kubernetes API requests, for each client it builds. |

Raise `manager.clientQPS` only when bursts of new VMs wait on the manager, and raise its CPU limit with it. A higher rate also loads the API server and etcd.

## Limits for providers and disks

| Value | Default | Effect |
|---|---|---|
| `manager.providerTmpSizeLimit` | empty | Size limit of `/tmp` in every provider pod: a quantity, or `none`. Empty means `512Gi` for vSphere and `1Gi` for the others. A pod that writes past it is evicted. |
| `manager.providerTmpSizeLimitMax` | empty | Ceiling on what one Provider may ask for with the annotation `infra.virtrigaud.io/tmp-size-limit`. A larger value is cut, with a `TmpSizeLimitClamped` event. |
| `manager.maxDiskSize` | empty | Ceiling on the size of every disk VirtRigaud creates or grows, from `1Gi` to `64Pi`. Use binary units: `500G` is about 465.7Gi. |

The limit does not reserve storage on the node. A vSphere provider stages whole disks and images in `/tmp`: migrating a disk larger than about 256 GiB needs a larger limit, and that much free ephemeral storage on the node.

With `manager.maxDiskSize` set:

- A VM with a larger disk is not created. It waits with `Ready=False`, reason `DiskSizeExceedsLimit`.
- A disk is not grown past the limit (`DiskSizeWithinLimit=False`). Other changes are applied.
- A VMClone or VMMigration with a larger source disk does not proceed, nor does one whose size cannot be read (`DiskSizeLimitUnverifiable`).
- VMs that already have larger disks keep running.

A Provider's owner can lower the limit for that Provider with the annotation `infra.virtrigaud.io/max-disk-size`, never raise it.

!!! warning "An image can still be larger than the limit"
    The limit checks the size the VMClass and the VM ask for. A template or image whose own disk is larger gives a larger primary disk.

## RBAC and admission

| Value | Default | Effect |
|---|---|---|
| `rbac.create`, `rbac.additionalRules` | `true`, `[]` | Create the manager's role and binding, with extra rules if you need them. |
| `rbac.scope` | `cluster` | Keep `cluster`: the manager watches every namespace. |
| `admissionPolicy.reservedKeys.enabled` | `true` | Reserve the `virtrigaud.io` keys that only the manager may write. Keep it on: it is [a security control](../security/index.md#reserved-keys-and-the-admission-policy). Rendered only on Kubernetes 1.30 or later. |
| `admissionPolicy.reservedKeys.exemptUsernames`, `.exemptGroups` | `[]` | Who else may write them, such as a restore tool. |

## Webhooks

| Value | Default | Effect |
|---|---|---|
| `webhooks.enabled` | `false` | Validate Providers, VMClones and, with `manager.maxDiskSize`, VMs and VMClasses when they are written. |
| `webhooks.validating.failurePolicy` | `Fail` | With `Fail`, no Provider can be written while the manager is down, nor, with `manager.maxDiskSize`, a VM or VMClass. The VMClone check always uses `Ignore`. |
| `webhooks.certificates.source` | `self-signed` | `self-signed`, `cert-manager` or `manual`. Use `cert-manager` for production and for tools that render with `helm template`. |
| `webhooks.certificates.secretName`, `.caBundle` | `virtrigaud-webhook-certs`, empty | The serving certificate, and its CA in base64 for `manual`. |
| `webhooks.certificates.certManager.issuer`, `.issuerKind` | `virtrigaud-ca-issuer`, `ClusterIssuer` | The issuer for `cert-manager`. The chart does not create it. |

With `self-signed`, delete the serving Secret before you change `nameOverride` or `fullnameOverride`, or the certificate keeps the old names.

## Network policy

Off by default. Read [Network policies](../security/network-policies.md) before you turn it on: it needs a CNI that enforces them.

| Value | Default | Effect |
|---|---|---|
| `networkPolicy.enabled` | `false` | Render the policies. |
| `networkPolicy.monitoringNamespaceSelector` | `metrics: enabled` | Labels of the namespaces that may scrape the manager. |
| `networkPolicy.dnsNamespaceSelector`, `.dnsPodSelector` | `kube-system`, `k8s-app: kube-dns` | Where DNS runs. |
| `networkPolicy.dnsEgressCIDRs` | `[]` | Extra DNS destinations. Required with NodeLocal DNSCache, or all DNS stops. |
| `networkPolicy.providerGRPCPort` | `9443` | The port the manager dials. Match `spec.runtime.service.port`. |
| `networkPolicy.providerNamespaceSelector` | `{}` | Empty: the manager reaches provider pods in the release namespace only. |
| `networkPolicy.apiServerPorts`, `.apiServerCIDRs` | `[443, 6443]`, `[]` | Egress of the manager to the API server. Empty CIDRs allow any destination. |
| `networkPolicy.hypervisorEgressPorts`, `.hypervisorEgressCIDRs` | `[22, 443, 2049, 8006, 5900, 5901]`, `[]` | Egress of provider pods to hypervisors and migration storage. Pin the CIDRs in regulated environments. |
| `networkPolicy.ingress.*`, `networkPolicy.egress.*` | `true` | One switch per flow. Without `egress.dns` or `egress.kubernetesAPI` the manager stops, unless another policy allows them. |

## Observability and scaling

| Value | Default | Effect |
|---|---|---|
| `observability.prometheus.enabled` | `false` | Scrape annotations on the manager Service. Needed for the next two. |
| `observability.prometheus.serviceMonitor.enabled` | `false` | A ServiceMonitor, with `interval` (`30s`), `scrapeTimeout` (`10s`) and `labels`. |
| `observability.prometheus.prometheusRule.enabled` | `false` | Four starter alerts, with `labels`. |
| `observability.grafana.enabled`, `.dashboards.enabled` | `false` | A dashboard as a ConfigMap. |
| `autoscaling.manager.enabled` | `false` | A HorizontalPodAutoscaler for the manager. Only one replica reconciles, so this adds no throughput. |

How to use them: [Metrics, alerts and logs](../operate/observability.md).

## CRD hook

| Value | Default | Effect |
|---|---|---|
| `crdUpgrade.enabled` | `true` | Apply the CRDs in a pre-install and pre-upgrade Job. |
| `crdUpgrade.backoffLimit`, `.waitSeconds`, `.ttlSecondsAfterFinished` | `3`, `5`, `300` | Retries, wait after the apply, and cleanup of the finished Job. |
| `crdUpgrade.resources` | limits 100m, 128Mi | CPU and memory of the Job. |

## Optional provider Deployments

??? note "Run a provider pod without a Provider resource"
    The chart can render provider Deployments of its own. They are off, and the manager does not use them: it runs its own pod for each Provider resource. They listen on port 9090 and refuse to start without a TLS decision.

    | Value | Default | Effect |
    |---|---|---|
    | `providers.<type>.enabled` | `false` | Render the Deployment for `libvirt`, `vsphere` or `proxmox`. |
    | `providers.<type>.image.repository`, `.tag` | `virtrigaud/virtrigaud/provider-<type>`, `{{ version }}` | Image. |
    | `providers.<type>.replicaCount`, `.resources`, `.tmpSizeLimit` | `1`, up to 1 CPU and 1Gi, `1Gi` (`512Gi` for vSphere) | Size of the pod. |
    | `providerTLS.secretName`, `.allowedSANs` | empty, `[]` | Secret with `tls.crt`, `tls.key` and `ca.crt`, and the client names to accept. Empty accepts any certificate from the CA. |
    | `providerTLS.insecure` | `false` | Plaintext, for labs. |

## Values with no effect

`values.yaml` has these keys, and nothing reads them: `security.podSecurityProfile`, `security.tls.*`, `config.*`, `crds.install`, `crds.keep`, `testing.*`, `observability.tracing.*` and `autoscaling.providers.*`. To install without the CRDs, use `--skip-crds` and `crdUpgrade.enabled=false`.

## Next

- [Install VirtRigaud](../start/install.md): the values to set first, GitOps and uninstalling.
- [Upgrade VirtRigaud](../operate/upgrade.md): carry your values across versions.
- [Network policies](../security/network-policies.md): enable and tune the policies.
