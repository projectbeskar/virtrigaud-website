---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Security model and multi-tenancy
description: What VirtRigaud enforces when several namespaces share a cluster and a Provider, the grants that open it up, and the RBAC the manager needs.
---

# Security model and multi-tenancy

Several teams, each in its own namespace, can manage VMs through shared Providers and one hypervisor account. Read this page before you give anyone a namespace.

## Trust model

The manager has cluster-wide rights on VirtRigaud resources, so it refuses a request unless a grant exists. That holds only if:

- Tenants can write VirtRigaud objects in their own namespaces, and nothing cluster-scoped.
- Only the manager and platform administrators can write the `status` of a `VirtualMachine` or `VMMigration`.
- Only administrators can read Secrets in a Provider's namespace. Those Secrets are the hypervisor credentials.
- Secrets are encrypted at rest in etcd, and your CNI enforces NetworkPolicy if you rely on it.

VirtRigaud does not defend against a cluster administrator, a compromised hypervisor, or side channels between VMs on shared hardware.

| A tenant with namespaced rights can | |
|---|---|
| Create `VirtualMachine`, `VMSnapshot`, `VMClone` and `VMMigration` in their namespace | [[yes]] |
| Use objects that are shared with their namespace | [[yes]] |
| Name any template or image that a shared Provider's account can read, in their own `VMImage` | [[yes]] |
| Use another namespace's objects without a grant | [[no]] |
| Bind to or delete a hypervisor VM they did not create | [[no]] |
| Re-point `spec.providerRef` after the VM is bound | [[no]] |
| Forge a [reserved key](#reserved-keys-and-the-admission-policy) | [[no]] |
| Raise the disk-size limit | [[no]] |

**Treat write access to `Provider` as a privileged right.** A Provider chooses the image, environment and security context of a pod that holds hypervisor credentials. Its fields and annotations decide who may use it, and what is adopted or orphaned.

## Share a Provider, VMClass or VMImage

A `VirtualMachine` can name a `Provider`, `VMClass` or `VMImage` in another namespace. The reference is refused unless that object shares itself with the VM's namespace through `spec.consumerNamespaceSelector`:

```yaml title="shared-provider.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: Provider
metadata:
  name: vsphere-prod
  namespace: virtrigaud-system
spec:
  type: vsphere
  endpoint: https://vcenter.example.com/sdk
  credentialSecretRef:
    name: vsphere-prod-credentials
  runtime:
    image: ghcr.io/virtrigaud/virtrigaud/provider-vsphere:{{ version }}
    service:
      tls:
        enabled: true
        secretRef:
          name: vsphere-prod-tls
  consumerNamespaceSelector:
    matchExpressions:
      - key: kubernetes.io/metadata.name
        operator: In
        values: ["team-a", "team-b"]
```

`VMClass` and `VMImage` have the same field, and each object grants only for itself. The tenant then adds the namespace to its references, for example `providerRef: {name: vsphere-prod, namespace: virtrigaud-system}`. See the [complete example](../../examples/shared-provider-consumer-namespaces.yaml).

| `spec.consumerNamespaceSelector` | Who may reference the object |
|---|---|
| Unset (default) | Its own namespace only |
| `{}` | Every namespace |
| `matchLabels` or `matchExpressions` | Its own namespace, plus every namespace whose labels match |

!!! warning "Sharing a Provider shares everything its account can read"
    A tenant who may use a Provider can write a `VMImage` that names any template or image file the Provider's hypervisor account can read. Share a Provider only with namespaces you trust with that, and limit the account to match.

Watch out for these:

- `{}`, `matchLabels: {}` and `matchExpressions: []` all select every namespace.
- `NotIn` and `DoesNotExist` also match namespaces created later. Use positive selectors.
- A namespace that is deleted and re-created under the same name matches again.
- Whoever can label a `Namespace` decides whether it matches. Where tenants can label their own (Capsule, HNC, Rancher projects), select on `kubernetes.io/metadata.name`, which the API server sets.

### When a reference is refused

The object reports `Ready=False` with reason `ConsumerNotAllowed`, and no provider call is made. A `VirtualMachine` then shows `status.phase: Failed`, even while it runs. The message is the same whether the object is missing or not shared.

To lift it, widen the selector or label the namespace. The manager re-checks within seconds, and every 5 minutes otherwise.

A VM needs all three grants to be created. Once it is bound, it still needs these:

| Operation | `Provider` | `VMClass` | `VMImage` |
|---|---|---|---|
| Describe, power on or off | [[yes]] | [[no]] | [[no]] |
| Resize to the class | [[yes]] | [[yes]] | [[no]] |
| Re-create a VM missing on its hypervisor | [[yes]] | [[yes]] | [[yes]] |

Removing a `Provider` share stops every operation on the VMs that use it, but deletes nothing. A delete is refused too and keeps the finalizer. Restore the grant, or set `virtrigaud.io/orphan-on-delete: "true"` or `virtrigaud.io/force-delete: "true"` on the VM. Both leave the VM on the hypervisor. On a clustered Provider they work only if the Provider carries `infra.virtrigaud.io/allow-consumer-orphan-on-delete: "true"`.

## Clone and migration targets in another namespace

A `VMClone` or `VMMigration` can create its VM in another namespace with `spec.target.namespace`. The target namespace must list the source namespaces in an annotation:

```bash title="Terminal"
kubectl annotate namespace team-b \
  infra.virtrigaud.io/allowed-source-namespaces="team-a, team-c"
```

- The value is a comma-separated list of exact names, with no wildcards. A namespace that is deleted and re-created inherits the grant.
- Without the grant the object reports `Ready=False` with reason `TargetNamespaceNotAllowed`, and nothing is created.
- The `Provider` and `VMClass` of the new VM must also select the target namespace, or the operation waits with `ConsumerNotAllowed`.
- Whoever can update a `Namespace` can grant. Keep `update` and `patch` on `namespaces` to platform administrators.
- These are always refused: a libvirt linked clone (`LinkedCloneCrossNamespace`), and a migration to a Proxmox VE (`ProxmoxCrossNamespaceTarget`) or clustered (`ClusteredTargetUnsupported`) Provider.

!!! warning "Creating a clone or a migration is read access to the source VM"
    Both copy the source's disk, and a clone also carries its cloud-init user-data. Grant `create` on `vmclones` and `vmmigrations` only to people trusted with the VMs in that namespace.

## Reserved keys and the admission policy

The manager records on a `VirtualMachine` where it came from: a migration, a clone or an adoption. A tenant who could forge those annotations could hijack a VM. The chart therefore installs a `ValidatingAdmissionPolicy` named `<release>-reserved-keys`, which lets only the manager add or change them. It runs in the API server, so it needs no webhook and works while the manager is down.

??? note "The reserved keys"
    Annotations: `virtrigaud.io/migration`, `virtrigaud.io/migration-claim`, `virtrigaud.io/migrated-from`, `virtrigaud.io/imported-disk-id`, `virtrigaud.io/disk-checksum`, `virtrigaud.io/migration-completed`, `virtrigaud.io/migration-completed-at`, `virtrigaud.io/clone`, `virtrigaud.io/clone-uid`, `virtrigaud.io/cloned-from`, `virtrigaud.io/adopted-host`, `virtrigaud.io/adopted-id`. Label: `virtrigaud.io/adopted`.

    Keys that users set are not reserved: `virtrigaud.io/orphan-on-delete`, `virtrigaud.io/force-delete`, `virtrigaud.io/create-outcome` and `infra.virtrigaud.io/placement-uid`.

Anyone else who creates a `VirtualMachine` with a reserved key, or adds or changes one, is refused. Removing a key is allowed.

```text title="Output"
ValidatingAdmissionPolicy 'virtrigaud-reserved-keys' with binding 'virtrigaud-reserved-keys'
denied request: annotation(s) virtrigaud.io/migration are reserved for the VirtRigaud manager
and cannot be added or changed
```

```yaml title="values.yaml"
admissionPolicy:
  reservedKeys:
    enabled: true          # default
    exemptUsernames: []    # for example a restore tool's identity
    exemptGroups: []       # for example a break-glass group
```

- **Restore tools** such as Velero re-create VMs with their annotations, and are refused. Add the tool to `exemptUsernames` before you restore.
- **A second VirtRigaud installation** in the cluster needs its manager's ServiceAccount (`system:serviceaccount:<namespace>:<name>`) in the list too.
- **Cluster administrators** are not exempt, `system:masters` included.
- **Before Kubernetes 1.30** the chart renders nothing, and anyone who can create `VirtualMachine`s can forge the keys. Restrict `create` and `update` there, or reserve the keys with Kyverno or Gatekeeper.
- **The identity that runs Helm** needs rights on `validatingadmissionpolicies` and `validatingadmissionpolicybindings`.

## What the providers check on the hypervisor

### Ownership

Every create stamps the VM's UID on the hypervisor VM. VirtRigaud binds to an existing VM only if the stamp carries the same UID. Otherwise the create fails with `ProviderConflict`, and the other VM is never touched.

| Provider | Where the stamp lives |
|---|---|
| vSphere | ExtraConfig keys `virtrigaud.owner.uid`, `.namespace`, `.name` |
| libvirt | `<virtrigaud:owner>` element in the domain metadata |
| Proxmox VE | A `virtrigaud.owner` line in the VM notes |

- Whoever can edit a VM on the hypervisor can rewrite its stamp. The hypervisor's permissions are the boundary.
- On Proxmox VE a VM with no stamp can count as the VM's own if its name matches. Give `VM.Allocate` where VirtRigaud's VMs live only to its tokens and your administrators.
- Do not point two VirtRigaud installations at one hypervisor.

### Images

A prepared image is reused only if its stamp matches the `VMImage`. VirtRigaud never adopts, overwrites or deletes another artifact of that name (`ArtifactConflict`). Give each tenant's Provider its own import location that nobody else can write to.

libvirt base images must be in `VIRTRIGAUD_LIBVIRT_IMAGE_DIRS` (default `/var/lib/libvirt/images`) and are always copied.

### User-data

A libvirt host keeps a VM's user-data in plaintext, in a private directory, for the life of the VM. See [Prepare a libvirt host](../providers/libvirt-host.md). On Proxmox VE, user-data needs a root SSH credential. See [Credentials](credentials.md).

### Disk size

A tenant can request disks of up to 64Ti. Set `manager.maxDiskSize`, for example `500Gi`, to cap every disk VirtRigaud creates or grows. A VM above it waits with `DiskSizeExceedsLimit`. A Provider can lower the limit with the annotation `infra.virtrigaud.io/max-disk-size`, never raise it. The limit is per disk: use hypervisor quotas for totals.

### Deleting a Provider

A `Provider` that a VM, snapshot, clone or migration still needs stays with `DeleteBlocked=True` and reason `ProviderInUse`. Delete the VMs first. `virtrigaud.io/force-delete: "true"` on the Provider releases it and leaves the hypervisor VMs running, unmanaged.

!!! danger "Delete a Provider's VMs before its namespace"
    Deleting a namespace also deletes the Provider's pod, and a finalizer cannot stop that. VMs that still need it are then held (`ProviderUnavailable`), and the namespace stays `Terminating`. Delete the VMs, and wait until they are gone, before you delete the namespace.

## RBAC the manager needs

The chart grants the manager a `ClusterRole` with no wildcards and no `cluster-admin`. Keep `rbac.scope` at `cluster`, its default: the manager watches every namespace and does not work with a namespaced `Role`. Add rules with `rbac.additionalRules`.

It can create, read and update Secrets in every namespace, so treat the manager's ServiceAccount as highly privileged.

??? note "The manager's rules"
    | Resources | Verbs |
    |---|---|
    | `virtualmachines`, `providers`, `vmsnapshots`, `vmmigrations` and their `/status`, `/finalizers` | create, delete, get, list, patch, update, watch |
    | `vmclones` and its `/status`, `/finalizers` | get, list, patch, update, watch |
    | `vmclasses` | create, get, list, patch, update, watch |
    | `vmimages`, `vmnetworkattachments`, `vmplacementpolicies`, `hostpools`, `vmsets` | get, list, watch, and writes to the `/status` of `vmimages`, `hosts`, `hostpools` and `vmsets` |
    | `hosts` | get, list, update, watch |
    | `secrets` | create, get, list, update, watch. It creates and updates only the host-inventory Secret of a clustered Provider, and never deletes. |
    | `services`, `serviceaccounts`, `deployments`, `persistentvolumeclaims` | create, delete, get, list, patch, update, watch |
    | `pods`, `namespaces` | get, list, watch |
    | `events` | create, patch |
    | `storageclasses`, five named CRDs | get |
    | `leases` | create, get, list, update |

Provider pods have no Kubernetes API access. Each runs under its own ServiceAccount with no bindings and no token, and gets its credentials as mounted files.

With `crdUpgrade.enabled` (default), a Helm hook Job applies the CRDs under its own short-lived ServiceAccount. Set it to `false` to apply the CRDs yourself.

The chart values `security.podSecurityProfile`, `security.tls.*` and `config.*` do nothing. Use `manager.securityContext` and the Provider's `spec.runtime.service.tls` instead.

## Next

- [Credentials](credentials.md): Secrets for each provider, External Secrets, rotation.
- [Transport security](tls.md): mTLS between the manager and the providers.
- [Network policies](network-policies.md): limit what the manager and providers can reach.
