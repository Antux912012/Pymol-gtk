# SPDX-License-Identifier: BSD-3-Clause
"""Portal-native Gtk.FileDialog and Libadwaita Adw.Dialog wrappers for SilMOriL."""

import json
import os
import re
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, GLib, Gtk

import pymol

from .constants import APP_NAME

_AF_ALLOWED_HOST = "alphafold.ebi.ac.uk"
_MAX_AF_BYTES = 50 * 1024 * 1024


class _AlphaFoldRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Pins all AlphaFold HTTP redirects to HTTPS on alphafold.ebi.ac.uk."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlparse(newurl)
        if parsed.scheme != "https" or parsed.hostname != _AF_ALLOWED_HOST:
            raise urllib.error.URLError(
                f"Blocked AlphaFold redirect outside {_AF_ALLOWED_HOST}: {newurl}"
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _validate_af_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    return parsed.scheme == "https" and parsed.hostname == _AF_ALLOWED_HOST


def download_alphafold_model(af_id_or_acc: str, fmt: str = "cif", max_bytes: int = _MAX_AF_BYTES) -> str:
    """Safely downloads an AlphaFold DB model to a 0600 temp file and returns its path."""
    raw = af_id_or_acc.strip().upper()
    if raw.startswith("AF-"):
        parts = raw.split("-")
        acc = parts[1] if len(parts) >= 2 else raw
        af_id = raw
    else:
        acc = raw
        af_id = f"AF-{acc}-F1"
    if not re.fullmatch(r"[A-Z0-9_-]{3,20}", acc):
        raise ValueError("Invalid AlphaFold / UniProt accession ID.")
    ext = "pdb" if fmt == "pdb" else "cif"
    url_key = "pdbUrl" if ext == "pdb" else "cifUrl"

    opener = urllib.request.build_opener(_AlphaFoldRedirectHandler())
    url = f"https://{_AF_ALLOWED_HOST}/files/{af_id}-model_v4.{ext}"
    try:
        api_req = urllib.request.Request(
            f"https://{_AF_ALLOWED_HOST}/api/prediction/{acc}",
            headers={"User-Agent": APP_NAME},
        )
        with opener.open(api_req, timeout=15) as api_resp:
            api_data = json.loads(api_resp.read(1024 * 1024).decode("utf-8"))
        if isinstance(api_data, list) and api_data:
            candidate = api_data[0].get(url_key)
            if isinstance(candidate, str) and _validate_af_url(candidate):
                url = candidate
    except Exception:
        pass

    if not _validate_af_url(url):
        raise urllib.error.URLError(f"Refused non-AlphaFold URL: {url}")

    fd, out_path = tempfile.mkstemp(prefix=f"{af_id}-", suffix=f".{ext}")
    os.close(fd)
    try:
        os.chmod(out_path, 0o600)
        total = 0
        req = urllib.request.Request(url, headers={"User-Agent": APP_NAME})
        with opener.open(req, timeout=20) as resp, open(out_path, "wb") as dst:
            while chunk := resp.read(65536):
                total += len(chunk)
                if total > max_bytes:
                    raise OSError("Downloaded AlphaFold file exceeds 50 MiB limit")
                dst.write(chunk)
        return out_path
    except BaseException:
        if os.path.exists(out_path):
            try:
                os.remove(out_path)
            except OSError:
                pass
        raise


def confirm_session_trust(parent, fname: str, on_trusted):
    """Presents an explicit Trust Gate before loading .pse/.psex session files."""
    dlg = Adw.AlertDialog(
        heading="Trust This Session File?",
        body=(
            f"'{os.path.basename(fname)}' is a PyMOL session archive.\n\n"
            "Only open .pse or .psex session files from sources you trust. "
            "If you do not trust this file, cancel and inspect the source data instead."
        ),
    )
    dlg.add_response("cancel", "Cancel")
    dlg.add_response("open", "Trust and Open")
    dlg.set_response_appearance("open", Adw.ResponseAppearance.SUGGESTED)
    dlg.set_default_response("cancel")
    dlg.set_close_response("cancel")
    dlg.connect("response", lambda _d, r: on_trusted() if r == "open" else None)
    dlg.present(parent)


def _get_cms_traj_file(fname):
    """For a .cms file, return the corresponding trajectory path if present."""
    stem = fname[:-8] if fname.endswith("-out.cms") else fname[:-4]
    for components in ((stem + "_trj", "clickme.dtr"), (stem + ".xtc",)):
        traj = os.path.join(*components)
        if os.path.exists(traj):
            return traj
    return None


def _show_error(parent, title, message):
    dlg = Adw.AlertDialog(heading=title, body=str(message))
    dlg.add_response("ok", "OK")
    dlg.set_default_response("ok")
    dlg.present(parent)


def _make_dialog(title, width=440):
    dlg = Adw.Dialog(title=title, content_width=width)
    tv = Adw.ToolbarView()
    hb = Adw.HeaderBar()
    hb.set_show_end_title_buttons(False)
    hb.set_show_start_title_buttons(False)

    btn_cancel = Gtk.Button(label="Cancel")
    btn_cancel.connect("clicked", lambda _b: dlg.close())
    hb.pack_start(btn_cancel)

    btn_ok = Gtk.Button(label="Apply")
    btn_ok.add_css_class("suggested-action")
    hb.pack_end(btn_ok)

    tv.add_top_bar(hb)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
    box.set_margin_start(18)
    box.set_margin_end(18)
    box.set_margin_top(16)
    box.set_margin_bottom(18)
    tv.set_content(box)
    dlg.set_child(tv)
    return dlg, box, btn_ok


def load_dialog(parent, fname, **kwargs):
    """Load a file into PyMOL, showing format-specific Libadwaita dialogs when needed."""
    if "://" not in fname:
        parent.initialdir = os.path.dirname(fname)

    if hasattr(parent, "recent_filenames_add"):
        parent.recent_filenames_add(fname)

    fmt = pymol.importing.filename_to_format(fname)[2]

    if fname[-4:] in (".dcd", ".dtr", ".xtc", ".trr"):
        load_traj_dialog(parent, fname)
    elif fmt in ("aln", "fasta"):
        load_aln_dialog(parent, fname, fmt)
    elif fmt == "mae":
        load_mae_dialog(parent, fname)
    elif fmt in ("ccp4", "map"):
        load_map_dialog(parent, fname, "ccp4")
    elif fmt == "brix":
        load_map_dialog(parent, fname, "o")
    elif fmt == "mtz":
        load_mtz_dialog(parent, fname)
    elif fmt in ("pse", "psw") and not kwargs.get("partial", 0) and parent.cmd.get_names():
        confirm_session_trust(
            parent,
            fname,
            lambda: ask_partial(parent, kwargs, fname, lambda kw: _do_load(parent, fname, fmt, kw)),
        )
    elif fmt in ("pse", "psw"):
        confirm_session_trust(parent, fname, lambda: _do_load(parent, fname, fmt, kwargs))
    else:
        _do_load(parent, fname, fmt, kwargs)


def _do_load(parent, fname, fmt, kwargs):
    if fmt in ("pml", "py", "pym") and getattr(parent, "initialdir", ""):
        parent.cmd.cd(parent.initialdir, quiet=0)
    try:
        parent.cmd.load(fname, quiet=0, **kwargs)
        parent.window_title.set_title(os.path.basename(fname))
        parent.show_toast(f"Loaded {os.path.basename(fname)}")
        parent._refresh_header_telemetry()
        parent.viewport.queue_draw()
    except BaseException as exc:
        _show_error(parent, "Load Error", exc)
        return

    if fname.endswith(".cms"):
        traj = _get_cms_traj_file(fname)
        if traj:
            load_traj_dialog(parent, traj)


def ask_partial(parent, kwargs, fname, on_proceed):
    """Ask whether to replace current session, merge (partial), or open a new window."""
    dlg, box, btn_ok = _make_dialog("Open Session", width=420)
    btn_ok.set_label("Open")

    grp = Adw.PreferencesGroup(
        title="Existing Session Detected",
        description="Choose how to open the selected session file.",
    )
    sw_partial = Adw.SwitchRow(title="Merge into current session (partial=1)")
    sw_rename = Adw.SwitchRow(
        title="Auto-rename duplicate objects",
        active=bool(parent.cmd.get_setting_boolean("auto_rename_duplicate_objects")),
    )
    sw_new = Adw.SwitchRow(title="Open in a new PyMOL window")
    grp.add(sw_partial)
    grp.add(sw_rename)
    grp.add(sw_new)
    box.append(grp)

    def _apply(_btn):
        dlg.close()
        if sw_new.get_active():
            parent.new_window([fname])
            return
        if sw_partial.get_active():
            kwargs["partial"] = 1
            parent.cmd.set("auto_rename_duplicate_objects", sw_rename.get_active(), quiet=0)
        on_proceed(kwargs)

    btn_ok.connect("clicked", _apply)
    dlg.present(parent)


def load_traj_dialog(parent, filename):
    """Open a trajectory loading dialog."""
    names = parent.cmd.get_object_list()
    if not names:
        _show_error(parent, "Trajectory Error", "Load a molecular object before loading a trajectory.")
        return

    dlg, box, btn_ok = _make_dialog("Load Trajectory", width=440)
    btn_ok.set_label("Load")

    grp = Adw.PreferencesGroup(title=GLib.markup_escape_text(os.path.basename(filename)))
    combo_obj = Adw.ComboRow(title="Target Object", model=Gtk.StringList.new(names))
    combo_obj.set_selected(len(names) - 1)
    spin_start = Adw.SpinRow.new_with_range(1, 1000000, 1)
    spin_start.set_title("Start Frame")
    spin_start.set_value(1)
    spin_stop = Adw.SpinRow.new_with_range(-1, 1000000, 1)
    spin_stop.set_title("Stop Frame (-1 = all)")
    spin_stop.set_value(-1)
    spin_interval = Adw.SpinRow.new_with_range(1, 10000, 1)
    spin_interval.set_title("Interval")
    spin_interval.set_value(1)
    sw_defer = Adw.SwitchRow(title="Defer geometry builds (mode 3)", active=True)

    for row in (combo_obj, spin_start, spin_stop, spin_interval, sw_defer):
        grp.add(row)
    box.append(grp)

    def _run(_btn):
        obj = names[combo_obj.get_selected()]
        start = int(spin_start.get_value())
        stop = int(spin_stop.get_value())
        interval = int(spin_interval.get_value())
        if stop != -1 and stop < start:
            _show_error(parent, "Invalid Frame Range", "Stop frame must be -1 (all) or greater than or equal to Start frame.")
            return
        defer = sw_defer.get_active()
        dlg.close()
        try:
            if defer:
                parent.cmd.set("defer_builds_mode", 3)
            parent.cmd.load_traj(filename, obj, 1, start=start, stop=stop, interval=interval)
            parent._refresh_header_telemetry(force=True)
            parent.viewport.queue_draw()
        except Exception as exc:
            _show_error(parent, "Trajectory Error", exc)

    btn_ok.connect("clicked", _run)
    dlg.present(parent)


def load_mtz_dialog(parent, filename):
    """Open an MTZ reflection loading dialog."""
    dlg, box, btn_ok = _make_dialog("Load MTZ Reflections", width=440)
    btn_ok.set_label("Load")

    grp = Adw.PreferencesGroup(title=GLib.markup_escape_text(os.path.basename(filename)))
    entry_prefix = Adw.EntryRow(title="Object Name Prefix")
    entry_prefix.set_text(os.path.splitext(os.path.basename(filename))[0])
    entry_f = Adw.EntryRow(title="Amplitude Column (F)")
    entry_f.set_text("FWT")
    entry_ph = Adw.EntryRow(title="Phase Column (PH)")
    entry_ph.set_text("PHWT")
    spin_res = Adw.SpinRow.new_with_range(0.0, 20.0, 0.1)
    spin_res.set_title("High Resolution Cutoff (0 = none)")
    spin_res.set_value(0.0)
    for row in (entry_prefix, entry_f, entry_ph, spin_res):
        grp.add(row)
    box.append(grp)

    def _run(_btn):
        prefix = entry_prefix.get_text().strip() or "mtz_map"
        f_col = entry_f.get_text().strip()
        ph_col = entry_ph.get_text().strip()
        res_hi = float(spin_res.get_value())
        dlg.close()
        try:
            parent.cmd.load_mtz(filename, prefix, f_col, ph_col, reso_high=res_hi)
            parent._refresh_header_telemetry()
            parent.viewport.queue_draw()
        except pymol.IncentiveOnlyException:
            _show_error(
                parent,
                "MTZ Import Not Available",
                "Direct MTZ reflection import requires Incentive PyMOL. Convert the MTZ file to a CCP4/MRC map (e.g., via CCP4/Phenix) and load the map instead.",
            )
        except Exception as exc:
            _show_error(parent, "MTZ Load Error", exc)

    btn_ok.connect("clicked", _run)
    dlg.present(parent)


def load_aln_dialog(parent, filename, fmt):
    """Open a sequence alignment loading dialog."""
    dlg, box, btn_ok = _make_dialog("Load Alignment", width=420)
    btn_ok.set_label("Load")

    grp = Adw.PreferencesGroup(title=GLib.markup_escape_text(os.path.basename(filename)))
    entry_obj = Adw.EntryRow(title="Alignment Object Name")
    entry_obj.set_text(os.path.splitext(os.path.basename(filename))[0])
    grp.add(entry_obj)
    box.append(grp)

    def _run(_btn):
        oname = entry_obj.get_text().strip() or "aln"
        dlg.close()
        parent.cmd.load(filename, oname, format=fmt, quiet=0)
        parent._refresh_header_telemetry()
        parent.viewport.queue_draw()

    btn_ok.connect("clicked", _run)
    dlg.present(parent)


def load_mae_dialog(parent, filename):
    """Open a Maestro (.mae) loading dialog."""
    dlg, box, btn_ok = _make_dialog("Load Maestro File", width=420)
    btn_ok.set_label("Load")

    grp = Adw.PreferencesGroup(title=GLib.markup_escape_text(os.path.basename(filename)))
    entry_obj = Adw.EntryRow(title="Object Name")
    entry_obj.set_text(os.path.splitext(os.path.basename(filename))[0])
    sw_multiplex = Adw.SwitchRow(title="Load entries as separate objects (multiplex)", active=False)
    grp.add(entry_obj)
    grp.add(sw_multiplex)
    box.append(grp)

    def _run(_btn):
        oname = entry_obj.get_text().strip()
        multiplex = 1 if sw_multiplex.get_active() else 0
        dlg.close()
        parent.cmd.load(filename, oname, multiplex=multiplex, quiet=0)
        parent._refresh_header_telemetry()
        parent.viewport.queue_draw()

    btn_ok.connect("clicked", _run)
    dlg.present(parent)


def load_map_dialog(parent, filename, fmt="ccp4"):
    """Open a density map loading dialog with optional isomesh/isosurface creation."""
    dlg, box, btn_ok = _make_dialog("Load Electron Density Map", width=440)
    btn_ok.set_label("Load")

    grp = Adw.PreferencesGroup(title=GLib.markup_escape_text(os.path.basename(filename)))
    entry_obj = Adw.EntryRow(title="Map Object Name")
    entry_obj.set_text(os.path.splitext(os.path.basename(filename))[0])
    sw_mesh = Adw.SwitchRow(title="Create Isomesh at 1.0 sigma", active=True)
    sw_norm = Adw.SwitchRow(title="Normalize Map", active=True)
    for row in (entry_obj, sw_mesh, sw_norm):
        grp.add(row)
    box.append(grp)

    def _run(_btn):
        oname = entry_obj.get_text().strip() or "map1"
        dlg.close()
        parent.cmd.set("normalize_ccp4_maps", 1 if sw_norm.get_active() else 0)
        parent.cmd.load(filename, oname, format=fmt, quiet=0)
        if sw_mesh.get_active():
            parent.cmd.isomesh(f"{oname}_mesh", oname, 1.0)
        parent._refresh_header_telemetry()
        parent.viewport.queue_draw()

    btn_ok.connect("clicked", _run)
    dlg.present(parent)


def file_fetch_pdb(parent):
    """Open PDB / EMDB / AlphaFold fetch dialog with assembly, chain & auto-mesh options."""
    dlg, box, btn_ok = _make_dialog("Fetch Structure", width=460)
    btn_ok.set_label("Fetch")

    grp = Adw.PreferencesGroup(
        title="Protein Data Bank / EMDB / AlphaFold",
        description="Connects over HTTPS to external public databases; your IP address and query ID are sent to the selected host.",
    )
    entry_code = Adw.EntryRow(title="Structure ID (e.g. 1UBQ, AF-P62987-F1)")
    entry_name = Adw.EntryRow(title="Object Name (optional)")
    types = ["pdb", "cif", "bcif", "2fofc", "fofc", "emd", "cid", "sid"]
    combo_type = Adw.ComboRow(title="Format", model=Gtk.StringList.new(types))
    entry_chain = Adw.EntryRow(title="Chain Filter (optional, e.g. A)")
    entry_assembly = Adw.EntryRow(title="Biological Assembly (optional, e.g. 1)")
    sw_2fofc = Adw.SwitchRow(title="Also fetch 2Fo-Fc map", active=False)
    sw_fofc = Adw.SwitchRow(title="Also fetch Fo-Fc map", active=False)
    sw_async = Adw.SwitchRow(title="Download in background (async)", active=True)

    for row in (entry_code, entry_name, combo_type, entry_chain, entry_assembly, sw_2fofc, sw_fofc, sw_async):
        grp.add(row)
    box.append(grp)

    def _run(*_args):
        code = entry_code.get_text().strip()
        if not code or not re.match(r"^[A-Za-z0-9_-]+$", code):
            _show_error(parent, "Invalid ID", "Structure ID must contain only letters, digits, hyphens, or underscores.")
            return
        name = entry_name.get_text().strip() or code
        if not re.match(r"^[A-Za-z0-9_.-]+$", name):
            _show_error(parent, "Invalid Object Name", "Object name contains unsupported characters.")
            return
        ftype = types[combo_type.get_selected()]
        chain = entry_chain.get_text().strip()
        assembly_raw = entry_assembly.get_text().strip()
        assembly_val = int(assembly_raw) if assembly_raw.isdigit() else 0
        async_val = 1 if sw_async.get_active() else 0
        also_2fofc = sw_2fofc.get_active()
        also_fofc = sw_fofc.get_active()
        dlg.close()

        def _finish_ui(err_msg=None):
            n_atoms = 0
            try:
                n_atoms = parent.cmd.count_atoms(name)
            except Exception:
                n_atoms = 0
            if n_atoms > 0:
                try:
                    parent.cmd.zoom(name, animate=0.4)
                except Exception:
                    pass
                parent.show_toast(f"Loaded {name} ({n_atoms:,} atoms)")
            elif err_msg:
                parent.show_toast(f"Fetch failed: {err_msg}")
            else:
                parent.show_toast(f"Could not load {code.upper()}")
            parent._refresh_header_telemetry(force=True)
            parent.viewport.queue_draw()
            return False

        def _worker():
            err = None
            try:
                if code.upper().startswith("AF-"):
                    tmp_path = download_alphafold_model(code.upper(), fmt="cif")

                    def _load_af():
                        try:
                            parent.cmd.load(tmp_path, name, async_=0)
                        except Exception as exc:
                            _finish_ui(str(exc))
                            return False
                        finally:
                            if os.path.exists(tmp_path):
                                try:
                                    os.remove(tmp_path)
                                except OSError:
                                    pass
                        _finish_ui(None)
                        return False

                    GLib.idle_add(_load_af)
                    return
                else:
                    code_arg = f"{code}{chain}" if chain and len(code) == 4 and len(chain) == 1 and chain.isalnum() else code
                    eff_type = "pdb1" if assembly_val > 0 else ftype
                    kwargs = {"type": eff_type, "async_": 0}
                    parent.cmd.fetch(code_arg, name, **kwargs)
                    if also_2fofc:
                        parent.cmd.fetch(code, f"{name}_2fofc", type="2fofc", async_=0)
                    if also_fofc:
                        parent.cmd.fetch(code, f"{name}_fofc", type="fofc", async_=0)
            except Exception as exc:
                err = str(exc)
            GLib.idle_add(_finish_ui, err)

        parent.window_title.set_title(code.upper())
        parent.show_toast(f"Fetching {code.upper()}…")
        if async_val:
            import threading
            threading.Thread(target=_worker, daemon=True).start()
        else:
            _worker()

    entry_code.connect("entry-activated", _run)
    btn_ok.connect("clicked", _run)
    dlg.present(parent)


def file_save(parent):
    """Export molecular coordinates dialog."""
    names = parent.cmd.get_names("public_objects", enabled_only=0)
    if not names:
        _show_error(parent, "Export Molecule", "No objects available to export.")
        return

    dlg, box, btn_ok = _make_dialog("Export Molecule", width=420)
    btn_ok.set_label("Choose File…")

    grp = Adw.PreferencesGroup(title="Selection &amp; State")
    choices = ["(all)"] + names
    combo_sel = Adw.ComboRow(title="Selection", model=Gtk.StringList.new(choices))
    spin_state = Adw.SpinRow.new_with_range(-1, 10000, 1)
    spin_state.set_title("State (-1 = current, 0 = all)")
    spin_state.set_value(-1)
    grp.add(combo_sel)
    grp.add(spin_state)
    box.append(grp)

    def _next(_btn):
        sel = choices[combo_sel.get_selected()]
        state = int(spin_state.get_value())
        dlg.close()
        fdlg = Gtk.FileDialog(title="Export Molecule", initial_name="export.pdb")

        def _done(d, res):
            try:
                gf = d.save_finish(res)
            except GLib.Error:
                return
            path = gf.get_path()
            if path:
                parent.cmd.save(path, selection=sel, state=state)
                parent.show_toast(f"Exported {os.path.basename(path)}")

        fdlg.save(parent, None, _done)

    btn_ok.connect("clicked", _next)
    dlg.present(parent)


def _file_save_object(parent, otype, initial_name, noobjectsmsg):
    names = parent.cmd.get_names_of_type(otype)
    if not names:
        _show_error(parent, "Export", noobjectsmsg)
        return

    dlg, box, btn_ok = _make_dialog(f"Export {otype.split(':')[-1].title()}", width=400)
    btn_ok.set_label("Choose File…")
    grp = Adw.PreferencesGroup()
    combo = Adw.ComboRow(title="Object", model=Gtk.StringList.new(names))
    grp.add(combo)
    box.append(grp)

    def _next(_btn):
        obj = names[combo.get_selected()]
        dlg.close()
        fdlg = Gtk.FileDialog(title="Export File", initial_name=f"{obj}{initial_name}")

        def _done(d, res):
            try:
                gf = d.save_finish(res)
            except GLib.Error:
                return
            path = gf.get_path()
            if path:
                parent.cmd.save(path, obj)
                parent.show_toast(f"Saved {os.path.basename(path)}")

        fdlg.save(parent, None, _done)

    btn_ok.connect("clicked", _next)
    dlg.present(parent)


def file_save_map(parent):
    _file_save_object(parent, "object:map", ".ccp4", "No map objects loaded.")


def file_save_aln(parent):
    _file_save_object(parent, "object:alignment", ".aln", "No alignment objects loaded.")


def file_save_format(parent, ext, title):
    """Generic Gtk.FileDialog exporter for 3D scene formats (wrl, dae, glb, stl, pov, etc.)."""
    fdlg = Gtk.FileDialog(title=title, initial_name=f"scene.{ext}")

    def _done(d, res):
        try:
            gf = d.save_finish(res)
        except GLib.Error:
            return
        path = gf.get_path()
        if path:
            parent.cmd.save(path)
            parent.show_toast(f"Saved {os.path.basename(path)}")

    fdlg.save(parent, None, _done)
