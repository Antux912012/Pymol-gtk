#!/usr/bin/env bash
# SPDX-License-Identifier: BSD-3-Clause
# Local reproducible Flatpak build using the shared Podman builder image
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE="${PYMOL_PODMAN_IMAGE:-localhost/debian-multi-builder:trixie}"
APP_ID="io.github.antux912012.PyMOLOpenSource"

echo "=== Building ${APP_ID} in Podman (${IMAGE}) ==="

podman run --rm --privileged \
  -v "${PROJECT_DIR}:/src" \
  -w /src \
  "${IMAGE}" \
  bash -euo pipefail -c "
    flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
    flatpak install --user -y --noninteractive flathub org.kde.Platform//6.8 org.kde.Sdk//6.8 io.qt.PySide.BaseApp//6.8
    flatpak-builder --user --disable-rofiles-fuse --force-clean --ccache --delete-build-dirs \
      --repo=/src/repo /tmp/pymol-flatpak-build /src/flatpak/${APP_ID}.yml
    flatpak build-bundle /src/repo /src/${APP_ID}.flatpak ${APP_ID} master
    sha256sum /src/${APP_ID}.flatpak > /src/SHA256SUMS.txt
  "

echo "✔ Built ${PROJECT_DIR}/${APP_ID}.flatpak"
