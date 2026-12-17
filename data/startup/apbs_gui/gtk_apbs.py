# SPDX-License-Identifier: BSD-3-Clause
"""Libadwaita / GTK4 frontend for PyMOL APBS Electrostatics plugin."""

import threading

import gi

gi.require_version("Adw", "1")
gi.require_version("GLib", "2.0")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, GLib, Gtk
from pymol import cmd, gui

from . import creating, electrostatics


def show_apbs_dialog(_self=None):
    """Present APBS Electrostatics workflow in an Adw.Dialog."""
    parent = gui.get_gtkwindow()
    dlg = Adw.Dialog(title="APBS Electrostatics", content_width=460)

    tv = Adw.ToolbarView()
    hb = Adw.HeaderBar()
    hb.set_show_start_title_buttons(False)
    hb.set_show_end_title_buttons(False)

    btn_close = Gtk.Button(label="Close")
    btn_close.connect("clicked", lambda _b: dlg.close())
    btn_run = Gtk.Button(label="Run APBS")
    btn_run.add_css_class("suggested-action")
    hb.pack_start(btn_close)
    hb.pack_end(btn_run)
    tv.add_top_bar(hb)

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    box.set_margin_start(18)
    box.set_margin_end(18)
    box.set_margin_top(14)
    box.set_margin_bottom(18)

    choices = cmd.get_names("public_objects") + cmd.get_names("selections")
    if not choices:
        choices = ["all"]

    grp_prep = Adw.PreferencesGroup(title="Input &amp; Preparation")
    combo_sel = Adw.ComboRow(title="Selection", model=Gtk.StringList.new(choices))
    methods = ["pdb2pqr", "pymol (assigned charges)"]
    combo_method = Adw.ComboRow(title="Prepare Method", model=Gtk.StringList.new(methods))
    sw_prep = Adw.SwitchRow(title="Prepare molecule (PQR)", active=True)
    for row in (combo_sel, combo_method, sw_prep):
        grp_prep.add(row)
    box.append(grp_prep)

    grp_vis = Adw.PreferencesGroup(title="Electrostatic Surface Visualization")
    sw_apbs = Adw.SwitchRow(title="Run APBS calculation", active=True)
    sw_surf = Adw.SwitchRow(title="Display molecular surface", active=True)
    spin_range = Adw.SpinRow.new_with_range(1.0, 50.0, 1.0)
    spin_range.set_title("Potential Range (+/- kT/e)")
    spin_range.set_value(5.0)
    for row in (sw_apbs, sw_surf, spin_range):
        grp_vis.add(row)
    box.append(grp_vis)

    status_lbl = Gtk.Label(label="", xalign=0, wrap=True)
    status_lbl.add_css_class("dim-label")
    box.append(status_lbl)

    tv.set_content(box)
    dlg.set_child(tv)

    def _on_run(_btn):
        sel = choices[combo_sel.get_selected()]
        use_pdb2pqr = combo_method.get_selected() == 0
        do_prep = sw_prep.get_active()
        do_apbs = sw_apbs.get_active()
        do_surf = sw_surf.get_active()
        pot_range = float(spin_range.get_value())

        btn_run.set_sensitive(False)
        status_lbl.set_text("Running APBS pipeline…")

        def _worker():
            err_msg = None
            try:
                target = sel
                if do_prep:
                    pqr_name = cmd.get_unused_name(f"{sel}_pqr")
                    if use_pdb2pqr:
                        creating.pdb2pqr_cli(pqr_name, sel, _self=cmd)
                    else:
                        creating.prep_mol(pqr_name, sel, _self=cmd)
                    target = pqr_name
                if do_apbs:
                    map_name = cmd.get_unused_name(f"{target}_map")
                    electrostatics.run_apbs(map_name, target, _self=cmd)
                    if do_surf:
                        ramp_name = cmd.get_unused_name(f"{target}_ramp")
                        cmd.ramp_new(
                            ramp_name,
                            map_name,
                            [-pot_range, 0.0, pot_range],
                            ["red", "white", "blue"],
                        )
                        cmd.set("surface_color", ramp_name, target)
                        cmd.show("surface", target)
            except BaseException as exc:
                err_msg = str(exc)

            def _done():
                btn_run.set_sensitive(True)
                if err_msg:
                    status_lbl.set_text(f"Error: {err_msg}")
                else:
                    status_lbl.set_text("APBS pipeline complete.")
                    if parent and hasattr(parent, "viewport"):
                        parent.viewport.queue_draw()
                return GLib.SOURCE_REMOVE

            GLib.idle_add(_done)

        threading.Thread(target=_worker, daemon=True).start()

    btn_run.connect("clicked", _on_run)
    dlg.present(parent)
