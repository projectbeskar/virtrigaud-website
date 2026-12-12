---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Retries, circuit breaker and held calls
description: How the manager retries provider calls, when a per-Provider circuit breaker opens, and what to do with a call whose outcome is unknown.
---

# Retries, circuit breaker and held calls

The manager retries what is safe to retry, holds what could be duplicated, and stops calling a provider that is down. This page says what you see in each case and how to release a hold.

The thresholds, deadlines and delays are fixed. The chart's `config.circuitBreaker`, `config.retry` and `config.rateLimit` values are not read.

## Circuit breaker { #circuit-breaker }

Each `Provider` has a breaker. It opens when the provider itself is in trouble: its pod is gone, the connection fails, or it stops answering. While it is open, calls fail at once with a message that starts `circuit breaker open`, and they do nothing. Every VM of the Provider waits, healthy ones included.

| Setting | Value | Meaning |
|---|---|---|
| Failure threshold | 10 | Counted failures in a row that open the breaker. A success resets the count. |
| Reset time | 60 seconds | After the last counted failure, the next call moves the breaker to half-open. |
| Trial calls | 3 | Calls let through in half-open. The third success closes the breaker, and one counted failure opens it again. |

Two Providers of the same type and name in different namespaces share one breaker. A manager restart closes every breaker.

### When it opens

1. Look at `virtrigaud_provider_rpc_requests_total` for `Unavailable` and `DeadlineExceeded` to see which calls fail.
2. Read the provider pod's log and check its connection to the hypervisor: SSH and host keys for libvirt, credentials for vCenter, the endpoint and token for Proxmox VE.
3. Fix the cause and wait. The breaker closes itself once calls succeed. There is no reset command.

`ProviderAvailable=True` means that a provider pod is ready. It does not follow the breaker.

### What counts

| Counted | Not counted |
|---|---|
| `Unavailable`, `DeadlineExceeded` | Every other code, such as `NotFound`, `InvalidArgument` or `ResourceExhausted` |
| `Internal` and `Unknown`, if the provider did not answer them (a dropped connection, a proxy error page) | `Internal` and `Unknown` that the provider answered: one VM's backend error |

Some `Unavailable` answers are kept out as well, because one host or one VM caused them: `HOST_UNAVAILABLE`, `VM_OPERATION_FAILED`, `VM_DISK_CHECK_FAILED`, `VM_OUTCOME_UNKNOWN_RETRY`, `IMAGE_ARTIFACT_IN_PROGRESS` and `IMAGE_SOURCE_UNAVAILABLE`. A timeout of an image prepare does not count either.

This is not complete isolation:

- Ten calls in a row that pass their deadline open the breaker, even if they are all for one slow VM.
- A provider that answers `Internal` for every VM, for example after losing its hypervisor credentials, does not open it. Each VM reports the error and is retried on its own.

## Deadlines

While a provider pod is down, a call does not fail at once: it waits for a connection, up to its deadline.

| Call | Deadline |
|---|---|
| `TaskStatus` | 10 seconds |
| `Validate`, `GetCapabilities`, `Describe`, `GetHostInfo` | 30 seconds |
| `Power`, `Delete`, `SnapshotDelete`, `GetDiskInfo`, `ListHosts`, `TransferOwner`, `DeleteStagedDisk` | 2 minutes |
| `ListVMs` | 2 minutes, or 45 seconds when filtered by owner |
| `DeleteLandedDisk` | 3 minutes |
| `Create`, `Clone`, `Reconfigure`, `SnapshotCreate`, `SnapshotRevert`, `ImagePrepare` | 5 minutes |
| `ExportDisk`, `ImportDisk` | 30 minutes |

## Retry delays

A failed call is recorded in the object's conditions, and the object is checked again later:

| Situation | Re-check |
|---|---|
| A VM's provider call failed (`ProviderError`) | 5 seconds |
| A same-named VM is not provably ours (`ProviderConflict`) | 2 minutes |
| The create or the image source was refused as invalid (`ValidationError`, `InvalidSource`) | 30 seconds, doubling to 10 minutes |
| The provider did not perform a snapshot or a revert | 1 minute, doubling to 10 minutes |
| `CreateBackoff`, or a clustered create or delete held for a host, a disk check or a restore | 15 seconds, doubling to 5 minutes |
| No host can take a clustered VM (`Unschedulable`) | 30 seconds, doubling to 2 minutes |
| A clustered VM's host is unavailable (`HostUnavailable`) | 30 seconds |
| An image prepare was not confirmed (`ArtifactNotConfirmed`) | 30 seconds, doubling to 5 minutes |
| An image import failed (`ImportFailed`) | 1 minute, doubling to 30 minutes |
| A `Provider` being deleted is still in use | On change, and every 2 minutes |

