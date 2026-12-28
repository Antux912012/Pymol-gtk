# SPDX-License-Identifier: BSD-3-Clause
"""PyMOLish-Studio feature parity implemented natively in GTK4 / Libadwaita.

Follows GNOME HIG using Adw.Window, Adw.ToolbarView, Adw.PreferencesGroup,
Cairo DrawingArea for 2D ligand interaction diagrams, and standard library
networking/compression for AlphaFold DB and packed `.psex` sessions.
"""

import csv
import gzip
import math
import os
import re
import tempfile
import threading
import urllib.error
import urllib.request

import gi

gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gdk, GLib, Gtk

from .science_tools import _ATOMIC_WEIGHTS

# ---------------------------------------------------------------------------
# Color Palettes (11 palettes inspired by pymolish-studio)
# ---------------------------------------------------------------------------
PALETTES = {
    "Pastel": [
        [0.65, 0.81, 0.89], [0.99, 0.75, 0.44], [0.70, 0.87, 0.54],
        [0.98, 0.60, 0.60], [0.79, 0.70, 0.84], [1.00, 0.93, 0.60],
    ],
    "Neon": [
        [0.00, 0.95, 1.00], [1.00, 0.18, 0.68], [0.45, 1.00, 0.25],
        [1.00, 0.84, 0.00], [0.68, 0.32, 1.00], [1.00, 0.42, 0.15],
    ],
    "Ocean": [
        [0.03, 0.25, 0.47], [0.05, 0.46, 0.64], [0.16, 0.66, 0.75],
        [0.44, 0.80, 0.84], [0.71, 0.91, 0.89],
    ],
    "Forest": [
        [0.11, 0.26, 0.19], [0.18, 0.42, 0.31], [0.25, 0.57, 0.42],
        [0.45, 0.71, 0.48], [0.72, 0.85, 0.62],
    ],
    "Sunset": [
        [0.37, 0.13, 0.33], [0.71, 0.20, 0.34], [0.91, 0.39, 0.27],
        [0.98, 0.63, 0.24], [0.99, 0.86, 0.45],
    ],
    "Nordic": [
        [0.53, 0.75, 0.82], [0.51, 0.63, 0.76], [0.37, 0.51, 0.67],
        [0.64, 0.75, 0.55], [0.92, 0.80, 0.55], [0.75, 0.38, 0.42],
    ],
    "Okabe-Ito": [
        [0.902, 0.624, 0.000], [0.337, 0.706, 0.914], [0.000, 0.620, 0.451],
        [0.941, 0.894, 0.259], [0.000, 0.447, 0.698], [0.835, 0.369, 0.000],
        [0.800, 0.475, 0.655],
    ],
}

BACKGROUNDS = {
    "Night": [0.04, 0.06, 0.13],
    "Black": [0.00, 0.00, 0.00],
    "Slate": [0.16, 0.19, 0.24],
    "Paper": [0.97, 0.96, 0.93],
    "White": [1.00, 1.00, 1.00],
}

# Crystallization buffer / additive residue names (excludes catalytic/structural metals)
ADDITIVES_SEL = "resn SO4+PO4+GOL+EDO+DMS+PEG+ACT+CIT+TRS+FMT+BME+NA+CL+K"
METALS_SEL = "resn MG+ZN+CA+MN+FE+CU"


def _run_gl(gui, fn, toast_msg: str = ""):
    gui._call_with_opengl_context(fn)
    gui.viewport.queue_draw()
    if toast_msg:
        gui.show_toast(toast_msg)


def _target_sel(gui) -> str:
    try:
        names = gui.cmd.get_names("selections") or []
        if "sele" in names and gui.cmd.count_atoms("sele") > 0:
            return "sele"
    except Exception:
        pass
    return "all"


def apply_palette(gui, palette_name: str):
    """Color chains (or objects) using a named pymolish-studio palette."""
    colors = PALETTES.get(palette_name)
    if not colors:
        return

    def _do():
        c = gui.cmd
        target = _target_sel(gui)
        registered = []
        for idx, rgb in enumerate(colors):
            cname = f"pmg_pal_{palette_name.lower().replace('-', '_')}_{idx}"
            c.set_color(cname, rgb)
            registered.append(cname)
        chains = c.get_chains(target) or []
        if chains:
            for idx, ch in enumerate(chains):
                sel = f"({target}) and chain {ch}" if ch.strip() else target
                c.color(registered[idx % len(registered)], sel)
        else:
            for idx, obj in enumerate(c.get_names("public_objects") or []):
                c.color(registered[idx % len(registered)], obj)

    gui.push_undo_checkpoint(f"Palette {palette_name}")
    _run_gl(gui, _do, f"Applied {palette_name} palette")


