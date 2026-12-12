<!--
Copyright (c) 2026 VirtRigaud Creators
SPDX-License-Identifier: Apache-2.0
-->

# VirtRigaud Documentation

Welcome to the VirtRigaud documentation. VirtRigaud is a Kubernetes operator for managing virtual machines across multiple hypervisors — VMware vSphere, Libvirt/KVM, and Proxmox VE — through a single declarative API.

## What VirtRigaud is

VirtRigaud lets you declare VMs the same way you declare Deployments. A `VirtualMachine` custom resource describes the desired VM (size, image, networks, disks, power state); a small set of controllers in the manager reconcile that desire against whichever hypervisor backs the namespace's `Provider`.

Hypervisor-specific logic does **not** run inside the manager. Each provider runs as its own gRPC server pod, and the manager talks to it over a stable proto contract (`proto/provider/v1/provider.proto`). This isolates hypervisor failures, lets providers be upgraded independently, and means a misbehaving provider cannot crash the rest of the operator.

## Architecture at a glance

```
                          ┌────────────────────────┐
                          │   Kubernetes API       │
                          │  VirtualMachine,       │
                          │  Provider, VMClass,    │
                          │  VMImage, VMNetwork-   │
                          │  Attachment, VM-       │
                          │  Snapshot, VMMigration,│
                          │  VMClone, VMSet,       │
                          │  VMPlacementPolicy,    │
                          │  Host, HostPool        │
                          └───────────┬────────────┘
                                      │ watch / status
                          ┌───────────▼────────────┐
                          │   virtrigaud-manager   │
                          │  (12 reconcilers)      │
                          │                        │
                          │  per-RPC interceptors: │
                          │   1. request-sent      │
                          │   2. metrics           │
                          │   3. CircuitBreaker    │
                          └───────────┬────────────┘
                                      │ gRPC (mTLS)
        ┌─────────────────────────────┼─────────────────────────────┐
        │                             │                             │
┌───────▼──────┐             ┌────────▼─────────┐          ┌────────▼────────┐
│ provider-    │             │ provider-        │          │ provider-       │
│ vsphere      │             │ libvirt          │          │ proxmox         │
│ (govmomi)    │             │ (SSH + virsh,    │          │ (REST API)      │
│              │             │  single host or  │          │                 │
│              │             │  clustered)      │          │                 │
└──────────────┘             └──────────────────┘          └─────────────────┘
        │                             │                             │
   vCenter / ESXi              KVM / QEMU host(s)             Proxmox VE host
```

One manager binary, one manager Dockerfile (consolidated in v0.3.6), and one gRPC client per Provider CR. Each outbound RPC passes through three unary client interceptors: a request-sent interceptor (tells a call that never left the manager from one whose outcome is unknown), a metrics interceptor (per-RPC latency and status-code counter) and a CircuitBreaker interceptor (one breaker per Provider CR). Provider connections require mTLS unless the Provider CR explicitly opts out.

## Quick Navigation

### Getting Started
- [15-Minute Quickstart](getting-started/index.md) - Get up and running quickly
- [Installation Guide](getting-started/install-helm-only.md) - Helm installation instructions
- [Basic VM Example](getting-started/basic-vm-example.md) - Create your first VM
- [Helm CRD Upgrades](getting-started/helm-crd-upgrades.md) - Managing CRD updates

### Guides
- [Provider Guides](guides/index.md) - Overview and provider setup
- [Provider Capabilities Matrix](providers/providers-capabilities.md) - Feature comparison
- [Advanced Topics](guides/advanced/advanced-lifecycle.md) - Advanced VM operations
- [Security Model and Multi-Tenancy](guides/security-model.md) - Ownership, cross-namespace grants, admission policy
- [VM Status Reference](guides/vm-status.md) - Phases, conditions, reasons and held provider calls

### Provider-Specific Guides
- [vSphere Provider](providers/vsphere.md) - VMware vCenter/ESXi integration
- [Libvirt Provider](providers/libvirt.md) - KVM/QEMU virtualization
- [Proxmox VE Provider](providers/proxmox.md) - Proxmox Virtual Environment
- [Provider Tutorial](providers/tutorial.md) - Build your own provider
- [Provider Versioning](providers/versioning.md) - Version management

