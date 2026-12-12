---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Prepare a libvirt host
description: Install packages, create the SSH user, pin the host key, prepare pools, networks and the seed directory, and check a libvirt/KVM host for VirtRigaud.
---

# Prepare a libvirt host

The libvirt provider runs `virsh` and ordinary commands on the host over SSH. Do these steps once on every host a Provider covers, migration targets included. The examples use Ubuntu 24.04 with AppArmor, the tested setup.

<div class="steps" markdown>

### Install the packages

```bash title="Terminal"
sudo apt-get update
sudo apt-get install -y qemu-kvm libvirt-daemon-system libvirt-clients \
  bridge-utils genisoimage qemu-utils curl sudo
```

On Fedora and RHEL use `qemu-kvm libvirt libvirt-client bridge-utils genisoimage qemu-img curl sudo`.

Some features need more:

- `ovmf` (`edk2-ovmf` on Fedora, `qemu-ovmf-x86_64` on SUSE) for UEFI and Secure Boot, with libvirt 7.2 or later.
- `swtpm` (and `swtpm-tools` on Debian and Ubuntu) for `securityProfile.tpmEnabled`.
- `flock` and `timeout` for clustered Providers and migration imports. Both are normally installed.

Check that the CPU and kernel support KVM:

```bash title="Terminal"
grep -Ec '(vmx|svm)' /proc/cpuinfo   # more than 0
lsmod | grep kvm                     # kvm_intel or kvm_amd
```

!!! warning "Update QEMU before you add the sudo rules"
    The provider runs `qemu-img` as root on VM disks, so the host needs the fix for CVE-2024-4467: QEMU 9.0.2, 8.2.6, 7.2.13 or later, or your distribution's backport.

### Create the SSH user

```bash title="Terminal"
sudo useradd -m -s /bin/bash virtrigaud
sudo usermod -aG libvirt,kvm virtrigaud
```

Use a dedicated user, not a personal account or `root`. The login shell must be `sh`, `bash`, `dash`, `zsh` or `ash`. The `kvm` group lets the provider read VM disks.

Create a key for it and install the public half:

```bash title="Terminal"
ssh-keygen -t ed25519 -f ./virtrigaud_libvirt -N ""
ssh-copy-id -i ./virtrigaud_libvirt.pub virtrigaud@libvirt.example.com
ssh -i ./virtrigaud_libvirt virtrigaud@libvirt.example.com "virsh -c qemu:///system version"
```

