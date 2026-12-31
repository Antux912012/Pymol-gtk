# SPDX-License-Identifier: BSD-3-Clause
"""PMGFakeApp / Gio.Menu adapter for PyMOL legacy plugin menu registration."""

import traceback

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib
import pymol


class _FakeMenuBar:
    """Implements addmenu/addcascademenu/addmenuitem/deletemenuitems on Gio.Menu."""

    def __init__(self, win):
        self.win = win
        self._cascades = {}
        self._menu_actions = {}
        self._counter = 0

    def _resolve_menu(self, menu_key: str) -> Gio.Menu:
        if menu_key in self._cascades:
            return self._cascades[menu_key]
        if menu_key in self.win.menudict:
            return self.win.menudict[menu_key]
        if menu_key == "PluginQt":
            return self.win.menudict.get("Plugin")
        return None

    def addmenu(self, menu_name, *args, **kwargs):
        label = kwargs.get("label") or menu_name
        if menu_name in self._cascades or menu_name in self.win.menudict:
            return
        sub = Gio.Menu()
        self._cascades[menu_name] = sub
        root = self.win.menudict.get("_menubar")
        if root is not None:
            root.append_submenu(label, sub)
        else:
            parent_menu = self.win.menudict.get("Plugin")
            if parent_menu is not None:
                parent_menu.append_submenu(label, sub)

    def addcascademenu(self, parent_key, key, label=None, **_kwargs):
        if key in self._cascades:
            raise ValueError(f"Cascade {key} already exists")
        parent_menu = self._resolve_menu(parent_key)
        if parent_menu is None:
            parent_menu = self.win.menudict.get("Plugin")
        sub = Gio.Menu()
        self._cascades[key] = sub
        if parent_menu is not None:
            parent_menu.append_submenu(label or key, sub)

    def deletemenuitems(self, menu_key, start, end=None):
        menu = self._resolve_menu(menu_key)
        if menu is None:
            return
        n = menu.get_n_items()
        if end is None or end == "end":
            stop = n
        else:
            stop = min(n, int(end) + 1)
        actions = self._menu_actions.get(menu_key, [])
        for idx in range(stop - 1, max(-1, int(start) - 1), -1):
            menu.remove(idx)
            if 0 <= idx < len(actions):
                act_name = actions.pop(idx)
                if act_name:
                    try:
                        self.win.remove_action(act_name)
                    except Exception:
                        pass

    def addmenuitem(self, menu_key, kind, statusHelp="", label=None, command=None, **kwargs):
        menu = self._resolve_menu(menu_key)
        if menu is None:
            menu = self.win.menudict.get("Plugin")
        if menu is None:
            return
        text = label if label is not None else statusHelp

        if kind == "separator":
            menu.append_section(None, Gio.Menu())
            self._menu_actions.setdefault(menu_key, []).append(None)
            return

        def _safe_call(fn):
            if fn is None:
                return
            try:
                fn()
            except Exception:
                traceback.print_exc()

        if kind == "checkbutton":
            self._counter += 1
            act_name = f"plugin_chk_{self._counter}"
            var = kwargs.get("variable")
            initial = bool(var.get()) if var is not None and hasattr(var, "get") else False
            act = Gio.SimpleAction.new_stateful(act_name, None, GLib.Variant.new_boolean(initial))

            def _toggle(a, _p, fn=command, v=var):
                state = not a.get_state().get_boolean()
                a.set_state(GLib.Variant.new_boolean(state))
                if v is not None and hasattr(v, "set"):
                    try:
                        v.set(state)
                    except Exception:
                        pass
                _safe_call(fn)

            act.connect("activate", _toggle)
            self.win.add_action(act)
            menu.append(text, f"win.{act_name}")
            self._menu_actions.setdefault(menu_key, []).append(act_name)
            return

        if kind in ("command", "radiobutton") and command is not None:
            self._counter += 1
            act_name = f"plugin_act_{self._counter}"
            act = Gio.SimpleAction.new(act_name, None)
            act.connect("activate", lambda _a, _p, fn=command: _safe_call(fn))
            self.win.add_action(act)
            menu.append(text, f"win.{act_name}")
            self._menu_actions.setdefault(menu_key, []).append(act_name)


class _FakeSkin:
    def __init__(self, win):
        self.setting = win


class PMGFakeApp:
    """Minimal PmgApp stand-in for pymol.plugins under GTK4."""

    def __init__(self, win):
        self.root = win
        self.pymol = pymol
        self.skin = _FakeSkin(win)
        self.menuBar = _FakeMenuBar(win)

    def execute(self, func, *args, **kwargs):
        if isinstance(func, str):
            return self.root._call_in_gui_thread(self.root._run_cmd, func)
        if not callable(func):
            raise TypeError("PMGFakeApp.execute() requires a callable or str command")
        return self.root._call_in_gui_thread(func, *args, **kwargs)

    def my_show(self, win, center=1):
        if hasattr(win, "present"):
            try:
                win.present(self.root)
            except TypeError:
                win.present()
        elif hasattr(win, "show"):
            win.show()
        elif hasattr(win, "deiconify"):
            win.deiconify()