def apply_background(gui, bg_name: str):
    """Apply a named viewport background preset."""
    rgb = BACKGROUNDS.get(bg_name)
    if rgb is None:
        return

    def _do():
        gui.cmd.set_color("pmg_bg_preset", rgb)
        gui.cmd.bg_color("pmg_bg_preset")

    gui.push_undo_checkpoint(f"Background {bg_name}")
    _run_gl(gui, _do, f"Background: {bg_name}")


def apply_figure_preset(gui, preset_id: str):
    """Apply signature figure presets inspired by pymolish-studio."""
    def _safe_set(c, key, val):
        try:
            c.set(key, val)
        except Exception:
            pass

    def _do():
        c = gui.cmd
        target = _target_sel(gui)
        if preset_id == "contour_cartoon":
            c.hide("everything", target)
            c.show("cartoon", f"({target}) and polymer")
            _safe_set(c, "cartoon_fancy_helices", 1)
            _safe_set(c, "cartoon_smooth_loops", 1)
            _safe_set(c, "cartoon_outline", 0.12)
            _safe_set(c, "ray_trace_mode", 1)
            _safe_set(c, "ambient", 0.45)
            _safe_set(c, "spec_reflect", 0.15)
        elif preset_id == "balls_in_glass":
            c.hide("everything", target)
            c.show("sticks", target)
            c.show("spheres", target)
            _safe_set(c, "stick_radius", 0.12)
            _safe_set(c, "sphere_scale", 0.28)
            c.show("surface", f"({target}) and polymer")
            _safe_set(c, "transparency", 0.72)
            _safe_set(c, "surface_quality", 1)
            _safe_set(c, "spec_reflect", 0.9)
            _safe_set(c, "shininess", 60)
        elif preset_id == "neon_glow":
            c.set_color("pmg_night", BACKGROUNDS["Night"])
            c.bg_color("pmg_night")
            c.hide("everything", target)
            c.show("cartoon", f"({target}) and polymer")
            c.show("sticks", f"({target}) and organic")
            _safe_set(c, "ambient", 0.85)
            _safe_set(c, "direct", 0.35)
            _safe_set(c, "spec_reflect", 0.8)
            _safe_set(c, "depth_cue", 1)
            _safe_set(c, "fog_start", 0.4)
            _safe_set(c, "cartoon_fancy_helices", 1)
        elif preset_id == "frosted_surface":
            c.hide("everything", target)
            c.show("surface", f"({target}) and polymer")
            _safe_set(c, "transparency", 0.35)
            _safe_set(c, "spec_reflect", 0.15)
            _safe_set(c, "shininess", 8)
            _safe_set(c, "ambient", 0.55)
        elif preset_id == "clay_matte":
            c.hide("everything", target)
            c.show("cartoon", f"({target}) and polymer")
            c.show("surface", f"({target}) and polymer")
            _safe_set(c, "transparency", 0.0)
            _safe_set(c, "spec_reflect", 0.0)
            _safe_set(c, "shininess", 0)
            _safe_set(c, "ambient", 0.65)
            _safe_set(c, "ray_shadows", 1)
        elif preset_id == "ball_and_stick":
            c.hide("everything", target)
            c.show("sticks", target)
            c.show("spheres", target)
            _safe_set(c, "stick_radius", 0.12)
            _safe_set(c, "sphere_scale", 0.25)
            _safe_set(c, "valence", 1)
        elif preset_id == "crystal_mesh":
            c.hide("everything", target)
            c.show("cartoon", f"({target}) and polymer")
            c.show("mesh", f"({target}) and polymer")
            _safe_set(c, "mesh_width", 0.5)
            _safe_set(c, "cartoon_fancy_helices", 1)
        elif preset_id == "reset_look":
            _safe_set(c, "transparency", 0.0)
            _safe_set(c, "cartoon_outline", 0.0)
            _safe_set(c, "ray_trace_mode", 0)
            _safe_set(c, "ambient", 0.14)
            _safe_set(c, "direct", 0.45)
            _safe_set(c, "spec_reflect", 0.5)
            _safe_set(c, "shininess", 40)

    gui.push_undo_checkpoint(f"Preset {preset_id}")
    _run_gl(gui, _do, f"Applied preset: {preset_id.replace('_', ' ').title()}")


