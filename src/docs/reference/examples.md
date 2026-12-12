---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Examples
description: An index of the ready-made VirtRigaud manifests, grouped by task, each checked against the custom resource definitions of this release.
---

# Examples

These manifests are in the `examples/` directory of the [repository](https://github.com/VirtRigaud/virtrigaud/tree/{{ version }}/examples) and on this site. Every `infra.virtrigaud.io` object in them was checked against the CRD schemas that ship with {{ version }}, so none carries an unknown field, a wrong type or an invalid enum value. The checks did not cover webhooks or CEL rules, which your cluster applies when you run the dry run below.

Endpoints, Secret names, datastores, templates and image URLs are placeholders: replace them before you apply anything. Check a file against your cluster with the CRDs installed:

```bash title="Terminal"
kubectl apply --dry-run=server -f examples/vmclass-small.yaml
```

Three things hold for every example:

- A Provider needs a `spec.runtime.service.tls` decision, or it is not deployed. The examples set `tls.enabled: true` and name a Secret with `tls.crt`, `tls.key` and `ca.crt`, which you create first ([TLS between manager and provider](../security/tls.md)).
- Quote `powerState: "On"`. YAML 1.1, which `kubectl` uses, reads a bare `On` as a boolean.
- No example holds a secret value. A comment at the top gives the `kubectl create secret` command that builds each Secret from files ([Credentials](../security/credentials.md)).

Every example uses the same names: Providers `vsphere-prod`, `libvirt-lab` and `pve-lab`, class `web-tier`, image `ubuntu-24` and VM `web-01`. Files that build on another say which one.

## Connect a provider and create a VM

| File | What it shows |
|---|---|
| [provider-libvirt.yaml](../../examples/provider-libvirt.yaml) | A libvirt Provider for one host, over SSH. |
| [provider-vsphere.yaml](../../examples/provider-vsphere.yaml) | A vSphere Provider. The vCenter account needs `VirtualMachine.Config.AdvancedConfig`. |
| [libvirt-complete-example.yaml](../../examples/libvirt-complete-example.yaml) | libvirt from Provider to VM: class, image, network, cloud-init. |
| [complete-example.yaml](../../examples/complete-example.yaml) | The same on vSphere. |
| [proxmox-complete-example.yaml](../../examples/proxmox-complete-example.yaml) | The same on Proxmox VE. |

## Building blocks

| File | What it shows |
|---|---|
| [vmclass-small.yaml](../../examples/vmclass-small.yaml) | A VMClass: CPU, memory, disk defaults, firmware, guest tools. |
| [vmimage-ubuntu.yaml](../../examples/vmimage-ubuntu.yaml) | A VMImage that names a vSphere template. |
| [vmnetwork-app.yaml](../../examples/vmnetwork-app.yaml) | A VMNetworkAttachment for a vSphere port group. |
| [cloud-init-with-metadata.yaml](../../examples/cloud-init-with-metadata.yaml) | Cloud-init `userData` and `metaData`. |
| [vsphere-static-ip.yaml](../../examples/vsphere-static-ip.yaml) | A static IPv4 address on vSphere. The template needs an agent that reads the `guestinfo.network.*` keys. |
| [libvirt-uefi-secureboot.yaml](../../examples/libvirt-uefi-secureboot.yaml) | A libvirt class with UEFI, Secure Boot and a TPM. The host needs an OVMF package. |

## Snapshots, clones and resizing

| File | What it shows |
|---|---|
| [advanced/snapshot-lifecycle.yaml](../../examples/advanced/snapshot-lifecycle.yaml) | Two VMSnapshots with retention. |
| [vmclone-basic.yaml](../../examples/vmclone-basic.yaml) | A full VMClone. |
| [advanced/vm-reconfigure-patch.yaml](../../examples/advanced/vm-reconfigure-patch.yaml) | A resize through `spec.resources`. |

## Share and adopt

| File | What it shows |
|---|---|
| [shared-provider-consumer-namespaces.yaml](../../examples/shared-provider-consumer-namespaces.yaml) | A Provider, class and image shared with other namespaces through `consumerNamespaceSelector`. |
| [vm-adoption-example.yaml](../../examples/vm-adoption-example.yaml) | A Provider that adopts the VMs already on the hypervisor, filtered by name. |

## Migrate a VM

S3 is the path tested for every pair among vSphere, libvirt and Proxmox VE. NFS is tested for every pair except vSphere and Proxmox VE. See [Migrate a VM](../migration/index.md).

| File | What it shows |
|---|---|
| [vmmigration-s3.yaml](../../examples/vmmigration-s3.yaml) | A migration through S3, with the S3 credentials Secret. |
| [vmmigration-nfs.yaml](../../examples/vmmigration-nfs.yaml) | A migration through an NFS export, with the `uid` and `gid` it needs. |

## Clustered libvirt

Experimental. See [Clustered libvirt](../clustered/index.md).

| File | What it shows |
|---|---|
| [provider-libvirt-clustered.yaml](../../examples/provider-libvirt-clustered.yaml) | A libvirt Provider with `topology: cluster`. |
| [hostpool-clustered.yaml](../../examples/hostpool-clustered.yaml) | A HostPool and two Hosts, with the placement labels. |

## Next

- [Resources](resources.md): what each kind is for.
- [Create a VM](../vms/create.md): the fields behind the VM examples.
- [Providers](../providers/index.md): connect your hypervisor.
