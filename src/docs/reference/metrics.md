---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Metrics reference
description: Every virtrigaud_* Prometheus metric, with its type, labels, label values and the process that exposes it.
---

# Metrics reference

Every `virtrigaud_*` metric family. How to scrape them, and what to alert on, is in [Metrics, alerts and logs](../operate/observability.md).

The manager serves `/metrics` on port 8080. The libvirt, vSphere and Proxmox VE provider pods serve it on port 8080 too, with only the families marked *provider*. A series appears when it is first written.

| Family | Type | Labels | Exposed by |
|---|---|---|---|
| `virtrigaud_build_info` | Gauge | `version`, `git_sha`, `go_version`, `component` | Manager |
| `virtrigaud_manager_reconcile_total` | Counter | `kind`, `outcome` | Manager |
| `virtrigaud_manager_reconcile_duration_seconds` | Histogram | `kind` | Manager |
| `virtrigaud_errors_total` | Counter | `reason`, `component` | Manager |
| `virtrigaud_provider_rpc_requests_total` | Counter | `provider_type`, `method`, `code` | Manager |
| `virtrigaud_provider_rpc_latency_seconds` | Histogram | `provider_type`, `method` | Manager |
| `virtrigaud_circuit_breaker_state` | Gauge | `provider_type`, `provider` | Manager |
| `virtrigaud_circuit_breaker_failures_total` | Counter | `provider_type`, `provider` | Manager |
| `virtrigaud_vm_operations_total` | Counter | `operation`, `provider_type`, `provider`, `outcome` | Manager |
| `virtrigaud_ip_discovery_duration_seconds` | Histogram | `provider_type` | Manager |
| `virtrigaud_provider_tasks_inflight` | Gauge | `provider_type`, `provider` | Manager |
| `virtrigaud_manager_vm_crd_security_features` | Gauge | `state` | Manager |
| `virtrigaud_host_committed_cpu` | Gauge | `provider`, `host` | Manager |
| `virtrigaud_host_committed_memory_mib` | Gauge | `provider`, `host` | Manager |
| `virtrigaud_image_prepare_artifact_total` | Counter | `provider_type`, `outcome` | Manager |
| `virtrigaud_provider_image_prepare_legacy_requests_total` | Counter | `provider_type` | Provider |
| `virtrigaud_provider_host_guard_refusals_total` | Counter | `provider_type`, `reason` | Provider (libvirt) |
| `virtrigaud_libvirt_active_driver` | Gauge | `family`, `driver` | Provider (libvirt) |
| `virtrigaud_libvirt_shadow_compare_total` | Counter | `family`, `result` | Provider (libvirt) |
| `virtrigaud_libvirt_shadow_divergence_total` | Counter | `family`, `field` | Provider (libvirt) |
| `virtrigaud_queue_depth` (deprecated) | Gauge | `kind` | None: never written. Use `workqueue_depth`. |

Both processes also export the standard `go_*` and `process_*` families, and the manager adds `workqueue_*` and `controller_runtime_*`.

## Manager families

### `virtrigaud_build_info`

Always `1`, with `component="manager"`.

### `virtrigaud_manager_reconcile_total` and `_duration_seconds`

One sample per reconcile run. `outcome` is `success`, `error` or `requeue`. A healthy `Provider` reports `requeue`, because each run schedules the next capability read.

`kind` is `VirtualMachine`, `Provider`, `VMClass`, `VMImage`, `VMNetworkAttachment`, `VMAdoption`, `VMSnapshot`, `VMMigration`, `VMClone`, `VMSet`, `Host` or `HostPool`.

The histogram has 15 buckets from 1 ms, doubling, up to about 16 s.

### `virtrigaud_errors_total`

`component` is `manager`. `reason` says what failed. Treat the set as open-ended and alert on rates.

??? note "All `reason` values"
    | Area | `reason` values |
    |---|---|
    | VirtualMachine | `get-vm`, `add-finalizer`, `remove-finalizer`, `deps-not-found`, `deps-error`, `provider-resolve`, `provider-describe`, `provider-task-status`, `provider-delete`, `provider-power`, `provider-reconfigure`, `provider-create-rejected`, `provider-create-backoff`, `image-prepare` |
    | VirtualMachine, ownership and placement | `placement`, `placement-assumption-stale`, `restore-pending`, `preschedule-check`, `provider-ref-mismatch`, `provider-deleting`, `provider-snapshot-revert`, `vm-not-owned`, `vm-is-image-artifact`, `owner-stamp-unreadable`, `orphan-not-allowed`, `force-delete-not-allowed`, `consumer-not-allowed`, `disk-size-limit`, `migration-not-found` |
    | Outcome unknown | `provider-outcome-unknown`, `create-outcome-unknown`, `clone-outcome-unknown` |
    | VMClone, VMSnapshot | `get-clone`, `provider-clone-rejected`, `get-snapshot` |
    | VMMigration | `get-migration`, `migration-storage-discovery-failed` |
    | VMAdoption | `adoption-discover-failed`, `adoption-invalid-filter`, `adoption-capabilities`, `adoption-status-update`, `adoption-owner-transfer` |
    | Provider | `get-provider`, `provider-finalizer`, `provider-in-use-check`, `cleanup-failed`, `runtime-spec-invalid`, `tls-not-configured`, `service-reconcile-failed`, `serviceaccount-reconcile-failed`, `deployment-reconcile-failed`, `hostinventory-reconcile-failed` |
    | Host, HostPool | `host-get`, `host-finalizer`, `host-provider-resolve`, `host-get-info`, `host-status-update`, `hostpool-get`, `hostpool-list-hosts`, `hostpool-status-update` |
    | Other | `get-vmset`, `vm-crd-security-features-missing` |

