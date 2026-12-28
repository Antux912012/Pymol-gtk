# SPDX-License-Identifier: BSD-3-Clause
"""Dynamic Gio.Menu builder from PyMOLDesktopGUI.get_menudata()."""

from collections import defaultdict

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")

from gi.repository import Gio, GLib
from pymol import setting


def _strip_mnemonic(label: str) -> str:
    """Remove Tk/Qt '&' mnemonic markers while preserving literal '&&'."""
    if not isinstance(label, str) or "&" not in label:
        return label
    return label.replace("&&", "\x00").replace("&", "").replace("\x00", "&")


def _values_equal(a, b) -> bool:
    """Compare setting values with numeric normalization (e.g. 1 == 1.0)."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if a == b:
        return True
    try:
        return float(a) == float(b)
    except (TypeError, ValueError):
        return False


def _parse_setting_value(sval: str):
    """Parse a radio action string parameter into int, float, or str."""
    try:
        return int(sval)
    except (TypeError, ValueError):
        pass
    try:
        return float(sval)
    except (TypeError, ValueError):
        return sval


class PyMOLMenuController:
    """Builds Gio.Menu hierarchies from get_menudata() and syncs PyMOL settings."""

    def __init__(self, win, cmd):
        self.win = win
        self.cmd = cmd
        self.menudict = {}
        self.open_recent_menu = None
        self._action_idx = 0
        self._setting_callbacks = defaultdict(list)
        self._radio_groups = {}
        self._radio_actions = {}
        self._radio_targets = defaultdict(list)
        self._radio_raw = {}
        self._syncing = False

    def build_menubar_model(self, menudata) -> Gio.Menu:
        """Build a top-level Gio.Menu suitable for Gtk.PopoverMenuBar or Primary Menu."""
        root = Gio.Menu()
        self.menudict[""] = root
        for kind, label, data in menudata:
            if kind != "menu":
                continue
            submenu = Gio.Menu()
            self.menudict[label] = submenu
            self._populate_menu(submenu, data)
            root.append_submenu(_strip_mnemonic(label), submenu)
        self.refresh_recent_menu()
        return root

    def _next_name(self, prefix="act"):
        self._action_idx += 1
        return f"{prefix}_{self._action_idx}"

    def _populate_menu(self, target_menu: Gio.Menu, items):
        current_section = Gio.Menu()
        has_items = False

        def _flush_section():
            nonlocal current_section, has_items
            if has_items:
                target_menu.append_section(None, current_section)
                current_section = Gio.Menu()
                has_items = False

        for item in items:
            kind = item[0]
            if kind == "separator":
                _flush_section()
            elif kind == "menu":
                _flush_section()
                sub = Gio.Menu()
                self._populate_menu(sub, item[2])
                target_menu.append_submenu(_strip_mnemonic(item[1]), sub)
            elif kind == "open_recent_menu":
                _flush_section()
                self.open_recent_menu = Gio.Menu()
                target_menu.append_submenu("Open Recent…", self.open_recent_menu)
            elif kind == "command":
                label, command = item[1], item[2]
                if command is None:
                    continue
                act_name = self._next_name("cmd")
                act = Gio.SimpleAction.new(act_name, None)
                if isinstance(command, str):
                    act.connect("activate", lambda _a, _p, c=command: self.win._run_cmd(c))
                else:
                    act.connect("activate", lambda _a, _p, fn=command: fn())
                self.win.add_action(act)
                current_section.append(_strip_mnemonic(label), f"win.{act_name}")
                has_items = True
            elif kind == "check":
                label, setting_name = item[1], item[2]
                val_on = item[3] if len(item) > 3 else 1
                val_off = item[4] if len(item) > 4 else 0
                idx = setting._get_index(setting_name)
                try:
                    _, vals = self.cmd.get_setting_tuple(idx)
                    initial = _values_equal(vals[0], val_on)
                except Exception:
                    initial = False

                act_name = self._next_name("chk")
                act = Gio.SimpleAction.new_stateful(
                    act_name, None, GLib.Variant.new_boolean(initial)
                )

                def _on_toggle(action, _param, sname=setting_name, on_v=val_on, off_v=val_off):
                    if self._syncing:
                        return
                    new_state = not action.get_state().get_boolean()
                    action.set_state(GLib.Variant.new_boolean(new_state))
                    self.cmd.set(sname, on_v if new_state else off_v, log=1, quiet=0)
                    self.win.viewport.queue_draw()

                act.connect("activate", _on_toggle)
                self.win.add_action(act)
                self._setting_callbacks[idx].append(
                    lambda v, a=act, on_v=val_on: a.set_state(
                        GLib.Variant.new_boolean(_values_equal(v, on_v))
                    )
                )
                current_section.append(_strip_mnemonic(label), f"win.{act_name}")
                has_items = True
            elif kind == "radio":
                label, setting_name, value = item[1:4]
                idx = setting._get_index(setting_name)
                val_str = str(value)
                if setting_name not in self._radio_groups:
                    try:
                        _, vals = self.cmd.get_setting_tuple(idx)
                        cur_raw = vals[0]
                        cur_val = str(cur_raw)
                    except Exception:
                        cur_raw = None
                        cur_val = val_str
                    self._radio_raw[setting_name] = cur_raw
                    act_name = self._next_name("rad")
                    act = Gio.SimpleAction.new_stateful(
                        act_name, GLib.VariantType.new("s"), GLib.Variant.new_string(cur_val)
                    )

                    def _on_radio(action, param, sname=setting_name):
                        if self._syncing or param is None:
                            return
                        sval = param.get_string()
                        action.set_state(GLib.Variant.new_string(sval))
                        self.cmd.set(sname, _parse_setting_value(sval), log=1, quiet=0)
                        self.win.viewport.queue_draw()

                    act.connect("activate", _on_radio)
                    self.win.add_action(act)
                    self._radio_groups[setting_name] = f"win.{act_name}"
                    self._radio_actions[setting_name] = act

                    def _sync_radio(v, a=act, sname=setting_name):
                        sv = str(v)
                        for target in self._radio_targets.get(sname, ()):
                            if _values_equal(v, target):
                                sv = target
                                break
                        a.set_state(GLib.Variant.new_string(sv))

                    self._setting_callbacks[idx].append(_sync_radio)

                self._radio_targets[setting_name].append(val_str)
                cur_raw = self._radio_raw.get(setting_name)
                if cur_raw is not None and _values_equal(cur_raw, value):
                    act = self._radio_actions[setting_name]
                    if act.get_state().get_string() != val_str:
                        act.set_state(GLib.Variant.new_string(val_str))

                detailed = f"{self._radio_groups[setting_name]}::{val_str}"
                current_section.append(_strip_mnemonic(label), detailed)
                has_items = True

        _flush_section()

    def refresh_recent_menu(self):
        """Rebuild the Open Recent submenu from PyMOL's SQLite recent.db."""
        if self.open_recent_menu is None:
            return
        self.open_recent_menu.remove_all()
        for old_name in getattr(self, "_recent_action_names", ()):
            self.win.remove_action(old_name)
        self._recent_action_names = []
        try:
            recents = list(self.win.recent_filenames)[:12]
        except Exception:
            recents = []
        if not recents:
            self.open_recent_menu.append("(No Recent Files)", "win._noop")
            return
        for fname in recents:
            display = fname if len(fname) <= 64 else "…" + fname[-60:]
            act_name = self._next_name("recent")
            act = Gio.SimpleAction.new(act_name, None)
            act.connect("activate", lambda _a, _p, f=fname: self.win.load_dialog(f))
            self.win.add_action(act)
            self._recent_action_names.append(act_name)
            self.open_recent_menu.append(display, f"win.{act_name}")

    def sync_setting_updates(self):
        """Pull modified settings from PyMOL and update stateful menu actions."""
        try:
            updates = self.cmd.get_setting_updates()
        except Exception:
            return
        if not updates:
            return
        self._syncing = True
        try:
            for idx in updates:
                cbs = self._setting_callbacks.get(idx)
                if not cbs:
                    continue
                try:
                    _, vals = self.cmd.get_setting_tuple(idx)
                    val = vals[0]
                except Exception:
                    continue
                for cb in cbs:
                    cb(val)
        finally:
            self._syncing = False
