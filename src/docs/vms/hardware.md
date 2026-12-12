---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Firmware, secure boot and nested virtualization
description: Choose UEFI, secure boot, TPM, an IOMMU, nested virtualization and the vSphere hardware version in a VMClass, and see what each provider applies.
---

# Firmware, secure boot and nested virtualization

A VM's virtual hardware comes from its VMClass and is applied when the VM is created. Editing the class later does not change a VM that exists. To change its firmware, create a new VM.

## What each provider applies

```yaml title="vmclass-secure.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: VMClass
metadata:
  name: secure-medium
  namespace: default
spec:
  cpu: 4
  memory: 8Gi
  firmware: UEFI
  securityProfile:
    secureBoot: true
    tpmEnabled: true
    vtdEnabled: false
  performanceProfile:
    nestedVirtualization: false
```

| VMClass field | vSphere | libvirt/KVM | Proxmox VE |
|---|---|---|---|
| `firmware: UEFI` | [[yes]] | [[yes: Needs OVMF on the host]] | [[no: Set it in the template]] |
| `securityProfile.secureBoot` | [[yes: Forces UEFI]] | [[yes: Needs OVMF with keys]] | [[no]] |
| `securityProfile.tpmEnabled` | [[limits: Not with a `networkRef`]] | [[yes: Needs `swtpm`]] | [[no]] |
| `securityProfile.vtdEnabled` | [[yes]] | [[yes: Emulated Intel IOMMU]] | [[no]] |
| `performanceProfile.nestedVirtualization` | [[yes]] | [[yes: Host CPU passthrough]] | [[no]] |
| `performanceProfile.virtualizationBasedSecurity` | [[yes]] | [[no]] | [[no]] |

- `firmware` defaults to `BIOS`. Write `UEFI`, not `EFI`: the value `EFI` selects BIOS.
- On vSphere a TPM also forces UEFI. The TPM is not added when the first entry of `spec.networks` has a `networkRef`, so use the template's own NIC for such VMs.
- `securityProfile.tpmVersion` and `encryptionPolicy` have no effect.

On Proxmox VE, configure the firmware, the machine type and the CPU type on the template.

## libvirt/KVM: machine type and firmware

A VM with UEFI, secure boot or `vtdEnabled` uses the `q35` machine type. Any other VM uses `pc` with BIOS. The host needs:

- For UEFI: libvirt 7.2 or later and an OVMF package: `ovmf` on Debian and Ubuntu, `edk2-ovmf` on Fedora and RHEL, `qemu-ovmf-x86_64` on SUSE.
- For a TPM: `swtpm`.

Check a host before you rely on it:

```bash title="Terminal (on the libvirt host)"
ls /usr/share/qemu/firmware/
virsh domcapabilities --machine q35 --arch x86_64 | sed -n '/<os /,/<\/os>/p'
```

The output should list `firmware` with the value `efi`, and for secure boot `secure` with the value `yes`. Without matching firmware the create is refused with `Ready=False`, reason `ValidationError`, and is checked again after 30 seconds, then up to every 10 minutes.

Limits to know:

- Secure boot proves only that the boot chain is signed by a key the host's OVMF package trusts. On Ubuntu 24.04 that includes Microsoft's third-party UEFI CA.
- A [snapshot](snapshots.md) with memory of a running UEFI VM is not taken. Disk-only snapshots work, but do not restore UEFI variables such as the boot order.
- On a clustered Provider, every host needs the OVMF package. The scheduler does not check for it.

!!! warning "Check the image before you choose UEFI"
    An image that boots only with BIOS does not start in a class with `firmware: UEFI`. The image needs an EFI system partition and a UEFI boot loader.

## vSphere: firmware and security

vCenter decides how a clone of a template treats the firmware, secure boot, TPM and nested settings that VirtRigaud sends. Check the first VM of a new class in vCenter.

## Nested virtualization

Set `performanceProfile.nestedVirtualization: true` in the VMClass to let its VMs run their own hypervisor. VirtRigaud's tests run no nested guests, so try it on your own hosts first.

=== "vSphere"

    The host needs VT-x or AMD-V enabled, and the VM needs hardware version 9 or later. CPU hot-add cannot be combined with nesting: the provider skips `cpuHotAddEnabled` for a nested class. Memory hot-add is applied.

=== "libvirt/KVM"

    The guest gets the host CPU (`host-passthrough`). Nesting must be on in the host's KVM module:

    ```bash title="Terminal (on the libvirt host)"
    cat /sys/module/kvm_intel/parameters/nested   # Y or 1 (kvm_amd on AMD)
    ```

    Anyone who can edit a VMClass can turn nesting on. Set the module's `nested` parameter to `0` on hosts that must not run nested guests.

=== "Proxmox VE"

    The VMClass setting has no effect. Enable nesting on the host and set the CPU type `host` on the template.

On libvirt, `vtdEnabled: true` adds an emulated IOMMU. The VM's virtio devices do not go through it, so it does not isolate them.

Verify inside a Linux guest:

```bash title="Terminal (in the guest)"
grep -E "(vmx|svm)" /proc/cpuinfo
ls -la /dev/kvm
```

## vSphere hardware version

A vSphere VM has a hardware version (`vmx-N`) that decides which guest features it can use. Set the version for new VMs with a quoted string in the VMClass:

```yaml title="vmclass-hw21.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: VMClass
metadata:
  name: web-tier-hw21
  namespace: default
spec:
  cpu: 4
  memory: 8Gi
  extraConfig:
    vsphere.hardwareVersion: "21"
```

- The version applies at create only. To upgrade an existing VM, take a [snapshot](snapshots.md), power the VM off and use **Upgrade VM Compatibility** in vCenter. A version cannot be lowered.
- If the key is missing or not an integer, vCenter picks the version. vCenter rejects a version the host does not support.
- VirtRigaud does not test whether vCenter applies the version to a clone of a template. Check the first VM in vCenter.
- Other `extraConfig` keys, and every key on libvirt and Proxmox VE, have no effect.

## Next

- [Create a virtual machine](create.md): class, image, network, cloud-init and disks.
- [Power, resize and delete](lifecycle.md): hot-add and what a resize needs on each provider.
- [libvirt/KVM provider](../providers/libvirt.md): host preparation, including the OVMF package.