A refused create is not sent while it waits, also across a manager restart. Edit the `VirtualMachine`, or the spec of its `VMClass`, `VMImage` or `Provider`, and it is sent within seconds. A changed Secret or a fix on the host is picked up at the next re-check. The condition message names its time:

```text title="Output"
Provider rejected VM create (non-retryable; re-checking in 4m0s, at <time>, or at once when the VirtualMachine, its VMClass, VMImage or Provider changes): <detail>
```

## Calls whose outcome is unknown { #calls-whose-outcome-is-unknown }

A second `Create`, clone, snapshot, revert, export or import could duplicate what the first one made. So the manager records each of them in the object's status before it sends it. If the answer is then lost (a deadline, a dropped connection, a manager restart), it does not send the call again blindly. The object is held with one of these reasons and a `Warning` event:

`CreateOutcomeUnknown`, `CloneOutcomeUnknown`, `SnapshotOutcomeUnknown`, `ExportOutcomeUnknown`, `ImportOutcomeUnknown`

Some calls are sent again by themselves, when the provider can prove that this is safe:

| Call | Sent again by itself when | Otherwise |
|---|---|---|
| `Create`, `Clone` | The provider can find the VM it stamped for this owner (vSphere, libvirt and Proxmox VE can) | Held |
| `SnapshotCreate`, clustered Provider | Always, at least a minute apart, at most 10 times | Held |
| `SnapshotCreate`, single-host Provider | Never | Held |
| `ExportDisk`, `ImportDisk` | 35 minutes have passed and the provider reports the staging backend as safe to resend, at most 3 times | Held |
| `SnapshotRevert` | The VM is still off and still asks for it, after 6 minutes doubling to 30, at most 5 calls | `status.snapshotRevert.phase: Failed` |

### Release a held object

<div class="steps" markdown>

### Check the hypervisor

Look for what the call may have made, and remove it: a snapshot with the name in the event, a landed disk (its name ends in `-migrated`), an export that still runs, or the VM itself.

!!! warning "Confirm only after you have looked"
    Confirming tells the manager that the call did nothing, and sends it again. If the first call is still running, or its result is still there, you can end with two VMs or a damaged disk copy.

### Confirm the attempt

The attempt ID is the `lastTransitionTime` of the condition that recorded the call:

```bash title="Terminal"
ATTEMPT=$(kubectl get vmmigration <name> -n <namespace> \
  -o jsonpath='{.status.conditions[?(@.type=="ExportRequested")].lastTransitionTime}')
kubectl annotate vmmigration <name> -n <namespace> \
  virtrigaud.io/operation-outcome=not-performed@$ATTEMPT
```

| Held call | Object | Condition | Annotation |
|---|---|---|---|
| Export, import, snapshot of a migration | `vmmigration` | `ExportRequested`, `ImportRequested`, `SnapshotRequested` | `virtrigaud.io/operation-outcome=not-performed@<id>` |
| Snapshot | `vmsnapshot` | `SnapshotRequested` | `virtrigaud.io/operation-outcome=not-performed@<id>` |
| VM create | `virtualmachine` | `Provisioning` | `virtrigaud.io/create-outcome=not-created@<id>` |

If the VM does exist, do not confirm. Record its ID in `status.id` instead (`kubectl patch --subresource=status`).

</div>

The manager removes the annotation, ignores a value that names another attempt, and records a `Warning` event `OperationOutcomeConfirmed` or `CreateOutcomeConfirmed`. You can also delete the held object, but then anything the lost call made is yours to remove.

## A clustered host that stops answering

On a clustered libvirt Provider, one unreachable host does not stop the others:

- **The breaker stays closed.** Answers about one host are not counted.
- **A bound VM shows `Ready=False`, `HostUnavailable`.** A pending create shows `Placed=False`, `HostUnavailable`.
- **A change cut off half-way** follows the rules for an unknown outcome. Calls that are safe to repeat are retried on the same host.
- **A delete is held** with `DeleteBlocked=True`, `HostUnreachable`, and completes when the host answers.
- **A disk check that cannot run stops the operation.** Before a create, clone or delete touches a disk, the provider checks that no VM on any host uses it. A delete can therefore wait until every host answers.

How to release a held delete, and the rest of host failure, is in [Operate a clustered Provider](../clustered/operate.md).

## Provider-side recovery

- **vSphere** checks its vCenter session every 5 minutes and logs in again when it is lost. After an outage it recovers within about 5 minutes.
- **libvirt** tries a failed SSH connection up to 3 times. A low `MaxStartups` in the host's `sshd`, or `fail2ban`, can still exhaust it: see [Prepare a libvirt host](../providers/libvirt-host.md).
- **Proxmox VE** sends its API token with every request, so there is no session to lose.

## Next

- [Metrics, alerts and logs](observability.md): alert on the breaker and on held calls.
- [Troubleshooting](troubleshooting.md): from a symptom to a fix.
- [VM status](../vms/status.md): every phase, condition and reason.
