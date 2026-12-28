# SPDX-License-Identifier: BSD-3-Clause
"""PyMOL-GTK Main Application & Libadwaita HIG Workbench Shell."""

import os
import sys
import threading

import gi

gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

import pymol
import pymol.gui
from pymol._gui import PyMOLDesktopGUI

from . import file_dialogs
from . import __version__
from .advanced_settings_gui import PyMOLAdvancedSettingsWidget, show_advanced_settings_dialog
from .builder import BuilderPanel
from .command_palette import show_command_palette
from .inspector_panels import WizardPanel
from .island_bar import IslandCommandBar
from .layers_panel import LayersPanel
from .managergui_gtk import show_plugin_manager_dialog
from .measurements_dialog import show_measurements_dialog
from .mcp_server import PyMOLMCPServer
from .menubar import PyMOLMenuController
from .mimic_pmg_tk import PMGFakeApp
from .mimic_tk import install_tk_shims
from .movieexport import show_movie_export_dialog
from .export_r_dialog import show_export_r_dialog
from .pdb_python_editor import show_pdb_python_editor
from .preferences_dialog import PreferencesManager, show_preferences_dialog
from .properties_dialog import show_properties_dialog
from .pymolish_studio_features import (
    load_psex,
    save_psex,
    show_alphafold_dialog,
    show_ligand_2d_dialog,
    show_prepare_structure_dialog,
    show_property_table_dialog,
)
from .pymol_gl_viewport import PyMOLGLViewport
from .render_studio import build_render_popover
from .scene_bin_gui import SceneBinWidget, show_scene_panel_dialog
from .sequence_strip import SequenceStrip
from .session_safety import CrashRecoveryManager, SessionHistoryManager
from .shortcut_menu_gui import show_shortcut_menu_dialog
from .style_popovers import build_binding_site_popover, build_style_popover
from .TextEditor import open_text_editor
from .tour_and_docs import build_guided_tour_card, show_command_reference
from .volume import VolumePanel

