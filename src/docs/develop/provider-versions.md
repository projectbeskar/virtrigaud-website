---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Provider versions and compatibility
description: How VirtRigaud numbers releases, images, charts and Go modules, what counts as a breaking change, and which versions work together.
---

# Provider versions and compatibility

VirtRigaud follows [Semantic Versioning](https://semver.org/). Keep the manager and every provider image on the same release. This page is for people who build against the project, or who must run mixed versions for a while.

## What carries a version

| Component | Where | Version rule |
|---|---|---|
| Manager image | `ghcr.io/virtrigaud/virtrigaud/manager:{{ version }}` | The release tag |
| Provider images | `ghcr.io/virtrigaud/virtrigaud/provider-{vsphere,libvirt,proxmox}:{{ version }}` | The release tag |
| Helm chart | `charts/virtrigaud`, from `https://virtrigaud.github.io/virtrigaud` | The release tag without the `v`: `{{ chart_version }}` |
| CRD API | `infra.virtrigaud.io/v1beta1` | Stable. There is no `v1alpha` and no `v1` |
| gRPC contract | `proto/provider/v1/provider.proto`, Go module `proto` | `proto/{{ version }}` |
| Provider SDK | Go module `sdk` | `sdk/{{ version }}` |

## Go modules

Each release tags three Go modules on the same commit. A provider outside the repository requires them like any other dependency.

| Module path | Contents |
|---|---|
| `github.com/projectbeskar/virtrigaud` | The operator, the providers and the tools |
| `github.com/projectbeskar/virtrigaud/sdk` | The SDK: gRPC server, middleware, capabilities, errors, client |
| `github.com/projectbeskar/virtrigaud/proto` | `provider.proto` and its generated Go bindings |

The module paths say `projectbeskar`, although the repository is `github.com/VirtRigaud/virtrigaud`. Keep them so in your imports: the `go` command follows GitHub's redirect.

```bash title="Terminal"
go get github.com/projectbeskar/virtrigaud/sdk@{{ version }} github.com/projectbeskar/virtrigaud/proto@{{ version }}
```

Use the same version for both. `vrtg-provider init` writes these requires for you.

- Use release tags only. A pseudo-version of a commit resolves the other modules at whatever release that commit names. `@latest` never selects a release candidate.
- `go install github.com/projectbeskar/virtrigaud/cmd/<tool>@{{ version }}` fails, because the root `go.mod` has `replace` directives. Use the [release binaries](../reference/cli.md#install).

??? note "For maintainers: module versions before a tag"
    Inside the repository, `replace` directives point the modules at each other, and a consumer ignores them. Every `require` must name a version that exists. `make set-module-versions VERSION=<v>` sets it, and `make check-module-versions VERSION=<v>` checks it before the tag is pushed.

## Semantic versioning and API stability

- **Patch**: bug fixes, security fixes, dependency bumps.
- **Minor**: additions: new optional fields, CRDs, RPCs, metrics.
- **Major**: breaking changes to the CRDs or the gRPC contract.

For security, a release may reject an object that was valid before. The [upgrade guide](../operate/upgrade.md) and the release notes say so.

## What counts as breaking

| Area | Breaking | Compatible |
|---|---|---|
| CRD | Remove or rename a field. Change a type or the accepted values. Reject a previously valid object. Change required to optional or the reverse | Add an optional field. Add a CRD |
| gRPC | Remove a field number, an RPC or an enum value. Change the meaning of a field | Add an RPC, which every provider must implement or answer `Unimplemented` and declare. Add a field with a new number |
| Capabilities | Change a flag from `true` to `false`: the manager then treats existing resources differently | Add a flag |

## Which versions work together

| Combination | Expectation |
|---|---|
| Older resources on a newer manager | Always valid. Changes are additive |
| Newer resources on an older manager | Not supported: the older manager rejects unknown fields. Upgrade the manager first |
| Provider image newer than the manager | Best effort. Do not run one ahead of the manager |
| Manager newer than the provider images | Supported while you roll out, with some operations held until the provider reports the capability they need |

Roll in this order: CRDs, the manager, then the providers. See [Upgrade VirtRigaud](../operate/upgrade.md).

## How a release is made

A release starts as release candidates (`vX.Y.Z-rcN`), which are deployed against real vSphere, libvirt and Proxmox VE hosts. The final tag is made from the commit of a candidate that shows no regression. Do not run a candidate in production.

If the scan of an operator or provider image finds a fixable high or critical vulnerability, no GitHub release and no chart are published.

There are no long-term-support branches: the latest minor gets fixes in its next patch. For a regulated environment, pin one patch, [check the signatures](../security/supply-chain.md), and upgrade on a schedule.

## Next

- [Write a provider](provider.md): use the SDK modules.
- [Upgrade](../operate/upgrade.md): the order and the actions per release.
- [Provider gRPC contract](../reference/grpc.md): the contract these rules protect.
