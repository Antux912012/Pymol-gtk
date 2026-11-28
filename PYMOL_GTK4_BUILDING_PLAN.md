# PyMOL-GTK: Deep Dependency Audit & GTK4 / Libadwaita Migration Building Plan

**Working Directory:** `/run/media/antonio/DevDisk/Projects/Pymol-GTK`  
**Upstream Base:** `schrodinger/pymol-open-source` (`master`, commit `f00de94f`)  
**Target Runtime:** GTK 4.14+ / Libadwaita 1.5+ / PyGObject / `org.gnome.Platform` (Zero Qt, Zero KDE)  
**Local Build Container:** Podman + Debian 13 (`trixie`) ([`Containerfile.debian`](Containerfile.debian))

> **Trademark & Non-Affiliation Notice:** PyMOL-GTK is an independent, unofficial community GTK4/Libadwaita port based on the Open-Source PyMOL source code. It is not affiliated with, endorsed by, or supported by Schrödinger, LLC. *PyMOL is a trademark of Schrödinger, LLC.*

---

## 1. Executive Audit Findings (Verified Against Source Code)

| Audit Area | Verified Result | Codebase Evidence |
| :--- | :--- | :--- |
| **KDE Dependencies** | **ZERO** direct or indirect code/build dependencies | `pyproject.toml`, `setup.py`, `CMakeLists.txt`, `modules/pymol/Qt/__init__.py` contain **0** KDE/KF5/KF6/KIO/Plasma imports or links. KDE only entered the earlier Flatpak via `org.kde.Platform` to supply Qt6. |
| **C++ Core (`pymol._cmd`) Qt Coupling** | **ZERO** link-time or runtime Qt dependencies | `setup.py:573-598, 762-768` links only `png`, `freetype`, `xml2`, `GL`, `GLEW` (+ optional `msgpack`, `netcdf`). Only 4 C++ comments reference `QOpenGLWidget` FBO behavior (`PyMOL.cpp:2221`, `ShaderMgr.h:337`, `Ortho.cpp:628`). |
| **Python Qt Footprint** | **7,707 LOC** Python + **19 `.ui` forms** (4,060 LOC) | `modules/pmg_qt/` (18 files, 7,247 LOC) + `modules/pymol/Qt/` (2 files, 460 LOC) + 6 dispatch touchpoints in `modules/pymol/`. |
| **Internal GUI (OpenGL)** | **100% Toolkit-Free** (Zero GTK4 rewrite needed) | 3D viewport, right-hand object/selection panel, `A/S/H/L/C` popup menus, sequence bar, mouse matrix, movie timeline, built-in wizards, and internal `PyMOL>` prompt are rendered inside OpenGL by C++ `COrtho` (`layer1/Ortho.cpp:2263-2486`). |
| **OpenGL Profile Risk** | **CRITICAL SHOWSTOPPER for raw `Gtk.GLArea`** | PyMOL C++ requires **OpenGL 2.1 Compatibility Profile** (even with `use_shaders=1`: `ALWAYS_IMMEDIATE_OR(x) true` in `os_gl.h:8`, **0 VAOs** in `GLVertexBuffer`/`CGOGL`, every-frame `glMatrixMode`/`glPushMatrix`/`glDisable(GL_LIGHTING)`, `GL_QUADS` spheres, `glBegin(GL_POLYGON)` volumes, `GL_CLAMP`/`GL_LUMINANCE_ALPHA`, GLSL 1.10/1.20). GTK4's `Gtk.GLArea` **only creates OpenGL 3.2+ Core Profile / GLES**. |
| **Non-Zero FBO Support** | **~85% Ready (4 specific C++ bugs to patch)** | `PyMOL.cpp:2220-2241` already captures non-zero FBOs, but caches the handle only once and leaks hardcoded `FBO = 0` in 4 files. |

---

## 2. Verified Qt & KDE Dependency Matrix

### 2.1 Qt Submodules Audited
* **Used:** `QtCore`, `QtGui`, `QtWidgets`, `QtOpenGLWidgets` (Qt6), `QtOpenGL` (legacy Qt5), `QtUiTools`/`uic`.
* **Not Used (0 references):** `QtNetwork`, `QtPrintSupport`, `QtSql`, `QtWebEngine`, `QtSvg`, `QtMultimedia`, `QtDBus`, `QtQml`, `QtQuick`, and all KDE Frameworks (`KF5`/`KF6`).

