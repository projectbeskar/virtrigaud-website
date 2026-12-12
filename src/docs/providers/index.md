---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Connect a provider
description: Connect VirtRigaud to vSphere, libvirt/KVM or Proxmox VE with a Provider resource, check it, and see what each hypervisor supports.
---

# Connect a provider

A Provider tells VirtRigaud how to reach one hypervisor: vCenter, a libvirt/KVM host or a Proxmox VE node. You need one Provider for each vCenter, each libvirt host (or host pool) and each Proxmox VE endpoint. The manager starts a provider pod for each.

The three hypervisors do not support the same things. Compare them in the [capabilities matrix](#capabilities-matrix), and read the page for yours: [vSphere](vsphere.md), [libvirt/KVM](libvirt.md) and [Proxmox VE](proxmox.md).

## What a Provider needs

| `spec.type` | `spec.endpoint` | Secret keys | Runtime image |
|---|---|---|---|
| `vsphere` | `https://vcenter.example.com/sdk` | `username`, `password` | `provider-vsphere` |
| `libvirt` | `qemu+ssh://virtrigaud@libvirt.example.com/system` | `username`, `ssh-privatekey` or `password`, `known_hosts` | `provider-libvirt` |
| `proxmox` | `https://pve.example.com:8006` | `token_id` and `token_secret` | `provider-proxmox` |

The image is `ghcr.io/virtrigaud/virtrigaud/provider-<type>:{{ version }}`. Use the same version as the manager.

The key names are exact, and the Secret must be in the Provider's namespace. Create it from files, so no credential appears in a manifest or in your shell history:

```bash title="Terminal"
kubectl create secret generic vsphere-credentials \
  --namespace virtrigaud-system \
  --from-file=username=./username.txt \
  --from-file=password=./password.txt
```

The Provider names the Secret, the image and the TLS decision:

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

A vSphere Provider and a clustered libvirt Provider always run one replica, whatever `spec.runtime.replicas` says. They are briefly unavailable during each rollout.

### The TLS decision

Every Provider must state whether the manager talks to its pod over mutual TLS. Without a `spec.runtime.service.tls` block no pod starts, and `TLSConfigured` is `False` with reason `TLSBlockMissing`.

| What you set | `TLSConfigured` | Result |
|---|---|---|
| `tls.enabled: true` and `tls.secretRef.name` | `True`, `Enabled` | Mutual TLS. The Secret holds `tls.crt`, `tls.key` and `ca.crt`. |
| `tls.enabled: true`, no `secretRef` | `False`, `SecretRefMissing` | No pod starts. |
| `tls.enabled: false` | `False`, `ExplicitlyDisabled` | Plaintext gRPC inside the cluster. For labs only. |

If the Secret does not exist, the condition still says `Enabled`, but the pod does not start. To create it, see [TLS between manager and providers](../security/tls.md).

Two settings are called `insecureSkipVerify`. `spec.insecureSkipVerify` turns off the certificate check from the provider to vCenter or PVE. `tls.insecureSkipVerify` turns off the check from the manager to the provider pod. Leave both `false` outside a lab.

## Check that it works

```bash title="Terminal"
kubectl get provider -n virtrigaud-system
```

```text title="Output"
NAME           TYPE      ENDPOINT                            HEALTHY   CONNECTED VMS   AGE
vsphere-prod   vsphere   https://vcenter.example.com/sdk     true      0               2m
```

`HEALTHY` is empty when the provider has no ready pod. Read the conditions for the reason:

```bash title="Terminal"
kubectl get provider vsphere-prod -n virtrigaud-system \
  -o jsonpath='{range .status.conditions[*]}{.type}={.status} {.reason}{"\n"}{end}'
```

| Condition | Meaning |
|---|---|
| `TLSConfigured` | The TLS decision above. |
| `ProviderRuntimeReady` | The Deployment has a ready pod. |
| `ProviderAvailable` | The same, with reason `DeploymentNotReady` when there is none. |
| `CapabilitiesReported` | The manager read the provider's capabilities into `status.reportedCapabilities`. |

!!! note "Healthy means the pod runs"
    It does not prove that the credentials work or that the hypervisor is reachable. A wrong password or host key shows up in the provider log, and as `Ready=False` with reason `ProviderError` on the VMs.

```bash title="Terminal"
kubectl logs -n virtrigaud-system deploy/virtrigaud-provider-virtrigaud-system-vsphere-prod
```

The Deployment name is `virtrigaud-provider-<namespace>-<name>`. Each provider page ends with the most likely errors.

## Share a Provider with other namespaces

A VirtualMachine uses the Provider in its own namespace. To use one in another namespace, set `providerRef.namespace` on the VM and `spec.consumerNamespaceSelector` on the Provider. Sharing a Provider shares everything its hypervisor account can read, so share it only with namespaces you trust with that. See [Security model](../security/index.md).

## Capabilities matrix

This is the state in {{ version }}. The provider pages explain the limits. The libvirt column means a single host. For a host pool, see the [clustered table](#clustered).

### VMs

| | vSphere | libvirt / KVM | Proxmox VE |
|---|---|---|---|
| Create from an image | [[yes: Template or OVA]] | [[yes]] | [[yes: Template by VMID]] |
| Power on, off, reboot, graceful shutdown | [[yes]] | [[yes]] | [[yes]] |
| Change CPU and memory while running | [[limits: Hot-add enabled on the VM]] | [[limits: Hot-add set at create]] | [[limits: PVE may keep it pending]] |
| Reports "restart required" | [[no: Refuses instead]] | [[yes]] | [[no: Reports applied]] |
| Cloud-init user-data | [[yes: guestinfo]] | [[yes: NoCloud seed]] | [[limits: NoCloud seed over SSH]] |
| UEFI and secure boot from the VMClass | [[yes]] | [[limits: Host needs OVMF]] | [[no: Template firmware kept]] |
| Virtual hardware version | [[yes]] | [[no]] | [[no]] |
| Console link in `status.consoleURL` | [[yes: Web client]] | [[limits: VNC on the host's loopback]] | [[limits: Web UI link]] |
| Addresses in `status.ips` | [[limits: Needs VMware Tools]] | [[limits: Lease or guest agent]] | [[limits: Needs guest agent]] |
| Adopt existing VMs | [[yes]] | [[yes]] | [[yes]] |

### Disks and storage

| | vSphere | libvirt / KVM | Proxmox VE |
|---|---|---|---|
| Root disk size from the VMClass | [[yes]] | [[yes: Never shrinks]] | [[no: Template size kept]] |
| Extra disks from `spec.disks` | [[limits: Attached at create only]] | [[no: Not attached]] | [[no: Not attached]] |
| Grow a disk while running | [[limits: Extra disks only]] | [[limits: Root disk only]] | [[no: Advertised, not applied]] |
| Choose the storage per VM | [[yes: Datastore or StoragePod]] | [[no: `default` pool only]] | [[no: Template storage]] |
| Choose the disk type | [[limits: Extra disks only]] | [[no: Always qcow2]] | [[no]] |

### Networks

| | vSphere | libvirt / KVM | Proxmox VE |
|---|---|---|---|
| Attach to a network | [[yes: Portgroup]] | [[yes: Network or bridge]] | [[yes: `vmbrN` bridge]] |
| More than one NIC | [[limits: First entry, plus the template's]] | [[yes]] | [[yes]] |
| Static IP from the VM spec | [[limits: Guest must apply it]] | [[no: Use your user-data]] | [[limits: IPv4 only]] |
| VLAN tag | [[no]] | [[no]] | [[yes]] |

### Snapshots and clones

| | vSphere | libvirt / KVM | Proxmox VE |
|---|---|---|---|
| Disk-only snapshot | [[yes]] | [[yes]] | [[yes]] |
| Snapshot with memory | [[yes: VM running]] | [[limits: Running VM, not UEFI]] | [[yes]] |
| Revert | [[yes]] | [[limits: Take it with the VM off]] | [[yes]] |
| Full clone | [[yes: Source may run]] | [[limits: Source must be off]] | [[yes]] |
| Linked clone | [[yes]] | [[no: Refused]] | [[no: Refused]] |

### Images

| | vSphere | libvirt / KVM | Proxmox VE |
|---|---|---|---|
| Existing template | [[yes: By name or path]] | [[no]] | [[yes: By VMID]] |
| Existing image file on the host | [[no]] | [[yes: Allowed directories]] | [[no]] |
| Import from a URL | [[yes: OVA]] | [[yes: Disk image]] | [[no: Refused]] |
| Content library item | [[no: Not deployed]] | [[no]] | [[no]] |

### Migration

| | vSphere | libvirt / KVM | Proxmox VE |
|---|---|---|---|
| Source of a migration | [[yes]] | [[yes]] | [[yes]] |
| Target of a migration | [[yes]] | [[yes]] | [[yes]] |
| Staging on S3 | [[yes]] | [[yes]] | [[yes]] |
| Staging on NFS | [[yes]] | [[yes]] | [[yes]] |
| Staging on a PVC | [[yes]] | [[yes]] | [[no]] |
| Disk formats exported | `vmdk`, `qcow2`, `raw` | `qcow2`, `raw` | `qcow2`, `raw`, `vmdk` |

A migration is a cold disk move. NFS staging between vSphere and Proxmox VE has not been tested. See [Migrate a VM](../migration/index.md).

### Clustered

| | vSphere | libvirt / KVM | Proxmox VE |
|---|---|---|---|
| `topology: cluster` | [[no]] | [[limits: Experimental]] | [[no]] |
| Scheduler picks a host | [[no]] | [[yes]] | [[no]] |
| Image import from a URL | [[no]] | [[no: Single host only]] | [[no]] |
| Disk export | [[no]] | [[limits: S3 and NFS, qcow2]] | [[no]] |
| Migration target | [[no]] | [[limits: S3 and NFS only]] | [[no]] |

Setup and operation are in [Clustered libvirt](../clustered/index.md).

## How the manager uses capabilities

The manager asks each provider what it supports, after a rollout and then every 10 minutes:

```bash title="Terminal"
kubectl get provider vsphere-prod -n virtrigaud-system \
  -o jsonpath='{.status.reportedCapabilities}'
```

If that fails, `CapabilitiesReported` is `False` with reason `CapabilitiesUnavailable`, and the manager keeps the last answer.

Some requests are refused or held when the provider lacks the capability:

- A linked clone fails with reason `LinkedCloneUnsupported`.
- A resize on a clustered Provider is held with reason `ProviderLacksHonestReconfigure`.
- An image import from a URL is held with reason `ProviderLacksArtifactIdentity`.

??? note "Stricter checks with --enforce-provider-capabilities"
    This manager flag is off by default, and the chart has no value for it: add it to the manager's container arguments. It fails these early, instead of on the hypervisor:

    - A VMSnapshot the provider cannot take, with reason `UnsupportedByProvider`.
    - A VMMigration whose source cannot export a disk, or whose target cannot import one.

    A provider that reports no capabilities is still let through.

## Next

- [vSphere](vsphere.md), [libvirt/KVM](libvirt.md) and [Proxmox VE](proxmox.md): privileges, Secret, manifest and limits for each.
- [Prepare a libvirt host](libvirt-host.md): packages, SSH user, pools and the seed directory.
- [Security model](../security/index.md): who may use a Provider, and what its credentials can reach.
