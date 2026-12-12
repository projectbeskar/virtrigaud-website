---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Install VirtRigaud
description: Install the VirtRigaud manager and custom resources with Helm, set the first values, manage CRDs under GitOps and uninstall without losing VMs.
---

# Install VirtRigaud

One Helm chart installs the 12 custom resource definitions (CRDs), the manager and its RBAC. Provider pods start later, one for each Provider you create. To upgrade an existing installation, see [Upgrade VirtRigaud](../operate/upgrade.md).

## Prerequisites

| Need | Detail |
|---|---|
| Kubernetes | 1.25 or later. The [admission policy](#admission-policy) needs 1.30 or later. |
| Helm | 3.8 or later. |
| Rights to install | Cluster-scoped objects: CRDs, ClusterRole, and on 1.30 or later a `ValidatingAdmissionPolicy` and its binding. |
| Registry access | The cluster pulls `ghcr.io/virtrigaud/virtrigaud/*`. Images are built for `linux/amd64` and `linux/arm64`. |
| Network | Provider pods must reach the hypervisors, and the manager must reach the provider pods. |

## Install

```bash title="Terminal"
helm repo add virtrigaud https://virtrigaud.github.io/virtrigaud
helm repo update virtrigaud
helm install virtrigaud virtrigaud/virtrigaud \
  --version {{ chart_version }} \
  --namespace virtrigaud-system --create-namespace \
  --wait --timeout 10m
```

To keep values in a file, pass `-f values.yaml`. [Helm values](../reference/helm-values.md) lists them.

??? note "Install from a source checkout"
    Run `make gen-helm-crds` first. `charts/virtrigaud/crds/` is empty in git, and a chart without it installs no CRDs.

## Values to set first

| Value | Default | Why you change it |
|---|---|---|
| `manager.replicaCount` | `1` | Set `2` if you enable webhooks. The manager uses leader election. |
| `manager.maxDiskSize` | empty | The largest disk VirtRigaud creates or grows, for example `500Gi`. Empty means 64 TiB. |
| `manager.providerTmpSizeLimit` | per type | Size of each provider pod's `/tmp`. vSphere providers stage whole disks there (`512Gi`). The others use `1Gi`. A pod that writes more is evicted. |
| `manager.resources` | requests 100m, 128Mi; limits 500m, 512Mi | Raise the CPU limit with `manager.clientQPS` and `manager.clientBurst` if you create many VMs at once. |
| `networkPolicy.enabled` | `false` | See [Network policies](../security/network-policies.md). |
| `observability.prometheus.enabled` | `false` | See [Observability](../operate/observability.md). |
| `admissionPolicy.reservedKeys.exemptUsernames` | empty | See [Admission policy](#admission-policy). |
| `global.imageRegistry` | `ghcr.io` | Point at a mirror. It covers the manager only. Also set `crdUpgrade.image.repository`, and `spec.runtime.image` on each Provider. |

Leave `rbac.scope` at `cluster`.

`spec.runtime.imagePullSecrets` on a Provider has no effect. If your mirror needs credentials, configure them on the node or on the provider's service account.

### Admission policy

On Kubernetes 1.30 or later, only the manager can write the `virtrigaud.io/*` annotations and labels that record where a VM came from. Annotations you set yourself, such as `virtrigaud.io/orphan-on-delete`, are not affected.

Backup and restore tools such as Velero, and a second VirtRigaud installation in the same cluster, are rejected unless you list them:

```yaml title="values.yaml"
admissionPolicy:
  reservedKeys:
    exemptUsernames:
      - system:serviceaccount:velero:velero
```

On an older cluster there is no policy. Limit `create` and `update` on `virtualmachines` to trusted users, or reserve the keys with Kyverno or Gatekeeper.

### Admission webhooks

Webhooks are off by default. With `webhooks.enabled=true` the manager checks Provider writes, and it enforces `manager.maxDiskSize` on VirtualMachine and VMClass writes.

- Run two replicas. With the default `failurePolicy: Fail`, Provider writes fail while no manager is up.
- Set `webhooks.certificates.source: cert-manager` for production and GitOps. Tools that render with `helm template` regenerate the self-signed default on every sync.

## CRDs and upgrades

A hook Job applies the CRDs before each install and upgrade, because Helm itself never updates CRDs. If the Job fails, the install fails and the manager is untouched. Read its log:

```bash title="Terminal"
kubectl logs -n virtrigaud-system -l app.kubernetes.io/component=crd-upgrade
```

Never upgrade with an older chart: an older schema can remove fields from your live resources. A rollback does not run the Job, so a newer CRD stays installed.

To manage CRDs yourself, apply them before every install and upgrade, and disable the Job:

```bash title="Terminal"
helm show crds virtrigaud/virtrigaud --version {{ chart_version }} \
  | kubectl apply --server-side --force-conflicts -f -
helm upgrade --install virtrigaud virtrigaud/virtrigaud --version {{ chart_version }} \
  --namespace virtrigaud-system --skip-crds --set crdUpgrade.enabled=false
```

## GitOps

Argo CD and Flux both run the chart's hooks, so the CRD Job works unchanged.

```yaml title="argocd-application.yaml"
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: virtrigaud
  namespace: argocd
spec:
  project: default
  source:
    chart: virtrigaud
    repoURL: https://virtrigaud.github.io/virtrigaud
    targetRevision: "{{ chart_version }}"
    helm:
      values: |
        webhooks:
          certificates:
            source: cert-manager
  destination:
    server: https://kubernetes.default.svc
    namespace: virtrigaud-system
  syncPolicy:
    syncOptions:
      - CreateNamespace=true
```

```yaml title="flux-helmrelease.yaml"
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: virtrigaud
  namespace: virtrigaud-system
spec:
  interval: 10m
  chart:
    spec:
      chart: virtrigaud
      version: "{{ chart_version }}"
      sourceRef:
        kind: HelmRepository
        name: virtrigaud
  install:
    crds: CreateReplace
  upgrade:
    crds: CreateReplace
```

Sync the chart before the Providers, VirtualMachines and other resources in the same repository.

## Check the installation

```bash title="Terminal"
kubectl get pods -n virtrigaud-system
helm list -n virtrigaud-system
kubectl get crd | grep infra.virtrigaud.io
kubectl get validatingadmissionpolicy,validatingadmissionpolicybinding | grep reserved-keys
```

The CRD `grep` prints 12 lines. The last command prints nothing on Kubernetes older than 1.30.

Confirm the running version through the metrics port:

```bash title="Terminal"
kubectl port-forward -n virtrigaud-system svc/virtrigaud-manager 8080:8080 &
curl -s http://localhost:8080/metrics | grep '^virtrigaud_build_info'
```

```text title="Output"
virtrigaud_build_info{component="manager",git_sha="<sha>",go_version="go1.26.x",version="{{ version }}"} 1
```

If the manager pod runs but stays unready, an installed CRD is missing a field. Check that the CRD Job succeeded.

## Uninstall

`helm uninstall` removes the manager, its RBAC and the admission policy. It does not remove the CRDs, your resources, the provider pods or any VM.

!!! danger "Deleting a VirtualMachine deletes the VM on the hypervisor"
    Never run `kubectl delete crd` or `kubectl delete virtualmachines --all` while the manager runs unless you mean to destroy every VM.

**Remove VirtRigaud and keep the VMs running.** Release each VM first, then delete the resources and the chart:

```bash title="Terminal"
kubectl annotate virtualmachines --all --all-namespaces virtrigaud.io/orphan-on-delete=true
kubectl delete virtualmachines --all --all-namespaces
kubectl delete providers --all --all-namespaces
helm uninstall virtrigaud --namespace virtrigaud-system
```

A later installation can adopt the VMs again: see [Adopt VMs that already exist](../vms/lifecycle.md#adopt-vms-that-already-exist). Delete the Providers before the chart, or they stay `Terminating` until you remove their finalizer by hand.

**Pause VirtRigaud and keep everything else.** Run only `helm uninstall`. The resources and the VMs stay. Install the same chart again to resume.

**Remove everything, VMs included.** Delete the VirtualMachines and wait for them to go, delete the Providers, run `helm uninstall`, then `kubectl get crd -o name | grep '\.infra\.virtrigaud\.io$' | xargs kubectl delete`. Deleting the CRDs deletes every VirtRigaud resource.

## Next

- [Create your first VM](quickstart.md): connect a hypervisor and boot a VM.
- [Helm values](../reference/helm-values.md): the values an operator may need.
- [Upgrade VirtRigaud](../operate/upgrade.md): upgrade order and rollback.
