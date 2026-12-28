# SPDX-License-Identifier: BSD-3-Clause
"""PyMOL Movie Export dialog (MPEG / QuickTime / GIF / PNG) using Adw.Dialog."""

import os
import shutil

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, GLib, Gtk


def show_movie_export_dialog(parent, cmd, fmt="mp4"):
    """Present movie export options and invoke cmd.movie.produce."""
    dlg = Adw.Dialog(title="Export Movie", content_width=440)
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

    grp = Adw.PreferencesGroup(title="Movie Render & Encoder Settings")
    formats = ["mp4", "mpg", "mov", "gif", "webm"]
    combo_fmt = Adw.ComboRow(title="Format", model=Gtk.StringList.new(formats))
    if fmt in formats:
        combo_fmt.set_selected(formats.index(fmt))

    encoders = [e for e in ("ffmpeg", "convert") if shutil.which(e)]
    if not encoders:
        encoders = ["png_frames (mpng)"]
    combo_enc = Adw.ComboRow(title="Encoder", model=Gtk.StringList.new(encoders))

    presets = ["1280x720 (720p)", "1920x1080 (1080p)", "854x480 (480p)"]
    combo_res = Adw.ComboRow(title="Resolution Preset", model=Gtk.StringList.new(presets))

    spin_w = Adw.SpinRow.new_with_range(160, 4096, 16)
    spin_w.set_title("Width (px)")
    spin_w.set_value(1280)
    spin_h = Adw.SpinRow.new_with_range(120, 4096, 16)
    spin_h.set_title("Height (px)")
    spin_h.set_value(720)

    def _on_res_preset(row, _p):
        idx = row.get_selected()
        w, h = [(1280, 720), (1920, 1080), (854, 480)][idx]
        spin_w.set_value(w)
        spin_h.set_value(h)

    combo_res.connect("notify::selected", _on_res_preset)

    spin_qual = Adw.SpinRow.new_with_range(1, 100, 5)
    spin_qual.set_title("Quality (%)")
    spin_qual.set_value(90)
    sw_ray = Adw.SwitchRow(title="Ray-trace frames (slower, publication quality)", active=False)

    for row in (combo_fmt, combo_enc, combo_res, spin_w, spin_h, spin_qual, sw_ray):
        grp.add(row)
    box.append(grp)
    tv.set_content(box)
    dlg.set_child(tv)

    def _on_export(_btn):
        sel_fmt = formats[combo_fmt.get_selected()]
        sel_enc = encoders[combo_enc.get_selected()]
        w = int(spin_w.get_value())
        h = int(spin_h.get_value())
        qual = int(spin_qual.get_value())
        mode = "ray" if sw_ray.get_active() else "draw"
        dlg.close()
        fdlg = Gtk.FileDialog(title="Save Movie", initial_name=f"movie.{sel_fmt}")

        def _done(d, res):
            try:
                gf = d.save_finish(res)
            except GLib.Error:
                return
            path = gf.get_path()
            if path:
                try:
                    if sel_enc.startswith("png_frames"):
                        prefix = os.path.splitext(path)[0] + "_"
                        cmd.mpng(prefix, width=w, height=h)
                        if hasattr(parent, "show_toast"):
                            parent.show_toast(f"Movie export started… ({os.path.basename(path)})")
                    else:
                        cmd.movie.produce(
                            path,
                            mode=mode,
                            encoder=sel_enc,
                            width=w,
                            height=h,
                            quality=qual,
                            modal=-1 if mode == "ray" else 1,
                        )
                        if hasattr(parent, "show_toast"):
                            parent.show_toast(f"Movie export started… ({os.path.basename(path)})")
                except Exception as exc:
                    if hasattr(parent, "show_toast"):
                        parent.show_toast(f"Movie export failed: {exc}")

        fdlg.save(parent, None, _done)

    btn_export.connect("clicked", _on_export)
    dlg.present(parent)
