---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: VM status reference
description: Every VirtualMachine phase, condition and reason, what each means and what to do, and how status.ips is filled on each provider.
---

# VM status reference

Use this page when a VM is not `Running` and you want to know why.

```bash title="Terminal"
kubectl get vm
kubectl describe vm web-01
kubectl get vm web-01 -o jsonpath='{range .status.conditions[*]}{.type}={.status} {.reason}: {.message}{"\n"}{end}'
```

The phase is a summary. The reason for anything unusual is in the conditions. If a condition's `observedGeneration` is lower than `metadata.generation`, it does not yet reflect your last edit.

## Phases

| Phase | Meaning | What to do |
|---|---|---|
| `Pending` | Not created yet. It waits for its Provider, class, image or placement | Read `Ready` |
| `Provisioning` | A create is requested or running, or its outcome is not known yet | Wait. If it stays with no `status.id`, see `CreateOutcomeUnknown` |
| `Running` | The provider reports the VM `On`. A `Suspended` VM also shows `Running` | If `Ready=False/PowerStateUnmanaged`, resume it or set `"Off"` |
| `Stopped` | The provider reports the VM `Off` | Set `spec.powerState: "On"` if unintended |
| `Reconfiguring` | A resize is in flight, or an asynchronous power task is running | Wait |
| `Deleting` | The VM has a deletion timestamp, including while the delete is held | Read `Ready` and `DeleteBlocked` |
| `Failed` | A hold that needs an operator, a create the provider refused, or a power state the provider cannot classify | Read the `Ready` reason below |

A `ProviderError` on an existing VM does not change its phase.

## Conditions

| Condition | Present | What it reports |
|---|---|---|
| `Ready` | Always | `True` (`ReconcileSuccess`) when the VM exists and nothing is pending. `False` with a reason below |
| `Provisioning` | During create | Its progress |
| `Reconfiguring` | After a resize | Its progress and outcome |
| `Deleting` | During delete | Its progress |
| `SnapshotReverted` | While `spec.snapshot.revertToRef` is set | A revert's progress. While it is `False`, `Ready` is `False` with the same reason |
| `DisksApplied` | If `spec.disks` is set on libvirt or Proxmox VE | Always `False`, reason `NotSupportedByProvider`: those providers attach no extra disks |
| `DiskSizeWithinLimit` | If `manager.maxDiskSize` is set | `False`: the last resize left a disk as it was rather than grow it past the limit |
| `Placed`, `DeleteBlocked` | Clustered Providers only | Host placement, and a held delete |
| `LinkedClonesDependOnDisk` | libvirt | Other VMs use this VM's disk as a backing file. Powering it on while they are off corrupts them |
| `ForceDeleteRefused` | Clustered consumers | `force-delete` was ignored: the Provider does not allow it |

### Ready=False reasons

