---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: libvirt/KVM provider
description: Connect VirtRigaud to a libvirt/KVM host over SSH, with the exact Secret keys, images, networks, storage rules and limits of the libvirt provider.
---

# libvirt/KVM provider

The libvirt provider manages VMs on a KVM/QEMU host. It runs `virsh` and a few host tools over one SSH connection, so [prepare the host](libvirt-host.md) first. Read [Connect a provider](index.md) for the parts every Provider shares.

A Provider covers one host. With `spec.topology: cluster` it covers a pool of hosts, which is experimental: see [Clustered libvirt](../clustered/index.md).

## What you need

- A host running `libvirtd` with KVM, reachable by SSH from the provider pod.
- An SSH user in the `libvirt` and `kvm` groups, with a POSIX login shell.
- libvirt's `default` storage pool at `/var/lib/libvirt/images`.
- The cloud-init seed directory. Without it every create fails.
- An OVMF package, only for UEFI and Secure Boot VMs.

## Credentials Secret

The provider reads these keys as files:

| Key | Content |
|---|---|
| `username` | The SSH user. The user in the endpoint URI also works. |
| `ssh-privatekey` | The private key in PEM or OpenSSH form. |
| `password` | Password login. If both `password` and `ssh-privatekey` are present, the password is used. |
| `known_hosts` | The host's pinned key. Required: there is no trust on first use. |

Prefer the key alone. Build the Secret from files:

```bash title="Terminal"
ssh-keyscan -H libvirt.example.com > known_hosts
kubectl create secret generic libvirt-credentials \
  --namespace virtrigaud-system \
  --from-literal=username=virtrigaud \
  --from-file=ssh-privatekey=./virtrigaud_libvirt \
  --from-file=known_hosts=./known_hosts
```

Compare the key fingerprint with the host's before you trust the file. After you change the Secret, restart the provider pod.

With a missing or wrong `known_hosts` entry the provider does not connect, and its VMs show `Ready=False` with reason `ProviderError`. `LIBVIRT_INSECURE_SKIP_HOST_KEY_VERIFICATION=true` in `spec.runtime.env` turns the check off. Use it only in a lab.

## Provider manifest

```yaml title="provider.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: Provider
metadata:
  name: libvirt-lab
  namespace: virtrigaud-system
spec:
  type: libvirt
  endpoint: qemu+ssh://virtrigaud@libvirt.example.com/system
  credentialSecretRef:
    name: libvirt-credentials
  runtime:
    mode: Remote
    image: ghcr.io/virtrigaud/virtrigaud/provider-libvirt:{{ version }}
    service:
      port: 9443
      tls:
        enabled: true
        secretRef:
          name: provider-libvirt-tls
```

`qemu+ssh://user@host/system` is the only supported endpoint. The CRD also accepts `qemu:///system`, `qemu+tls://` and `qemu+tcp://`. Do not use them.

## Images

A VMImage names a file already on the host, or a URL the provider prepares:

```yaml title="vmimage.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: VMImage
metadata:
  name: ubuntu-24
spec:
  source:
    libvirt:
      url: https://cloud-images.example.com/noble/noble-server-cloudimg-amd64.img
  prepare:
    onMissing: Import
```

**A file on the host** (`source.libvirt.path`) is copied into the VM's own disk, so deleting a VM never deletes the image. It must be a regular file directly inside an allowed image directory, and not another VM's disk, a backing file or a seed. The default directory is `/var/lib/libvirt/images`. To use others, list them all. The variable replaces the default:

```yaml title="provider.yaml (excerpt)"
spec:
  runtime:
    env:
      - name: VIRTRIGAUD_LIBVIRT_IMAGE_DIRS
        value: /srv/golden-images,/var/lib/libvirt/images
```

**A URL** (`source.libvirt.url`) is downloaded on the host with `curl`, checked and converted to a read-only qcow2 file.

- A download is cut off after about 4.5 minutes, whatever `spec.prepare.timeout` says. Serve large images from close to the host.
- The size limit is 256 GiB. Change it with `VIRTRIGAUD_LIBVIRT_IMAGE_MAX_DOWNLOAD_GIB`.
- An HTTP 4xx answer, a checksum mismatch or an unreadable image shows `InvalidSource` and is not retried.
- The file goes to the `default` pool, or to the existing pool in `source.libvirt.storagePool`. That pool's directory must be an allowed image directory.
- `prepare.onMissing: Import` prepares the image for the first VM that needs it. With `Fail` or `Wait`, new VMs wait in `WaitingForDependencies`.

## Networks

The provider reads only the `libvirt` block of a VMNetworkAttachment:

```yaml title="vmnetworkattachment.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: VMNetworkAttachment
metadata:
  name: lan-bridge
spec:
  network:
    libvirt:
      bridge:
        name: br0
      model: virtio
```

| Field | Result |
|---|---|
| `networkName` | A libvirt network, such as the NAT `default`. |
| `bridge.name` | A host bridge. Wins over `networkName` when both are set. |
| `model` | `virtio` (default), `e1000`, `e1000e`, `rtl8139`, `pcnet` or `ne2k_pci`. |
| none of these | User-mode networking. libvirt holds no DHCP lease for it. |

VLAN tags, static IPs, gateways, DNS and `spec.networks[].macAddress` are not applied. Guests use DHCP. For a static address, put a `network-config` in your own `spec.userData`.

On a libvirt network, `status.ips` shows the DHCP lease. On a host bridge or with user-mode networking it stays empty until `qemu-guest-agent` runs in the guest. Install it in the image or with your user-data.

## Storage and disks

