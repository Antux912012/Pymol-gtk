"""User Preferences Dialog: Layers Panel side (Left/Right), Guided Tour, and Custom Command Shortcuts."""

import json
import os
from gi.repository import Adw, Gio, GLib, Gtk

from .constants import APP_NAME, APP_SLUG, resolve_mcp_socket_path

DEFAULT_PREFS = {
    "color_scheme": "system",
    "layers_position": "right",
    "show_layers_panel": True,
    "ui_mode": "explore",
    "tour_completed": False,
    "mcp_enabled": False,
    "custom_shortcuts": [],
}


class PreferencesManager:
    """Loads, saves, and applies SilMOriL user preferences and custom shortcuts."""

    def __init__(self, gui):
        self.gui = gui
        self.config_dir = os.path.join(GLib.get_user_config_dir(), APP_SLUG)
        os.makedirs(self.config_dir, exist_ok=True)
        self.prefs_path = os.path.join(self.config_dir, "prefs.json")
        self.data = dict(DEFAULT_PREFS)
        self._registered_actions = []
        self.load()

    def load(self):
        if os.path.exists(self.prefs_path):
            try:
                with open(self.prefs_path, "r", encoding="utf-8") as fh:
                    loaded = json.load(fh)
                if isinstance(loaded, dict):
                    self.data.update(loaded)
            except Exception:
                pass

    def save(self):
        try:
            with open(self.prefs_path, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh, indent=2)
        except OSError:
            pass

    def apply_theme(self):
        """Apply the persisted Libadwaita color scheme (system/light/dark)."""
        scheme_map = {
            "system": Adw.ColorScheme.DEFAULT,
            "light": Adw.ColorScheme.FORCE_LIGHT,
            "dark": Adw.ColorScheme.FORCE_DARK,
        }
        scheme = scheme_map.get(
            self.data.get("color_scheme", "system"), Adw.ColorScheme.DEFAULT
        )
        Adw.StyleManager.get_default().set_color_scheme(scheme)

    def apply_layout(self):
        self.apply_theme()
        pos = self.data.get("layers_position", "right")
        pack = Gtk.PackType.END if pos == "right" else Gtk.PackType.START
        if getattr(self.gui, "layers_split", None) is not None:
            self.gui.layers_split.set_sidebar_position(pack)
            show = bool(self.data.get("show_layers_panel", True))
            self.gui.layers_split.set_show_sidebar(show)
            if getattr(self.gui, "btn_layers_toggle", None) is not None:
                self.gui.btn_layers_toggle.set_active(show)

    def apply_custom_shortcuts(self):
        app = self.gui.get_application()
        for act_name in self._registered_actions:
            if app is not None:
                app.set_accels_for_action(f"win.{act_name}", [])
            self.gui.remove_action(act_name)
        self._registered_actions.clear()

        for idx, item in enumerate(self.data.get("custom_shortcuts", [])):
            accel = (item.get("accel") or "").strip()
            cmd_str = (item.get("command") or "").strip()
            if not accel or not cmd_str:
                continue
            act_name = f"custom_sc_{idx}"
            act = Gio.SimpleAction.new(act_name, None)
            act.connect("activate", lambda *_a, c=cmd_str: self.gui._run_cmd(c))
            self.gui.add_action(act)
            if app is not None:
                app.set_accels_for_action(f"win.{act_name}", [accel])
            self._registered_actions.append(act_name)


