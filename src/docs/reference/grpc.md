---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Provider gRPC contract
description: How the manager calls a provider over gRPC: tasks, ownership, capabilities, error reasons and calls whose outcome is unknown.
---

# Provider gRPC contract

The manager talks to every provider through one gRPC service, `provider.v1.Provider`, defined in `provider.proto`. This page says how the manager uses it and what a provider must answer. Every message and field is in the [generated gRPC reference](grpc-api.md).

The service has 23 RPCs. The conformance suite needs the first group and `Clone`. A provider may answer the others with `Unimplemented`, if it does not report the matching capability.

| Group | RPCs |
|---|---|
| VM lifecycle | `Validate`, `Create`, `Delete`, `Power`, `Reconfigure`, `Describe`, `TaskStatus`, `GetCapabilities` |
| Snapshots and clones | `SnapshotCreate`, `SnapshotDelete`, `SnapshotRevert`, `Clone` |
| Images and disks | `ImagePrepare`, `ExportDisk`, `ImportDisk`, `GetDiskInfo`, `DeleteStagedDisk`, `DeleteLandedDisk` |
| Inventory and ownership | `ListVMs`, `TransferOwner`, `ListHosts`, `GetHostInfo`, `HardwareUpgrade` |

The manager never calls `HardwareUpgrade`. `ListHosts` and `GetHostInfo` are for clustered providers.

## Transport

The manager connects over mutual TLS. The provider reads its certificate, key and CA from `/etc/virtrigaud/tls`, and can restrict callers by certificate name with `VIRTRIGAUD_PROVIDER_ALLOWED_SANS`. For a Provider with `tls.enabled: false` the manager sets `VIRTRIGAUD_PROVIDER_INSECURE=true`, and both sides use plaintext. See [TLS](../security/tls.md).

## How a call works

- **Tasks.** A provider that finishes inside the call returns no task. For slow work it returns a `TaskRef`, and the manager polls `TaskStatus` until `done` is true.
- **Repeats.** A call can arrive twice, after a restart or a timeout. `Delete` of a VM that is gone succeeds, and `Describe` of one answers `exists: false`, not an error.
- **Repeated creates.** `Create` and `Clone` carry the uid of the VirtualMachine they are for. If a VM of that name exists and carries the same uid, return it. If it belongs to anyone else, or carries no owner, answer `AlreadyExists`: never bind to it.
- **Owner.** Per-VM requests carry an `owner` (`uid`, `namespace`, `name`). A provider that stamps owners answers `NotFound` with reason `VM_NOT_OWNED` when the VM belongs to another one. Authorise on `uid` only.
- **Host.** A clustered provider receives `target_host_id` on every per-VM request, and rejects an empty one with `InvalidArgument`. Other providers ignore it.
- **Validate.** The manager calls it when it connects and when the connection or the circuit breaker reports trouble, not before every request. A provider must renew its own hypervisor session.
- **Reconfigure.** Set `restart_required` when a change takes effect only at the next power cycle. If a change cannot be applied at all, fail the call: never report success for it.

## Capabilities

`GetCapabilities` tells the manager what the provider can do. The answer is shown in `Provider.status.reportedCapabilities`, and the manager uses or holds optional behaviour by it.

| Flags | What they advertise |
|---|---|
| `supports_snapshots`, `supports_memory_snapshots`, `supports_linked_clones` | Snapshots, memory snapshots, linked clones |
| `supports_reconfigure_online`, `supports_disk_expansion_online` | Changes to a running VM |
| `supports_honest_reconfigure` | `restart_required` and `honest_result` are accurate |
| `supports_image_import`, `supports_image_artifact_identity` | `ImagePrepare`, and prepared images identified by image and source digest |
| `supports_disk_export`, `supports_disk_import`, and the format, backend and transfer-mode lists | Migration source and target |
| `resend_safe_export_backends`, `resend_safe_import_backends` | Backends where a repeated export or import is safe |
| `supports_import_size_limit`, `supports_landed_disk_delete`, `supported_staged_disk_delete_backends` | Disk-size limit and cleanup of migration disks |
| `supports_owner_transfer`, `supports_owner_rebind` | Adopting a VM by re-stamping its owner |
| `supports_clustering`, `supports_routed_clone`, `supports_routed_adoption`, `supports_routed_import`, `supports_list_owner_filter` | Clustered providers |

