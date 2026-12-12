---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Resources
description: The 12 VirtRigaud custom resource kinds in infra.virtrigaud.io/v1beta1, with their key fields, key status and one limit each.
---

# Resources

VirtRigaud has 12 kinds in the API group `infra.virtrigaud.io/v1beta1`. This page lists, for each one, the fields you use most and the main thing it cannot do. Every field is in the [API reference](api.md).

| Kind | Short name | What reconciles it |
|---|---|---|
| [VirtualMachine](#virtualmachine) | `vm` | Controller |
| [Provider](#provider) | `prov` | Controller |
| [VMClass](#vmclass) | `vmclass` | Controller |
| [VMImage](#vmimage) | `vmimg` | Controller |
| [VMNetworkAttachment](#vmnetworkattachment) | `vmnet` | Controller |
| [VMSnapshot](#vmsnapshot) | `vmsnap` | Controller |
| [VMClone](#vmclone) | `vmclone` | Controller |
| [VMMigration](#vmmigration) | `vmmig` | Controller |
| [VMSet](#vmset) | `vmset` | None that works |
| [VMPlacementPolicy](#vmplacementpolicy) | `vmpp` | None: read by the scheduler |
| [Host](#host) | `hvh` | Controller, clustered libvirt only |
| [HostPool](#hostpool) | `hp` | Controller, clustered libvirt only |

All kinds are namespaced. A VM can use a Provider, VMClass or VMImage of another namespace only if that object's `spec.consumerNamespaceSelector` selects the VM's namespace. Unset means its own namespace only, and `{}` means every namespace.

## VirtualMachine

One VM on one hypervisor, made from a Provider, a class and an image.

- **Spec:** `providerRef` and `classRef` (required); `imageRef` or `importedDisk`; `networks`; `disks`; `userData.cloudInit`; `powerState` (`On`, `Off`, `OffGraceful`); `snapshot.revertToRef`; `placementRef`.
- **Status:** `phase`, `powerState`, `ips`, `id`, `consoleURL`, `boundProvider`, `conditions` (`Ready`, `Provisioning`, `Reconfiguring`), and `placement` on a clustered Provider.
- **Limit:** `spec.disks` is attached on vSphere only; on libvirt and Proxmox VE the VM reports `DisksApplied=False`, reason `NotSupportedByProvider`. `spec.lifecycle` is accepted and never run. `providerRef` cannot change once the VM is bound.

Phases and reasons: [VM status](../vms/status.md).

## Provider

One connection to a hypervisor. The manager runs it as its own pod, with its own credentials.

- **Spec:** `type` (`vsphere`, `libvirt`, `proxmox`); `endpoint`; `credentialSecretRef`; `runtime.image`; `runtime.service.tls`; `topology` (`single`, `cluster`); `consumerNamespaceSelector`; `defaults`.
- **Status:** `healthy`, `connectedVMs`, `runtime.phase`, `reportedCapabilities`, and the conditions `ProviderAvailable`, `ProviderRuntimeReady`, `TLSConfigured` and `CapabilitiesReported`.
- **Limit:** `type` and `topology` cannot change after creation. `firecracker` and `qemu` are accepted values with no provider behind them. A Provider with no `runtime.service.tls` block is not deployed.

A Provider in use cannot be deleted: [Concepts](../start/concepts.md#ownership-and-deletion). What each type supports: [Providers](../providers/index.md).

## VMClass

A size you can reuse: CPU, memory, firmware and disk defaults.

- **Spec:** `cpu` and `memory` (required); `firmware` (`BIOS` by default, `UEFI`); `diskDefaults` (`size`, `type`); `securityProfile`; `performanceProfile`; `consumerNamespaceSelector`.
- **Status:** nothing is filled in.
- **Limit:** firmware, secure boot and other platform settings apply only when the VM is created. Proxmox VE ignores `firmware` and keeps the template's.

What each setting needs: [Hardware](../vms/hardware.md).

## VMImage

An operating system image, with a source for each kind of provider.

- **Spec:** `source.vsphere` (`templateName`, `ovaURL`), `source.libvirt` (`url` or `path`, `format`, `checksum`), `source.proxmox` (`templateID` or `templateName`, `node`); `prepare.onMissing` (`Import` by default, `Fail`, `Wait`).
- **Status:** `phase` (`Pending`, `Importing`, `Ready`, `Failed`), `ready`, `availableOn`, and `providerStatus`, which records the prepare state for each Provider.
- **Limit:** only a source that must be imported is prepared, which means a libvirt `url` or a vSphere `ovaURL`. A vSphere `templateName` must name a real template, and Proxmox VE uses templates only.

## VMNetworkAttachment

A network that VMs join through `spec.networks[].networkRef`, described for each kind of provider.

- **Spec:** `network.vsphere` (`portgroup`), `network.libvirt` (`networkName` or `bridge.name`, `model`), `network.proxmox` (`bridge`, `vlanTag`, `model`); `ipAllocation`.
- **Status:** nothing is filled in.
- **Limit:** libvirt applies neither VLAN tags nor static addresses. `network.type` is accepted but not acted on: the provider block decides. A VM with no `networkRef` keeps the template's adapter on vSphere and Proxmox VE, and gets an interface without a DHCP lease on libvirt.

## VMSnapshot

A point-in-time snapshot of one VirtualMachine.

- **Spec:** `vmRef`; `snapshotConfig` (`name`, `description`, `includeMemory`); `retentionPolicy` (`maxAge`, `deleteOnVMDelete`, which defaults to `true`).
- **Status:** `phase` (`Pending`, `Creating`, `Ready`, `Deleting`, `Failed`), `snapshotID`, `vmUID`, `boundProvider`.
- **Limit:** `schedule`, `retentionPolicy.maxCount` and `snapshotConfig.quiesce` are accepted and not acted on, so nothing takes scheduled snapshots. You revert on the VirtualMachine, not here, and only while the VM is off.

[Take and revert snapshots](../vms/snapshots.md).

## VMClone

A new VirtualMachine made from an existing one.

- **Spec:** `source.vmRef`; `target.name` (and `namespace`, `classRef`, `networks`); `options.type` (`FullClone` by default, `LinkedClone`); `options.powerOn` (`false` by default).
- **Status:** `phase` (`Pending`, `Cloning`, `Ready`, `Failed`), `targetVMID`, `targetUID`.
- **Limit:** the source is a VirtualMachine of the same Provider. Only vSphere makes linked clones, and a libvirt full clone needs its source powered off.

[Clone a VM](../vms/clones.md).

## VMMigration

Moves a VM to another Provider through staged storage and checks the result.

- **Spec:** `source.vmRef`, `source.powerOffBeforeMigration`; `target` (`name`, `providerRef`, `classRef`, `networks`); `storage.type` (`s3`, `nfs`, `pvc`) with its block; `options` (`verifyChecksums`, `cleanupPolicy`, `timeout`).
- **Status:** `phase` (`Pending`, `Validating`, `Snapshotting`, `Exporting`, `Importing`, `Creating`, `Validating-Target`, `Ready`, `Failed`), `message`, and one condition for each step. `progress` and `targetVMRef` are never filled in.
- **Limit:** S3 is tested for every pair among vSphere, libvirt and Proxmox VE. NFS is tested for every pair except vSphere and Proxmox VE. `pvc`, the default, is a legacy path: it does not work with Proxmox VE, with a clustered target or across namespaces.

[Migrate a VM](../migration/index.md).

## VMSet

!!! warning "VMSet has no working controller"
    The API accepts a VMSet and creates no VM for it. Every VMSet reports `Ready=False`, reason `ControllerNotImplemented`. Create VirtualMachines directly.

## VMPlacementPolicy

Placement rules a VirtualMachine refers to with `spec.placementRef`.

- **Spec:** `hard`, `soft`, `affinity`, `antiAffinity`, `resourceConstraints`, `priority`.
- **Status:** nothing is filled in.
- **Limit:** only the scheduler of a clustered libvirt Provider reads it. It applies `hard.hosts`, `hard.excludedHosts`, `hard.nodeSelector` and the host and VM affinity rules, not `clusters`, `datastores` or `zones`. A single-host Provider ignores the policy.

[Placement](../clustered/placement.md).

## Host

One libvirt host behind a clustered Provider (`topology: cluster`). Experimental.

- **Spec:** `providerRef`, `poolRef` and `endpoint` (required); `credentialSecretRef`; `labels`; `schedulable`.
- **Status:** `health` (`Ready`, `NotReady`, `Unknown`), `allocatableCPU`, `allocatableMemoryMiB`, `allocatableStorageBytes`, `lastHeartbeatTime`. `boundVMs` is never filled in.
- **Limit:** a Host cannot be deleted while a VM is bound to it. `schedulable: false` keeps new VMs away and moves none.

## HostPool

The Hosts of one clustered Provider, and the placement strategy over them. Experimental.

- **Spec:** `providerRef` (required); `strategy` (`Spread` by default, `BinPack`); `overcommit`; `storagePools`; `networks`.
- **Status:** `totalHosts`, `readyHosts`, `schedulableHosts`, and a `Ready` condition.
- **Limit:** the `migration` block is accepted, and host-to-host migration is not implemented.

[Clustered libvirt](../clustered/index.md).

## Next

- [API reference](api.md): every field of every kind.
- [Concepts](../start/concepts.md): how the kinds work together.
- [Examples](examples.md): ready-made manifests for each kind.
