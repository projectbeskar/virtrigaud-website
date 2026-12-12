---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Troubleshooting
description: Find the cause of a Provider that is not healthy, a VM that is stuck, a TLS error, an open breaker or a refused reference, starting from what you see.
---

# Troubleshooting

Start from what you see: a condition, a reason, a phase or a log line. Most holds are on purpose: VirtRigaud stops and says why, instead of acting on something it cannot prove.

Collect four things first:

```bash title="Terminal"
kubectl get providers.infra.virtrigaud.io -A
kubectl describe virtualmachines.infra.virtrigaud.io web-01 -n default
kubectl logs -n virtrigaud-system deploy/virtrigaud-manager --tail=200
kubectl logs -n virtrigaud-system deploy/virtrigaud-provider-virtrigaud-system-vsphere-prod --tail=200
```

A provider Deployment is named `virtrigaud-provider-<namespace>-<name>`. Its log holds details that conditions leave out, such as which tenant owns a conflicting VM.

## A Provider is not healthy

| You see | Why | What to do |
|---|---|---|
| `TLSConfigured=False`, `TLSBlockMissing`, no provider pod | `spec.runtime.service.tls` is missing | Set `tls.enabled: true` with a `secretRef`, or `enabled: false` for plaintext. See [TLS](../security/tls.md). |
| `TLSConfigured=False`, `SecretRefMissing`, no provider pod | `tls.enabled` is `true` and `secretRef` is empty | Name the Secret |
| `TLSConfigured=False`, `ExplicitlyDisabled` | Plaintext was chosen | For a lab only |
| `ProviderAvailable=False`, `DeploymentNotReady` | No provider pod is ready. Normal for a moment during a rollout. | `kubectl describe pod`: look for an image pull error, a missing Secret or a crash |
| Pod stays in `ContainerCreating` | The credentials Secret or the TLS Secret does not exist | Create it in the Provider's namespace |
| Pod in `CrashLoopBackOff`, log says `TLS material missing at /etc/virtrigaud/tls` | The TLS Secret lacks `tls.crt`, `tls.key` or `ca.crt` | Fix the Secret |
| `ProviderAvailable=True`, but the VMs show `Ready=False` with a provider error | The pod runs, but the hypervisor refuses it | Check the [credentials](../security/credentials.md), the endpoint and the network path |
| libvirt log: `host-key verification is on (default) but no known_hosts entry` | The credentials Secret has no host key for that host | Add it to the `known_hosts` key. See [Credentials](../security/credentials.md). |
| libvirt creates fail with `refusing to stage cloud-init data` | The seed directory on the host is missing, or not private | [Prepare the host](../providers/libvirt-host.md) |
| `CapabilitiesReported=False`, `CapabilitiesUnavailable` | The manager could not read the provider's capabilities | Wait. It tries again every minute. |
| A `Provider` cannot be created or changed: webhook error | `webhooks.enabled` is on with `failurePolicy: Fail`, and the manager is down or not reachable | Fix the manager, or let the API server reach port 9443 |

## Transport and TLS errors

| You see | Why | What to do |
|---|---|---|
| Manager log: `x509` error about a name | The certificate has no DNS SAN `virtrigaud-provider-<namespace>-<name>.<namespace>.svc.cluster.local` | Reissue it with that SAN |
| `bad certificate` or `unknown authority` | The certificate is not signed by the CA in `ca.crt`, or lacks the `client auth` or `server auth` usage | Reissue it from that CA with both usages. The manager uses it as its client certificate too. |
| `Unauthenticated` | The caller sent no verified client certificate | Check the Secret and the CA |
| `PermissionDenied` | The certificate's names are not in the provider's `VIRTRIGAUD_PROVIDER_ALLOWED_SANS`, or the provider asks for a bearer token, which the manager never sends | Add the name to the list, or turn the token off |
| Errors after you replaced `ca.crt` | A provider reads the CA only when it starts | Restart the provider pods |
| Errors when a certificate expires | It was not renewed in time | Renew it. The provider loads the new one without a restart. |

## The circuit breaker is open

