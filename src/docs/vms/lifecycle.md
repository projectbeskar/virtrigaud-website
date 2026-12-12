---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Power, resize, delete and adopt VMs
description: Change a VM's power state, resize CPU, memory and disk, delete it, keep it on the hypervisor, or adopt a VM that already exists.
---

# Power, resize, delete and adopt VMs

You change a VM by editing its VirtualMachine. The manager compares the spec with what the provider reports, and acts.

## Power states

`spec.powerState` takes three values. Quote them: an unquoted `On` or `Off` is read as a boolean by YAML 1.1 parsers.

| `spec.powerState` | What the manager asks for |
|---|---|
| `"On"` | Power the VM on |
| `"Off"` | Hard power-off. The guest is not notified |
| `"OffGraceful"` | Shut the guest down through its tools, then fall back as the table below says |

```bash title="Terminal"
kubectl patch vm web-01 --type merge -p '{"spec":{"powerState":"OffGraceful"}}'
kubectl get vm web-01 -w
```

`status.powerState` is what the provider reports: `On` or `Off`, and on libvirt also `Suspended` or `Unknown`. A VM that is down shows the phase `Stopped`.

While a VM is `Suspended` or `Unknown`, the manager does not power it on or resize it, and `Ready` is `False` with reason `PowerStateUnmanaged`. Resume it on the hypervisor. A suspended VM can also be powered off with `"Off"`, but not with `"OffGraceful"`.

### Graceful shutdown

The timeout is 60 seconds and cannot be changed.

| Provider | What happens on `OffGraceful` |
|---|---|
| vSphere | Needs VMware Tools. Shuts the guest down, then powers off hard after 60 seconds, or if the shutdown fails. Without Tools it powers off hard at once. |
| libvirt/KVM | Sends an ACPI request and does not wait. A guest that ignores it keeps running. Use `"Off"` for it. |
| Proxmox VE | Asks PVE to shut the guest down. PVE stops the VM hard after 60 seconds. |

!!! warning "Lifecycle hooks do nothing"
    `spec.lifecycle` (`preStop`, `postStart`, `gracefulShutdownTimeout`) is accepted by the API and not executed. Run what the guest needs before you change `spec.powerState`.

## Resize CPU, memory and disk

The effective size is the VMClass value with any `spec.resources` override on top. When it changes, the manager asks the provider to resize the VM.

```bash title="Terminal"
kubectl patch vm web-01 --type merge \
  -p '{"spec":{"resources":{"cpu":4,"memoryMiB":8192}}}'
kubectl get vm web-01 -o jsonpath='{.status.conditions[?(@.type=="Reconfiguring")]}{"\n"}'
```

A disk size change alone does not trigger a reconfigure. Change CPU or memory in the same edit to send the new size.

The manager never powers a VM off to apply a resize. The `Reconfiguring` condition shows the outcome:

| Outcome | Condition on the VM | What you do |
|---|---|---|
| Applied | `False`, reason `ReconcileSuccess` | Nothing. `status.currentResources` has the new size. |
| Saved for the next power cycle | `True`, reason `RestartRequired` | Set `"Off"`, wait for `Stopped`, set `"On"`. A reboot inside the guest is not enough. |
| Refused, nothing changed (vSphere) | `False`, reason `ResizePendingPowerOff` | Set `"Off"`, let the resize apply, set `"On"`. |
| Failed | `False`, reason `ProviderError` | Read the message. The manager retries. |

### What each provider can change

| | vSphere | libvirt/KVM | Proxmox VE |
|---|---|---|---|
| CPU or memory of a running VM | [[limits: Only with hot-add, else refused]] | [[limits: Only with headroom, else restart required]] | [[limits: PVE may keep it pending]] |
| Memory shrink while running | [[no: Power off first]] | [[limits: Restart required]] | [[limits: Up to PVE]] |
| Root disk | [[no: Never changed after create]] | [[limits: Grows, never shrinks]] | [[no: Never changed]] |
| Extra disks (`spec.disks`) | [[limits: Grows, never shrinks]] | [[no: Not attached]] | [[no: Not attached]] |

To resize running VMs later, set `performanceProfile.cpuHotAddEnabled` and `memoryHotAddEnabled` on the VMClass **before** you create them.

- **vSphere** applies the whole change or none of it. Fewer vCPUs need CPU hot-remove, and the CPU count must be a multiple of the VM's cores per socket. A disk on a shared SCSI bus grows only while the VM is off.
- **libvirt/KVM** reserves headroom at create: up to 4 times the initial memory, and up to 4 times the initial vCPUs with a limit of 64. The guest filesystem grows with the disk only if the guest agent and `growpart` are present. Otherwise, finish it in the guest.
- **Proxmox VE** never reports restart required. If a change does not take effect, check `qm pending <vmid>` on the node and power-cycle the VM.

