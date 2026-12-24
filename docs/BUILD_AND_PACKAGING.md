# PyMOL-GTK Build, Packaging & Troubleshooting Guide (v0.0.6)

## 1. Local Development & Smoke Testing (Podman / Debian Trixie)

Build the reproducible Debian 13 (Trixie) container image and compile/smoke-test the C++ core (`_cmd`, `_champ`, `_gtk_gl`):

```bash
./scripts/podman-build.sh build-image
./scripts/podman-build.sh compile
./scripts/podman-build.sh test
```

## 2. Flatpak (`org.gnome.Platform//51`)

Manifest: `flatpak/io.github.antux912012.PyMOLGTK.yml`

```bash
flatpak remote-add --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak-builder --force-clean --install-deps-from=flathub \
  --repo=repo flatpak-build flatpak/io.github.antux912012.PyMOLGTK.yml
flatpak build-bundle repo io.github.antux912012.PyMOLGTK.flatpak \
  io.github.antux912012.PyMOLGTK master
```

Install locally:

```bash
flatpak install --user --reinstall -y io.github.antux912012.PyMOLGTK.flatpak
```

## 3. Snap (`core26` + `gnome` extension)

Manifest: `snap/snapcraft.yaml` (`strict` confinement, `amd64`).

### Install from Snap Store

```bash
sudo snap install pymol-gtk
```

### Remote Build (Launchpad / snapcraft.io)

```bash
snapcraft remote-build --launchpad-accept-public-upload
```

### Local Podman Build & Store Upload

```bash
podman run --rm --network=host \
  -e XDG_STATE_HOME=/tmp/state -e XDG_CACHE_HOME=/tmp/cache \
  -v "$PWD:/workspace" -w /workspace \
  localhost/ubuntu-snap-builder:latest \
  snapcraft pack --destructive-mode --platform=amd64

snapcraft upload --release=latest/stable pymol-gtk_0.0.6_amd64.snap
snapcraft upload-metadata pymol-gtk_0.0.6_amd64.snap --force
```

## 4. Arch Linux AUR

Files: `aur/PKGBUILD` and `aur/.SRCINFO` (tracks GitHub release tag `v0.0.6`).

```bash
cd aur
makepkg -si
```

## 5. Troubleshooting

- **Wayland-only / Headless EGL:** `src/gtk_gl/pymol_gtk_gl.cpp` automatically prefers `EGL_PLATFORM_SURFACELESS_MESA` (falling back to `EGL_DEFAULT_DISPLAY` and `EGL_PLATFORM_DEVICE_EXT`), so no `DISPLAY` or XWayland socket is required.
- **GTK 4.18+ `GskVulkanRenderer` & DMA-BUF:** `PyMOLGLViewport` uses `GL_BGRA` `Gdk.MemoryTexture` by default to avoid tiled DMA-BUF import failures on `GskVulkanRenderer`. Set `PYMOL_GTK_DMABUF=1` to opt into experimental DMA-BUF export.