You see `virtrigaud_circuit_breaker_state{provider="vsphere-prod"} 2`, errors that start `circuit breaker open`, and VMs that are `Ready=False` with "The manager cannot reach this VirtualMachine's Provider". The same message appears when the provider pod does not run.

Fix the cause: the provider pod, its network path, or the hypervisor. The breaker tries again after 60 seconds and closes by itself. What counts as a failure is in [Resilience](resilience.md#circuit-breaker).

## A VM is stuck

`status.phase` is a summary. The reason is in the conditions, and [VM status](../vms/status.md) lists them all.

| Phase | Look at |
|---|---|
| `Pending` | `Provisioning=False`. With `WaitingForDependencies`, the `Provider`, `VMClass` or `VMImage` is missing or not ready. With `Unschedulable` or `NoHostPool`, it is [placement](../clustered/placement.md). |
| `Provisioning` | The provider log. A create may take 5 minutes, and an image import longer. |
| `Running` or `Stopped`, but not what `spec.powerState` asks | `Ready=False`. With `PowerStateUnmanaged`, the VM is suspended or paused on the hypervisor. |
| `Reconfiguring` | The `Reconfiguring` reason. `ResizePendingPowerOff` and `ShrinkPendingPowerOff` wait for you to power the VM off. |
| `Deleting` | `DeleteBlocked` and its reason, below |
| `Failed` | The `Ready` reason, below |

### Reasons behind `Failed` or `Deleting`

| Reason | Why | What to do |
|---|---|---|
| `ProviderConflict` | A VM with that name exists on the hypervisor, and VirtRigaud cannot prove it made it. Deleting the `VirtualMachine` does not touch that VM. | Remove or rename the other VM, rename yours, or adopt it with `virtrigaud.io/adopt-vms` on the Provider |
| `ValidationError` | The provider refused the create as invalid. On vSphere, also a name like `vm-123`, or one with `/`, `\`, `%` or `:`. | Read the message and fix the spec. An edit sends it again at once. |
| `CreateBackoff`, `CreateRefused` | The provider could not complete the create | Read the `Warning` event: it ends with `Provider answer: ...` |
| `CreateOutcomeUnknown` | The create was sent and its answer was lost. A VM may exist. | [Check, then release it](resilience.md#calls-whose-outcome-is-unknown) |
| `ConsumerNotAllowed` | It uses an object in another namespace that is not shared with this one | See [Refused references](#refused-references) |
| `VMNotOwned` | The VM at this ID belongs to something else (Proxmox VE reuses VMIDs). It was not changed. | Look on the hypervisor. Deleting the `VirtualMachine` leaves that VM alone. |
| `OwnerStampUnreadable` | The owner mark on the VM is damaged, or names two owners | An administrator fixes the mark, or detach the VM |
| `VMIsImageArtifact` | The object at this ID is a template or a prepared image | Detach it |
| `ProviderRefMismatch` | `spec.providerRef` names another Provider than the one the VM is bound to | Restore the Provider, or detach the VM |
| `ProviderUnavailable` | The manager cannot reach the Provider | Fix the Provider |
| `VMMissingOnHost` (clustered) | The host reports the VM missing. It is not made again, to avoid two running copies of one disk. | Restore the VM, or delete and recreate the `VirtualMachine` |
| `HostUnavailable`, `HostUnreachable` (clustered) | The VM's host does not answer | Restore the host |
| `DiskCheckFailed`, `DiskInUse` (a delete) | The check that nothing else uses the disk could not run, or a linked clone uses it | Restore the host, or delete the clone first |
| `DiskSizeExceedsLimit`, `DiskSizeLimitUnverifiable` | A disk is above `manager.maxDiskSize`, or its size cannot be read | Lower the size, or ask the administrator |

??? note "Let go of a VM without the provider"
    Two annotations release a `VirtualMachine` that is being deleted. Read the condition's message first.

    - `virtrigaud.io/orphan-on-delete: "true"` detaches the VM. The provider is not called and the hypervisor VM keeps running.
    - `virtrigaud.io/force-delete: "true"` drops the finalizer. The hypervisor VM may be left behind, with no resource that manages it.

## Refused references

| You see | Why | What to do |
|---|---|---|
| `ConsumerNotAllowed`, "may not be used from this namespace" | The `Provider`, `VMClass` or `VMImage` does not select this namespace, or does not exist: the message is the same | Set `spec.consumerNamespaceSelector` on it, or label the namespace. See [Security model](../security/index.md#share-a-provider-vmclass-or-vmimage). |
| `TargetNamespaceNotAllowed` on a `VMClone` or `VMMigration` | The target namespace has not allowed the source namespace | Annotate it with `infra.virtrigaud.io/allowed-source-namespaces` |
| `OrphanOnDeleteNotAllowed`, or `ForceDeleteRefused` | The VM is in another namespace than its clustered Provider, which does not allow this | Ask the Provider's owner to set `infra.virtrigaud.io/allow-consumer-orphan-on-delete: "true"` |
| Provider `DeleteBlocked=True`, `ProviderInUse` | VMs, snapshots, clones or migrations still need it | Delete them first. `virtrigaud.io/force-delete: "true"` on the Provider releases it and leaves the hypervisor VMs running. |
| `Forbidden`, "reserved for the VirtRigaud manager" | You wrote a `virtrigaud.io` key that only the manager may set | Remove it. For a restore tool, see [Security model](../security/index.md#reserved-keys-and-the-admission-policy). |

A refused VM keeps its finalizer: the manager never deletes a hypervisor VM through a Provider the namespace may not use.

## The manager is not Ready

If `virtrigaud_manager_vm_crd_security_features{state="missing"}` is `1`, the CRDs are older than the manager. [Apply the CRDs of the release](upgrade.md#apply-the-crds).

## Images do not pull or prepare

A pod in `ImagePullBackOff`:

- Compare the image with what you meant. {{ version }} images exist only under `ghcr.io/virtrigaud/virtrigaud/`. A registry allow-list, a mirror or a [signature policy](../security/supply-chain.md) that only knows the previous namespace refuses them.
- `spec.runtime.imagePullSecrets` on a Provider is accepted but not applied to the provider pod. If your registry needs credentials, give them to the nodes or to the provider's ServiceAccount. The manager takes `global.imagePullSecrets` in the chart.

A `VMImage` that does not become ready holds the create of its VMs:

| Reason | Why | What to do |
|---|---|---|
| `ProviderLacksArtifactIdentity`, `ArtifactNotConfirmed` | The provider image is older than the manager | Roll the provider image |
| `ArtifactConflict` | Something else sits at the name of the prepared image. It is never overwritten. | Look at it and remove it by hand |
| `ArtifactPrepareStalled` | Another request has been importing the same image for too long | Check other Providers that share the image location |
| `InvalidSource` | A bad URL, a checksum mismatch, a refused OVF, or a URL import on Proxmox VE | Fix `spec.source`. Proxmox VE needs `source.proxmox.templateID`. |
| `ImportFailed` | The import failed. It is tried again after 1 minute, doubling to 30. | Fix the source or wait |
| `SourceDigestMissing`, `ProviderUIDMissing` | `onMissing` is `Fail` or `Wait`, and the recorded image does not match the source or the Provider | Set `onMissing: Import` |

## Migrations

Phases, conditions and recovery are in the [migration reference](../migration/reference.md). These are refusals:

| Reason | Why |
|---|---|
| `NFSRootIdentityNotAllowed` | `spec.storage.nfs.uid` or `gid` is `0`. Use the identity that owns the export. |
| `TargetVMNotOwned` | A `VirtualMachine` with the target name exists, and this migration did not make it. Choose another name. |
| `ProxmoxCrossNamespaceTarget` | With a Proxmox VE target, the new VM must be in the migration's own namespace. |
| `ClusteredTargetUnsupported` | The clustered target's provider image does not report that it can take an import. Roll it to the manager's version. |
| Validation fails on an existing PVC | It is not `Bound`, belongs to another migration, or lacks the label `virtrigaud.io/component=migration-storage` |

With `pvc` storage, the provider pods roll when a PVC is added or dropped. That interrupts other exports and imports.

## Next

- [Metrics, alerts and logs](observability.md): alert on these conditions before someone reports them.
- [Resilience](resilience.md): retries, the circuit breaker and held calls.
- [VM status](../vms/status.md): every phase, condition and reason.
