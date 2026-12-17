#!/usr/bin/env bash
# SPDX-License-Identifier: BSD-3-Clause
# Podman Debian 13 (Trixie) build helper for PyMOL-GTK
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE="${PYMOL_GTK_IMAGE:-localhost/pymol-gtk-builder:trixie}"
ACTION="${1:-shell}"

case "${ACTION}" in
  build-image)
    echo "=== Building Debian Trixie Podman image: ${IMAGE} ==="
    podman build -f "${PROJECT_DIR}/Containerfile.debian" -t "${IMAGE}" "${PROJECT_DIR}"
    ;;

  compile)
    echo "=== Compiling PyMOL C++ core (_cmd) inside ${IMAGE} ==="
    podman run --rm --network=none \
      -v "${PROJECT_DIR}:/src" \
      -w /src \
      "${IMAGE}" \
      bash -euo pipefail -c '
        pip3 install --upgrade --verbose --no-build-isolation --no-deps --no-index \
          --config-settings json=True --config-settings vmd-plugins=False --target=/src/.podman-install .
      '
    ;;

  test)
    echo "=== Running headless PyMOL & GTK4 GI smoke test inside ${IMAGE} ==="
    podman run --rm --network=none \
      -v "${PROJECT_DIR}:/src" \
      -w /src \
      "${IMAGE}" \
      bash -euo pipefail -c '
        export PYTHONPATH="/src/.podman-install:${PYTHONPATH:-}"
        python3 -c "import gi; gi.require_version(\"Gtk\", \"4.0\"); gi.require_version(\"Adw\", \"1\"); from gi.repository import Gtk, Adw; print(\"GTK4:\", Gtk.get_major_version(), Gtk.get_minor_version(), \"Adw:\", Adw.get_major_version(), Adw.get_minor_version())"
        xvfb-run -a python3 -m pymol -cq -d "fab ACDEFGH, test; save /tmp/smoke.pdb; quit"
      '
    ;;

  shell)
    podman run --rm -it \
      -v "${PROJECT_DIR}:/src" \
      -w /src \
      "${IMAGE}" \
      bash
    ;;

  *)
    echo "Usage: $0 {build-image|compile|test|shell}" >&2
    exit 1
    ;;
esac
