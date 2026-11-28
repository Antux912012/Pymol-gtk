# SPDX-License-Identifier: BSD-3-Clause
"""PyMOL-GTK Main Application & Libadwaita HIG Workbench Shell."""

import sys
import threading

import gi

gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

import pymol
from pymol._gui import PyMOLDesktopGUI

from .pymol_gl_viewport import PyMOLGLViewport

APP_ID = "io.github.antux912012.PyMOLGTK"
window = None


APP_CSS = b"""
.numeric {
  font-variant-numeric: tabular-nums;
}
.pymol-log {
  font-family: monospace;
  font-size: 0.92em;
}
.pymol-cli {
  font-family: monospace;
  font-size: 0.95em;
}
.empty-overlay-card {
  background: alpha(@window_bg_color, 0.84);
  border-radius: 16px;
  border: 1px solid @borders;
  padding: 24px 32px;
}
"""


class PyMOLGtkGUI(Adw.ApplicationWindow, PyMOLDesktopGUI):
    """Unified Libadwaita workbench window preserving PyMOL's OpenGL Internal GUI."""

    def __init__(self, app):
        Adw.ApplicationWindow.__init__(self, application=app, title="PyMOL-GTK")
        self.set_default_size(1280, 800)

        self._history_idx = -1
        self._main_thread = threading.current_thread()
        self._feedback_timer = 0

        self._load_css()
        self._build_ui()
        self._setup_actions()
        self._wire_pymol_hooks()

        self.connect("close-request", self._on_close_request)
        self._feedback_timer = GLib.timeout_add(300, self._update_feedback)

    def _load_css(self):
        provider = Gtk.CssProvider()
        provider.load_from_data(APP_CSS)
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def _build_ui(self):
        self.toast_overlay = Adw.ToastOverlay()
        self.set_content(self.toast_overlay)

        toolbar_view = Adw.ToolbarView()
        toolbar_view.set_top_bar_style(Adw.ToolbarStyle.FLAT)
        self.toast_overlay.set_child(toolbar_view)

        # Single-row Adw.HeaderBar
        header = Adw.HeaderBar()
        toolbar_view.add_top_bar(header)

        btn_open = Gtk.Button(icon_name="document-open-symbolic", tooltip_text="Open File (Ctrl+O)")
        btn_open.connect("clicked", lambda _b: self.file_open())
        header.pack_start(btn_open)

        btn_fetch = Gtk.Button(label="Fetch PDB", tooltip_text="Fetch from PDB / EMDB / AlphaFold (Ctrl+Shift+F)")
        btn_fetch.connect("clicked", lambda _b: self.show_fetch_dialog())
        header.pack_start(btn_fetch)

        btn_save = Gtk.Button(icon_name="document-save-symbolic", tooltip_text="Save Session (Ctrl+S)")
        btn_save.connect("clicked", lambda _b: self.session_save_as())
        header.pack_start(btn_save)

        undo_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        undo_box.add_css_class("linked")
        btn_undo = Gtk.Button(icon_name="edit-undo-symbolic", tooltip_text="Undo (Ctrl+Z)")
        btn_undo.connect("clicked", lambda _b: self._run_cmd("undo"))
        btn_redo = Gtk.Button(icon_name="edit-redo-symbolic", tooltip_text="Redo (Ctrl+Shift+Z)")
        btn_redo.connect("clicked", lambda _b: self._run_cmd("redo"))
        undo_box.append(btn_undo)
        undo_box.append(btn_redo)
        header.pack_start(undo_box)

        self.window_title = Adw.WindowTitle(title="PyMOL-GTK", subtitle="0 atoms · 0 objects")
        header.set_title_widget(self.window_title)

        # End controls
        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic", tooltip_text="Primary Menu")
        menu_btn.set_menu_model(self._build_primary_menu())
        header.pack_end(menu_btn)

        render_btn = Gtk.MenuButton(icon_name="camera-photo-symbolic", tooltip_text="Render & Ray Studio")
        render_btn.set_popover(self._build_render_popover())
        header.pack_end(render_btn)

        self.btn_cmd_toggle = Gtk.ToggleButton(
            icon_name="utilities-terminal-symbolic",
            tooltip_text="Toggle Command & Output Drawer (F9)",
            active=True,
        )
        self.btn_cmd_toggle.connect("toggled", self._on_toggle_cmd_drawer)
        header.pack_end(self.btn_cmd_toggle)

        self.btn_drawer_toggle = Gtk.ToggleButton(
            icon_name="sidebar-show-symbolic",
            tooltip_text="Toggle Utility Inspector Drawer (F8)",
            active=False,
        )
        header.pack_end(self.btn_drawer_toggle)

        # Collapsible Left Utility Drawer (Adw.OverlaySplitView)
        self.split_view = Adw.OverlaySplitView()
        self.split_view.set_show_sidebar(False)
        self.split_view.set_min_sidebar_width(280)
        self.split_view.set_max_sidebar_width(360)
        self.btn_drawer_toggle.bind_property(
            "active", self.split_view, "show-sidebar", 0
        )
        toolbar_view.set_content(self.split_view)

        self.split_view.set_sidebar(self._build_utility_sidebar())

        # Main vertical paned: 3D Workspace + Command Drawer
        self.paned = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
        self.paned.set_shrink_start_child(False)
        self.paned.set_shrink_end_child(True)
        self.paned.set_resize_start_child(True)
        self.paned.set_resize_end_child(False)
        self.split_view.set_content(self.paned)

        # 3D Viewport + Empty-State Onboarding Overlay
        overlay = Gtk.Overlay()
        self.viewport = PyMOLGLViewport(gui=self)
        self.cmd = self.viewport.cmd
        PyMOLDesktopGUI.__init__(self)
        overlay.set_child(self.viewport)

        self.empty_status = self._build_empty_status()
        overlay.add_overlay(self.empty_status)
        self.paned.set_start_child(overlay)

        # Command & Output Drawer
        self.cmd_drawer = self._build_command_drawer()
        self.paned.set_end_child(self.cmd_drawer)
        self.paned.set_position(600)

    def _build_utility_sidebar(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        stack = Adw.ViewStack()
        switcher = Adw.ViewSwitcher(stack=stack, policy=Adw.ViewSwitcherPolicy.NARROW)
        box.append(switcher)

        for name, title, icon, desc in [
            ("builder", "Builder", "applications-science-symbolic", "Molecular builder wizards and fragments"),
            ("scenes", "Scenes", "view-grid-symbolic", "Saved camera scenes and thumbnails"),
            ("volume", "Volume", "view-paged-symbolic", "Electron density and volume color ramps"),
            ("props", "Settings", "emblem-system-symbolic", "Searchable PyMOL settings"),
        ]:
            page_status = Adw.StatusPage(title=title, description=desc, icon_name=icon)
            stack.add_titled_with_icon(page_status, name, title, icon)

        box.append(stack)
        return box

    def _build_empty_status(self) -> Gtk.Widget:
        status = Adw.StatusPage(
            icon_name="applications-science-symbolic",
            title="Ready to Visualize",
            description="Open a structure, fetch from the Protein Data Bank, or type a command below.",
        )
        status.add_css_class("empty-overlay-card")
        status.set_halign(Gtk.Align.CENTER)
        status.set_valign(Gtk.Align.CENTER)

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        btn_box.set_halign(Gtk.Align.CENTER)

        btn_fetch = Gtk.Button(label="Fetch PDB ID…")
        btn_fetch.add_css_class("suggested-action")
        btn_fetch.add_css_class("pill")
        btn_fetch.connect("clicked", lambda _b: self.show_fetch_dialog())

        btn_open = Gtk.Button(label="Open Local File…")
        btn_open.add_css_class("pill")
        btn_open.connect("clicked", lambda _b: self.file_open())

        btn_demo = Gtk.Button(label="Run Demo (1UBQ)")
        btn_demo.add_css_class("pill")
        btn_demo.connect("clicked", lambda _b: self._run_cmd("fetch 1ubq, async=0; as cartoon; util.cbc"))

        btn_box.append(btn_fetch)
        btn_box.append(btn_open)
        btn_box.append(btn_demo)
        status.set_child(btn_box)
        return status

    def _build_command_drawer(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_start(8)
        box.set_margin_end(8)
        box.set_margin_top(6)
        box.set_margin_bottom(8)
        box.set_size_request(-1, 130)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_min_content_height(70)
        self.log_view = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.log_view.add_css_class("pymol-log")
        self.log_buf = self.log_view.get_buffer()
        scrolled.set_child(self.log_view)
        box.append(scrolled)

        self.progress_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, visible=False)
        self.progress_bar = Gtk.ProgressBar(hexpand=True)
        btn_abort = Gtk.Button(label="Abort")
        btn_abort.add_css_class("destructive-action")
        btn_abort.add_css_class("pill")
        btn_abort.connect("clicked", lambda _b: self.cmd.interrupt())
        self.progress_box.append(self.progress_bar)
        self.progress_box.append(btn_abort)
        box.append(self.progress_box)

        cli_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        prompt_lbl = Gtk.Label(label="PyMOL>")
        prompt_lbl.add_css_class("pymol-cli")
        prompt_lbl.add_css_class("dim-label")
        self.cli_entry = Gtk.Entry(hexpand=True, placeholder_text="Enter PyMOL command (e.g. fetch 1ubq; as cartoon)…")
        self.cli_entry.add_css_class("pymol-cli")
        self.cli_entry.connect("activate", self._on_cli_activate)

        cli_key = Gtk.EventControllerKey()
        cli_key.connect("key-pressed", self._on_cli_key_pressed)
        self.cli_entry.add_controller(cli_key)

        cli_row.append(prompt_lbl)
        cli_row.append(self.cli_entry)
        box.append(cli_row)
        return box

    def _build_render_popover(self) -> Gtk.Popover:
        pop = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_size_request(280, -1)

        title = Gtk.Label(label="Render & Ray Studio", xalign=0)
        title.add_css_class("heading")
        box.append(title)

        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        self.spin_w = Gtk.SpinButton.new_with_range(160, 8192, 10)
        self.spin_w.set_value(1920)
        self.spin_w.add_css_class("numeric")
        self.spin_h = Gtk.SpinButton.new_with_range(120, 8192, 10)
        self.spin_h.set_value(1080)
        self.spin_h.add_css_class("numeric")
        self.spin_dpi = Gtk.SpinButton.new_with_range(72, 1200, 10)
        self.spin_dpi.set_value(300)
        self.spin_dpi.add_css_class("numeric")
        self.sw_opaque = Gtk.Switch(active=False, halign=Gtk.Align.END)

        grid.attach(Gtk.Label(label="Width (px)", xalign=0), 0, 0, 1, 1)
        grid.attach(self.spin_w, 1, 0, 1, 1)
        grid.attach(Gtk.Label(label="Height (px)", xalign=0), 0, 1, 1, 1)
        grid.attach(self.spin_h, 1, 1, 1, 1)
        grid.attach(Gtk.Label(label="DPI", xalign=0), 0, 2, 1, 1)
        grid.attach(self.spin_dpi, 1, 2, 1, 1)
        grid.attach(Gtk.Label(label="Transparent BG", xalign=0), 0, 3, 1, 1)
        grid.attach(self.sw_opaque, 1, 3, 1, 1)
        box.append(grid)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_copy = Gtk.Button(label="Copy")
        btn_copy.connect("clicked", lambda _b: (pop.popdown(), self._copy_image()))
        btn_ray = Gtk.Button(label="Ray & Save…")
        btn_ray.add_css_class("suggested-action")
        btn_ray.set_hexpand(True)
        btn_ray.connect("clicked", lambda _b: (pop.popdown(), self.file_save_png()))
        actions.append(btn_copy)
        actions.append(btn_ray)
        box.append(actions)

        pop.set_child(box)
        return pop

    def _build_primary_menu(self) -> Gio.Menu:
        menu = Gio.Menu()
        sec1 = Gio.Menu()
        sec1.append("New Session", "win.new_session")
        sec1.append("Reinitialize", "win.reinitialize")
        menu.append_section(None, sec1)

        sec2 = Gio.Menu()
        sec2.append("Keyboard Shortcuts", "win.shortcuts")
        sec2.append("About PyMOL-GTK", "win.about")
        menu.append_section(None, sec2)
        return menu

    def _setup_actions(self):
        actions = {
            "open": lambda *_: self.file_open(),
            "fetch": lambda *_: self.show_fetch_dialog(),
            "save": lambda *_: self.session_save_as(),
            "new_session": lambda *_: self._run_cmd("reinitialize"),
            "reinitialize": lambda *_: self._run_cmd("reinitialize"),
            "toggle_drawer": lambda *_: self.btn_drawer_toggle.set_active(not self.btn_drawer_toggle.get_active()),
            "toggle_cmd": lambda *_: self.btn_cmd_toggle.set_active(not self.btn_cmd_toggle.get_active()),
            "focus_cli": lambda *_: self._focus_cli(),
            "shortcuts": lambda *_: self.show_shortcuts(),
            "about": lambda *_: self.show_about(),
        }
        for name, cb in actions.items():
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", cb)
            self.add_action(act)

        app = self.get_application()
        accels = {
            "win.open": ["<Control>o"],
            "win.fetch": ["<Control><Shift>f"],
            "win.save": ["<Control>s"],
            "win.toggle_drawer": ["F8", "<Control>b"],
            "win.toggle_cmd": ["F9", "<Control>grave"],
            "win.focus_cli": ["<Control>l", "slash"],
            "win.shortcuts": ["<Control>question"],
        }
        for act_name, keys in accels.items():
            app.set_accels_for_action(act_name, keys)

    def _wire_pymol_hooks(self):
        self.cmd._call_in_gui_thread = self._call_in_gui_thread
        self.cmd._call_with_opengl_context = self._call_with_opengl_context
        self.cmd._copy_image = self._copy_image
        self.cmd.viewport = self.pymolviewport
        self.cmd.full_screen = self.toggle_fullscreen
        pymol.gui.createlegacypmgapp = self.createlegacypmgapp

    def _call_in_gui_thread(self, func, *args, **kwargs):
        if threading.current_thread() is self._main_thread:
            return func(*args, **kwargs)
        done = threading.Event()
        result = {}

        def _wrapper():
            try:
                result["value"] = func(*args, **kwargs)
            except BaseException as exc:
                result["error"] = exc
            finally:
                done.set()
            return GLib.SOURCE_REMOVE

        GLib.idle_add(_wrapper)
        done.wait()
        if "error" in result:
            raise result["error"]
        return result.get("value")

    def _call_with_opengl_context(self, func, *args, **kwargs):
        def _invoke():
            with self.viewport:
                return func(*args, **kwargs)
        return self._call_in_gui_thread(_invoke)

    def createlegacypmgapp(self):
        return None

    def show_toast(self, message: str):
        self.toast_overlay.add_toast(Adw.Toast.new(message))

    def _focus_cli(self):
        if not self.btn_cmd_toggle.get_active():
            self.btn_cmd_toggle.set_active(True)
        self.cli_entry.grab_focus()

    def _on_toggle_cmd_drawer(self, btn):
        self.cmd_drawer.set_visible(btn.get_active())

    def _run_cmd(self, command: str):
        try:
            self.cmd.do(command)
        except Exception as exc:
            self.show_toast(f"Command error: {exc}")
        self._refresh_header_telemetry()
        self.viewport.queue_draw()

    def _on_cli_activate(self, entry):
        text = entry.get_text().strip()
        if not text:
            return
        self.history.insert(0, text)
        self._history_idx = -1
        entry.set_text("")
        self._append_log(f"PyMOL> {text}\n")
        self._run_cmd(text)

    def _on_cli_key_pressed(self, _ctrl, keyval, _keycode, _state):
        if keyval == Gdk.KEY_Up and self.history:
            self._history_idx = min(self._history_idx + 1, len(self.history) - 1)
            self.cli_entry.set_text(self.history[self._history_idx])
            self.cli_entry.set_position(-1)
            return True
        if keyval == Gdk.KEY_Down:
            if self._history_idx > 0:
                self._history_idx -= 1
                self.cli_entry.set_text(self.history[self._history_idx])
            else:
                self._history_idx = -1
                self.cli_entry.set_text("")
            self.cli_entry.set_position(-1)
            return True
        return False

    def _append_log(self, text: str):
        end_iter = self.log_buf.get_end_iter()
        self.log_buf.insert(end_iter, text)
        mark = self.log_buf.create_mark(None, self.log_buf.get_end_iter(), False)
        self.log_view.scroll_to_mark(mark, 0.0, False, 0.0, 0.0)

    def _update_feedback(self):
        try:
            feedback = self.cmd._get_feedback()
            if feedback:
                self._append_log("".join(feedback))
            prog = self.cmd.get_progress()
            if prog >= 0:
                self.progress_box.set_visible(True)
                self.progress_bar.set_fraction(max(0.0, min(1.0, prog)))
            else:
                self.progress_box.set_visible(False)
            self._refresh_header_telemetry()
        except Exception:
            pass
        return GLib.SOURCE_CONTINUE

    def _refresh_header_telemetry(self):
        try:
            objs = self.cmd.get_names("objects")
            n_atoms = self.cmd.count_atoms("all")
            self.empty_status.set_visible(len(objs) == 0)
            self.window_title.set_subtitle(f"{n_atoms:,} atoms · {len(objs)} object(s)")
        except Exception:
            pass

    def file_open(self):
        dialog = Gtk.FileDialog(title="Open Structure or Session")
        dialog.open(self, None, self._on_file_open_done)

    def _on_file_open_done(self, dialog, result):
        try:
            gfile = dialog.open_finish(result)
        except GLib.Error:
            return
        path = gfile.get_path()
        if path:
            self.cmd.load(path, async_=1)
            self.window_title.set_title(gfile.get_basename())
            self.show_toast(f"Loaded {gfile.get_basename()}")
            self._refresh_header_telemetry()
            self.viewport.queue_draw()

    def session_save_as(self):
        dialog = Gtk.FileDialog(title="Save PyMOL Session", initial_name="session.pse")
        dialog.save(self, None, self._on_session_save_done)

    def _on_session_save_done(self, dialog, result):
        try:
            gfile = dialog.save_finish(result)
        except GLib.Error:
            return
        path = gfile.get_path()
        if path:
            self.cmd.save(path)
            self.show_toast(f"Saved {gfile.get_basename()}")

    def file_save_png(self):
        dialog = Gtk.FileDialog(title="Export Rendered PNG", initial_name="render.png")
        dialog.save(self, None, self._on_png_save_done)

    def _on_png_save_done(self, dialog, result):
        try:
            gfile = dialog.save_finish(result)
        except GLib.Error:
            return
        path = gfile.get_path()
        if path:
            w = int(self.spin_w.get_value())
            h = int(self.spin_h.get_value())
            dpi = int(self.spin_dpi.get_value())
            if self.sw_opaque.get_active():
                self.cmd.set("ray_opaque_background", 0)
            self.cmd.png(path, width=w, height=h, dpi=dpi, ray=1)
            self.show_toast(f"Saved {gfile.get_basename()}")

    def _copy_image(self, _self=None):
        def _do_copy():
            raw = self.viewport._egl.read_rgba_bytes()
            w = self.viewport._last_px_w
            h = self.viewport._last_px_h
            if raw and w > 0 and h > 0:
                tex = Gdk.MemoryTexture.new(
                    w, h, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(raw), w * 4
                )
                Gdk.Display.get_default().get_clipboard().set_texture(tex)
                self.show_toast("Copied viewport image to clipboard")
        self._call_with_opengl_context(_do_copy)

    def show_fetch_dialog(self):
        dlg = Adw.Dialog(title="Fetch Structure", content_width=400)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_margin_start(18)
        box.set_margin_end(18)
        box.set_margin_top(18)
        box.set_margin_bottom(18)

        group = Adw.PreferencesGroup(title="Protein Data Bank / AlphaFold")
        entry_row = Adw.EntryRow(title="Structure ID (e.g. 1UBQ)")
        group.add(entry_row)
        box.append(group)

        btn_fetch = Gtk.Button(label="Fetch Structure")
        btn_fetch.add_css_class("suggested-action")
        btn_fetch.add_css_class("pill")

        def _submit(*_args):
            pdb_id = entry_row.get_text().strip()
            if pdb_id:
                dlg.close()
                self._run_cmd(f"fetch {pdb_id}, async=1")
                self.window_title.set_title(pdb_id.upper())
                self.show_toast(f"Fetching {pdb_id.upper()}…")

        entry_row.connect("entry-activated", _submit)
        btn_fetch.connect("clicked", _submit)
        box.append(btn_fetch)

        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        tv.set_content(box)
        dlg.set_child(tv)
        dlg.present(self)

    def pymolviewport(self, width=-1, height=-1, _self=None):
        if width > 0 and height > 0:
            self.set_default_size(int(width), int(height))

    def toggle_fullscreen(self, toggle=-1, _self=None):
        if toggle == 1 or (toggle == -1 and not self.is_fullscreen()):
            self.fullscreen()
        else:
            self.unfullscreen()

    def window_cmd(self, action, x=0, y=0, width=0, height=0):
        if action == "show":
            self.present()
        elif action == "hide":
            self.set_visible(False)
        elif action == "size" and width > 0 and height > 0:
            self.set_default_size(int(width), int(height))

    def show_shortcuts(self):
        win = Gtk.ShortcutsWindow(transient_for=self)
        sec = Gtk.ShortcutsSection(section_name="shortcuts", max_height=10)
        grp = Gtk.ShortcutsGroup(title="Workspace & CLI")
        for accel, title in [
            ("<Control>o", "Open Structure or Session"),
            ("<Control><Shift>f", "Fetch PDB Structure"),
            ("<Control>s", "Save Session"),
            ("<Control>l", "Focus PyMOL> Command Line"),
            ("F8", "Toggle Utility Inspector Drawer"),
            ("F9", "Toggle Command & Output Drawer"),
        ]:
            grp.append(Gtk.ShortcutsShortcut(accelerator=accel, title=title))
        sec.append(grp)
        win.append(sec)
        win.present()

    def show_about(self):
        about = Adw.AboutDialog(
            application_name="PyMOL-GTK",
            version="3.1.0-gtk4",
            developer_name="Antux912012 (Community Maintainer)",
            website="https://github.com/Antux912012/Pymol-gtk",
            issue_url="https://github.com/Antux912012/Pymol-gtk/issues",
            comments=(
                "Unofficial community GTK4/Libadwaita port of Open-Source PyMOL.\n"
                "Not affiliated with, endorsed by, or supported by Schrodinger, LLC.\n"
                "PyMOL is a trademark of Schrodinger, LLC."
            ),
            copyright="Open-Source PyMOL Copyright (C) Schrodinger, LLC; GTK4 Port (C) 2026 Antonio De Gaetano",
        )
        about.present(self)

    def _on_close_request(self, _win):
        if self._feedback_timer:
            GLib.source_remove(self._feedback_timer)
            self._feedback_timer = 0
        try:
            self.viewport.pymol.stop()
        except Exception:
            pass
        return False


class PyMOLGtkApplication(Adw.Application):
    """AdwApplication entrypoint for PyMOL-GTK."""

    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)

    def do_activate(self):
        global window
        if window is None:
            window = PyMOLGtkGUI(self)
        window.present()

    def do_open(self, files, _n_files, _hint):
        self.do_activate()
        for gfile in files:
            path = gfile.get_path()
            if path:
                window.cmd.load(path, async_=1)


def execapp():
    app = PyMOLGtkApplication()
    return app.run(sys.argv[:1])