- All VM disks live in the `default` pool at `/var/lib/libvirt/images`. `storageClass` is not mapped to a pool.
- A `default` pool at another path is never modified, and a create fails with `InvalidSpec`. To use shared or faster storage, mount it at that path.
- Disks made from an image are qcow2, whatever `diskDefaults.type` says. They are `0640` and owned by `libvirt-qemu:kvm`.
- The VMClass `diskDefaults.size` is a floor for the root disk. A larger image disk is not shrunk.
- `spec.disks` are not attached. The VM runs without them and shows `DisksApplied=False` with reason `NotSupportedByProvider`.

### Resize

| Result | Meaning | VM shows |
|---|---|---|
| Applied | The running VM has the change | `Reconfiguring=False`, reason `ReconcileSuccess` |
| Restart required | Stored. It applies after a power cycle (off, then on), not after a guest reboot. | `Reconfiguring=True`, reason `RestartRequired` |
| Failed | The change did not work, or the host is unreachable | `Reconfiguring=False`, reason `ProviderError`, retried |

- CPU and memory grow online only if the VMClass had `performanceProfile.cpuHotAddEnabled` and `memoryHotAddEnabled` at create. Those reserve headroom of up to four times the initial value.
- Without them, and for every memory shrink, the result is restart required.
- The root disk only grows. It grows while the VM runs, and the guest agent then grows the filesystem when it can. If it does not, finish that in the guest.

See [Resize](../vms/lifecycle.md#resize-cpu-memory-and-disk).

## Cloud-init and firmware

The provider builds a NoCloud seed ISO and attaches it as a read-only CD-ROM. The user-data stays in plaintext in the seed directory for as long as the VM exists. Keep that directory out of host backups, or encrypt them.

A VM without `spec.userData` gets a seed that sets only the hostname and installs `qemu-guest-agent`. It creates no user, so supply your own `spec.userData` with a user and an `ssh_authorized_keys` entry.

`firmware: UEFI` and `securityProfile.secureBoot` on the VMClass apply at create only, and the image must boot with UEFI. On a host without OVMF the create is refused with reason `ValidationError`. See [Hardware](../vms/hardware.md).

## Domain names and ownership

A new domain is named `<namespace>.<name>`. Read the exact name from `status.id`. Every domain carries an owner stamp:

```bash title="Terminal"
virsh metadata <domain> --uri https://virtrigaud.io/xmlns/libvirt/owner/v1
```

The provider binds a VirtualMachine only to a domain that carries its UID. A create that finds a same-named domain with no stamp or another stamp is refused.

Delete removes only the domain's own files: its disks, its snapshot overlays, its seed and its UEFI variable store. Base images and other VMs' disks stay. While another domain uses the VM's disk, the delete is held with `Ready=False` and reason `DeleteBlocked`, and checked again every minute. To release a VM without deleting its domain, see [Keep the VM on the hypervisor](../vms/lifecycle.md#keep-the-vm-on-the-hypervisor).

## What it does not do

- Linked clones are refused with `LinkedCloneUnsupported`, because starting the source would corrupt the clone.
- A full clone needs a powered-off source. A running source leaves the VMClone `Pending` with reason `SourceMustBePoweredOff`.
- A snapshot you want to revert must be taken with the VM off, and the revert needs libvirt 9.9 or later. See [Snapshots](../vms/snapshots.md).
- A snapshot with memory of a running UEFI VM is not taken.
- The VNC console listens on the host's `127.0.0.1` only, without a password. `status.consoleURL` shows `vnc://<host>:<port>`, but you reach it through an SSH tunnel: `ssh -L 5900:127.0.0.1:<port> <host>`. Anyone who can log in to the host can open it.

## Errors and fixes

| What you see | Why | What to do |
|---|---|---|
| Every create fails with `refusing to stage cloud-init data` | The seed directory is missing or has the wrong owner or mode | [Create the seed directory](libvirt-host.md#create-the-seed-directory). The create resumes by itself. |
| VMs show `Ready=False`, reason `ProviderError`, and the log says `host key verification failed` | `known_hosts` is missing, empty or has no entry for this host | Add the key, update the Secret, restart the provider pod. |
| `kex_exchange_identification: Connection closed by remote host`, breaker open | `sshd` `MaxStartups` or `fail2ban` is dropping the provider's connections | [Tune the SSH limits](libvirt-host.md#tune-the-ssh-limits). The breaker recovers by itself. |
| `InvalidSpec`: the `default` pool is not at `/var/lib/libvirt/images` | The pool points elsewhere | Mount your storage at that path, or fix the pool by hand. |
| `permission denied reading a disk image`, or `VM_DISK_CHECK_FAILED` | libvirt made a snapshot overlay `0600` and the SSH user cannot read it | Grant the `VR_DISK_READ` rule: [Grant the sudo rules](libvirt-host.md#grant-the-sudo-rules). The call is retried. |
| `Ready=False`, reason `ValidationError`: libvirt refused the domain definition | An XML error, or no OVMF build for `firmware: UEFI` | Install OVMF on the host, or fix the VMClass. The create is retried. |
| A VMSnapshot is `Failed`: overlay file already exists | A leftover file has the name the snapshot would use | Use another snapshot name, or remove the file after checking that nothing references it. |
| A VM does not start: `Cannot access storage file ... Permission denied` | The disk's owner or mode was changed, or AppArmor or SELinux denies the path | Run `chown libvirt-qemu:kvm` and `chmod 0640` on the disk, and check the security module log. |

## Next

- [Prepare a libvirt host](libvirt-host.md): packages, the SSH user, sudo rules, pools and checks.
- [Clustered libvirt](../clustered/index.md): one Provider over several hosts.
- [Take and revert snapshots](../vms/snapshots.md): the rules for reverting on libvirt.
