---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Placement on a clustered Provider
description: How VirtRigaud chooses a libvirt host for a VM, what a VMPlacementPolicy does, and what each Unschedulable reason means.
---

# Placement on a clustered Provider

On a [clustered libvirt Provider](index.md) the manager chooses a host for each new `VirtualMachine`. It filters the hosts, then ranks the ones that pass. This happens **once, when the VM is created**. A placed VM is never moved.

## What the scheduler uses

- The CPU and memory of the `VMClass`, with any `spec.resources` override.
- The `Host` objects in the **Provider's** namespace, with their live `status`.
- The Provider's one `HostPool`: `strategy` and `overcommit`.
- The VM's networks: `networkName` of each `VMNetworkAttachment`, or `bridge.name` when that is empty.
- The VM's `spec.placementRef`, a `VMPlacementPolicy` in the **VM's** namespace.

### Filters

A host must pass every filter. They run in this order, and the first that fails is the category counted in the [`Unschedulable` message](#unschedulable-and-related-reasons).

| Filter and category in the message | Rule and fix |
|---|---|
| `host excluded for this VM` | The host is in `status.placement.excludedHosts`. See [excluded hosts](#excluded-hosts). |
| `not the host the VM's disk was imported to` | A migration target runs only where its disk landed. |
| `host not Ready` | `Host.status.health` must be `Ready`. See [troubleshooting](operate.md#troubleshooting). |
| `host cordoned (schedulable=false)` | Uncordon the host. A `Host` being deleted counts as cordoned. |
| `host not in hard host allow-list`, `host in hard excluded-hosts list` | `hard.hosts` and `hard.excludedHosts` of the policy. |
| `host labels do not match hard nodeSelector` | Add the label to `Host.spec.labels`, not `metadata.labels`. |
| `host does not have a required network` | Add `net.virtrigaud.io/<network>: "true"` to `Host.spec.labels`, one per network. |
| `host missing a required CPU feature` | Compare the policy with `Host.status.cpuFeatures`. |
| `host below a required minimum-per-host resource` | Lower the policy's `min...PerHost`, or add a larger host. |
| `insufficient storage for the VM's disk` | Migration targets only: free space in the host's `default` pool. |
| `insufficient CPU capacity`, `insufficient memory capacity` | Delete or shrink VMs, add a host, raise `overcommit`, or use a smaller class. |
| `host not in the strict host-affinity set`, `host at the strict host-anti-affinity VM cap`, `host does not satisfy a required VM-affinity term`, `host runs a strict anti-affine VM` | Fix the policy, raise `maxVMsPerHost`, add hosts, or make the rule preferred. |

The scheduler does not check for a storage pool, a machine type, the base image or firmware. A `VMClass` with `firmware: UEFI` or secure boot needs the OVMF package on **every** host that can be chosen. On a host without it, the create fails with `ValidationError` and the VM stays bound to that host.

### Scoring

Hosts that pass are ranked by, in order:

1. The sum of the policy's soft scores. Higher wins.
2. The pool's `strategy`. `Spread` (default) prefers the most free memory, then the most free CPU, then the fewest VMs of the VM's namespace. `BinPack` prefers the tightest host that still fits.
3. Host name, in ascending order.

### Committed capacity

```text
free = allocatable x overcommit ratio - committed
```

- `allocatable` is the host's total logical CPUs and memory from `Host.status`. A host that has not reported yet fits nothing.
- The overcommit ratio defaults to `1.0`. If you lower it below what is committed, the host gets no new VM until enough leave.
- `committed` counts every VM of this Provider, in every namespace, that is bound to the host or pending on it. A VM being deleted counts until its finalizer is gone.
- A VM whose class enables memory hot-add counts at **4 times** its memory. Every VM counts at least 1 vCPU and 128 MiB.
- Domains that VirtRigaud does not manage are **not** counted. To keep room for them, set a ratio below 1, such as `memory: "0.9"`, or cordon the host.

??? note "A VMClass that was deleted can stop all placements"
    A placed VM whose `VMClass` is gone, or no longer shared with its namespace, counts from its recorded size. If no size was recorded, every capacity decision on that Provider is refused and retried. The manager logs `placed VirtualMachine has no recorded size and its VMClass cannot be resolved`. Restore the class or its grant. Running VMs are not affected.

### Resize

Growing a VM is checked against its own host. The new size is reserved in `status.placement.resizeReservation` before the change is sent.

| `Reconfiguring` reason | Meaning |
|---|---|
| `True/ResizeReserved` | The new size is reserved and the change is being made. |
| `False/InsufficientHostCapacity` | It does not fit, and the VM keeps its size. Retried after 30 seconds, 1 minute, then every 2 minutes. |
| `ShrinkPendingPowerOff` | A shrink waits until the VM is off. VirtRigaud never powers it off for you. |
| `RestartRequired` | The running domain cannot take the change. It applies at the next power cycle. |
| `ProviderLacksHonestReconfigure` | The provider image is too old. Upgrade it. |

!!! warning "A withdrawn resize can keep its reservation"
    Setting the size back in the spec may not release the reservation, which keeps counting against the host. This happens after `ValidationError`, `InsufficientHostCapacity`, `InheritedAdmissionOverCapacity` or `ResizeReserved`.

    The next confirmed resize, or deleting the VM, releases it. You cannot clear it by hand. The cost is reserved capacity, never an overbooked host.

After a manager restart, a pending create, clone or resize is checked again. One that no longer fits is held with `InheritedAdmissionOverCapacity` until there is room. See [recover a held admission](operate.md#an-admission-held-with-inheritedadmissionovercapacity).

## VMPlacementPolicy

A VM uses a policy from its own namespace with `spec.placementRef: {name: spread-web}`. While the policy is missing, the VM stays at `Provisioning=False/PlacementPolicyNotFound`.

```yaml title="placement-policy.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: VMPlacementPolicy
metadata:
  name: spread-web
  namespace: virtrigaud-system
spec:
  hard:
    excludedHosts: ["host-c"]
    nodeSelector:
      topology.virtrigaud.io/rack: "r7"
  soft:
    hosts: ["host-a"]
  antiAffinity:
    vmAntiAffinity:
      requiredDuringScheduling:
        - topologyKey: kubernetes.io/hostname   # required by the schema, ignored
          labelSelector:
            matchLabels:
              app: web
  resourceConstraints:
    minCPUPerHost: 8
```

VM terms match the `metadata.labels` of other VMs. Here a second VM labelled `app: web` cannot land on a host that already runs one.

Only these fields have an effect on a clustered Provider:

| Field | Effect |
|---|---|
| `hard.hosts`, `hard.excludedHosts` | Hard filter on `Host` names. `hosts` is an allow-list when non-empty. |
| `hard.nodeSelector` | Hard filter against `Host.spec.labels`. |
| `soft.hosts`, `soft.excludedHosts`, `soft.nodeSelector` | Score +50 per host listed, -50 per host excluded, +10 per matching entry. |
| `resourceConstraints.requiredFeatures`, `preferredFeatures` | Hard filter, or +10 per feature present. |
| `resourceConstraints.min...PerHost` | Hard filter against raw allocatable CPU, memory and free `default`-pool space. |
| `affinity.hostAffinity` | `enabled: true`: hosts in `preferredHosts` score +100. With `scope: strict`, other hosts are filtered out. |
| `antiAffinity.hostAntiAffinity` | `enabled: true`: a host at `maxVMsPerHost` (default 1) scores -100. With `scope: strict` it is filtered out. Only VMs of the new VM's own namespace count. |
| VM affinity and anti-affinity | `requiredDuringScheduling` terms are hard. `preferredDuringScheduling` terms add or subtract the term's `weight`. |

- VM terms work per host. `topologyKey`, `namespaces` and `namespaceSelector` are ignored, and only VMs in the new VM's namespace are matched.
- Express a rack or zone as a `Host` label and select it with `hard.nodeSelector`. To pin a VM, use `hard.hosts`.
- A policy is read when a VM is scheduled. An edit never moves a placed VM. An unschedulable VM sees it within 2 minutes.

??? note "Fields that are accepted and ignored"
    `priority`, `weight`, `maxCPUUtilization` and the other utilization limits, all of `securityConstraints`, and the cluster, datastore, folder, resource pool, zone, region, toleration and network fields. `VirtualMachine.spec.placement` does not influence the host choice either. The policy's `status` is never written.

## How a placement is recorded

```yaml title="status.placement"
status:
  placement:
    host: host-a
    pool: pool-a
    reason: 'selected host "host-a" via Spread strategy ...'
    pendingHost: host-a          # only while a create is unconfirmed
    pendingResources: {cpu: 2, memoryMiB: 2048}
    excludedHosts: [host-b]      # only after a name conflict
```

!!! warning "Never grant tenants write access to `virtualmachines/status`"
    The capacity accounting trusts it.

The manager writes `pendingHost` before it sends the create, and replaces it with `host` when the provider confirms (`Placed=True/Bound`).

- A retry always goes to the same `pendingHost`, because a domain may already exist there. If that host is unreachable, the VM waits with `Placed=False/HostUnavailable`.
- While `pendingHost` is set, `spec.classRef` and `spec.resources` cannot change. Once the VM is bound, `spec.providerRef` cannot change.
- If you edit the `VMClass` so that the pending create would be larger, it is not sent (`PendingSizeGrew`). Restore the class or delete the VM.

### Excluded hosts

If the chosen host already has a domain of the same name that this VM does not own, the manager adds the host to `excludedHosts` (at most 16), sets `Placed=False/HostExcluded` and chooses another. If every host is excluded, the VM shows `AllHostsExcluded`. Remove the conflicting domain or rename the VM, then clear the list:

```bash title="Terminal"
kubectl patch virtualmachines.infra.virtrigaud.io <name> -n <namespace> \
  --subresource=status --type=json \
  -p '[{"op":"remove","path":"/status/placement/excludedHosts"}]'
```

If the domain belongs to an earlier VM with the same namespace and name, the VM is held at `RestorePending` instead. See [restore and re-attach](operate.md#restore-and-re-attach).

## Unschedulable and related reasons

When no host fits, the VM gets `Placed=False` and `Provisioning=False`, both with reason `Unschedulable`:

```text title="Message"
no feasible host in pool "pool-a": no feasible host: 0 of 3 candidate host(s) passed the filters
[insufficient CPU capacity: 3]; requested 4 vCPU and 4096 MiB, which exceeds the free capacity
of every candidate host
```

The message counts the hosts that each [filter](#filters) rejected. It names no host or capacity figure: those are in the manager log (verbosity 1) and the [committed-capacity metrics](operate.md#metrics-and-alerts). `pool has no candidate hosts` means that no `Host` names this Provider and pool: fix its `providerRef` and `poolRef`.

The VM is retried after 30 seconds, 1 minute, then every 2 minutes, so freed capacity is noticed within 2 minutes.

Other reasons on `Provisioning` or `Placed`:

| Reason | Meaning |
|---|---|
| `NoHostPool`, `MultipleHostPools` | Zero or several pools name the Provider. Keep exactly one. |
| `PlacementPolicyNotFound`, `PlacementError` | The policy is missing, or an overcommit ratio or label selector is malformed. Retried every 30 seconds. |
| `CreatePending` | The provider has not confirmed the create yet. |
| `HostUnavailable` | The VM's host is unreachable. See [a host that stops answering](operate.md#a-host-that-stops-answering). |
| `Unbound` | A provider ID but no confirmed host, for example after a restore dropped the status. Rechecked every 30 seconds. |
| `RestorePending`, `OwnDomainOnAnotherHost` | See [restore and re-attach](operate.md#restore-and-re-attach). |
| `VMMissingOnHost` (`Ready=False`) | The host reports no domain. The VM is not re-created. Restore the domain, or delete and re-create the `VirtualMachine`. |
| `PlacementTopologyMismatch` (`Ready=False`) | The VM was placed on a cluster, but its Provider is not clustered. No call is made. |

## Limits to plan around

- Tenants share the pool with no quota.
- Placement decisions are made one at a time per Provider.
- After you withdraw a refused resize, the `InsufficientHostCapacity` condition stays until the next resize.
- `VMClass.spec.cpu` is 1 to 128, and memory is below about 90.9 TiB.

## Next

- [Operate a cluster](operate.md): host failure, cordon and recovery.
- [Clustered libvirt](index.md): the first VM checklist.
- [Create a VM](../vms/create.md): classes, images and networks.
