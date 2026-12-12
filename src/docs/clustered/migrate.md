---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Migrate into a clustered Provider
description: Use a VMMigration to move a VM into a clustered libvirt Provider, where the target is created and placed first so the disk lands on its host.
---

# Migrate into a clustered Provider

A `VMMigration` can target a [clustered libvirt Provider](index.md). The disk has to land on the host where the VM will run, so the target `VirtualMachine` is created and placed **first**. Only then is the source powered off, exported and imported.

This page covers what differs from [Migrate a VM between providers](../migration/index.md). It is experimental, like the rest of clustered mode. Migration **out of** a clustered Provider works like any other, over `s3` or `nfs`.

## Example

```yaml title="app-01-into-cluster.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: VMMigration
metadata:
  name: app-01-into-cluster
  namespace: default
spec:
  source:
    vmRef:
      name: app-01                  # on a single-host libvirt Provider
    powerOffBeforeMigration: true
  target:
    name: app-01-clustered
    providerRef:
      name: libvirt-lab             # spec.topology: cluster
      namespace: virtrigaud-system  # needs a consumer grant, see below
    classRef:
      name: web-tier
    powerOn: true
  storage:
    type: nfs                       # or s3. Must be set: pvc is refused
    nfs:
      server: nfs.example.com
      export: /export/virtrigaud
      uid: 1000
      gid: 1000
  options:
    cleanupPolicy: OnSuccess
```

Add `target.placementRef` to steer the target's placement with a [VMPlacementPolicy](placement.md).

## What happens

1. `Validating`: the migration reads the source disk's size and creates the target VM without a disk. The scheduler places it on a host with enough `Host.status.allocatableStorageBytes`. The VM shows `Provisioning=False/WaitingForImport`.
2. The migration waits with `TargetPlaced` until the target has a host. The source is not touched meanwhile. To give up, delete the `VMMigration`: the unplaced target goes with it.
3. `Exporting` is unchanged.
4. `Importing`: the disk lands in the `default` pool of that host only.
5. `Creating`: the landed disk is written into the target's `spec.importedDisk`, and the domain is created with it attached.

The landing host is recorded, and cleanup goes there too:

```bash title="Terminal"
kubectl get vmmigration app-01-into-cluster \
  -o jsonpath='{.status.storageInfo.importTarget.host}{"\n"}'
```

## Requirements

| Requirement | Without it |
|---|---|
| A provider image that supports routed import, which the {{ version }} image does | `Failed` with `ClusteredTargetUnsupported`. Roll the clustered Provider's image. |
| `storage.type` set to `s3` or `nfs` | `Failed` with `MigrationFailed`. An unset `spec.storage` means `pvc`, which is refused. |
| The target VM in the migration's own namespace | `Failed` with `ClusteredTargetUnsupported`. |
| A Provider in another namespace selects the migration's namespace in `spec.consumerNamespaceSelector` | Held with `ConsumerNotAllowed`. |
| A `Ready`, schedulable host whose `allocatableStorageBytes` is at least the source disk's size | Held with `TargetPlaced=False`, usually `Unschedulable`. |
| No other Provider on the same pool | Two imports can collide: the landing lock is per provider. |

