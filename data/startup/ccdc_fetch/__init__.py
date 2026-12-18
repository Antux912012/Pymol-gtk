# SPDX-License-Identifier: BSD-3-Clause
"""CCDC (CSD) & Crystallography Open Database (COD) Fetch Plugin.

Compatible with both standard PyMOL (Qt/Tk/CLI) and PyMOL-GTK (GTK4/Libadwaita).
Supports:
  1. Licensed CCDC CSD Python API (`ccdc.io.EntryReader`) when installed.
  2. Open-access Crystallography Open Database (`https://www.crystallography.net/cod/<id>.cif`).
  3. Sanctioned browser handoff to CCDC Access Structures when no CSD license is present.
"""

import os
import tempfile
import urllib.error
import urllib.request
import webbrowser

from pymol import cmd

_COD_CIF_URL = "https://www.crystallography.net/cod/{code}.cif"
_CCDC_ACCESS_URL = "https://www.ccdc.cam.ac.uk/structures/Search?Ccdcid={code}"


def _has_ccdc_api() -> bool:
    """Return True if the licensed CCDC CSD Python API is importable."""
    try:
        import ccdc.io  # noqa: F401
        return True
    except ImportError:
        return False


def _validate_identifier(code: str) -> str:
    """Sanitize a CCDC refcode / deposition number or COD ID."""
    cleaned = code.strip()
    if not cleaned or not all(ch.isalnum() or ch in ("_", "-") for ch in cleaned):
        raise ValueError(f"Invalid structure identifier: {code!r}")
    return cleaned


