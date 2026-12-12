---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Create a virtual machine
description: Define a VMClass, a VMImage and a network, then create a VirtualMachine with cloud-init and extra disks on vSphere, libvirt/KVM or Proxmox VE.
---

# Create a virtual machine

A VirtualMachine names a Provider, a VMClass (size), a VMImage (what to boot) and, optionally, networks, user-data and disks. You need a [Provider](../providers/index.md) first.

## Define the class

```yaml title="vmclass.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: VMClass
metadata:
  name: web-tier
  namespace: default
spec:
  cpu: 2
  memory: 4Gi
  firmware: BIOS
  diskDefaults:
    size: 40Gi
```

A VM can override `cpu` and `memory` with `spec.resources.cpu` and `spec.resources.memoryMiB`. For firmware, secure boot and nested virtualization see [Hardware](hardware.md).

`diskDefaults.size` is the root disk size:

| Provider | Root disk size |
|---|---|
| vSphere | [[limits: Grown to it, never shrunk]] |
| libvirt/KVM | [[limits: 20 GiB when unset, never below the image]] |
| Proxmox VE | [[no: Size the disk in the template]] |

??? note "VMClass fields with no effect"
    `guestToolsPolicy`, `resourceLimits`, `securityProfile.tpmVersion`, `securityProfile.encryptionPolicy`, `performanceProfile.latencySensitivity`, `performanceProfile.hyperThreadingPolicy`, and `diskDefaults` `type`, `iops` and `storageClass`. `extraConfig` has one key that works, `vsphere.hardwareVersion`.

## Define the image

Set the block under `spec.source` for your provider type:

=== "vSphere"

    ```yaml title="vmimage.yaml"
    apiVersion: infra.virtrigaud.io/v1beta1
    kind: VMImage
    metadata:
      name: ubuntu-24
      namespace: default
    spec:
      source:
        vsphere:
          templateName: ubuntu-24.04-template
    ```

=== "libvirt/KVM"

    ```yaml title="vmimage.yaml"
    apiVersion: infra.virtrigaud.io/v1beta1
    kind: VMImage
    metadata:
      name: ubuntu-24
      namespace: default
    spec:
      source:
        libvirt:
          url: https://images.example.com/ubuntu-24.04-cloudimg-amd64.img
          checksum: <sha256-hex-digest>
          checksumType: sha256
    ```

=== "Proxmox VE"

    ```yaml title="vmimage.yaml"
    apiVersion: infra.virtrigaud.io/v1beta1
    kind: VMImage
    metadata:
      name: ubuntu-24
      namespace: default
    spec:
      source:
        proxmox:
          templateID: 9000
    ```

| Source | What it means | Limit |
|---|---|---|
| `vsphere.templateName` | A real vSphere template, by name or inventory path | [[limits: A regular VM is refused]] |
| `vsphere.ovaURL` | An `.ova` the provider imports as a template on first use | [[limits: http or https, not a bare `.ovf`]] |
| `libvirt.url` | A file the host downloads and converts to qcow2 on first use | [[limits: http, https or ftp]] |
| `libvirt.path` | A base image already on the host, copied for each VM | [[limits: Only in an allowed directory]] |
| `proxmox.templateID` | The VMID of a Proxmox template, full-cloned | [[limits: By number, not by name]] |

The `vsphere.contentLibrary`, `http`, `registry` and `dataVolume` sources create no VM. The Proxmox provider does not import images from a URL.

An `ovaURL` or a libvirt `url` is imported once per Provider, when the first VM needs it, and then reused. With `spec.prepare.onMissing: Fail` or `Wait`, nothing is imported and the VM waits. Progress is in `status.phase`: `Pending`, `Importing`, `Ready` or `Failed`.

!!! note "Keep credentials out of image URLs"
    The URL is part of the VMImage, which other namespaces may be able to read.

## Attach a network

Without a network, vSphere and Proxmox VE VMs use the template's adapters, and a libvirt VM gets outbound access only. To join a network, create a VMNetworkAttachment with the block for your provider type:

=== "vSphere"

    ```yaml title="vmnetwork.yaml"
    apiVersion: infra.virtrigaud.io/v1beta1
    kind: VMNetworkAttachment
    metadata:
      name: app-net
      namespace: default
    spec:
      network:
        vsphere:
          portgroup: app-portgroup
    ```

=== "libvirt/KVM"

    ```yaml title="vmnetwork.yaml"
    apiVersion: infra.virtrigaud.io/v1beta1
    kind: VMNetworkAttachment
    metadata:
      name: app-net
      namespace: default
    spec:
      network:
        libvirt:
          networkName: default   # or: bridge: {name: br0}
          model: virtio
    ```

=== "Proxmox VE"

    ```yaml title="vmnetwork.yaml"
    apiVersion: infra.virtrigaud.io/v1beta1
    kind: VMNetworkAttachment
    metadata:
      name: app-net
      namespace: default
    spec:
      network:
        proxmox:
          bridge: vmbr0
          model: virtio
          vlanTag: 100
    ```