### 2.2 Direct Reuse (100% Pure Python — Zero Qt)
These modules require **zero porting** and can be subclassed or imported directly by `pmg_gtk`:
* `modules/pymol/_gui.py` (1,038 LOC): `PyMOLDesktopGUI` base class — complete top-level menubar specification (`get_menudata()`), command history/tab-completion, movie helpers, and `~/.pymol/recent.db` SQLite history.
* `modules/pymol/menu.py` (1,850 LOC): OpenGL popup menus.
* `modules/pymol/shortcut_manager.py` (139 LOC) & `save_shortcut.py` (71 LOC).
* `modules/pmg_qt/builder.py` lines `1-1016`: All 11 interactive Builder `Wizard` subclasses (only `@PopupOnException.decorator` needs decoupling).
* `modules/pmg_qt/syntax/pmlparser.py` (139 LOC): Pure-Python PML lexer/parser.
* `modules/pymol/plugins/repository.py` (388 LOC) & `data/startup/apbs_gui/{electrostatics,creating}.py` (446 LOC).

### 2.3 Six Dispatch Touchpoints in `modules/pymol/`
Only 6 files outside `Qt/` and `plugins/` reference `pmg_qt` or Qt:
1. `modules/pymol/__init__.py:415-426` — add `elif invocation.options.gui == 'pmg_gtk':` launching `pmg_gtk.pymol_gtk_gui.execapp()`.
2. `modules/pymol/invocation.py:67,84,140` — support `-N pmg_gtk` (and make `pmg_gtk` default in PyMOL-GTK builds).
3. `modules/pymol/gui.py:28-36,44-92` — generalize `get_qtwindow()` with `get_gtkwindow()` / `get_window()`.
4. `modules/pymol/colorramping.py:11,170-211` — dispatch `volume_color()` / `volume_panel()` to `pmg_gtk.volume.VolumePanel`.
5. `modules/pymol/viewing.py:1450-1454` — dispatch `cmd.window()` to active GUI window.
6. `modules/pymol/diagnosing.py:62,100,140-169` — report GTK4, Libadwaita, PyGObject, and EGL/OpenGL diagnostics.

---

## 3. Solving the OpenGL Compatibility Profile Problem in GTK4

Because GTK4 dropped OpenGL Compatibility Profile support from `Gtk.GLArea` (mandating OpenGL 3.2+ Core or GLES 3.0), dropping PyMOL directly into `Gtk.GLArea` produces `GL_INVALID_OPERATION` / `GL_INVALID_ENUM` and a blank screen.

### Recommended Two-Phase Viewport Architecture

#### Phase 1 (Ships 100% Working PyMOL-GTK Immediately — Zero Renderer Regressions)
Implement a clean `PyMOLGLViewport(Gtk.Widget)` backed by a compact C/C++ bridge (`pymol._gtk_gl`, ~350–500 LOC using `libepoxy`, `EGL`, and `GBM`):
1. **Offscreen EGL Compatibility Context:** Create a surfaceless EGL context with `EGL_OPENGL_API` + `EGL_CONTEXT_OPENGL_COMPATIBILITY_PROFILE_BIT` (OpenGL 2.1–4.6 Compat). This runs **100% of PyMOL's existing fixed-function, volume, OIT, and GLSL 1.10/1.20 shaders unmodified**.
2. **Double-Buffered FBO + Zero-Copy DMA-BUF (`Gdk.DmabufTextureBuilder`, GTK 4.14+):**
   * Render PyMOL into a GBM-backed `EGLImage` color attachment + depth/stencil renderbuffer.
   * Export via `eglExportDMABUFImageMESA` and wrap in `Gdk.DmabufTextureBuilder` → `Gdk.Texture`.
   * Composite in `Gtk.Widget.do_snapshot()` with a Y-flip transform (`graphene_matrix` scale Y = `-1`).
   * Works identically on **Wayland & X11** and across **all GSK4 renderers** (GL, NGL, and **Vulkan** — default in GTK 4.16+), with full native Libadwaita CSD, popovers, rounded corners, and overlays!
