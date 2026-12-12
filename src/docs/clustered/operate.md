---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Operate a clustered Provider
description: Runbooks for a clustered libvirt Provider: a host that stops answering, cordon, the shared-disk guard, detach, backup, restore, re-attach and troubleshooting.
---

# Operate a clustered Provider

Runbooks for a [clustered libvirt Provider](index.md) that already works. VirtRigaud reports a failed host. It does not restart VMs on another host.

## Routed, owner-checked lifecycle

The manager sends every call for a VM to the host in `status.placement.host`. The provider then compares the VM's UID, namespace and name with the **owner stamp** in the libvirt domain's metadata. A domain with a missing, unreadable or foreign stamp is left alone. VirtRigaud names domains `<namespace>.<name>`.

If the host reports the VM missing, the VM shows `Ready=False/VMMissingOnHost` and is not re-created. It is rechecked every 2 minutes, so a domain you restore is picked up.

Conditions name the operation and the host only. The SSH address and the `virsh` output are in the provider log.

## A host that stops answering

The `Host` becomes `NotReady` within about a minute (`Unknown` when the provider pod is unreachable), and gets no new VMs. Its VMs stay bound to it and keep counting in committed capacity.

VirtRigaud does **not** restart, move or re-schedule them. An unreachable host may still run the domain, and a second copy on shared storage can corrupt the disk.

| Call | What you see while the host does not answer |
|---|---|
| Describe, power, resize | `Ready=False/HostUnavailable`, rechecked every 30 seconds. |
| Create | `Placed=False/HostUnavailable`, retried on the **same** host after 15 seconds, doubling to 5 minutes. |
| Delete | The finalizer is kept: `DeleteBlocked=True/HostUnreachable`, with the same backoff. |
| Clone | The target stays `Pending` (`CloneRetrying`, `SourceHostNotReady` or `SourceHostGone`). |
| Snapshot create, delete | Retried, not failed. |

When the host answers again, the next retry succeeds and the condition clears. One dead host does not open the Provider's [circuit breaker](../operate/resilience.md#circuit-breaker).

**One unreachable host holds deletes on all of them.** Before a delete, the provider checks every other host for a domain that uses the VM's disk. While any host cannot be checked, deletes are held with `DeleteBlocked=True` and reason `HostUnreachable` or `DiskCheckFailed`, even for a VM on a healthy host.

