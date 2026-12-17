# SPDX-License-Identifier: BSD-3-Clause
"""PyMOL Object Properties inspector using Gtk.ColumnView + Adw.Dialog."""

import gi

gi.require_version("Adw", "1")
gi.require_version("Gio", "2.0")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, Gio, GObject, Gtk


class _PropItem(GObject.Object):
    key = GObject.Property(type=str)
    value = GObject.Property(type=str)

    def __init__(self, key: str, value: str):
        super().__init__()
        self.key = key
        self.value = value


def show_properties_dialog(parent, cmd, object_name=""):
    """Present object properties in an Adw.Dialog with Gtk.ColumnView."""
    names = cmd.get_names("public_objects")
    target = object_name or (names[0] if names else "")
    dlg = Adw.Dialog(title=f"Properties — {target or 'None'}", content_width=500, content_height=460)

    tv = Adw.ToolbarView()
    hb = Adw.HeaderBar()
    if names:
        combo = Gtk.DropDown.new_from_strings(names)
        if target in names:
            combo.set_selected(names.index(target))
        hb.pack_start(combo)
    else:
        combo = None
    tv.add_top_bar(hb)

    store = Gio.ListStore.new(_PropItem)

    def _load(obj_name):
        store.remove_all()
        if not obj_name:
            return
        try:
            prop_list = cmd.get_property_list(obj_name) or []
        except Exception:
            prop_list = []
        for k in prop_list:
            try:
                v = cmd.get_property(k, obj_name)
            except Exception:
                v = ""
            store.append(_PropItem(str(k), str(v)))

    if combo is not None:
        combo.connect("notify::selected", lambda d, _p: _load(names[d.get_selected()]))

    _load(target)

    col_view = Gtk.ColumnView(model=Gtk.NoSelection.new(store), show_row_separators=True)
    for title, attr in (("Property", "key"), ("Value", "value")):
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", lambda _f, li: li.set_child(Gtk.Label(xalign=0, selectable=True)))
        factory.connect("bind", lambda _f, li, a=attr: li.get_child().set_text(getattr(li.get_item(), a)))
        col = Gtk.ColumnViewColumn(title=title, factory=factory)
        col.set_expand(True)
        col_view.append_column(col)

    scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
    scrolled.set_child(col_view)
    tv.set_content(scrolled)
    dlg.set_child(tv)
    dlg.present(parent)
