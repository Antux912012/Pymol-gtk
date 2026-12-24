# SPDX-License-Identifier: BSD-3-Clause
"""Structured Measurements & Contacts Manager dialog for PyMOL-GTK (GNOME HIG)."""

import csv

import gi

gi.require_version("Adw", "1")
gi.require_version("GLib", "2.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, GLib, Gtk


def show_measurements_dialog(gui):
    """Manage distance/polar-contact/salt-bridge measurements with CSV export."""
    dlg = Adw.Dialog(title="Measurements & Contacts", content_width=520, content_height=460)

    tv = Adw.ToolbarView()
    hb = Adw.HeaderBar()
    btn_csv = Gtk.Button(label="Export CSV")
    hb.pack_end(btn_csv)
    tv.add_top_bar(hb)

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    box.set_margin_top(14)
    box.set_margin_bottom(14)
    box.set_margin_start(14)
    box.set_margin_end(14)

    # Quick interaction generators
    gen_grp = Adw.PreferencesGroup(
        title="Quick Contact Analysis",
        description="Creates named measurement objects visible in the 3D viewport.",
    )
    cutoff_row = Adw.SpinRow.new_with_range(2.0, 10.0, 0.2)
    cutoff_row.set_title("Cutoff Distance (Å)")
    cutoff_row.set_value(3.6)
    gen_grp.add(cutoff_row)

    btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    btn_row.set_margin_top(8)
    btn_hb = Gtk.Button(label="Polar / H-Bonds")
    btn_hb.add_css_class("suggested-action")
    btn_sb = Gtk.Button(label="Salt Bridges")
    btn_lig = Gtk.Button(label="Ligand Contacts")
    for b in (btn_hb, btn_sb, btn_lig):
        btn_row.append(b)
    gen_grp.add(btn_row)
    box.append(gen_grp)

    # Active measurement objects list
    list_grp = Adw.PreferencesGroup(title="Active Measurements")
    listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
    listbox.add_css_class("boxed-list")
    list_grp.add(listbox)
    box.append(list_grp)

    sc = Gtk.ScrolledWindow(child=box, vexpand=True, hexpand=True)
    tv.set_content(sc)
    dlg.set_content(tv)

    current_rows = []

    def _get_measurement_names():
        try:
            return gui.cmd.get_names("public_objects", type="object:measurement") or []
        except Exception:
            out = []
            for n in gui.cmd.get_names("public_objects") or []:
                try:
                    if gui.cmd.get_type(n) == "object:measurement":
                        out.append(n)
                except Exception:
                    pass
            return out

    def _rebuild():
        current_rows.clear()
        while (r := listbox.get_row_at_index(0)) is not None:
            listbox.remove(r)
        names = _get_measurement_names()
        if not names:
            listbox.append(Adw.ActionRow(title="No active measurements", subtitle="Use the buttons above to compute contacts."))
            return
        for name in names:
            row = Adw.ActionRow(title=name)
            btn_tog = Gtk.Button(icon_name="view-reveal-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Toggle visibility")
            btn_tog.add_css_class("flat")
            btn_del = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Delete measurement")
            btn_del.add_css_class("flat")

            def _toggle(_b, n=name):
                gui._run_cmd(f"disable {n}" if n in (gui.cmd.get_names("enabled") or []) else f"enable {n}")

            def _delete(_b, n=name):
                gui._run_cmd(f"delete {n}")
                _rebuild()

            btn_tog.connect("clicked", _toggle)
            btn_del.connect("clicked", _delete)
            row.add_suffix(btn_tog)
            row.add_suffix(btn_del)
            listbox.append(row)
            current_rows.append({"name": name, "type": "object:measurement"})

    def _compute(kind: str):
        cut = float(cutoff_row.get_value())
        def _gl():
            c = gui.cmd
            if kind == "hbonds":
                c.delete("hbonds")
                c.distance("hbonds", "polymer", "polymer", cutoff=cut, mode=2)
                c.color("marine", "hbonds")
            elif kind == "salt":
                acidic = "(resn ASP and name OD1+OD2) or (resn GLU and name OE1+OE2)"
                basic = "(resn ARG and name NH1+NH2+NE) or (resn LYS and name NZ) or (resn HIS and name ND1+NE2)"
                c.delete("salt_bridges")
                c.distance("salt_bridges", acidic, basic, cutoff=max(cut, 4.0), mode=0)
                c.color("magenta", "salt_bridges")
            elif kind == "ligand":
                if c.count_atoms("organic") == 0:
                    raise RuntimeError("No organic ligand loaded")
                c.delete("ligand_contacts")
                c.distance("ligand_contacts", "organic", "polymer", cutoff=cut, mode=0)
                c.color("yellow", "ligand_contacts")
        try:
            gui._call_with_opengl_context(_gl)
            gui.viewport.queue_draw()
            gui.show_toast(f"Computed {kind} contacts (≤ {cut:.1f} Å)")
            _rebuild()
        except Exception as exc:
            gui.show_toast(f"Contact error: {exc}")

    def _export_csv(_b):
        if not current_rows:
            gui.show_toast("No measurements to export")
            return
        fd = Gtk.FileDialog(title="Export Measurements CSV", initial_name="pymol_measurements.csv")
        def _done(d, res):
            try:
                f = d.save_finish(res)
                with open(f.get_path(), "w", newline="", encoding="utf-8") as fh:
                    w = csv.DictWriter(fh, fieldnames=["name", "type"])
                    w.writeheader()
                    w.writerows(current_rows)
                gui.show_toast(f"Exported {f.get_basename()}")
            except (GLib.Error, OSError) as exc:
                if not isinstance(exc, GLib.Error):
                    gui.show_toast(f"CSV export failed: {exc}")
        fd.save(gui, None, _done)

    btn_hb.connect("clicked", lambda _b: _compute("hbonds"))
    btn_sb.connect("clicked", lambda _b: _compute("salt"))
    btn_lig.connect("clicked", lambda _b: _compute("ligand"))
    btn_csv.connect("clicked", _export_csv)
    _rebuild()
    dlg.present(gui)