# ---------------------------------------------------------------------------
# Packed Sessions (.psex) — gzip-compressed .pse
# ---------------------------------------------------------------------------
def save_psex(gui, dest_path: str):
    """Save a gzip-compressed PyMOL session (`.psex`)."""
    if not dest_path.endswith(".psex"):
        dest_path += ".psex"
    fd, tmp_pse = tempfile.mkstemp(suffix=".pse")
    os.close(fd)
    try:
        gui._call_with_opengl_context(lambda: gui.cmd.save(tmp_pse))
        with open(tmp_pse, "rb") as src, gzip.open(dest_path, "wb", compresslevel=6) as dst:
            while chunk := src.read(1024 * 1024):
                dst.write(chunk)
        sz_mb = os.path.getsize(dest_path) / (1024 * 1024)
        gui.show_toast(f"Saved packed session ({sz_mb:.2f} MB)")
    except Exception as exc:
        gui.show_toast(f"Failed to save .psex: {exc}")
    finally:
        if os.path.exists(tmp_pse):
            os.remove(tmp_pse)


def load_psex(gui, src_path: str):
    """Load a gzip-compressed PyMOL session (`.psex`)."""
    fd, tmp_pse = tempfile.mkstemp(suffix=".pse")
    os.close(fd)
    try:
        with gzip.open(src_path, "rb") as src, open(tmp_pse, "wb") as dst:
            while chunk := src.read(1024 * 1024):
                dst.write(chunk)
        gui._call_with_opengl_context(lambda: gui.cmd.load(tmp_pse))
        gui.viewport.queue_draw()
        gui.show_toast(f"Loaded packed session: {os.path.basename(src_path)}")
    except Exception as exc:
        gui.show_toast(f"Failed to load .psex: {exc}")
    finally:
        if os.path.exists(tmp_pse):
            os.remove(tmp_pse)