On a clustered libvirt Provider, a shrink of a running VM waits for power-off (`ShrinkPendingPowerOff`), and a grow that does not fit the host is held (`InsufficientHostCapacity`). See [Clustered placement](../clustered/placement.md).

## Delete a VM

!!! danger "Deleting a VirtualMachine deletes the VM on the hypervisor"
    `kubectl delete vm` powers the VM off, destroys it and removes its disks and snapshots. There is no undo. This includes adopted VMs. To keep the VM, see [Keep the VM on the hypervisor](#keep-the-vm-on-the-hypervisor).

```bash title="Terminal"
kubectl delete vm web-01
```

The object stays in `Deleting` until the provider confirms.

| Provider | What is removed |
|---|---|
| vSphere | The VM and its own disks. A disk the VM does not own is detached first. |
| libvirt/KVM | The domain, its own disks and snapshot overlays, its cloud-init seed and its UEFI variable store. |
| Proxmox VE | The VM, its disks and its seed. |

Templates and base images are never deleted. Deleting a VMClone does not delete the VM it made: delete that VirtualMachine yourself.

### When a delete is held

If the provider cannot delete safely, the object stays in `Deleting` and `Ready` is `False`. The manager retries by itself. Typical causes:

- `DeleteBlocked`: another VM uses this VM's disk as a backing file. Delete that VM first.
- `ProviderUnavailable`: the provider cannot be reached.
- `VMIsImageArtifact`: the hypervisor object is a template. Detach it as below.

[VM status](status.md#deleteblocked) lists all reasons.

To give up on a delete that keeps failing, set `virtrigaud.io/force-delete: "true"`. The manager removes the object without a confirmed delete and records a `VMLeftOnHypervisor` event with the provider id. The VM may still exist, unmanaged.

## Keep the VM on the hypervisor

To stop managing a VM without destroying it, annotate it before you delete the object:

```bash title="Terminal"
kubectl annotate virtualmachine web-01 -n default virtrigaud.io/orphan-on-delete=true
kubectl delete virtualmachine web-01 -n default
```

The manager makes no provider call. The VM, its disks and its owner stamp stay, and an `Orphaned` event names what was left. Only the value `"true"` counts. Changing `spec.providerRef` does not detach a VM: the change is rejected.

??? note "VMs that use a clustered Provider in another namespace"
    Both annotations need the Provider's permission: `infra.virtrigaud.io/allow-consumer-orphan-on-delete: "true"` on the Provider. Without it, `orphan-on-delete` holds the delete with reason `OrphanOnDeleteNotAllowed`, and `force-delete` is ignored with the condition `ForceDeleteRefused=True`.

A VMSnapshot with `retentionPolicy.deleteOnVMDelete` is deleted with its VM, but not when you detach the VM this way.

## Adopt VMs that already exist

A VirtualMachine with the name of an existing VM does not take it over: it ends with `Ready=False`, reason `ProviderConflict`. To bring existing VMs under management, annotate the Provider:

```yaml title="provider.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: Provider
metadata:
  name: vsphere-prod
  namespace: virtrigaud-system
  annotations:
    virtrigaud.io/adopt-vms: "true"
    virtrigaud.io/adopt-filter: '{"namePattern": "^prod-.*", "minCPU": 2}'
spec:
  type: vsphere
  # endpoint, credentialSecretRef and runtime as usual
```

For each VM that no VirtualMachine manages, the manager creates, in the Provider's namespace:

- A VirtualMachine named after the VM, with the label `virtrigaud.io/adopted: "true"` and the VM's CPU and memory in `spec.resources`.
- A VMClass named `adopted-<cpu>cpu-<memory>mb`, if it does not exist.

A single-host Provider is scanned at most every 5 minutes. Remove the annotation when you are done.

!!! warning "Deleting an adopted VirtualMachine deletes the VM"
    Adoption makes VirtRigaud the owner. Set a filter before you annotate a Provider, or every unmanaged VM the Provider can see is adopted. To hand a VM back, use `orphan-on-delete`.

The filter fields are all optional:

| Field | Matches |
|---|---|
| `namePattern` | A regular expression on the VM name |
| `powerState` | The power state, for example `"on"` |
| `minCPU`, `maxCPU` | The vCPU count |
| `minMemoryMiB`, `maxMemoryMiB` | Memory in MiB |

A VM with an owner stamp from a VirtualMachine that is not in this cluster is skipped, because another VirtRigaud installation may manage it. If you are sure it does not, set `virtrigaud.io/adopt-stamped-vms: "true"` on a single-host Provider. A clustered Provider never adopts a stamped VM.

## Next

- [VM status](status.md): the reason strings you see while a resize or delete is held.
- [Snapshots](snapshots.md): take one before a resize or a delete.
- [Clones](clones.md): copy a VM instead of resizing it.
