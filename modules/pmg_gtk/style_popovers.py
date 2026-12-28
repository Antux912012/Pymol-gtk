"""Quick Style, Colorblind-Safe Palettes, Binding-Site Focus, and Measurement popovers."""

import logging

from gi.repository import Gtk

_log = logging.getLogger(__name__)

OKABE_ITO_RGB = (
    ("oi_orange", [0.902, 0.624, 0.000]),
    ("oi_sky", [0.337, 0.706, 0.914]),
    ("oi_green", [0.000, 0.620, 0.451]),
    ("oi_yellow", [0.941, 0.894, 0.259]),
    ("oi_blue", [0.000, 0.447, 0.698]),
    ("oi_vermilion", [0.835, 0.369, 0.000]),
    ("oi_purple", [0.800, 0.475, 0.655]),
    ("oi_grey", [0.600, 0.600, 0.600]),
)


def _apply_okabe_ito_chains(gui, target: str):
    for cname, rgb in OKABE_ITO_RGB:
        gui.cmd.set_color(cname, rgb)
    chains = gui.cmd.get_chains(target) or []
    if chains:
        for idx, chain in enumerate(chains):
            cname = OKABE_ITO_RGB[idx % len(OKABE_ITO_RGB)][0]
            sel = f"({target}) and chain {chain}" if chain.strip() else target
            gui.cmd.color(cname, sel)
    else:
        objs = gui.cmd.get_names("public_objects") or []
        for idx, obj in enumerate(objs):
            cname = OKABE_ITO_RGB[idx % len(OKABE_ITO_RGB)][0]
            gui.cmd.color(cname, obj)
    gui.record_pml(f"# Applied Okabe-Ito colorblind-safe palette to {target}")
    gui.viewport.queue_draw()


def _apply_alphafold_plddt(gui, target: str):
    palette = (
        ("af_vhigh", [0.000, 0.325, 0.839], "b > 90"),
        ("af_conf", [0.396, 0.796, 0.953], "b > 70 and b <= 90"),
        ("af_low", [1.000, 0.859, 0.075], "b > 50 and b <= 70"),
        ("af_vlow", [1.000, 0.490, 0.271], "b <= 50"),
    )
    for cname, rgb, expr in palette:
        gui.cmd.set_color(cname, rgb)
        gui.cmd.color(cname, f"({target}) and ({expr})")
    gui.record_pml(f"# Applied AlphaFold pLDDT coloring to {target}")
    gui.viewport.queue_draw()