3. **Automatic Software / Non-DMA-BUF Fallback (`Gdk.MemoryTexture`):**
   * If DMA-BUF export is unavailable (e.g., `llvmpipe` in headless CI or older drivers), read back via `glReadPixels` into `GLib.Bytes` → `Gdk.MemoryTexture`.

#### Mandatory C++ FBO Fixes (Required for Both Phase 1 and Phase 2)
Patch these 4 verified `FBO = 0` bugs in PyMOL's C++ core:
1. **`layer5/PyMOL.cpp:2246-2258`:** Refresh `defaultBackbuffer.framebuffer` and `defaultBackbuffer.drawBuffer` dynamically when the viewport FBO changes on resize/realize (instead of caching only once on first draw).
2. **`layer1/Ortho.cpp:1836-1843, 1870`:** Use `defaultBackbuffer.framebuffer` instead of hardcoding `topLevelConfig.framebuffer = 0`.
3. **`layer1/SceneRender.cpp:322-328`:** Use `defaultBackbuffer.framebuffer` instead of `OpenGLDefaultFramebufferID` (`0`) during picking.
4. **`layer0/ShaderMgr.cpp:1854-1855, 1883-1884` & `layer0/GenericBuffer.cpp:519`:** Bind `defaultBackbuffer.framebuffer` instead of literal `0` in `readPixelsFrom`, `drawPixelsTo`, and `fbo::unbind()`.

#### Phase 2 (Optional Long-Term Upstreamable OpenGL 3.3 Core Profile Port)
Once Phase 1 is shipping and tested, optionally modernize PyMOL's C++ renderer to **OpenGL 3.3 Core Profile** and swap `PyMOLGLViewport`'s backend to native `Gtk.GLArea`:
* Remove `ALWAYS_IMMEDIATE_OR(x) true` (`layer0/os_gl.h:8`) and fixed-function state calls (`PyMOL.cpp:2133-2162`, `Ortho.cpp:2782-2845`, `SceneRender.cpp`).
* Add VAO management to `GLVertexBuffer` / `CGOGL` and eliminate client-side vertex arrays.
* Switch sphere impostors from `GL_QUADS` → `GL_TRIANGLES` (`CGOGL.cpp:712`), rewrite `ObjectVolumeDrawSlice` `glBegin(GL_POLYGON)` to VBO (`ObjectVolume.cpp:868-1060`), replace `GL_CLAMP` / `GL_LUMINANCE_ALPHA` / `glGetString(GL_EXTENSIONS)`, and upgrade ~20 shaders in `data/shaders/` to `#version 330 core`.

---

## 4. Phased Implementation Plan (`pmg_gtk`)

### Milestone 0 — Debian Podman Container & C++ FBO Patches (Week 1)
* Build the reproducible Debian 13 (`trixie`) Podman container (`Containerfile.debian` + `scripts/podman-build.sh`).
* Compile `pymol._cmd` inside Podman with Python 3.13 / GTK 4.18 / Libadwaita 1.7 (`--config-settings json=True --config-settings vmd-plugins=False`).
* Apply the 4 C++ FBO fixes and verify headless tests (`pymol -ckqy testing/testing.py`).

### Milestone 1 — `pymol._gtk_gl` EGL/DMA-BUF Bridge + `PyMOLGLViewport` (Weeks 2–3)
* Implement `src/gtk_gl/` (`pymol._gtk_gl` C extension via `setup.py` or Meson): EGL Compat context, GBM/DMA-BUF FBO allocation, `Gdk.DmabufTextureBuilder` + `Gdk.MemoryTexture` fallback.
* Implement `modules/pmg_gtk/pymol_gl_viewport.py` & `modules/pmg_gtk/keymapping.py`:
  * **Main-thread affinity:** Call `SingletonPyMOL().start()` strictly on the GTK main thread (`PIsGlutThread()` in `layer1/P.cpp:2455`).
  * **Coordinate scaling:** Convert GTK4 logical `(x, y)` to PyMOL bottom-left physical pixels: `px = int(scale * x)`, `py = int(scale * (alloc_height - y))`.
  * **Input controllers:** `Gtk.GestureClick` (buttons `1→0, 2→1, 3→2`), `Gtk.EventControllerMotion` (`pymol.drag`), `Gtk.EventControllerScroll` (buttons `3`/`4`), `Gtk.GestureZoom` + `Gtk.GestureRotate`, `Gtk.EventControllerKey` (multiplexing ASCII `state=-1` and GLUT special `state=-2` through `pymol.button(k, state, 0, 0, mod)`), and `Gtk.DropTarget` (`Gdk.FileList`).
  * **Idle / Frame Clock:** `add_tick_callback` while animating + `GLib.timeout_add(20, ...)` when idle driving `pymol.idle()` & `pymol.getRedisplay()`.
  * **Thread hooks:** Implement `cmd._call_in_gui_thread` and `cmd._call_with_opengl_context` via `GLib.idle_add` + `threading.Event`.

