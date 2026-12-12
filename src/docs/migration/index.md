---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Migrate a VM between providers
description: Move a VM from libvirt to vSphere, or between any two providers, with a VMMigration that copies the primary disk through S3 or NFS.
---

# Migrate a VM between providers

A `VMMigration` copies the primary disk of a VM from one Provider to another through a staging store, then creates a new `VirtualMachine` on the target that boots from the copy. This page moves a VM from libvirt to vSphere. Other pairs of vSphere, libvirt/KVM and Proxmox VE differ only in the Provider names.

This is not live migration: plan for the guest to be down while it runs. Only the **primary disk** is copied. Additional disks are not moved.

## Requirements

- The source `VirtualMachine` and both Providers are `Ready`.
- A staging store that both providers reach: an S3 bucket or an NFS export. See [Staging storage](storage.md).
- A `VMClass` in the migration's namespace and, for a vSphere target, a `VMNetworkAttachment`. Without one the VM has no NIC.
- No other `VirtualMachine` with the target's name. A migration refuses to adopt one.
- Time. Each export and each import call has a 30-minute deadline, and a disk that needs longer does not complete. Test with a disk of realistic size.

!!! warning "Plan for the guest's network"
    A migration copies the disk, not the NIC. On a vSphere or Proxmox VE target, a Linux guest whose netplan matches the NIC by MAC address (Ubuntu cloud images do) can boot with no network. Before you migrate, make the guest match its NIC by name or driver.

    On a libvirt target the guest gets a new cloud-init identity: instance ID, hostname and SSH host keys.

<div class="steps" markdown>

### Create the staging credentials

Put the S3 access key and secret key in two files. Create the Secret **in the migration's namespace**.

```bash title="Terminal"
kubectl create secret generic s3-migration-credentials -n default \
  --from-file=accessKeyID=./access-key-id \
  --from-file=secretAccessKey=./secret-access-key
```

### Write the manifest

```yaml title="app-01-to-vsphere.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: VMMigration
metadata:
  name: app-01-to-vsphere
  namespace: default
spec:
  source:
    vmRef:
      name: app-01                # on libvirt-lab
    createSnapshot: false
    powerOffBeforeMigration: true
    deleteAfterMigration: false   # keep the source as a way back
  target:
    name: app-01-vsphere
    providerRef:
      name: vsphere-prod
      namespace: virtrigaud-system
    classRef:
      name: web-tier
    networks:
      - name: primary
        networkRef:
          name: corp-net
    powerOn: false
  storage:
    type: s3
    s3:
      bucket: virtrigaud
      endpoint: https://s3.example.com   # omit for AWS S3
      region: us-east-1
      usePathStyle: true                 # true for MinIO and Ceph
      credentialsSecretRef:
        name: s3-migration-credentials
  options:
    retryPolicy: {}
```

- `powerOffBeforeMigration: true` powers the source off and waits up to 10 minutes. A vSphere source needs it, because the disk of a running VM is locked.
- `retryPolicy: {}` turns on retries with the defaults. Without it a failure is final.
- A Provider in another namespace must allow yours through `spec.consumerNamespaceSelector`.

### Apply it and watch the phases

```bash title="Terminal"
kubectl apply -f app-01-to-vsphere.yaml
kubectl get vmmigration app-01-to-vsphere -w
```

| Phase | What happens |
|---|---|
| `Pending`, `Validating` | Providers, grants, target name and storage are checked. Then the source is powered off, if you asked. |
| `Snapshotting` | Only when `createSnapshot` is true. |
| `Exporting` | The source provider writes the disk to the staging store. |
| `Importing` | The target provider checks the image, converts it with `qemu-img` and lands the disk. |
| `Creating`, `Validating-Target` | The target `VirtualMachine` is created and must become `Ready`. |
| `Ready` | Done. |

The export and the import are single calls: a large disk shows `Exporting` or `Importing` for a long time, and the `Progress` column stays empty. The conditions give the detail:

```bash title="Terminal"
kubectl get vmmigration app-01-to-vsphere \
  -o jsonpath='{range .status.conditions[*]}{.type}={.status}/{.reason}{"\n"}{end}'
```

### Check the result and start the target

The target is created powered off unless you set `powerOn: true`.

```bash title="Terminal"
kubectl get virtualmachine app-01-vsphere
kubectl patch virtualmachine app-01-vsphere --type=merge -p '{"spec":{"powerState":"On"}}'
```

</div>

## What happens to the source

| Setting | Result |
|---|---|
| `deleteAfterMigration: false` (default) | The source VM stays. Use it as the rollback. |
| `deleteAfterMigration: true` | After `Ready` the source `VirtualMachine` and its hypervisor VM are deleted. It never runs for a failed migration. With `powerOn: false` the workload runs nowhere until you start the target. |
| `powerOffBeforeMigration: true` | The source is powered off and stays off. The migration never powers it back on. |

Deleting a `Ready` migration leaves the target VM and its disk. Staged copies and any snapshot the migration took are removed at `Ready`. See [cleanup](reference.md#cleanup).

## When it fails

Without a `retryPolicy` the migration stays `Failed`. With the default policy it starts again after 5, 10 and 20 minutes, then stays `Failed`. To try again after that, fix the cause and create a new migration.

To give up, delete the `VMMigration`. That removes the staged disk, the snapshot it took and a landed disk that no VM uses.

!!! warning "Deleting a failed migration deletes its target VM"
    If the migration already created the target `VirtualMachine` but never reached `Ready`, deleting the `VMMigration` deletes that VM too.

A hold or an unknown outcome is not a failure. See [recover a stuck migration](reference.md#recover-a-stuck-or-failed-migration).

## What was tested

"Lab-tested" means the migration reached `Ready` on real hypervisors: vCenter, libvirt/KVM and a single-node Proxmox VE. Other pairs have automated tests only.

| Staging | Lab-tested on the current code | Lab-tested on earlier code only |
|---|---|---|
| `s3` | libvirt to vSphere; vSphere and Proxmox VE both ways; libvirt and Proxmox VE both ways | vSphere to libvirt |
| `nfs` | libvirt to Proxmox VE; Proxmox VE to libvirt | libvirt to libvirt; libvirt to vSphere; vSphere to libvirt |
| `pvc` | vSphere to libvirt | |

Clustered libvirt (experimental) was run with `s3` and `nfs` as a target, and with `s3` as a source to Proxmox VE. See [Migrate into a clustered Provider](../clustered/migrate.md).

Never run: between vSphere and Proxmox VE over `nfs`, with a Proxmox VE cluster of more than one node, and between two Kubernetes clusters.

## Next

- [Staging storage](storage.md): S3, NFS and PVC settings and their security limits.
- [Migration reference](reference.md): options, conditions, cleanup and recovery.
- [Migrate into a clustered Provider](../clustered/migrate.md): the experimental clustered target.