APP_ID = "io.github.antux912012.PyMOLGTK"
_MAX_LOG_LINES = 4000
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
.empty-overlay-backdrop {
  background-color: var(--view-bg-color);
}
.empty-overlay-card {
  background-color: var(--card-bg-color);
  border-radius: 16px;
  border: 1px solid var(--border-color);
  box-shadow: 0 2px 12px var(--shade-color);
  padding: 16px 24px;
}
.island-command-bar {
  background-color: color-mix(in srgb, var(--popover-bg-color) 94%, transparent);
  color: var(--popover-fg-color);
  border-radius: 14px;
  border: 1px solid var(--border-color);
  box-shadow: 0 4px 16px var(--shade-color);
  padding: 3px 6px;
}
.viewport-frame {
  border-top: 1px solid var(--border-color);
}
.compact-ashlc button {
  padding: 2px 2px;
  min-height: 24px;
  min-width: 18px;
  font-size: 0.78em;
}
.compact-qa button {
  padding: 3px 8px;
  min-height: 26px;
  font-size: 0.9em;
}
"""


class PyMOLGtkGUI(Adw.ApplicationWindow, PyMOLDesktopGUI):
    """Unified Libadwaita workbench window preserving PyMOL's OpenGL Internal GUI."""

    def __init__(self, app):
        Adw.ApplicationWindow.__init__(self, application=app, title="PyMOL-GTK")
        self.set_default_size(1280, 800)

        self.history = [""]
        self.history_cur = 0
        self._history_idx = -1
        self._main_thread = threading.current_thread()
        self._closing = False
        self._feedback_timer = 0
        self._last_telemetry = None
        self._last_obj_names = None
        self._progress_visible = False
        self._telemetry_idle_ticks = 0
        self._current_session_path = None
        self.initialdir = os.getcwd()
        self.menu_controller = None
        self._pml_history = []
        self.history_mgr = SessionHistoryManager(self)
        self.recovery_mgr = CrashRecoveryManager(self)
        self.prefs_mgr = PreferencesManager(self)
        try:
            _mcp_port = int(self.prefs_mgr.data.get("mcp_port", 8765))
        except (ValueError, TypeError):
            _mcp_port = 8765
        if not (1024 <= _mcp_port <= 65535):
            _mcp_port = 8765
        self.mcp_server = PyMOLMCPServer(self, port=_mcp_port)

        self._load_css()
        self._build_ui()
        try:
            fetch_cache = os.path.join(GLib.get_user_cache_dir(), "pymol-gtk", "fetch")
            os.makedirs(fetch_cache, exist_ok=True)
            self.cmd.set("fetch_path", fetch_cache)
        except OSError:
            pass
        self._setup_actions()
        self._build_full_menubar()
        self._wire_pymol_hooks()
        self.prefs_mgr.apply_layout()
        self.prefs_mgr.apply_custom_shortcuts()
        if self.prefs_mgr.data.get("mcp_enabled", False):
            self.mcp_server.start()
        self.recovery_mgr.start()
        if not self.prefs_mgr.data.get("tour_completed", False):
            self._start_first_run_tour()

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
            icon_theme = Gtk.IconTheme.get_for_display(display)
            local_icons = os.path.abspath(
                os.path.join(os.path.dirname(__file__), "..", "..", "flatpak", "icons")
            )
            if os.path.isdir(local_icons):
                icon_theme.add_search_path(local_icons)
        Gtk.Window.set_default_icon_name(APP_ID)
        self.set_icon_name(APP_ID)

    def _build_ui(self):
        self.toast_overlay = Adw.ToastOverlay()
        self.set_content(self.toast_overlay)

        toolbar_view = Adw.ToolbarView()
        toolbar_view.set_top_bar_style(Adw.ToolbarStyle.FLAT)
        self.toast_overlay.set_child(toolbar_view)

        # Single-row Adw.HeaderBar + compact Gtk.PopoverMenuBar
        self.toolbar_view = toolbar_view
        header = Adw.HeaderBar()
        toolbar_view.add_top_bar(header)

        btn_open = Gtk.Button(icon_name="document-open-symbolic", tooltip_text="Open File (Ctrl+O)")
        btn_open.connect("clicked", lambda _b: self.file_open())
        header.pack_start(btn_open)

        btn_fetch = Gtk.Button(label="Fetch PDB", tooltip_text="Fetch from PDB / EMDB / AlphaFold (Ctrl+Shift+F)")
        btn_fetch.connect("clicked", lambda _b: self.show_fetch_dialog())
        header.pack_start(btn_fetch)

        btn_save = Gtk.Button(icon_name="document-save-symbolic", tooltip_text="Save Session (Ctrl+S)")
        btn_save.connect("clicked", lambda _b: self.session_save())
        header.pack_start(btn_save)

        undo_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        undo_box.add_css_class("linked")
        self.btn_undo = Gtk.Button(icon_name="edit-undo-symbolic", tooltip_text="Undo (Ctrl+Z)", sensitive=False)
        self.btn_undo.connect("clicked", lambda _b: self.history_mgr.undo())
        self.btn_redo = Gtk.Button(icon_name="edit-redo-symbolic", tooltip_text="Redo (Ctrl+Shift+Z)", sensitive=False)
        self.btn_redo.connect("clicked", lambda _b: self.history_mgr.redo())
        undo_box.append(self.btn_undo)
        undo_box.append(self.btn_redo)
        header.pack_start(undo_box)

        self.window_title = Adw.WindowTitle(title="PyMOL-GTK", subtitle="0 atoms · 0 objects")
        header.set_title_widget(self.window_title)

        # End controls
        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic", tooltip_text="Primary Menu")
        menu_btn.set_menu_model(self._build_primary_menu())
        header.pack_end(menu_btn)

        render_btn = Gtk.MenuButton(icon_name="camera-photo-symbolic", tooltip_text="Render & Ray Studio")
        render_btn.set_popover(build_render_popover(self))
        header.pack_end(render_btn)

        pocket_btn = Gtk.MenuButton(icon_name="find-location-symbolic", tooltip_text="Binding Site & Measure")
        pocket_btn.set_popover(build_binding_site_popover(self))
        header.pack_end(pocket_btn)

        style_btn = Gtk.MenuButton(icon_name="applications-graphics-symbolic", tooltip_text="Quick Style & Colorblind Palettes")
        style_btn.set_popover(build_style_popover(self))
        header.pack_end(style_btn)

        btn_palette = Gtk.Button(icon_name="system-search-symbolic", tooltip_text="Command Palette (Ctrl+K)")
        btn_palette.connect("clicked", lambda _b: self.show_command_palette())
        header.pack_end(btn_palette)

        self.btn_seq_toggle = Gtk.ToggleButton(
            icon_name="format-justify-left-symbolic",
            tooltip_text="Toggle Sequence Viewer Strip (F7)",
            active=False,
        )
        self.btn_seq_toggle.connect("toggled", self._on_toggle_seq_strip)
        header.pack_end(self.btn_seq_toggle)

        self.btn_cmd_toggle = Gtk.ToggleButton(
            icon_name="utilities-terminal-symbolic",
            tooltip_text="Toggle Command & Output Drawer (F9)",
            active=False,
        )
        self.btn_cmd_toggle.connect("toggled", self._on_toggle_cmd_drawer)
        header.pack_end(self.btn_cmd_toggle)

        self.btn_drawer_toggle = Gtk.ToggleButton(
            icon_name="sidebar-show-symbolic",
            tooltip_text="Toggle Utility Inspector Drawer (F8)",
            active=False,
        )
        header.pack_end(self.btn_drawer_toggle)

        self.btn_layers_toggle = Gtk.ToggleButton(
            icon_name="view-list-symbolic",
            tooltip_text="Toggle Objects & Layers Panel (F10)",
            active=True,
        )
        header.pack_end(self.btn_layers_toggle)

        # Outer Layers/Objects SplitView (Right or Left per user preference)
        self.layers_split = Adw.OverlaySplitView()
        self.layers_split.set_sidebar_position(Gtk.PackType.END)
        self.layers_split.set_show_sidebar(True)
        self.layers_split.set_min_sidebar_width(280)
        self.layers_split.set_max_sidebar_width(340)
        self.btn_layers_toggle.bind_property(
            "active", self.layers_split, "show-sidebar", 0
        )
        self.btn_layers_toggle.connect(
            "toggled",
            lambda b: self.cmd.set("internal_gui", 0 if b.get_active() else 1),
        )
        toolbar_view.set_content(self.layers_split)

        # Collapsible Left Utility Drawer (Adw.OverlaySplitView)
        self.split_view = Adw.OverlaySplitView()
        self.layers_split.set_content(self.split_view)
        self.split_view.set_show_sidebar(False)
        self.split_view.set_min_sidebar_width(240)
        self.split_view.set_max_sidebar_width(300)
        self.btn_drawer_toggle.bind_property(
            "active", self.split_view, "show-sidebar", 0
        )
        # Responsive breakpoint: collapse sidebars to overlays on narrow/small screens
        bp = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 980sp"))
        bp.add_setter(self.layers_split, "collapsed", True)
        bp.add_setter(self.split_view, "collapsed", True)
        self.add_breakpoint(bp)

        # Workspace container: Tab bar + Side-by-Side Comparison bar + Main vertical paned
        workspace_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.split_view.set_content(workspace_box)

        self._tab_counter = 0
        self._active_tab_page = None
        self._tab_states = {}
        self.tab_view = Adw.TabView()
        self.tab_view.set_visible(False)
        self.tab_view.connect("notify::selected-page", self._on_tab_selected)
        self.tab_view.connect("close-page", self._on_tab_close_requested)
        workspace_box.append(self.tab_view)

        self.tab_strip = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.tab_strip.add_css_class("toolbar")
        self.tab_strip.set_margin_start(6)
        self.tab_strip.set_margin_end(6)
        self.tab_strip.set_visible(False)

        self.tab_bar = Adw.TabBar(view=self.tab_view)
        self.tab_bar.set_autohide(True)
        self.tab_bar.set_expand_tabs(False)
        self.tab_bar.set_hexpand(True)
        self.tab_strip.append(self.tab_bar)

        btn_new_tab = Gtk.Button(
            icon_name="tab-new-symbolic",
            tooltip_text="New Workspace Tab (Ctrl+T)",
        )
        btn_new_tab.add_css_class("flat")
        btn_new_tab.connect("clicked", lambda _b: self.add_workspace_tab())
        self.tab_strip.append(btn_new_tab)

        self.btn_side_by_side = Gtk.ToggleButton(
            tooltip_text="Side-by-Side Comparison Mode (Synchronized 3D Grid)",
        )
        sbs_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        sbs_box.append(Gtk.Image.new_from_icon_name("view-dual-symbolic"))
        sbs_box.append(Gtk.Label(label="Side-by-Side"))
        self.btn_side_by_side.set_child(sbs_box)
        self.btn_side_by_side.connect("toggled", self._on_toggle_side_by_side)
        self.tab_strip.append(self.btn_side_by_side)
        workspace_box.append(self.tab_strip)

        self.comparison_revealer = Gtk.Revealer()
        self.comparison_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.comparison_revealer.set_child(self._build_comparison_bar())
        workspace_box.append(self.comparison_revealer)

        self.seq_revealer = Gtk.Revealer()
        self.seq_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.sequence_strip = SequenceStrip(self)
        self.seq_revealer.set_child(self.sequence_strip)
        workspace_box.append(self.seq_revealer)

        # Main vertical paned: 3D Workspace + Command Drawer
        self.paned = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
        self.paned.set_vexpand(True)
        self.paned.set_shrink_start_child(False)
        self.paned.set_shrink_end_child(True)
        self.paned.set_resize_start_child(True)
        self.paned.set_resize_end_child(False)
        workspace_box.append(self.paned)

        # 3D Viewport + Empty-State Onboarding Overlay
        overlay = Gtk.Overlay()
        overlay.add_css_class("viewport-frame")
        self.viewport = PyMOLGLViewport(gui=self)
        self.cmd = self.viewport.cmd
        PyMOLDesktopGUI.__init__(self)
        try:
            self.cmd.set("text", 0)
        except Exception:
            pass
        overlay.set_child(self.viewport)

        self.island_bar = IslandCommandBar(self)
        self.island_bar.set_visible(False)
        overlay.add_overlay(self.island_bar)
        self.empty_status = self._build_empty_status()
        overlay.add_overlay(self.empty_status)
        self.tour_card = build_guided_tour_card(self)
        overlay.add_overlay(self.tour_card)
        self.paned.set_start_child(overlay)

        self.add_workspace_tab("Workspace 1")

        # Now that self.cmd is initialized, populate utility sidebar and layers panel
        self.split_view.set_sidebar(self._build_utility_sidebar())
        self.layers_panel = LayersPanel(self)
        self.layers_split.set_sidebar(self.layers_panel)
        self.layers_panel.refresh(force=True)
        self.cmd.set("internal_gui", 0 if self.btn_layers_toggle.get_active() else 1)

        # Command & Output Drawer (collapsed by default for maximum 3D canvas)
        self.cmd_drawer = self._build_command_drawer()
        self.cmd_drawer.set_visible(False)
        self.paned.set_end_child(self.cmd_drawer)
        self.paned.set_position(480)

    def _build_utility_sidebar(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        stack = Adw.ViewStack()
        switcher = Adw.ViewSwitcher(stack=stack, policy=Adw.ViewSwitcherPolicy.NARROW)
        box.append(switcher)

        self.builder_panel = BuilderPanel(self.cmd, on_refresh_viewport=self.viewport.queue_draw)
        self.scene_panel = SceneBinWidget(self.cmd, on_refresh_viewport=self.viewport.queue_draw)
        self.volume_panel = VolumePanel(self.cmd, on_refresh_viewport=self.viewport.queue_draw)
        self.wizard_panel = WizardPanel(self)
        self.settings_panel = PyMOLAdvancedSettingsWidget(self.cmd)

        stack.add_titled_with_icon(self.builder_panel, "builder", "Builder", "applications-science-symbolic")
        stack.add_titled_with_icon(self.scene_panel, "scenes", "Scenes", "view-grid-symbolic")
        stack.add_titled_with_icon(self.volume_panel, "volume", "Volume", "view-paged-symbolic")
        stack.add_titled_with_icon(self.wizard_panel, "wizard", "Wizard", "tools-check-spelling-symbolic")
        stack.add_titled_with_icon(self.settings_panel, "props", "Settings", "preferences-system-symbolic")

        box.append(stack)
        return box

    def _build_empty_status(self) -> Gtk.Widget:
        """Opaque GNOME HIG welcome card overlaid on the empty viewport."""
        backdrop = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        backdrop.add_css_class("empty-overlay-backdrop")
        backdrop.set_hexpand(True)
        backdrop.set_vexpand(True)

        clamp = Adw.Clamp(maximum_size=520)
        clamp.set_halign(Gtk.Align.CENTER)
        clamp.set_valign(Gtk.Align.CENTER)
        clamp.set_vexpand(True)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        card.add_css_class("empty-overlay-card")
        card.set_margin_start(16)
        card.set_margin_end(16)
        card.set_margin_top(16)
        card.set_margin_bottom(16)

        hero_icon = Gtk.Image.new_from_icon_name("applications-science-symbolic")
        hero_icon.set_pixel_size(56)
        hero_icon.add_css_class("dim-label")
        card.append(hero_icon)

        hero_title = Gtk.Label(label="PyMOL-GTK Studio")
        hero_title.add_css_class("title-1")
        card.append(hero_title)

        hero_desc = Gtk.Label(
            label="Native GTK4 / Libadwaita molecular workbench.\nOpen a local structure or fetch directly from RCSB PDB or AlphaFold.",
            justify=Gtk.Justification.CENTER,
            wrap=True,
        )
        hero_desc.add_css_class("dim-label")
        card.append(hero_desc)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        btn_row.set_halign(Gtk.Align.CENTER)
        btn_row.set_margin_top(4)

        btn_fetch = Gtk.Button(label="Fetch PDB…")
        btn_fetch.add_css_class("suggested-action")
        btn_fetch.add_css_class("pill")
        btn_fetch.connect("clicked", lambda _b: self.show_fetch_dialog())

        btn_open = Gtk.Button(label="Open File…")
        btn_open.add_css_class("pill")
        btn_open.connect("clicked", lambda _b: self.file_open())

        btn_row.append(btn_fetch)
        btn_row.append(btn_open)
        card.append(btn_row)

        quick_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        quick_list.add_css_class("boxed-list")

        def _add_row(title: str, subtitle: str, icon: str, cb):
            row = Adw.ActionRow(title=title, subtitle=subtitle, activatable=True)
            row.add_prefix(Gtk.Image.new_from_icon_name(icon))
            row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
            row.connect("activated", lambda _r: cb())
            quick_list.append(row)

        _add_row("Fetch AlphaFold…", "Download predicted models by UniProt accession", "network-server-symbolic", lambda: show_alphafold_dialog(self))
        _add_row("Load Demo (1UBQ)", "Fetch Ubiquitin over HTTPS and render cartoon", "media-playback-start-symbolic", lambda: self._run_cmd("fetch 1ubq, async=0; as cartoon; util.cbc"))
        _add_row("PDB &amp; Python Studio", "Live .pdb editor &amp; Python script editor with autocompletion", "text-x-generic-symbolic", lambda: show_pdb_python_editor(self))
        _add_row("Guided Tour &amp; Reference (F1)", "Interactive walkthrough and command signatures", "help-browser-symbolic", self.show_command_reference)
        card.append(quick_list)

        clamp.set_child(card)
        backdrop.append(clamp)
        return backdrop

    def _build_command_drawer(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_start(8)
        box.set_margin_end(8)
        box.set_margin_top(6)
        box.set_margin_bottom(8)
        box.set_size_request(-1, 130)

        # Quick Action Toolbar (wrapping cleanly on small screens; 1-to-1 External GUI parity)
        qa_bar = Adw.WrapBox(child_spacing=6, line_spacing=4)
        qa_bar.add_css_class("compact-qa")

        cam_grp = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        cam_grp.add_css_class("linked")
        for lbl, tip, cb in [
            ("Reset", "Reset camera", lambda: self._run_cmd("reset")),
            ("Zoom", "Zoom all (animated)", lambda: self._run_cmd("zoom animate=1.0")),
            ("Unpick", "Clear picked atoms", lambda: self._run_cmd("unpick")),
            ("Deselect", "Clear active selection", lambda: self._run_cmd("deselect")),
            ("Rebuild", "Rebuild geometry", lambda: self._run_cmd("rebuild")),
        ]:
            b = Gtk.Button(label=lbl, tooltip_text=tip)
            b.connect("clicked", lambda _b, fn=cb: fn())
            cam_grp.append(b)
        qa_bar.append(cam_grp)

        mov_grp = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        mov_grp.add_css_class("linked")
        for icon, tip, cmd_s in [
            ("media-skip-backward-symbolic", "Rewind movie", "rewind"),
            ("media-seek-backward-symbolic", "Previous frame", "backward"),
            ("media-playback-stop-symbolic", "Stop movie", "mstop"),
            ("media-playback-start-symbolic", "Play movie", "mplay"),
            ("media-seek-forward-symbolic", "Next frame", "forward"),
            ("media-skip-forward-symbolic", "Last frame", "ending"),
        ]:
            b = Gtk.Button(icon_name=icon, tooltip_text=tip)
            b.connect("clicked", lambda _b, s=cmd_s: self._run_cmd(s))
            mov_grp.append(b)
        b_mclear = Gtk.Button(label="MClear", tooltip_text="Clear movie cache")
        b_mclear.connect("clicked", lambda _b: self._run_cmd("mclear"))
        mov_grp.append(b_mclear)
        qa_bar.append(mov_grp)

        # PyMOL-familiar Mouse Mode quick selector
        mouse_menu = Gio.Menu()
        for mode_label, mode_cmd in (
            ("3-Button Viewing", "mouse three_button_viewing"),
            ("3-Button Editing", "mouse three_button_editing"),
            ("2-Button Viewing", "mouse two_button_viewing"),
            ("3-Button All-Modes", "config_mouse three_button_all_modes"),
        ):
            act_name = mode_cmd.replace(" ", "_")
            if self.lookup_action(act_name) is None:
                act = Gio.SimpleAction.new(act_name, None)
                act.connect("activate", lambda _a, _p, c=mode_cmd: self._run_cmd(c))
                self.add_action(act)
            mouse_menu.append(mode_label, f"win.{act_name}")
        btn_mouse = Gtk.MenuButton(label="Mouse", tooltip_text="Switch PyMOL Mouse Mode")
        btn_mouse.set_menu_model(mouse_menu)
        qa_bar.append(btn_mouse)

        # Compact Script / View menu (avoids right-edge clipping on small screens)
        script_menu = Gio.Menu()
        for s_label, s_act, s_cb in (
            ("Get View (Copy get_view())", "script_get_view", self._get_view_cmd),
            ("Copy .pml Script", "script_copy_pml", self._copy_pml_script),
            ("Export .pml Script…", "script_export_pml", self._export_pml_script),
        ):
            if self.lookup_action(s_act) is None:
                act = Gio.SimpleAction.new(s_act, None)
                act.connect("activate", lambda _a, _p, fn=s_cb: fn())
                self.add_action(act)
            script_menu.append(s_label, f"win.{s_act}")
        btn_script = Gtk.MenuButton(label="Script", tooltip_text="Camera view & reproducible .pml script")
        btn_script.set_menu_model(script_menu)
        qa_bar.append(btn_script)

        box.append(qa_bar)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_min_content_height(70)
        self.log_view = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.log_view.add_css_class("pymol-log")
        self.log_buf = self.log_view.get_buffer()
        self._log_end_mark = self.log_buf.create_mark("log_end", self.log_buf.get_end_iter(), False)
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
        self.cli_entry = Gtk.Entry(hexpand=True, placeholder_text="Enter PyMOL command (Ctrl+K for Command Palette, Tab to complete)…")
        self.cli_entry.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY, "system-search-symbolic")
        self.cli_entry.set_icon_tooltip_text(Gtk.EntryIconPosition.SECONDARY, "Open Command Palette (Ctrl+K)")
        self.cli_entry.connect("icon-press", lambda *_a: self.show_command_palette())
        self.cli_entry.add_css_class("pymol-cli")
        self.cli_entry.connect("activate", self._on_cli_activate)

        cli_key = Gtk.EventControllerKey()
        cli_key.connect("key-pressed", self._on_cli_key_pressed)
        self.cli_entry.add_controller(cli_key)

        cli_row.append(prompt_lbl)
        cli_row.append(self.cli_entry)
        box.append(cli_row)
        return box

    def push_undo_checkpoint(self, label: str = ""):
        self.history_mgr.push_checkpoint(label)

    def record_pml(self, line: str):
        line = (line or "").strip()
        if line:
            self._pml_history.append(line)
            if len(self._pml_history) > 1000:
                del self._pml_history[:-1000]

    def _apply_style_rep(self, rep: str):
        target = "sele" if "sele" in (self.cmd.get_names("selections") or []) and self.cmd.count_atoms("sele") > 0 else "all"
        self.push_undo_checkpoint(f"as {rep}")
        self.cmd.show_as(rep, target)
        self.record_pml(f"as {rep}, {target}")
        self.viewport.queue_draw()

    def _apply_style_color(self, fn, label_hint: str = "color"):
        target = "sele" if "sele" in (self.cmd.get_names("selections") or []) and self.cmd.count_atoms("sele") > 0 else "all"
        self.push_undo_checkpoint(label_hint)
        fn(target)
        self.record_pml(f"# {label_hint} applied to {target}")
        self.viewport.queue_draw()

    def _build_pml_text(self) -> str:
        lines = ["# Reproducible PyMOL-GTK session script"]
        lines.extend(self._pml_history)
        try:
            view_cmd = self.cmd.get_view(3)
            if view_cmd:
                lines.append(view_cmd.strip())
        except Exception:
            pass
        return "\n".join(lines) + "\n"

    def _copy_pml_script(self):
        text = self._build_pml_text()
        display = Gdk.Display.get_default()
        if display is not None:
            display.get_clipboard().set(text)
            self.show_toast(f"Copied .pml script ({len(self._pml_history)} commands)")

    def _export_pml_script(self):
        dialog = Gtk.FileDialog(title="Export Reproducible .pml Script", initial_name="session.pml")
        dialog.save(self, None, self._on_pml_save_done)

    def _on_pml_save_done(self, dialog, result):
        try:
            gfile = dialog.save_finish(result)
        except GLib.Error:
            return
        path = gfile.get_path()
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(self._build_pml_text())
            self.show_toast(f"Exported {gfile.get_basename()}")

    def _get_view_cmd(self):
        try:
            self.cmd.get_view(2, quiet=0)
            v = self.cmd.get_view(3)
            Gdk.Display.get_default().get_clipboard().set(v)
            self.show_toast("View copied to clipboard")
        except Exception as exc:
            self.show_toast(f"Get View error: {exc}")

    def _build_render_popover(self) -> Gtk.Popover:
        pop = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_size_request(300, -1)

        title = Gtk.Label(label="Render & Ray Studio", xalign=0)
        title.add_css_class("heading")
        box.append(title)

        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        self.spin_w = Gtk.SpinButton.new_with_range(160, 8192, 10)
        self.spin_w.set_value(1280)
        self.spin_w.add_css_class("numeric")
        self.spin_h = Gtk.SpinButton.new_with_range(120, 8192, 10)
        self.spin_h.set_value(800)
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

        def _sync_viewport(_btn=None):
            try:
                vw, vh = self.cmd.get_viewport()
                self.spin_w.set_value(vw)
                self.spin_h.set_value(vh)
                self.spin_dpi.set_value(float(self.cmd.get("image_dots_per_inch") or 300))
            except Exception:
                pass

        btn_row1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        btn_vp = Gtk.Button(label="Current Size")
        btn_vp.connect("clicked", _sync_viewport)
        btn_draw = Gtk.Button(label="Draw (fast)")
        btn_draw.connect(
            "clicked",
            lambda _b: (
                self.cmd.set("opaque_background", 0 if self.sw_opaque.get_active() else 1),
                self._run_cmd(f"draw {int(self.spin_w.get_value())}, {int(self.spin_h.get_value())}"),
            ),
        )
        btn_ray_only = Gtk.Button(label="Ray")
        btn_ray_only.connect(
            "clicked",
            lambda _b: (
                self.cmd.set("opaque_background", 0 if self.sw_opaque.get_active() else 1),
                self._run_cmd(f"ray {int(self.spin_w.get_value())}, {int(self.spin_h.get_value())}, async=1"),
            ),
        )
        for b in (btn_vp, btn_draw, btn_ray_only):
            btn_row1.append(b)
        box.append(btn_row1)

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

        pop.connect("show", lambda _p: _sync_viewport())
        pop.set_child(box)
        return pop

    def _build_primary_menu(self) -> Gio.Menu:
        menu = Gio.Menu()
        sec1 = Gio.Menu()
        sec1.append("New Session", "win.new_session")
        sec1.append("Reinitialize", "win.reinitialize")
        menu.append_section(None, sec1)

        sec_studio = Gio.Menu()
        sec_studio.append("Fetch AlphaFold Model…", "win.fetch_alphafold")
        sec_studio.append("Ligand 2D Interaction Map…", "win.ligand_2d")
        sec_studio.append("Object Property Table…", "win.property_table")
        sec_studio.append("Prepare Structure…", "win.prepare_structure")
        sec_studio.append("PDB & Python Studio…", "win.pdb_python_studio")
        sec_studio.append("Export to R (rgl / r3dmol)…", "win.export_r")
        sec_studio.append("Measurements & Contacts…", "win.measurements")
        sec_studio.append("Save Packed Session (.psex)…", "win.save_psex")
        menu.append_section("Studio", sec_studio)

        sec2 = Gio.Menu()
        sec2.append("Preferences…", "win.preferences")
        sec2.append("Guided Tour…", "win.guided_tour")
        sec2.append("Command Palette…", "win.command_palette")
        sec2.append("Commands Manual…", "win.command_reference")
        sec2.append("Keyboard Shortcuts", "win.shortcuts")
        sec2.append("About PyMOL-GTK", "win.about")
        menu.append_section(None, sec2)
        return menu

    def _build_full_menubar(self):
        self.menu_controller = PyMOLMenuController(self, self.cmd)
        model = self.menu_controller.build_menubar_model(self.get_menudata(self.cmd))
        self.menudict = self.menu_controller.menudict
        menubar = Gtk.PopoverMenuBar.new_from_model(model)
        self.toolbar_view.add_top_bar(menubar)

    def _setup_actions(self):
        actions = {
            "_noop": lambda *_: None,
            "open": lambda *_: self.file_open(),
            "fetch": lambda *_: self.file_fetch_pdb(),
            "fetch_alphafold": lambda *_: show_alphafold_dialog(self),
            "ligand_2d": lambda *_: show_ligand_2d_dialog(self),
            "property_table": lambda *_: show_property_table_dialog(self),
            "prepare_structure": lambda *_: show_prepare_structure_dialog(self),
            "pdb_python_studio": lambda *_: show_pdb_python_editor(self),
            "export_r": lambda *_: show_export_r_dialog(self),
            "measurements": lambda *_: show_measurements_dialog(self),
            "save_psex": lambda *_: self.session_save_psex(),
            "save": lambda *_: self.session_save(),
            "save_as": lambda *_: self.session_save_as(),
            "new_session": lambda *_: self._run_cmd("reinitialize"),
            "reinitialize": lambda *_: self._run_cmd("reinitialize"),
            "toggle_drawer": lambda *_: self.btn_drawer_toggle.set_active(not self.btn_drawer_toggle.get_active()),
            "toggle_layers": lambda *_: self.btn_layers_toggle.set_active(not self.btn_layers_toggle.get_active()),
            "toggle_cmd": lambda *_: self.btn_cmd_toggle.set_active(not self.btn_cmd_toggle.get_active()),
            "toggle_seq": lambda *_: self.btn_seq_toggle.set_active(not self.btn_seq_toggle.get_active()),
            "toggle_island": lambda *_: self.island_bar.set_visible(not self.island_bar.get_visible()),
            "preferences": lambda *_: show_preferences_dialog(self),
            "focus_cli": lambda *_: self._focus_cli(),
            "command_palette": lambda *_: self.show_command_palette(),
            "command_reference": lambda *_: self.show_command_reference(),
            "guided_tour": lambda *_: self.tour_card.start_tour(),
            "undo": lambda *_: self.history_mgr.undo(),
            "redo": lambda *_: self.history_mgr.redo(),
            "new_tab": lambda *_: self.add_workspace_tab(),
            "toggle_side_by_side": lambda *_: self.btn_side_by_side.set_active(
                not self.btn_side_by_side.get_active()
            ),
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
            "win.toggle_layers": ["F10"],
            "win.preferences": ["<Control>comma"],
            "win.toggle_cmd": ["F9", "<Control>grave"],
            "win.toggle_seq": ["F7"],
            "win.toggle_island": ["<Control>i"],
            "win.focus_cli": ["<Control>l", "slash"],
            "win.command_palette": ["<Control>k"],
            "win.command_reference": ["F1"],
            "win.new_tab": ["<Control>t"],
            "win.undo": ["<Control>z"],
            "win.redo": ["<Control><Shift>z", "<Control>y"],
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
        try:
            from pymol import plugins as pymol_plugins
            from pymol import save_shortcut
            pymol_plugins.HAVE_GTK = True
            install_tk_shims()
            self.saved_shortcuts = save_shortcut.load_and_set(self.cmd)
            if getattr(pymol.invocation.options, "plugins", True):
                pymol_plugins.initialize(self.createlegacypmgapp())
        except Exception as exc:
            print(f"Plugin initialization warning: {exc}")
        if "Plugin" in getattr(self, "menudict", {}):
            act = Gio.SimpleAction.new("plugin_manager", None)
            act.connect("activate", lambda *_: show_plugin_manager_dialog(self))
            self.add_action(act)
            self.menudict["Plugin"].append("Plugin Manager…", "win.plugin_manager")

    def _call_in_gui_thread(self, func, *args, **kwargs):
        if self._closing:
            return None
        if threading.current_thread() is self._main_thread:
            return func(*args, **kwargs)
        done = threading.Event()
        result = {}

        def _wrapper():
            try:
                if not self._closing:
                    result["value"] = func(*args, **kwargs)
            except BaseException as exc:
                result["error"] = exc
            finally:
                done.set()
            return GLib.SOURCE_REMOVE

        GLib.idle_add(_wrapper)
        if not done.wait(timeout=2.0):
            return None
        if "error" in result:
            raise result["error"]
        return result.get("value")

    def _call_with_opengl_context(self, func, *args, **kwargs):
        def _invoke():
            with self.viewport:
                return func(*args, **kwargs)
        return self._call_in_gui_thread(_invoke)

    def createlegacypmgapp(self):
        if getattr(self, "_fake_pmgapp", None) is None:
            self._fake_pmgapp = PMGFakeApp(self)
        return self._fake_pmgapp

    def show_toast(self, message: str):
        self.toast_overlay.add_toast(Adw.Toast.new(message))

    def _focus_cli(self):
        if not self.btn_cmd_toggle.get_active():
            self.btn_cmd_toggle.set_active(True)
        self.cli_entry.grab_focus()

    def _on_toggle_cmd_drawer(self, btn):
        self.cmd_drawer.set_visible(btn.get_active())

    def _on_toggle_seq_strip(self, btn):
        active = btn.get_active()
        if active:
            self.sequence_strip.refresh_chains(force=True)
        self.seq_revealer.set_reveal_child(active)

    _NON_MUTATING_CMDS = frozenset({
        "orient", "zoom", "center", "reset", "get_view", "set_view", "turn", "move",
        "rock", "mplay", "mstop", "mpng", "forward", "backward", "rewind", "ending",
        "unpick", "deselect", "enable", "disable", "help", "ls", "pwd", "cd", "print",
    })

    def _run_cmd(self, command: str):
        first_tok = command.strip().split()[0].lower().rstrip(",;") if command.strip() else ""
        if first_tok and first_tok not in self._NON_MUTATING_CMDS:
            self.push_undo_checkpoint(first_tok)
        self.record_pml(command)
        try:
            self.cmd.do(command)
        except Exception as exc:
            self.show_toast(f"Command error: {exc}")
        self._refresh_header_telemetry(force=True)
        self.viewport.queue_draw()

    def _on_cli_activate(self, entry):
        text = entry.get_text().strip()
        if not text:
            return
        self._history_idx = -1
        entry.set_text("")
        self._append_log(f"PyMOL> {text}\n")
        self.push_undo_checkpoint(text.split()[0])
        self.record_pml(text)
        self.doTypedCommand(text)
        self._refresh_header_telemetry(force=True)
        self.viewport.queue_draw()

    def _on_cli_key_pressed(self, _ctrl, keyval, _keycode, state):
        if keyval == Gdk.KEY_Tab:
            self.complete()
            return True
        if keyval == Gdk.KEY_Up:
            if state & Gdk.ModifierType.CONTROL_MASK:
                self.back_search()
            else:
                self.back()
            return True
        if keyval == Gdk.KEY_Down:
            self.forward()
            return True
        return False

    def _append_log(self, text: str):
        if not text:
            return
        end_iter = self.log_buf.get_end_iter()
        self.log_buf.insert(end_iter, text)
        line_count = self.log_buf.get_line_count()
        if line_count > _MAX_LOG_LINES:
            excess = line_count - _MAX_LOG_LINES
            ok, cut_iter = self.log_buf.get_iter_at_line(excess)
            if ok:
                self.log_buf.delete(self.log_buf.get_start_iter(), cut_iter)
        self.log_buf.move_mark(self._log_end_mark, self.log_buf.get_end_iter())
        self.log_view.scroll_to_mark(self._log_end_mark, 0.0, False, 0.0, 0.0)

    def _update_feedback(self):
        try:
            feedback = self.cmd._get_feedback()
            has_feedback = bool(feedback)
            if has_feedback:
                self._append_log("".join(feedback))

            prog = self.cmd.get_progress()
            in_progress = prog >= 0
            was_in_progress = self._progress_visible
            if in_progress != was_in_progress:
                self._progress_visible = in_progress
                self.progress_box.set_visible(in_progress)
            if in_progress:
                self.progress_bar.set_fraction(max(0.0, min(1.0, prog)))

            if self.menu_controller is not None:
                self.menu_controller.sync_setting_updates()
            if getattr(self, "wizard_panel", None) is not None:
                self.wizard_panel.refresh()

            if has_feedback or in_progress or was_in_progress:
                self._telemetry_idle_ticks = 0
                self._refresh_header_telemetry(force=True)
            else:
                self._telemetry_idle_ticks += 1
                if self._telemetry_idle_ticks >= 5:
                    self._telemetry_idle_ticks = 0
                    self._refresh_header_telemetry(force=False)
        except Exception as exc:
            print(f"Feedback update warning: {exc}")
        return GLib.SOURCE_CONTINUE

    def _refresh_header_telemetry(self, force: bool = False):
        try:
            objs = self.cmd.get_names("objects")
            if not force and objs == self._last_obj_names:
                return
            self._last_obj_names = list(objs)
            n_objs = len(objs)
            n_atoms = self.cmd.count_atoms("all") if n_objs > 0 else 0
            telemetry = (n_atoms, n_objs)
            if telemetry != self._last_telemetry:
                self._last_telemetry = telemetry
                has_objs = n_objs > 0
                self.empty_status.set_visible(not has_objs)
                if getattr(self, "island_bar", None) is not None:
                    self.island_bar.set_visible(has_objs)
                obj_word = "object" if n_objs == 1 else "objects"
                subtitle = f"{n_atoms:,} atoms · {n_objs} {obj_word}"
                if "sele" in self.cmd.get_names("selections"):
                    n_sel = self.cmd.count_atoms("sele")
                    if n_sel > 0:
                        subtitle += f" · {n_sel:,} selected"
                self.window_title.set_subtitle(subtitle)
                if getattr(self, "layers_panel", None) is not None:
                    self.layers_panel.refresh()
                if getattr(self, "seq_revealer", None) is not None and self.seq_revealer.get_reveal_child():
                    self.sequence_strip.refresh_chains()
                self.viewport.queue_draw()
        except Exception as exc:
            print(f"Telemetry refresh warning: {exc}")

    def load_dialog(self, fname, **kwargs):
        if isinstance(fname, str) and fname.lower().endswith(".psex"):
            load_psex(self, fname)
        else:
            file_dialogs.load_dialog(self, fname, **kwargs)
        self._refresh_header_telemetry(force=True)
        if self.menu_controller is not None:
            self.menu_controller.refresh_recent_menu()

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
            self.load_dialog(path)

    def file_fetch_pdb(self):
        file_dialogs.file_fetch_pdb(self)

    def show_fetch_dialog(self):
        self.file_fetch_pdb()

    def session_save(self):
        if self._current_session_path:
            if self._current_session_path.lower().endswith(".psex"):
                save_psex(self, self._current_session_path)
            else:
                self.cmd.save(self._current_session_path)
                self.show_toast(f"Saved {os.path.basename(self._current_session_path)}")
        else:
            self.session_save_as()

    def session_save_psex(self):
        dialog = Gtk.FileDialog(title="Save Packed Session (.psex)", initial_name="session.psex")
        dialog.save(self, None, self._on_session_save_done)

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
            self._current_session_path = path
            if path.lower().endswith(".psex"):
                save_psex(self, path)
            else:
                self.cmd.save(path)
                self.show_toast(f"Saved {os.path.basename(path)}")
            self.recent_filenames_add(path)
            if self.menu_controller is not None:
                self.menu_controller.refresh_recent_menu()

    def file_save(self):
        file_dialogs.file_save(self)

    def file_save_map(self):
        file_dialogs.file_save_map(self)

    def file_save_aln(self):
        file_dialogs.file_save_aln(self)

    def file_save_wrl(self):
        file_dialogs.file_save_format(self, "wrl", "Export VRML 2")

    def file_save_dae(self):
        file_dialogs.file_save_format(self, "dae", "Export COLLADA")

    def file_save_glb(self):
        file_dialogs.file_save_format(self, "glb", "Export GLB")

    def file_save_gltf(self):
        file_dialogs.file_save_format(self, "gltf", "Export GLTF")

    def file_save_pov(self):
        file_dialogs.file_save_format(self, "pov", "Export POV-Ray")

    def file_save_stl(self):
        file_dialogs.file_save_format(self, "stl", "Export STL")

    def file_save_usda(self):
        file_dialogs.file_save_format(self, "usda", "Export USDA")

    def file_save_usdz(self):
        file_dialogs.file_save_format(self, "usdz", "Export USDZ")

    def file_save_mpeg(self):
        show_movie_export_dialog(self, self.cmd, fmt="mp4")

    def file_save_mov(self):
        show_movie_export_dialog(self, self.cmd, fmt="mov")

    def edit_pymolrc(self):
        if os.environ.get("FLATPAK_ID") or os.environ.get("SNAP"):
            rc_dir = GLib.get_user_config_dir()
            os.makedirs(rc_dir, exist_ok=True)
            rc_path = os.path.join(rc_dir, "pymolrc")
        else:
            rc_path = os.path.expanduser("~/.pymolrc")
        open_text_editor(self, self.cmd, filepath=rc_path)

    def settings_edit_all_dialog(self):
        show_advanced_settings_dialog(self, self.cmd)

    def shortcut_menu_edit_dialog(self):
        show_shortcut_menu_dialog(self, self.cmd)

    def scene_panel_dialog(self):
        show_scene_panel_dialog(self, self.cmd, on_refresh_viewport=self.viewport.queue_draw)

    def scene_panel_menu_dialog(self):
        self.scene_panel_dialog()

    def edit_colors_dialog(self):
        dlg = Adw.Dialog(title="Edit Named Colors", content_width=440, content_height=460)
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_start(14)
        box.set_margin_end(14)
        box.set_margin_top(10)
        box.set_margin_bottom(14)
        search = Gtk.SearchEntry(placeholder_text="Filter color names (e.g. red, marine, carbon)…")
        box.append(search)
        scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        scrolled.set_child(lb)
        box.append(scrolled)
        tv.set_content(box)
        dlg.set_child(tv)

        color_indices = self.cmd.get_color_indices()

        def _pick_named(cname):
            rgb = self.cmd.get_color_tuple(cname) or (1.0, 1.0, 1.0)
            cdlg = Gtk.ColorDialog(title=f"Edit Color: {cname}")
            rgba = Gdk.RGBA(red=rgb[0], green=rgb[1], blue=rgb[2], alpha=1.0)

            def _done(d, res):
                try:
                    c = d.choose_rgba_finish(res)
                except Exception:
                    return
                self.cmd.set_color(cname, [c.red, c.green, c.blue])
                self.cmd.recolor()
                self.viewport.queue_draw()

            cdlg.choose_rgba(self, rgba, None, _done)

        def _rebuild(*_a):
            while True:
                r = lb.get_row_at_index(0)
                if r is None:
                    break
                lb.remove(r)
            q = search.get_text().strip().lower()
            count = 0
            for cname, _idx in color_indices:
                if q and q not in cname.lower():
                    continue
                row = Adw.ActionRow(title=cname)
                row.set_use_markup(False)
                btn = Gtk.Button(label="Edit…")
                btn.connect("clicked", lambda _b, n=cname: _pick_named(n))
                row.add_suffix(btn)
                lb.append(row)
                count += 1
                if count >= 60:
                    break

        search.connect("search-changed", _rebuild)
        _rebuild()
        dlg.present(self)

    def properties_dialog(self, object_name=""):
        show_properties_dialog(self, self.cmd, object_name=object_name)

    def file_save_mpng(self):
        fdlg = Gtk.FileDialog(title="Export Movie PNG Frames", initial_name="frame_.png")

        def _done(d, res):
            try:
                gf = d.save_finish(res)
            except GLib.Error:
                return
            path = gf.get_path()
            if path:
                prefix = path[:-4] if path.lower().endswith(".png") else path
                self.cmd.mpng(prefix)
                self.show_toast("Exporting PNG frames…")

        fdlg.save(self, None, _done)

    def _log_action(self, mode):
        fdlg = Gtk.FileDialog(title=f"{mode.title()} Log File", initial_name="log.pml")

        def _done_save(d, res):
            try:
                gf = d.save_finish(res)
            except GLib.Error:
                return
            path = gf.get_path()
            if path:
                self.cmd.log_open(path)
                self.show_toast(f"Logging to {os.path.basename(path)}")

        def _done_open(d, res):
            try:
                gf = d.open_finish(res)
            except GLib.Error:
                return
            path = gf.get_path()
            if path:
                if mode == "resume":
                    self.cmd.resume(path)
                else:
                    self.cmd.log_open(path, mode="a")
                self.show_toast(f"Log {mode}: {os.path.basename(path)}")

        if mode == "open":
            fdlg.save(self, None, _done_save)
        else:
            fdlg.open(self, None, _done_open)

    def log_open(self):
        self._log_action("open")

    def log_resume(self):
        self._log_action("resume")

    def log_append(self):
        self._log_action("append")

    def file_run(self):
        fdlg = Gtk.FileDialog(title="Run PyMOL / Python Script")

        def _done(d, res):
            try:
                gf = d.open_finish(res)
            except GLib.Error:
                return
            path = gf.get_path()
            if path:
                if path.lower().endswith((".py", ".pym")):
                    self.cmd.run(path)
                else:
                    self.cmd.load(path, quiet=0)
                self.viewport.queue_draw()

        fdlg.open(self, None, _done)

    def cd_dialog(self):
        fdlg = Gtk.FileDialog(title="Select Working Directory")

        def _done(d, res):
            try:
                gf = d.select_folder_finish(res)
            except GLib.Error:
                return
            path = gf.get_path()
            if path:
                self.initialdir = path
                self.cmd.cd(path, quiet=0)
                self.show_toast(f"Working dir: {path}")

        fdlg.select_folder(self, None, _done)

    def confirm_quit(self):
        dlg = Adw.AlertDialog(heading="Quit PyMOL-GTK?", body="Any unsaved session changes will be lost.")
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("quit", "Quit")
        dlg.set_response_appearance("quit", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.connect("response", lambda _d, r: self.close() if r == "quit" else None)
        dlg.present(self)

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
            w = int(getattr(self, "_render_w", None).get_value()) if hasattr(self, "_render_w") else 1280
            h = int(getattr(self, "_render_h", None).get_value()) if hasattr(self, "_render_h") else 800
            dpi = int(getattr(self, "_render_dpi", None).get_value()) if hasattr(self, "_render_dpi") else 300
            transparent = bool(getattr(self, "_render_transparent", None).get_active()) if hasattr(self, "_render_transparent") else False
            if transparent:
                self.cmd.set("ray_opaque_background", 0)
            else:
                self.cmd.set("ray_opaque_background", 1)
            self.cmd.png(path, width=w, height=h, dpi=dpi, ray=1)
            self.show_toast(f"Saved {os.path.basename(path)} ({w}×{h} @ {dpi} DPI)")

    def _copy_image(self, _self=None):
        def _do_copy():
            if self.viewport._egl is None:
                return
            raw = self.viewport._egl.read_rgba_bytes()
            w = self.viewport._last_px_w
            h = self.viewport._last_px_h
            if raw and w > 0 and h > 0:
                stride = w * 4
                flipped = b"".join(
                    raw[i : i + stride] for i in range((h - 1) * stride, -1, -stride)
                )
                tex = Gdk.MemoryTexture.new(
                    w, h, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(flipped), stride
                )
                Gdk.Display.get_default().get_clipboard().set_texture(tex)
                self.show_toast("Copied viewport image to clipboard")
        self._call_with_opengl_context(_do_copy)

    def command_get(self):
        return self.cli_entry.get_text()

    def command_set(self, v):
        self.cli_entry.set_text(v)

    def command_set_cursor(self, i):
        self.cli_entry.set_position(i)

    def pymolviewport(self, width=-1, height=-1, _self=None):
        try:
            w = int(float(width))
            h = int(float(height))
        except (TypeError, ValueError):
            return
        if w > 0 and h > 0:
            self.set_default_size(w, h)

    def toggle_fullscreen(self, toggle=-1, _self=None):
        if isinstance(toggle, str):
            toggle = 1 if toggle.lower() in ("1", "on", "true", "yes") else 0
        if toggle == 1 or (toggle == -1 and not self.is_fullscreen()):
            self.fullscreen()
        else:
            self.unfullscreen()

    def window_cmd(self, action, x=0, y=0, width=0, height=0):
        if action in (0, "hide"):
            self.set_visible(False)
        elif action in (1, "show", 7, "focus"):
            self.present()
        elif action in (3, "size") and x > 0 and y > 0:
            self.set_default_size(int(x), int(y))
        elif action in (4, "box") and width > 0 and height > 0:
            self.set_default_size(int(width), int(height))
        elif action in (5, "maximize"):
            self.maximize()
        elif action in (6, "fit"):
            self.unmaximize()

    def _start_first_run_tour(self):
        if self.tour_card.start_tour() is not False:
            self.prefs_mgr.data["tour_completed"] = True
            self.prefs_mgr.save()
        return False

    def show_command_palette(self):
        def _insert(text):
            self._focus_cli()
            self.cli_entry.set_text(text)
            self.cli_entry.set_position(-1)

        show_command_palette(self, self.cmd, _insert, self._run_cmd)

    def show_command_reference(self):
        def _insert(text):
            self._focus_cli()
            self.cli_entry.set_text(text)
            self.cli_entry.set_position(-1)

        show_command_reference(self, self.cmd, _insert, self._run_cmd)

    def show_shortcuts(self):
        dialog = Adw.ShortcutsDialog()
        sec = Adw.ShortcutsSection(title="Workspace & CLI")
        for accel, title in [
            ("<Control>o", "Open Structure or Session"),
            ("<Control><Shift>f", "Fetch PDB Structure"),
            ("<Control>s", "Save Session"),
            ("<Control>l", "Focus PyMOL> Command Line"),
            ("F8", "Toggle Utility Inspector Drawer"),
            ("F9", "Toggle Command & Output Drawer"),
        ]:
            sec.add(Adw.ShortcutsItem(title=title, accelerator=accel))
        dialog.add(sec)
        dialog.present(self)

    def show_about(self):
        about = Adw.AboutDialog(
            application_name="PyMOL-GTK",
            application_icon=APP_ID,
            version=__version__,
            developer_name="Antonio De Gaetano (Antux912012)",
            website="https://github.com/Antux912012/Pymol-gtk",
            issue_url="https://github.com/Antux912012/Pymol-gtk/issues",
            license_type=Gtk.License.CUSTOM,
            license=(
                "Open-Source PyMOL License (LICENSE) and BSD-3-Clause (LICENSE.packaging).\n\n"
                "NON-COMMERCIAL and SCIENTIFIC USE DISCLAIMER: Provided 'AS IS' without warranty of any kind. "
                "Not intended for clinical, medical, or diagnostic use.\n\n"
                "PRIVACY: Zero telemetry or analytics are collected. Structure fetching contacts external "
                "public databases (wwPDB/RCSB/PDBe/PDBj/PubChem/AlphaFold DB) over HTTPS only when initiated by the user."
            ),
            comments=(
                "Unofficial, non-commercial community GTK4/Libadwaita port of Open-Source PyMOL.\n"
                "Not affiliated with, endorsed by, or supported by Schrodinger, LLC.\n"
                "PyMOL is a trademark of Schrodinger, LLC."
            ),
            copyright="Open-Source PyMOL Copyright (C) Schrodinger, LLC; GTK4 Port (C) 2026 Antonio De Gaetano",
        )
        about.add_link("Open-Source PyMOL (Upstream)", "https://github.com/schrodinger/pymol-open-source")
        about.add_link("PyMOL-GTK Repository", "https://github.com/Antux912012/Pymol-gtk")
        about.add_link("Developer GitHub (@Antux912012)", "https://github.com/Antux912012")
        about.present(self)

    def _build_comparison_bar(self) -> Gtk.Widget:
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.set_margin_start(10)
        bar.set_margin_end(10)
        bar.set_margin_top(4)
        bar.set_margin_bottom(6)

        badge = Gtk.Label(label="Side-by-Side Comparison:")
        badge.add_css_class("heading")
        bar.append(badge)

        self._cmp_model_a = Gtk.StringList()
        self._cmp_model_b = Gtk.StringList()
        self._cmp_drop_a = Gtk.DropDown(model=self._cmp_model_a)
        self._cmp_drop_b = Gtk.DropDown(model=self._cmp_model_b)
        self._cmp_drop_a.set_tooltip_text("Reference / Mobile Object A")
        self._cmp_drop_b.set_tooltip_text("Target Object B")
        bar.append(self._cmp_drop_a)
        bar.append(Gtk.Label(label="vs"))
        bar.append(self._cmp_drop_b)

        for method, label in (("align", "Align"), ("super", "Super"), ("cealign", "CEAlign")):
            btn = Gtk.Button(label=label)
            btn.connect("clicked", lambda _b, m=method: self._run_side_by_side_align(m))
            bar.append(btn)

        btn_refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh object list")
        btn_refresh.connect("clicked", lambda _b: self._refresh_comparison_objects())
        bar.append(btn_refresh)

        self._cmp_rmsd_label = Gtk.Label(label="Grid Sync Active")
        self._cmp_rmsd_label.add_css_class("dim-label")
        self._cmp_rmsd_label.set_hexpand(True)
        self._cmp_rmsd_label.set_xalign(1.0)
        bar.append(self._cmp_rmsd_label)
        return bar

    def _refresh_comparison_objects(self):
        objs = self.cmd.get_names("objects") or []
        for model in (self._cmp_model_a, self._cmp_model_b):
            model.splice(0, model.get_n_items(), objs)
        if len(objs) >= 2:
            self._cmp_drop_a.set_selected(0)
            self._cmp_drop_b.set_selected(1)
        elif len(objs) == 1:
            self._cmp_drop_a.set_selected(0)
            self._cmp_drop_b.set_selected(0)

    def _on_toggle_side_by_side(self, btn):
        active = btn.get_active()
        self.cmd.set("grid_mode", 1 if active else 0)
        if active:
            self.cmd.set("grid_slot", -1)
            self._refresh_comparison_objects()
            self._cmp_rmsd_label.set_text("Grid Sync Active")
            self.show_toast("Side-by-Side Comparison enabled (grid_mode=1)")
        else:
            self.show_toast("Single Viewport mode restored")
        self.comparison_revealer.set_reveal_child(active)
        self.viewport.queue_draw()

    def _run_side_by_side_align(self, method: str):
        item_a = self._cmp_drop_a.get_selected_item()
        item_b = self._cmp_drop_b.get_selected_item()
        if item_a is None or item_b is None:
            self.show_toast("Load at least two objects to compare")
            return
        obj_a = item_a.get_string()
        obj_b = item_b.get_string()
        if obj_a == obj_b:
            self.show_toast("Select two distinct objects to align")
            return
        try:
            fn = getattr(self.cmd, method)
            res = fn(obj_a, obj_b)
            rmsd = res[0] if isinstance(res, (tuple, list)) and res else res
            msg = f"{method}({obj_a}, {obj_b}) RMSD: {float(rmsd):.3f} Å"
        except Exception as exc:
            msg = f"{method} failed: {exc}"
        self._cmp_rmsd_label.set_text(msg)
        self.show_toast(msg)
        self.viewport.queue_draw()

    def add_workspace_tab(self, title: str = None):
        self._tab_counter += 1
        label = title or f"Workspace {self._tab_counter}"
        page = self.tab_view.append(Gtk.Box())
        page.set_title(label)
        self._tab_states[page] = {
            "scene_key": f"_gtk_tab_{self._tab_counter}",
            "grid_mode": bool(self.btn_side_by_side.get_active()),
            "saved": False,
        }
        self.tab_view.set_selected_page(page)
        if getattr(self, "tab_strip", None) is not None:
            self.tab_strip.set_visible(self.tab_view.get_n_pages() > 1)
        return page

    def _on_tab_selected(self, tab_view, _pspec):
        new_page = tab_view.get_selected_page()
        old_page = getattr(self, "_active_tab_page", None)
        if old_page is new_page:
            return
        if old_page is not None and old_page in self._tab_states:
            st = self._tab_states[old_page]
            try:
                self.cmd.scene(st["scene_key"], "store", quiet=1)
                st["view"] = self.cmd.get_view()
                st["grid_mode"] = bool(self.btn_side_by_side.get_active())
                st["saved"] = True
            except Exception:
                pass
        self._active_tab_page = new_page
        if new_page is not None and new_page in self._tab_states:
            st = self._tab_states[new_page]
            if st.get("saved"):
                try:
                    self.cmd.scene(st["scene_key"], "recall", animate=0, quiet=1)
                    if "view" in st:
                        self.cmd.set_view(st["view"])
                except Exception:
                    pass
            target_grid = bool(st.get("grid_mode", False))
            if self.btn_side_by_side.get_active() != target_grid:
                self.btn_side_by_side.set_active(target_grid)
        self.viewport.queue_draw()

    def _on_tab_close_requested(self, tab_view, page):
        if tab_view.get_n_pages() <= 1:
            self.show_toast("Cannot close the last workspace tab")
            tab_view.close_page_finish(page, False)
            return True
        st = self._tab_states.pop(page, None)
        if st and st.get("saved"):
            try:
                self.cmd.scene(st["scene_key"], "delete", quiet=1)
            except Exception:
                pass
        if self._active_tab_page is page:
            self._active_tab_page = None
        if getattr(self, "tab_strip", None) is not None:
            self.tab_strip.set_visible(tab_view.get_n_pages() > 2)
        tab_view.close_page_finish(page, True)
        return True

    def _finish_close(self):
        self._force_close = True
        self._closing = True
        self.mcp_server.stop()
        self.recovery_mgr.stop_clean()
        if self._feedback_timer:
            GLib.source_remove(self._feedback_timer)
        self._feedback_timer = 0
        try:
            self.viewport.pymol.stop()
        except Exception as exc:
            print(f"Plugin initialization warning: {exc}")
        self.close()

    def _on_close_save_done(self, dialog, result):
        try:
            gfile = dialog.save_finish(result)
        except GLib.Error:
            return
        path = gfile.get_path()
        if path:
            self._current_session_path = path
            self.cmd.save(path)
            self._finish_close()

    def _on_close_prompt_response(self, _dialog, response):
        if response == "discard":
            self._finish_close()
        elif response == "save":
            if self._current_session_path:
                self.cmd.save(self._current_session_path)
                self._finish_close()
            else:
                dialog = Gtk.FileDialog(title="Save PyMOL Session", initial_name="session.pse")
                dialog.save(self, None, self._on_close_save_done)

    def _on_close_request(self, _win):
        if getattr(self, "_force_close", False):
            self._closing = True
            if self._feedback_timer:
                GLib.source_remove(self._feedback_timer)
            self._feedback_timer = 0
            try:
                self.viewport.pymol.stop()
            except Exception as exc:
                print(f"Plugin initialization warning: {exc}")
            return False

        try:
            has_objects = bool(self.cmd.get_names("objects"))
        except Exception:
            has_objects = False

        if has_objects:
            dialog = Adw.AlertDialog(
                heading="Save Project Before Closing?",
                body="You have molecular objects open in the workspace. Save your PyMOL session (.pse) before exiting?",
            )
            dialog.add_response("cancel", "Cancel")
            dialog.add_response("discard", "Discard")
            dialog.add_response("save", "Save…")
            dialog.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
            dialog.set_default_response("save")
            dialog.set_close_response("cancel")
            dialog.connect("response", self._on_close_prompt_response)
            dialog.present(self)
            return True

        self._closing = True
        self.mcp_server.stop()
        self.recovery_mgr.stop_clean()
        if self._feedback_timer:
            GLib.source_remove(self._feedback_timer)
        self._feedback_timer = 0
        try:
            self.viewport.pymol.stop()
        except Exception as exc:
            print(f"Plugin initialization warning: {exc}")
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