### Milestone 2 — P0 Libadwaita Shell, Menus, Command Bar & File Dialogs (Weeks 4–5)
* `modules/pmg_gtk/pymol_gtk_gui.py`:
  * `Adw.Application` + `Adw.ApplicationWindow` subclassing `pymol._gui.PyMOLDesktopGUI`.
  * `Adw.ToolbarView` with `Adw.HeaderBar`, `Gtk.PopoverMenuBar` generated dynamically from `self.get_menudata(cmd)` (`Gio.Menu` + `Gio.SimpleAction`, synced every 500 ms via `cmd.get_setting_updates()`).
  * Collapsible External GUI (`Gtk.Revealer` / `Gtk.Paned`): monospace feedback `Gtk.TextView` (`pcatch._install()`), `PyMOL>` `Gtk.Entry` with Tab-completion & Up/Down history, 4-row quick-action toolbar, Draw/Ray `Gtk.Popover` (`render.ui`), `Gtk.ProgressBar` + destructive-action Abort button.
  * Clipboard export via `Gdk.Clipboard` + `Gdk.Texture`; `Adw.AboutDialog` with Schrödinger copyright & PyMOL™ trademark notice.
* `modules/pmg_gtk/file_dialogs.py`:
  * Replace `QFileDialog` with portal-native `Gtk.FileDialog` (Wayland/Flatpak safe).
  * Port the 10 P0 `.ui` dialogs (`askpartial`, `fetch`, `load_aln`, `load_mae`, `load_map`, `load_mtz`, `load_traj`, `save_molecule`, `save_object`, `png`) to `Adw.Dialog` / `Adw.PreferencesGroup`.

### Milestone 3 — P1 Domain Panels & Editors (Weeks 6–8)
* **Builder Panel (`pmg_gtk/builder.py`):** Reuse `builder.py:1-1016` wizards verbatim; build 3-tab `Adw.ViewStack` (Chemical / Protein / Nucleic Acid) inside an `Adw.OverlaySplitView` drawer.
* **Volume Transfer Function Editor (`pmg_gtk/volume.py`):** Port `QPainter` canvas to `Gtk.DrawingArea` + Cairo (`set_draw_func`) + `Gtk.ColorDialog`.
* **Tabular & Tree Inspectors:**
  * `advanced_settings_gui.py` → `Gtk.ColumnView` + `Gtk.FilterListModel` + `Gtk.SearchEntry`.
  * `properties_dialog.py` → `Gtk.ColumnView` + `Gtk.TreeListModel`.
  * `shortcut_menu_gui.py` → `Gtk.ColumnView` wrapping `pymol.shortcut_manager.ShortcutManager`.
  * `scene_bin_gui.py` → `Gtk.ListBox` with `Gdk.Texture.new_from_bytes` PNG thumbnails + drag-reorder.
  * `colors` & `movieexport` dialogs → `Adw.Dialog`.
  * `TextEditor.py` → `GtkSource.View` (`GtkSourceView 5`) with `pmlparser.py` / PML syntax highlighting.

### Milestone 4 — P2 Plugin System, Startup Plugins & `org.gnome.Platform` Flatpak (Weeks 9–10)
* **3-Tier Plugin Compatibility:**
  1. *Tier 1 (CLI / Legacy Menu):* `pmg_gtk/mimic_pmg_tk.py` (`Gio.Menu` adapter) + `pmg_gtk/mimic_tk.py` (`MetaPathFinder` shim for `tkMessageBox`/`tkFileDialog`).
  2. *Tier 2 (Native GTK4 Plugins):* Add `HAVE_GTK`, `GtkNotAvailableError`, and `addmenuitemgtk()` in `modules/pymol/plugins/__init__.py`; implement `managergui_gtk.py`; port `data/startup/apbs_gui` and `data/startup/lightingsettings_gui` to support `HAVE_GTK`.
  3. *Tier 3 (Third-Party Qt Plugins):* Keep `HAVE_QT = False` under `pmg_gtk` so Qt-only plugins fail gracefully via `QtNotAvailableError` without crashing.