Never report a capability you do not implement. With the manager flag `--enforce-provider-capabilities`, off by default, snapshot and migration operations that a provider does not report are refused. What each built-in provider reports is in the [capabilities matrix](../providers/index.md).

## Error reasons

A provider attaches a `google.rpc.ErrorInfo` with domain `provider.virtrigaud.io` to answers the manager must tell apart. The `reason` string also appears in the logs.

| Reason | gRPC code | Meaning |
|---|---|---|
| `HOST_UNAVAILABLE` | `Unavailable` | One host of a clustered provider does not answer. Shown as `Ready=False`, reason `HostUnavailable` |
| `HOST_CONNECTION_LOST` | with `VM_OPERATION_FAILED` | A host stopped answering part-way through |
| `VM_OPERATION_FAILED` | the call's own | The call reached the VM's host and failed there |
| `VM_OUTCOME_UNKNOWN_RETRY` | `Unavailable` | A clustered call may have changed the host. Repeating it is safe, but it is not "nothing done" |
| `HOST_STORAGE_MISCONFIGURED` | `FailedPrecondition` | The host's storage, for example the libvirt `default` pool path, is not set up as required |
| `VM_PREVIOUS_INCARNATION` | `AlreadyExists` | A domain stamped for the same namespace and name with another UID exists. The VM is held as `RestorePending` |
| `VM_NOT_OWNED` | `NotFound` | The VM at the id has another owner |
| `OWNER_STAMP_UNREADABLE` | `FailedPrecondition` | The owner stamp cannot be read, or names two owners. Nothing was changed |
| `VM_IS_IMAGE_ARTIFACT` | `FailedPrecondition` | The object is a template or prepared image, not a VM |
| `VM_DISK_IN_USE` | `FailedPrecondition` | Another VM, a linked clone, depends on this disk. Shown as `DeleteBlocked` |
| `VM_DISK_CHECK_FAILED` | `Unavailable` | The provider could not check whether another VM uses the disk. Retried |
| `VM_SOURCE_RUNNING` | `FailedPrecondition` | A libvirt clone needs its source powered off |
| `RECONFIGURE_NEEDS_POWER_OFF` | `FailedPrecondition` | The change cannot be applied to a running VM |
| `DISK_SIZE_EXCEEDS_LIMIT`, `DISK_SIZE_UNVERIFIABLE` | `FailedPrecondition` | An import above the administrator's disk-size limit, or one whose size cannot be read |
| `IMAGE_ARTIFACT_IN_PROGRESS` | `Unavailable` | Another request is preparing the same image |
| `IMAGE_SOURCE_UNAVAILABLE` | `Unavailable` | The image source failed. Retryable |
| `CREATE_NOT_PERFORMED` | `Unavailable` | A `Create` or `Clone` failed and made nothing, so it is safe to send again |

### Circuit breaker

Answer a backend error that concerns one VM with `Internal`, with `Unknown` and a message, or with `VM_OPERATION_FAILED`. A bare `Unavailable` says that the whole provider is in trouble, and ten in a row stop every call to it. The full rules are in [Resilience](../operate/resilience.md#circuit-breaker).

## Calls whose outcome is unknown

The manager records `Create`, `Clone`, `SnapshotCreate`, `SnapshotRevert`, `ExportDisk` and `ImportDisk` in the object's status before it sends them. If no definite answer comes back, it holds the object, and sends the call again only where the provider has said that this is safe: `supports_owner_rebind`, `resend_safe_export_backends` and `resend_safe_import_backends`. What an operator sees is in [Resilience](../operate/resilience.md#calls-whose-outcome-is-unknown).

## Compatibility

New fields get new field numbers, and a side that does not know a field ignores it. Keep provider images on the manager's release. How the Go modules are versioned is in [Provider versions](../develop/provider-versions.md).

## Next

- [gRPC reference](grpc-api.md): every message and field.
- [Write a provider](../develop/provider.md): implement the lifecycle RPCs with the SDK.
- [Metrics](metrics.md): the per-RPC metrics the manager records.