def _download_cod_cif(code: str) -> tuple[str, str]:
    """Download an open-access COD .cif file to disk without touching PyMOL state."""
    cod_id = _validate_identifier(code)
    url = _COD_CIF_URL.format(code=cod_id)

    fetch_dir = cmd.get("fetch_path") or tempfile.gettempdir()
    if not os.path.isdir(fetch_dir) or not os.access(fetch_dir, os.W_OK):
        fetch_dir = tempfile.gettempdir()
    dest = os.path.join(fetch_dir, f"{cod_id}.cif")

    req = urllib.request.Request(url, headers={"User-Agent": "PyMOL-CCDC-Plugin/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"COD returned HTTP {exc.code} for {cod_id}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Failed to reach COD ({exc.reason})") from exc

    if not data.strip():
        raise RuntimeError(f"COD returned an empty response for {cod_id}")

    with open(dest, "wb") as fh:
        fh.write(data)
    return dest, url


def fetch_cod(code: str, name: str = "", state: int = 0, zoom: int = -1, quiet: int = 0):
    """Fetch an open-access crystal structure (.cif) from the Crystallography Open Database (COD).

    USAGE
        fetch_cod code [, name [, state [, zoom]]]
    """
    cod_id = _validate_identifier(code)
    obj_name = name.strip() or f"cod_{cod_id}"
    dest, url = _download_cod_cif(cod_id)

    cmd.load(dest, obj_name, state=int(state), zoom=int(zoom), quiet=int(quiet))
    if not int(quiet):
        print(f" fetch_cod: loaded {obj_name} from {url}")
    return obj_name


def fetch_ccdc(code: str, name: str = "", state: int = 0, zoom: int = -1, quiet: int = 0):
    """Fetch a crystal structure from CCDC (CSD Python API if licensed, else open Access Structures).

    USAGE
        fetch_ccdc refcode [, name [, state [, zoom]]]
    """
    refcode = _validate_identifier(code)
    obj_name = name.strip() or refcode

    if _has_ccdc_api():
        from ccdc.io import CrystalWriter, EntryReader

        reader = EntryReader("CSD")
        entry = reader.entry(refcode)
        tmp = tempfile.NamedTemporaryFile(suffix=".cif", prefix=f"{refcode}_", delete=False)
        tmp_path = tmp.name
        tmp.close()
        try:
            with CrystalWriter(tmp_path) as writer:
                writer.write(entry.crystal)
            cmd.load(tmp_path, obj_name, state=int(state), zoom=int(zoom), quiet=int(quiet))
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        if not int(quiet):
            print(f" fetch_ccdc: loaded {obj_name} via CCDC CSD Python API")
        return obj_name

    # No local CSD license: open the sanctioned CCDC Access Structures web portal.
    portal_url = _CCDC_ACCESS_URL.format(code=refcode)
    if not int(quiet):
        print(
            f" fetch_ccdc: CCDC CSD Python API ('ccdc') is not installed.\n"
            f" Opening CCDC Access Structures in browser: {portal_url}\n"
            f" Tip: download the .cif from Access Structures and open it with 'load <file>.cif',\n"
            f"      or use 'fetch_cod <id>' for open-access Crystallography Open Database structures."
        )
    webbrowser.open(portal_url)
    return None


def _open_gtk_dialog():
    import threading
    import gi

    gi.require_version("Adw", "1")
    gi.require_version("Gtk", "4.0")
    from gi.repository import Adw, GLib, Gtk
    from pymol import gui

    parent = gui.get_gtkwindow()
    dlg = Adw.Dialog(title="Fetch CCDC / COD Crystal", content_width=440)
    tv = Adw.ToolbarView()
    tv.add_top_bar(Adw.HeaderBar())

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    box.set_margin_start(16)
    box.set_margin_end(16)
    box.set_margin_top(12)
    box.set_margin_bottom(16)

    has_csd = _has_ccdc_api()
    info = Gtk.Label(
        label=(
            "CSD Python API detected — direct CCDC fetch enabled."
            if has_csd
            else "No local CCDC CSD Python API detected. CCDC queries open the official "
            "Access Structures portal in your browser; COD queries fetch open-access .cif files directly."
        ),
        wrap=True,
        xalign=0,
    )
    info.add_css_class("dim-label")
    box.append(info)

    grp = Adw.PreferencesGroup()
    source_row = Adw.ComboRow(title="Database")
    source_row.set_model(Gtk.StringList.new(["CCDC (CSD Refcode / ID)", "COD (Open-Access ID)"]))
    grp.add(source_row)

    code_row = Adw.EntryRow(title="Refcode or ID (e.g. ACANIL01 / 1000000)")
    grp.add(code_row)

    name_row = Adw.EntryRow(title="Object Name (optional)")
    grp.add(name_row)
    box.append(grp)

    status_lbl = Gtk.Label(label="", wrap=True, xalign=0)
    status_lbl.add_css_class("dim-label")
    box.append(status_lbl)

    btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)

    def _on_load_cif(_btn):
        fd = Gtk.FileDialog(title="Load Downloaded .cif")
        flt = Gtk.FileFilter()
        flt.set_name("CIF Crystal Files (*.cif)")
        flt.add_pattern("*.cif")
        fd.set_default_filter(flt)

        def _done(d, res):
            try:
                gf = d.open_finish(res)
            except GLib.Error:
                return
            path = gf.get_path()
            if path:
                cmd.load(path)
                dlg.close()

        fd.open(parent, None, _done)

    btn_local = Gtk.Button(label="Load .cif File…")
    btn_local.connect("clicked", _on_load_cif)
    btn_box.append(btn_local)

    btn_fetch = Gtk.Button(label="Fetch Structure")
    btn_fetch.add_css_class("suggested-action")

    def _on_fetch(_btn):
        code = code_row.get_text().strip()
        obj_name = name_row.get_text().strip()
        if not code:
            status_lbl.set_text("Please enter a CCDC refcode or COD ID.")
            return
        use_cod = source_row.get_selected() == 1
        btn_fetch.set_sensitive(False)
        status_lbl.set_text("Fetching structure…")

        def _worker():
            err = None
            downloaded = None
            try:
                if use_cod:
                    downloaded = _download_cod_cif(code)
            except Exception as exc:
                err = str(exc)

            def _finish():
                btn_fetch.set_sensitive(True)
                if err:
                    status_lbl.set_text(f"Error: {err}")
                    return GLib.SOURCE_REMOVE
                try:
                    if use_cod and downloaded is not None:
                        dest, _url = downloaded
                        oname = obj_name or f"cod_{_validate_identifier(code)}"
                        cmd.load(dest, oname, quiet=0)
                        dlg.close()
                    else:
                        res = fetch_ccdc(code, name=obj_name, quiet=0)
                        if res:
                            dlg.close()
                        else:
                            status_lbl.set_text(
                                "Opened CCDC Access Structures in browser. Download .cif then click 'Load .cif File…'."
                            )
                except Exception as load_exc:
                    status_lbl.set_text(f"Error: {load_exc}")
                return GLib.SOURCE_REMOVE

            GLib.idle_add(_finish)

        threading.Thread(target=_worker, daemon=True).start()

    btn_fetch.connect("clicked", _on_fetch)
    btn_box.append(btn_fetch)
    box.append(btn_box)

    tv.set_content(box)
    dlg.set_child(tv)
    dlg.present(parent)


def _open_qt_dialog():
    from pymol.Qt import QtWidgets

    code, ok = QtWidgets.QInputDialog.getText(
        None,
        "Fetch CCDC / COD Crystal",
        "Enter CCDC Refcode (e.g. ACANIL01) or prefix 'cod:' (e.g. cod:1000000):",
    )
    if not ok or not code.strip():
        return
    val = code.strip()
    try:
        if val.lower().startswith("cod:"):
            fetch_cod(val[4:])
        else:
            fetch_ccdc(val)
    except Exception as exc:
        QtWidgets.QMessageBox.warning(None, "Fetch CCDC / COD", str(exc))


def open_ccdc_dialog():
    """Open the CCDC / COD fetch dialog using the active PyMOL GUI toolkit."""
    from pymol import plugins

    if plugins.HAVE_GTK:
        return _open_gtk_dialog()
    return _open_qt_dialog()


if "fetch_ccdc" not in cmd.keyword:
    cmd.extend("fetch_ccdc", fetch_ccdc)
if "fetch_cod" not in cmd.keyword:
    cmd.extend("fetch_cod", fetch_cod)


def __init_plugin__(app=None):
    from pymol import plugins

    if plugins.HAVE_GTK:
        plugins.addmenuitemgtk("Fetch CCDC / COD Crystal...", open_ccdc_dialog)
    elif plugins.HAVE_QT:
        plugins.addmenuitemqt("Fetch CCDC / COD Crystal...", open_ccdc_dialog)