* **Flatpak Migration (`io.github.antux912012.PyMOLGTK`):**
  * Replace `org.kde.Platform//6.8` + `io.qt.PySide.BaseApp//6.8` with **`org.gnome.Platform//50` (or `51`)**!
  * Drop `QT_QPA_PLATFORM=xcb` workaround — native Wayland + Vulkan/NGL compositing works out of the box.
  * Update `.github/workflows/sync-build-release.yml` for automated 12h upstream sync + GTK4 Flatpak build & smoke tests.

---

## 5. Debian Podman Build Environment (`Containerfile.debian`)

Consistent with the Podman workflow used for Imladris and sibling projects (`localhost/debian-multi-builder:trixie`), PyMOL-GTK uses a reproducible **Debian 13 (`trixie`)** Podman container ([`Containerfile.debian`](Containerfile.debian)) and helper script ([`scripts/podman-build.sh`](scripts/podman-build.sh)):

* **Base Image:** `docker.io/library/debian:trixie-slim` (or `localhost/debian-multi-builder:trixie` for instant zero-rebuild local reuse).
* **Installed Toolchains & Libraries:**
  * **GTK4 / Libadwaita / PyGObject:** `libgtk-4-dev` (`4.18.x`), `libadwaita-1-dev` (`1.7.x`), `libgtksourceview-5-dev`, `gir1.2-gtk-4.0`, `gir1.2-adw-1`, `gir1.2-gtksource-5`, `python3-gi`, `python3-gi-cairo`.
  * **EGL / GBM / OpenGL Bridge:** `libepoxy-dev`, `libegl-dev`, `libgbm-dev`, `libgl-dev`, `libglew-dev`, `libglm-dev`, `libgl1-mesa-dri`, `mesa-utils`, `xvfb`.
  * **PyMOL C++ Core:** `g++`, `cmake`, `ninja-build`, `pkg-config`, `libfreetype-dev`, `libpng-dev`, `libxml2-dev`, `libmsgpack-cxx-dev`, `nlohmann-json3-dev`, `python3-dev`, `python3-pip`, `python3-setuptools`, `python3-wheel`, `python3-numpy`, `python3-pytest`.
  * **Flatpak Packaging:** `flatpak`, `flatpak-builder`, `elfutils`, `appstream`, `desktop-file-utils`.

### Quick Usage
```bash
# 1. Build the dedicated Debian Trixie PyMOL-GTK builder image
./scripts/podman-build.sh build-image

# 2. Compile PyMOL C++ core (_cmd) inside the Debian Podman container
./scripts/podman-build.sh compile

# 3. Run PyMOL headless & GTK4 verification tests inside Xvfb
./scripts/podman-build.sh test

# 4. Open an interactive Debian Trixie development shell
./scripts/podman-build.sh shell
```

---

## 6. GNU/Linux-First Scope & Multi-Distro Distribution Targets

PyMOL-GTK is engineered **exclusively as a GNU/Linux-first application**:
* **No Windows or macOS Overhead:** All `pmg_gtk` and `pymol._gtk_gl` modules target GNU/Linux (`EGL`, `GBM`, `DMA-BUF`, `Wayland`, `X11/XWayland`, `XDG Portals`) exclusively. Windows (`WIN`, Win32, WGL) and macOS (`MAC`, Cocoa, CGL) workarounds, Retina/AppKit event shims, and cross-platform packaging hacks are explicitly excluded to keep the codebase lean and predictable.
* **Supported GNU/Linux Distribution Formats:**
  1. **Flatpak (Primary / Flathub-ready):** `io.github.antux912012.PyMOLGTK` targeting `org.gnome.Platform//50` (or `51`) with zero Qt/KDE dependencies.
  2. **Debian / Ubuntu (`.deb`):** Built via `dpkg-deb` inside the Debian 13 (`trixie`) Podman container (`python3-gi`, `libgtk-4-1`, `libadwaita-1-0`, `libepoxy0`, `libglew2.2`, `libfreetype6`, `libpng16-16t64`, `libxml2`).
  3. **Fedora / RHEL / openSUSE (`.rpm`):** `pymol-gtk.spec` built in `registry.fedoraproject.org/fedora:41` (`gtk4`, `libadwaita`, `python3-gobject`, `libepoxy`, `glew`, `glm-devel`).
  4. **Arch Linux AUR (`PKGBUILD` + `.SRCINFO`):** Native build against `gtk4`, `libadwaita`, `python-gobject`, `libepoxy`, `glew`, `glm`, `nlohmann-json`, `msgpack-cxx`.
  5. **NixOS (`flake.nix`):** Reproducible Nix Flake wrapping `pymol-gtk` with `wrapGAppsHook4`, `gobject-introspection`, `gtk4`, `libadwaita`, and `python3Packages.pygobject3`.