### Advanced Topics
- [VM Lifecycle Management](guides/advanced/advanced-lifecycle.md) - Advanced VM operations
- [Nested Virtualization](guides/advanced/nested-virtualization.md) - Run hypervisors in VMs
- [Graceful Shutdown](guides/advanced/graceful-shutdown.md) - Proper VM shutdown handling
- [VM Snapshots and Revert](guides/vm-snapshots.md) - Take a snapshot and revert a VM to it
- [Clustered Libvirt (Experimental)](guides/clustered/index.md) - One Provider in front of several libvirt hosts: [placement](guides/clustered/placement.md), [operations](guides/clustered/operations.md), [backup and restore](guides/clustered/backup-restore.md)
- [Remote Providers](guides/advanced/remote-providers.md) - Provider architecture

### Operations
- [Overview](operations/index.md) - Operations guide
- [Observability](operations/observability.md) - Monitoring and metrics
- [Security](operations/security.md) - Security best practices
- [Resilience](operations/resilience.md) - High availability and fault tolerance
- [Upgrade Guide](operations/upgrade.md) - Version upgrade procedures
- [vSphere Hardware Versions](operations/vsphere-hardware-version.md) - Hardware compatibility

### Security Configuration
- [Bearer Token Authentication](providers/security/bearer-token.md)
- [mTLS Configuration](providers/security/mtls.md)
- [External Secrets](providers/security/external-secrets.md)
- [Network Policies](providers/security/network-policies.md)

### References
- [Custom Resource Definitions](references/crds.md) - Complete API reference
- [CLI Tools Reference](references/cli-tools.md) - Command-line interface guide
- [CLI API Reference](api-reference/cli.md) - Detailed CLI documentation
- [Metrics Catalog](api-reference/metrics.md) - Available metrics
- [Provider Catalog](references/catalog.md) - Available providers
- [Full CRD Reference](references/generated-crd-docs.md) - Generated field-level schema
- [Provider gRPC API Guide](references/grpc-api-guide.md) - How the manager uses the contract and what changed in v0.4.0
- [Provider gRPC API](references/grpc-api.md) - Generated manager-to-provider contract

### Development
- [Overview](development/index.md) - Development guide
- [Building Locally](development/building-locally.md) - Build from source
- [Contributing Guide](development/contributing.md) - Contribution guidelines
- [Testing Locally](development/testing-locally.md) - Local testing

