---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Proxmox VE provider
description: Connect VirtRigaud to Proxmox VE with an API token, the privileges and SSH access it needs, and the images, networks and limits of the Proxmox provider.
---

# Proxmox VE provider

The Proxmox provider manages VMs through the Proxmox VE REST API. It also uses SSH to the PVE node, to build the cloud-init seed of VMs with user-data and to move disks for a migration. Read [Connect a provider](index.md) first for the parts every Provider shares.

This provider has had the least production use of the three. It was tested against a single PVE 9.2 node, not a multi-node cluster.

## What you need

- Proxmox VE 7.0 or later, reachable from the provider pod on port 8006.
- An API token. VirtRigaud does not log in with a user name and password.
- Storage and bridges set up on the node. The provider creates neither.
- A template to clone VMs from. See [Images](#images).
- For VMs with `spec.userData`, and for migration: SSH to the node as `root`, with `genisoimage` and `flock` on the node. A stock PVE node has both.

### Privileges

There is no complete tested PVE role. Rows marked *PVE docs* come from Proxmox's documentation, not from the project's tests, so try them with a restricted token first.

| Privilege | Needed for | Source |
|---|---|---|
| `VM.Allocate`, `VM.Clone` | Create, clone and destroy VMs | PVE docs |
| `VM.Audit` | Read the VM config, owner checks included | PVE docs |
| `VM.PowerMgmt` | Start, stop, shut down and reboot | PVE docs |
| `VM.Config.CPU`, `VM.Config.Memory` | Size a VM at create and resize | PVE docs |
| `VM.Config.Options` | The owner stamp in the VM's Notes, and the boot order | VirtRigaud |
| `VM.Config.Network` | The NICs of a new VM or a clone | VirtRigaud |
| `VM.Config.Cloudinit` | The IP settings of a VM without a seed | VirtRigaud |
| `SDN.Use` on `/sdn/zones/<zone>/<bridge>`, and `/<bridge>/<tag>` for a VLAN | Every bridge a VM uses, for a token that is not root. A plain bridge such as `vmbr0` is in the zone `localnetwork`. | VirtRigaud |
| `VM.Config.Disk`, `Datastore.AllocateSpace`, `Datastore.Audit` | Disks on the target storage | PVE docs |
| `VM.Snapshot`, `VM.Snapshot.Rollback` | Snapshots and revert | PVE docs |
| `VM.Monitor`, or `VM.GuestAgent.Audit` on PVE 9 | Guest-agent queries for `status.ips` | PVE docs |

!!! warning "Treat `VM.Config.Options` and `VM.Allocate` as the ownership boundary"
    The owner stamp is a line in the VM's Notes. Anyone with `VM.Config.Options` can rewrite it, and anyone with `VM.Allocate` can create a VM that a VirtualMachine may treat as its own. Give both only to the Provider's token and your administrators. Check grants inherited from `/vms` or `/` too.

## Credentials Secret

The provider reads these keys as files:

| Key | Content |
|---|---|
| `token_id`, `token_secret` | An API token, such as `virtrigaud@pve!vrtg-token` and its secret. |
| `ssh_user` | `root`, the default. Another user fails at the seed step. |
| `ssh_privatekey` or `ssh_password` | SSH credentials for the node. If both are set, the password is used. |
| `known_hosts` | The node's pinned SSH host key. |

The `ssh_*` keys and `known_hosts` are needed only for user-data and migration.

Create the token on a PVE node. With `--privsep 1` a token holds only the permissions that both the user and the token have, so grant the role to both:

```bash title="PVE node"
pveum user add virtrigaud@pve --comment "VirtRigaud"
pveum user token add virtrigaud@pve vrtg-token --privsep 1
pveum acl modify / --users virtrigaud@pve --roles PVEVMAdmin
pveum acl modify / --tokens 'virtrigaud@pve!vrtg-token' --roles PVEVMAdmin
pveum acl modify /sdn/zones/localnetwork --users virtrigaud@pve --roles PVESDNUser
pveum acl modify /sdn/zones/localnetwork --tokens 'virtrigaud@pve!vrtg-token' --roles PVESDNUser
pveum acl modify /storage/local-lvm --users virtrigaud@pve --roles PVEDatastoreUser
pveum acl modify /storage/local-lvm --tokens 'virtrigaud@pve!vrtg-token' --roles PVEDatastoreUser
```

`PVEVMAdmin` covers neither bridges nor storage, so the last four lines add them. Repeat the storage lines for each storage you use.

Give each Proxmox Provider its own token. Providers that share one hold each other's creates while a clone runs.

Build the Secret from files:

```bash title="Terminal"
ssh-keyscan -H pve.example.com > known_hosts
kubectl create secret generic proxmox-credentials \
  --namespace virtrigaud-system \
  --from-file=token_id=./token_id.txt \
  --from-file=token_secret=./token_secret.txt \
  --from-literal=ssh_user=root \
  --from-file=ssh_privatekey=./pve_ssh_key \
  --from-file=known_hosts=./known_hosts
```

!!! danger "The SSH credential is root on the node"
    SSH commands run as `root@pam`, outside the token's permissions. Restrict who can read the Secret, and use a key that only this provider uses. Restart the provider after you change the Secret.

Compare the scanned host key with the one on the node before you trust it. SSH host-key checking is on, with no trust on first use. `PROXMOX_INSECURE_SKIP_HOST_KEY_VERIFICATION=true` in `spec.runtime.env` turns it off, which is not recommended.

## Provider manifest

```yaml title="provider.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: Provider
metadata:
  name: pve-lab
  namespace: virtrigaud-system
spec:
  type: proxmox
  endpoint: https://pve.example.com:8006
  credentialSecretRef:
    name: proxmox-credentials
  insecureSkipVerify: false
  runtime:
    mode: Remote
    image: ghcr.io/virtrigaud/virtrigaud/provider-proxmox:{{ version }}
    service:
      port: 9443
      tls:
        enabled: true
        secretRef:
          name: provider-proxmox-tls
    env:
      - name: PROVIDER_NODE_SELECTOR
        value: pve-node-1
      - name: PVE_DEFAULT_STORAGE
        value: local-lvm
```

The provider reaches the node over SSH at the endpoint's host. If the pod cannot resolve that name, use the node's IP address.

**One default node.** New VMs, clones and snapshots go to one node: the first entry of `PROVIDER_NODE_SELECTOR`, or the alphabetically first node when it is unset.

- The template must be on that node, or a create fails with `template N not found on node`.
- In a cluster, set the selector to the node that SSH reaches. A create with user-data that would land on another node is refused with `InvalidSpec`.
- For VMs with user-data, the endpoint cannot be a load balancer in front of several nodes.

`PVE_DEFAULT_STORAGE` (or `PROVIDER_DEFAULT_STORAGE`) names the storage for the seed and for migrated disks.

## Images

A Proxmox VM is a full clone of an existing PVE template, named by VMID:

```yaml title="vmimage.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: VMImage
metadata:
  name: ubuntu-24
spec:
  source:
    proxmox:
      templateID: 9000
```

- `templateID` is the only reference to use. A `templateName` works only when it holds a numeric VMID.
- `node`, `storage`, `format` and `fullClone` have no effect. Every clone is full.
- There is no URL import. A VMImage with `source.http` goes to `Failed` with reason `InvalidSource`. Import the cloud image into a VM on the node (`qm importdisk`), then convert it with `qm template <vmid>`.
- Give the template an explicit boot disk: `qm set <vmid> --boot order=scsi0`.
- A template reference can reach every template the Provider's PVE account can read. Give each tenant its own templates, or a PVE pool that only its Provider's account can read.

## Networks

The bridge, model and VLAN come from the `proxmox` block of the attachment. The static address, gateway and DNS come from the entry on the VirtualMachine:

```yaml title="vmnetworkattachment.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: VMNetworkAttachment
metadata:
  name: dmz-vlan100
spec:
  network:
    proxmox:
      bridge: vmbr1
      vlanTag: 100
      model: virtio
```

```yaml title="virtualmachine.yaml (excerpt)"
spec:
  networks:
    - name: dmz
      networkRef:
        name: dmz-vlan100
      ipAddress: 192.0.2.50
      prefix: 24
      gateway: 192.0.2.1
      dns: 192.0.2.53
```

- **A clone of a template** keeps the template's NICs, each with a new MAC. An entry changes the bridge, model or VLAN of the NIC at the same index. The attachment's `model` defaults to `virtio`, so set it to the template's model to keep an `e1000` NIC.
- **A VM without a template** gets one NIC per entry. The defaults are `virtio` and `vmbr0`.
- **Addresses** are static when the entry has `ipAddress` and `prefix`, and DHCP otherwise. A VM without user-data needs a PVE cloud-init drive in the template for a static address to take effect.
- **`bridge`** must be `vmbrN`, so an SDN VNet is not reachable.
- **No effect**: the attachment's `firewall`, `rateLimit`, `mtu` and `ipAllocation`, and `spec.networks[].macAddress`. IPv6 is not supported.

??? note "Network settings refused as InvalidSpec"
    A bridge that is not a Linux bridge name, an unknown model, a VLAN outside 1 to 4094, an address with no prefix length, a gateway of another family, a DNS entry that is not an IP address, or more than 32 entries.

!!! warning "A migrated Linux guest can boot without network"
    A guest whose netplan matches its NIC by MAC address, as Ubuntu cloud images do, can boot without a network on a Proxmox target, because the NIC has a new MAC. Before you migrate, make the guest's netplan match its NIC by name or driver, or fix its network from the console.

## Cloud-init and the seed

With `spec.userData`, the provider builds a NoCloud seed on the node over SSH and attaches it as a CD-ROM. The guest gets your whole document, byte for byte. Without `spec.userData`, PVE's own cloud-init handling applies and no SSH session is opened.

- The seed is written once, at create. A later change to `spec.userData` does not rebuild it.
- The user-data stays in plaintext on the PVE storage for as long as the VM exists. Keep long-lived secrets out of it.
- The seed goes to the storage of the VM's primary disk, then `PVE_DEFAULT_STORAGE`, then `local`. That storage must allow the `images` content type. A stock `local` does not, and `local-lvm` does.
- A seed on node-local storage stops `qm migrate`, so HA and node evacuation cannot move the VM. Use a shared storage, or free the seed first with `pvesm free <volume>`.

If the seed cannot be built, the create is refused before anything is made. The VM shows `Ready=False` with reason `ValidationError`, and the message names what is missing. It is checked again, at most 10 minutes later. A VMClone in the same situation ends `Failed`: re-create it after the fix.

## Ownership

Proxmox reuses VMIDs, so the provider writes an owner stamp, one line in the VM's Notes, on every VM it creates, clones or adopts:

```bash title="PVE node"
qm config <vmid> | grep virtrigaud.owner
```

The stamp is checked before any VM is read or changed. A VM stamped with another UID, or an unstamped VM with another name, shows `Ready=False` with reason `VMNotOwned`. An unreadable stamp shows `OwnerStampUnreadable`. An unstamped VM whose name matches is accepted.

## Storage and disks

The provider keeps the template's disks and resizes none of them. Size the root disk in the template.

- The VMClass `diskDefaults.size` has no effect.
- `spec.disks` are not attached. The VM runs without them and shows `DisksApplied=False` with reason `NotSupportedByProvider`.

A CPU or memory change that PVE cannot hot-plug stays pending until the next power cycle, but VirtRigaud reports it as applied. Check with `qm pending <vmid>`, and power-cycle the VM if the change is still there.

## What it does not do

- Linked clones are refused with `LinkedCloneUnsupported`.
- A clone does not carry its source's user-data. Give the VMClone inline user-data with the users, keys and sudo rules it needs, or it gets the distribution defaults.
- The VMClass `firmware` and `securityProfile` are not applied. The template's firmware is used.
- `status.consoleURL` is a deep link to the PVE web UI, not a standalone VNC ticket.
- `status.ips` needs `qemu-guest-agent` in the guest and `agent` enabled on the template.
- The provider is not clustered. Run one VirtRigaud installation per PVE node, because import-stage names are unique within one Kubernetes cluster only.
- Migration stages on S3 or NFS, never a PVC. See [Storage for migration](../migration/storage.md).

## Errors and fixes

| What you see | Why | What to do |
|---|---|---|
| `Ready=False`, reason `ValidationError` on a VM with user-data | Missing SSH keys, `known_hosts` or `genisoimage`, or the VM would land on a node SSH does not reach | Fix what the message names. Restart the provider after a Secret change. |
| `storage 'local' does not support content-type 'images'` | The seed is on a storage without `images` content | Set `PVE_DEFAULT_STORAGE` to one that allows it, such as `local-lvm`. |
| `403` while the provider configures a clone | The token lacks `VM.Config.Network`, `VM.Config.Cloudinit` or `SDN.Use` on the bridge | Grant them. The clone is rolled back. |
| `401 Unauthorized` | The token is wrong, expired, or has no read permission at `/` | Check the token and its permissions with `pveum user token permissions virtrigaud@pve vrtg-token`. |
| `Ready=False`, reason `VMNotOwned` | The VM at the VMID belongs to another owner: a reused VMID, or a VM renamed in PVE | Another VM: delete the VirtualMachine (the other VM is left alone) and create it again. Renamed: rename it back. |
| A VMSnapshot is `Failed` after a PVE task error | A failed snapshot task is not retried | Create a new VMSnapshot. |
| Breaker open: `virtrigaud_circuit_breaker_state{provider_type="proxmox"}` is `2` | An expired token, a certificate failure, or `pveproxy` down | Fix the cause. The breaker recovers by itself. |

Do not delete a VMClone or its target while it is still cloning. PVE finishes the copy and VirtRigaud loses track of it. Find it by the target name and the stamp in its Notes, then adopt or destroy it.

## Next

- [Create a VM](../vms/create.md): VMClass, VMImage, networks and user-data.
- [Migrate a VM](../migration/index.md): Proxmox VE as source or target.
- [Provider capabilities](index.md#capabilities-matrix): what Proxmox VE declares next to the other two.