---

## 7. Best Coding Practices & Flathub Policies / Guidelines

### 7.1 Flathub Submission & Quality Guidelines
1. **Strict Sandbox & Portal Compliance:**
   * Prefer `xdg-desktop-portal` via **`Gtk.FileDialog`** for all GUI file pickers.
   * Minimal `finish-args`: `--device=dri`, `--share=ipc`, `--socket=fallback-x11`, `--socket=wayland`, `--share=network` (for PDB/EMDB/AlphaFold `fetch`). Use `--filesystem=xdg-documents` + `--filesystem=xdg-download` by default (or document `--filesystem=home` explicitly for Flathub review if PyMOL CLI `load ~/...` scripts require unrestricted home paths).
   * **Never** request `--socket=x11` alone (always `--socket=fallback-x11` + `--socket=wayland`), `--filesystem=host`, or `--talk-name=org.freedesktop.Flatpak`.
2. **Offline-Safe Reproducible Builds:**
   * Zero network access during `flatpak-builder` `build-commands`. Every source (upstream git commit SHA, C++ dependency tarballs, Python wheels if any) must declare an explicit `sha256` or pinned `commit`.
   * Install license texts (`LICENSE`, `LICENSE.packaging`, `NOTICE`) into `/app/share/licenses/io.github.antux912012.PyMOLGTK/`.
3. **AppStream & Linter CI Gates:**
   * Enforce `flatpak-builder-lint manifest`, `flatpak-builder-lint appstream`, and `flatpak-builder-lint repo` in GitHub Actions.
   * Include `<content_rating type="oars-1.1"/>`, `<developer id="io.github.antux912012">`, high-res screenshots, `<releases>` changelog entries, and the mandatory Schrödinger trademark/non-affiliation notice in `metainfo.xml`.

### 7.2 Engineering & Coding Best Practices
* **Language Split:** Performance-critical OpenGL/EGL/GBM/DMA-BUF bridge in **C/C++** (`pymol._gtk_gl`), outer UI in **Python + PyGObject** (`modules/pmg_gtk/`).
* **Zero Deprecated GTK4 APIs:** Use `Adw.Dialog` / `Adw.AlertDialog` / `Adw.PreferencesDialog` (GTK 4.14+ / Libadwaita 1.5+), `Gtk.FileDialog`, `Gtk.ColumnView`, and `Adw.ToastOverlay`—never `Gtk.Dialog`, `Gtk.FileChooserDialog`, or `Gtk.MessageDialog`.
* **Thread & Main-Loop Safety:** Bind `SingletonPyMOL().start()` strictly to the GTK main thread (`PIsGlutThread()`). Worker threads (PDB fetch, raytracing, async plugins) must **never** touch GTK widgets directly—marshal all UI updates through `GLib.idle_add`.
* **Memory & C++ Safety:** Zero hardcoded `FBO = 0` bindings; use RAII wrappers for `EGLImage`/GBM buffers and `GLVertexBuffer`; check `GLib.Mutex` / GIL discipline across `_call_with_opengl_context`.

---

## 8. UI/UX Redesign (Apple + GNOME/Libadwaita + Pantheon HIG)

> **Design North Star:** Combine **Apple macOS** spatial clarity, typography, and tactile inspectors with **GNOME/Libadwaita** & **elementary OS Pantheon** HIG discipline—eliminating 1990s multi-row toolbar clutter and detached utility windows while preserving **100% of PyMOL's OpenGL Internal GUI** (3D canvas, right-hand object/selection panel, sequence bar, and mouse matrix).

