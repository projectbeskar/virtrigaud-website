---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Contribute to VirtRigaud
description: The pull request workflow for VirtRigaud: checks to run, sign-off, CHANGELOG entries, generated files and what CI verifies.
---

# Contribute to VirtRigaud

What a pull request must contain, and what CI checks. Set up the repository first: [Build and test VirtRigaud](index.md).

## Before you open a pull request

1. Fork the repository and branch from `main`.
2. Make the change, with tests. A feature without a test is not merged.
3. Run `make fmt lint test build`. All four must pass.
4. If you changed the API or the proto, [regenerate the files](index.md#the-edit-loop) and commit them. CI fails if one differs.
5. Update the docs the change touches: `examples/`, the Helm chart README, and the user documentation in the website repository.
6. Add a CHANGELOG entry (below) and sign off every commit.

## Sign off your commits

Every commit needs a `Signed-off-by:` trailer, as in the [Developer Certificate of Origin](https://developercertificate.org/), with the same email as the commit's author. `git commit -s` adds it from your `user.name` and `user.email`. The **DCO** check names any commit of a pull request without one; `git rebase --signoff origin/main` signs off your own commits.

```bash title="Terminal"
git commit -s -m "fix(libvirt): refuse a linked clone across namespaces"
```

Write the subject as `<type>(<scope>): <description>`. The types are `feat`, `fix`, `docs`, `style`, `refactor`, `test`, `chore` and `security`.

## Add a CHANGELOG entry

A change in `api/`, `cmd/`, `internal/`, `charts/`, `proto/` or `sdk/` needs an entry at the top of `CHANGELOG.md`, with the author. The format is fixed:

```markdown title="CHANGELOG.md"
## [YYYY-MM-DD HH:MM] - Brief title
**Author:** @github-handle (Full Name)

### Added | Changed | Fixed | Removed | Security
- `path/to/file`: What changed.

### Why
One to three sentences on the reason.

### Impact
- [ ] Breaking change
- [ ] Requires cluster rollout
- [ ] Config change only
- [ ] Documentation only
```

Tick the boxes that apply. Do not reorganise older entries.

## Rules for the code

- Wrap errors with context: `fmt.Errorf("get VirtualMachine %s: %w", name, err)`. Pass `context.Context` first to any function that does I/O.
- No `panic()` in library code, no `time.Sleep()` to synchronise, no hard-coded namespaces, no `go func()` without a way to cancel it.
- A string that appears twice becomes a constant: finalizers, condition types, annotation keys.
- Every exported identifier has a doc comment.
- Log with `logr` (`ctrl.LoggerFrom(ctx)`). Set status conditions with `meta.SetStatusCondition` and always set `ObservedGeneration`.
- Never put a secret in a log, a status field or an event.

## Changes that need more

**CRDs.** The v1beta1 API is stable. A new optional field is routine. A [breaking change](provider-versions.md#what-counts-as-breaking) needs an ADR in `docs/adr/` first.

**The gRPC contract.** A new RPC must be implemented, or answered `Unimplemented` and declared through capabilities, in every provider: vSphere, libvirt, Proxmox and mock. Removing or renumbering a field needs a major version of the proto package. `make proto-breaking` checks this against `main`.

**Credentials.** Never commit a Secret, an internal hostname or customer data. Examples use `example.com` and `192.0.2.0/24`.

## What CI runs

CI runs on pull requests to `main`, `develop` and `release/**`.

| Job | Checks |
|---|---|
| Test | `go vet` of the root, `sdk/` and `proto/` modules, then `make test` |
| Lint | `golangci-lint`, at the version pinned in the Makefile |
| Verify Generated Files | `make generate`, `make gen-crds` and `make proto` leave no diff, and `make verify-helm-crds` passes |
| Proto Breaking Changes | `buf breaking` against the target branch |
| Security Scan, Supply Chain Vulnerability Scan | `gosec`, Trivy and `govulncheck` |
| Build, Build Tools, Build Container Images | The manager, providers, command-line tools and images compile |
| Validate Helm Charts | `helm lint`, `helm template` and the render checks |
| Conformance Tests | `vcts validate` on the specification files only |
| Libvirt Integration, Integration Tests | The go-libvirt and cross-package tests |
| DCO | Every commit of the pull request is signed off by its author |
| License Check | The licences of the Go dependencies (`make verify-licenses`) |
| Project Metadata | Links between Markdown files, the maintainer records and `CODEOWNERS`, and the workflows (`make verify-project`) |

The **CI Summary** job gathers most of these. Read it before you ask for a review.

## How the project is run

- [CONTRIBUTING.md](https://github.com/VirtRigaud/virtrigaud/blob/main/CONTRIBUTING.md): the full contributor guide, in the repository.
- [GOVERNANCE.md](https://github.com/VirtRigaud/virtrigaud/blob/main/GOVERNANCE.md): how decisions are made and how contributors become maintainers. The maintainers are listed in [MAINTAINERS.md](https://github.com/VirtRigaud/virtrigaud/blob/main/MAINTAINERS.md).
- [SUPPORT.md](https://github.com/VirtRigaud/virtrigaud/blob/main/SUPPORT.md): where to ask questions and report problems.
- [SECURITY.md](https://github.com/VirtRigaud/virtrigaud/blob/main/SECURITY.md): how to report a vulnerability privately.
- [Code of Conduct](https://github.com/VirtRigaud/virtrigaud/blob/main/CODE_OF_CONDUCT.md): expected behaviour in the project.

## Next

- [Write a provider](provider.md): add a hypervisor with the SDK.
- [Provider versions](provider-versions.md): how releases and Go modules are numbered.
