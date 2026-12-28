# SPDX-License-Identifier: BSD-3-Clause
"""PyMOL Scenes inspector using Gtk.ListBox and Gdk.Texture thumbnails."""

import base64

import gi

gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, Gdk, GLib, Gtk


class SceneBinWidget(Gtk.Box):
    """Embeddable Scene Bin panel for storing, recalling, and managing PyMOL scenes."""

    def __init__(self, cmd, on_refresh_viewport=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.cmd = cmd
        self._on_refresh_viewport = on_refresh_viewport
        self.set_margin_start(8)
        self.set_margin_end(8)
        self.set_margin_top(8)
        self.set_margin_bottom(8)

        ctrl_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        btn_store = Gtk.Button(label="Store Scene")
        btn_store.add_css_class("suggested-action")
        btn_store.set_hexpand(True)
        btn_store.connect("clicked", lambda _b: self._store_new())

        btn_refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh Scenes")
        btn_refresh.connect("clicked", lambda _b: self.refresh())

        ctrl_row.append(btn_store)
        ctrl_row.append(btn_refresh)
        self.append(ctrl_row)

        scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.listbox.add_css_class("boxed-list")
        scrolled.set_child(self.listbox)
        self.append(scrolled)

        self.refresh()

    def _store_new(self):
        self.cmd.scene("new", "store")
        self.refresh()

    def refresh(self):
        while True:
            row = self.listbox.get_row_at_index(0)
            if row is None:
                break
            self.listbox.remove(row)

        try:
            scenes = self.cmd.get_scene_list()
        except Exception:
            scenes = []

        if not scenes:
            empty = Adw.ActionRow(
                title="No Scenes Stored",
                subtitle="Click 'Store Scene' to capture the current camera and representations.",
            )
            self.listbox.append(empty)
            return

        for key in scenes:
            row = Adw.ActionRow(title=str(key))
            row.set_use_markup(False)
            thumb_widget = self._make_thumbnail(key)
            if thumb_widget is not None:
                row.add_prefix(thumb_widget)

            btn_recall = Gtk.Button(icon_name="media-playback-start-symbolic", tooltip_text=f"Recall {key}")
            btn_recall.add_css_class("flat")
            btn_recall.connect("clicked", lambda _b, k=key: self._recall(k))

            btn_del = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text=f"Delete {key}")
            btn_del.add_css_class("flat")
            btn_del.connect("clicked", lambda _b, k=key: self._delete(k))

            row.add_suffix(btn_recall)
            row.add_suffix(btn_del)
            row.set_activatable_widget(btn_recall)
            self.listbox.append(row)

    def _make_thumbnail(self, key: str):
        try:
            b64 = self.cmd.get_scene_thumbnail(key)
            if not b64:
                return None
            raw = base64.b64decode(b64)
            tex = Gdk.Texture.new_from_bytes(GLib.Bytes.new(raw))
            pic = Gtk.Picture.new_for_paintable(tex)
            pic.set_size_request(56, 42)
            pic.set_content_fit(Gtk.ContentFit.COVER)
            return pic
        except Exception:
            return None

    def _recall(self, key: str):
        self.cmd.scene(key, "recall")
        if self._on_refresh_viewport:
            self._on_refresh_viewport()

    def _delete(self, key: str):
        self.cmd.scene(key, "delete")
        self.refresh()


def show_scene_panel_dialog(parent, cmd, on_refresh_viewport=None):
    """Present Scene Bin in an Adw.Dialog."""
    dlg = Adw.Dialog(title="Scenes", content_width=400, content_height=520)
    tv = Adw.ToolbarView()
    tv.add_top_bar(Adw.HeaderBar())
    tv.set_content(SceneBinWidget(cmd, on_refresh_viewport))
    dlg.set_child(tv)
    dlg.present(parent)
