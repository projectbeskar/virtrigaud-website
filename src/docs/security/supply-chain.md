---
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
title: Verify signatures, SBOMs and provenance
description: Check the cosign signature, the SPDX SBOM and the SLSA provenance of VirtRigaud images, and the checksums of release downloads, before you deploy them.
---

# Verify signatures, SBOMs and provenance

Every VirtRigaud image is signed and carries an SBOM and a SLSA provenance attestation. Use these checks in a pipeline or an admission policy to confirm that an image came from the VirtRigaud release workflow. Signatures are keyless: you match an identity, not a key.

## What a release publishes

Five images for `linux/amd64` and `linux/arm64`, under `ghcr.io/virtrigaud/virtrigaud/`: `manager`, `provider-libvirt`, `provider-vsphere`, `provider-proxmox` and `kubectl` (used by the chart's CRD hook).

| Artifact | What it is | Signed by |
|---|---|---|
| Signature | cosign keyless signature of the multi-arch index and of each image in it | The release workflow |
| SBOM | SPDX JSON, a cosign attestation of type `spdxjson` | The release workflow |
| Provenance | SLSA level 3, attestation type `slsaprovenance` | The SLSA generator's workflow |

cosign 2.2 or later verifies all three. The release page also has the SBOMs (`sbom-<component>.spdx.json`), the CLI binaries, the chart package and `checksums.txt`.

## Verify an image

The certificate identity of {{ version }} is:

```text title="Certificate identity"
https://github.com/VirtRigaud/virtrigaud/.github/workflows/release.yml@refs/tags/{{ version }}
```

An exact match is case-sensitive: the organisation is spelled `VirtRigaud`. The expression below ignores case and accepts any release tag. Use a digest instead of a tag when you can.

```bash title="Terminal"
IMAGE=ghcr.io/virtrigaud/virtrigaud/manager:{{ version }}
ISSUER=https://token.actions.githubusercontent.com
ID_RE='(?i)^https://github\.com/virtrigaud/virtrigaud/\.github/workflows/release\.yml@refs/tags/v'

# 1. Signature
cosign verify "$IMAGE" \
  --certificate-identity-regexp "$ID_RE" \
  --certificate-oidc-issuer "$ISSUER"

# 2. SBOM (SPDX)
cosign verify-attestation "$IMAGE" --type spdxjson \
  --certificate-identity-regexp "$ID_RE" \
  --certificate-oidc-issuer "$ISSUER"
```

Verify the provenance with `slsa-verifier`. The case of `--source-uri` matters:

```bash title="Terminal"
slsa-verifier verify-image ghcr.io/virtrigaud/virtrigaud/manager@sha256:<digest> \
  --source-uri github.com/VirtRigaud/virtrigaud
```

Or with cosign, accepting both identities:

```bash title="Terminal"
cosign verify-attestation "$IMAGE" --type slsaprovenance \
  --certificate-identity-regexp '(?i)^https://github\.com/(virtrigaud/virtrigaud|slsa-framework/slsa-github-generator)/' \
  --certificate-oidc-issuer "$ISSUER"
```

!!! warning "Policies that pin the old signer refuse these images"
    A policy that pins `https://github.com/projectbeskar/virtrigaud/...` refuses {{ version }} images. Update it before you upgrade. Images published before {{ version }} are under `ghcr.io/projectbeskar/virtrigaud/`. While both run side by side, accept both identities:

    ```text title="Certificate identity regexp"
    (?i)^https://github\.com/(projectbeskar|virtrigaud)/virtrigaud/\.github/workflows/release\.yml@refs/tags/v
    ```

## Verify a download

!!! note "Releases with `checksums.txt.bundle`"
    A release that has `checksums.txt.bundle` lists its files in `checksums.txt` by name and signs it. Verify the signature, then the files you downloaded:

    ```bash title="Terminal"
    cosign verify-blob checksums.txt --bundle checksums.txt.bundle \
      --certificate-identity-regexp "$ID_RE" --certificate-oidc-issuer "$ISSUER"
    sha256sum --check --ignore-missing checksums.txt
    ```

A release without `checksums.txt.bundle` has an unsigned `checksums.txt` that lists build paths, so match by file name:

```bash title="Terminal"
gh release download {{ version }} -R VirtRigaud/virtrigaud -p checksums.txt -p 'vrtg-linux-amd64'
grep ' ./[^ ]*/vrtg-linux-amd64$' checksums.txt | sed 's#  .*/#  #' | sha256sum --check
```

The SBOM files are in `checksums.txt` too. This lists the packages in the manager image:

```bash title="Terminal"
gh release download {{ version }} -R VirtRigaud/virtrigaud -p 'sbom-manager.spdx.json'
jq -r '.packages[].name' sbom-manager.spdx.json | sort
```

## What the project scans

- **Images:** Trivy scans every release. A HIGH or CRITICAL finding that has a fix fails the release of the manager and provider images. Findings without a fix, and the `kubectl` image, do not.
- **Code:** CI runs `govulncheck` on the root and SDK modules, and fails on a vulnerability the code can reach. Trivy also scans the repository and only reports.
- **Dependencies:** CI runs `go mod verify`. GitHub Actions are pinned to commit SHAs, except the SLSA generator, which must be referenced by tag.

!!! warning "An image that passed can still have known vulnerabilities"
    The provider images are based on Debian and can carry HIGH or CRITICAL advisories that Debian has not fixed. The Go module `github.com/google/cel-go` has the advisory GO-2026-6094, whose affected functions VirtRigaud does not call. Scan the images you deploy.

## Report a vulnerability

Do not describe a vulnerability in a public issue, pull request or other public channel. Report it privately through GitHub private vulnerability reporting: open the repository's **Security** tab and choose **Report a vulnerability**, or go directly to [github.com/VirtRigaud/virtrigaud/security/advisories/new](https://github.com/VirtRigaud/virtrigaud/security/advisories/new). Only you and the maintainers see the report. Include the affected component and versions, steps to reproduce, the impact and any mitigation, and leave out credentials, internal hostnames and customer data.

If that form is not available, open an [issue](https://github.com/VirtRigaud/virtrigaud/issues) titled `Security contact request` that contains no details of the problem, and a maintainer will arrange a private channel with you. The [security policy](https://github.com/VirtRigaud/virtrigaud/blob/main/SECURITY.md) has the full process.

Fixes go into the latest minor release on a best-effort basis. There is no response-time commitment and there are no long-term-support branches.

## Next

- [Upgrade](../operate/upgrade.md): roll a release out and check which image runs.
- [Transport security](tls.md): the certificates between the manager and providers.
- [Security model](index.md): what the manager enforces once it runs.