# ---------------------------------------------------------------------------
# AlphaFold DB Fetch Dialog (by UniProt Accession)
# ---------------------------------------------------------------------------
def show_alphafold_dialog(gui):
    """Open GNOME HIG dialog to fetch an AlphaFold model by UniProt accession."""
    win = Adw.Window(title="Fetch AlphaFold Model", transient_for=gui, modal=True)
    win.set_default_size(420, 260)

    tv = Adw.ToolbarView()
    hb = Adw.HeaderBar()
    btn_fetch = Gtk.Button(label="Fetch")
    btn_fetch.add_css_class("suggested-action")
    hb.pack_end(btn_fetch)
    tv.add_top_bar(hb)

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    box.set_margin_top(18)
    box.set_margin_bottom(18)
    box.set_margin_start(18)
    box.set_margin_end(18)

    group = Adw.PreferencesGroup(
        title="AlphaFold Protein Structure Database",
        description="Downloads the predicted model (mmCIF/PDB) and applies pLDDT confidence coloring.",
    )
    entry_row = Adw.EntryRow(title="UniProt Accession (e.g. P04637)")
    group.add(entry_row)

    switch_plddt = Adw.SwitchRow(title="Color by pLDDT confidence", active=True)
    group.add(switch_plddt)
    box.append(group)

    status_lbl = Gtk.Label(label="", wrap=True)
    status_lbl.add_css_class("dim-label")
    box.append(status_lbl)

    tv.set_content(box)
    win.set_content(tv)

    def _start_fetch(*_args):
        acc = entry_row.get_text().strip().upper()
        if not re.fullmatch(r"[A-Z0-9_-]{3,20}", acc):
            status_lbl.set_text("Enter a valid UniProt accession ID (letters, digits, _, -).")
            return
        btn_fetch.set_sensitive(False)
        status_lbl.set_text(f"Resolving AlphaFold model for {acc}…")

        def _worker():
            import json
            url = f"https://alphafold.ebi.ac.uk/files/AF-{acc}-F1-model_v4.pdb"
            try:
                api_req = urllib.request.Request(
                    f"https://alphafold.ebi.ac.uk/api/prediction/{acc}",
                    headers={"User-Agent": "PyMOL-GTK"},
                )
                with urllib.request.urlopen(api_req, timeout=15) as api_resp:
                    api_data = json.loads(api_resp.read(1024 * 1024).decode("utf-8"))
                if isinstance(api_data, list) and api_data:
                    pdb_url = api_data[0].get("pdbUrl")
                    if isinstance(pdb_url, str) and pdb_url.startswith("https://"):
                        url = pdb_url
            except Exception:
                pass
            fd, out_path = tempfile.mkstemp(prefix=f"AF-{acc}-", suffix=".pdb")
            os.close(fd)
            _MAX_AF_BYTES = 50 * 1024 * 1024
            try:
                total = 0
                with urllib.request.urlopen(url, timeout=20) as resp, open(out_path, "wb") as dst:
                    while chunk := resp.read(65536):
                        total += len(chunk)
                        if total > _MAX_AF_BYTES:
                            raise OSError("Downloaded AlphaFold file exceeds 50 MiB limit")
                        dst.write(chunk)
            except (urllib.error.URLError, OSError, TimeoutError) as exc:
                if os.path.exists(out_path):
                    os.remove(out_path)
                err_msg = f"Download failed: {exc}"
                def _on_err():
                    if win.get_visible():
                        btn_fetch.set_sensitive(True)
                        status_lbl.set_text(err_msg)
                    return False
                GLib.idle_add(_on_err)
                return

            def _load_on_main():
                obj_name = f"AF_{acc}"
                try:
                    def _gl():
                        c = gui.cmd
                        c.load(out_path, obj_name)
                        c.show("cartoon", obj_name)
                        if switch_plddt.get_active():
                            palette = (
                                ("af_vhigh", [0.000, 0.325, 0.839], "b > 90"),
                                ("af_conf", [0.396, 0.796, 0.953], "b > 70 and b <= 90"),
                                ("af_low", [1.000, 0.859, 0.075], "b > 50 and b <= 70"),
                                ("af_vlow", [1.000, 0.490, 0.271], "b <= 50"),
                            )
                            for cname, rgb, expr in palette:
                                c.set_color(cname, rgb)
                                c.color(cname, f"({obj_name}) and ({expr})")
                        c.orient(obj_name)
                    gui._call_with_opengl_context(_gl)
                    gui.viewport.queue_draw()
                    gui.show_toast(f"Loaded AlphaFold model {obj_name}")
                    if win.get_visible():
                        win.close()
                finally:
                    if os.path.exists(out_path):
                        os.remove(out_path)
                return False

            GLib.idle_add(_load_on_main)

        threading.Thread(target=_worker, daemon=True).start()

    btn_fetch.connect("clicked", _start_fetch)
    entry_row.connect("entry-activated", _start_fetch)
    win.present()


# ---------------------------------------------------------------------------
# Ligand 2D Interaction Diagram (Native Cairo DrawingArea)
# ---------------------------------------------------------------------------
def _collect_ligands(cmd) -> list[dict]:
    """Return unique organic ligands in the session."""
    seen = set()
    rows = []
    if cmd.count_atoms("organic") == 0:
        return rows
    data = []
    cmd.iterate("organic", "data.append((model, chain, resn, resi))", space={"data": data})
    for model, chain, resn, resi in data:
        key = (model, chain, resn, resi)
        if key not in seen:
            seen.add(key)
            rows.append({
                "model": model,
                "chain": chain,
                "resn": resn,
                "resi": resi,
                "sel": f"model {model} and chain {chain} and resn {resn} and resi {resi}"
                if chain.strip()
                else f"model {model} and resn {resn} and resi {resi}",
                "label": f"{resn} {resi} (ch {chain or '-'}) · {model}",
            })
    return rows


def _collect_pocket_contacts(cmd, lig_sel: str, cutoff: float = 4.0) -> list[dict]:
    """Return polymer residues within cutoff A of the selected ligand."""
    near_sel = f"(polymer within {cutoff} of ({lig_sel}))"
    if cmd.count_atoms(near_sel) == 0:
        return []
    seen = {}
    atoms = []
    cmd.iterate(near_sel, "atoms.append((model, chain, resn, resi, elem, name))", space={"atoms": atoms})
    _backbone = {"N", "CA", "C", "O", "OXT"}
    for model, chain, resn, resi, elem, aname in atoms:
        key = (model, chain, resn, resi)
        entry = seen.setdefault(key, {"model": model, "chain": chain, "resn": resn, "resi": resi, "polar": False, "sidechain_polar": False})
        if elem.upper() in ("N", "O"):
            entry["polar"] = True
            if aname.upper() not in _backbone:
                entry["sidechain_polar"] = True
    contacts = []
    charged_pos = {"ARG", "LYS", "HIS"}
    charged_neg = {"ASP", "GLU"}
    aromatic = {"PHE", "TYR", "TRP"}
    for info in seen.values():
        rn = info["resn"].upper()
        if rn in charged_pos or rn in charged_neg:
            kind = "salt" if info["sidechain_polar"] else ("polar" if info["polar"] else "hydrophobic")
        elif rn in aromatic:
            kind = "pi"
        elif info["polar"]:
            kind = "polar"
        else:
            kind = "hydrophobic"
        ch = info["chain"]
        mdl = info["model"]
        info["kind"] = kind
        info["sel"] = f"model {mdl} and polymer and resn {rn} and resi {info['resi']}" + (
            f" and chain {ch}" if ch.strip() else ""
        )
        contacts.append(info)
    return contacts[:24]