The provider also runs a few commands through `sudo`, which you allow [below](#grant-the-sudo-rules). Treat the account as host-privileged: access to `qemu:///system` alone is equivalent to root.

### Collect the host key

The provider checks this key on every connection, with no trust on first use. Collect it over a path you trust and compare its fingerprint with the host's:

```bash title="Terminal"
ssh-keyscan -H libvirt.example.com > known_hosts
```

Both the private key and this file go into the [credentials Secret](libvirt.md#credentials-secret).

### Check the default pool

All VM disks live in libvirt's `default` pool, which must be a directory pool at `/var/lib/libvirt/images`:

```bash title="Terminal"
virsh pool-list --all
virsh pool-dumpxml default | grep '<path>'
```

If there is no `default` pool, the provider creates it. A pool at any other path is left alone, and creates fail with `InvalidSpec`. To create the pool yourself:

```bash title="Terminal"
virsh pool-define-as default dir --target /var/lib/libvirt/images
virsh pool-build default
virsh pool-start default
virsh pool-autostart default
```

For shared storage, mount it at `/var/lib/libvirt/images` on every host. Do not point the pool somewhere else.

The SSH user must be able to create files in that directory, which a stock Ubuntu install does not allow. Give it the directory:

```bash title="Terminal"
sudo chown virtrigaud /var/lib/libvirt/images
sudo chmod 0755 /var/lib/libvirt/images
```

No other account except `root` may write there, unless the directory is sticky. Otherwise a full clone or a disk export is refused with `FailedPrecondition`.

To use images from other directories, see [Images](libvirt.md#images), and add each directory to the `VR_DISK_READ` rule below.

### Create the seed directory

Cloud-init seeds hold user-data, which can contain passwords and keys. They go in a private directory that must exist before the first create:

```bash title="Terminal"
sudo install -d -m 0711 -o virtrigaud -g virtrigaud /var/lib/libvirt/virtrigaud-seeds
```

Without it, every create fails with `refusing to stage cloud-init data`, also for a VM without `spec.userData`. The same happens when the directory is not owned by the SSH user, when group or others can read or write it, or when a parent directory belongs to someone other than `root` or the SSH user. Creates resume by themselves once you fix it.

- The mode is `0711`, because the QEMU user must pass through the directory to open the ISO.
- Keep it on local storage. A root-squashed export does not work.
- Move it with `VIRTRIGAUD_LIBVIRT_SEED_DIR` in the provider's `spec.runtime.env`. Paths in `/tmp`, `/var/tmp`, `/run`, `/dev`, `/proc` and `/sys` stop the provider at start.
- Providers with different SSH users on one host need a directory each.
- Keep `dynamic_ownership = 1` in `/etc/libvirt/qemu.conf` (the default).
- Exclude the directory from host backups, or encrypt them.

### Grant the sudo rules

| Rule | Needed for |
|---|---|
| `VR_DISK_FILES` | Every host. Without it, deleting a VM removes the domain but leaves its disk file on the host, with only a `WARN` in the provider log. |
| `VR_DISK_READ` | Every host. libvirt makes snapshot overlays `0600`, and only root can read them. Without the rule, every snapshot, revert and delete on the host fails with `VM_DISK_CHECK_FAILED` after the first snapshot. On a clustered Provider, create and clone fail too. |
| `VR_CLONE_COPY`, `VR_EXPORT_COPY` | Cloning or exporting a VM that has an external snapshot. |

The rules use sudo's regular-expression syntax, which needs sudo 1.9.10 or later. Adjust the paths of `qemu-img` and `timeout`, the pool directory, the NFS export and the user:

```text title="/etc/sudoers.d/virtrigaud"
Cmnd_Alias VR_DISK_FILES = /usr/bin/rm ^-f -- /var/lib/libvirt/images/[^/. ][^/ ]*$, \
    /usr/bin/chown ^-h libvirt-qemu:kvm -- /var/lib/libvirt/images/[^/. ][^/ ]*$
Cmnd_Alias VR_DISK_READ = /usr/bin/qemu-img ^info -U -f (qcow2|raw) --output=json -- /var/lib/libvirt/images/[^/ ]+$
Cmnd_Alias VR_CLONE_COPY = /usr/bin/qemu-img ^convert -f (qcow2|raw) -O qcow2 /var/lib/libvirt/images/[^/ ]+ /var/lib/libvirt/images/\.virtrigaud-write-[A-Za-z0-9]{10}/[^/ ]+\.qcow2$, \
    /usr/bin/timeout ^--kill-after=10s [0-9]+s qemu-img convert -f (qcow2|raw) -O qcow2 /var/lib/libvirt/images/[^/ ]+ /var/lib/libvirt/images/\.virtrigaud-write-[A-Za-z0-9]{10}/[^/ ]+\.qcow2$
Cmnd_Alias VR_EXPORT_COPY = /usr/bin/qemu-img ^convert -U -f (qcow2|raw) -O qcow2 /var/lib/libvirt/images/[^/ ]+ (/var/lib/libvirt/images/\.virtrigaud-write-[A-Za-z0-9]{10}/\.virtrigaud-export-[^/ ]+\.qcow2|nfs://nfs\.example\.com/exports/virtrigaud/[^?& ]+\?uid=1001&gid=1001)$, \
    /usr/bin/timeout ^--kill-after=10s [0-9]+s qemu-img convert -U -f (qcow2|raw) -O qcow2 /var/lib/libvirt/images/[^/ ]+ (/var/lib/libvirt/images/\.virtrigaud-write-[A-Za-z0-9]{10}/\.virtrigaud-export-[^/ ]+\.qcow2|nfs://nfs\.example\.com/exports/virtrigaud/[^?& ]+\?uid=1001&gid=1001)$
virtrigaud ALL=(root) NOPASSWD: VR_DISK_FILES, VR_DISK_READ, VR_CLONE_COPY, VR_EXPORT_COPY
```

Replace `uid=1001&gid=1001` with the output of `id -u` and `id -g` for the SSH user. Leave out `VR_EXPORT_COPY` if the host never exports disks, and the `timeout` lines on a single-host Provider. Validate the file:

```bash title="Terminal"
sudo visudo -c
sudo -l -U virtrigaud /usr/bin/qemu-img info -U -f qcow2 --output=json -- /var/lib/libvirt/images/example.qcow2
```

VirtRigaud's tests do not cover `VR_DISK_FILES`, so check that the disk file is gone after you delete your first test VM. Clones of UEFI VMs also run `rm -f` and `dd` on `/var/lib/libvirt/qemu/nvram`, and SELinux hosts run `restorecon`. Add rules for those only if you need them.

!!! danger "Never allow `qemu-img *` or `timeout *`"
    Sudoers wildcards match across spaces. A wildcard lets the account add options and file names of its choosing, and have root write anywhere. Keep the exact patterns, with one file directly inside each directory. A name must not start with a dot where the rule removes a file or changes its owner, so `..` never matches.

- For another image directory, use `(/var/lib/libvirt/images|/vm-pool01)/[^/ ]+$` in `VR_DISK_READ`. Escape every regular-expression character in a path with a backslash. Never widen it to a parent directory.
- For migration exports over NFS, keep `root_squash` on. A migration with `nfs.uid: 0` or `nfs.gid: 0` is refused.
- An NFS pool is readable by root only if the export does not squash root. That gives root on every client root on the export, so dedicate the export to the Provider's hosts.

??? note "Repair overlays without a sudo rule"
    After every snapshot or revert, with the VM off, run `sudo chown -h libvirt-qemu:kvm -- <file>` and `sudo chmod 0640 -- <file>` on each overlay.

### Set up a network

A guest attaches to a libvirt network or a host bridge. For the NAT `default` network:

```bash title="Terminal"
virsh net-define /usr/share/libvirt/networks/default.xml
virsh net-start default
virsh net-autostart default
```

NAT gives guests outbound access only. For guests that other machines must reach, use a bridge. Create it from a console, not over SSH on the same interface, because the link drops for a moment:

```yaml title="/etc/netplan/01-bridge.yaml"
network:
  version: 2
  renderer: networkd
  ethernets:
    eno1:
      dhcp4: no
  bridges:
    br0:
      interfaces: [eno1]
      dhcp4: yes
      parameters:
        stp: false
        forward-delay: 0
```

```bash title="Terminal"
sudo netplan apply
```

On a bridge, `status.ips` needs the QEMU guest agent in the guest. On a clustered Provider, create the same network or bridge, with the same name, on every host, and give each Host the label `net.virtrigaud.io/<name>: "true"`.

### Tune the SSH limits

When many connections start at once, `sshd` can drop some, and the provider logs `kex_exchange_identification: Connection closed by remote host`. `fail2ban` can also ban the provider's source address. Raise the first limit and allow the address:

```text title="/etc/ssh/sshd_config.d/10-virtrigaud.conf"
MaxStartups 60:30:120
MaxSessions 10
```

```ini title="/etc/fail2ban/jail.d/virtrigaud.local"
[sshd]
ignoreip = 127.0.0.1/8 <provider-source-cidr>
```

Reload `sshd` and restart `fail2ban` after the change.

The provider runs at most 4 control calls and 2 disk streams at a time per host. Raise `MaxSessions` before you raise `VIRTRIGAUD_LIBVIRT_MAX_CONCURRENT_VIRSH` or `VIRTRIGAUD_LIBVIRT_MAX_CONCURRENT_STREAM`.

### Check the host

Run these on the host. Replace `virtrigaud` with your SSH user.

```bash title="Terminal"
sudo systemctl is-active libvirtd
sudo -u virtrigaud virsh -c qemu:///system list --all
sudo -u virtrigaud virsh pool-info default
stat -c '%a %U' /var/lib/libvirt/virtrigaud-seeds   # 711 virtrigaud
sudo -u virtrigaud mktemp -d /var/lib/libvirt/images/.vr-check-XXXXXX | xargs rmdir
sudo visudo -c
sudo -u virtrigaud sh -c 'command -v curl genisoimage'
ls /usr/share/qemu/firmware/    # only for UEFI and secure boot
```

</div>

## AppArmor and SELinux

On Ubuntu with AppArmor, the seed directory needs no profile change. If `journalctl -u apparmor` shows other denials, add the blocked path to `/etc/apparmor.d/local/usr.sbin.libvirtd` instead of disabling the profile.

SELinux is not tested. On a host with SELinux enforcing, libvirt relabels a domain's disk sources at start. If a VM with a seed does not start, look for AVC denials on the seed directory, and label the pool:

```bash title="Terminal"
sudo semanage fcontext -a -t virt_image_t "/var/lib/libvirt/images(/.*)?"
sudo restorecon -Rv /var/lib/libvirt/images
```

## Next

- [libvirt/KVM provider](libvirt.md): the credentials Secret, the Provider and the limits.
- [Clustered libvirt](../clustered/index.md): register several hosts under one Provider.
- [Create a VM](../vms/create.md): the first VM on the new host.
