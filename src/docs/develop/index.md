---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Build and test VirtRigaud
description: Clone, build and test VirtRigaud from source, run the manager on your machine, and try it against the mock provider.
---

# Build and test VirtRigaud

From a clone to a passing `make test`, then to a manager and a mock provider on your machine. The pull request rules are in [Contributing](contributing.md).

## What you need

- Go. The `go` command downloads the version that `go.mod` asks for.
- `make`, Docker, `kubectl` and Helm 3.
- `kind` for the local cluster and the end-to-end tests.

The Makefile downloads its other tools into `bin/`. You need no libvirt headers: every provider builds with `CGO_ENABLED=0`.

## Clone and build

```bash title="Terminal"
git clone https://github.com/VirtRigaud/virtrigaud.git
cd virtrigaud
make build
```

`make build` regenerates the CRDs and DeepCopy code, formats, vets, and writes `bin/manager`. Build the providers with `make build-providers`, or one with `make build-provider-vsphere` (`-libvirt`, `-proxmox`, `-mock`). This needs network access to fetch `buf` plugins, except for the mock. Build a command-line tool with `go build -o bin/vrtg ./cmd/vrtg`.

## The edit loop

After any `.go` change, all four must pass:

```bash title="Terminal"
make fmt     # must produce no diff
make lint    # fix every warning
make test    # all packages pass
make build   # must succeed
```

Two kinds of change need generated files regenerated and committed:

| You changed | Run | Commit |
|---|---|---|
| `api/infra.virtrigaud.io/v1beta1/*_types.go` | `make generate gen-crds` | `zz_generated.deepcopy.go` and `config/crd/bases/` |
| `proto/provider/v1/provider.proto` | `make proto`, `make proto-lint`, `make proto-breaking` | `proto/rpc/provider/v1/` |

Never edit generated files by hand. `charts/virtrigaud/crds/` is generated too, and ignored by git.

!!! warning "A chart installed from a checkout has no CRDs until you generate them"
    Run `make gen-helm-crds` first. Upgrading with a chart that carries stale CRDs removes fields from the live CRDs.

## Tests

| Command | What it covers | Cluster |
|---|---|---|
| `make test` | Unit tests, reconciler tests against a local API server (`envtest`), and a dry run of every YAML in `examples/` | No |
| `make test-integration` | Cross-package observability tests | No |
| `make test-libvirt-integration` | go-libvirt tests against `test:///default`. Skipped without a reachable `libvirtd` | No |
| `make test-e2e` | The manager in a kind cluster. CI does not run it, and it may need local adjustment | kind |
| `vcts run` | The provider conformance suite against a deployed Provider | Yes |

`sdk/` and `proto/` are separate Go modules, which the root tests do not reach: run `cd sdk && go test ./...`. To run one controller test, set `KUBEBUILDER_ASSETS` (`make envtest-setup` prints the value), then `go test -run <name> ./internal/controller/...`.

## Run the manager on your machine

With `kubectl` pointing at a cluster you can break:

```bash title="Terminal"
make install    # applies the CRDs from config/crd/bases
make run        # go run ./cmd/manager, using your kubeconfig
```

A manager on your machine cannot reach providers, because it dials their cluster-internal Service names. Use it for controller work that makes no provider calls. For a full loop, deploy the manager in a cluster:

```bash title="Terminal"
make dev-deploy    # kind cluster "virtrigaud-dev", local registry, images, Helm install
make dev-logs      # follow the manager
make dev-reload    # rebuild and restart after a change
make dev-cleanup   # remove it all
```

## Try the mock provider

The mock provider keeps VMs in memory and needs no hypervisor. Power changes, snapshots and clones are bookkeeping only. It is a development tool, and its image is not published.

```bash title="Terminal"
make build-provider-mock
VIRTRIGAUD_PROVIDER_INSECURE=true bin/provider-mock
```

It listens on ports 9443 (gRPC, here in plaintext) and 8080 (`/healthz`). `MOCK_SLOW_MODE=true` adds a random delay to each call, and `MOCK_FAILURE_MODE=create` (or `all`) makes calls fail.

To use it with VirtualMachines, build the image and load it into your kind cluster. Then deploy it with your image name as in [Deploy it as a Provider](provider.md#deploy-it-as-a-provider).

```bash title="Terminal"
docker build -f cmd/provider-mock/Dockerfile -t provider-mock:dev .
kind load docker-image provider-mock:dev --name virtrigaud-dev
```

## Where the code lives

| Path | Holds |
|---|---|
| `api/infra.virtrigaud.io/v1beta1/` | CRD Go types |
| `cmd/` | `manager`, `provider-*` and the command-line tools |
| `internal/controller/` | Reconcilers, in one flat package |
| `internal/providers/{vsphere,libvirt,proxmox,mock}/` | The gRPC servers |
| `internal/transport/grpc/` | The manager's gRPC client |
| `proto/`, `sdk/` | Separate Go modules: the contract and the provider SDK |
| `charts/virtrigaud/`, `config/` | Helm chart, Kustomize CRDs and RBAC |
| `examples/`, `test/`, `docs/` | Example YAML, test suites, design notes |

## Next

- [Contributing](contributing.md): sign-off, CHANGELOG entries and CI.
- [Write a provider](provider.md): a provider with the SDK.
- [Provider gRPC contract](../reference/grpc.md): what the manager expects.