def show_ligand_2d_dialog(gui):
    """Open interactive 2D ligand interaction diagram window linked to 3D viewport."""
    ligands = _collect_ligands(gui.cmd)
    if not ligands:
        gui.show_toast("No organic ligands found in the loaded structure")
        return

    state = {"idx": 0, "contacts": [], "nodes": []}

    win = Adw.Window(title="Ligand 2D Interaction Map", transient_for=gui)
    win.set_default_size(560, 520)

    tv = Adw.ToolbarView()
    hb = Adw.HeaderBar()
    btn_next = Gtk.Button(label="Next Ligand")
    hb.pack_end(btn_next)
    lig_title = Adw.WindowTitle(title=ligands[0]["resn"], subtitle=ligands[0]["label"])
    hb.set_title_widget(lig_title)
    tv.add_top_bar(hb)

    area = Gtk.DrawingArea()
    area.set_hexpand(True)
    area.set_vexpand(True)

    legend = Gtk.Label(
        label="● Salt Bridge (magenta)   ● Polar / H-Bond (blue)   ● Aromatic / π (orange)   ● Hydrophobic (grey)   · Click a residue to zoom in 3D",
        wrap=True,
    )
    legend.add_css_class("caption")
    legend.add_css_class("dim-label")
    legend.set_margin_top(6)
    legend.set_margin_bottom(8)
    legend.set_margin_start(12)
    legend.set_margin_end(12)

    content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    content_box.append(area)
    content_box.append(legend)
    tv.set_content(content_box)
    win.set_content(tv)

    def _focus_current():
        lig = ligands[state["idx"]]
        lig_title.set_title(lig["resn"])
        lig_title.set_subtitle(lig["label"])
        state["contacts"] = _collect_pocket_contacts(gui.cmd, lig["sel"])
        def _gl():
            c = gui.cmd
            c.show("sticks", lig["sel"])
            c.show("lines", f"byres (polymer within 4.0 of ({lig['sel']}))")
            c.zoom(lig["sel"], buffer=5.0, animate=0.3)
        gui._call_with_opengl_context(_gl)
        gui.viewport.queue_draw()
        area.queue_draw()

    def _draw(_area, cr, width, height):
        cx, cy = width / 2.0, height / 2.0
        radius = max(70.0, min(width, height) * 0.36)
        lig = ligands[state["idx"]]
        contacts = state["contacts"]
        state["nodes"] = []

        # Background
        cr.set_source_rgb(0.11, 0.12, 0.15)
        cr.rectangle(0, 0, width, height)
        cr.fill()

        # Contact lines
        n = max(1, len(contacts))
        for i, res in enumerate(contacts):
            angle = (2.0 * math.pi * i) / n - math.pi / 2.0
            nx = cx + radius * math.cos(angle)
            ny = cy + radius * math.sin(angle)
            kind = res["kind"]
            if kind == "salt":
                cr.set_source_rgb(0.88, 0.33, 0.72)
                cr.set_dash([5, 4])
            elif kind == "polar":
                cr.set_source_rgb(0.35, 0.68, 0.96)
                cr.set_dash([4, 4])
            elif kind == "pi":
                cr.set_source_rgb(0.95, 0.62, 0.22)
                cr.set_dash([])
            else:
                cr.set_source_rgb(0.55, 0.58, 0.62)
                cr.set_dash([])
            cr.set_line_width(1.8)
            cr.move_to(cx, cy)
            cr.line_to(nx, ny)
            cr.stroke()
            cr.set_dash([])
            state["nodes"].append((nx, ny, 24.0, res))

        # Ligand center badge
        cr.set_source_rgb(0.18, 0.44, 0.65)
        cr.arc(cx, cy, 38.0, 0, 2 * math.pi)
        cr.fill_preserve()
        cr.set_source_rgb(0.62, 0.85, 1.0)
        cr.set_line_width(2.0)
        cr.stroke()
        cr.set_source_rgb(1, 1, 1)
        cr.select_font_face("Sans", 0, 1)
        cr.set_font_size(13)
        ext = cr.text_extents(lig["resn"])
        cr.move_to(cx - ext.width / 2, cy + ext.height / 2)
        cr.show_text(lig["resn"])

        # Residue nodes
        for nx, ny, nr, res in state["nodes"]:
            kind = res["kind"]
            if kind == "salt":
                cr.set_source_rgb(0.55, 0.17, 0.42)
            elif kind == "polar":
                cr.set_source_rgb(0.14, 0.36, 0.58)
            elif kind == "pi":
                cr.set_source_rgb(0.60, 0.34, 0.10)
            else:
                cr.set_source_rgb(0.24, 0.26, 0.30)
            cr.arc(nx, ny, nr, 0, 2 * math.pi)
            cr.fill_preserve()
            cr.set_source_rgb(0.82, 0.86, 0.90)
            cr.set_line_width(1.2)
            cr.stroke()
            lbl = f"{res['resn']}{res['resi']}"
            cr.set_source_rgb(1, 1, 1)
            cr.set_font_size(10)
            ext = cr.text_extents(lbl)
            cr.move_to(nx - ext.width / 2, ny + ext.height / 2)
            cr.show_text(lbl)

    area.set_draw_func(_draw)

    click = Gtk.GestureClick()

    def _on_click(_g, _n_press, x, y):
        for nx, ny, nr, res in state["nodes"]:
            if (x - nx) ** 2 + (y - ny) ** 2 <= nr ** 2:
                gui._run_cmd(f"select lig_contact, {res['sel']}; zoom lig_contact, buffer=4, animate=0.3")
                gui.show_toast(f"Focused {res['resn']} {res['resi']} (ch {res['chain'] or '-'})")
                return

    click.connect("pressed", _on_click)
    area.add_controller(click)

    def _on_next(_btn):
        state["idx"] = (state["idx"] + 1) % len(ligands)
        _focus_current()

    btn_next.connect("clicked", _on_next)
    _focus_current()
    win.present()


