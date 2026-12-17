# SPDX-License-Identifier: BSD-3-Clause
"""PyMOL Movie Export dialog (MPEG / QuickTime / PNG) using Adw.Dialog."""

import os

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, GLib, Gtk


def show_movie_export_dialog(parent, cmd, fmt="mp4"):
    """Present movie export options and invoke cmd.movie.produce."""
    dlg = Adw.Dialog(title="Export Movie", content_width=420)
    tv = Adw.ToolbarView()
    hb = Adw.HeaderBar()
    hb.set_show_start_title_buttons(False)
    hb.set_show_end_title_buttons(False)

    btn_cancel = Gtk.Button(label="Cancel")
    btn_cancel.connect("clicked", lambda _b: dlg.close())
    btn_export = Gtk.Button(label="Export…")
    btn_export.add_css_class("suggested-action")
    hb.pack_start(btn_cancel)
    hb.pack_end(btn_export)
    tv.add_top_bar(hb)

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    box.set_margin_start(18)
    box.set_margin_end(18)
    box.set_margin_top(16)
    box.set_margin_bottom(18)

    grp = Adw.PreferencesGroup(title="Movie Render Settings")
    spin_w = Adw.SpinRow.new_with_range(160, 4096, 16)
    spin_w.set_title("Width (px)")
    spin_w.set_value(1280)
    spin_h = Adw.SpinRow.new_with_range(120, 4096, 16)
    spin_h.set_title("Height (px)")
    spin_h.set_value(720)
    sw_ray = Adw.SwitchRow(title="Ray-trace frames (slower, publication quality)", active=False)
    for row in (spin_w, spin_h, sw_ray):
        grp.add(row)
    box.append(grp)
    tv.set_content(box)
    dlg.set_child(tv)

    def _on_export(_btn):
        w = int(spin_w.get_value())
        h = int(spin_h.get_value())
        mode = "ray" if sw_ray.get_active() else "draw"
        dlg.close()
        fdlg = Gtk.FileDialog(title="Save Movie", initial_name=f"movie.{fmt}")

        def _done(d, res):
            try:
                gf = d.save_finish(res)
            except GLib.Error:
                return
            path = gf.get_path()
            if path:
                cmd.viewport(w, h)
                cmd.movie.produce(path, mode=mode)
                if hasattr(parent, "show_toast"):
                    parent.show_toast(f"Exported {os.path.basename(path)}")

        fdlg.save(parent, None, _done)

    btn_export.connect("clicked", _on_export)
    dlg.present(parent)
