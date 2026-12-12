---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Write a provider
description: Build a provider for a new hypervisor with the VirtRigaud SDK, from an empty directory to a run of the conformance suite.
---

# Write a provider

A provider is a gRPC server that turns the manager's calls into actions on a hypervisor. This page builds the smallest one that can pass the conformance suite. It keeps VMs in memory, and you then replace the method bodies with calls to your hypervisor.

You need Go, Docker, `kubectl`, and a non-production cluster with VirtRigaud installed. The Go modules keep the path `github.com/projectbeskar/virtrigaud`: see [Provider versions](provider-versions.md#go-modules).

<div class="steps" markdown>

### Scaffold the project

Install `vrtg-provider` from the [release binaries](../reference/cli.md#install). Run it in an empty directory:

```bash title="Terminal"
vrtg-provider init inmem
cd providers/inmem
go mod tidy
```

The project holds `main.go`, a `Makefile`, a `Dockerfile`, a CI workflow and `internal/provider/`, where every RPC answers `Unimplemented`. Its `go.mod` requires the SDK of the tool's release. To build against a checkout instead, add `--virtrigaud-path ~/src/virtrigaud`.

Ignore `config/`: the manager makes the provider's Deployment from a Provider resource.

### Read the TLS settings

The manager connects to a provider with mutual TLS, or in plaintext when the Provider sets `tls.enabled: false`. The scaffolded `main.go` does not read either setting. In `main.go`, add `"errors"` to the imports, and replace the block that creates the server configuration:

```go title="main.go"
	// Read the TLS material the manager mounts, or the plaintext opt-out it
	// sets when the Provider has tls.enabled: false.
	tlsResolution, tlsErr := server.ResolveTLSAndAuth()
	if tlsErr != nil && !errors.Is(tlsErr, server.ErrInsecureModeOptedIn) {
		logger.Error("Failed to resolve TLS configuration", "error", tlsErr)
		os.Exit(1)
	}

	config := server.DefaultConfig()
	config.Logger = logger
	config.TLS = tlsResolution.TLS
	config.Middleware = &middleware.Config{
		Auth:     tlsResolution.Auth,
		Logging:  &middleware.LoggingConfig{Enabled: true, Logger: logger},
		Recovery: &middleware.RecoveryConfig{Enabled: true, Logger: logger},
	}
```

With no TLS files and no opt-out the provider refuses to start: it never falls back to plaintext. It listens on port 9443 for gRPC and 8080 for `/healthz`.

### Implement the lifecycle

The conformance suite needs `Create`, `Delete`, `Power`, `Reconfigure`, `Describe` and `Clone`, plus `Validate`, `TaskStatus` and `GetCapabilities`. Replace `internal/provider/provider.go`:

```go title="internal/provider/provider.go"
package provider

import (
	"context"
	"fmt"
	"sync"

	providerv1 "github.com/projectbeskar/virtrigaud/proto/rpc/provider/v1"
	"github.com/projectbeskar/virtrigaud/sdk/provider/capabilities"
	"github.com/projectbeskar/virtrigaud/sdk/provider/errors"
)

// Power states the manager reads from Describe.
const (
	powerOn  = "On"
	powerOff = "Off"
)

// vm is one virtual machine held in memory.
type vm struct {
	name  string
	power string
}

// Provider keeps its VMs in memory. A restart forgets them.
type Provider struct {
	providerv1.UnimplementedProviderServer

	capabilities *capabilities.Manager

	mu   sync.Mutex
	next int
	vms  map[string]*vm
}

// New returns an empty provider.
func New() *Provider {
	return &Provider{
		capabilities: GetProviderCapabilities(),
		vms:          map[string]*vm{},
	}
}

// Validate reports that the provider is reachable.
func (p *Provider) Validate(_ context.Context, _ *providerv1.ValidateRequest) (*providerv1.ValidateResponse, error) {
	return &providerv1.ValidateResponse{Ok: true, Message: "inmem provider is ready"}, nil
}

// add stores a new powered-off VM and returns its id. The caller holds p.mu.
func (p *Provider) add(name string) string {
	p.next++
	id := fmt.Sprintf("inmem-%d", p.next)
	p.vms[id] = &vm{name: name, power: powerOff}
	return id
}

// Create makes a VM, powered off. A second Create with the same name returns
// the VM the first one made, so a retry does not leave a duplicate.
func (p *Provider) Create(_ context.Context, req *providerv1.CreateRequest) (*providerv1.CreateResponse, error) {
	if req.GetName() == "" {
		return nil, errors.NewInvalidSpec("name is required")
	}
	p.mu.Lock()
	defer p.mu.Unlock()
	for id, v := range p.vms {
		if v.name == req.GetName() {
			return &providerv1.CreateResponse{Id: id}, nil
		}
	}
	return &providerv1.CreateResponse{Id: p.add(req.GetName())}, nil
}

// Delete removes a VM. A VM that is already gone is not an error.
func (p *Provider) Delete(_ context.Context, req *providerv1.DeleteRequest) (*providerv1.TaskResponse, error) {
	p.mu.Lock()
	defer p.mu.Unlock()
	delete(p.vms, req.GetId())
	return &providerv1.TaskResponse{}, nil
}

// Power sets the power state. On and Reboot leave the VM On; Off and
// ShutdownGraceful leave it Off. Repeating an operation is not an error.
func (p *Provider) Power(_ context.Context, req *providerv1.PowerRequest) (*providerv1.TaskResponse, error) {
	p.mu.Lock()
	defer p.mu.Unlock()
	v, ok := p.vms[req.GetId()]
	if !ok {
		return nil, errors.NewNotFound("VirtualMachine", req.GetId())
	}
	switch req.GetOp() {
	case providerv1.PowerOp_POWER_OP_ON, providerv1.PowerOp_POWER_OP_REBOOT:
		v.power = powerOn
	case providerv1.PowerOp_POWER_OP_OFF, providerv1.PowerOp_POWER_OP_SHUTDOWN_GRACEFUL:
		v.power = powerOff
	default:
		return nil, errors.NewInvalidSpec("unknown power operation %v", req.GetOp())
	}
	return &providerv1.TaskResponse{}, nil
}

// Reconfigure accepts any change. This provider has no CPU or memory to
// change; a real one applies req.DesiredJson here.
func (p *Provider) Reconfigure(_ context.Context, req *providerv1.ReconfigureRequest) (*providerv1.TaskResponse, error) {
	p.mu.Lock()
	defer p.mu.Unlock()
	if _, ok := p.vms[req.GetId()]; !ok {
		return nil, errors.NewNotFound("VirtualMachine", req.GetId())
	}
	return &providerv1.TaskResponse{}, nil
}

// Describe reports a VM. A VM that does not exist is an answer
// (Exists false), not an error.
func (p *Provider) Describe(_ context.Context, req *providerv1.DescribeRequest) (*providerv1.DescribeResponse, error) {
	p.mu.Lock()
	defer p.mu.Unlock()
	v, ok := p.vms[req.GetId()]
	if !ok {
		return &providerv1.DescribeResponse{Exists: false}, nil
	}
	return &providerv1.DescribeResponse{Exists: true, PowerState: v.power}, nil
}

// Clone makes a powered-off copy of a VM.
func (p *Provider) Clone(_ context.Context, req *providerv1.CloneRequest) (*providerv1.CloneResponse, error) {
	p.mu.Lock()
	defer p.mu.Unlock()
	if _, ok := p.vms[req.GetSourceVmId()]; !ok {
		return nil, errors.NewNotFound("VirtualMachine", req.GetSourceVmId())
	}
	for id, v := range p.vms {
		if v.name == req.GetTargetName() {
			return &providerv1.CloneResponse{TargetVmId: id}, nil
		}
	}
	return &providerv1.CloneResponse{TargetVmId: p.add(req.GetTargetName())}, nil
}

// TaskStatus answers that every task is done: no call above returns a task.
func (p *Provider) TaskStatus(_ context.Context, _ *providerv1.TaskStatusRequest) (*providerv1.TaskStatusResponse, error) {
	return &providerv1.TaskStatusResponse{Done: true}, nil
}

// GetCapabilities reports what the provider can do.
func (p *Provider) GetCapabilities(ctx context.Context, req *providerv1.GetCapabilitiesRequest) (*providerv1.GetCapabilitiesResponse, error) {
	return p.capabilities.GetCapabilities(ctx, req)
}
```

The code follows these rules of the [contract](../reference/grpc.md#how-a-call-works):

- `Describe` of a missing VM answers `Exists: false`, not an error. `Delete` of one succeeds.
- `Create` with the same name returns the same VM, so a repeated call makes no duplicate.
- Errors use the SDK's `errors` package, which maps to gRPC codes.
- A call that finishes inside the RPC returns no task. For slow work, return a `TaskRef` and answer `TaskStatus` until `Done` is true.

!!! danger "A real provider must check who owns a VM"
    This example returns any VM of the same name. On a shared hypervisor that would hand one namespace's VM to another. Store `owner.uid` from the request on each VM you make, and answer `AlreadyExists` when a VM of that name carries another uid or none.

### Test it

```go title="internal/provider/provider_test.go"
package provider

import (
	"context"
	"testing"

	providerv1 "github.com/projectbeskar/virtrigaud/proto/rpc/provider/v1"
)

func TestLifecycle(t *testing.T) {
	ctx := context.Background()
	p := New()

	created, err := p.Create(ctx, &providerv1.CreateRequest{Name: "web-01"})
	if err != nil {
		t.Fatalf("Create: %v", err)
	}
	again, err := p.Create(ctx, &providerv1.CreateRequest{Name: "web-01"})
	if err != nil || again.Id != created.Id {
		t.Fatalf("a repeated Create must return the same VM: %v, %q != %q", err, again.GetId(), created.Id)
	}

	check := func(want string) {
		t.Helper()
		d, err := p.Describe(ctx, &providerv1.DescribeRequest{Id: created.Id})
		if err != nil || !d.Exists || d.PowerState != want {
			t.Fatalf("Describe = %+v, %v; want power state %s", d, err, want)
		}
	}
	check("Off")

	if _, err := p.Power(ctx, &providerv1.PowerRequest{Id: created.Id, Op: providerv1.PowerOp_POWER_OP_ON}); err != nil {
		t.Fatalf("Power on: %v", err)
	}
	check("On")

	clone, err := p.Clone(ctx, &providerv1.CloneRequest{SourceVmId: created.Id, TargetName: "web-02"})
	if err != nil || clone.TargetVmId == created.Id {
		t.Fatalf("Clone = %+v, %v", clone, err)
	}

	if _, err := p.Delete(ctx, &providerv1.DeleteRequest{Id: created.Id}); err != nil {
		t.Fatalf("Delete: %v", err)
	}
	if _, err := p.Delete(ctx, &providerv1.DeleteRequest{Id: created.Id}); err != nil {
		t.Fatalf("a second Delete must succeed: %v", err)
	}
	d, err := p.Describe(ctx, &providerv1.DescribeRequest{Id: created.Id})
	if err != nil || d.Exists {
		t.Fatalf("Describe after Delete = %+v, %v; want Exists false", d, err)
	}
}
```

```bash title="Terminal"
make build
make test
vrtg-provider verify
```

`verify` builds, vets and runs the unit tests. It does not run the conformance suite.

### Build and publish the image

The Dockerfile builds with `CGO_ENABLED=0` into a distroless image that runs as a non-root user.

```bash title="Terminal"
docker build -t registry.example.com/acme/provider-inmem:0.1.0 .
docker push registry.example.com/acme/provider-inmem:0.1.0
```

On a kind cluster, use `kind load docker-image` instead of the push. The image does not build from a project made with `--virtrigaud-path`.

### Deploy it as a Provider

Set `spec.type` to `qemu` or `firecracker`: VirtRigaud accepts them and ships no provider for them. The type cannot be changed later. The manager mounts the credentials Secret into the pod, so create one even if your provider needs none:

```bash title="Terminal"
kubectl create namespace vcts
kubectl create secret generic inmem-credentials -n vcts --from-literal=unused=none
```

```yaml title="provider.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: Provider
metadata:
  name: inmem-lab
  namespace: vcts
spec:
  type: qemu
  endpoint: tcp://inmem.example.com:9443
  credentialSecretRef:
    name: inmem-credentials
  runtime:
    mode: Remote
    image: registry.example.com/acme/provider-inmem:0.1.0
    service:
      port: 9443
      tls:
        enabled: false
```

!!! warning "tls.enabled: false is for a lab"
    The manager and the provider then talk in plaintext, and the Provider shows `TLSConfigured=False`, reason `ExplicitlyDisabled`. For anything else, set `enabled: true` and a `secretRef` to a Secret with `tls.crt`, `tls.key` and `ca.crt`. See [TLS](../security/tls.md).

```bash title="Terminal"
kubectl apply -f provider.yaml
kubectl get provider inmem-lab -n vcts \
  -o jsonpath='{range .status.conditions[*]}{.type}={.status}/{.reason}{"\n"}{end}'
```

Wait for `ProviderAvailable=True` and `CapabilitiesReported=True`. `status.reportedCapabilities` then lists what `GetCapabilities` returned.

### Run the conformance suite

The tests need a VMImage in the namespace. Your provider receives it in the `Create` request and decides what to do with it.

```yaml title="vmimage.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: VMImage
metadata:
  name: ubuntu-24
  namespace: vcts
spec:
  source:
    http:
      url: https://example.com/images/ubuntu-24.img
```

```bash title="Terminal"
kubectl apply -f vmimage.yaml
vcts validate test/conformance/specs
vcts run --provider inmem-lab -n vcts --set IMAGE=ubuntu-24 -v
```

Run it from a checkout of the repository, where the tests are. This provider reports only the core capabilities, so the snapshot test is skipped.

</div>

## Add a capability

A capability is a set of RPCs and a flag. Implement `SnapshotCreate`, `SnapshotDelete` and `SnapshotRevert`, then add `.Snapshots()` to the builder in `capabilities.go`. Never set a flag for an RPC you have not implemented: the manager believes it. The flags are in the [contract](../reference/grpc.md#capabilities).

## Limits

- This provider forgets its VMs when it restarts, and the manager then sees them as gone.
- Scaffolding with `--type vsphere`, `libvirt`, `proxmox`, `qemu` or `firecracker` only changes the capability flags in the skeleton. It adds no hypervisor code.

## Next

- [gRPC contract](../reference/grpc.md): errors, tasks and calls whose outcome is unknown.
- [Build and test VirtRigaud](index.md): the in-tree mock provider is a fuller reference.
- [Provider versions](provider-versions.md): which SDK release to require.
