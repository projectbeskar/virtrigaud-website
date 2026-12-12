---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Documentation
description: Install VirtRigaud, connect a hypervisor, create and migrate VMs, and run it in production.
---

# VirtRigaud documentation

VirtRigaud is a Kubernetes operator for virtual machines. You describe a VM once, and a provider creates it on vSphere, libvirt/KVM or Proxmox VE. The same API takes snapshots, makes clones and moves a VM to another hypervisor.

!!! warning "Capabilities differ by provider"
    Each provider declares what it can do, and VirtRigaud does not hide the gaps: linked clones, for example, are vSphere only. Read the [capabilities matrix](providers/index.md#capabilities-matrix) before you depend on a feature.

## Start here

<div class="next" markdown>
[**Create your first VM** <span>From an empty cluster to a running VM on a libvirt host.</span>](start/quickstart.md)
[**Install** <span>Prerequisites, the Helm chart, and the values people set first.</span>](start/install.md)
[**Concepts** <span>The manager, the providers, and who owns a VM.</span>](start/concepts.md)
</div>

## Connect a hypervisor

<div class="next" markdown>
[**vSphere** <span>Account privileges, templates and datastores.</span>](providers/vsphere.md)
[**libvirt/KVM** <span>SSH, image files, networks and host checks.</span>](providers/libvirt.md)
[**Proxmox VE** <span>API token, templates and user-data.</span>](providers/proxmox.md)
</div>

## Work with VMs

<div class="next" markdown>
[**Create a VM** <span>Size, image, networks, cloud-init and disks.</span>](vms/create.md)
[**Change, delete or adopt one** <span>Power, resize, and keeping a VM when its resource goes.</span>](vms/lifecycle.md)
[**Snapshots** <span>Take one, go back to it, and expire old ones.</span>](vms/snapshots.md)
[**Migrate a VM** <span>To another hypervisor, through S3 or NFS.</span>](migration/index.md)
</div>

## Run it

<div class="next" markdown>
[**Something is wrong** <span>Start from what you see: a phase, a condition or a message.</span>](operate/troubleshooting.md)
[**Upgrade** <span>The order that always applies, and how to go back.</span>](operate/upgrade.md)
[**Observability** <span>Metrics, alerts, logs and traces.</span>](operate/observability.md)
[**Security model** <span>Tenants, grants, and what the manager may do.</span>](security/index.md)
</div>

## Look something up

<div class="next" markdown>
[**Custom resources** <span>The twelve kinds, with the fields you meet first.</span>](reference/resources.md)
[**Status and conditions** <span>Every phase and reason, and what to do.</span>](vms/status.md)
[**Helm values** <span>What you can set, with the defaults.</span>](reference/helm-values.md)
[**Example manifests** <span>Files you can copy, by task.</span>](reference/examples.md)
</div>