Bring the host back, or [detach the VM](#detach-a-vm). If the host is gone for good, remove it:

<div class="steps" markdown>

### Fence the host

Power it off, or revoke its access to the shared storage. A host that only the provider cannot reach may still run domains. Once its `Host` is gone, the disk guard no longer looks there, and a delete or a re-create elsewhere could destroy a disk it uses.

### Release each VM bound to it

[Detach](#detach-a-vm) each VM, or delete it with `virtrigaud.io/force-delete`. A VM whose create is pending on the dead host can instead be placed again: clear its `status.placement.pendingHost`, as in [release the pending create](#release-the-pending-create-or-clone). Do that only after fencing.

### Delete the Host

A `Host` that a VM still names cannot be deleted. It shows `Ready=False/HostInUse` with the number of VMs and up to 10 names, and is rechecked every 30 seconds.

### Expect a hold on re-creates

A VM re-created under the same namespace and name is held at `Placed=False/RestorePending` while its old domain exists on any host of the Provider. See [restore and re-attach](#restore-and-re-attach).

</div>

## Cordon a host

```bash title="Terminal"
# cordon: no new VMs on host-a, existing VMs keep working
kubectl patch hosts.infra.virtrigaud.io host-a -n virtrigaud-system \
  --type merge -p '{"spec":{"schedulable":false}}'

# uncordon
kubectl patch hosts.infra.virtrigaud.io host-a -n virtrigaud-system \
  --type merge -p '{"spec":{"schedulable":true}}'
```

A cordon only stops new placements. Running VMs stay, calls for them still go to the host, and a create already pending there is retried there. A `VMClone` whose source is on the host waits with `SourceHostCordoned`.

VirtRigaud cannot move a VM between hosts. To drain a host, cordon it, then shut down or delete its VMs and re-create them elsewhere.

## Shared storage: the disk guard

Hosts of one Provider may share one pool, such as an NFS export at `/var/lib/libvirt/images`. Each libvirtd knows only its own domains. So before the provider writes or removes a VM's disk, it checks **every host of the Provider** for a domain that uses the file.

| Scan result | On a create | On a delete |
|---|---|---|
| Nothing uses the file | Proceeds. A leftover file is replaced. | Proceeds. |
| An earlier VM of the same namespace and name has a domain | `Placed=False/RestorePending` | |
| Another domain uses the file | `Placed=False/HostExcluded`, placed elsewhere | `DeleteBlocked=True/DiskInUse`, rechecked every minute |
| A host could not be reached | `Placed=False/HostUnavailable` | `DeleteBlocked=True/HostUnreachable` |
| A host could not be scanned | `CreatePending`, retried | `DeleteBlocked=True/DiskCheckFailed` |

To keep your disks safe:

- Mount a shared pool on the hosts of **one** Provider only, at the **same path** everywhere.
- Use NFS locking, so that QEMU's image locks stop two running domains from opening one disk.
- Keep the image catalog out of the pool directory.
- Do not rely on the guard for the same export under another path, a bind mount, a hard link, or disks without a host path (NBD, RBD, iSCSI). It does not see them.

??? note "Details of the guard"
    - Creates from an image on the host wait while any host is unreachable. Creates from a URL or a template do not.
    - A host with more than 2000 domains, or with an unreadable definition, cannot be scanned.
    - On host-local pools the same path on two hosts is two files. The guard still reports it as in use.
    - A delete costs about one SSH command for each domain of the Provider.
    - If the pool directory is writable by other local users and has no sticky bit, the provider logs a `WARN`. Run `chmod +t <dir>`.

## Detach a VM

To stop managing a VM and leave its domain running:

```bash title="Terminal"
kubectl annotate virtualmachine web-01 -n virtrigaud-system virtrigaud.io/orphan-on-delete=true
kubectl delete virtualmachine web-01 -n virtrigaud-system
```

The domain, its disks and its owner stamp stay on the host, and the event `Orphaned` is recorded. This also works on a VM whose deletion is already held.

!!! warning "A detached VM stops counting against its host"
    It keeps running, but the scheduler will place other VMs into the capacity it still uses. Cordon the host or lower its overcommit ratio until the domain is removed. A VM re-created under the same name is held at `RestorePending`.

`virtrigaud.io/force-delete: "true"` releases the finalizer when the provider's delete fails or is held (`HostUnreachable`, `DiskCheckFailed`, `DiskInUse`, `OwnDomainOnAnotherHost`, `ProviderUnavailable`). If the delete was not confirmed, the event `VMLeftOnHypervisor` is recorded.

For a VM outside the Provider's namespace, both annotations need `infra.virtrigaud.io/allow-consumer-orphan-on-delete: "true"` on the Provider. Without it, `orphan-on-delete` is held (`Ready=False/OrphanOnDeleteNotAllowed`) and `force-delete` is ignored (`ForceDeleteRefused=True/ForceDeleteNotAllowed`).

## Adopt existing domains

With `virtrigaud.io/adopt-vms: "true"` on the Provider, VirtRigaud creates a `VirtualMachine` for each domain it does not manage, on every host. See [adopt VMs](../vms/lifecycle.md#adopt-vms-that-already-exist). What differs here:

- Only **unstamped** domains are adopted. A stamped domain whose VM is gone is named in `Provider.status.adoption.message`: [re-attach it](#re-attach-a-domain).
- While any host cannot be listed, nothing new is adopted.

## Restore and re-attach

A restore, with Velero or `kubectl apply` of an exported manifest, re-creates a `VirtualMachine` with a **new UID**. The domain still carries the old UID, so it does not belong to the new VM. VirtRigaud **holds** such a VM instead of creating a second domain:

```bash title="Terminal"
kubectl get virtualmachine web-01 -n virtrigaud-system \
  -o jsonpath='{range .status.conditions[?(@.type=="Placed")]}{.status}/{.reason}{"\n"}{end}'
```

```text title="Output"
False/RestorePending
```

`status.phase` stays `Pending`, and the VM proceeds by itself once the cause is gone.

| Condition and reason | Meaning and action |
|---|---|
| `Placed=False/RestorePending`, never-placed VM | The VM carries the restore marker of another UID, or an older domain exists. [Re-attach](#re-attach-a-domain) it, [discard](#discard-the-previous-domain) it, or release the marker. |
| `Placed=False/RestorePending`, VM with `pendingHost` | The create met an older domain. Re-attach or discard it. |
| `Ready=False/RestorePending`, bound VM | Its status was restored, but the domain still has the old UID. Find and re-stamp the domain. |
| `Placed=False/OwnDomainOnAnotherHost` | The VM's own domain is on another host, and the manager could not move `pendingHost` there. Deleting the VM is held too. See below. |
| `ProviderLacksListOwnerFilter`, `UniquenessCheckFailed` | The manager could not ask the hosts for older domains. Upgrade the provider image, or check the provider. |

The **restore marker** is the annotation `infra.virtrigaud.io/placement-uid`, which the manager writes on every VM it places. A VM that carries another VM's UID in it was restored, and is held. If the original VM and its domain are gone, or you want a second copy in another namespace, [release the marker](#release-the-marker-never-placed-vm-only) and the VM is created as new. Do that only when every `Host` is `Ready`.

!!! warning "Check every host before you re-create a VM"
    These older domains are not found, and a second one can be created next to them:

    - a domain on a host that cannot be reached, if the VM has no marker
    - a domain that was **adopted** under another name and then detached. Find it [by its stamp](#find-the-previous-domain-by-its-stamp) first.

??? note "If the VM's own domain is on another host"
    Normally the manager finds the domain and records its host as `pendingHost`. If it cannot tell, resolve the cause: upgrade the provider, restore the `Host`, or remove an extra domain. Set `pendingHost` by hand only after you confirm that the domain's stamp carries the VM's UID.

### Back up and restore

- Restore the VM status. With Velero, list `virtualmachines.infra.virtrigaud.io` under `restoreStatus`.
- Back up the Provider's namespace too: the `Provider`, `Host` and `HostPool` objects and their credential Secrets.
- Never run `kubectl replace --force` on a VirtualMachine. Its delete half destroys the domain.
- Do not restore into a second cluster while the first one still manages the hosts. Scale the first cluster's manager to zero first.
- If the admission policy refuses the restore tool, exempt it with `exemptUsernames` or `exemptGroups`. See [reserved keys](../security/index.md#reserved-keys-and-the-admission-policy).
- Keep the marker out of git, or every re-apply to a new object is held. Make Argo CD ignore `/metadata/annotations/infra.virtrigaud.io~1placement-uid`, and strip it from exports:

```bash title="Terminal"
kubectl get virtualmachines.infra.virtrigaud.io <name> -n <namespace> -o yaml \
  | yq 'del(.metadata.annotations."infra.virtrigaud.io/placement-uid") | del(.status)
        | del(.metadata.uid, .metadata.resourceVersion, .metadata.generation, .metadata.creationTimestamp, .metadata.managedFields)'
```

!!! danger "Name the connection in every virsh command"
    For many accounts a bare `virsh` connects to `qemu:///session`, which shows **no** domains and no error. That looks like "the domain is gone", and you could re-create a VM on top of a running one. Always use `virsh -c "$CONN"`.

### Re-attach a domain

You need root or the provider's SSH user on the hosts, and read access to VirtualMachines in all namespaces.

<div class="steps" markdown>

### Set the connection and read the held VM

Run on each host, or use the Host's endpoint from elsewhere.

```bash title="Terminal"
export CONN=qemu:///system
# or from a jump host:
export CONN=$(kubectl get hosts.infra.virtrigaud.io <host> -n <provider namespace> -o jsonpath='{.spec.endpoint}')

NEW_UID=$(kubectl get virtualmachines.infra.virtrigaud.io <name> -n <namespace> -o jsonpath='{.metadata.uid}')
MARKER=$(kubectl get virtualmachines.infra.virtrigaud.io <name> -n <namespace> \
  -o jsonpath='{.metadata.annotations.infra\.virtrigaud\.io/placement-uid}')
echo "uid=$NEW_UID marker=$MARKER"
```

### Find the previous domain by its stamp

The domain may have any name, so search by stamp. Do this on **each** host of the Provider, whatever its state:

```bash title="Terminal"
NS=<namespace>; NAME=<name>
URI=https://virtrigaud.io/xmlns/libvirt/owner/v1
for d in $(virsh -c "$CONN" list --all --uuid); do
  s=$(virsh -c "$CONN" metadata --domain "$d" --uri "$URI" 2>/dev/null) || continue
  if printf '%s\n' "$s" | grep -qF -e "namespace='$NS' name='$NAME'" -e "namespace=\"$NS\" name=\"$NAME\""; then
    echo "$d $(virsh -c "$CONN" domname "$d") $s"
  fi
done
```

Stop if:

- more than one domain, over all hosts, is stamped for this namespace and name
- a host could not be checked
- the VM has a marker, and the stamp's UID is not `$MARKER`
- a VirtualMachine with the stamp's UID still exists, terminating ones included. This command then prints the UID:

```bash title="Terminal"
kubectl get virtualmachines.infra.virtrigaud.io -A \
  -o jsonpath='{range .items[*]}{.metadata.uid}{"\n"}{end}' | grep -x '<stamp uid>'
```

### Re-stamp the domain with the held VM's UID

Use the domain's UUID. Drop `--live` if the domain is shut off.

```bash title="Terminal"
virsh -c "$CONN" metadata --domain <domain uuid> --uri https://virtrigaud.io/xmlns/libvirt/owner/v1 --key virtrigaud \
  --set "<owner uid='${NEW_UID}' namespace='<namespace>' name='<name>'/>" --config --live
```

Run the search again to read the stamp back.

### Release the marker (never-placed VM only)

A VM with a `pendingHost` or a restored status does not need this step. Otherwise set the marker to the VM's UID:

```bash title="Terminal"
kubectl annotate virtualmachines.infra.virtrigaud.io <name> -n <namespace> \
  infra.virtrigaud.io/placement-uid="${NEW_UID}" --overwrite
```

Within 5 minutes the manager finds the domain and binds the VM to its host.

### Verify

The VM shows `Placed=True/Bound`, `status.id` and `status.placement.host` are set, and the marker equals the VM's UID.

</div>

### Discard the previous domain

To start fresh instead, first [find the domain by its stamp](#find-the-previous-domain-by-its-stamp), with the same stop rules. Discarding a domain that a live VM owns destroys that VM. Then, on the domain's host:

```bash title="Terminal"
D=<domain uuid>
virsh -c "$CONN" domblklist --domain "$D" --details   # note each file disk
virsh -c "$CONN" destroy --domain "$D"                 # only if it is running
virsh -c "$CONN" undefine --domain "$D" --nvram        # --nvram for UEFI
```

Before you remove a disk file, check on **every** host that no domain uses it, directly or as a backing file:

```bash title="Terminal"
F=<disk file>
for d in $(virsh -c "$CONN" list --all --uuid); do
  virsh -c "$CONN" domblklist --domain "$d" --details | awk '$1 == "file" {print $4}' | grep -qxF -- "$F" \
    && echo "IN USE by $d $(virsh -c "$CONN" domname "$d")"
done
for img in $(virsh -c "$CONN" list --all --uuid | xargs -r -n1 sh -c 'virsh -c "$CONN" domblklist --domain "$0" --details' | awk '$1 == "file" && $2 == "disk" {print $4}'); do
  sudo qemu-img info -U --backing-chain "$img" 2>/dev/null | grep -qF -- "$F" && echo "BACKING of $img"
done
```

Remove the file only when neither loop prints anything on any host. It is named `<namespace>.<name>-disk.qcow2`, `<namespace>.<name>-disk` for a blank volume, or `<namespace>.<name>-migrated.qcow2` for an imported disk. Remove its cloud-init seed too. If the VM has the marker, release it.

??? note "Restored VMs on other Providers"
    - **Single-host libvirt and vSphere:** the create is refused with `ProviderConflict`, because the stamp names the old UID. Re-stamp and the retry binds the VM. On vSphere the stamp's UID is the ExtraConfig key `virtrigaud.owner.uid`.
    - **Proxmox VE:** the stamp in the VM's Notes carries a checksum. Do not edit it. Restore the `VirtualMachine` with its status.

## Metrics and alerts

Beyond [the general metrics](../operate/observability.md), watch these:

| Signal | Meaning |
|---|---|
| `virtrigaud_provider_host_guard_refusals_total` rises | A host path VirtRigaud writes to was tampered with or pre-created. Alert on any increase. The provider log line `ERROR ALERT host guard refused` names the host. |
| `virtrigaud_host_committed_cpu`, `virtrigaud_host_committed_memory_mib` | What the scheduler counts per host, refreshed about once a minute. They show how full each host is across tenants, so expose `/metrics` only to administrators. |
| `virtrigaud_errors_total{reason="placement"}` | Scheduling failures. |
| `HostPool` `SCHEDULABLE` below `TOTAL`, or a `Host` that is not `Ready` | A cordoned or failed host. There is no metric for this. |
| `DeleteBlocked=True` on a VM | A held delete. |
| Events `HostCredentialsUnresolved`, `HostInventoryEntrySkipped`, `VMLeftOnHypervisor`, `ForceDeleteNotAllowed`, `Orphaned` | Hosts left out, and domains left behind. |

## Troubleshooting

```bash title="Terminal"
kubectl get provider,hosts,hostpools -n <provider namespace>
kubectl describe host <name> -n <provider namespace>
kubectl describe virtualmachine <name> -n <vm namespace>
kubectl logs deploy/<provider deployment> -n <provider namespace>
```

| Symptom | Cause and action |
|---|---|
| `Host` `Unknown` (`ProviderUnavailable`) | The manager cannot reach the provider pod. |
| `Host` `NotReady` (`HostNotReady`) | `virsh` over SSH failed. Check reachability, the SSH user in the endpoint, `known_hosts` and libvirtd. See [Prepare a libvirt host](../providers/libvirt-host.md). |
| `Host` `Ready=False/HostNotFound` or Provider `HostCredentialsReady=False` | A Secret is missing, has no `ssh-privatekey`, or is in another namespace. |
| `refusing to stage cloud-init data` | The seed directory is missing, not owned by the SSH user, or group or world accessible. |
| `InvalidSpec`, `default` pool "is not at /var/lib/libvirt/images", or `allocatableStorageBytes: 0` | The `default` pool is elsewhere, inactive or not of type `dir`, `fs` or `netfs`. VirtRigaud never changes an existing pool: fix it on the host. |
| `DeleteBlocked=True/ProviderUnavailable` | The manager cannot reach the Provider, for example during a rollout. It clears by itself. |
| `Host` `Ready=False/HostInUse` | The Host is being deleted, but VMs still name it. Delete or detach the VMs it lists. |
| `DeleteBlocked=True/DiskInUse` | A domain on another host uses the disk. Find it with `virsh dumpxml` and remove the stale definition, or detach the VM. |
| `virtrigaud_provider_host_guard_refusals_total` rises | A lock or a clone or export target is a symlink or was created by another user. Inspect `/tmp/virtrigaud-locks` on the host. Remove a directory another user created, as root. |

For `Placed`, `Provisioning` and `Reconfiguring` reasons, see [Placement](placement.md#unschedulable-and-related-reasons). Conditions never carry the cause of a host error: search the manager and provider logs for the VM's name.

### An admission held with InheritedAdmissionOverCapacity

After a manager restart, a create, clone or resize that the earlier manager recorded is checked against its host again. One that no longer fits is held, and its capacity stays reserved.

Most holds clear when the host has room: delete, shrink or detach another VM, or raise the overcommit ratio. Act by hand only if they do not, for example when two held VMs each need the room the other one holds. Keep the record until you have **proof** that no earlier operation can still run. A domain that is missing right now is not proof.

<div class="steps" markdown>

### Check whether the domain exists

On the recorded host, run `virsh -c "$CONN" list --all` and look for `<namespace>.<name>`. If it exists, free room on that host so that the VM binds. Do **not** clear its `pendingHost`: that would leave the domain unmanaged.

### Prove nothing can still create it

All of these must be true:

- Every manager pod that might have sent the operation is gone, not merely no longer leader.
- Every provider pod that might have received it is gone. A stopping provider finishes the calls it accepted.
- The host runs nothing for the VM: check libvirt jobs and the VM's volume.
- The domain is still missing when you look again.

### Release the pending create or clone

Only then clear `pendingHost` and check the old host once more:

```bash title="Terminal"
kubectl patch virtualmachines.infra.virtrigaud.io <name> -n <namespace> \
  --subresource=status --type=json \
  -p '[{"op":"remove","path":"/status/placement/pendingHost"}]'
```

For a held resize, set the size back in the spec. The reservation stays, see [resize](placement.md#resize). If the outcome stays uncertain, keep the record: it only reserves too much.

</div>

## Next

- [Placement](placement.md): reasons and policy.
- [Migrate into a clustered Provider](migrate.md): the migration conditions.
- [Security](../security/index.md): ownership and multi-tenancy.
