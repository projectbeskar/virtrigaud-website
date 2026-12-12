---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Command-line tools
description: Reference for vrtg, vcts, vrtg-provider and virtrigaud-loadgen: what each tool does, how to install it, and every command and flag.
---

# Command-line tools

VirtRigaud ships four command-line tools. You do not need them to run the operator: `kubectl` does everything `vrtg` does.

| Tool | Use it to | Needs a cluster |
|---|---|---|
| `vrtg` | List and describe VirtualMachines and Providers | Yes, read access |
| `vcts` | Validate and run the conformance tests | `run` only, with create and delete rights |
| `vrtg-provider` | Scaffold, check and catalog an out-of-tree provider | No |
| `virtrigaud-loadgen` | Create, power, resize, snapshot, clone and delete VMs at a steady rate | Yes, except `--dry-run` |

!!! warning "vcts run and virtrigaud-loadgen run create real VMs"
    Run them in a throw-away namespace, on a non-production cluster and hypervisor.

## Install

Each release has one binary for each tool and platform: `linux` and `darwin` (`amd64`, `arm64`) and `windows` (`amd64`, with the suffix `.exe`). The two hashes that this prints must match:

```bash title="Terminal"
export TOOL=vrtg PLATFORM=linux-amd64
curl -fsSLO "https://github.com/VirtRigaud/virtrigaud/releases/download/{{ version }}/${TOOL}-${PLATFORM}"
curl -fsSLO "https://github.com/VirtRigaud/virtrigaud/releases/download/{{ version }}/checksums.txt"
sha256sum "${TOOL}-${PLATFORM}"
grep "${TOOL}-${PLATFORM}$" checksums.txt
```

Then put it on your path:

```bash title="Terminal"
sudo install -m 0755 "${TOOL}-${PLATFORM}" "/usr/local/bin/${TOOL}"
```

To build one from a checkout, run `go build -o bin/vrtg ./cmd/vrtg`. `go install ...@{{ version }}` does not work, because the root `go.mod` has `replace` directives.

Every tool has `--version`, and `completion` for `bash`, `zsh`, `fish` and `powershell`.

## vrtg

`vrtg` reads VirtualMachines and Providers through your kubeconfig. It changes nothing.

```bash title="Terminal"
vrtg vm list                    # every namespace
vrtg vm list -n default -o yaml
vrtg vm describe web-01
vrtg provider status vsphere-prod -n virtrigaud-system
```

| Flag | Default | Meaning |
|---|---|---|
| `--kubeconfig` | `KUBECONFIG`, in-cluster, then `~/.kube/config` | Kubeconfig file |
| `-n`, `--namespace` | `default` | Namespace. `list` shows every namespace unless you set it |
| `-o`, `--output` | `table` | `table`, `json` or `yaml` |
| `--timeout` | `30s` | Request timeout |

| Command | What it shows |
|---|---|
| `vm list` | Columns NAMESPACE, NAME, PROVIDER, CLASS, IMAGE, IPS, AGE |
| `vm describe <name>` | Provider, class, image, power state, IPs, console URL, conditions |
| `vm events <name>` | Events of the VirtualMachine: last seen, type, reason, message |
| `vm console-url <name>` | `status.consoleURL`, or a message that there is none |
| `provider list` | NAMESPACE, NAME, TYPE, ENDPOINT, AGE |
| `provider status <name>` | Type, endpoint, `Healthy`, conditions |

`vm events` and `vm console-url` ignore `-o`.

The commands `provider logs`, `snapshot`, `clone`, `conformance run`, `diag bundle` and `init` are listed in the help but not implemented. Each exits with an error that names what to use instead.

## vcts

`vcts` runs the conformance tests against a Provider. The tests are the YAML files in `test/conformance/specs/` of the repository. Each creates objects, checks what the manager and the Provider do, and deletes what it made. A test that needs a capability the Provider does not report is skipped.

```bash title="Terminal"
vcts validate test/conformance/specs
vcts list
vcts run --provider libvirt-lab -n vcts --set IMAGE=ubuntu-24 -v
```

`IMAGE` names a VMImage in the run's namespace that the Provider can boot. `validate` and `list` read local files only. `run` exits non-zero when a test fails, when the run ends early, or when you interrupt it.

Flags of `vcts run`, besides `--kubeconfig`, `-n` and `-v`:

| Flag | Default | Meaning |
|---|---|---|
| `-p`, `--provider` | required | Provider to test |
| `--set NAME=value` | none | Set a variable that the tests use. Repeatable. `vcts list` shows which ones you must set |
| `--skip` | none | Test names to skip |
| `-o`, `--output-dir` | `./conformance-results` | Where results are written |
| `--timeout` | `3h` | Time for the whole run. Unfinished tests then fail, and cleanup still runs |
| `--parallel` | `1` | Tests run at once |
| `--keep` | `false` | Leave the created objects in place |
| `--cleanup-timeout` | `10m` | Time for each test's cleanup |
| `--spec-dir` | `test/conformance/specs` | Directory with the tests |

## vrtg-provider

`vrtg-provider` scaffolds and checks a provider project. It edits local files only. [Write a provider](../develop/provider.md) uses it from start to end.

| Command | What it does |
|---|---|
| `init <name>` | Creates a project in `<output>/providers/<name>/`, with every RPC answered `Unimplemented` |
| `generate` | Regenerates protobuf bindings and other generated code. `--proto-only` stops after the first, `--clean` removes old bindings first |
| `verify` | Builds, vets and runs the unit tests. Lint problems are reported, not fatal. It does not run the conformance tests |
| `publish` | Adds an entry to a local catalog file. It pushes nothing and builds no image |

