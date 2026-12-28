# SPDX-License-Identifier: BSD-3-Clause
"""Full-featured Libadwaita Plugin Manager dialog for PyMOL-GTK."""

from urllib.parse import urlsplit

import gi

gi.require_version("Adw", "1")
gi.require_version("GLib", "2.0")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, GLib, Gtk
from pymol import plugins as pymol_plugins
from pymol.plugins import installation, repository


def show_plugin_manager_dialog(parent):
    """Present installed PyMOL plugins with search, autoload, info, install, and uninstall."""
    dlg = Adw.Dialog(title="Plugin Manager", content_width=600, content_height=560)
    tv = Adw.ToolbarView()
    hb = Adw.HeaderBar()

    btn_install_file = Gtk.Button(label="Install File…")
    btn_install_url = Gtk.Button(label="Install URL…")
    hb.pack_start(btn_install_file)
    hb.pack_start(btn_install_url)
    tv.add_top_bar(hb)

    outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    outer.set_margin_start(14)
    outer.set_margin_end(14)
    outer.set_margin_top(10)
    outer.set_margin_bottom(14)

    search = Gtk.SearchEntry(placeholder_text="Filter installed plugins…")
    outer.append(search)

    scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
    listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
    listbox.add_css_class("boxed-list")
    scrolled.set_child(listbox)
    outer.append(scrolled)
    tv.set_content(outer)

    def _show_info(info):
        ver = ""
        try:
            ver = info.get_version() or ""
        except Exception:
            pass
        doc = ""
        try:
            doc = info.get_docstring() or ""
        except Exception:
            pass
        body = f"Module: {info.mod_name}\nFile: {info.filename}\n"
        if ver:
            body += f"Version: {ver}\n"
        if getattr(info, "commands", None):
            body += f"Commands: {', '.join(info.commands)}\n"
        if doc:
            body += f"\n{doc[:600]}"
        alert = Adw.AlertDialog(heading=str(info.name), body=body)
        alert.add_response("ok", "OK")
        alert.present(dlg)

    def _rebuild(*_args):
        while True:
            r = listbox.get_row_at_index(0)
            if r is None:
                break
            listbox.remove(r)

        query = search.get_text().strip().lower()
        for name, info in sorted(pymol_plugins.plugins.items()):
            if query and query not in str(name).lower():
                continue
            ver = ""
            try:
                ver = info.get_version() or ""
            except Exception:
                pass
            sub = f"v{ver} · " if ver else ""
            sub += str(getattr(info, "filename", "") or "Built-in / Startup")
            row = Adw.ActionRow(title=str(name), subtitle=sub)
            row.set_use_markup(False)

            sw_auto = Gtk.Switch(
                active=bool(getattr(info, "autoload", False)),
                valign=Gtk.Align.CENTER,
                tooltip_text="Load on startup",
            )

            def _on_auto(sw, _p, inf=info):
                inf.autoload = sw.get_active()
                try:
                    pymol_plugins.pref_save(quiet=1)
                except Exception:
                    pass

            sw_auto.connect("notify::active", _on_auto)

            def _on_load(_b, inf=info):
                if inf.load() is False and hasattr(parent, "show_toast"):
                    parent.show_toast(f"Failed to load plugin: {inf.name}")
                _rebuild()

            btn_load = Gtk.Button(label="Loaded" if info.loaded else "Load", sensitive=not info.loaded)
            btn_load.connect("clicked", _on_load)

            btn_info = Gtk.Button(icon_name="help-about-symbolic", tooltip_text="Plugin Info")
            btn_info.add_css_class("flat")
            btn_info.connect("clicked", lambda _b, inf=info: _show_info(inf))

            btn_del = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Uninstall")
            btn_del.add_css_class("flat")
            btn_del.connect("clicked", lambda _b, inf=info: (inf.uninstall(parent), _rebuild()))

            row.add_suffix(sw_auto)
            row.add_suffix(btn_load)
            row.add_suffix(btn_info)
            row.add_suffix(btn_del)
            listbox.append(row)

    def _on_install_file(_btn):
        fdlg = Gtk.FileDialog(title="Install PyMOL Plugin (.py, .zip, .tar.gz)")

        def _done(d, res):
            try:
                gf = d.open_finish(res)
            except GLib.Error:
                return
            path = gf.get_path()
            if path:
                installation.installPluginFromFile(path)
                _rebuild()

        fdlg.open(parent, None, _done)

    def _on_install_url(_btn):
        entry = Gtk.Entry(placeholder_text="https://raw.githubusercontent.com/.../plugin.py")
        alert = Adw.AlertDialog(
            heading="Install Plugin from HTTPS URL",
            body="Only install plugins from trusted sources. Installing a plugin executes Python code with application permissions.",
        )
        alert.set_extra_child(entry)
        alert.add_response("cancel", "Cancel")
        alert.add_response("install", "Install")
        alert.set_default_response("install")

        def _resp(_a, r):
            url = entry.get_text().strip()
            if r == "install" and url:
                parsed = urlsplit(url)
                if parsed.scheme != "https" or not parsed.netloc:
                    err = Adw.AlertDialog(
                        heading="Blocked URL",
                        body="Only valid https:// URLs are permitted for remote plugin installation.",
                    )
                    err.add_response("ok", "OK")
                    err.present(dlg)
                    return
                try:
                    fname = repository.fetchscript(url, run=0)
                    if fname:
                        installation.installPluginFromFile(fname)
                        _rebuild()
                except Exception as exc:
                    err = Adw.AlertDialog(heading="Install Error", body=str(exc))
                    err.add_response("ok", "OK")
                    err.present(dlg)

        alert.connect("response", _resp)
        alert.present(dlg)

    btn_install_file.connect("clicked", _on_install_file)
    btn_install_url.connect("clicked", _on_install_url)
    search.connect("search-changed", _rebuild)

    _rebuild()
    dlg.set_child(tv)
    dlg.present(parent)