### 8.1 Unified Window Chrome & Spatial Hierarchy
```text
Adw.ApplicationWindow
└── Adw.ToastOverlay (non-blocking feedback layer)
    └── Adw.ToolbarView (top_bar_style = FLAT)
        ├── [top] Adw.HeaderBar
        └── [content] Adw.OverlaySplitView (left utility drawer, collapsed by default)
            ├── [sidebar] Utility Inspector Stack (Adw.ViewStack + Adw.ViewSwitcher)
            │   ├── Builder (Atoms, Fragments, Residues, Mutagenesis)
            │   ├── Scenes (Live thumbnail grid + transition timing)
            │   ├── Volume (Isosurface/Mesh contour slider, color ramp)
            │   └── Properties (Searchable PyMOL settings / Inspector)
            └── [content] Gtk.Paned (vertical, bottom Command Drawer collapsible)
                ├── [start] Gtk.Overlay (Primary 3D Workspace)
                │   ├── PyMOLGLViewport (100% PyMOL OpenGL Internal GUI)
                │   └── Adw.StatusPage (empty-state overlay when 0 objects loaded)
                └── [end] Command & Output Drawer (collapsible via F9 / Ctrl+`)
                    ├── Scrolled monospace output log
                    ├── Gtk.ProgressBar + "Abort" pill (visible during ray/fetch)
                    └── PyMOL> Gtk.Entry (history ↑/↓, Tab/popover autocomplete)
```

### 8.2 Single-Row `Adw.HeaderBar`
* **Start (Left):** **Open** (`Ctrl+O`), **Fetch PDB** (`Ctrl+Shift+F`), **Save** (`Ctrl+S`), **Undo / Redo** (`Ctrl+Z` / `Ctrl+Shift+Z` in `.linked` box).
* **Center:** `Adw.WindowTitle` — Title: loaded file/session (`1UBQ.cif`); Subtitle: live telemetry (`2,148 atoms · 3 objects` in `.dim-label` with `tabular-nums`).
* **End (Right):** **Toggle Utility Drawer** (`F8` / `Ctrl+B`), **Toggle Command Drawer** (`F9` / `Ctrl+\``), **Render & Ray Studio** (`Gtk.MenuButton` → `Gtk.Popover` with resolution/DPI/transparent BG + Ray/Copy), and **Primary Menu** (`Gio.Menu` → New Session, Plugin Manager, Keyboard Shortcuts `Ctrl+?`, Preferences `Ctrl+,`, About PyMOL-GTK).

### 8.3 Progressive Disclosure, Materiality & Ergonomics
* **Collapsed-by-Default Drawers:** `Adw.OverlaySplitView` starts collapsed so the 3D molecular canvas commands >85% of the window.
* **Adaptive Materiality & Typography:** Follow system light/dark (`Adw.StyleManager.COLOR_SCHEME_DEFAULT`), subtle `1px` `@borders` dividers, and `font-variant-numeric: tabular-nums` on all resolution/DPI/contour/atom-count widgets.
* **Libadwaita Dialogs:** Replace dense `.ui` grids (`fetch.ui`, `save_molecule.ui`, `render.ui`, `movieexport.ui`, `pluginmanager.ui`) with `Adw.PreferencesPage` + `Adw.PreferencesGroup` + `Adw.ActionRow` / `Adw.SwitchRow` / `Adw.SpinRow` / `Adw.ComboRow`.
* **Empty-State Onboarding (`Adw.StatusPage`):** Clean centered overlay when 0 objects are loaded (*Fetch PDB ID…*, *Open Local File…*, *Run Demo*), auto-dismissing on load or when `/` / `Ctrl+L` focuses the `PyMOL>` CLI.
* **Non-Blocking Feedback (`Adw.ToastOverlay`):** Routine actions (*Fetched 1UBQ*, *Saved render_4k.png*, *Copied to clipboard*) emit toasts instead of modal popups; `Adw.AlertDialog` is reserved for destructive/unsaved-changes prompts.
* **Discoverable Shortcuts (`Gtk.ShortcutsWindow`, `Ctrl+?`):** Documents 3-button mouse matrix, trackpad gestures, `PyMOL>` CLI keys, and drawer toggles.