Every host that may be chosen needs [the cluster prerequisites](index.md#host-prerequisites), and:

- the `default` pool active, with room for the staged object **and** the converted disk at once
- a `qemu-img` with CVE-2024-4467 fixed
- the cloud-init seed directory. Without it the create fails **after** the disk has landed, with `refusing to stage cloud-init data`, and retries until you fix the host.

??? note "How free space is measured"
    `allocatableStorageBytes` is the free space of the host's `default` pool, read every 60 seconds. It is `0` when the pool is inactive, not at `/var/lib/libvirt/images` or cannot be measured. Such a host is never chosen for a migration.

    ```bash title="Terminal"
    kubectl get hosts.infra.virtrigaud.io host-a -n virtrigaud-system \
      -o jsonpath='{.status.allocatableStorageBytes}{"\n"}'
    ```

## Watch a migration

```bash title="Terminal"
kubectl get vmmigration <name> \
  -o jsonpath='{range .status.conditions[*]}{.type}={.status}/{.reason}{"\n"}{end}'
kubectl describe virtualmachine <target name>
```

Most holds are rechecked on a backoff from 15 seconds to 5 minutes, and lift when the cause is gone.

Before the import:

| Condition and reason | Meaning and action |
|---|---|
| `TargetPlaced=False/WaitingForPlacement`, or `Unschedulable`, `RestorePending`, `AllHostsExcluded` | The target has no host yet. The source is untouched. See [why a VM is not placed](placement.md#unschedulable-and-related-reasons). |
| `TargetPlaced=False/SourceDiskSizeUnknown` | The source disk's size could not be read. Check the source Provider. |
| `TargetPlaced=False/TargetVMDeleting` | A target from an earlier attempt is being deleted. Wait. |
| `TargetPlaced=False/TargetHostReleased` | The landing host refused before writing anything: it has a foreign domain with the target's name, or its `default` pool is elsewhere. The target is placed on another host. Fix that host before the next migration. |
| `Validating=False/TargetCapabilitiesUnknown` | The provider did not answer. Check its pod. |
| `Failed/TargetNotPending` | The target already has a provider ID, or no pending host. Delete the target `VirtualMachine` and run again. |

During and after the import:

| Condition and reason | Meaning and action |
|---|---|
| `Importing=False/TargetHostUnavailable` | The landing host, or another host the import must check, cannot be reached. Nothing landed. The target is **never** moved automatically. Restore the host, or see below. |
| `Importing=False/ImportTargetPreviousIncarnation` | The landing host holds a domain of an earlier VM with the target's name. [Re-attach or remove it](operate.md#restore-and-re-attach). |
| `Importing=False/LandingDiskInUse` | A domain on one of the Provider's hosts uses the landing file. Find that domain. |
| `Importing=False/LandingHostRefused` | The lock directory or landing name is not as required, a host tool is missing, or the endpoint is not `qemu+ssh://`. The cause is in the provider log. Fix the host. |
| `Importing=False/ImportNotPerformed` | Another import was running, there was no room, or a command failed. Nothing landed. Retried on the same host for 5 minutes, then the attempt fails with `ImportNotPerformed` into `retryPolicy`. |
| `Ready=False/ImportOutcomeUnknown` | It is not known whether the import was done. See below. |
| `Ready=False/TargetHostMoved` | The target's pending host is not the host the disk went to. Set `status.placement.pendingHost` back to the recorded host, or delete the migration. |
| `Ready=False/TargetDiskMismatch` | Someone changed the target's `spec.importedDisk`. The migration does not complete and the source is not deleted. Restore `diskID` (from `status.importID`) and `path` (from `status.diskInfo.targetPath`), or delete the target and the migration. |

**If the landing host is gone for good**, delete the migration. If the target's own delete is then held with `DeleteBlocked`, set `virtrigaud.io/force-delete: "true"` on the target VM. For a Provider in another namespace, that needs `infra.virtrigaud.io/allow-consumer-orphan-on-delete: "true"` on the Provider.

**If the outcome is unknown**, the import is sent again to the recorded host after 35 minutes, at most 3 times. After that, or if the pending host changed, it waits for you. Check the recorded host for `/var/lib/libvirt/images/<namespace>.<name>-migrated.qcow2`, remove it if present, then confirm that the attempt did nothing. The import is sent again to the target's **current** pending host:

```bash title="Terminal"
# <attempt id> is the lastTransitionTime of the ImportRequested condition
kubectl annotate vmmigration <name> virtrigaud.io/operation-outcome=not-performed@<attempt id>
```

On the target `VirtualMachine`:

| Reason | Meaning and action |
|---|---|
| `Provisioning=False/WaitingForImport` | Normal, until the disk has landed. |
| `Provisioning=False/MigrationNotFound` | The VM waits for a migration that does not exist or did not create it. Delete the VM. |
| `Placed=False/ImportedDiskPinned` (`phase` `Failed`) | The create met a name conflict, and the VM cannot move because its disk is only on this host. Resolve the conflicting domain. |

A Warning event `UnboundTargetVMLeft` means a force-deleted migration could not delete its unbound target. Delete that `VirtualMachine` yourself.

## Cleanup

`cleanupPolicy` works as in any [migration](../migration/reference.md#cleanup). In addition, deleting or retrying a migration before the domain is created deletes the unplaced target VM first (event `UnboundTargetVMDeleted`).

## Limits

- The disk-space check is not a reservation. Two migrations can be placed on a host that has room for only one, and the second import then fails into `retryPolicy`.
- The source disk's size is read once, when the target is created.
- A migration from one host to another inside a clustered Provider is not implemented.
- If two managers overlap during a leader change, the migration can fail with `TargetVMNotOwned`. Delete the target it created and create the migration again.
- The [guest network warning](../migration/index.md#requirements) applies here too.

## What was tested

In a two-host lab whose hosts share one NFS pool, these reached `Ready`:

- single-host libvirt, vSphere and Proxmox VE into the cluster, over `s3` and `nfs`
- a host made unreachable after the target was placed: the migration went on when it returned
- a manager restart in the middle of an import: held as `ImportOutcomeUnknown`, then sent again after 35 minutes.

These have automated tests only: a host lost after the disk landed, a target held by an earlier VM's domain, and a retry after an import.

## Next

- [Operate a cluster](operate.md): re-attach and host failure.
- [Placement](placement.md): why a target stays unplaced.
- [Migration reference](../migration/reference.md): cleanup and recovery for every migration.
