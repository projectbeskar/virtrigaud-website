---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Provider credentials
description: Create the Secret each provider reads, source it from External Secrets, set up SSH host-key trust, and rotate credentials without surprises.
---

# Provider credentials

Each `Provider` reads its hypervisor credentials from one Secret in its own namespace, named by `spec.credentialSecretRef.name`. The manager mounts it read-only in the provider pod at `/etc/virtrigaud/credentials`.

Whoever can read Secrets in that namespace can read the hypervisor credentials. Keep the namespace administrator-only, and let tenants use the Provider through [a grant](index.md#share-a-provider-vmclass-or-vmimage). Credentials never appear in the Provider's status, events or metrics.

## Keys by provider

Each key is read as a file, so the names must match exactly.

| Provider | Keys |
|---|---|
| vSphere | `username`, `password` |
| libvirt | `username`, and either `password` or `ssh-privatekey`. `known_hosts` is required. |
| Proxmox VE | `token_id` and `token_secret`. A user name and password do not work |
| Proxmox VE, for user-data and migration | Also `ssh_privatekey` or `ssh_password`, and `known_hosts`. `ssh_user` defaults to `root`. |

- The libvirt key has a hyphen (`ssh-privatekey`). The Proxmox VE keys have underscores.
- The endpoint is not part of the Secret. It comes from `Provider.spec.endpoint`.
- A wrong key shows up as an authentication error on the VMs. `ProviderAvailable` stays `True`, because it only says that the pod is ready.
- On a clustered libvirt Provider each `Host` can name its own Secret. See [Clustered libvirt](../clustered/index.md#host-endpoints-and-credentials).

!!! warning "The Proxmox VE SSH credential is root on the node"
    Every VM with `spec.userData`, and every migration, runs commands on the PVE node over SSH, and a VM with user-data needs `root`. Use a key that only this Provider uses, and restrict who can read the Secret.

## Create the Secret

Write each value to a file, then create the Secret from the files, so that nothing lands in your shell history.

```bash title="Terminal"
kubectl create secret generic vsphere-prod-credentials -n virtrigaud-system \
  --from-file=username=./vsphere-username \
  --from-file=password=./vsphere-password
```

For a libvirt host, add the SSH key and the host's public key. Compare the host key's fingerprint with the one on the host.

```bash title="Terminal"
ssh-keyscan -H libvirt-lab.example.com > known_hosts
kubectl create secret generic libvirt-lab-credentials -n virtrigaud-system \
  --from-literal=username=virtrigaud \
  --from-file=ssh-privatekey=./id_ed25519 \
  --from-file=known_hosts=./known_hosts
```

!!! warning "SSH host-key verification is on, and there is no trust on first use"
    The libvirt provider, and Proxmox VE over SSH, refuse to connect without a matching `known_hosts` entry. The error starts with `libvirt SSH host-key verification is on (default) but no known_hosts entry was found`, or `proxmox SSH host-key verification is on (default) but no usable known_hosts`.

    For a lab only, set `LIBVIRT_INSECURE_SKIP_HOST_KEY_VERIFICATION=true` or `PROXMOX_INSECURE_SKIP_HOST_KEY_VERIFICATION=true` in `spec.runtime.env`. Each logs a warning.

## Privileges the account needs

- **vSphere:** every create, clone and adoption needs `VirtualMachine.Config.AdvancedConfig`, and migration needs `System.Read` on the root folder, propagated. The full list is on the [vSphere](../providers/vsphere.md#privileges) page.
- **Proxmox VE:** use one API token per Provider, with privilege separation, and grant the role to **both the user and the token**. The commands and privileges are on the [Proxmox VE](../providers/proxmox.md#privileges) page. Give `VM.Allocate` and `VM.Config.Options` only to VirtRigaud's tokens and your administrators.
- **libvirt:** an SSH user with the sudo rules on [Prepare a libvirt host](../providers/libvirt-host.md).

## Source the Secret with External Secrets

The External Secrets Operator can produce the Secret from Vault or a cloud secret store. Each `secretKey` must be a key name from the table above.

```yaml title="external-secret.yaml"
apiVersion: external-secrets.io/v1beta1
kind: ExternalSecret
metadata:
  name: libvirt-lab-credentials
  namespace: virtrigaud-system
spec:
  refreshInterval: 1h
  secretStoreRef:
    name: vault-virtrigaud
    kind: SecretStore
  target:
    name: libvirt-lab-credentials     # the Provider's credentialSecretRef
    creationPolicy: Owner
  data:
    - secretKey: username
      remoteRef: {key: secret/data/virtrigaud/libvirt-lab, property: username}
    - secretKey: ssh-privatekey       # hyphen: the file the provider reads
      remoteRef: {key: secret/data/virtrigaud/libvirt-lab, property: ssh_privatekey}
    - secretKey: known_hosts
      remoteRef: {key: secret/data/virtrigaud/libvirt-lab, property: known_hosts}
```

Keep the [TLS Secret](tls.md) and the credential Secret as two separate objects.

## Rotate a credential

A running provider keeps the credentials it read at startup. After you change the Secret, restart the provider. Its Deployment is named `virtrigaud-provider-<namespace>-<name>`:

```bash title="Terminal"
kubectl rollout restart -n virtrigaud-system \
  deployment/virtrigaud-provider-virtrigaud-system-vsphere-prod
```

A vSphere or clustered Provider runs one replica, so the restart is a short outage for calls through it. The VMs keep running.

For a Proxmox VE token, create the new token first, update the Secret and restart the provider. Check that its VMs reconcile and that `virtrigaud_circuit_breaker_state` stays `0`. Only then delete the old token.

## Next

- [Transport security](tls.md): the certificate between the manager and each provider.
- [Network policies](network-policies.md): restrict where a provider pod can connect.
- [Providers](../providers/index.md): connect vSphere, libvirt/KVM and Proxmox VE.
