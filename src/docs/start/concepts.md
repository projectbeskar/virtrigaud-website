---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Concepts
description: How VirtRigaud is built: Kubernetes resources, the manager and the provider pod, how a VM is reconciled, its phases and what deleting each resource does.
---

# Concepts

VirtRigaud turns Kubernetes resources into VMs on vSphere, libvirt/KVM or Proxmox VE. You describe a VM in a VirtualMachine, and the manager makes the hypervisor match it.

## Three layers

<figure class="vr-figure">
  <div class="vr-flow vr-row">
    <div class="vr-zone">
      <p class="vr-zone-name">Kubernetes cluster</p>
      <div class="vr-flow vr-row">
        <div class="vr-box"><strong>Resources</strong> <span>What you write: VirtualMachine, Provider and the rest</span></div>
        <div class="vr-link"><span>watched by</span></div>
        <div class="vr-box vr-main"><strong>Manager</strong> <span>Runs the controllers</span></div>
        <div class="vr-link"><span>gRPC over mTLS</span></div>
        <div class="vr-box"><strong>Provider pod</strong> <span>One per Provider</span></div>
      </div>
    </div>
    <div class="vr-link"><span>API or SSH</span></div>
    <div class="vr-box"><strong>Hypervisor</strong></div>
  </div>
  <figcaption>The manager reaches a hypervisor only through its provider pod.</figcaption>
</figure>

**Kubernetes resources** hold the desired state. All 12 kinds are in `infra.virtrigaud.io/v1beta1`; [Resources](../reference/resources.md) describes each. You write them, and the manager writes their `status`.

**The manager** is one Deployment, `virtrigaud-manager`, in the namespace you installed into. It watches the resources and calls the provider pods. It never calls a hypervisor itself. It retries failures with a backoff, so a hypervisor that is down is not flooded.

**The provider pod** is the only code that talks to a hypervisor: through the vSphere API, `virsh` over SSH, or the Proxmox VE API plus SSH. The manager creates one for each Provider, in the Provider's namespace, named `virtrigaud-provider-<namespace>-<name>`. Only that pod mounts the Provider's credentials, and it gets no Kubernetes API token.

The manager and the pod authenticate each other with mutual TLS. A Provider that does not state its TLS choice is not deployed. See [TLS between manager and provider](../security/tls.md).

## How a VM is reconciled

<div class="steps" markdown>

### Validate and bind

The manager looks up the Provider, VMClass and VMImage. A reference to another namespace works only if that object's `spec.consumerNamespaceSelector` selects the VM's namespace. Once the VM is created, `spec.providerRef` can no longer change.

### Prepare the image

If the image must be imported, such as a libvirt `url`, the VM waits until the provider has prepared it. A template that already exists is used as it is.

### Create

The provider creates the VM and writes an owner stamp on it. If a VM of that name exists without a matching stamp, the create is refused.

### Observe

The manager sets the power state, then reads the VM back into `status`: its id, power state, addresses and console link. It re-reads on a schedule, so a change made on the hypervisor shows up.

### Change

Edit the class or `spec.resources` to resize the VM, or `spec.powerState` to switch it on or off.

</div>

A create whose outcome is unknown, for example after a timeout, is held and not repeated, so VirtRigaud never makes a second VM by accident.

## Phases

`status.phase` summarizes a VirtualMachine: `Pending`, `Provisioning`, `Running`, `Stopped`, `Reconfiguring`, `Deleting` or `Failed`. The `Ready` condition carries the reason. `Failed` is not always final: a `ProviderUnavailable` hold clears when the provider returns. [VM status](../vms/status.md) explains every phase, condition and reason.

## Ownership and deletion

On the hypervisor, VirtRigaud writes an owner stamp on every VM it creates or adopts. A create never takes over a VM that carries another stamp or none.

| You delete | What happens |
|---|---|
| VirtualMachine | The VM and its disks are deleted on the hypervisor. With the annotation `virtrigaud.io/orphan-on-delete: "true"` the VM is released and left running. |
| Provider | Held while a VirtualMachine, VMSnapshot, VMClone or VMMigration still needs it (`DeleteBlocked`, reason `ProviderInUse`). Then its pod is removed. |
| VMSnapshot | The snapshot is deleted on the hypervisor. A snapshot with `deleteOnVMDelete` (the default) is also deleted when its VM is. |
| VMClone | Only the request. The VM it produced stays. |
| VMMigration | Its temporary snapshot and staged disk, as `options.cleanupPolicy` says. Both VMs stay. |
| VMClass, VMImage | Only the object. VMs are not touched, but a VirtualMachine that still names it reports the missing reference. |
| Host | Refused while a VM is bound to it. |

!!! danger "Deleting a VirtualMachine deletes the VM on the hypervisor"
    Annotate it `virtrigaud.io/orphan-on-delete: "true"` first if you want to keep the VM. Deleting a namespace deletes its VMs too, and can remove the provider pod before it has finished. Delete the VMs, and wait for them to go, before you delete their namespace.

## Next

- [Resources](../reference/resources.md): the 12 kinds, one section each.
- [Create your first VM](quickstart.md): the whole path on libvirt/KVM.
- [Delete or keep a VM](../vms/lifecycle.md): power, resize, delete, release and adopt.
