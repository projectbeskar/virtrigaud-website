---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Upgrade VirtRigaud
description: The order in which to upgrade the CRDs, the manager and the providers, how to check and roll back, and what changes when you move from v0.4.2.
---

# Upgrade VirtRigaud

An upgrade rolls three things in a fixed order: the CRDs, the manager, then the providers. If you run v0.4.2, read [From v0.4.2](#from-v042) first: this release moves the Helm repository and the images.

## The order that always applies

<div class="steps" markdown>

### Read the release notes and back up

The [releases page](https://github.com/VirtRigaud/virtrigaud/releases) lists breaking changes and new privileges. Then export your resources. This saves their specs, not the state of any hypervisor.

```bash title="Terminal"
for kind in providers vmclasses vmimages vmnetworkattachments virtualmachines \
  vmsnapshots vmclones vmmigrations vmplacementpolicies hosts hostpools; do
  kubectl get "$kind.infra.virtrigaud.io" -A -o yaml
  echo '---'
done > virtrigaud-backup.yaml
helm get values virtrigaud -n virtrigaud-system > values-before.yaml
```

### Apply the CRDs

The chart does this for you, in a Job that runs before the manager rolls. If you manage CRDs yourself, set `crdUpgrade.enabled=false` and apply them first:

```bash title="Terminal"
helm show crds virtrigaud/virtrigaud --version {{ chart_version }} \
  | kubectl apply --server-side --force-conflicts -f -
```

A manager that finds older CRDs does not become Ready, so `helm upgrade --wait` times out and the old pod keeps running.

### Upgrade the chart

```bash title="Terminal"
helm repo update
helm upgrade virtrigaud virtrigaud/virtrigaud --version {{ chart_version }} \
  -n virtrigaud-system --reset-then-reuse-values
```

`--reset-then-reuse-values` (Helm 3.14 or later) takes the new chart's defaults and keeps your own values. Do not use `--reuse-values`: it keeps the old chart's defaults too, image tags included. An image tag or repository that you set yourself is kept either way, so check `values-before.yaml` for old ones.

### Roll the providers

Helm does not change the image of a Provider. Set it on each one, right after the manager: on different releases, some operations are held.

```bash title="Terminal"
kubectl patch provider vsphere-prod -n virtrigaud-system --type merge \
  -p '{"spec":{"runtime":{"image":"ghcr.io/virtrigaud/virtrigaud/provider-vsphere:{{ version }}"}}}'
```

Use `provider-libvirt` or `provider-proxmox` for those types. A vSphere or a clustered Provider has one replica and is unavailable for a moment. Wait until no migration is exporting or importing: the rollout interrupts it.

</div>

## Check the result

Every image should have the version you moved to, and every Provider should be healthy:

```bash title="Terminal"
kubectl -n virtrigaud-system get deploy \
  -o custom-columns=NAME:.metadata.name,IMAGE:.spec.template.spec.containers[*].image
kubectl get providers.infra.virtrigaud.io -A
kubectl get virtualmachines.infra.virtrigaud.io -A
```

If the manager is not Ready, its log names the CRD field it misses. Apply the CRDs as above:

```bash title="Terminal"
kubectl logs -n virtrigaud-system deploy/virtrigaud-manager | grep -i crd
```

To confirm that you run the published images, [verify their signatures](../security/supply-chain.md).

## Roll back

```bash title="Terminal"
helm history virtrigaud -n virtrigaud-system
helm rollback virtrigaud <revision> -n virtrigaud-system
```

This restores the manager. It changes neither the CRDs nor the provider images, so set `spec.runtime.image` back on each Provider as well.

!!! warning "Do not apply an older CRD"
    It removes admission rules, and it drops fields that are already recorded on your resources. Leave the newer CRDs in place.

## Upgrade with Argo CD or Flux

Set the chart version, and let the tool apply CRDs on the server side:

```yaml title="argocd-application.yaml"
spec:
  source:
    chart: virtrigaud
    repoURL: https://virtrigaud.github.io/virtrigaud
    targetRevision: "{{ chart_version }}"
  syncPolicy:
    syncOptions:
      - ServerSideApply=true
```

```yaml title="helmrelease.yaml"
spec:
  chart:
    spec:
      chart: virtrigaud
      version: "{{ chart_version }}"
  upgrade:
    crds: CreateReplace
```

Install from the published chart. The chart in a source checkout has no CRDs until you [generate them](../develop/index.md), and a chart packaged with old CRDs overwrites the live ones.

## From v0.4.2

{{ version }} is a maintenance release. It changes no CRD, no gRPC message, no manager flag and no RBAC rule. It carries security updates, two fixes, and the move to the VirtRigaud GitHub organisation.

!!! warning "Update four things before you upgrade"
    - **The Helm repository.** The old one, `https://projectbeskar.github.io/virtrigaud`, stops at 0.4.2.
    - **Registry allow-lists and mirrors.** {{ version }} images exist only under `ghcr.io/virtrigaud/virtrigaud/`.
    - **Image signature policies.** They must accept [the new signer](../security/supply-chain.md), or the cluster refuses the images.
    - **Image repositories you set yourself.** If `manager.image.repository`, `providers.*.image.repository` or `crdUpgrade.image.repository` names `projectbeskar`, change it. The upgrade keeps your value, and that image does not exist.

<div class="steps" markdown>

### Replace the Helm repository

```bash title="Terminal"
helm repo remove virtrigaud
helm repo add virtrigaud https://virtrigaud.github.io/virtrigaud
helm repo update
```

Change the Argo CD `repoURL`, the Flux `HelmRepository` and any mirror too.

### Check the values you carry over

```bash title="Terminal"
helm get values virtrigaud -n virtrigaud-system | grep -E 'projectbeskar|v0\.4\.2'
```

### Upgrade the chart, then every Provider

Follow [the usual order](#the-order-that-always-applies). On each Provider, change both the namespace and the tag: `ghcr.io/virtrigaud/virtrigaud/provider-<type>:{{ version }}`.

</div>

What behaves differently:

- **A delete that the provider runs as a task keeps the finalizer until the task is done.** This matters only for a provider of your own: the vSphere, libvirt and Proxmox VE providers delete within the call.
- **`TaskStatus` without a task reference is refused** with `InvalidArgument`. The manager never sends one.

A clustered Provider checks its pending placements again when the manager is replaced. A VM that no longer fits waits with `InheritedAdmissionOverCapacity` until its host has room. Make sure that the old manager pod is gone before you act on it: see [Operate a clustered Provider](../clustered/operate.md).

**To roll back to v0.4.2**, use `helm rollback`, then set each Provider's image back to its v0.4.2 image under `ghcr.io/projectbeskar/virtrigaud/`. This also undoes the security updates.

## Older releases

!!! danger "Do not skip the intermediate steps"
    A release can add a required step: a CRD or a grant to apply before the manager rolls, a new privilege, or a Secret key. Upgrade one release at a time, and read the section of each release you pass.

- From v0.3.11 or later: the repository's [upgrade guide](https://github.com/VirtRigaud/virtrigaud/blob/{{ version }}/docs/upgrading.md).
- From anything older: the [former upgrade page](https://github.com/projectbeskar/virtrigaud-website/blob/2cc0502929f0b834597053d74103516301381ca4/src/operations/upgrade.md#older-versions), which is no longer updated.

## Next

- [Verify signatures](../security/supply-chain.md): check the images you roll out.
- [Troubleshooting](troubleshooting.md): a manager, provider or VM that does not recover.
- [Helm values](../reference/helm-values.md): the chart's values.
