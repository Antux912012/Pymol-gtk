# SPDX-License-Identifier: BSD-3-Clause
"""PyMOL Builder panel (Chemical, Protein, Nucleic Acid) in Libadwaita/GTK4."""

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")

import pymol
from gi.repository import Adw, Gtk
from pymol import editor


class BuilderPanel(Gtk.Box):
    """Embeddable 3-tab molecular builder panel using pymol.editor & cmd."""

    def __init__(self, cmd, on_refresh_viewport=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.cmd = cmd
        self._on_refresh = on_refresh_viewport
        self.set_margin_start(8)
        self.set_margin_end(8)
        self.set_margin_top(8)
        self.set_margin_bottom(8)

        stack = Adw.ViewStack()
        switcher = Adw.ViewSwitcher(stack=stack, policy=Adw.ViewSwitcherPolicy.NARROW)
        self.append(switcher)

        stack.add_titled_with_icon(self._build_chemical_page(), "chem", "Chemical", "applications-science-symbolic")
        stack.add_titled_with_icon(self._build_protein_page(), "prot", "Protein", "view-list-symbolic")
        stack.add_titled_with_icon(self._build_nucleic_page(), "nuc", "Nucleic", "view-grid-symbolic")
        self.append(stack)

        # Shared Sculpting & Clean footer
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        btn_clean = Gtk.Button(label="Clean", tooltip_text="Energy-minimize picked/active selection")
        btn_clean.add_css_class("suggested-action")
        btn_clean.set_hexpand(True)
        btn_clean.connect("clicked", lambda _b: self._run(lambda: self.cmd.clean("pk1")))

        btn_sculpt = Gtk.ToggleButton(label="Sculpt", tooltip_text="Toggle interactive molecular sculpting")
        btn_sculpt.connect("toggled", self._on_sculpt_toggled)

        btn_del = Gtk.Button(icon_name="edit-delete-symbolic", tooltip_text="Delete picked atom")
        btn_del.add_css_class("destructive-action")
        btn_del.connect("clicked", lambda _b: self._run(lambda: self.cmd.remove_picked()))

        footer.append(btn_clean)
        footer.append(btn_sculpt)
        footer.append(btn_del)
        self.append(footer)

    def _run(self, fn):
        try:
            fn()
        except pymol.IncentiveOnlyException:
            root = self.get_root()
            if hasattr(root, "show_toast"):
                root.show_toast("Requires Incentive PyMOL (use Sculpt for open-source minimization)")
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

    def _make_flow_grid(self, items, on_click):
        scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        flow = Gtk.FlowBox(
            valign=Gtk.Align.START,
            max_children_per_line=4,
            selection_mode=Gtk.SelectionMode.NONE,
            row_spacing=6,
            column_spacing=6,
        )
        for label, payload in items:
            btn = Gtk.Button(label=label)
            btn.connect("clicked", lambda _b, p=payload: on_click(p))
            flow.append(btn)
        scrolled.set_child(flow)
        return scrolled

    def _build_chemical_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        elements = [
            ("C", "C"), ("N", "N"), ("O", "O"), ("S", "S"),
            ("P", "P"), ("F", "F"), ("Cl", "Cl"), ("Br", "Br"),
            ("H", "H"), ("Benzene", "benzene"), ("Cyclohexane", "cyclohexane"), ("Cyclopentane", "cyclopentane"),
        ]

        def _attach(frag):
            if frag in ("C", "N", "O", "S", "P", "F", "Cl", "Br", "H"):
                self._run(lambda: self.cmd.replace(frag, 1, 1))
            else:
                self._run(lambda: editor.attach_fragment("pk1", frag, 1, 0))

        box.append(self._make_flow_grid(elements, _attach))

        # Bond-order & formal charge controls (medicinal chemistry parity)
        chem_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        for lbl, val in [("1x", 1), ("2x", 2), ("3x", 3), ("Ar", 4)]:
            b = Gtk.Button(label=lbl, tooltip_text=f"Set bond order ({lbl})")
            b.connect("clicked", lambda _b, v=val: self._run(lambda: self.cmd.valence(v, "pk1", "pk2")))
            chem_row.append(b)
        for lbl, chg in [("+1", 1), ("0", 0), ("-1", -1)]:
            b = Gtk.Button(label=lbl, tooltip_text=f"Set formal charge ({lbl})")
            b.connect(
                "clicked",
                lambda _b, c=chg: self._run(lambda: (self.cmd.alter("pk1", f"formal_charge={c}"), self.cmd.h_fill())),
            )
            chem_row.append(b)
        box.append(chem_row)
        return box

    def _build_protein_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._ss_mode = 1  # 1=alpha helix, 2=antiparallel beta, 3=parallel beta

        ss_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        combo_ss = Gtk.DropDown.new_from_strings(["Alpha Helix", "Beta Sheet (Anti)", "Beta Sheet (Parallel)"])
        combo_ss.set_hexpand(True)
        combo_ss.connect("notify::selected", lambda d, _p: setattr(self, "_ss_mode", d.get_selected() + 1))
        ss_box.append(combo_ss)
        box.append(ss_box)

        aas = [
            ("Ala", "ala"), ("Arg", "arg"), ("Asn", "asn"), ("Asp", "asp"),
            ("Cys", "cys"), ("Gln", "gln"), ("Glu", "glu"), ("Gly", "gly"),
            ("His", "his"), ("Ile", "ile"), ("Leu", "leu"), ("Lys", "lys"),
            ("Met", "met"), ("Phe", "phe"), ("Pro", "pro"), ("Ser", "ser"),
            ("Thr", "thr"), ("Trp", "trp"), ("Tyr", "tyr"), ("Val", "val"),
        ]

        def _attach_aa(aa):
            self._run(lambda: editor.attach_amino_acid("pk1", aa, ss=self._ss_mode))

        box.append(self._make_flow_grid(aas, _attach_aa))
        return box

    def _build_nucleic_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        nucs = [
            ("dA", "adenine"), ("dC", "cytosine"), ("dG", "guanine"), ("dT", "thymine"),
            ("rA", "r_adenine"), ("rC", "r_cytosine"), ("rG", "r_guanine"), ("rU", "r_uracil"),
        ]
        box.append(
            self._make_flow_grid(
                nucs,
                lambda base: self._run(lambda: editor.attach_fragment("pk1", base, 1, 0)),
            )
        )
        return box
