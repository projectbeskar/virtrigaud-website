---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Clustered libvirt
description: Put one libvirt Provider in front of several KVM hosts, register them as Host objects, and let VirtRigaud choose a host for each VM. Experimental.
---

# Clustered libvirt

A clustered libvirt Provider puts one `Provider` in front of several KVM hosts. You register each hypervisor as a `Host` and group them in a `HostPool`. VirtRigaud chooses a host for each new `VirtualMachine` and sends every later call for that VM to the same host.

!!! warning "Clustered libvirt is experimental"
    Field names, condition reasons and behaviour can still change. It is tested on a small number of hosts, and several paths have automated tests only.

    **There is no automatic failover.** VirtRigaud reports a failed host and does not restart its VMs elsewhere, because without fencing that risks two running copies of one disk.

Nothing here affects single-host Providers (`topology: single`, the default).

## How it fits together

| Object | Role |
|---|---|
| `Provider` with `spec.topology: cluster` | One provider pod for all hosts. `spec.type` must be `libvirt`. It reaches each host over SSH. |
| `Host` (`hvh`) | One hypervisor: endpoint, credentials, labels and the `schedulable` flag. The manager fills `status` with health and capacity. |
| `HostPool` (`hp`) | `strategy` (`Spread`, the default, or `BinPack`) and `overcommit`. Exactly one per Provider. |
| `VMPlacementPolicy` (`vmpp`) | Optional per-VM rules. See [Placement](placement.md). |

What differs from a single-host Provider:

- `spec.topology` is immutable. To change it, create a new Provider.
- The Provider always runs one replica with the `Recreate` strategy, so every rollout is a short outage. VM reconciles fail and retry meanwhile.
- `spec.endpoint` is required by the schema and not used. Each host's endpoint is on its `Host`.
- Only the optional webhook (`webhooks.enabled`, off by default) rejects `topology: cluster` on a vSphere or Proxmox VE Provider.
- In a `HostPool`, `storagePools`, `networks` and `migration` are accepted and ignored.

### One namespace

The Provider, its `HostPool`, every `Host` and their credential Secrets live in **the Provider's namespace**. A `Host` created anywhere else is ignored. A Secret in another namespace is not read, and the Provider reports `HostCredentialsReady=False/CredentialRefNamespaceRejected`.

### Host endpoints and credentials

`Host.spec.endpoint` is `qemu+ssh://[user@]host[:port]/system` (or `/session`). Put the SSH user in the endpoint: the Secret's `username` key is not used for clustered hosts. `grpc://` passes the schema but does not work.

Each host uses its own `credentialSecretRef`, or else the Provider's, with these keys:

| Key | Notes |
|---|---|
| `ssh-privatekey` | Required. |
| `known_hosts` | The provider refuses to connect to a host with no matching entry. One Secret can hold the lines for every host. |

A host with a missing credential is left out, and the others keep working. The Provider shows `HostCredentialsReady=False/CredentialsUnresolved` and the event `HostCredentialsUnresolved`. A bad endpoint gives the event `HostInventoryEntrySkipped`.

!!! danger "The `<provider>-hosts` Secret holds the SSH private keys"
    The manager writes this Secret in the Provider's namespace and mounts it in the provider pod. Restrict `get` and `list` on Secrets in that namespace.

A change to a `Host`, `HostPool` or Provider takes effect at once. New **content** in a credential Secret is picked up within about 60 seconds, plus the kubelet's volume sync. To start it now, touch the Host:

```bash title="Terminal"
kubectl annotate hosts.infra.virtrigaud.io <name> -n virtrigaud-system \
  rotated-at="$(date +%s)" --overwrite
```

## Set up a cluster

