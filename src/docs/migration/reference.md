---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Migration reference
description: VMMigration options and defaults, phases, conditions and reasons, cleanup behaviour, and recovery for a held, failed or unknown-outcome migration.
---

# Migration reference

Options, condition reasons, cleanup and recovery for a `VMMigration` (short name `vmmig`). For the procedure, see [Migrate a VM between providers](index.md). For every field, see the [API reference](../reference/api.md).

## Options

| Field | Default | Meaning |
|---|---|---|
| `source.vmRef.name` | required | Source `VirtualMachine`, in the migration's namespace. It needs a provider ID. |
| `source.providerRef` | the VM's Provider | If set, it must be the Provider the VM runs on. Leave it empty. |
| `source.createSnapshot` | `true` | Take a snapshot and export it. `false` exports without one. |
| `source.snapshotRef.name` | unset | Use this provider-side snapshot ID instead of taking one. Ignored when `createSnapshot` is false. Never deleted by the migration. |
| `source.powerOffBeforeMigration` | `false` | Power the source off and wait up to 10 minutes. Required for a vSphere source. |
| `source.deleteAfterMigration` | `false` | Delete the source after `Ready`. |
| `target.name` | required | Name of the new `VirtualMachine`. |
| `target.namespace` | the migration's | Another namespace needs a [grant](#cross-namespace-targets). |
| `target.providerRef` | required | A Provider in another namespace must select yours in `spec.consumerNamespaceSelector`, or the migration holds with `ConsumerNotAllowed`. |
| `target.classRef.name` | unset | `VMClass` in the migration's namespace. Always set it. |
| `target.networks[]` | unset | Up to 10. A vSphere target needs `networkRef` to a `VMNetworkAttachment`. |
| `target.placementRef.name` | unset | `VMPlacementPolicy` for a clustered target. |
| `target.powerOn` | `false` | Create the target powered on. |
| `options.diskFormat` | `qcow2` | A hint to the source provider. The target converts whatever it gets. |
| `options.compress` | `false` | Compress the export. Only a Proxmox VE export to `s3` does. |
| `options.verifyChecksums` | `true` | Checks a `pvc` import. `s3` is always checked, `nfs` never is. |
| `options.timeout` | `4h` | Limits only the wait for a source snapshot, not the migration. |
| `options.retryPolicy` | unset | Without it a failure is final. |
| `options.cleanupPolicy` | `OnSuccess` | `OnSuccess`, `Always` or `Never`. See [cleanup](#cleanup). |
| `storage` | | See [Staging storage](storage.md). |

`retryPolicy: {}` gives `maxRetries` 3 (0 to 10), `retryDelay` 5m and `backoffMultiplier` 2 (1 to 10). Retry *n* waits `retryDelay` times `backoffMultiplier` to the power *n-1*, at most 30 minutes, then restarts from `Pending`.

??? note "Fields that are accepted and do nothing"
    `options.validationChecks`, `target.imageRef`, `target.disks[]`, `metadata.*`, `storage.nfs.readOnly`, `storage.pvc.mountPath`, and the status fields `progress`, `validationResults`, `targetVMRef` and `snapshotRef`. Keys under `virtrigaud.io` in `target.annotations` are not copied to the target.

## Phases

`Pending`, `Validating`, `Snapshotting`, `Exporting`, `Importing`, `Creating`, `Validating-Target`, `Ready`, `Failed`.

Any phase can end in `Failed`. A phase that waits for a cause stays where it is. `Validating-Target` only checks that the target VM is `Ready`, then annotates it `virtrigaud.io/migration-completed=true`. The enum also lists `Transferring` and `Converting`, which are never entered: do not alert on them.

## Conditions and reasons

```bash title="Terminal"
kubectl get vmmigration <name> -n <namespace> \
  -o jsonpath='{range .status.conditions[*]}{.type}={.status}/{.reason}{"\n"}{end}'
```

| Condition | Meaning |
|---|---|
| `Ready` | `True/MigrationComplete` at success. `False` carries a failure or hold reason. |
| `Validating`, `Snapshotting`, `Exporting`, `Importing` | Progress of the step. `False` carries a hold reason. |
| `Failed` | `True` with the failure reason. `False/Retrying` when a retry starts. |
| `SourcePowerOff` | `False/WaitingForSourcePowerOff`, then `True/SourcePoweredOff`. |
| `SnapshotRequested`, `ExportRequested`, `ImportRequested` | A call was sent and its result is not recorded. |
| `SnapshotCleanup`, `StagingCleanup`, `LandedDiskCleanup`, `PostMigrationCleanup` | Cleanup tracking. |
| `TargetPlaced` | Clustered target only. |

**Failures** (`Failed=True` and a Warning event with the same reason):

| Reason | Cause and fix |
|---|---|
| `MigrationFailed` | Anything without a specific reason. Read `status.message` and the `Validating` condition. The provider's own error is in the provider and manager logs. |
| `TargetVMNotOwned` | A `VirtualMachine` with the target name exists that this migration did not create. It is not touched. Delete it or choose another `target.name`, and create the migration again. |
| `TargetVMGone` | The target the migration created disappeared before `Ready`. A retry creates a new one. |
| `ClusteredTargetUnsupported`, `TargetNotPending`, `ImportNotPerformed` | Clustered target. See [Migrate into a clustered Provider](../clustered/migrate.md). |

Two causes show their reason on `Validating=False`, with `Failed=True/MigrationFailed`: `NFSRootIdentityNotAllowed` (`nfs.uid` or `nfs.gid` is 0; use the non-zero owner of the export) and `ProxmoxCrossNamespaceTarget` (a Proxmox VE target must be in the migration's namespace).

**Holds** (the migration stays in its phase, no retry is used, the manager re-checks):

| Reason | Cause and fix |
|---|---|
| `SourceVMNotReady`, `SourceProviderNotReady`, `TargetProviderNotReady` | A prerequisite is not `Ready`. Re-checked every 30 seconds. |
| `WaitingForSourcePowerOff` | Waiting for the source to report `Off`. After 10 minutes the migration fails. Check the source VM's events. |
| `WaitingForStorageMount` | `pvc` only: the provider pods have not mounted the PVC. |
| `TargetNamespaceNotAllowed`, `ConsumerNotAllowed` | Missing [grant](#cross-namespace-targets). |
| `ProviderDeleting` | The target Provider is being deleted. Nothing is imported through it. |
| `DiskSizeExceedsLimit`, `DiskSizeLimitUnverifiable` | See [disk-size limit](#disk-size-limit). |
| `SnapshotOutcomeUnknown`, `ExportOutcomeUnknown`, `ImportOutcomeUnknown` | See [recovery](#recover-a-stuck-or-failed-migration). |

## Cleanup

A `Ready` migration, and deleting it, never deletes the target VM or its disk. Nothing is deleted while a retry is pending. `options.cleanupPolicy` decides the rest:

| Artifact | `OnSuccess` | `Always` | `Never` |
|---|---|---|---|
| Staged disk (`nfs`, `s3`) | At `Ready` and on deletion. | Also after a final failure. | Kept. |
| Landed disk on the target | On deletion, if no VM uses it. | Also after a final failure. | Kept. |
| Snapshot the migration took | At `Ready`, final failure and deletion. | Same. | Kept. |
| PVC the migration created | With the migration. | Same. | Same. |
| Target VM of a migration that never reached `Ready` | On deletion. | Same. | Same. |

The **target** Provider deletes the staged and landed disks. Watch `StagingCleanup`:

| `StagingCleanup` | Meaning |
|---|---|
| `Unknown/StagedDiskMayExist` | An export was sent, so an object may exist. |
| `True/StagedDiskDeleted` | Deleted. |
| `True/StagedDiskEmptied` | NFS with a libvirt or vSphere target: the file is cut to 0 bytes and stays. Proxmox VE deletes it. |
| `True/StagedDiskRetained` | Kept, because the policy is `Never`. |
| `False/StagingCleanupPending` | Retried with a backoff from 15 seconds to 5 minutes. **A deletion waits for it.** |
| `True/StagedDiskLeftBehind` | VirtRigaud will not delete it. The message says why. Remove it by hand. |

`LandedDiskCleanup` (`LandedDiskLeftBehind`, `LandedDiskCleanupPending` and so on) and `SnapshotCleanup` (`SnapshotCleanupPending`) follow the same pattern. A `Pending` one also holds a deletion.

The provider refuses to delete a disk that a VM it manages uses. It cannot see other hypervisors, so do not share the landing datastore or libvirt `default` pool directory with them. Run one replica of a Provider that is a migration target.

With `deleteAfterMigration`, the event `SourceDeletionRefused` means another VM now has the source's name, and nothing was deleted. `SourceDeletedTargetNotStarted` means the source is gone and the target is powered off, so the workload runs nowhere.

!!! warning "Never grant update or patch on vmmigrations/status"
    The controller trusts what it wrote there to decide what to delete. Check custom and aggregated roles.

!!! warning "Creating a migration is read access to the disk"
    A `VMMigration` copies a VM's disk into another provider. Grant `create` only to people trusted with that data.

## Cross-namespace targets

`spec.target.namespace` can name another namespace only if that Namespace carries a grant:

```yaml title="namespace.yaml"
apiVersion: v1
kind: Namespace
metadata:
  name: staging
  annotations:
    infra.virtrigaud.io/allowed-source-namespaces: "default"   # comma-separated, exact names
```

Without the grant the migration is held with `Ready=False/TargetNamespaceNotAllowed`. It resumes when the annotation appears and stops again if you remove it. The source VM is always in the migration's namespace.

| Target Provider | Target in another namespace |
|---|---|
| libvirt (single host) | Works. The landed disk is copied for the VM. |
| vSphere | The disk is landed, but the VM's create is refused. Use the migration's namespace. |
| Proxmox VE, clustered libvirt | Refused before anything is exported. |

## Disk-size limit

An administrator can set `manager.maxDiskSize`, and lower it for one Provider with the annotation `infra.virtrigaud.io/max-disk-size`. A migration of a larger source disk is then held with `DiskSizeExceedsLimit`, or with `DiskSizeLimitUnverifiable` when the size cannot be read. It is re-checked every 2 minutes.

## Recover a stuck or failed migration

### A final failure

Fix the cause and create a new `VMMigration`. The failed one keeps its staged disk until you delete it, unless `cleanupPolicy` is `Always`.

### A deletion that hangs

A cleanup reason that ends in `Pending` holds the finalizer, usually because the provider cannot be reached. Restore the Provider. To leave the artifact behind and release the object instead:

```bash title="Terminal"
kubectl annotate vmmigration <name> -n <namespace> virtrigaud.io/force-delete=true
```

### An outcome that is unknown

If the manager restarts, or a call ends without a definite answer, the manager cannot know whether the snapshot, export or import was made. It does not blindly send the call again. The migration is held with `Ready=False` and reason `SnapshotOutcomeUnknown`, `ExportOutcomeUnknown` or `ImportOutcomeUnknown`.

Some calls are safe to repeat and are sent again for you, 35 minutes after the request and at most 3 times:

| Provider | Export | Import |
|---|---|---|
| vSphere | `s3`, `nfs` | `s3`, `nfs` |
| libvirt | `s3` | `s3`, `nfs`, `pvc` |
| Clustered libvirt | `s3`, `nfs` | `s3`, `nfs` |
| Proxmox VE | `s3` | `s3` |

A clustered libvirt snapshot is also sent again, after a minute and at most 10 times.

Everything else waits for you, including every other snapshot and any call through an older provider image:

1. Check that the call is no longer running, and look for what it made: the snapshot named in the Warning event, or the target's `-migrated` disk. Remove it.
2. Confirm that the attempt did nothing. The call is then sent again.

```bash title="Terminal"
ATTEMPT=$(kubectl get vmmigration <name> -n <namespace> \
  -o jsonpath='{.status.conditions[?(@.type=="ExportRequested")].lastTransitionTime}')
kubectl annotate vmmigration <name> -n <namespace> \
  virtrigaud.io/operation-outcome=not-performed@$ATTEMPT
```

Use `SnapshotRequested` or `ImportRequested` for the other calls. Alert on the three `...OutcomeUnknown` reasons and on a migration stuck in one phase.

If you delete the migration instead, anything the call made but did not record is left for you to remove.

### Other symptoms

| Symptom | Cause and fix |
|---|---|
| `NFS3ERR_ACCES` in the provider log | The identity is not allowed on the export. Set `nfs.uid` and `gid` to the owner. |
| "nfs server not permitted", "s3 endpoint not permitted" | The host is blocked or not in `--migration-storage-allowed-hosts`. |
| "storage backend ... not supported by source provider" (or "target provider") | A provider does not advertise the type. Use `s3` or `nfs`. |
| "transfer mode "direct" is not yet implemented" | Use `auto` or `relay`. |
| Import refused, `InvalidArgument` | The staged image failed the [header check](storage.md#image-checks-on-import) or is over the size limit. |
| `Exporting` or `Importing` for over 30 minutes | A call past its deadline, held as unknown. Check the provider log and `virtrigaud_circuit_breaker_state`. |
| Export or import fails with transient SSH errors on libvirt | Bursts of `virsh` calls trip `MaxStartups` or `fail2ban` on the host. See [Prepare a libvirt host](../providers/libvirt-host.md). |
| `Ready` but the guest has no network | See the warning on [Migrate a VM between providers](index.md). |

`status.message` and events never name a path, bucket or host. The logs show the staging location as `<scheme>://<redacted>`.

## Next

- [Migrate a VM between providers](index.md): the procedure and the tested pairs.
- [Staging storage](storage.md): S3, NFS and PVC.
- [Troubleshooting](../operate/troubleshooting.md): general provider and manager checks.