# ---------------------------------------------------------------------------
# Property Table Dialog (sortable objects table + CSV export)
# ---------------------------------------------------------------------------
def show_property_table_dialog(gui):
    """Show object metadata, atom/residue counts, MW, and star ratings."""
    c = gui.cmd
    objs = c.get_names("public_objects") or []
    if not objs:
        gui.show_toast("No objects loaded")
        return

    ratings = gui.prefs_mgr.data.setdefault("object_ratings", {})
    rows_data = []
    for obj in objs:
        elems = []
        c.iterate(obj, "elems.append((elem, chain, resi))", space={"elems": elems})
        chains = {ch for _, ch, _ in elems if ch}
        residues = {(ch, ri) for _, ch, ri in elems}
        mw_kda = sum(_ATOMIC_WEIGHTS.get(el.upper(), 0.0) for el, _, _ in elems) / 1000.0
        rows_data.append({
            "name": obj,
            "atoms": len(elems),
            "residues": len(residues),
            "chains": len(chains),
            "ligands": c.count_atoms(f"({obj}) and organic"),
            "waters": c.count_atoms(f"({obj}) and solvent"),
            "mw_kda": round(mw_kda, 2),
            "star": bool(ratings.get(obj, False)),
        })

    win = Adw.Window(title="Object Property Table", transient_for=gui)
    win.set_default_size(680, 420)

    tv = Adw.ToolbarView()
    hb = Adw.HeaderBar()
    btn_csv = Gtk.Button(label="Export CSV")
    hb.pack_end(btn_csv)
    tv.add_top_bar(hb)

    listbox = Gtk.ListBox()
    listbox.add_css_class("boxed-list")
    listbox.set_selection_mode(Gtk.SelectionMode.NONE)
    listbox.set_margin_top(12)
    listbox.set_margin_bottom(12)
    listbox.set_margin_start(12)
    listbox.set_margin_end(12)

    for r in rows_data:
        ar = Adw.ActionRow(
            title=r["name"],
            subtitle=f"{r['atoms']} atoms · {r['residues']} residues · {r['chains']} chains · "
                     f"{r['ligands']} lig · {r['waters']} H2O · {r['mw_kda']:.2f} kDa",
        )
        ar.set_use_markup(False)
        btn_star = Gtk.ToggleButton(
            icon_name="starred-symbolic" if r["star"] else "non-starred-symbolic",
            active=r["star"],
            valign=Gtk.Align.CENTER,
            tooltip_text="Star object",
        )
        btn_star.add_css_class("flat")

        def _toggle_star(b, name=r["name"]):
            active = b.get_active()
            b.set_icon_name("starred-symbolic" if active else "non-starred-symbolic")
            ratings[name] = active
            gui.prefs_mgr.save()

        btn_star.connect("toggled", _toggle_star)
        btn_zoom = Gtk.Button(label="Focus", valign=Gtk.Align.CENTER)
        btn_zoom.connect("clicked", lambda _b, n=r["name"]: gui._run_cmd(f"orient {n}"))
        ar.add_suffix(btn_star)
        ar.add_suffix(btn_zoom)
        listbox.append(ar)

    sc = Gtk.ScrolledWindow(child=listbox)
    tv.set_content(sc)
    win.set_content(tv)

    def _export_csv(_b):
        dlg = Gtk.FileDialog(title="Export Property Table CSV", initial_name="pymol_properties.csv")

        def _done(d, res):
            try:
                f = d.save_finish(res)
                path = f.get_path()
                with open(path, "w", newline="", encoding="utf-8") as fh:
                    w = csv.DictWriter(fh, fieldnames=list(rows_data[0].keys()))
                    w.writeheader()
                    w.writerows(rows_data)
                gui.show_toast(f"Exported {path}")
            except (GLib.Error, OSError) as exc:
                if not isinstance(exc, GLib.Error):
                    gui.show_toast(f"CSV export failed: {exc}")

        dlg.save(win, None, _done)

    btn_csv.connect("clicked", _export_csv)
    win.present()