def build_style_popover(gui) -> Gtk.Popover:
    pop = Gtk.Popover()
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.set_margin_top(12)
    box.set_margin_bottom(12)
    box.set_margin_start(12)
    box.set_margin_end(12)

    target_lbl = Gtk.Label(label="Representation (selection or all)")
    target_lbl.add_css_class("heading")
    target_lbl.set_xalign(0)
    box.append(target_lbl)

    rep_grid = Gtk.Grid(row_spacing=6, column_spacing=6)
    reps = [
        ("Cartoon", "cartoon"),
        ("Sticks", "sticks"),
        ("Spheres", "spheres"),
        ("Surface", "surface"),
        ("Lines", "lines"),
        ("Ribbon", "ribbon"),
    ]
    for i, (label, rep) in enumerate(reps):
        b = Gtk.Button(label=label)
        b.connect("clicked", lambda _b, r=rep: gui._apply_style_rep(r))
        rep_grid.attach(b, i % 3, i // 3, 1, 1)
    box.append(rep_grid)

    col_lbl = Gtk.Label(label="Coloring & Colorblind-Safe Palettes")
    col_lbl.add_css_class("heading")
    col_lbl.set_xalign(0)
    box.append(col_lbl)

    col_grid = Gtk.Grid(row_spacing=6, column_spacing=6)
    colors = [
        ("Okabe-Ito", lambda t: _apply_okabe_ito_chains(gui, t)),
        ("Viridis B", lambda t: gui.cmd.spectrum("b", "0x440154 0x3b528b 0x21918c 0x5ec962 0xfde725", t)),
        ("Cividis B", lambda t: gui.cmd.spectrum("b", "0x00224e 0x4b566b 0x7c7b78 0xb2a66e 0xfee838", t)),
        ("pLDDT (AF)", lambda t: _apply_alphafold_plddt(gui, t)),
        ("Element", lambda t: gui.cmd.util.cbaw(t)),
        ("Chain (cbc)", lambda t: gui.cmd.util.cbc(t)),
    ]
    for i, (label, fn) in enumerate(colors):
        b = Gtk.Button(label=label)
        b.connect("clicked", lambda _b, f=fn: gui._apply_style_color(f, label_hint=_b.get_label()))
        col_grid.attach(b, i % 3, i // 3, 1, 1)
    box.append(col_grid)

    light_lbl = Gtk.Label(label="Real-Time Lighting & Background")
    light_lbl.add_css_class("heading")
    light_lbl.set_xalign(0)
    box.append(light_lbl)

    light_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    btn_ao = Gtk.Button(label="Modernize AO")
    btn_ao.set_tooltip_text("Enable real-time Ambient Occlusion & FXAA shader lighting")
    btn_ao.connect("clicked", lambda _b: _enable_modern_lighting(gui))
    light_row.append(btn_ao)

    for label, bg in (("Dark", "black"), ("Light", "white"), ("Grey", "grey30")):
        b = Gtk.Button(label=label)
        b.connect("clicked", lambda _b, c=bg: _set_bg(gui, c))
        light_row.append(b)
    box.append(light_row)

    pop.set_child(box)
    return pop


def _enable_modern_lighting(gui):
    gui.push_undo_checkpoint("Modernize lighting")
    try:
        gui.cmd.util.modernize_rendering(1, gui.cmd)
    except Exception as exc:
        _log.warning("modernize_rendering failed: %s", exc, exc_info=True)
    gui.cmd.set("ambient_occlusion_mode", 1)
    gui.record_pml("set ambient_occlusion_mode, 1")
    gui.viewport.queue_draw()
    gui.show_toast("Real-time Ambient Occlusion enabled")


def _set_bg(gui, bg: str):
    gui.cmd.bg_color(bg)
    gui.record_pml(f"bg_color {bg}")
    gui.viewport.queue_draw()


def build_binding_site_popover(gui) -> Gtk.Popover:
    """1-click Ligand Binding-Site Focus (5A pocket, H-bonds, surface) & Distance Measure."""
    pop = Gtk.Popover()
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.set_margin_top(12)
    box.set_margin_bottom(12)
    box.set_margin_start(12)
    box.set_margin_end(12)

    title = Gtk.Label(label="1-Click Binding Site Focus")
    title.add_css_class("heading")
    title.set_xalign(0)
    box.append(title)

    lig_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    lig_row.append(Gtk.Label(label="Target:"))
    entry_target = Gtk.Entry(text="organic", hexpand=True)
    entry_target.set_tooltip_text("Ligand selection (e.g. organic, sele, resn ATP)")
    lig_row.append(entry_target)
    box.append(lig_row)

    rad_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    rad_row.append(Gtk.Label(label="Radius (Å):"))
    spin_rad = Gtk.SpinButton.new_with_range(3.0, 10.0, 0.5)
    spin_rad.set_value(5.0)
    rad_row.append(spin_rad)

    chk_surf = Gtk.CheckButton(label="Pocket Surface", active=True)
    rad_row.append(chk_surf)
    box.append(rad_row)

    btn_inspect = Gtk.Button(label="Inspect Pocket & H-Bonds")
    btn_inspect.add_css_class("suggested-action")
    btn_inspect.connect(
        "clicked",
        lambda _b: _run_inspect_pocket(
            gui, entry_target.get_text().strip() or "organic", spin_rad.get_value(), chk_surf.get_active()
        ),
    )
    box.append(btn_inspect)

    box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

    meas_lbl = Gtk.Label(label="Distance & Interaction Measure")
    meas_lbl.add_css_class("heading")
    meas_lbl.set_xalign(0)
    box.append(meas_lbl)

    meas_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    btn_wiz = Gtk.Button(label="Measure Wizard")
    btn_wiz.connect("clicked", lambda _b: _start_measure_wizard(gui))
    btn_pk = Gtk.Button(label="Dist pk1–pk2")
    btn_pk.connect("clicked", lambda _b: _measure_pk1_pk2(gui))
    btn_clr = Gtk.Button(label="Clear")
    btn_clr.connect("clicked", lambda _b: _clear_measurements(gui))
    meas_row.append(btn_wiz)
    meas_row.append(btn_pk)
    meas_row.append(btn_clr)
    box.append(meas_row)

    pop.set_child(box)
    return pop


def _run_inspect_pocket(gui, lig_sel: str, radius: float, show_surf: bool):
    try:
        count = gui.cmd.count_atoms(lig_sel)
    except Exception:
        count = 0
    if count == 0:
        gui.show_toast(f"No atoms found for '{lig_sel}'")
        return
    gui.push_undo_checkpoint("Inspect pocket")
    gui.cmd.select("pocket_lig", lig_sel)
    gui.cmd.show("sticks", "pocket_lig")
    gui.cmd.util.cbac("pocket_lig")
    gui.cmd.select("pocket_res", f"byres (pocket_lig around {radius:.1f}) and polymer")
    gui.cmd.show("sticks", "pocket_res")
    gui.cmd.util.cbaw("pocket_res")
    gui.cmd.label("pocket_res and name CA", '"%s%s" % (resn, resi)')
    gui.cmd.distance("pocket_hbonds", "pocket_lig", "pocket_res", mode=2, cutoff=3.6)
    gui.cmd.hide("everything", "solvent and not (solvent within 3.5 of pocket_lig)")
    if show_surf:
        gui.cmd.show("surface", "pocket_res")
        gui.cmd.set("transparency", 0.55, "pocket_res")
    gui.cmd.orient("pocket_lig", animate=0.6)
    gui.record_pml(
        f"select pocket_lig, {lig_sel}; show sticks, pocket_lig; "
        f"select pocket_res, byres (pocket_lig around {radius:.1f}) and polymer; "
        f"show sticks, pocket_res; distance pocket_hbonds, pocket_lig, pocket_res, mode=2"
    )
    gui.viewport.queue_draw()
    gui.show_toast(f"Pocket focused ({radius:.1f} Å) + H-bonds")


def _start_measure_wizard(gui):
    gui.cmd.wizard("measurement")
    gui.show_toast("Click 2 atoms for distance, 3 for angle, 4 for dihedral")


def _measure_pk1_pk2(gui):
    try:
        d = gui.cmd.distance(None, "pk1", "pk2")
        gui.record_pml("distance None, pk1, pk2")
        gui.viewport.queue_draw()
        gui.show_toast(f"Distance pk1–pk2: {float(d):.2f} Å")
    except Exception:
        gui.show_toast("Pick two atoms (pk1 & pk2) first")


def _clear_measurements(gui):
    gui.push_undo_checkpoint("Clear measurements")
    gui.cmd.delete("measure*")
    gui.cmd.delete("pocket_hbonds")
    gui.cmd.wizard()
    gui.viewport.queue_draw()
    gui.show_toast("Measurements cleared")
