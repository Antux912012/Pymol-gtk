# SPDX-License-Identifier: BSD-3-Clause
"""Clean-room scientific workflow tools for PyMOL-GTK.

Implements high-demand structural biology and medicinal chemistry workflows
using Open-Source PyMOL's `cmd` API and published public-domain scientific
parameters (e.g., Kyte-Doolittle 1982 hydropathy scale, IUPAC atomic weights).
"""

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gtk

# Kyte & Doolittle (1982) J. Mol. Biol. 157:105-132 hydropathy index
_KYTE_DOOLITTLE = {
    "ILE": 4.5, "VAL": 4.2, "LEU": 3.8, "PHE": 2.8, "CYS": 2.5,
    "MET": 1.9, "ALA": 1.8, "GLY": -0.4, "THR": -0.7, "SER": -0.8,
    "TRP": -0.9, "TYR": -1.3, "PRO": -1.6, "HIS": -3.2, "GLU": -3.5,
    "GLN": -3.5, "ASP": -3.5, "ASN": -3.5, "LYS": -3.9, "ARG": -4.5,
}

# Standard atomic weights (g/mol) for quick composition-based MW estimation
_ATOMIC_WEIGHTS = {
    "H": 1.008, "C": 12.011, "N": 14.007, "O": 15.999, "S": 32.06,
    "P": 30.974, "F": 18.998, "CL": 35.45, "BR": 79.904, "I": 126.904,
    "FE": 55.845, "MG": 24.305, "ZN": 65.38, "CA": 40.078, "NA": 22.990,
    "K": 39.098, "MN": 54.938, "CU": 63.546, "SE": 78.971,
}


def apply_publication_preset(gui):
    """Configure crisp white-background, fancy-helix publication rendering."""
    def _do():
        c = gui.cmd
        c.bg_color("white")
        c.set("cartoon_fancy_helices", 1)
        c.set("cartoon_smooth_loops", 1)
        c.set("stick_radius", 0.18)
        c.set("valence", 0)
        c.set("antialias", 2)
        c.set("ray_shadows", 0)
        c.set("ambient", 0.35)
    gui._call_with_opengl_context(_do)
    gui.viewport.queue_draw()
    gui.show_toast("Applied Publication Figure preset")


def apply_hydrophobicity_surface(gui):
    """Color polymer surface by Kyte-Doolittle (1982) hydropathy index."""
    def _do():
        c = gui.cmd
        c.show("surface", "polymer")
        c.alter("polymer", "b=_kd.get(resn.upper(), 0.0)", space={"_kd": _KYTE_DOOLITTLE})
        c.spectrum("b", "cyan_white_orange", "polymer", minimum=-4.5, maximum=4.5)
    gui._call_with_opengl_context(_do)
    gui.viewport.queue_draw()
    gui.show_toast("Applied Kyte-Doolittle hydrophobicity surface")


def apply_charge_polarity_coloring(gui):
    """Color protein residues by formal charge/polarity (Arg/Lys blue, Asp/Glu red)."""
    def _do():
        c = gui.cmd
        c.color("grey70", "polymer")
        c.color("marine", "resn ARG+LYS+HIS")
        c.color("firebrick", "resn ASP+GLU")
        c.color("gold", "resn SER+THR+ASN+GLN+TYR+CYS")
    gui._call_with_opengl_context(_do)
    gui.viewport.queue_draw()
    gui.show_toast("Applied Formal Charge & Polarity coloring")


def apply_bfactor_putty(gui):
    """Visualize crystallographic B-factor / flexibility via cartoon putty heatmap."""
    def _do():
        c = gui.cmd
        c.show("cartoon", "polymer")
        c.cartoon("putty", "polymer")
        c.spectrum("b", "blue_white_red", "polymer")
    gui._call_with_opengl_context(_do)
    gui.viewport.queue_draw()
    gui.show_toast("Applied B-Factor putty heatmap")


