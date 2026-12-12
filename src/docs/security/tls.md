---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Transport security between the manager and providers
description: Mutual TLS on the gRPC link between the manager and each provider pod, the SAN allow-list, certificate rotation and the plaintext opt-out.
---

# Transport security between the manager and providers

The manager talks to every provider pod over gRPC with mutual TLS. The manager verifies the provider's certificate, and the provider accepts only callers whose certificate your CA signed. Both sides need TLS 1.3.

## How it works

You create one Secret per Provider, in the Provider's namespace, with `tls.crt`, `tls.key` and `ca.crt`. The chart does not create it. Use cert-manager, Vault, your own PKI or `openssl`. The type can be `kubernetes.io/tls` with the extra `ca.crt` key, or `Opaque`.

The manager and the provider use the same Secret. The certificate therefore needs both server and client authentication, and this DNS SAN, the name of the provider's Service:

```text title="DNS SAN"
virtrigaud-provider-<namespace>-<name>.<namespace>.svc.cluster.local
```

## Configure a Provider

```yaml title="provider.yaml"
apiVersion: infra.virtrigaud.io/v1beta1
kind: Provider
metadata:
  name: vsphere-prod
  namespace: virtrigaud-system
spec:
  type: vsphere
  endpoint: https://vcenter.example.com/sdk
  credentialSecretRef:
    name: vsphere-prod-credentials
  runtime:
    image: ghcr.io/virtrigaud/virtrigaud/provider-vsphere:{{ version }}
    service:
      tls:
        enabled: true            # default
        secretRef:
          name: vsphere-prod-tls
        insecureSkipVerify: false
```

| Field | Meaning |
|---|---|
| `enabled` | `true` (default): mTLS. `false`: audit-flagged plaintext, see [the opt-out](#plaintext-opt-out). |
| `secretRef.name` | The Secret. Required when `enabled` is `true`. |
| `insecureSkipVerify` | `true`: the manager does not verify the provider's certificate. For a lab only. |

!!! danger "`insecureSkipVerify: true` removes protection against a spoofed provider"
    The manager logs a warning that names the Provider while it is set. Do not use it in production.

## Check the posture

Every Provider reports a `TLSConfigured` condition:

| Status and reason | Meaning | Deployment created |
|---|---|---|
| `True`, `Enabled` | mTLS with a `secretRef` | Yes |
| `False`, `ExplicitlyDisabled` | `tls.enabled: false` | Yes, plaintext |
| `False`, `SecretRefMissing` | `enabled: true` but no `secretRef` | No |
| `False`, `TLSBlockMissing` | No `spec.runtime.service.tls` block | No |

```bash title="Terminal"
kubectl get provider vsphere-prod -n virtrigaud-system \
  -o jsonpath='{.status.conditions[?(@.type=="TLSConfigured")]}{"\n"}'
```

A provider pod that finds no TLS files, and is not set to plaintext, exits at startup with:

```text title="Output"
TLS material missing at /etc/virtrigaud/tls and VIRTRIGAUD_PROVIDER_INSECURE is not set to "true"; either provision /etc/virtrigaud/tls/{tls.crt,tls.key,ca.crt} or set VIRTRIGAUD_PROVIDER_INSECURE=true to opt into plaintext (audit-flagged)
```

## Restrict callers with a SAN allow-list

By default a provider accepts every client certificate that the CA in its Secret signed. If others can get a certificate from that CA, list the identities the provider may accept:

```yaml title="provider.yaml"
spec:
  runtime:
    env:
      - name: VIRTRIGAUD_PROVIDER_ALLOWED_SANS
        value: "virtrigaud-provider-virtrigaud-system-vsphere-prod.virtrigaud-system.svc.cluster.local"
```

The value is comma-separated. An entry matches a DNS SAN, a URI SAN or the Common Name. Include the name in the Provider's own Secret, because the manager presents that certificate. A caller without a verified certificate gets `Unauthenticated`, and one that is not on the list gets `PermissionDenied`.

## Produce the Secret with cert-manager

```yaml title="certificate.yaml"
apiVersion: cert-manager.io/v1
kind: Certificate
metadata:
  name: vsphere-prod-tls
  namespace: virtrigaud-system
spec:
  secretName: vsphere-prod-tls
  issuerRef:
    name: virtrigaud-ca-issuer     # an Issuer over your private CA
    kind: Issuer
  commonName: vsphere-prod
  dnsNames:
    - virtrigaud-provider-virtrigaud-system-vsphere-prod.virtrigaud-system.svc.cluster.local
  usages: [digital signature, key encipherment, server auth, client auth]
  duration: 2160h      # 90 days
  renewBefore: 720h
```

Use a private CA, not a public one, and one Secret per Provider.

## Rotate certificates

- **Certificate and key:** update the Secret. The provider reloads the files once the kubelet has synced them, in about a minute. The manager reconnects with the new certificate on its next call. No restart is needed.
- **CA (`ca.crt`):** the provider does not reload it. Restart the provider pods. During a change of CA, put both the old and the new CA in `ca.crt`.

## Plaintext opt-out

To run one Provider without TLS, set `spec.runtime.service.tls.enabled: false`. There is no global flag. The provider then logs an audit warning at startup, and `TLSConfigured` reads `ExplicitlyDisabled`.

!!! warning "In plaintext, anyone who reaches the port controls the hypervisor"
    The provider does not authenticate its callers. Protect it with [network policies](network-policies.md) and an encrypted CNI.

## Chart-templated providers

The chart values `providers.<type>.enabled` (off by default) create static provider Deployments that listen on port 9090. Their TLS comes from `providerTLS` in the chart values:

| `providerTLS.secretName` | `providerTLS.insecure` | Result |
|---|---|---|
| Set | Any | mTLS. `providerTLS.allowedSANs` is the allow-list. |
| Empty | `true` | Plaintext, audit-flagged |
| Empty | `false` | The provider exits at startup |

## Other TLS links

- **Webhook serving certificate:** with `webhooks.enabled: true`, `webhooks.certificates.source` is `self-signed` (default, for labs), `cert-manager` (recommended for production) or `manual`.
- **Manager metrics:** plain HTTP by default. See [Observability](../operate/observability.md#secure-the-metrics-endpoint).
- **Bearer tokens:** the manager never sends one. Do not require one in a provider you build with the SDK, or every call fails with `PermissionDenied`.

## Next

- [Network policies](network-policies.md): the compensating control for plaintext providers.
- [Credentials](credentials.md): hypervisor credentials and SSH host keys.
- [Troubleshooting](../operate/troubleshooting.md): TLS handshake and `TLSConfigured` errors.