### Examples Directory
- [Example README](examples/index.md) - Overview of all examples
- [Advanced Examples](examples/advanced/index.md) - Snapshots, reconfigure, cloning, task tracking
- [Clustered libvirt example](guides/clustered/index.md#complete-first-setup) - Provider, HostPool, Hosts and a first VM
- [Shared Provider example](examples/shared-provider-consumer-namespaces.yaml) - `consumerNamespaceSelector` for multi-tenant clusters
- [Security configuration](operations/security.md) - Credentials, mTLS and network policy examples

## Custom Resources

VirtRigaud v0.4.2 ships **12 Custom Resource Definitions** in the `infra.virtrigaud.io/v1beta1` API group:

| Kind | Purpose |
|---|---|
| `VirtualMachine` | Desired state of a single VM (image, class, networks, disks, power state). `spec.snapshot.revertToRef` reverts it to a `VMSnapshot`. |
| `Provider` | Connection details for a hypervisor (vSphere / Libvirt / Proxmox) and its provider-server Deployment. `spec.topology: cluster` (libvirt only) fronts several hosts; `spec.consumerNamespaceSelector` shares it with other namespaces. |
| `VMClass` | Reusable sizing template (CPU, memory, firmware). Can be shared with other namespaces through `spec.consumerNamespaceSelector`. |
| `VMImage` | Reference to a hypervisor template / OVA / cloud image. Can be shared with other namespaces through `spec.consumerNamespaceSelector`. |
| `VMNetworkAttachment` | Logical network the VM attaches to (resolved per-provider). |
| `VMSnapshot` | A point-in-time snapshot of a VirtualMachine. |
| `VMMigration` | Inter-provider VM migration (export → import) through S3 or NFS staging (a legacy PVC backend also exists). |
| `VMSet` | Replica-set of identical VMs. CRD available; controller stub only — `Ready=False/ControllerNotImplemented` in v0.4.2. |
| `VMPlacementPolicy` | Placement / anti-affinity rules. Applied via `VirtualMachine.spec.placementRef`; the clustered libvirt scheduler uses it as its constraint language. There is no standalone controller. |
| `VMClone` | One-shot clone of an existing VM (vSphere, Proxmox and Libvirt). Only vSphere makes linked clones; libvirt and Proxmox serve full clones and refuse a linked one (`LinkedCloneUnsupported`). |
| `Host` | One hypervisor host behind a clustered libvirt Provider, with its live capacity and health in `status`. |
| `HostPool` | A group of `Host`s under one clustered Provider, with scheduling strategy and overcommit policy. `status` counts total, ready and schedulable hosts. |

The manager also runs a `VMAdoption` reconciler (not a CRD — it reconciles `Provider` resources annotated with `virtrigaud.io/adopt-vms: "true"`, discovers VMs the hypervisor already owns, and creates `VirtualMachine` CRs labelled `virtrigaud.io/adopted=true` for them, plus an `adopted-Ncpu-Nmb` `VMClass` per unique sizing). Adoption skips templates and image artifacts, and, since v0.4.0, VMs whose owner stamp names no `VirtualMachine` in this cluster. See the [generated CRD reference](references/generated-crd-docs.md) for the full schema.

## Version Information

This documentation covers **VirtRigaud v0.4.3**, the current release. The generated [CRD](references/generated-crd-docs.md) and [gRPC](references/grpc-api.md) references are generated from the `v0.4.2` tag (v0.4.3 changes no CRD or gRPC message).

!!! warning "Upgrading from v0.4.2"
    v0.4.3 changes no CRD, but the Helm repository URL and the image namespace changed, and image signatures now come from a new signer identity. Replace the Helm repository entry, allow `ghcr.io/virtrigaud/virtrigaud/`, update signature policies, and set `spec.runtime.image` on each Provider. Read [Upgrading from v0.4.2 to v0.4.3](operations/upgrade.md#upgrading-from-v042-to-v043) first.

!!! warning "Upgrading from v0.4.1 or a v0.4.2 release candidate"
    v0.4.2 adds one optional status field (`status.placement.resizeReservation`), so the CRDs must be installed before the manager, and two manager flags. Upgrade the chart with `--reset-then-reuse-values` and override any image tag you pinned, roll each `Provider`'s `spec.runtime.image` yourself (Helm does not change it; roll the vSphere providers together with the manager), and **do not roll back to v0.4.1 while a clustered VM holds a resize reservation**. Read [Upgrading from v0.4.1 to v0.4.2](operations/upgrade.md#upgrading-from-v041-to-v042) first.

!!! warning "Upgrading from v0.4.0"
    v0.4.1 has no CRD schema change and the same roll order, but a Proxmox Provider whose VMs carry user-data now needs SSH credentials in its Secret, libvirt VMClasses with `firmware: UEFI` now make UEFI VMs, and secrets set in a `VMClone`'s `spec.customization` on v0.4.0 or earlier should be rotated. Read [Upgrading from v0.4.0 to v0.4.1](operations/upgrade.md#upgrading-from-v040-to-v041) first.

!!! warning "Upgrading from v0.3.11"
    v0.4.0 is a security-hardening release with breaking changes (cross-namespace references need a grant, `spec.providerRef` is immutable once bound, vSphere needs a new vCenter privilege, libvirt hosts need a seed directory, and more). Read the [Upgrade Guide](operations/upgrade.md) and [Helm CRD Upgrades](getting-started/helm-crd-upgrades.md) before upgrading.

### Recent Releases

- **v0.4.3** — *Maintenance release and repository move.* A maintenance release of v0.4.2; changes no CRD, no gRPC message, no manager flag and no RBAC rule. It updates the Go toolchain (1.26.12), `golang.org/x/net`, OpenTelemetry and `klauspost/compress` for security advisories, fixes the finalizer handling of a provider `Delete` that answers with a task and makes `TaskStatus` without a task reference an `InvalidArgument` error, and follows the move of the project to the VirtRigaud GitHub organisation: the repository is `github.com/VirtRigaud/virtrigaud`, the Helm repository is `https://virtrigaud.github.io/virtrigaud`, and images are under `ghcr.io/virtrigaud/virtrigaud/` (set `spec.runtime.image` on each Provider). Go module paths are unchanged. [Upgrade guide](operations/upgrade.md#upgrading-from-v042-to-v043), [release notes](https://github.com/virtrigaud/virtrigaud/releases/tag/v0.4.3).
- **v0.4.2** — *Control-plane scalability, clustered admission safety and Provider fault isolation.* A patch release of v0.4.1; changes no API field's meaning and no gRPC message; adds the optional `VirtualMachine` status field `status.placement.resizeReservation` and two manager flags. It ships the code of v0.4.2-rc2. [Release notes](https://github.com/virtrigaud/virtrigaud/releases/tag/v0.4.2).
    - **Less control-plane load.** Running VMs are polled every 2 minutes (5 when powered off) instead of every 10 seconds, unchanged status is not rewritten, a provider connection is validated once instead of on every reconcile, a clustered Provider's VM counts and Host capacity are read from indexes instead of full scans, and a new VM is described as soon as its `Create` is recorded. The figures in the release notes come from a test environment with a fake provider and from microbenchmarks, not from production clusters.
    - **Admission safety on clustered Providers.** A placement is released only on evidence; an admitted resize-up is reserved durably (`status.placement.resizeReservation`, `Reconfiguring=True/ResizeReserved`) before it is sent and released only on a confirmed `Reconfigure`; an admission inherited from an earlier manager is checked again before it is executed (`InheritedAdmissionOverCapacity`); a VM whose size cannot be established is never counted at a guessed size. See [Clustered placement](guides/clustered/placement.md).
    - **Fault isolation.** One VM's backend failures no longer open its Provider's circuit breaker and block the Provider's healthy VMs ([#472](https://github.com/virtrigaud/virtrigaud/issues/472), found while qualifying rc1 and fixed in rc2); a Provider that does not answer still opens it. The vSphere provider logs in to vCenter again on its own after an outage. See [Resilience](operations/resilience.md#circuit-breaker).
    - **Configurable client rate limits.** `--client-qps` and `--client-burst` (chart `manager.clientQPS`, `manager.clientBurst`), defaults unchanged at 20 and 40.
    - **Security update.** `golang.org/x/net` v0.62.0 in every Go module and binary (CVE-2026-78661, CVE-2026-97045; no vulnerable function reachable from VirtRigaud code); the CRD-hook image ships `kubectl` 1.35.10. Some findings remain: see [Security](operations/security.md#release-v042-dependency-and-image-findings).
    - **Rollback.** Do not roll back to v0.4.1 while a clustered VM holds a resize reservation, and roll the manager and the chart back together. See [Rolling back to v0.4.1](operations/upgrade.md#rolling-back-to-v041).
- **v0.4.1** — *Proxmox cloud-init user-data, libvirt platform features, and CLI tools that perform the operations they document.* A patch release of v0.4.0; the CRDs have no schema change.
    - **Proxmox: the whole user-data reaches the guest.** The provider builds a NoCloud seed on the PVE node over SSH, so `users`, `write_files`, `packages`, `runcmd` and every other cloud-config key apply, as on libvirt and vSphere. **This needs SSH credentials in the Provider's Secret and is breaking for Proxmox users whose VMs carry user-data.** The seed is kept out of the boot order; a clone gets a seed of its own and the class's memory; linked clones are no longer advertised; the loser of a VMID race is answered "not performed" and retried. See [Proxmox](providers/proxmox.md#cloud-init-the-nocloud-seed).
    - **libvirt platform.** Secure boot, VT-d, nested virtualization and VMs with several network interfaces work on libvirt 10. **`firmware: UEFI` is honoured now** (it was ignored), so check your VMClasses before you roll the libvirt provider; the host needs an OVMF package. See [libvirt firmware](providers/libvirt.md#firmware-secure-boot-and-platform-features).
    - **Controller and Provider status.** A refused `VirtualMachine` create is retried on a backoff (30 seconds doubling to 10 minutes) and at once when its inputs change, with new condition and `CreateBackoff` messages; a provider's answer survives a status-write conflict; `Provider.status.reportedCapabilities` is read again after a provider roll, and `ProviderAvailable` and `status.healthy` follow the ready replicas.
    - **libvirt snapshots.** A snapshot whose overlay file is already on the host is refused for good, and "not performed" snapshot and revert answers are retried.
    - **Security.** A `VMClone`'s unused customization secrets are no longer sent to the provider (rotate any real value you set); staging locations are redacted from every provider and manager log; libvirt create-from-URL downloads with `curl` with the URL off the host's command line.
    - **Tooling.** `vcts run` runs the conformance tests, `virtrigaud-loadgen` performs real power, reconfigure, snapshot and clone operations and enforces `vmCount`, `vrtg-provider init --type proxmox` scaffolds a Proxmox provider, and the `sdk` and `proto` Go modules are tagged with each release. The `virtrigaud-provider-runtime` chart is deprecated. See the [upgrade notes](operations/upgrade.md#upgrading-from-v040-to-v041).
- **v0.4.0** — *Security hardening, clustered libvirt providers and snapshot revert.*
    - **Clustered libvirt providers (experimental, opt-in).** `Provider.spec.topology: cluster` fronts several libvirt hosts registered as `Host` resources in a `HostPool`. A placement scheduler (using `VMPlacementPolicy`) picks a host per VM, and every later call is routed to that VM's host and checked against its owner stamp. Create, describe, delete, power, reconfigure, snapshot, full clone and S3/NFS export work across hosts; a `VMMigration` can target a clustered Provider. Host-to-host migration is not implemented. A clustered Provider runs one replica, so a rollout is a short outage.
    - **Snapshot revert.** `VirtualMachine.spec.snapshot.revertToRef` now reverts the VM (before, the field was accepted and ignored). The VM must be powered off; progress is in `status.snapshotRevert` and the `SnapshotReverted` condition. On libvirt a revert needs a snapshot taken with the VM powered off.
    - **Security hardening.** VM ownership stamps and fail-closed ownership checks on vSphere, libvirt and Proxmox; cross-namespace `Provider`/`VMClass`/`VMImage` references need `spec.consumerNamespaceSelector`; cross-namespace clone and migration targets need a grant; a `ValidatingAdmissionPolicy` (Kubernetes 1.30+) reserves the manager-owned annotations; a `Provider` that is still in use is not deleted from under its VMs (ADR-0010); identity-safe image preparation (ADR-0009); private libvirt cloud-init seeds; a `VMMigration` acts only on the target VM it created; pod `/tmp` size limits; an opt-in administrator disk-size limit (`manager.maxDiskSize`); shell-quoted and XML-escaped libvirt commands and definitions.
    - **Behaviour changes.** `spec.providerRef` is immutable once a VM is bound (use `virtrigaud.io/orphan-on-delete: "true"` to detach); a libvirt VM without `spec.userData` gets no default login; libvirt linked clones are disabled; `powerOn` on `VMClone` and `VMMigration` is honored (default `false`); libvirt `Reconfigure` reports a change that needs a restart as such (`Reconfiguring=True/RestartRequired`); `status.ips` lists only reachable addresses; `status.phase` is set on every VM.
    - **Proxmox.** The bridge, VLAN tag, NIC model and static IP of a VM's networks are applied; the cloud-init drive is placed on the VM's disk storage; imports of a migrated disk are accepted only from the VM's own verified migration stage.
    - **Operations.** A provider call whose outcome is unknown is held for an operator instead of being re-sent blindly (`SnapshotOutcomeUnknown`, `ExportOutcomeUnknown`, `ImportOutcomeUnknown`); a delete held for an unreachable clustered host says so (`DeleteBlocked`/`HostUnreachable`); new metrics `virtrigaud_host_committed_cpu` and `virtrigaud_host_committed_memory_mib`; the gRPC contract gains host inventory (`ListHosts`, `GetHostInfo`), `TransferOwner`, `DeleteStagedDisk` and `DeleteLandedDisk` (see [Provider gRPC API](references/grpc-api.md)).
- **v0.3.11** — *NFS cross-hypervisor migration staging backend (ADR-0006 Slice 4).*
    - **Second storage-agnostic `VMMigration` backend: NFS (#236).** Alongside the S3 backend, the disk can now be staged on an **NFS export** and moved with `qemu-img`'s native transport — no PVC, no relay, no S3 credentials. Lab-validated for libvirt ⇄ libvirt, libvirt ⇄ vSphere and libvirt ⇄ Proxmox VE; vSphere ⇄ Proxmox VE over NFS was not run.
    - **Per-provider NFS transport.** libvirt (host-side) and vSphere (pod-side) use qemu-img's `nfs://` libnfs driver; **Proxmox kernel-mounts** the export because `pve-qemu-kvm` ships no libnfs driver.
    - **`nfs.uid` / `nfs.gid` are effectively mandatory for cross-provider migrations** (AUTH_SYS authorizes by the numeric uid/gid each leg presents); set them to the export owner. The staged object is a single flat file in the export root.
    - **Proxmox now advertises `s3` *and* `nfs`** (not PVC: its disks live on the node, unreachable by a pod-mounted PVC). Every pair among the three hypervisors was validated over S3, and five pairs over NFS. See the [VM Migration User Guide](migration/user-guide.md).
- **v0.3.9** — *Libvirt online operations + clone + image-prepare + memory snapshots on all three providers.*
    - **Libvirt online CPU/memory reconfigure (#203).** `virsh setvcpus/setmem --live` with no power-cycle for VMs created with `cpuHotAddEnabled`/`memoryHotAddEnabled` on the VMClass (4× headroom, 64-vCPU cap). Lab-proven.
    - **Libvirt online disk expansion (#201).** `virsh blockresize` + best-effort in-guest FS grow. Grow-only; no power-cycle. Lab-proven.
    - **Libvirt memory snapshots (#202).** RAM-inclusive checkpoints on running VMs. Stopped VM downgrades to disk-only with a WARN.
    - **Libvirt clone (#153) + clone hardening (#208/#221).** Full and linked (qcow2 overlay) clones, same-provider. UEFI nvram re-pointed per clone; hot-add headroom preserved across class-override clones.
    - **End-to-end image preparation (#154).** `VMImage.spec.prepare` drives lazy VM-create-time image import on libvirt, vSphere (OVA/OVF), and Proxmox. `prepare.onMissing: Fail` holds VM creation with `WaitingForDependencies` until the image is ready.
    - **Proxmox export compression (#219).** `ExportDisk` honors `Compress` for qcow2 targets.
    - **Memory snapshots on all three providers.** vSphere (#200): `CreateSnapshot(memory=true)`; libvirt (#202): `snapshot-create-as`; Proxmox: PVE-native.
- **v0.3.8** — *VMClone MVP + VMSet stub + secure-by-default chart.*
    - **VMClone controller (MVP).** Full and linked clones functional via `VMClone` CRD (vSphere and Proxmox; libvirt added in v0.3.9).
    - **VMSet: CRD defined, controller not yet active.** A `VMSet` resource is accepted but emits `Ready=False / Reason=ControllerNotImplemented`.
    - **Chart (#173): providers disabled by default.** Opt-in via `providers.<type>.enabled=true`.
- **v0.3.7** — mTLS enforcement, multi-arch images, circuit-breaker metrics.
- **v0.3.6** — Observability + supply-chain release (CircuitBreaker, G7 metrics, H1 build consolidation, Go 1.26 floor, OTel CVE fixes).
- **v0.3.5** — Observability G-track foundation (RPC metrics, error counters, reconcile metrics).
- **v0.3.3** — Changelog organisation with versioned release headers.
- **v0.2.3** — Provider feature parity: Reconfigure, Clone, TaskStatus, ConsoleURL.

See [CHANGELOG.md](https://github.com/virtrigaud/virtrigaud/blob/main/CHANGELOG.md) for the complete version history.

## Provider Status

| Provider | Status | Maturity | Documentation |
|----------|--------|----------|---------------|
| vSphere | Production Ready | Stable | [Guide](providers/vsphere.md) |
| Libvirt/KVM (single host) | Production Ready | Stable | [Guide](providers/libvirt.md) |
| Libvirt/KVM (clustered, `topology: cluster`) | Opt-in | Experimental | [Guide](guides/clustered/index.md) |
| Proxmox VE | Production Ready | Beta | [Guide](providers/proxmox.md) |
| Mock | Complete | Testing | [providers/tutorial.md](providers/tutorial.md) |

## Support

- **GitHub Issues**: [github.com/virtrigaud/virtrigaud/issues](https://github.com/virtrigaud/virtrigaud/issues)
- **Discussions**: [github.com/virtrigaud/virtrigaud/discussions](https://github.com/virtrigaud/virtrigaud/discussions)

## Quick Links

- [Main README](https://github.com/virtrigaud/virtrigaud#readme) - Project overview
- [CHANGELOG](https://github.com/virtrigaud/virtrigaud/blob/main/CHANGELOG.md) - Version history
- [Contributing](https://github.com/virtrigaud/virtrigaud/blob/main/CONTRIBUTING.md) - How to contribute
- [License](https://github.com/virtrigaud/virtrigaud/blob/main/LICENSE) - Apache License 2.0