| Reason | Meaning | What to do |
|---|---|---|
| `WaitingForDependencies` | The Provider, VMClass or VMImage is missing or not ready, or an image is still being prepared | `kubectl get provider,vmclass,vmimage`; fix the object |
| `ConsumerNotAllowed` | A Provider, VMClass or VMImage in another namespace does not select this namespace | Set `spec.consumerNamespaceSelector` on that object |
| `ProviderConflict` | A hypervisor VM of that name exists and VirtRigaud cannot prove it created it. Re-checked every 2 minutes | [Adopt it](lifecycle.md), remove or rename the other VM, or rename this one |
| `ValidationError` | The provider rejected the spec: a bad name, an XML or firmware error on libvirt, a network setting Proxmox VE cannot apply, or user-data without the Proxmox VE SSH prerequisites | Read the message and fix the cause. Re-checked after 30 seconds, then up to every 10 minutes, and at once when the VM, class, image or Provider changes |
| `CreateBackoff` | A create failed and made no VM. Retried after 15 seconds, doubling to 5 minutes | Usually nothing. If it persists, read the provider log |
| `CreateRefused` | The provider refused the create, for example for a missing permission or imported disk | Fix the cause. Same backoff |
| `CreateOutcomeUnknown` | A create was sent and its result was lost. No second create is sent. Re-checked every minute | See [Release a held create](#release-a-held-create) |
| `ProviderError` | A call to the provider failed. Retried every 5 seconds or longer. The phase keeps the last power state | `kubectl describe provider`, then the provider pod's log |
| `ProviderUnavailable` | The manager cannot connect to the provider pod. A delete waits too | Wait for the rollout or fix the Provider |
| `ProviderDeleting` | The Provider is being deleted | Recreate it, or delete the VM |
| `ProviderRefMismatch` | `spec.providerRef` no longer names the Provider the VM was created through | Restore the reference, or detach with `orphan-on-delete` |
| `VMNotOwned` | Proxmox VE. The VM at this VMID has another owner's stamp, or is unstamped with a different name | Usually another VM: delete this `VirtualMachine` (the other VM is left alone) and create it again |
| `OwnerStampUnreadable` | The ownership stamp cannot be read or names several owners. Nothing is changed | An administrator fixes the stamp, or removes the VM |
| `VMIsImageArtifact` | The hypervisor object is a template or a prepared image, not a VM | Detach with `orphan-on-delete` |
| `PowerStateUnmanaged` | The VM is `Suspended` or `Unknown` | Resume it, or set `"Off"` |
| `DiskSizeExceedsLimit`, `DiskSizeLimitUnverifiable` | A disk is above the administrator's limit, or the limit cannot be checked | Lower the size, or ask for a higher `manager.maxDiskSize` |
| `OrphanOnDeleteNotAllowed` | The VM uses a clustered Provider in another namespace, which does not allow `orphan-on-delete` | Ask the Provider's administrator, or delete normally |
| `DeleteBlocked` | A delete is held. See below | See below |
| `HostUnavailable`, `VMMissingOnHost`, `RestorePending` | Clustered Providers only | See [Clustered operations](../clustered/operate.md) |

??? note "Which reasons set the phase Failed"
    Always: `VMNotOwned`, `OwnerStampUnreadable`, `ProviderUnavailable`, `VMIsImageArtifact`, `CreateOutcomeUnknown`, `DeleteBlocked`, `ProviderRefMismatch`, `ConsumerNotAllowed`, `VMMissingOnHost` and `PlacementTopologyMismatch`.

    Only while the VM has no `status.id`: `CreateBackoff`, `CreateRefused`, `ProviderConflict` and `ValidationError`.

### Provisioning

| Status and reason | Meaning |
|---|---|
| `True` / `CreateRequested` | A create is about to be sent, or was sent |
| `True` / `Creating`, `TaskInProgress` | An asynchronous create task is running. Wait |
| `True` / `WaitingForDependencies` | Another controller (adoption or a [`VMClone`](clones.md)) is setting `status.id`. Wait |
| `False` / `ReconcileSuccess` | Provisioned |
| `False` / `WaitingForImport`, `MigrationNotFound` | The target of a migration waits for its disk import, or the migration it names does not exist. See [Migration reference](../migration/reference.md) |

On `False`, the `Ready` reasons above also appear here.

### Reconfiguring

| Status and reason | Meaning | What to do |
|---|---|---|
| `False` / `ReconcileSuccess` | The last change is applied. `status.currentResources` is the current size | |
| `True` / `Updating`, `TaskInProgress` | A reconfigure, or an asynchronous power task (message `Adjusting power state`), is in flight. Phase is `Reconfiguring` | Wait |
| `True` / `RestartRequired` | The change is saved and takes effect at the next power cycle. Re-checked every 2 minutes | Set `"Off"`, wait for `Stopped`, set `"On"`. A guest reboot is not enough |
| `False` / `ResizePendingPowerOff` | vSphere. The running VM cannot take the change, and nothing was changed. The VM stays `Ready` | Set `"Off"`, let it apply, set `"On"` |
| `False` / `ProviderError` | The resize failed. Part of it may be applied. Retried after 5 seconds, doubling to 5 minutes | Read the message and the provider log |
| `False` / `PowerTaskFailed` | A power task failed | Read the `Ready` message |
| `False` / `ValidationError` | The requested size is invalid, in `spec.resources` or the class | Fix the spec or the class |

Clustered Providers add `ResizeReserved`, `ShrinkPendingPowerOff`, `InsufficientHostCapacity`, `InheritedAdmissionOverCapacity` and `ProviderLacksHonestReconfigure`. See [Clustered placement](../clustered/placement.md).

### DeleteBlocked

A delete is held when the provider cannot delete safely yet. `Ready` is `False/DeleteBlocked` on a single-host Provider. A clustered VM also has a `DeleteBlocked` condition with one of the reasons below. A disk in use is checked again every minute. Other holds are retried after 15 seconds, doubling to 5 minutes.

| Reason | Meaning | What to do |
|---|---|---|
| `DiskInUse` | Another VM uses this VM's disk as a backing file. Nothing was deleted | Delete the dependents first, or detach with `orphan-on-delete` |
| `HostUnreachable` | A host the delete needs could not be reached | It completes when the host answers |
| `DiskCheckFailed` | The provider could not verify that no VM on another host uses the disk | Wait for the hosts |
| `OwnDomainOnAnotherHost` | The VM's domain was found on a host other than the recorded one | See [Clustered operations](../clustered/operate.md) |
| `ProviderUnavailable`, `VMIsImageArtifact`, `OwnerStampUnreadable` | As under `Ready` | As above |

To release a held delete on purpose, use `virtrigaud.io/orphan-on-delete: "true"` (no provider call, the VM keeps running) or `virtrigaud.io/force-delete: "true"` (gives up on a delete that keeps failing, and records a `VMLeftOnHypervisor` event). Both leave a VM unmanaged. See [Delete a VM](lifecycle.md#delete-a-vm).

### SnapshotReverted

Progress is also in `status.snapshotRevert`. The workflow is in [Snapshots](snapshots.md).

| Reason | Meaning | What to do |
|---|---|---|
| `WaitingForPowerOff` | The VM is not `Off`, or `spec.powerState` is `"On"` | Set `spec.powerState: "Off"` |
| `SnapshotNotFound` | No `VMSnapshot` of that name in the namespace | Fix the name |
| `SnapshotNotReady` | The `VMSnapshot` is not `Ready`, has no snapshot id, or is being deleted | Wait, or use another |
| `SnapshotForAnotherVM` | The snapshot was not taken of this VM, or that cannot be proven | Use a snapshot of this VM |
| `Unsupported` | The Provider reports no snapshot support, or no revert | Use a provider that supports it |
| `Reverting` | Sent, outcome not known yet | Wait |
| `Reverted` (`True`) | The provider confirmed the revert | Remove `revertToRef` |
| `RevertNotPerformed` | The provider did not run the revert. Resent after 1 minute, doubling to 10 minutes | Wait, or remove `revertToRef` to give up |
| `RevertFailed` | The provider refused or failed it, or its outcome stayed unknown | Read the message, then remove `revertToRef` and set it again |

## Addresses in status.ips

Loopback, link-local and multicast addresses are dropped. Private, IPv6 unique-local and global addresses are kept. The list is empty while the provider sees no address.

| Provider | Source |
|---|---|
| vSphere | VMware Tools in the guest |
| Proxmox VE | The QEMU guest agent |
| libvirt/KVM | The QEMU guest agent, then libvirt's DHCP lease, then the host's ARP table |

On libvirt without the guest agent, a VM on a libvirt network such as `default` shows its DHCP lease. A VM on a host bridge usually shows nothing, and one with no attachment never does. The default libvirt seed installs `qemu-guest-agent`. If you set your own `spec.userData`, install it there.

## Release a held create

`CreateOutcomeUnknown` means a create was sent and the manager cannot tell whether the provider made a VM. It sends no second create, which could duplicate the VM. Check the hypervisor first.

If a VM with this `VirtualMachine`'s name exists, bind it by recording its id (a vSphere managed object id such as `vm-1234`, a Proxmox VMID, or a libvirt domain name):

```bash title="Terminal"
kubectl patch virtualmachine web-01 -n default --subresource=status --type=merge \
  -p '{"status":{"id":"<provider-id>"}}'
```

If no VM exists, confirm that for this attempt. The attempt is the `lastTransitionTime` of the `Provisioning` condition:

```bash title="Terminal"
ATTEMPT=$(kubectl get virtualmachine web-01 -n default \
  -o jsonpath='{.status.conditions[?(@.type=="Provisioning")].lastTransitionTime}')
kubectl annotate virtualmachine web-01 -n default virtrigaud.io/create-outcome=not-created@$ATTEMPT
```

The manager records a `CreateOutcomeConfirmed` event, removes the annotation and creates the VM. Held snapshots, clones and migrations follow the same pattern: [snapshots](snapshots.md), [clones](clones.md) and [migration](../migration/reference.md).

## Events

`kubectl describe vm` lists events. Look for `VMLeftOnHypervisor` (a force-delete may have left the VM), `Orphaned` (you detached the VM), `CreateOutcomeConfirmed`, `NotSupportedByProvider` and `DeleteBlocked`. `BoundProviderRecreated` needs no action.

## Next

- [Power, resize and delete](lifecycle.md): act on a held resize or delete.
- [Troubleshooting](../operate/troubleshooting.md): provider-side checks.
- [Observability](../operate/observability.md): metrics and alerts.