On the VM, list the attachment. Set a static address on this entry. The attachment's `ipAllocation`, `security` and `qos` have no effect:

```yaml title="VirtualMachine spec.networks"
networks:
  - name: app
    networkRef:
      name: app-net
    ipAddress: 192.0.2.50
    prefix: 24
    gateway: 192.0.2.1
    dns: 192.0.2.53
```

| | vSphere | libvirt/KVM | Proxmox VE |
|---|---|---|---|
| NICs per VM | [[limits: First entry adds a NIC]] | [[yes]] | [[yes: Up to 32]] |
| Static `ipAddress` | [[limits: The template must apply it]] | [[no: Use your user-data]] | [[limits: Needs cloud-init]] |
| VLAN | [[no: The portgroup decides]] | [[no]] | [[yes: `vlanTag`]] |
| `macAddress` | [[no]] | [[no]] | [[no]] |

The provider pages have the details: [vSphere](../providers/vsphere.md#networks), [libvirt/KVM](../providers/libvirt.md#networks) and [Proxmox VE](../providers/proxmox.md#networks).

## Add cloud-init

`spec.userData.cloudInit` takes the cloud-config inline or from a Secret. If you set both, they are merged. `spec.metaData.cloudInit` does the same for meta-data.

```yaml title="VirtualMachine spec.userData"
userData:
  cloudInit:
    inline: |
      #cloud-config
      users:
        - name: ubuntu
          sudo: ALL=(ALL) NOPASSWD:ALL
          ssh_authorized_keys:
            - <your-ssh-public-key>
      packages:
        - qemu-guest-agent
```

To keep it in a Secret, store the document under the key `userdata` (or `metadata` for meta-data):

```bash title="Terminal"
kubectl create secret generic web-01-userdata \
  --namespace default \
  --from-file=userdata=./user-data.yaml
```

Then set `userData.cloudInit.secretRef.name: web-01-userdata`. The Secret must be in the VM's namespace.

How it reaches the guest:

- **vSphere**: guestinfo keys. The guest needs a cloud-init with the VMware datasource.
- **libvirt/KVM**: a seed ISO on a read-only CD-ROM.
- **Proxmox VE**: a seed ISO that the provider builds over SSH. Without [SSH credentials](../providers/proxmox.md#credentials-secret) in the Provider's Secret, the VM is refused with reason `ValidationError`.

!!! warning "A libvirt VM without user-data has no login"
    The default seed creates no user and no SSH key. Always set `spec.userData` on libvirt VMs.

Inline user-data is stored in plaintext in the VirtualMachine, and on every provider it stays with the VM on the hypervisor. Keep long-lived secrets out of it. It is applied at create only: editing it later changes nothing. `userData.ignition` is not used.

## Add disks

`spec.disks` lists data disks beyond the root disk. Only vSphere attaches them, and only at create:

```yaml title="VirtualMachine spec.disks"
disks:
  - name: data
    sizeGiB: 100
    type: thin
```

- `type` is `thin`, `thick` or `eagerzeroedthick`. `expandPolicy`, `storageClass` and `scsi` have no effect.
- On libvirt and Proxmox VE the VM runs without the extra disks and shows `DisksApplied=False` with reason `NotSupportedByProvider`.
- If your administrator set `manager.maxDiskSize`, a larger disk is refused with `DiskSizeExceedsLimit`.

## Create the VM

```yaml title="vm.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: VirtualMachine
metadata:
  name: web-01
  namespace: default
spec:
  providerRef:
    name: libvirt-lab
    namespace: virtrigaud-system
  classRef:
    name: web-tier
  imageRef:
    name: ubuntu-24
  powerState: "On"
  networks:
    - name: app
      networkRef:
        name: app-net
  userData:
    cloudInit:
      secretRef:
        name: web-01-userdata
```

- A reference without a namespace means the VM's own namespace. To use an object in another namespace, its `spec.consumerNamespaceSelector` must select the VM's namespace. Otherwise the VM shows `Ready=False` with reason `ConsumerNotAllowed`.
- Quote `"On"` and `"Off"`: YAML reads a bare value as a boolean.
- `spec.providerRef` cannot be changed once the VM exists.

```bash title="Terminal"
kubectl apply -f vm.yaml
kubectl get vm web-01 -w
```

```text title="Output"
NAME     PHASE          PROVIDER      CLASS      IMAGE       IPS            AGE
web-01   Provisioning   libvirt-lab   web-tier   ubuntu-24                  5s
web-01   Running        libvirt-lab   web-tier   ubuntu-24   192.0.2.50     48s
```

`IPS` usually stays empty until the guest agent reports an address. If the phase is `Pending` or `Failed`, look up the reason of the `Ready` condition in [VM status](status.md).

On vSphere, `spec.placement` can set `cluster`, `datastore`, `storagePod` and `folder`. Its `host` and `resourcePool`, and `spec.tags`, have no effect on any provider.

## Next

- [Hardware](hardware.md): firmware, secure boot, nested virtualization, vSphere hardware version.
- [Power, resize and delete](lifecycle.md): day-two changes to a running VM.
- [VM status](status.md): phases, conditions and reasons.