# ---------------------------------------------------------------------------
# Prepare Structure Dialog (Audit & Repair Copy)
# ---------------------------------------------------------------------------
def show_prepare_structure_dialog(gui):
    """Audit structure quality and create a cleaned/prepared copy."""
    c = gui.cmd
    objs = c.get_names("public_objects") or []
    if not objs:
        gui.show_toast("No structure loaded to prepare")
        return

    src_obj = objs[0]
    n_alt = c.count_atoms(f"({src_obj}) and not alt ''+A")
    n_solv = c.count_atoms(f"({src_obj}) and solvent")
    n_add = c.count_atoms(f"({src_obj}) and ({ADDITIVES_SEL})")
    n_met = c.count_atoms(f"({src_obj}) and ({METALS_SEL})")
    n_h = c.count_atoms(f"({src_obj}) and hydro")

    win = Adw.Window(title="Prepare Structure", transient_for=gui, modal=True)
    win.set_default_size(460, 380)

    tv = Adw.ToolbarView()
    hb = Adw.HeaderBar()
    btn_run = Gtk.Button(label="Prepare Copy")
    btn_run.add_css_class("suggested-action")
    hb.pack_end(btn_run)
    tv.add_top_bar(hb)

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    box.set_margin_top(16)
    box.set_margin_bottom(16)
    box.set_margin_start(16)
    box.set_margin_end(16)

    grp = Adw.PreferencesGroup(
        title=GLib.markup_escape_text(f"Audit: {src_obj}"),
        description="Creates a non-destructive prepared copy with selected cleanup steps.",
    )
    sw_alt = Adw.SwitchRow(
        title=f"Keep primary altloc A only ({n_alt} extra atoms)",
        active=n_alt > 0,
    )
    sw_solv = Adw.SwitchRow(
        title=f"Remove waters / solvent ({n_solv} atoms)",
        active=n_solv > 0,
    )
    sw_add = Adw.SwitchRow(
        title=f"Remove buffer ions &amp; additives ({n_add} atoms)",
        active=n_add > 0,
    )
    sw_met = Adw.SwitchRow(
        title=f"Remove structural/catalytic metals ({n_met} atoms)",
        active=False,
    )
    sw_hyd = Adw.SwitchRow(
        title=f"Add missing hydrogens (currently {n_h} H)",
        active=n_h == 0,
    )
    for row in (sw_alt, sw_solv, sw_add, sw_met, sw_hyd):
        grp.add(row)
    box.append(grp)
    tv.set_content(box)
    win.set_content(tv)

    def _apply(_b):
        dst_obj = f"{src_obj}_prepared"
        def _gl():
            c.delete(dst_obj)
            c.create(dst_obj, src_obj)
            if sw_alt.get_active():
                c.remove(f"({dst_obj}) and not alt ''+A")
                c.alter(dst_obj, "alt=''")
            if sw_solv.get_active():
                c.remove(f"({dst_obj}) and solvent")
            if sw_add.get_active():
                c.remove(f"({dst_obj}) and ({ADDITIVES_SEL})")
            if sw_met.get_active():
                c.remove(f"({dst_obj}) and ({METALS_SEL})")
            if sw_hyd.get_active():
                c.h_add(dst_obj)
            c.orient(dst_obj)
        gui._call_with_opengl_context(_gl)
        gui.viewport.queue_draw()
        gui.show_toast(f"Created prepared copy: {dst_obj}")
        win.close()

    btn_run.connect("clicked", _apply)
    win.present()