def find_salt_bridges(gui):
    """Detect and display ionic salt bridges (<= 4.0 A) and polar contacts."""
    def _do():
        c = gui.cmd
        acidic = "(resn ASP and name OD1+OD2) or (resn GLU and name OE1+OE2)"
        basic = "(resn ARG and name NH1+NH2+NE) or (resn LYS and name NZ) or (resn HIS and name ND1+NE2)"
        try:
            c.delete("salt_bridges")
        except Exception:
            pass
        c.distance("salt_bridges", acidic, basic, cutoff=4.0, mode=0)
        c.color("magenta", "salt_bridges")
        c.set("dash_width", 2.5, "salt_bridges")
    gui._call_with_opengl_context(_do)
    gui.viewport.queue_draw()
    gui.show_toast("Computed ionic salt bridges (<= 4.0 A)")


def strip_solvent_and_buffer(gui):
    """Remove crystallographic waters and common crystallization buffer ions/solvents."""
    gui._run_cmd("remove solvent; remove resn NA+CL+K+SO4+PO4+GOL+EDO+DMS")
    gui.show_toast("Removed solvent & common buffer molecules")


def show_structure_metrics(gui):
    """Compute and display atom/residue/chain counts, estimated MW, and bounding box."""
    c = gui.cmd
    objs = c.get_names("public_objects") or []
    if not objs:
        gui.show_toast("No structure loaded")
        return
    n_atoms = c.count_atoms("all")
    n_poly = c.count_atoms("polymer")
    n_lig = c.count_atoms("organic")
    n_solv = c.count_atoms("solvent")
    chains = set()
    mw = 0.0
    elems = []
    c.iterate("all", "elems.append((elem, chain))", space={"elems": elems})
    for el, ch in elems:
        if ch:
            chains.add(ch)
        mw += _ATOMIC_WEIGHTS.get((el or "").upper(), 12.011)
    try:
        (x0, y0, z0), (x1, y1, z1) = c.get_extent("all")
        dims = f"{x1 - x0:.1f} x {y1 - y0:.1f} x {z1 - z0:.1f} A"
    except Exception:
        dims = "N/A"

    body = (
        f"Objects: {', '.join(objs)}\n"
        f"Chains: {', '.join(sorted(chains)) or 'None'}\n"
        f"Total Atoms: {n_atoms:,} (Polymer: {n_poly:,}, Ligand: {n_lig:,}, Solvent: {n_solv:,})\n"
        f"Estimated Mass: {mw / 1000.0:.2f} kDa ({mw:,.1f} Da)\n"
        f"Bounding Box: {dims}"
    )
    dlg = Adw.AlertDialog(heading="Structure Metrics", body=body)
    dlg.add_response("ok", "Close")
    dlg.present(gui)


def build_science_tools_popover(gui) -> Gtk.Popover:
    """Build a popover containing clean-room scientific analysis & figure tools."""
    pop = Gtk.Popover()
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    box.set_margin_top(8)
    box.set_margin_bottom(8)
    box.set_margin_start(8)
    box.set_margin_end(8)

    header = Gtk.Label(label="Scientific Tools", xalign=0)
    header.add_css_class("heading")
    box.append(header)

    actions = [
        ("Publication Figure Preset", lambda: apply_publication_preset(gui)),
        ("Hydrophobicity Surface (Kyte-Doolittle)", lambda: apply_hydrophobicity_surface(gui)),
        ("Formal Charge & Polarity Coloring", lambda: apply_charge_polarity_coloring(gui)),
        ("B-Factor Flexibility Putty", lambda: apply_bfactor_putty(gui)),
        ("Find Ionic Salt Bridges (<= 4.0 A)", lambda: find_salt_bridges(gui)),
        ("Strip Solvent & Buffer Ions", lambda: strip_solvent_and_buffer(gui)),
        ("Structure Metrics & Mass…", lambda: show_structure_metrics(gui)),
    ]
    for label, cb in actions:
        btn = Gtk.Button(label=label)
        btn.add_css_class("flat")
        btn.get_child().set_xalign(0.0)
        btn.connect("clicked", lambda _b, fn=cb: (pop.popdown(), fn()))
        box.append(btn)

    pop.set_child(box)
    return pop
