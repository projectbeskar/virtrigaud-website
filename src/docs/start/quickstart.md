---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Create your first VM
description: Install VirtRigaud, connect a libvirt/KVM host and boot an Ubuntu VM from a Kubernetes manifest, with the changes for vSphere and Proxmox VE.
---

# Create your first VM

This page takes you from an empty cluster to a running VM on a libvirt/KVM host. For vSphere and Proxmox VE, see [what changes](#what-changes-on-vsphere-and-proxmox-ve) at the end.

You need:

- A Kubernetes cluster (1.25 or later), `kubectl` and Helm 3.8 or later.
- A libvirt/KVM host that the cluster can reach on port 22, and root access on it for the first step.
- `openssl` and `ssh-keygen` on your workstation.

<div class="steps" markdown>

### Prepare the libvirt host

VirtRigaud connects over SSH as a dedicated user. Create the user, let it write VM disks and cloud-init seeds, and let it remove disks when you delete a VM. These commands are for Ubuntu 24.04:

```bash title="On the libvirt host, as root"
apt-get install -y qemu-utils genisoimage curl
useradd -m -s /bin/bash virtrigaud
usermod -aG libvirt,kvm virtrigaud
chown virtrigaud /var/lib/libvirt/images
chmod 0755 /var/lib/libvirt/images
install -d -m 0711 -o virtrigaud -g virtrigaud /var/lib/libvirt/virtrigaud-seeds
cat > /etc/sudoers.d/virtrigaud <<'EOF'
virtrigaud ALL=(root) NOPASSWD: /usr/bin/rm ^-f -- /var/lib/libvirt/images/[^/. ][^/ ]*$, \
  /usr/bin/chown ^-h libvirt-qemu:kvm -- /var/lib/libvirt/images/[^/. ][^/ ]*$
EOF
visudo -c
virsh net-info default
```

The last command must show `Active: yes`. If it does not, run `virsh net-start default`.

The `sudo` rule lets the provider remove and hand over disk files in that one directory. It needs sudo 1.9.10 or later. VirtRigaud's tests do not cover it, so check that the disk file is gone after you delete your first VM. Snapshots, clones and UEFI need a little more: see [Prepare a libvirt host](../providers/libvirt-host.md).

### Install the manager

```bash title="Terminal"
helm repo add virtrigaud https://virtrigaud.github.io/virtrigaud
helm repo update virtrigaud
helm install virtrigaud virtrigaud/virtrigaud \
  --version {{ chart_version }} \
  --namespace virtrigaud-system --create-namespace --wait
```

Check that the manager is ready:

```bash title="Terminal"
kubectl get pods -n virtrigaud-system
```

[Install VirtRigaud](install.md) covers the values you may want to set.

### Create the credentials

Make an SSH key, install its public half on the host, and pin the host's key. If the `virtrigaud` user has no password, append the `.pub` file to its `~/.ssh/authorized_keys` on the host instead of running `ssh-copy-id`.

```bash title="Terminal"
ssh-keygen -t ed25519 -N "" -f ./virtrigaud-key
ssh-copy-id -i ./virtrigaud-key.pub virtrigaud@kvm-01.example.com
ssh-keyscan -t ed25519 kvm-01.example.com > ./known_hosts
ssh-keygen -lf ./known_hosts

kubectl create secret generic libvirt-creds --namespace default \
  --from-literal=username=virtrigaud \
  --from-file=ssh-privatekey=./virtrigaud-key \
  --from-file=known_hosts=./known_hosts
```

Compare the fingerprint that `ssh-keygen -lf` prints with the one on the host before you go on. The provider refuses a host whose key is not in `known_hosts`.

### Create the TLS certificate

The manager and the provider pod talk over mutual TLS, so a Provider needs a certificate. This lab recipe uses a throw-away CA. For production see [TLS between manager and provider](../security/tls.md).

```bash title="Terminal"
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
  -days 365 -subj "/CN=virtrigaud-lab-ca" -keyout ca.key -out ca.crt
openssl req -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
  -subj "/CN=libvirt-lab" -keyout tls.key -out tls.csr
printf 'subjectAltName=DNS:virtrigaud-provider-default-libvirt-lab.default.svc.cluster.local\nextendedKeyUsage=serverAuth,clientAuth\n' > ext.cnf
openssl x509 -req -in tls.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
  -days 365 -extfile ext.cnf -out tls.crt

kubectl create secret generic libvirt-lab-tls --namespace default \
  --from-file=tls.crt --from-file=tls.key --from-file=ca.crt
```

Keep `ca.key` off the cluster. If you rename the Provider or use another namespace, change the DNS name above: it is `virtrigaud-provider-<namespace>-<name>.<namespace>.svc.cluster.local`.

### Create the Provider

The manager starts one pod for each Provider. Only that pod receives the credentials.

```yaml title="provider.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: Provider
metadata:
  name: libvirt-lab
  namespace: default
spec:
  type: libvirt
  endpoint: qemu+ssh://virtrigaud@kvm-01.example.com/system
  credentialSecretRef:
    name: libvirt-creds
  runtime:
    image: ghcr.io/virtrigaud/virtrigaud/provider-libvirt:{{ version }}
    service:
      tls:
        enabled: true
        secretRef:
          name: libvirt-lab-tls
```

```bash title="Terminal"
kubectl apply -f provider.yaml
kubectl wait --for=condition=ProviderAvailable provider/libvirt-lab --timeout=3m
kubectl get provider libvirt-lab
```

```text title="Output"
NAME          TYPE      ENDPOINT                                        HEALTHY   CONNECTED VMS   AGE
libvirt-lab   libvirt   qemu+ssh://virtrigaud@kvm-01.example.com/system   true      0               41s
```

If the wait times out, read the conditions with `kubectl describe provider libvirt-lab`. `HEALTHY` means the pod runs. It does not prove that the SSH login works: a wrong key shows up on the VM as `ProviderError`.

### Describe a size, an image and a network

A VMClass is a size you can reuse. A VMImage says where the operating system comes from: here, a URL that the host downloads on first use. A VMNetworkAttachment names the libvirt network to join.

```yaml title="class-image-network.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: VMClass
metadata:
  name: web-tier
  namespace: default
spec:
  cpu: 2
  memory: 4Gi
  diskDefaults:
    size: 20Gi
---
apiVersion: infra.virtrigaud.io/v1beta1
kind: VMImage
metadata:
  name: ubuntu-24
  namespace: default
spec:
  source:
    libvirt:
      url: https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img
---
apiVersion: infra.virtrigaud.io/v1beta1
kind: VMNetworkAttachment
metadata:
  name: lab-net
  namespace: default
spec:
  network:
    libvirt:
      networkName: default
```

```bash title="Terminal"
kubectl apply -f class-image-network.yaml
```

### Create the VM

A cloud image has no login until cloud-init creates one, so `userData` adds a user. Replace the placeholder with your own SSH public key.

```yaml title="web-01.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: VirtualMachine
metadata:
  name: web-01
  namespace: default
spec:
  providerRef:
    name: libvirt-lab
  classRef:
    name: web-tier
  imageRef:
    name: ubuntu-24
  networks:
    - name: lab-net
      networkRef:
        name: lab-net
  powerState: "On"
  userData:
    cloudInit:
      inline: |
        #cloud-config
        users:
          - name: ops
            sudo: ALL=(ALL) NOPASSWD:ALL
            shell: /bin/bash
            ssh_authorized_keys:
              - <your-ssh-public-key>
```

Quote `"On"`. YAML reads a bare `On` as a boolean.

```bash title="Terminal"
kubectl apply -f web-01.yaml
kubectl get virtualmachine web-01 -w
```

```text title="Output"
NAME     PHASE          PROVIDER      CLASS      IMAGE       IPS            AGE
web-01   Pending        libvirt-lab   web-tier   ubuntu-24                  3s
web-01   Provisioning   libvirt-lab   web-tier   ubuntu-24                  25s
web-01   Running        libvirt-lab   web-tier   ubuntu-24   192.0.2.21     4m
```

The first VM waits longest, because the host downloads the image. Your address differs. It is on the host's own libvirt network, so connect from the host: `ssh ops@192.0.2.21`.

If the VM waits or fails, run `kubectl describe virtualmachine web-01` and look up the reason in [VM status](../vms/status.md).

### Clean up

!!! danger "Deleting a VirtualMachine deletes the VM on the host"
    To release a VM without deleting it, annotate it `virtrigaud.io/orphan-on-delete=true` first.

```bash title="Terminal"
kubectl delete virtualmachine web-01
kubectl delete -f class-image-network.yaml
kubectl delete provider libvirt-lab
```

</div>

## What changes on vSphere and Proxmox VE

The Provider, its credentials, the VMImage source and the network block change. The VMClass and the VirtualMachine stay as above.

| | vSphere | Proxmox VE |
|---|---|---|
| Provider `type`, `endpoint` | `vsphere`, `https://vcenter.example.com/sdk` | `proxmox`, `https://pve.example.com:8006` |
| Provider image | `provider-vsphere:{{ version }}` | `provider-proxmox:{{ version }}` |
| Secret keys | `username`, `password` | `token_id`, `token_secret`; for VMs with `userData` also `ssh_user`, `ssh_privatekey`, `known_hosts` |
| VMImage source | `source.vsphere.templateName`, a real vSphere template | `source.proxmox.templateID`, the VMID of a PVE template |
| Network | Optional. `network.vsphere.portgroup` adds a NIC to the ones on the template | Optional. `network.proxmox.bridge` moves the template's NIC to that bridge |
| Host side | The vCenter account needs `VirtualMachine.Config.AdvancedConfig` | `genisoimage` and `flock` on the node, for VMs with `userData` |

The provider pages list every privilege and limit: [vSphere](../providers/vsphere.md) and [Proxmox VE](../providers/proxmox.md).

## Next

- [Install VirtRigaud](install.md): values, GitOps and uninstalling.
- [Create a VM](../vms/create.md): classes, images, networks, disks and cloud-init in full.
- [Concepts](concepts.md): how the manager and the provider pod fit together.