Run the last three inside the project. Flags of `init`:

| Flag | Default | Meaning |
|---|---|---|
| `-o`, `--output` | `.` | Parent directory |
| `-t`, `--type` | `generic` | `vsphere`, `libvirt`, `proxmox`, `firecracker`, `qemu` or `generic`. Chooses the capabilities in the skeleton |
| `--remote` | `false` | Also write a Deployment and Service. You do not need them: the manager makes its own |
| `--force` | `false` | Overwrite existing files |
| `--virtrigaud-path` | none | Use the SDK and proto modules of this checkout, not those of the tool's release |

The name is lowercase letters, digits and hyphens, at most 63 characters.

??? note "Flags of verify and publish"
    `verify` takes `--skip-build`, `--skip-tests` and `--skip-conformance`, which only hides a reminder.

    | Flag | Default | Meaning |
    |---|---|---|
    | `--image` | required | Image repository |
    | `--repo` | required | Source repository URL |
    | `--maintainer` | required | Maintainer email |
    | `--name` | directory name | Provider name |
    | `--tag` | `latest` | Image tag |
    | `--license` | `Apache-2.0` | SPDX identifier |
    | `--catalog` | `providers/catalog.yaml` found above the project | Catalog file |
    | `--skip-verify` | `false` | Skip the build and unit tests |
    | `--dry-run` | `false` | Print the entry and write nothing |

## virtrigaud-loadgen

`virtrigaud-loadgen run` starts workers that each do one random operation a second, and records how long each takes. `--dry-run` makes no API call and needs no kubeconfig.

!!! warning "Size the datastore first and use a dedicated namespace"
    A run keeps at most `vmCount` VMs alive (default 10). Where a provider copies whole disks, the worst case is `vmCount` times the disk size, plus snapshots, which `vmCount` does not limit. Use `--cleanup`.

```bash title="Terminal"
virtrigaud-loadgen run --dry-run -n loadtest
virtrigaud-loadgen run --config loadtest.yaml -n loadtest --observe --cleanup
```

| Flag | Default | Meaning |
|---|---|---|
| `-o`, `--output-dir` | `./loadgen-results` | Where `results.csv` and `summary.md` go |
| `-c`, `--config` | none | YAML file. Keys you leave out keep their defaults |
| `--observe` | `false` | Also wait until the status reflects each request, and record that time |
| `--observe-timeout` | `5m` | Wait per operation under `--observe` |
| `--cleanup` | `false` | Delete everything the run created, also after an interrupt |
| `--cleanup-timeout` | `10m` | Time for `--cleanup` |

Without `--config` a run lasts 5 minutes with 2 workers, and uses the names `test-provider`, `test-class` and `test-image`. Create the Provider, VMClass and VMImage first: the tool does not check that they exist.

```yaml title="loadtest.yaml"
duration: 2m
concurrency: 4
providers: [libvirt-lab]       # one is chosen at random for each create
vmCount: 6                     # most VMs alive at once
vmTemplate:
  classRef: web-tier
  imageRef: ubuntu-24
  labels:
    team: perf
  resources:                   # used by reconfigure only
    cpuRange: [1, 4]           # 1 to 128
    memoryRange: [1024, 4096]  # MiB, 128 to 1048576
operations:                    # relative weights, at least one above 0
  create: 30
  delete: 10
  describe: 20
  power: 15
  reconfigure: 10
  snapshot: 10
  clone: 5
```

- An unknown key or an unusable value is an error, and nothing is created. The keys `rampUpTime`, `steadyState`, `rampDownTime`, the `*Interval` keys and `vmTemplate.annotations` are accepted and not used.
- The tool acts only on VMs that this run created. They carry the label `generated-by: loadgen`. Without `--cleanup` they stay, and the tool prints the `kubectl delete` line that removes them.
- `Duration` in the results is the time of the API call, not of the provider's work. For that, use `--observe`, which also lowers the request rate.
- Failed operations do not change the exit status: read `summary.md`. The status is non-zero after an interrupt, or when the cleanup leaves objects behind.

## Manager flags

The flags of the manager that operators change. The `--zap-*` flags set [its logs](../operate/observability.md#logs).

| Flag | Default | Meaning |
|---|---|---|
| `--metrics-bind-address` | `:8080` | Metrics endpoint |
| `--health-probe-bind-address` | `:8081` | Health and readiness probes |
| `--leader-elect` | `false` | Leader election. The chart turns it on |
| `--metrics-secure` | `false` | Serve metrics over HTTPS with RBAC authorization |
| `--enforce-provider-capabilities` | `false` | Refuse snapshot and migration operations the Provider does not report |
| `--migration-storage-allowed-hosts` | empty | IP or CIDR allow-list for migration staging backends |
| `--provider-tmp-size-limit`, `--provider-tmp-size-limit-max` | empty | Size limit of a provider pod's `/tmp`, and its ceiling |
| `--max-disk-size` | empty | Ceiling on every disk VirtRigaud creates or grows, from `1Gi` to `64Pi` |
| `--client-qps`, `--client-burst` | `20`, `40` | Rate limit of each Kubernetes client the manager builds |

The last three rows have [Helm values](helm-values.md). `--metrics-secure`, `--enforce-provider-capabilities` and `--migration-storage-allowed-hosts` have none: add them to the arguments of the manager Deployment, and again after each `helm upgrade`.

Before you turn on `--enforce-provider-capabilities`, check `status.reportedCapabilities` of each Provider. An operation that is reported as `false` is refused, even if it would have worked.

## Next

- [Write a provider](../develop/provider.md): `vrtg-provider` and `vcts` in order.
- [Resources](resources.md): the fields behind `vrtg` output.