### `virtrigaud_provider_rpc_requests_total` and `_latency_seconds`

One sample per call from the manager to a provider.

- `provider_type` is the Provider's `spec.type`.
- `method` is the RPC name, for example `Create`, `Describe` or `ExportDisk`. The full list is in [Provider gRPC contract](grpc.md).
- `code` is the gRPC status code, such as `OK`, `Unavailable` or `DeadlineExceeded`. A call refused by an open breaker is `Unavailable`.

The histogram has the same buckets as the reconcile one. A `Create`, `ExportDisk` or `ImportDisk` longer than about 16 s lands in `+Inf`.

### `virtrigaud_circuit_breaker_state` and `_failures_total`

The gauge is `0` closed, `1` half-open, `2` open. The counter increments on every failure that [counts toward the breaker](../operate/resilience.md#circuit-breaker).

`provider` is the Provider's name without its namespace. Two Providers of one type and name in different namespaces share one breaker and one series. The series is dropped when the Provider is deleted.

### `virtrigaud_vm_operations_total`

One sample per call: `operation` is `Create`, `Delete`, `Power`, `Describe` or `Reconfigure`, and `outcome` is `success` or `error`. A retried call counts once per attempt. Other calls are only in the RPC counter.

### `virtrigaud_ip_discovery_duration_seconds`

Seconds from the VM's creation timestamp to its first address in `status.ips`, one sample per VM. Loopback, link-local and multicast addresses do not count. Ten buckets from 100 ms to about 51 s, so a VM that takes longer lands in `+Inf`.

### `virtrigaud_provider_tasks_inflight`

Provider tasks this manager instance is tracking. It resets to `0` when the manager restarts, even if the provider still runs tasks.

### `virtrigaud_manager_vm_crd_security_features`

Whether the installed CRDs carry the fields the manager needs, checked once a minute. Exactly one `state` is `1`:

| `state` | Meaning |
|---|---|
| `verified` | Every required field is present |
| `missing` | A CRD is older than the manager. The manager is not Ready until the CRDs are [upgraded](../operate/upgrade.md). |
| `unknown` | A CRD could not be read, for example with `rbac.scope: namespace`. Readiness is not affected. |

### `virtrigaud_host_committed_cpu` and `virtrigaud_host_committed_memory_mib`

The vCPUs and MiB of memory held on a `Host` by the VMs bound to it or pending on it. The scheduler subtracts them from the host's allocatable capacity. `provider` is `<namespace>/<name>`. They show how full every host is, across tenants: restrict who can scrape the manager.

### `virtrigaud_image_prepare_artifact_total`

The outcome of each image prepare:

| `outcome` | Meaning |
|---|---|
| `created` | A new import started or completed |
| `reused` | A prepared image of the same `VMImage` was reused |
| `in_progress` | Another request is still preparing it. Retried. |
| `conflict` | Something else sits at the derived name. It is neither used nor replaced: an administrator has to look. |

## Provider families

### `virtrigaud_provider_image_prepare_legacy_requests_total`

Prepare requests without an image identity, which only a manager older than the provider sends. Non-zero means: upgrade the manager.

### `virtrigaud_provider_host_guard_refusals_total`

Long host commands (a clone's copy, a disk export or import) that a clustered libvirt provider refused because a path on the host is not safe. Any increment means another local user pre-created or tampered with a path VirtRigaud writes to.

| `reason` | What was found |
|---|---|
| `lock_dir_unsafe` | The lock directory is a symbolic link, is not a directory, or is not owned by the SSH user |
| `lock_symlink` | The lock file is a symbolic link |
| `target_symlink` | The file to write is a symbolic link |
| `unknown` | Anything else |

### libvirt driver metrics

Only for comparing the provider's `virsh` reads with a second driver, in shadow mode. Shadow mode is off unless you set `VIRTRIGAUD_LIBVIRT_NATIVE` in `spec.runtime.env` (for example `shadow:describe,shadow:list`), and it roughly doubles the work of each read. The caller always gets the `virsh` answer.

| Family | Label values |
|---|---|
| `virtrigaud_libvirt_active_driver` | `family`: `describe`, `list`. `driver`: `virsh`, `shadow`, `native`. `1` for the one that runs. `native` runs and reports as `shadow`. |
| `virtrigaud_libvirt_shadow_compare_total` | `result`: `equal`, `divergent`, `error`, `panic` |
| `virtrigaud_libvirt_shadow_divergence_total` | `field`: the field that differs |

No divergence proves nothing unless `virtrigaud_libvirt_shadow_compare_total{result="equal"}` is rising.

## Next

- [Metrics, alerts and logs](../operate/observability.md): scrape setup, alerts, and conditions without a metric.
- [Resilience](../operate/resilience.md): what the circuit breaker counts.
- [Helm values](helm-values.md): the chart's `observability` values.
