<!-- silmoril-latest-release -->
> **Latest Release (`v1.0.0` — SilMOriL / GNOME 51 / Python 3.14):** Rebranded from `PyMOL-GTK` to **SilMOriL** (`io.github.antux912012.SilMOriL`, with `pymol-gtk` compat symlink and automatic XDG migration), migrated to a hardened Unix-socket MCP bridge, added AlphaFold redirect pinning and `.pse`/`.psex` session trust gates, fixed EGL surfaceless/no-config fallbacks and Wayland fractional DPI scaling, and introduced **Explore / Analyze / Expert** Libadwaita workspace modes.  
> [GitHub Release v1.0.0](https://github.com/Antux912012/Pymol-gtk/releases/tag/v1.0.0) · [FlatPark](https://flatpark.org/apps/io.github.antux912012.PyMOLGTK/) · [Snapcraft](https://snapcraft.io/silmoril)
<!-- /silmoril-latest-release -->

<p align="center">
  <img src="flatpak/icons/128x128/io.github.antux912012.PyMOLGTK.png" width="128" height="128" alt="SilMOriL Icon">
</p>

# SilMOriL (`v1.0.0`)

> **Based on PyMOL™ technology.** Formerly distributed as **PyMOL-GTK**.

> **Trademark & Non-Affiliation Notice:** SilMOriL is an independent, unofficial community GTK4/Libadwaita molecular visualization workbench based on the [Open-Source PyMOL](https://github.com/schrodinger/pymol-open-source) source code. It is not affiliated with, endorsed by, or supported by Schrödinger, LLC. *PyMOL is a trademark of Schrödinger, LLC.*

---

## Acknowledgements & Upstream Credits

This project would not exist without the foundational work of:
- **Warren L. DeLano, Ph.D.** (creator of PyMOL), **Schrödinger, LLC**, and all contributors to **[Open-Source PyMOL (`schrodinger/pymol-open-source`)](https://github.com/schrodinger/pymol-open-source)** for releasing and maintaining the core C++ molecular graphics engine, `pymol.cmd` Python API, and scientific workflows under an open-source license.
- **[`kullik01/pymol-open-source-setup`](https://github.com/kullik01/pymol-open-source-setup)** for packaging inspiration and streamlined open-source PyMOL build patterns.

---

## Why SilMOriL?

Upstream Open-Source PyMOL ships a PyQt/PySide6 desktop shell (`pmg_qt`) that pulls in the Qt/KDE runtime stack on GNOME/GTK desktops. **SilMOriL** replaces `pmg_qt` with a native **GTK4 + Libadwaita (`PyGObject`)** frontend engineered for **GNOME on GNU/Linux** to:
- **Eliminate Qt/KDE runtime overhead** (zero `QtCore`, `QtWidgets`, `PySide6`, or `org.kde.Platform` dependencies).
- **Reduce CPU, RAM, and battery overhead on lower-spec machines** (tuned for Intel 4th Gen+ / Haswell HD Graphics and equivalent AMD GCN-era GPUs).
- **Preserve 100% of PyMOL's Python API, CLI commands, and OpenGL Internal GUI** (`cmd.*`, `PyMOL>` command line with Tab-completion and history, `COrtho` 3D viewport/object panel/sequence bar, and PyMOL plugin compatibility).

---

## Key Features & `v1.0.0` Architecture

1. **Hardened Offscreen EGL OpenGL Compatibility Bridge (`src/gtk_gl/pymol_gtk_gl.cpp` + `modules/pmg_gtk/pymol_gl_viewport.py`):**
   - GTK4's `Gtk.GLArea` mandates OpenGL 3.2+ Core Profile, whereas PyMOL's C++ renderer requires an **OpenGL 2.1+ Compatibility Profile**.
   - SilMOriL creates an offscreen **EGL Compatibility Profile** context (`EGL_PLATFORM_SURFACELESS_MESA` primary, with `EGL_DEFAULT_DISPLAY`, `EGL_PLATFORM_DEVICE_EXT`, `EGL_SURFACE_TYPE = EGL_DONT_CARE`, and `EGL_KHR_no_config_context` fallbacks for Wayland-only Flatpak, X11, and headless Mesa CI setups) backed by a GPU-limit-clamped `GL_TEXTURE_2D` FBO.
   - Frames transfer via **`GL_BGRA` `Gdk.MemoryTexture`** by default for universal compatibility with GTK 4.18+ `GskVulkanRenderer`, NGL, GL, and Cairo (with optional `PYMOL_GTK_DMABUF=1`, `EGL_KHR_fence_sync`, and 3-strike fallback).
   - **Wayland Fractional DPI Scaling:** Connects `surface.connect("notify::scale", ...)` to track 125% / 150% / 175% display scales cleanly.
2. **Native GNOME / Libadwaita Workbench (`modules/pmg_gtk/`):**
   - **Explore / Analyze / Expert** linked mode toggle persisted in `prefs.json`, paired with `Adw.HeaderBar`, `Gtk.PopoverMenuBar`, and portal-native `Gtk.FileDialog` wrappers.
   - **Collapsible Utility Sidebar:** **Builder**, **Scenes**, **Volume** (Cairo curve + density histogram), scrollable **Wizard** inspector, and searchable **All Settings**.
   - **Keyboard-Accessible Sequence Strip (`F7`):** `14px` residue ruler, `Left`/`Right`/`Home`/`End`/`Shift+Arrow`/`Space`/`Enter` navigation, and AT-SPI announcements.
   - **Command Palette (`Ctrl+K`):** Capture-phase keyboard navigation (`Up`/`Down`/`Return`/`Escape`), plain-English workflow aliases, and background AlphaFold / PDB fetching.
   - **Classic PyMOL Objects & Layers Panel (`A / S / H / L / C`, `F10`):** Dockable Right or Left.
   - **Interactive 6-Step Guided Tour** (`Escape` to close, persisted completion), **Commands Manual (`F1`)**, **Movable Island Command Bar (`Ctrl+I`)**, **Side-by-Side Comparison (`grid_mode=1` + Align / Super / CEAlign RMSD)**, **PDB & Python Studio**, **Ligand 2D Interaction Maps**, **Measurements & Contacts**, **Export to R (`rgl` / `r3dmol` / Quarto)**, and **CCDC / COD Crystal Fetch**.
   - **Safe Session & Recovery Architecture:** One-time non-destructive migration from `pymol-gtk` XDG directories, per-PID `flock()` lockfiles, `0600` atomic autosaves, recursive **256 MiB** undo/redo byte budget, and **`.pse`/`.psex` Trust Gate** dialogs.
3. **Security-Hardened Local MCP Server (`modules/pmg_gtk/mcp_server.py`):**
   - Replaces TCP port binding with a **`0600` Unix domain socket** (`$XDG_RUNTIME_DIR/silmoril/mcp.sock`, or `$XDG_RUNTIME_DIR/app/$FLATPAK_ID/mcp.sock` inside Flatpak).
   - Per-session Bearer token passed via `SILMARIL_MCP_TOKEN`, strict `pymol_fetch` regex/format allowlist, static align dispatch, and `pymol_run_command` **disabled by default** unless `SILMARIL_MCP_ALLOW_EXEC=1` is set.
   - AlphaFold fetches use an `alphafold.ebi.ac.uk`-pinning `HTTPRedirectHandler` with a 50 MiB size cap and `0600` temp files.
4. **PyMOL Plugin Compatibility (`mimic_pmg_tk.py`, `mimic_tk.py`, `managergui_gtk.py`):**
   - Proper top-level `addmenu` routing, per-menu action tracking for `deletemenuitems()`, `end="end"` support, and `tkinter` shims routed to `Adw.AlertDialog` / `Gtk.FileDialog`.

---

## Screenshots

| Main Workbench (`1ubq`) | Side-by-Side Comparison (`1ubq` vs `1BBB`) |
| :---: | :---: |
| ![SilMOriL Main Workbench](flatpak/screenshots/screenshot-main.png) | ![SilMOriL Side-by-Side Comparison](flatpak/screenshots/screenshot-side-by-side.png) |

| Interactive CLI &amp; Log | Guided Tour &amp; Welcome | Save-Before-Closing Safety |
| :---: | :---: | :---: |
| ![SilMOriL Console](flatpak/screenshots/screenshot-console.png) | ![SilMOriL Guided Tour](flatpak/screenshots/screenshot-welcome.png) | ![SilMOriL Save Prompt](flatpak/screenshots/screenshot-save-prompt.png) |

---

## Companion Ecosystem (Arda-Tech)

SilMOriL works seamlessly alongside our open-source scientific & desktop tools:
- **[Imladris](https://github.com/Antux912012/imladris)** (`v0.60.0`) — Native Vala/GTK4 scientific workbench (R, Python, Bioconductor, Quarto, AlphaFold, Galaxy).
- **[Imladris on Web](https://github.com/Antux912012/imladris-on-web)** (`v0.4.1`) — Self-hosted collaborative CRDT studio for browser teams and regulated research labs.
- **[Belfalas](https://github.com/Antux912012/Belfalas)** (`v1.2.3`) — Native GTK4/Libadwaita/Vala presentation studio (Visual Canvas, Markdown/CSS, and LaTeX Beamer).
- **[Mithrandir](https://github.com/Antux912012/mithrandir)** (`v2.0.0`) — Native Rust/C++20/GTK4 GNU/Linux system cleaner, optimizer, and diagnostics utility.

---

## Distribution (Flatpak, FlatPark, Snap & AUR)

- **GitHub Releases (`v1.0.0`):** [Download `SilMOriL.flatpak`, extra-data tarball, `silmoril_1.0.0_amd64.snap`, and `SHA256SUMS.txt`](https://github.com/Antux912012/Pymol-gtk/releases/tag/v1.0.0)
- **Flatpak Manifest:** `flatpak/io.github.antux912012.SilMOriL.yml` (automated GNOME 51 CI builds & sandbox smoke tests in `.github/workflows/build-gtk4-flatpak.yml`)
- **FlatPark:** [PR #2872](https://github.com/flatpark/flatpark/pull/2872) (`registry/io.github.antux912012.PyMOLGTK/` updated to SilMOriL `v1.0.0`)
- **Snap (`strict` confinement, `core26`):** `snap/snapcraft.yaml` (`silmoril_1.0.0_amd64.snap` with `pymol-gtk` compat symlink)
- **Arch Linux AUR:** `aur/PKGBUILD` (`pkgname=silmoril`, `provides=('silmoril' 'pymol-gtk')`, `replaces=('pymol-gtk')`)
- **Build & Packaging Docs:** See [docs/BUILD_AND_PACKAGING.md](docs/BUILD_AND_PACKAGING.md)

---

## Privacy, Security & Non-Commercial Disclaimer

- **Non-Commercial & Scientific Use:** SilMOriL is distributed as non-commercial open-source software **"AS IS"** without warranty of any kind and is **not intended for clinical, medical, or diagnostic use**.
- **License:** Open-Source PyMOL License ([`LICENSE`](LICENSE), `LicenseRef-PyMOL-Open-Source`) and `BSD-3-Clause` ([`LICENSE.packaging`](LICENSE.packaging)); see [`NOTICE`](NOTICE).
- **Privacy (Zero Telemetry):** Zero analytics, crash reports, or usage telemetry. User-initiated `Fetch` requests connect over HTTPS to public scientific repositories (wwPDB/RCSB/PDBe/PDBj/PubChem/AlphaFold DB).
- **Security:** Only open `.pse`/`.psex` sessions or `.py` scripts from trusted sources. Report vulnerabilities via [GitHub Security Advisories](https://github.com/Antux912012/Pymol-gtk/security).

*PyMOL is a trademark of Schrödinger, LLC.*

---

<p align="center">
  <a href="https://lounge.ai/@antux912012"><img src="https://lounge.ai/api/badge/antux912012" alt="Antonio De Gaetano on AI Lounge" height="28"></a>
</p>