# ---------------------------------------------------------------------------
# Popover Menu Builder (for Island Bar / HeaderBar)
# ---------------------------------------------------------------------------
def build_presets_popover(gui) -> Gtk.Popover:
    """Build a GNOME HIG popover with pymolish-studio figure presets and tools."""
    pop = Gtk.Popover()
    sc = Gtk.ScrolledWindow()
    sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    sc.set_max_content_height(460)
    sc.set_propagate_natural_height(True)

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.set_margin_top(12)
    box.set_margin_bottom(12)
    box.set_margin_start(12)
    box.set_margin_end(12)

    lbl_presets = Gtk.Label(label="Figure Presets", xalign=0)
    lbl_presets.add_css_class("heading")
    box.append(lbl_presets)

    pg = Gtk.Grid(row_spacing=6, column_spacing=6)
    presets = [
        ("Contour Cartoon", "contour_cartoon"),
        ("Balls in Glass", "balls_in_glass"),
        ("Neon Glow", "neon_glow"),
        ("Frosted Surface", "frosted_surface"),
        ("Clay Matte", "clay_matte"),
        ("Ball & Stick", "ball_and_stick"),
        ("Crystal Mesh", "crystal_mesh"),
        ("Reset Look", "reset_look"),
    ]
    for i, (label, pid) in enumerate(presets):
        b = Gtk.Button(label=label)
        b.connect("clicked", lambda _b, p=pid: (pop.popdown(), apply_figure_preset(gui, p)))
        pg.attach(b, i % 2, i // 2, 1, 1)
    box.append(pg)

    lbl_pal = Gtk.Label(label="Color Palettes", xalign=0)
    lbl_pal.add_css_class("heading")
    box.append(lbl_pal)

    pal_grid = Gtk.Grid(row_spacing=6, column_spacing=6)
    for i, pname in enumerate(PALETTES.keys()):
        b = Gtk.Button(label=pname)
        b.connect("clicked", lambda _b, pn=pname: apply_palette(gui, pn))
        pal_grid.attach(b, i % 3, i // 3, 1, 1)
    box.append(pal_grid)

    lbl_bg = Gtk.Label(label="Background", xalign=0)
    lbl_bg.add_css_class("heading")
    box.append(lbl_bg)

    bg_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    for bname in BACKGROUNDS.keys():
        b = Gtk.Button(label=bname)
        b.connect("clicked", lambda _b, bn=bname: apply_background(gui, bn))
        bg_row.append(b)
    box.append(bg_row)

    box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

    lbl_tools = Gtk.Label(label="Studio Tools", xalign=0)
    lbl_tools.add_css_class("heading")
    box.append(lbl_tools)

    tools = [
        ("Ligand 2D Map…", lambda: show_ligand_2d_dialog(gui)),
        ("Object Property Table…", lambda: show_property_table_dialog(gui)),
        ("Prepare Structure…", lambda: show_prepare_structure_dialog(gui)),
        ("Fetch AlphaFold Model…", lambda: show_alphafold_dialog(gui)),
    ]
    for label, fn in tools:
        b = Gtk.Button(label=label)
        b.set_halign(Gtk.Align.FILL)
        b.connect("clicked", lambda _b, f=fn: (pop.popdown(), f()))
        box.append(b)

    sc.set_child(box)
    pop.set_child(sc)
    return pop
