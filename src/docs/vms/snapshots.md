---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Take and revert snapshots
description: Take a snapshot of a VM with a VMSnapshot, set how long it lives, and revert the VM to it, with the rules each provider adds.
---

# Take and revert snapshots

A VMSnapshot takes a snapshot of one VM. To go back, name it in `spec.snapshot.revertToRef` on the VirtualMachine.

Snapshots are stored on the hypervisor, next to the VM's disks. They are not backups: if the datastore or host is lost, they go with it.

## Take a snapshot

```yaml title="snapshot.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: VMSnapshot
metadata:
  name: web-01-pre-update
  namespace: default
spec:
  vmRef:
    name: web-01
  snapshotConfig:
    name: pre-update
    includeMemory: false
    description: Before the package update
  retentionPolicy:
    maxAge: 168h
    deleteOnVMDelete: true
```

```bash title="Terminal"
kubectl apply -f snapshot.yaml
kubectl get vmsnapshot web-01-pre-update -o jsonpath='{.status.phase}{"\t"}{.status.snapshotID}{"\n"}'
```

- `vmRef` names a VM in the same namespace. The snapshot belongs to that VM only, not to one re-created under the same name.
- `includeMemory: true` also captures RAM.
- The provider may change `snapshotConfig.name`.
- `quiesce`, `type`, `consistencyLevel`, `compression` and `encryption` have no effect.

| `status.phase` | Meaning |
|---|---|
| `Pending`, `Creating` | The snapshot is being made, or waits for the VM to exist on the hypervisor |
| `Ready` | The provider confirmed it. `status.snapshotID` is the provider's id |
| `Deleting` | It is being removed from the hypervisor |
| `Failed` | The create failed. `status.message` says why |

### Retention

| Field | Effect |
|---|---|
| `retentionPolicy.maxAge` | The snapshot is deleted once it is older than this. Checked about hourly |
| `retentionPolicy.deleteOnVMDelete` | The snapshot is deleted with its VM, unless the VM was [detached](lifecycle.md#keep-the-vm-on-the-hypervisor). Default `true` |
| `maxCount`, `preservePinned`, `schedule` | Accepted and not acted on |

### Delete a snapshot

Deleting a VMSnapshot deletes the snapshot on the hypervisor. If the provider refuses (reason `DeleteBlocked`) or cannot be reached, the object stays in `Deleting` and the manager retries, after 15 seconds up to every 5 minutes. To give up, set `virtrigaud.io/force-delete: "true"` on the VMSnapshot. That can leave the snapshot on the hypervisor.

## Revert a VM

A revert discards the VM's current disk state. The VM must be off, and VirtRigaud does not power it off for a revert.

<div class="steps" markdown>

### Power the VM off

```bash title="Terminal"
kubectl patch vm web-01 --type merge -p '{"spec":{"powerState":"Off"}}'
```

Wait for the phase `Stopped`.

### Name the snapshot

```bash title="Terminal"
kubectl patch vm web-01 --type merge \
  -p '{"spec":{"snapshot":{"revertToRef":{"name":"web-01-pre-update"}}}}'
```

### Watch the result

```bash title="Terminal"
kubectl get vm web-01 -o jsonpath='{.status.snapshotRevert.phase}{"\t"}{.status.conditions[?(@.type=="SnapshotReverted")].reason}{"\n"}'
```

The phase ends as `Succeeded` or `Failed`. [VM status](status.md#snapshotreverted) explains every reason, such as `SnapshotNotReady` or `WaitingForPowerOff`.

### Power the VM on

```bash title="Terminal"
kubectl patch vm web-01 --type merge -p '{"spec":{"powerState":"On"}}'
```

Then remove `spec.snapshot.revertToRef` from the VM.

</div>

### Rules to know

- **A revert waits for power-off.** One you request while the VM runs is sent whenever the VM is next off. To cancel it, remove `revertToRef`.
- **Once per request.** Applying the same manifest again does not revert again. To repeat a revert, or to retry a failed one, remove `revertToRef`, wait for `status.snapshotRevert` to disappear, then set it again.
- **Unknown outcomes.** If the provider's answer is lost, the manager tries at most 5 times while the VM stays off. After that the revert is `Failed`, and the VM may or may not have been reverted. Check it before you ask again.
- **GitOps.** Do not leave `revertToRef` in Git. A VirtualMachine re-created from the same manifest is a new VM, and the old snapshot is refused with `SnapshotForAnotherVM`.
- **CPU and memory.** If the revert restores another size, `status.currentResources` does not show it.

## What each provider does

| | vSphere | libvirt/KVM | Proxmox VE |
|---|---|---|---|
| Memory snapshot | [[limits: VM must be powered on]] | [[limits: Running VM only, not UEFI]] | [[yes]] |
| Disk-only snapshot | [[yes]] | [[yes]] | [[yes]] |
| Revert | [[yes: Synchronous]] | [[limits: Take it with the VM off]] | [[yes: Asynchronous task]] |
| Quiesce the guest | [[no]] | [[no]] | [[no]] |
| Failed create is retried | [[yes]] | [[yes]] | [[no: Create a new VMSnapshot]] |

**vSphere.** Reverting a snapshot with memory starts the VM, and the manager then applies `spec.powerState`.

**Proxmox VE.** A revert is a PVE task. While it runs, the VM is not powered on or resized. A task that has not finished after 2 hours ends as `Failed` with an unknown outcome.

**libvirt/KVM.** A snapshot without memory adds an overlay file to the pool, and the VM runs on it. Reverting it needs libvirt 9.9 or later.

!!! warning "On libvirt, take the snapshot with the VM powered off if you want to revert it"
    A disk-only snapshot of a running VM that has a cloud-init seed cannot be reverted. The provider refuses before it changes anything: reason `RevertFailed`, message `revert refused, nothing changed: take a new snapshot with the VM powered off`.

More libvirt rules:

- **Delete memory snapshots first.** A memory snapshot taken after a disk-only one is stored inside its overlay. Deleting the disk-only one first is refused with `DeleteBlocked`, and the message names the snapshots to delete first.
- **Do not reuse a name.** If an old overlay file has the same name, the VMSnapshot ends `Failed` with `AlreadyExists`. Use a new name, or remove the file after you confirm that no domain and no snapshot uses it.
- **Grant the sudo rule.** Without `VR_DISK_READ`, snapshots fail with "permission denied reading a disk image". See [Grant the sudo rules](../providers/libvirt-host.md#grant-the-sudo-rules).
- **Linked clones block snapshots.** While another domain uses the VM's disk as a backing file, create, delete and revert are refused.
- **Watch the pool's free space.** Each revert leaves a new overlay named `<domain>-disk.<epoch>`.

### If the answer to a create is lost

If the connection drops after the request was sent, the VMSnapshot is held with reason `SnapshotOutcomeUnknown`. Check the hypervisor for a snapshot with the name in the event, delete it, then confirm the attempt:

```bash title="Terminal"
ATTEMPT=$(kubectl get vmsnapshot web-01-pre-update \
  -o jsonpath='{.status.conditions[?(@.type=="SnapshotRequested")].lastTransitionTime}')
kubectl annotate vmsnapshot web-01-pre-update virtrigaud.io/operation-outcome=not-performed@$ATTEMPT
```

The manager then takes the snapshot again. A clustered libvirt Provider finds the earlier snapshot by itself.

## Next

- [VM status](status.md): every `SnapshotReverted` reason and what to do.
- [Power, resize and delete](lifecycle.md): power the VM off before a revert.
- [Clones](clones.md): make a copy of a VM instead of rolling one back.
