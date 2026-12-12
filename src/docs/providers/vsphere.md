---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: vSphere provider
description: Connect VirtRigaud to vCenter, with the exact privileges, Secret keys, images, networks and limits of the vSphere provider.
---

# vSphere provider

The vSphere provider manages VMs in a vCenter cluster. It clones VMs from vSphere templates, and supports linked clones and memory snapshots. Read [Connect a provider](index.md) first for the parts every Provider shares.

## What you need

- vCenter Server 7.0 or later, reachable over HTTPS from the provider pod, with a cluster to place VMs in. A standalone ESXi host does not work: a create needs a cluster and the vCenter clone API.
- A vSphere template to clone from, or an OVA the provider can download. See [Images](#images).
- A dedicated vCenter account with the [privileges](#privileges) below.
- A certificate that the provider pod trusts, or `spec.insecureSkipVerify: true` in a lab.

### Privileges

Grant the account these privileges on the VM folder, cluster, datastores and networks you use:

- **Datastore**: Allocate space, Browse datastore, Low level file operations.
- **Network**: Assign network.
- **Resource**: Assign virtual machine to resource pool.
- **Virtual machine**: the full set, or a subset that covers Inventory, Interaction, Configuration, Provisioning and Snapshot management.
- **Global**: Enable methods, Disable methods, Licenses.

Two privileges are easy to leave out of a tailored subset, and both are required:

| Privilege | Where | Without it |
|---|---|---|
| Advanced configuration, `VirtualMachine.Config.AdvancedConfig` | The VM folder and the cluster's resource pool, and VMs you adopt | Every create and clone fails with a vCenter permission error. The provider writes its owner stamp and the cloud-init data as ExtraConfig. |
| Read, `System.Read` | The vCenter root folder, propagated, and every datastore, with no "No access" below it | Disk checks fail with `VM_DISK_CHECK_FAILED` and are retried. The provider does not attach, reuse or delete a disk it cannot prove is unused. |

## Credentials Secret

The provider reads two keys, as files:

| Key | Content |
|---|---|
| `username` | The vCenter principal, such as `virtrigaud@vsphere.local`. Not a bare user name. |
| `password` | Its password. |

```bash title="Terminal"
kubectl create secret generic vsphere-credentials \
  --namespace virtrigaud-system \
  --from-file=username=./username.txt \
  --from-file=password=./password.txt
```

## Provider manifest

```yaml title="provider.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: Provider
metadata:
  name: vsphere-prod
  namespace: virtrigaud-system
spec:
  type: vsphere
  endpoint: https://vcenter.example.com/sdk
  credentialSecretRef:
    name: vsphere-credentials
  insecureSkipVerify: false
  defaults:
    cluster: Compute-Cluster
    folder: /vm/applications
    storagePod: DatastoreCluster-SSD
  runtime:
    mode: Remote
    image: ghcr.io/virtrigaud/virtrigaud/provider-vsphere:{{ version }}
    service:
      port: 9443
      tls:
        enabled: true
        secretRef:
          name: provider-vsphere-tls
```

The endpoint ends in `/sdk`. For several vCenters, create one Provider and one Secret for each.

`spec.defaults` holds the fallbacks for a VM that sets no `spec.placement`:

- `cluster`, `datastore`, `storagePod` and `folder` are applied. VMs go in the cluster's root resource pool. `folder` is also where prepared templates are imported.
- `resourcePool` and `network` have no effect. Neither do `resourcePool` and `host` in a VM's `spec.placement`.
- A VMClone reads only `cluster`, `datastore` and `folder`. Set `datastore` too if you clone VMs.

## Images

A VMImage points at a real vSphere template, or at an OVA to import:

```yaml title="vmimage.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: VMImage
metadata:
  name: ubuntu-24
spec:
  source:
    vsphere:
      templateName: ubuntu-24.04-template
```

- `templateName` must name an object that is marked as a template. A regular VM, powered on or off, is never a clone source: the VMImage fails with `ValidationError`. Convert it with `govc vm.markastemplate`.
- A bare name is looked up in the Provider's default datacenter. If two templates share a name, use the inventory path, such as `/DC1/vm/templates/ubuntu-24.04`.
- Names that look like a vCenter object id (`vm-` and digits), or that contain `/`, `\`, `%` or `:`, are refused for VMs. In `templateName`, `/` separates the folders of a path.
- `source.vsphere.ovaURL` imports an OVA as a stamped template named `<namespace>.<name>_<16 hex>` in the import folder. An object at that name with another stamp is a `Conflict`. It is never used, replaced or deleted.
- A content library item is only checked for existence, never deployed.

??? note "Limits on the OVA download"
    - Loopback, link-local (cloud metadata included), unspecified and multicast addresses are refused after DNS resolution. Private ranges are allowed.
    - At most 3 redirects, and never from `https` to `http`.
    - At most 256 GiB. Change it with `VIRTRIGAUD_VSPHERE_IMAGE_MAX_DOWNLOAD_GIB` in `spec.runtime.env`.
    - A body slower than 64 KiB in 60 seconds is abandoned.
    - `HTTP_PROXY` is ignored. Set `VIRTRIGAUD_VSPHERE_IMAGE_PROXY` to use a proxy.
    - Keep credentials out of `ovaURL`.

!!! warning "Give each tenant's Provider its own import folder"
    vCenter folder permissions propagate. Anyone who can create, rename or mark VMs as templates in the import folder can plant a template that a later create reuses. Scope the Provider's vCenter account to its own folder, and allow no one else to write there.

## Networks

A VMNetworkAttachment names a portgroup, standard or distributed:

```yaml title="vmnetworkattachment.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: VMNetworkAttachment
metadata:
  name: app-network
spec:
  network:
    vsphere:
      portgroup: VM Network
```

The provider reads only the first entry of `spec.networks`:

- Its `networkRef` **adds** one `vmxnet3` NIC on that portgroup. The template's own NICs stay, on their own portgroups. To avoid a second NIC, use a template without one, or leave `networkRef` out and use the template's NIC.
- Its `ipAddress`, `prefix`, `gateway` and `dns` are published to the guest, not applied. The provider writes `guestinfo.network.ip`, `.prefix`, `.gateway` and `.dns`, and the template needs a boot-time agent that reads them.
- The attachment's `vlan` block and `adapterType` are ignored. Set VLANs on the portgroup.

??? note "A guest helper that applies the guestinfo address"
    Bake this into the template, with `open-vm-tools` installed, and enable it as a oneshot unit that runs before networking:

    ```bash title="apply-guestinfo-network.sh"
    #!/usr/bin/env bash
    set -euo pipefail
    get() { vmware-rpctool "info-get guestinfo.network.$1" 2>/dev/null || true; }
    IP=$(get ip); PREFIX=$(get prefix); GW=$(get gateway); DNS=$(get dns)
    [ -n "$IP" ] || exit 0
    IFACE=$(ls /sys/class/net | grep -E '^(en|eth)' | head -n1)
    cat > /etc/netplan/90-guestinfo.yaml <<EOF
    network:
      version: 2
      ethernets:
        ${IFACE}:
          dhcp4: false
          addresses: [${IP}/${PREFIX:-24}]
          routes:
            - to: default
              via: ${GW}
          nameservers:
            addresses: [${DNS}]
    EOF
    netplan apply
    ```

Cloud-init data goes in through `guestinfo.userdata` and `guestinfo.metadata`, so the guest needs a cloud-init with the VMware datasource. `status.ips` comes from VMware Tools. A guest without Tools shows no address.

## Storage and disks

The provider picks the datastore by the first rule that applies:

| Order | Source |
|---|---|
| 1 | `spec.placement.datastore` on the VirtualMachine |
| 2 | `spec.placement.storagePod` |
| 3 | `spec.defaults.storagePod` on the Provider |
| 4 | `spec.defaults.datastore` on the Provider |

For a StoragePod (datastore cluster), the provider picks the member with the most free space. Storage DRS does not have to be on.

The root disk is created at the VMClass `diskDefaults.size` and is not resized later. `spec.disks` entries are attached when the VM is created:

```yaml title="disk.yaml"
disks:
  - name: data
    sizeGiB: 500
    type: thin
```

- `type` is `thin`, `thick` or `eagerzeroedthick`.
- Every disk goes on the template's controller at SCSI bus 0, which holds 15 disks, the root disk included. A template without one cannot take extra disks.
- The `scsi` block of a disk is accepted but has no effect.
- An entry you add after create is not attached, and no condition or event says so.

A running VM takes a CPU or memory change only if hot-add is on. Set `performanceProfile.cpuHotAddEnabled` and `memoryHotAddEnabled` on the VMClass before you create the VM. Otherwise the change waits for a power-off: see [Resize](../vms/lifecycle.md#resize-cpu-memory-and-disk).

## What it does not do

- A disk on a shared SCSI bus or with multi-writer sharing grows only while the VM is off. A disk behind snapshots, a linked clone or a physical-mode RDM cannot grow.
- Snapshots request no quiesce. A snapshot with memory needs the VM powered on.
- A VMClone applies only the hostname and domain of its customization. The clone boots with the source's user-data, secrets included, so treat `create` on `vmclones` as read access to the source VM. See [Clone a VM](../vms/clones.md).
- A vTPM (`tpmEnabled`) is not added to a VM whose first network has a `networkRef`.
- `supportsHonestReconfigure` is false. A grown `spec.disks` entry that the provider finds no disk for is left alone, while the call succeeds.

## Errors and fixes

| What you see | Why | What to do |
|---|---|---|
| `Ready=False`, reason `ProviderConflict` on create | A VM with that name exists in the target folder, and it is not stamped with this VirtualMachine's UID | Adopt it, or rename one of them. The provider never binds to a VM it cannot prove it created. |
| Create fails with a vCenter permission error | `VirtualMachine.Config.AdvancedConfig` is missing | Grant it. See [Privileges](#privileges). |
| `ValidationError` on a VMImage or VirtualMachine | `templateName` is a regular VM, or a name looks like `vm-<digits>` | Run `govc vm.markastemplate`, or rename. |
| `Ready=False`, reason `VMIsImageArtifact` on delete | The object is a template or a prepared image | Detach the VirtualMachine with the annotation `virtrigaud.io/orphan-on-delete: "true"`. The template is never destroyed. |
| `Reconfiguring=False`, reason `ResizePendingPowerOff` | The VM is running and vCenter cannot apply the change (no hot-add, or the memory limit) | Set `spec.powerState: "Off"`, wait, then power on. |
| `VM_DISK_CHECK_FAILED` | The account lacks `System.Read` on the root folder or a datastore | Grant it, propagated. The call is retried. |
| `Login failed: incorrect user name or password` | The `username` is a bare name, or the account is locked | Use the full principal, such as `user@vsphere.local`. |
| `NotAuthenticated` on every call after a vCenter outage | The provider's session lapsed | Wait about 5 minutes: the provider logs in again by itself. If it does not, restart its pod. |
| Template not found | The name matches no template in the default datacenter | List them with `govc ls /Datacenter/vm/templates/`, or use the inventory path. |
| Metric `virtrigaud_circuit_breaker_state{provider_type="vsphere"}` is `2` | The circuit breaker is open after repeated failures | Fix the cause: credentials, certificate or network to vCenter. Do not restart the manager. |

## Next

- [Create a VM](../vms/create.md): VMClass, VMImage, networks and cloud-init.
- [Take and revert snapshots](../vms/snapshots.md): memory snapshots and revert on vSphere.
- [Migrate a VM](../migration/index.md): vSphere as source or target.
