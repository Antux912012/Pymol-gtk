<p align="center">
  <img src="flatpak/icons/128x128/io.github.antux912012.PyMOLGTK.png" width="128" height="128" alt="PyMOL-GTK Icon">
</p>

# PyMOL-GTK (v0.0.3 — Experimental)

> **Experimental Status:** PyMOL-GTK is currently at an **experimental stage (`v0.0.3`)**. All bug reports, testing on diverse molecular systems, and pull requests are warmly welcomed!

> **Trademark & Non-Affiliation Notice:** PyMOL-GTK is an independent, unofficial community GTK4/Libadwaita port based on the [Open-Source PyMOL](https://github.com/schrodinger/pymol-open-source) source code. It is not affiliated with, endorsed by, or supported by Schrödinger, LLC. *PyMOL is a trademark of Schrödinger, LLC.*

---

## Acknowledgements & Upstream Credits

This project would not exist without the foundational work of:
- **Warren L. DeLano, Ph.D.** (creator of PyMOL), **Schrödinger, LLC**, and all contributors to **[Open-Source PyMOL (`schrodinger/pymol-open-source`)](https://github.com/schrodinger/pymol-open-source)** for releasing and maintaining the core C++ molecular graphics engine, `pymol.cmd` Python API, and scientific workflows under an open-source license.
- **[`kullik01/pymol-open-source-setup`](https://github.com/kullik01/pymol-open-source-setup)** for packaging inspiration and streamlined open-source PyMOL build patterns.

---

## Why PyMOL-GTK?

Upstream Open-Source PyMOL ships a PyQt/PySide6 desktop shell (`pmg_qt`) that pulls in the Qt/KDE runtime stack on GNOME/GTK desktops. **PyMOL-GTK** replaces `pmg_qt` with a native **GTK4 + Libadwaita (`PyGObject`)** frontend engineered specifically for **GNOME on GNU/Linux** to:
- **Eliminate Qt/KDE runtime overhead** (zero `QtCore`, `QtWidgets`, `PySide6`, or `org.kde.Platform` dependencies).
- **Reduce CPU, RAM, and battery overhead on lower-spec machines** (tested and tuned for Intel 4th Gen+ / Haswell HD Graphics and equivalent AMD GCN-era GPUs).
- **Preserve 100% of PyMOL's Python API, CLI commands, and OpenGL Internal GUI** (`cmd.*`, `PyMOL>` command line with Tab-completion and history, `COrtho` 3D viewport/object panel/sequence bar, and PyMOL plugin compatibility).

---

## Detailed Architecture & Changes

1. **Zero-Regression OpenGL Compatibility Bridge (`src/gtk_gl/pymol_gtk_gl.cpp` + `modules/pmg_gtk/pymol_gl_viewport.py`):**
   - GTK4's `Gtk.GLArea` mandates OpenGL 3.2+ Core Profile, whereas PyMOL's C++ renderer requires an **OpenGL 2.1+ Compatibility Profile**.
   - PyMOL-GTK creates an offscreen **EGL Compatibility Profile** context backed by a `GL_TEXTURE_2D` + `EGLImageKHR` FBO, exporting frames via **zero-copy DMA-BUF** (`Gdk.DmabufTextureBuilder`) on Wayland/X11 with an automatic **`GL_BGRA` `Gdk.MemoryTexture` fallback** (reading directly into `PyBytes` without intermediate copies or R/B swizzling).
   - Patched 4 hardcoded `FBO = 0` bindings in PyMOL's C++ core (`layer5/PyMOL.cpp`, `layer1/Ortho.cpp`, `layer1/SceneRender.cpp`, `layer0/ShaderMgr.cpp`, `layer0/GenericBuffer.cpp`) so non-zero FBOs resize and pick cleanly.
2. **Native GNOME / Libadwaita Shell (`modules/pmg_gtk/`):**
   - `Adw.ApplicationWindow` + `Adw.ToolbarView` + `Adw.HeaderBar` + `Gtk.PopoverMenuBar` dynamically generated from `PyMOLDesktopGUI.get_menudata(cmd)`.
   - Portal-native `Gtk.FileDialog` and `Adw.Dialog` wrappers (`file_dialogs.py`) for PDB/EMDB/AlphaFold fetch (with chain & biological assembly options), trajectories, MTZ/CCP4 maps, alignments, and 3D exports.
   - Collapsible `Adw.OverlaySplitView` utility sidebar housing **Builder** (chemical/protein/nucleic + bond-order/charge), **Scenes** (`Gdk.Texture` thumbnails), **Volume** (Cairo curve + density histogram + presets), scrollable native **Wizard** inspector (`Mutagenesis`, `Measurement`, `Pair Fit`), and searchable **All Settings** (`Gtk.ColumnView` + `Gtk.FilterListModel`).
   - **Tabbed Workspaces & Side-by-Side Comparison (`Adw.TabView` + `grid_mode=1`):** Switch between multiple workspace scenes/views and compare structures side-by-side with built-in **Align / Super / CEAlign** RMSD readout.
   - **Bi-Directional Sequence Viewer Strip (`F7`):** Virtualized Cairo residue ribbon with object/chain selector, residue & motif search, hover telemetry (`resn`, `resi`, secondary structure, B-factor), click selection, and right-click context menu.
   - **Scientific Workflow & Safety Upgrades:** Global session **Undo/Redo** (`Ctrl+Z` / `Ctrl+Shift+Z`), periodic **Crash Auto-Recovery**, **Save-Before-Closing** prompt, **Okabe–Ito / Viridis / Cividis / AlphaFold pLDDT** colorblind-safe palettes, 1-click **Binding-Site Focus & Polar Contacts**, non-blocking **Render Studio** (`1080p` / `4K` / `300 DPI` presets with progress/ETA), and reproducible **`.pml` script export**.
   - `GtkSourceView 5` script editor (`TextEditor.py`) with `.pml` syntax highlighting.
3. **Intel 4th Gen+ & AMD GCN Performance Optimizations:**
   - Guarded `eglMakeCurrent` context switches, adaptive idle polling (`20ms` active → `250ms` idle backoff), `do_snapshot()` texture caching (`_dirty`), gated passive pointer motion, bounded `Gtk.TextView` log buffer (`4000` lines), and idle-aware telemetry.
4. **PyMOL Plugin Compatibility (`mimic_pmg_tk.py`, `mimic_tk.py`, `managergui_gtk.py`):**
   - `HAVE_GTK` + `addmenuitemgtk()` in `modules/pymol/plugins/__init__.py`.
   - `tkinter` / `tkMessageBox` / `tkFileDialog` / `tkSimpleDialog` shims via `sys.meta_path` routed to `Adw.AlertDialog` and `Gtk.FileDialog` (works even without `python3-tk`).
   - Native GTK4 frontends for `lightingsettings_gui` and `apbs_gui`, plus graceful `QtNotAvailableError` handling for Qt-only plugins.

---

## Screenshots

| Main Workbench (`il2.pdb`) | Collapsible Builder &amp; Utility Sidebar |
| :---: | :---: |
| ![PyMOL-GTK Main Workbench](flatpak/screenshots/screenshot-main.png) | ![PyMOL-GTK Utility Sidebar](flatpak/screenshots/screenshot-sidebar.png) |

---

## Sandboxed Distribution (Flatpak, FlatPark & Snap)

PyMOL-GTK is packaged exclusively as sandboxed **Flatpak** (Flathub &amp; FlatPark compliant on `org.gnome.Platform//50`) and **Snap** (`strict` confinement on `core26` with `gnome` extension):
- **Flatpak (GitHub / Flathub):** `flatpak/io.github.antux912012.PyMOLGTK.yml` (automated builds in `.github/workflows/build-gtk4-flatpak.yml`)
- **FlatPark:** Registered in `Antux912012/flatpark` under `registry/io.github.antux912012.PyMOLGTK/`
- **Snap:** `snap/snapcraft.yaml` (published as `pymol-gtk_0.0.3_amd64.snap` on GitHub Releases `v0.0.3`)

---

## Privacy, Security & Non-Commercial Disclaimer

- **Non-Commercial & Scientific Use:** PyMOL-GTK is distributed as non-commercial open-source software **"AS IS"** without warranty of any kind and is **not intended for clinical, medical, or diagnostic use**.
- **Privacy (Zero Telemetry):** PyMOL-GTK collects zero analytics, crash reports, or usage telemetry. Local preferences and recent-file history remain on-device. User-initiated `Fetch` requests connect over HTTPS to public scientific repositories (wwPDB/RCSB/PDBe/PDBj/PubChem/AlphaFold DB).
- **Security:** Only open `.pse` sessions (which use Python `pickle`), `.py` scripts, or third-party plugin URLs (`https://` only) from trusted sources. Report vulnerabilities via [GitHub Security Advisories](https://github.com/Antux912012/Pymol-gtk/security) or issues.

---

## Contributing

PyMOL-GTK is experimental (`v0.0.3`). Contributions—especially testing on Intel/AMD/NVIDIA Wayland & X11 setups, third-party PyMOL plugins, and AppStream/packaging improvements—are very welcome via issues and pull requests!

*PyMOL is a trademark of Schrodinger, LLC.*