def show_preferences_dialog(gui):
    """Present Adw.PreferencesDialog for Layers Panel layout, Help/Tour, and Custom Shortcuts."""
    dlg = Adw.PreferencesDialog(title="Preferences", content_width=620, content_height=540)

    # Page 1: Interface & Tour
    page_ui = Adw.PreferencesPage(title="Interface", icon_name="preferences-system-symbolic")

    grp_theme = Adw.PreferencesGroup(
        title="Appearance",
        description="Choose the application color scheme.",
    )
    theme_keys = ("system", "light", "dark")
    cur_theme = gui.prefs_mgr.data.get("color_scheme", "system")
    theme_row = Adw.ComboRow(
        title="Color Scheme",
        model=Gtk.StringList.new(["Follow System", "Light", "Dark"]),
    )
    theme_row.set_selected(theme_keys.index(cur_theme) if cur_theme in theme_keys else 0)

    def _on_theme_changed(row, _pspec):
        idx = row.get_selected()
        gui.prefs_mgr.data["color_scheme"] = theme_keys[idx] if 0 <= idx < len(theme_keys) else "system"
        gui.prefs_mgr.save()
        gui.prefs_mgr.apply_theme()

    theme_row.connect("notify::selected", _on_theme_changed)
    grp_theme.add(theme_row)
    page_ui.add(grp_theme)

    grp_layers = Adw.PreferencesGroup(
        title="Objects and Layers Panel",
        description="Configure the classic PyMOL A/S/H/L/C layers panel placement.",
    )

    pos_row = Adw.ComboRow(
        title="Panel Position",
        model=Gtk.StringList.new(["Right (Classic PyMOL)", "Left"]),
    )
    pos_row.set_selected(0 if gui.prefs_mgr.data.get("layers_position", "right") == "right" else 1)

    def _on_pos_changed(row, _pspec):
        gui.prefs_mgr.data["layers_position"] = "right" if row.get_selected() == 0 else "left"
        gui.prefs_mgr.save()
        gui.prefs_mgr.apply_layout()

    pos_row.connect("notify::selected", _on_pos_changed)
    grp_layers.add(pos_row)

    sw_layers = Adw.SwitchRow(
        title="Show Layers Panel on Startup",
        active=bool(gui.prefs_mgr.data.get("show_layers_panel", True)),
    )

    def _on_show_layers(row, _pspec):
        gui.prefs_mgr.data["show_layers_panel"] = bool(row.get_active())
        gui.prefs_mgr.save()
        gui.prefs_mgr.apply_layout()

    sw_layers.connect("notify::active", _on_show_layers)
    grp_layers.add(sw_layers)
    page_ui.add(grp_layers)

    grp_help = Adw.PreferencesGroup(title="Guided Tour and Commands Manual")
    row_tour = Adw.ActionRow(
        title="Interactive Guided Tour",
        subtitle="Walk through the SilMOriL interface and core workflow",
    )
    btn_tour = Gtk.Button(label="Start Tour")
    btn_tour.add_css_class("suggested-action")
    btn_tour.connect("clicked", lambda _b: (dlg.close(), gui.tour_card.start_tour()))
    row_tour.add_suffix(btn_tour)
    grp_help.add(row_tour)

    row_manual = Adw.ActionRow(
        title="Complete Commands Manual",
        subtitle="Search all PyMOL commands and insert into PyMOL>",
    )
    btn_manual = Gtk.Button(label="Open Manual")
    btn_manual.connect("clicked", lambda _b: (dlg.close(), gui.show_command_reference()))
    row_manual.add_suffix(btn_manual)
    grp_help.add(row_manual)
    page_ui.add(grp_help)
    dlg.add(page_ui)

    # Page 2: Custom Command Shortcuts
    page_sc = Adw.PreferencesPage(title="Shortcuts", icon_name="input-keyboard-symbolic")
    grp_list = Adw.PreferencesGroup(
        title="Custom Command Shortcuts",
        description="Bind GTK accelerators (e.g. Ctrl+1, Alt+c, F6) to PyMOL commands.",
    )

    def _rebuild_shortcut_rows():
        # Clear previous dynamic rows
        for row in list(getattr(grp_list, "_sc_rows", [])):
            grp_list.remove(row)
        grp_list._sc_rows = []
        for idx, item in enumerate(gui.prefs_mgr.data.get("custom_shortcuts", [])):
            esc_title = GLib.markup_escape_text(f"{item.get('accel', '')}  →  {item.get('command', '')}")
            esc_sub = GLib.markup_escape_text(item.get("label") or "Custom PyMOL Command")
            r = Adw.ActionRow(
                title=esc_title,
                subtitle=esc_sub,
            )
            btn_run = Gtk.Button(icon_name="media-playback-start-symbolic", tooltip_text="Test command")
            btn_run.add_css_class("flat")
            btn_run.connect("clicked", lambda _b, c=item.get("command", ""): gui._run_cmd(c))

            btn_del = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Remove shortcut")
            btn_del.add_css_class("flat")
            btn_del.connect("clicked", lambda _b, i=idx: _delete_shortcut(i))

            r.add_suffix(btn_run)
            r.add_suffix(btn_del)
            grp_list.add(r)
            grp_list._sc_rows.append(r)

    def _delete_shortcut(idx: int):
        scs = gui.prefs_mgr.data.get("custom_shortcuts", [])
        if 0 <= idx < len(scs):
            scs.pop(idx)
            gui.prefs_mgr.save()
            gui.prefs_mgr.apply_custom_shortcuts()
            _rebuild_shortcut_rows()

    _rebuild_shortcut_rows()
    page_sc.add(grp_list)

    grp_add = Adw.PreferencesGroup(title="Add New Shortcut")
    entry_accel = Adw.EntryRow(title="Shortcut Key (e.g. Ctrl+1, Alt+r, F6)")
    entry_cmd = Adw.EntryRow(title="PyMOL Command (e.g. as cartoon; util.cbc)")
    entry_lbl = Adw.EntryRow(title="Description (optional)")

    btn_add = Gtk.Button(label="Add Shortcut")
    btn_add.add_css_class("suggested-action")

    def _on_add(*_a):
        raw_accel = entry_accel.get_text().strip()
        accel = (
            raw_accel.replace("Ctrl+", "<Control>")
            .replace("Alt+", "<Alt>")
            .replace("Shift+", "<Shift>")
        )
        cmd_str = entry_cmd.get_text().strip()
        if not accel or not cmd_str:
            gui.show_toast("Enter both a shortcut key and a PyMOL command")
            return
        ok, _key, _mods = Gtk.accelerator_parse(accel)
        if not ok:
            gui.show_toast(f"Invalid shortcut accelerator: {raw_accel}")
            return
        gui.prefs_mgr.data.setdefault("custom_shortcuts", []).append(
            {"accel": accel, "command": cmd_str, "label": entry_lbl.get_text().strip()}
        )
        gui.prefs_mgr.save()
        gui.prefs_mgr.apply_custom_shortcuts()
        entry_accel.set_text("")
        entry_cmd.set_text("")
        entry_lbl.set_text("")
        _rebuild_shortcut_rows()
        gui.show_toast(f"Added shortcut {accel}")

    btn_add.connect("clicked", _on_add)
    grp_add.add(entry_accel)
    grp_add.add(entry_cmd)
    grp_add.add(entry_lbl)
    add_row = Adw.ActionRow(title="Save Custom Shortcut")
    add_row.add_suffix(btn_add)
    grp_add.add(add_row)
    page_sc.add(grp_add)

    dlg.add(page_sc)

    # Page 3: AI / MCP Server
    page_mcp = Adw.PreferencesPage(title="AI / MCP", icon_name="network-server-symbolic")
    sock_path = getattr(getattr(gui, "mcp_server", None), "socket_path", None) or resolve_mcp_socket_path()
    grp_mcp = Adw.PreferencesGroup(
        title="Model Context Protocol (MCP) Server",
        description=f"Allow local AI assistants to inspect and control {APP_NAME} over a local Unix socket JSON-RPC bridge.",
    )
    sw_mcp = Adw.SwitchRow(
        title="Enable Local MCP Server",
        subtitle=f"Socket: {sock_path}",
        active=bool(gui.prefs_mgr.data.get("mcp_enabled", False)),
    )

    def _on_mcp_toggle(row, _pspec):
        enabled = bool(row.get_active())
        gui.prefs_mgr.data["mcp_enabled"] = enabled
        gui.prefs_mgr.save()
        if enabled:
            ok = gui.mcp_server.start()
            gui.show_toast(
                f"MCP listening on {getattr(gui.mcp_server, 'socket_path', sock_path)}"
                if ok
                else "Failed to bind MCP socket"
            )
        else:
            gui.mcp_server.stop()
            gui.show_toast("MCP server stopped")

    sw_mcp.connect("notify::active", _on_mcp_toggle)
    grp_mcp.add(sw_mcp)

    row_cfg = Adw.ActionRow(
        title="Copy MCP Client Config",
        subtitle="Passes per-session Bearer token via SILMARIL_MCP_TOKEN env var for stdio bridge",
    )
    btn_copy_cfg = Gtk.Button(label="Copy JSON")

    def _copy_mcp_cfg(_b):
        cfg = json.dumps(
            {
                "mcpServers": {
                    APP_SLUG: {
                        "command": "python3",
                        "args": [
                            "-m",
                            "pmg_gtk.mcp_server",
                            "--socket",
                            sock_path,
                        ],
                        "env": {
                            "SILMARIL_MCP_TOKEN": gui.mcp_server.token,
                        },
                    }
                }
            },
            indent=2,
        )
        from gi.repository import Gdk
        disp = Gdk.Display.get_default()
        if disp is not None:
            disp.get_clipboard().set(cfg)
            gui.show_toast("Copied MCP client config JSON")

    btn_copy_cfg.connect("clicked", _copy_mcp_cfg)
    row_cfg.add_suffix(btn_copy_cfg)
    grp_mcp.add(row_cfg)
    page_mcp.add(grp_mcp)
    dlg.add(page_mcp)

    dlg.present(gui)
