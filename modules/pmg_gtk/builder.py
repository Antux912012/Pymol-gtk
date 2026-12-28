# SPDX-License-Identifier: BSD-3-Clause
"""PyMOL Builder panel (Chemical, Protein, Nucleic Acid) in Libadwaita/GTK4."""

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")

import pymol
from gi.repository import Adw, Gtk
from pymol import editor


class BuilderPanel(Gtk.Box):
    """Embeddable 3-tab molecular builder panel with 1-to-1 PyMOL cmd parity."""

    def __init__(self, cmd, on_refresh_viewport=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.cmd = cmd
        self._on_refresh = on_refresh_viewport
        self.set_margin_start(8)
        self.set_margin_end(8)
        self.set_margin_top(6)
        self.set_margin_bottom(8)

        stack = Adw.ViewStack()
        switcher = Adw.ViewSwitcher(stack=stack, policy=Adw.ViewSwitcherPolicy.NARROW)
        self.append(switcher)

        stack.add_titled_with_icon(self._build_chemical_page(), "chem", "Chemical", "applications-science-symbolic")
        stack.add_titled_with_icon(self._build_protein_page(), "prot", "Protein", "view-list-symbolic")
        stack.add_titled_with_icon(self._build_nucleic_page(), "nuc", "Nucleic", "view-grid-symbolic")
        self.append(stack)

        # Hydrogen, Stereochemistry & Sculpting toolbar
        h_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        for lbl, tip, fn in [
            ("Fix H", "Fill open valences with hydrogens", lambda: self.cmd.h_fill()),
            ("Add H", "Add hydrogens to pk1", lambda: self.cmd.h_add("pk1")),
            ("Invert", "Invert stereocenter at pk1", lambda: self.cmd.invert()),
            ("Clear", "Delete all objects", lambda: self.cmd.delete("all")),
        ]:
            b = Gtk.Button(label=lbl, tooltip_text=tip)
            b.set_hexpand(True)
            b.connect("clicked", lambda _b, f=fn: self._run(f))
            h_row.append(b)
        self.append(h_row)

        footer = Adw.WrapBox(child_spacing=4, line_spacing=4)
        btn_sculpt = Gtk.ToggleButton(label="Sculpt", tooltip_text="Toggle interactive molecular sculpting")
        btn_sculpt.add_css_class("suggested-action")
        btn_sculpt.set_hexpand(True)
        btn_sculpt.connect("toggled", self._on_sculpt_toggled)

        btn_bumps = Gtk.ToggleButton(label="Bumps", tooltip_text="Show VdW clash bumps")
        btn_bumps.connect(
            "toggled",
            lambda b: self._run(lambda: self.cmd.set("sculpt_vdw_vis_mode", 1 if b.get_active() else 0)),
        )

        btn_clean = Gtk.Button(label="Clean", tooltip_text="Energy-minimize (Incentive PyMOL)")
        btn_clean.connect("clicked", lambda _b: self._run(lambda: self.cmd.clean("pk1")))

        btn_del = Gtk.Button(icon_name="edit-delete-symbolic", tooltip_text="Delete picked atom")
        btn_del.add_css_class("destructive-action")
        btn_del.connect("clicked", lambda _b: self._run(lambda: self.cmd.remove_picked()))

        for w in (btn_sculpt, btn_bumps, btn_clean, btn_del):
            footer.append(w)
        self.append(footer)

    def _run(self, fn):
        try:
            fn()
        except pymol.IncentiveOnlyException:
            root = self.get_root()
            if hasattr(root, "show_toast"):
                root.show_toast("Clean requires Incentive PyMOL (use Sculpt for open-source minimization)")
        except Exception as exc:
            root = self.get_root()
            if hasattr(root, "show_toast"):
                root.show_toast(f"Builder: {exc}")
        if self._on_refresh:
            self._on_refresh()

    def _on_sculpt_toggled(self, btn):
        if btn.get_active():
            self._run(lambda: self.cmd.sculpt_activate("all"))
        else:
            self._run(lambda: self.cmd.sculpt_deactivate("all"))

    def _make_flow_grid(self, items, on_click, cols=4):
        scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        flow = Gtk.FlowBox(
            valign=Gtk.Align.START,
            min_children_per_line=min(3, cols),
            max_children_per_line=cols,
            homogeneous=True,
            selection_mode=Gtk.SelectionMode.NONE,
            row_spacing=4,
            column_spacing=4,
        )
        for label, payload in items:
            btn = Gtk.Button(label=label)
            btn.connect("clicked", lambda _b, p=payload: on_click(p))
            flow.append(btn)
        scrolled.set_child(flow)
        return scrolled

    def _set_bond_order(self, order: int):
        def _do():
            self.cmd.unbond("pk1", "pk2")
            self.cmd.bond("pk1", "pk2", order=order)
            self.cmd.h_fill()
        self._run(_do)

    def _build_chemical_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        elements = [
            ("C", "C"), ("N", "N"), ("O", "O"), ("S", "S"),
            ("P", "P"), ("F", "F"), ("Cl", "Cl"), ("Br", "Br"),
            ("I", "I"), ("H", "H"), ("-CF3", "trifluoromethane"), ("-OMe", "methanol"),
            ("Benz", "benzene"), ("Cy6", "cyclohexane"), ("Cy5", "cyclopentane"), ("Cy3", "cyclopropane"),
            ("Cy4", "cyclobutane"), ("Cy7", "cycloheptane"), ("Aro5", "cyclopentadiene"), ("Ind", "indane"),
        ]

        _elem_geom = {
            "C": (4, 4), "N": (4, 3), "O": (4, 2), "S": (4, 2), "P": (4, 3),
            "F": (1, 1), "Cl": (1, 1), "Br": (1, 1), "I": (1, 1), "H": (1, 1),
        }

        def _attach(frag):
            if frag in _elem_geom:
                geom, val = _elem_geom[frag]
                self._run(lambda: self.cmd.replace(frag, geom, val))
            else:
                self._run(lambda: editor.attach_fragment("pk1", frag, 1, 0))

        box.append(self._make_flow_grid(elements, _attach, cols=4))

        chem_row = Adw.WrapBox(child_spacing=4, line_spacing=4)
        for lbl, val in [("1x", 1), ("2x", 2), ("3x", 3), ("Ar", 4)]:
            b = Gtk.Button(label=lbl, tooltip_text=f"Set bond order ({lbl})")
            b.set_hexpand(True)
            b.connect("clicked", lambda _b, v=val: self._set_bond_order(v))
            chem_row.append(b)
        for lbl, chg in [("+1", 1), ("0", 0), ("-1", -1)]:
            b = Gtk.Button(label=lbl, tooltip_text=f"Set formal charge ({lbl})")
            b.set_hexpand(True)
            b.connect(
                "clicked",
                lambda _b, c=chg: self._run(lambda: (self.cmd.alter("pk1", f"formal_charge={c}"), self.cmd.h_fill())),
            )
            chem_row.append(b)
        box.append(chem_row)
        return box

    def _build_protein_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._ss_mode = 1

        combo_ss = Gtk.DropDown.new_from_strings(["Alpha Helix", "Beta Sheet (Anti)", "Beta Sheet (Parallel)"])
        combo_ss.connect("notify::selected", lambda d, _p: setattr(self, "_ss_mode", d.get_selected() + 1))
        box.append(combo_ss)

        aas = [
            ("Ala", "ala"), ("Arg", "arg"), ("Asn", "asn"), ("Asp", "asp"),
            ("Cys", "cys"), ("Gln", "gln"), ("Glu", "glu"), ("Gly", "gly"),
            ("His", "his"), ("Ile", "ile"), ("Leu", "leu"), ("Lys", "lys"),
            ("Met", "met"), ("Phe", "phe"), ("Pro", "pro"), ("Ser", "ser"),
            ("Thr", "thr"), ("Trp", "trp"), ("Tyr", "tyr"), ("Val", "val"),
            ("Ace", "ace"), ("NMe", "nme"), ("NHH", "nhh"),
        ]

        def _attach_aa(aa):
            self._run(lambda: editor.attach_amino_acid("pk1", aa, ss=self._ss_mode))

        box.append(self._make_flow_grid(aas, _attach_aa, cols=4))
        return box

    def _build_nucleic_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._nuc_form = "B"
        self._nuc_dbl = 0

        opt_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        dd_form = Gtk.DropDown.new_from_strings(["B-Form", "A-Form"])
        dd_form.set_hexpand(True)
        dd_form.connect("notify::selected", lambda d, _p: setattr(self, "_nuc_form", "B" if d.get_selected() == 0 else "A"))

        dd_helix = Gtk.DropDown.new_from_strings(["Single Helix", "Double Helix"])
        dd_helix.set_hexpand(True)
        dd_helix.connect("notify::selected", lambda d, _p: setattr(self, "_nuc_dbl", d.get_selected()))

        opt_row.append(dd_form)
        opt_row.append(dd_helix)
        box.append(opt_row)

        nucs = [
            ("dA", ("atp", "DNA")), ("dC", ("ctp", "DNA")), ("dG", ("gtp", "DNA")), ("dT", ("ttp", "DNA")),
            ("rA", ("atp", "RNA")), ("rC", ("ctp", "RNA")), ("rG", ("gtp", "RNA")), ("rU", ("utp", "RNA")),
        ]
        box.append(
            self._make_flow_grid(
                nucs,
                lambda pair: self._run(
                    lambda: editor.attach_nuc_acid(
                        "pk1", pair[0], pair[1], form=self._nuc_form, dbl_helix=bool(self._nuc_dbl)
                    )
                ),
                cols=4,
            )
        )
        return box
