# SPDX-License-Identifier: BSD-3-Clause
"""PyMOL Shortcut Menu editor wrapping pymol.shortcut_manager.ShortcutManager."""

import gi

gi.require_version("Adw", "1")
gi.require_version("Gio", "2.0")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, Gio, GObject, Gtk
from pymol import save_shortcut, shortcut_manager


class _ShortcutItem(GObject.Object):
    key = GObject.Property(type=str)
    command = GObject.Property(type=str)

    def __init__(self, key: str, command: str):
        super().__init__()
        self.key = key
        self.command = command


def show_shortcut_menu_dialog(parent, cmd):
    """Present ShortcutManager bindings in an Adw.Dialog."""
    saved = save_shortcut.load_and_set(cmd) or {}
    mgr = shortcut_manager.ShortcutManager(saved, cmd)
    mgr.check_saved_dict()
    mgr.check_key_mappings()

    dlg = Adw.Dialog(title="Shortcut Menu Editor", content_width=540, content_height=480)

    tv = Adw.ToolbarView()
    hb = Adw.HeaderBar()
    btn_save = Gtk.Button(label="Save Shortcuts")
    btn_save.add_css_class("suggested-action")
    btn_save.connect("clicked", lambda _b: mgr.save_shortcuts())
    hb.pack_end(btn_save)
    tv.add_top_bar(hb)

    store = Gio.ListStore.new(_ShortcutItem)
    for k, vals in sorted(cmd.shortcut_dict.items()):
        active_cmd = vals[2] if len(vals) > 2 and vals[2] else (vals[0] if vals else "")
        store.append(_ShortcutItem(str(k), str(active_cmd)))

    col_view = Gtk.ColumnView(model=Gtk.NoSelection.new(store), show_row_separators=True)

    f_key = Gtk.SignalListItemFactory()
    f_key.connect("setup", lambda _f, li: li.set_child(Gtk.Label(xalign=0)))
    f_key.connect("bind", lambda _f, li: li.get_child().set_text(li.get_item().key))
    c_key = Gtk.ColumnViewColumn(title="Shortcut", factory=f_key)
    c_key.set_fixed_width(140)
    col_view.append_column(c_key)

    f_cmd = Gtk.SignalListItemFactory()
    f_cmd.connect("setup", lambda _f, li: li.set_child(Gtk.Entry(hexpand=True)))

    def _bind_cmd(_f, li):
        entry = li.get_child()
        item = li.get_item()
        old_sig = getattr(entry, "_sig_activate", 0)
        if old_sig:
            entry.disconnect(old_sig)
        entry.set_text(item.command)
        entry._sig_activate = entry.connect(
            "activate",
            lambda e, it=item: cmd.set_key(it.key, e.get_text()),
        )

    def _unbind_cmd(_f, li):
        entry = li.get_child()
        old_sig = getattr(entry, "_sig_activate", 0)
        if old_sig:
            entry.disconnect(old_sig)
            entry._sig_activate = 0

    f_cmd.connect("bind", _bind_cmd)
    f_cmd.connect("unbind", _unbind_cmd)
    c_cmd = Gtk.ColumnViewColumn(title="PyMOL Command", factory=f_cmd)
    c_cmd.set_expand(True)
    col_view.append_column(c_cmd)

    scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
    scrolled.set_child(col_view)
    tv.set_content(scrolled)
    dlg.set_child(tv)
    dlg.present(parent)
