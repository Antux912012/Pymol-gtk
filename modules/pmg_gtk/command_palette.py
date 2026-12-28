# SPDX-License-Identifier: BSD-3-Clause
"""Quick Command Palette / Fetcher (Ctrl+K) dynamically indexed from cmd.keyword."""

import inspect
import re

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, Gtk

_PDB_RE = re.compile(r"^[0-9][A-Za-z0-9]{3}$")
_AF_RE = re.compile(r"^AF-[A-Za-z0-9_-]+$", re.IGNORECASE)


def _first_doc_line(fn) -> str:
    doc = inspect.getdoc(fn) or ""
    for line in doc.splitlines():
        s = line.strip()
        if s and s.upper() not in ("DESCRIPTION", "USAGE", "ARGUMENTS", "NOTES", "SEE ALSO", "EXAMPLES"):
            return s[:120]
    return ""


def _signature_hint(fn) -> tuple[str, int]:
    try:
        sig = inspect.signature(fn)
        params = [
            p for name, p in sig.parameters.items()
            if not name.startswith("_") and name not in ("quiet", "self")
        ]
        req = sum(1 for p in params if p.default is inspect.Parameter.empty)
        names = [p.name for p in params[:4]]
        hint = ", ".join(names) + (", …" if len(params) > 4 else "")
        return hint, req
    except Exception:
        return "", 0


def show_command_palette(parent, cmd, on_insert_cli, on_run_cmd):
    """Present a Ctrl+K Quick Command Palette & PDB Fetcher."""
    dlg = Adw.Dialog(title="Command Palette", content_width=580, content_height=460)
    tv = Adw.ToolbarView()
    tv.add_top_bar(Adw.HeaderBar())

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.set_margin_start(14)
    box.set_margin_end(14)
    box.set_margin_top(8)
    box.set_margin_bottom(14)

    search = Gtk.SearchEntry(placeholder_text="Search PyMOL commands or enter a 4-char PDB ID (e.g. 1UBQ)…")
    box.append(search)

    scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
    listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
    listbox.add_css_class("boxed-list")
    scrolled.set_child(listbox)
    box.append(scrolled)
    tv.set_content(box)
    dlg.set_child(tv)

    # Index all cmd.keyword entries once
    entries = []
    for k, val in sorted(cmd.keyword.items()):
        fn = val[0] if isinstance(val, (tuple, list)) and val else val
        if k.startswith("_") or not callable(fn):
            continue
        hint, req_args = _signature_hint(fn)
        desc = _first_doc_line(fn)
        entries.append((k, hint, req_args, desc))

    def _activate_entry(k, req_args):
        dlg.close()
        if req_args == 0:
            on_run_cmd(k)
        else:
            on_insert_cli(f"{k} ")

    def _rebuild(*_args):
        while True:
            r = listbox.get_row_at_index(0)
            if r is None:
                break
            listbox.remove(r)

        q = search.get_text().strip()
        ql = q.lower()

        def _bg_fetch(fn, target_name):
            import threading
            from gi.repository import GLib

            def _done(err=None):
                n = 0
                try:
                    n = cmd.count_atoms(target_name)
                except Exception:
                    pass
                if n > 0:
                    try:
                        cmd.zoom(target_name, animate=0.4)
                    except Exception:
                        pass
                    parent.show_toast(f"Loaded {target_name} ({n:,} atoms)")
                elif err:
                    parent.show_toast(f"Fetch failed: {err}")
                if hasattr(parent, "_refresh_header_telemetry"):
                    parent._refresh_header_telemetry(force=True)
                if hasattr(parent, "viewport"):
                    parent.viewport.queue_draw()
                return False

            def _run():
                err = None
                try:
                    GLib.idle_add(lambda: (fn(), False)[1])
                except Exception as exc:
                    err = str(exc)
                GLib.idle_add(_done, err)

            parent.show_toast(f"Fetching {target_name}…")
            threading.Thread(target=_run, daemon=True).start()

        # Smart PDB / AlphaFold quick fetch
        if _PDB_RE.match(q):
            row = Adw.ActionRow(title=f"Fetch PDB: {q.upper()}", subtitle=f"fetch {q}, async=1")
            btn = Gtk.Button(label="Fetch")
            btn.add_css_class("suggested-action")
            btn.connect("clicked", lambda _b, code=q: (dlg.close(), _bg_fetch(lambda: cmd.fetch(code, code.upper(), async_=0), code.upper())))
            row.add_suffix(btn)
            row._on_enter = lambda code=q: (dlg.close(), _bg_fetch(lambda: cmd.fetch(code, code.upper(), async_=0), code.upper()))
            listbox.append(row)
        elif _AF_RE.match(q):
            af_url = f"https://alphafold.ebi.ac.uk/files/{q.upper()}-model_v4.cif"
            row = Adw.ActionRow(title=f"Fetch AlphaFold: {q.upper()}", subtitle=af_url)
            btn = Gtk.Button(label="Fetch")
            btn.add_css_class("suggested-action")
            btn.connect("clicked", lambda _b, u=af_url, n=q.upper(): (dlg.close(), _bg_fetch(lambda: cmd.load(u, n, async_=0), n)))
            row.add_suffix(btn)
            row._on_enter = lambda u=af_url, n=q.upper(): (dlg.close(), _bg_fetch(lambda: cmd.load(u, n, async_=0), n))
            listbox.append(row)

        matched = [
            e for e in entries
            if not ql or ql in e[0].lower() or ql in e[3].lower()
        ]
        # Prioritize prefix matches
        matched.sort(key=lambda e: (0 if e[0].lower().startswith(ql) else 1, e[0]))

        for k, hint, req_args, desc in matched[:40]:
            sig_txt = f"{k}({hint})" if hint else k
            row = Adw.ActionRow(title=sig_txt, subtitle=desc or "PyMOL command")
            row.set_use_markup(False)
            btn_ins = Gtk.Button(label="Insert", tooltip_text="Insert into PyMOL> prompt")
            btn_ins.connect("clicked", lambda _b, name=k: (dlg.close(), on_insert_cli(f"{name} ")))
            row.add_suffix(btn_ins)
            if req_args == 0:
                btn_run = Gtk.Button(label="Run")
                btn_run.add_css_class("suggested-action")
                btn_run.connect("clicked", lambda _b, name=k: (dlg.close(), on_run_cmd(name)))
                row.add_suffix(btn_run)
            row._on_enter = lambda name=k, ra=req_args: _activate_entry(name, ra)
            listbox.append(row)

        first = listbox.get_row_at_index(0)
        if first is not None:
            listbox.select_row(first)

    def _on_search_activate(_entry):
        sel = listbox.get_selected_row()
        if sel is not None and hasattr(sel, "_on_enter"):
            sel._on_enter()

    search.connect("search-changed", _rebuild)
    search.connect("activate", _on_search_activate)
    listbox.connect("row-activated", lambda _lb, r: r._on_enter() if hasattr(r, "_on_enter") else None)

    _rebuild()
    dlg.present(parent)
    search.grab_focus()
