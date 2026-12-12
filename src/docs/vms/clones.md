---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Clone a virtual machine
description: Copy an existing VM into a new VirtualMachine with a VMClone, with the limits and the cloud-init identity each provider gives the copy.
---

# Clone a virtual machine

A VMClone copies an existing VM into a new VirtualMachine on the same Provider. To move a VM to another Provider, use [migration](../migration/index.md).

```yaml title="clone.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: VMClone
metadata:
  name: web-02-clone
  namespace: default
spec:
  source:
    vmRef:
      name: web-01
  target:
    name: web-02
    classRef:
      name: web-tier
    labels:
      app: web
  options:
    type: FullClone
    powerOn: false
```

```bash title="Terminal"
kubectl apply -f clone.yaml
kubectl get vmclone web-02-clone
kubectl get vm web-02
```

## What it can do

| Field | Behavior |
|---|---|
| `source.vmRef` | A VirtualMachine in the VMClone's namespace. The other source types fail with `UnsupportedSource` |
| `target.name` | The new `VirtualMachine`. `target.classRef` defaults to the source's class |
| `target.namespace` | Another namespace, if both grants below are in place |
| `options.type` | `FullClone` (default) or `LinkedClone`. `InstantClone` is not implemented |
| `options.powerOn` | Whether the copy is started |
| `customization` | `hostname` and `domain`, and on libvirt and Proxmox VE also `userData.cloudInit.inline`. vSphere ignores inline user-data |

Everything else in `options`, `customization` and `metadata` has no effect. The copy always lands on the source's Provider and keeps the NICs it inherits: `target.providerRef` has no effect, and `target.networks` does not change the copy.

If `manager.maxDiskSize` is set, a clone larger than it is refused. On vSphere the copy goes to the Provider's default `cluster`, `datastore` and `folder`. Set at least the first two.

## What each provider does

| | vSphere | libvirt/KVM | Proxmox VE |
|---|---|---|---|
| Full clone | [[yes: A running source is fine]] | [[limits: The source must be powered off]] | [[yes]] |
| Linked clone | [[yes]] | [[no: `LinkedCloneUnsupported`]] | [[no: `LinkedCloneUnsupported`]] |
| Clustered Provider | n/a | [[limits: On the source's own host]] | n/a |

**libvirt/KVM.** A running source leaves the VMClone `Pending` with reason `SourceMustBePoweredOff`. Set the source's `spec.powerState: "Off"`, wait until the clone is `Ready`, then power the source on again. The copy is a standalone disk, without the source's snapshots.

Linked clones are refused because their disk depends on the source's live disk: starting the source corrupts them. While an older linked clone exists, its source cannot be deleted, snapshotted or reverted (`DiskInUse`).

**Proxmox VE.** The copy gets the class's CPU and memory.

**vSphere.** A linked clone depends on the source's latest root snapshot. The provider takes a `clone-base-<timestamp>` snapshot if there is none.

## The clone's identity

The provider gives the copy a new cloud-init instance id and a hostname, from `customization` or the target's name. Cloud-init then runs as on a first boot: it makes new SSH host keys and runs the user-data again.

| Provider | User-data of the copy |
|---|---|
| vSphere | The source's, with the new hostname |
| libvirt/KVM | The VMClone's inline user-data, or the source's with the new hostname |
| Proxmox VE | The VMClone's inline user-data, or one that configures nothing. Never the source's |

Some things are copied as they are:

- **`/etc/machine-id`**, and what derives from it, such as the DHCP client id. Run `cloud-init clean --machine-id` on the source before you shut it down, if copies need their own.
- **Static addresses** in the source's network configuration. The copy claims the same address.
- **Identity pinned in user-data**, such as `ssh_keys`, `ssh_deletekeys: false` or `preserve_hostname: true`.

Do not put a password or key in `customization`. It is stored in plaintext in the VMClone.

!!! warning "Permission to create a VMClone is read access to the source VM's disk"
    Anyone who can create a VMClone can run commands as root on a copy of the VM and read everything on it. Grant `create` on `vmclones` only to people you trust with every VM in that namespace. See [Security model](../security/index.md).

## Clone into another namespace

`spec.target.namespace` can name another namespace. Two grants are needed:

1. The target namespace lists the VMClone's namespace in an annotation (exact names, separated by commas):

    ```bash title="Terminal"
    kubectl annotate namespace team-b infra.virtrigaud.io/allowed-source-namespaces=default
    ```

2. The Provider and the VMClass select the target namespace in their `spec.consumerNamespaceSelector`.

Without them the clone waits with reason `TargetNamespaceNotAllowed` or `ConsumerNotAllowed`.

## Watch a clone

```bash title="Terminal"
kubectl get vmclone web-02-clone -o jsonpath='{.status.phase}{"\t"}{.status.conditions[?(@.type=="Ready")].reason}{"\n"}'
```

The phase is `Pending`, `Cloning`, `Ready` or `Failed`.

| Reason | Phase | Meaning and what to do |
|---|---|---|
| `SourceMustBePoweredOff` | `Pending` | libvirt only. Power the source off |
| `CloneRetrying` | `Pending` | Nothing was cloned. Retried, 15 seconds doubling to 5 minutes |
| `CloneOutcomeUnknown` | `Pending` | The answer was lost. The clone is sent again if the provider can find its earlier copy. Otherwise it fails |
| `SourceHostCordoned`, `SourceHostNotReady`, `SourceHostGone`, `SourceHostExcluded` | `Pending` | Clustered libvirt. The source's host cannot take the copy. Re-checked every 2 minutes |
| `TargetNamespaceNotAllowed`, `ConsumerNotAllowed` | `Pending` | A grant above is missing |
| `LinkedCloneUnsupported`, `LinkedCloneCrossNamespace` | `Failed` | Use `FullClone` |
| `UnsupportedSource`, `Unsupported` | `Failed` | The source type or the provider's clone support is missing |
| `ProviderConflict`, `TargetConflict` | `Failed` | A VM or object of that name already exists |
| `VMNotOwned`, `OwnerStampUnreadable` | `Failed` | The source's ownership could not be proven |

`Failed` is final. Fix the cause and create a new VMClone. If the provider made a copy, or may have made one, its target is kept for you to bind or delete.

## Delete

Deleting a VMClone keeps the VM it made. To remove the copy, delete the target, which deletes the VM on the hypervisor:

```bash title="Terminal"
kubectl delete vm web-02
```

On Proxmox VE, do not delete a VMClone or its target while it is still cloning. PVE finishes the copy, and you must find it by name and adopt or destroy it.

## Next

- [Snapshots](snapshots.md): roll a VM back instead of copying it.
- [Migration](../migration/index.md): move a VM between providers.
- [VM status](status.md): the phases and reasons of the target VM.
