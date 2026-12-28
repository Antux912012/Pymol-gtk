# SPDX-License-Identifier: BSD-3-Clause
"""Searchable PyMOL Advanced Settings inspector using Gtk.ColumnView + Gtk.FilterListModel."""

import gi

gi.require_version("Adw", "1")
gi.require_version("Gio", "2.0")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, Gio, GObject, Gtk, Pango
from pymol import setting


class _SettingItem(GObject.Object):
    name = GObject.Property(type=str)
    value_str = GObject.Property(type=str)
    index = GObject.Property(type=int)
    v_type = GObject.Property(type=int)
    is_bool = GObject.Property(type=bool, default=False)
    bool_val = GObject.Property(type=bool, default=False)

    def __init__(self, name: str, index: int, v_type: int, value_str: str, bool_val: bool):
        super().__init__()
        self.name = name
        self.index = index
        self.v_type = v_type
        self.value_str = value_str
        self.is_bool = v_type == 1
        self.bool_val = bool_val


class PyMOLAdvancedSettingsWidget(Gtk.Box):
    """Embeddable searchable PyMOL settings table (Gtk.ColumnView)."""

    def __init__(self, cmd):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.cmd = cmd
        self.set_margin_start(8)
        self.set_margin_end(8)
        self.set_margin_top(8)
        self.set_margin_bottom(8)

        self.search_entry = Gtk.SearchEntry(placeholder_text="Filter settings (e.g. cartoon, ray, bg_rgb)…")
        self.append(self.search_entry)

        self.store = Gio.ListStore.new(_SettingItem)
        self._populate()

        self._filter = Gtk.CustomFilter.new(self._match_func, None)
        self.filter_model = Gtk.FilterListModel.new(self.store, self._filter)
        self.search_entry.connect("search-changed", lambda _e: self._filter.changed(Gtk.FilterChange.DIFFERENT))

        selection = Gtk.NoSelection.new(self.filter_model)
        self.column_view = Gtk.ColumnView(model=selection, show_row_separators=True)

        col_name = Gtk.ColumnViewColumn(title="Setting", factory=self._make_name_factory())
        col_name.set_expand(True)
        col_val = Gtk.ColumnViewColumn(title="Value", factory=self._make_value_factory())
        col_val.set_fixed_width(120)
        self.column_view.append_column(col_name)
        self.column_view.append_column(col_val)

        scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_child(self.column_view)
        self.append(scrolled)

    def _populate(self):
        for name in sorted(setting.get_name_list()):
            idx = setting._get_index(name)
            try:
                v_type, v_list = self.cmd.get_setting_tuple(idx)
            except Exception:
                continue
            if v_type == 1:
                bval = bool(v_list[0])
                vstr = "true" if bval else "false"
            elif v_type in (2, 6):
                bval = False
                vstr = str(v_list[0])
            else:
                bval = False
                try:
                    vstr = str(self.cmd.get(idx))
                except Exception:
                    vstr = str(v_list[0])
            self.store.append(_SettingItem(name, idx, v_type, vstr, bval))

    def _match_func(self, item: _SettingItem, _data):
        query = self.search_entry.get_text().strip().lower()
        return not query or query in item.name.lower()

    def _make_name_factory(self):
        factory = Gtk.SignalListItemFactory()

        def _setup(_f, list_item):
            lbl = Gtk.Label(xalign=0, selectable=True, ellipsize=Pango.EllipsizeMode.END)
            lbl.set_margin_start(4)
            lbl.set_margin_end(4)
            list_item.set_child(lbl)

        def _bind(_f, list_item):
            item = list_item.get_item()
            lbl = list_item.get_child()
            lbl.set_text(item.name)
            lbl.set_tooltip_text(item.name)

        factory.connect("setup", _setup)
        factory.connect("bind", _bind)
        return factory

    def _make_value_factory(self):
        factory = Gtk.SignalListItemFactory()

        def _setup(_f, list_item):
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
            box.set_margin_start(2)
            box.set_margin_end(6)
            sw = Gtk.Switch(halign=Gtk.Align.START, valign=Gtk.Align.CENTER)
            entry = Gtk.Entry(hexpand=True)
            entry.set_width_chars(6)
            entry.set_max_width_chars(10)
            box.append(sw)
            box.append(entry)
            box._sw = sw
            box._entry = entry
            box._sig_sw = 0
            box._sig_en = 0
            list_item.set_child(box)

        def _unbind(_f, list_item):
            box = list_item.get_child()
            if box._sig_sw:
                box._sw.disconnect(box._sig_sw)
                box._sig_sw = 0
            if box._sig_en:
                box._entry.disconnect(box._sig_en)
                box._sig_en = 0

        def _bind(_f, list_item):
            box = list_item.get_child()
            item = list_item.get_item()
            if box._sig_sw:
                box._sw.disconnect(box._sig_sw)
                box._sig_sw = 0
            if box._sig_en:
                box._entry.disconnect(box._sig_en)
                box._sig_en = 0

            box._sw.set_visible(item.is_bool)
            box._entry.set_visible(not item.is_bool)
            if item.is_bool:
                box._sw.set_active(item.bool_val)
                box._sig_sw = box._sw.connect(
                    "notify::active",
                    lambda s, _p, it=item: self._on_bool_changed(it, s.get_active()),
                )
            else:
                box._entry.set_text(item.value_str)
                box._sig_en = box._entry.connect(
                    "activate",
                    lambda e, it=item: self._on_text_changed(it, e.get_text()),
                )

        factory.connect("setup", _setup)
        factory.connect("bind", _bind)
        factory.connect("unbind", _unbind)
        return factory

    def _on_bool_changed(self, item: _SettingItem, active: bool):
        item.bool_val = active
        self.cmd.set(item.index, 1 if active else 0, log=1, quiet=0)

    def _on_text_changed(self, item: _SettingItem, text: str):
        try:
            self.cmd.set(item.index, text, log=1, quiet=0)
            item.value_str = text
        except Exception:
            pass


def show_advanced_settings_dialog(parent, cmd):
    """Present Advanced Settings in an Adw.Dialog."""
    dlg = Adw.Dialog(title="All Settings", content_width=540, content_height=600)
    tv = Adw.ToolbarView()
    tv.add_top_bar(Adw.HeaderBar())
    tv.set_content(PyMOLAdvancedSettingsWidget(cmd))
    dlg.set_child(tv)
    dlg.present(parent)
