---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Staging storage for migrations
description: Choose and configure the S3, NFS or PVC store a VMMigration stages the disk on, with the credentials, identity and security limits of each.
---

# Staging storage for migrations

A migration writes the source disk to a staging store and reads it back on the target. Use `s3` when you need encryption in transit or an end-to-end checksum. Use `nfs` when every hypervisor already reaches an export.

| `type` | Providers | Notes |
|---|---|---|
| `s3` | vSphere, libvirt, Proxmox VE, clustered libvirt | The provider pod is the S3 client, so the bytes pass through it. |
| `nfs` | vSphere, libvirt, Proxmox VE, clustered libvirt | `qemu-img` moves the bytes. Needs a non-zero `uid` and `gid`. |
| `pvc` | vSphere, single-host libvirt | Older setups only. Not Proxmox VE, not a clustered Provider, not across namespaces. |

Always set `spec.storage`. Without it the migration is treated as `pvc` and fails at `Exporting`. Both providers must list the type in `Provider.status.reportedCapabilities`, or the migration fails at `Validating`.

`transferMode` accepts `auto` and `relay`, which are the same thing. `direct` is refused for `s3` and `pvc`, and ignored for `nfs`.

??? note "Restrict which staging hosts a migration can use"
    The manager always refuses loopback, link-local, metadata and multicast addresses. Its flag `--migration-storage-allowed-hosts` (a list of IPs or CIDRs) restricts the rest. Empty allows everything else. The Helm chart has no value for this flag or for `--enforce-provider-capabilities`: add them to the manager arguments with a post-renderer or a patch.

## S3

```yaml title="storage-s3.yaml"
spec:
  storage:
    type: s3
    s3:
      bucket: virtrigaud
      endpoint: https://s3.example.com
      region: us-east-1
      usePathStyle: true
      credentialsSecretRef:
        name: s3-migration-credentials
```

| Field | Notes |
|---|---|
| `bucket` | Required. |
| `endpoint` | Omit for AWS S3. Set it for MinIO, Ceph RGW and similar. |
| `region` | Empty uses the SDK default. Set it for AWS. |
| `prefix` | Optional key prefix. |
| `usePathStyle` | Default `false`. Use `true` for most stores other than AWS. |
| `credentialsSecretRef.name` | Required. A Secret in the **migration's** namespace with `accessKeyID`, `secretAccessKey` and optionally `sessionToken`. |

- The staged object is `[<prefix>/]vmmigrations/<namespace>/<name>/export.vmdk`, whatever its format.
- The credentials need write access, and `s3:GetObject` and `s3:DeleteObject` on `vmmigrations/`.
- Use a TLS endpoint. If its port is not 443, open it for the provider pods in your [network policies](../security/network-policies.md).
- The import always compares an end-to-end SHA-256 of the disk.

!!! warning "Versioned buckets keep the data"
    The delete removes the current version only. In a versioned or object-lock bucket, expire noncurrent versions under `vmmigrations/`. The staged object is a full, unencrypted copy of the disk.

## NFS

```yaml title="storage-nfs.yaml"
spec:
  storage:
    type: nfs
    nfs:
      server: nfs.example.com
      export: /export/virtrigaud
      uid: 1000
      gid: 1000
```

| Field | Notes |
|---|---|
| `server`, `export` | Required. |
| `path` | An existing sub-path under the export. NFS cannot create directories here. Omit to use the export root. |
| `uid`, `gid` | A non-zero numeric identity that owns the export's files. Effectively required. |
| `readOnly` | Accepted and ignored. The export must be writable. |

| Provider | How it reaches the export |
|---|---|
| libvirt | The libvirt host runs `qemu-img` against an `nfs://` URL over SSH. |
| vSphere | The provider pod runs `qemu-img` against `nfs://`. |
| Proxmox VE | The node mounts the export with its kernel NFS client (`nosymfollow,nosuid,nodev,noexec`) and runs `qemu-img` on the mount. |

The staged object is one flat file in the export root: `vmmigrations_<namespace>_<name>_export.qcow2`.

!!! warning "Set a non-zero uid and gid"
    Each provider runs `qemu-img` as a different identity. Set `uid` and `gid` to the owner of the export's files, or one leg ends in `NFS3ERR_ACCES` in the provider log. A `0` in either fails the migration with `Validating=False/NFSRootIdentityNotAllowed`. A wrong `path` logs `MNT3ERR_NOENT`.

!!! danger "NFSv3 AUTH_SYS is cleartext"
    The uid and gid are asserted, not authenticated, and the disk bytes are not encrypted. Run the export on a trusted segment, keep `root_squash` on and use one export per tenant. Exclude it from server-side snapshots, which keep a staged file after it is deleted.

There is no byte checksum over NFS, whatever `verifyChecksums` says. The target only checks the converted image.

## Image checks on import

Every `s3` and `nfs` import copies the staged image to local scratch space and reads its header before it converts it.

- An image that references another file, or is not the expected format, is refused (`InvalidArgument`). Export again.
- The copy is limited by `VIRTRIGAUD_MIGRATION_IMPORT_MAX_GIB` in the provider's environment, 1024 GiB by default.
- The scratch space must have twice the staged size free (`ResourceExhausted` otherwise, retried). It is the stage directory on a Proxmox VE node, the pool directory on a libvirt host, or `/tmp` in the vSphere provider pod, which is limited to 512Gi by default.

## PVC

`type: pvc` stages on a PersistentVolumeClaim mounted into both provider pods. The migration and both Providers must be in one namespace.

```yaml title="storage-pvc.yaml"
spec:
  storage:
    type: pvc
    pvc:
      storageClassName: nfs-client
      size: 100Gi
      accessMode: ReadWriteMany
```

Size an auto-created PVC at 1.5 to 2 times the source disk. To use an existing PVC, set `pvc.name` and label it:

```bash title="Terminal"
kubectl label pvc <name> -n <namespace> virtrigaud.io/component=migration-storage
```

What to expect:

- The provider pods are rolled when the PVC is mounted and again when it is released. That interrupts other migrations on the same Provider.
- The PVC must be `Bound`. If it is not mounted after 5 minutes, the migration fails.
- Deleting the migration deletes only a PVC it created. In a PVC you named, the staged disk stays under `vmmigrations/<namespace>/<name>/` (event `MigrationPVCRetained`). Remove it yourself.

## Next

- [Migrate a VM between providers](index.md): the full procedure.
- [Migration reference](reference.md): cleanup of staged disks and recovery.
- [Security](../security/index.md): tenancy and trust boundaries.