First [prepare each libvirt host](../providers/libvirt-host.md) and meet the [host prerequisites](#host-prerequisites).

<div class="steps" markdown>

### Create the credentials

```bash title="Terminal"
ssh-keyscan -H host-a.example.com host-b.example.com > known_hosts
kubectl create secret generic libvirt-lab-creds -n virtrigaud-system \
  --from-file=ssh-privatekey=./id_ed25519 \
  --from-file=known_hosts=./known_hosts
```

### Create the Provider

The TLS Secret is the one a single-host Provider uses. See [TLS](../security/tls.md).

```yaml title="provider.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: Provider
metadata:
  name: libvirt-lab
  namespace: virtrigaud-system
spec:
  type: libvirt
  topology: cluster
  endpoint: qemu+ssh://virtrigaud@placeholder.example.com/system   # required, not used
  credentialSecretRef:
    name: libvirt-lab-creds
  runtime:
    mode: Remote
    image: "ghcr.io/virtrigaud/virtrigaud/provider-libvirt:{{ version }}"
    service:
      port: 9443
      tls:
        enabled: true
        secretRef:
          name: libvirt-lab-tls
```

### Create the pool and the hosts

```yaml title="pool-and-hosts.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: HostPool
metadata:
  name: pool-a
  namespace: virtrigaud-system
spec:
  providerRef:
    name: libvirt-lab
  strategy: Spread
  overcommit:
    cpu: "2.0"
    memory: "1.0"
---
apiVersion: infra.virtrigaud.io/v1beta1
kind: Host
metadata:
  name: host-a
  namespace: virtrigaud-system
spec:
  providerRef:
    name: libvirt-lab
  poolRef:
    name: pool-a
  endpoint: qemu+ssh://virtrigaud@host-a.example.com/system
  labels:
    net.virtrigaud.io/default: "true"
  schedulable: true
---
apiVersion: infra.virtrigaud.io/v1beta1
kind: Host
metadata:
  name: host-b
  namespace: virtrigaud-system
spec:
  providerRef:
    name: libvirt-lab
  poolRef:
    name: pool-a
  endpoint: qemu+ssh://virtrigaud@host-b.example.com/system
  labels:
    net.virtrigaud.io/default: "true"
  schedulable: true
```

The `Host` name is the host ID the scheduler uses.

### Check that the manager sees the hosts

```bash title="Terminal"
kubectl get provider libvirt-lab -n virtrigaud-system
kubectl get hosts,hostpools -n virtrigaud-system
```

Within about a minute each host shows `HEALTH` `Ready`, and the pool's `SCHEDULABLE` equals the number of uncordoned hosts. For a host that stays `Unknown` or `NotReady`, see [troubleshooting](operate.md#troubleshooting).

### Create a VM

Create a class, an image, a network attachment whose `networkName` matches the Host label, and the VM, as in [Create a VM](../vms/create.md). Then check which host it got:

```bash title="Terminal"
kubectl get virtualmachine web-01 -n virtrigaud-system \
  -o jsonpath='{.status.placement.host}{"  "}{range .status.conditions[?(@.type=="Placed")]}{.status}/{.reason}{end}{"\n"}'
```

```text title="Output"
host-a  True/Bound
```

</div>

## First VM checklist

If the first VM stays `Placed=False/Unschedulable`, check these in order:

1. The `Host` names the right Provider and pool, in the Provider's namespace.
2. `status.health` is `Ready` and `spec.schedulable` is `true`.
3. `Host.spec.labels` has `net.virtrigaud.io/<network>: "true"` for every network the VM uses. `<network>` is the attachment's `spec.network.libvirt.networkName`, or `bridge.name` when that is empty. This is the most common cause.
4. The host has free capacity for the `VMClass`, after the overcommit ratio.
5. If the VM has `spec.placementRef`, at least one host satisfies its hard rules.

!!! warning "Patch the Host spec, not its Kubernetes labels"
    `kubectl label host` sets `metadata.labels`, which the scheduler never reads. The value must be the string `"true"`.

    ```bash title="Terminal"
    kubectl patch hosts.infra.virtrigaud.io host-a -n virtrigaud-system \
      --type merge -p '{"spec":{"labels":{"net.virtrigaud.io/default":"true"}}}'
    ```

## Host prerequisites

In addition to [Prepare a libvirt host](../providers/libvirt-host.md), every host needs:

- **The `default` storage pool at `/var/lib/libvirt/images`.** If there is none, the provider creates it on the first create. With a `default` pool at another directory, creates on that host fail with `InvalidSpec`. A host whose pool is missing, inactive or elsewhere reports `allocatableStorageBytes: 0`.
- **The cloud-init seed directory**, `/var/lib/libvirt/virtrigaud-seeds`, owned by the SSH user, mode `0711`, on a local filesystem. Without it every create fails with `refusing to stage cloud-init data`.
- **`flock`, `timeout` and `qemu-img`.** Clones, exports and imports fail without them.
- **The base image**, on every host that can be chosen. The scheduler does not check for it, and the create fails on a host that lacks the file.
- **Network access to the NFS server** (TCP 2049, and 111 for NFSv3) if you migrate over `nfs`.

Put each hypervisor behind one Provider only. Never register it in two clustered Providers, or in a clustered and a single-host one.

### Shared storage

You can mount shared storage at `/var/lib/libvirt/images`, at the same path on every host.

- Use it on the hosts of **one** clustered Provider only. See [the disk guard](operate.md#shared-storage-the-disk-guard).
- NFS needs locking: NFSv4, or NFSv3 with `lockd` and `statd`.
- Keep the image catalog (`VIRTRIGAUD_LIBVIRT_IMAGE_DIRS` in `spec.runtime.env`) in another directory, or any tenant can name pool files as a base image.

## What is supported

| Operation | Clustered libvirt |
|---|---|
| Create, describe, power, reconfigure, delete | [[yes: Routed to the VM's host and owner-checked]] |
| Snapshot create, delete, revert (memory snapshots included) | [[yes: Routed and owner-checked]] |
| Clone | [[limits: Full clones only, on the source's host, source powered off]] |
| Disk export as a migration source | [[limits: S3 and NFS only]] |
| List and adopt existing domains | [[limits: Only unstamped domains are adopted]] |
| Migration into a clustered Provider | [[limits: Experimental, S3 and NFS only]] |
| Image preparation | [[no: The VM is created from the image on the host]] |
| Host-to-host migration, moving a placed VM | [[no: Not implemented]] |
| Automatic restart on another host | [[no: Not implemented]] |
| More than one `HostPool` per Provider | [[no: Exactly one]] |
| Per-tenant quota | [[no: Hosts fill first come, first served]] |
| Storage-pool aware placement | [[no: Labels are accepted and not enforced]] |

Use a Kubernetes `ResourceQuota` such as `count/virtualmachines.infra.virtrigaud.io`, or separate Providers and pools, to limit tenants.

## VMs in other namespaces

A VM in another namespace can use the Provider if the Provider's `spec.consumerNamespaceSelector` selects that namespace. See [share a Provider](../security/index.md#share-a-provider-vmclass-or-vmimage). Such a VM can be detached or force-deleted only if the Provider carries `infra.virtrigaud.io/allow-consumer-orphan-on-delete: "true"`. See [detach a VM](operate.md#detach-a-vm).

## Next

- [Placement](placement.md): how a host is chosen and what to do when none fits.
- [Operate a cluster](operate.md): host failure, cordon, backup, restore and re-attach.
- [Migrate into a clustered Provider](migrate.md): bring a VM from another hypervisor.
