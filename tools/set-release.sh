#!/usr/bin/env bash
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
#
# Point the site at another VirtRigaud release: the pin, and the images in the
# example manifests. Pages read the pin, so they need no change.
#
# Usage: tools/set-release.sh v1.2.3
set -euo pipefail

new="${1:-}"
[[ "$new" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Usage: $0 v1.2.3 (a release, not a candidate)" >&2; exit 2; }

cd "$(dirname "${BASH_SOURCE[0]}")/.."
old="$(tr -d '[:space:]' < VIRTRIGAUD_VERSION)"
printf '%s\n' "$new" > VIRTRIGAUD_VERSION
grep -rlF "$old" src/examples | while read -r file; do
  sed -i "s|${old//./\\.}|$new|g" "$file"
done
echo "The site describes $new (was $old)."
