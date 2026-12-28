# SPDX-License-Identifier: BSD-3-Clause
"""Advanced .pdb Preview/Editor and Python Script Editor with GtkSource 5 Autocompletion."""

import keyword
import os

import gi

gi.require_version("Adw", "1")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
gi.require_version("GObject", "2.0")
gi.require_version("Gtk", "4.0")
gi.require_version("GtkSource", "5")

from gi.repository import Adw, Gio, GLib, GObject, Gtk, GtkSource

_PYMOL_SELECTIONS = (
    "all", "polymer", "protein", "nucleic", "organic", "inorganic", "solvent",
    "backbone", "sidechain", "chain", "resn", "resi", "name", "elem", "hetatm",
    "hydro", "present", "enabled", "visible", "sele", "within", "around", "byres",
)

_PY_BUILTINS = (
    "print", "len", "range", "list", "dict", "set", "tuple", "str", "int", "float",
    "bool", "enumerate", "zip", "sorted", "min", "max", "sum", "round", "open",
)


class _CompletionItem(GObject.Object, GtkSource.CompletionProposal):
    """Single completion suggestion for PyMOL Python scripting."""

    def __init__(self, label: str, kind: str):
        super().__init__()
        self.label = label
        self.kind = kind

    def do_get_typed_text(self) -> str:
        return self.label


class PyMOLPythonCompletionProvider(GObject.Object, GtkSource.CompletionProvider):
    """Dynamic GtkSourceView 5 autocompletion provider for Python + pymol.cmd."""

    def __init__(self, cmd):
        super().__init__()
        self._cmd = cmd
        self._entries: list[tuple[str, str]] = []
        self._refresh_entries()

    def _refresh_entries(self):
        seen = set()
        entries = []
        for kw in sorted(keyword.kwlist):
            if kw not in seen:
                seen.add(kw)
                entries.append((kw, "keyword"))
        for bi in sorted(_PY_BUILTINS):
            if bi not in seen:
                seen.add(bi)
                entries.append((bi, "builtin"))
        for sel in _PYMOL_SELECTIONS:
            if sel not in seen:
                seen.add(sel)
                entries.append((sel, "selection"))
        try:
            for name in sorted(self._cmd.keyword.keys()):
                if not name.startswith("_") and name not in seen:
                    seen.add(name)
                    entries.append((f"cmd.{name}", "pymol"))
                    entries.append((name, "pymol"))
        except Exception:
            pass
        try:
            for name in sorted(dir(self._cmd)):
                if not name.startswith("_") and name not in seen:
                    full = f"cmd.{name}"
                    if full not in seen:
                        seen.add(full)
                        entries.append((full, "cmd"))
        except Exception:
            pass
        self._entries = entries

    def do_get_title(self) -> str:
        return "PyMOL & Python"

    def do_get_priority(self, _context) -> int:
        return 100

    def do_populate(self, context, _cancellable):
        # Extract the active identifier prefix before the cursor
        has_bounds, start, end = context.get_bounds()
        if not has_bounds:
            return Gio.ListStore.new(_CompletionItem)
        buf = context.get_buffer()
        line_start = start.copy()
        line_start.set_line_offset(0)
        line_text = buf.get_text(line_start, end, False)
        prefix = ""
        for ch in reversed(line_text):
            if ch.isalnum() or ch in ("_", "."):
                prefix = ch + prefix
            else:
                break
        if len(prefix) < 1:
            return Gio.ListStore.new(_CompletionItem)

        store = Gio.ListStore.new(_CompletionItem)
        pl = prefix.lower()
        count = 0
        for label, kind in self._entries:
            if label.lower().startswith(pl):
                store.append(_CompletionItem(label, kind))
                count += 1
                if count >= 40:
                    break
        return store

    def do_display(self, _context, proposal, cell):
        col = cell.get_column()
        if col == GtkSource.CompletionColumn.TYPED_TEXT:
            cell.set_text(proposal.label)
        elif col == GtkSource.CompletionColumn.COMMENT:
            cell.set_text(proposal.kind)

    def do_activate(self, context, proposal):
        has_bounds, _start, end = context.get_bounds()
        if not has_bounds:
            return
        buf = context.get_buffer()
        line_start = end.copy()
        line_start.set_line_offset(0)
        line_text = buf.get_text(line_start, end, False)
        prefix_len = 0
        for ch in reversed(line_text):
            if ch.isalnum() or ch in ("_", "."):
                prefix_len += 1
            else:
                break
        rep_start = end.copy()
        rep_start.backward_chars(prefix_len)
        buf.begin_user_action()
        buf.delete(rep_start, end)
        buf.insert(rep_start, proposal.label)
        buf.end_user_action()


def show_pdb_python_editor(gui):
    """Open the dual-tab Advanced .pdb Preview/Editor & Python Script Studio."""
    win = Adw.Window(title="PDB & Python Studio", transient_for=gui)
    win.set_default_size(940, 640)

    tv = Adw.ToolbarView()
    hb = Adw.HeaderBar()

    stack = Adw.ViewStack()
    switcher = Adw.ViewSwitcher(stack=stack, policy=Adw.ViewSwitcherPolicy.WIDE)
    hb.set_title_widget(switcher)
    tv.add_top_bar(hb)

    lang_mgr = GtkSource.LanguageManager.get_default()
    scheme_mgr = GtkSource.StyleSchemeManager.get_default()
    adw_dark = Adw.StyleManager.get_default().get_dark()
    scheme = scheme_mgr.get_scheme("Adwaita-dark" if adw_dark else "Adwaita")

    # ------------------------------------------------------------------
    # Tab 1: Advanced .pdb Preview & Live Editor
    # ------------------------------------------------------------------
    pdb_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    pdb_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    pdb_bar.set_margin_start(10)
    pdb_bar.set_margin_end(10)
    pdb_bar.set_margin_top(8)

    pdb_stats = Gtk.Label(label="No structure loaded", xalign=0, hexpand=True)
    pdb_stats.add_css_class("dim-label")
    pdb_stats.add_css_class("numeric")

    pdb_filter = Gtk.SearchEntry(placeholder_text="Filter ATOM / HETATM / chain…")
    pdb_filter.set_width_chars(24)

    btn_reload_pdb = Gtk.Button(label="Reload from 3D")
    btn_apply_pdb = Gtk.Button(label="Apply to 3D")
    btn_apply_pdb.add_css_class("suggested-action")
    btn_save_pdb = Gtk.Button(label="Save .pdb…")

    for w in (pdb_stats, pdb_filter, btn_reload_pdb, btn_apply_pdb, btn_save_pdb):
        pdb_bar.append(w)
    pdb_box.append(pdb_bar)

    pdb_buf = GtkSource.Buffer()
    if scheme is not None:
        pdb_buf.set_style_scheme(scheme)
    pdb_view = GtkSource.View(
        buffer=pdb_buf,
        show_line_numbers=True,
        monospace=True,
        wrap_mode=Gtk.WrapMode.NONE,
        tab_width=4,
    )
    pdb_sc = Gtk.ScrolledWindow(child=pdb_view, vexpand=True, hexpand=True)
    pdb_box.append(pdb_sc)

    pdb_cache = {"raw": "", "obj": "edited_pdb"}

    def _update_pdb_stats(text: str):
        n_atom = n_het = n_rem = 0
        chains = set()
        for ln in text.splitlines():
            if ln.startswith("ATOM  "):
                n_atom += 1
                if len(ln) > 21 and ln[21].strip():
                    chains.add(ln[21])
            elif ln.startswith("HETATM"):
                n_het += 1
            elif ln.startswith("REMARK"):
                n_rem += 1
        pdb_stats.set_text(
            f"{n_atom:,} ATOM · {n_het:,} HETATM · {n_rem} REMARK · {len(chains)} chains"
        )

    def _reload_pdb(*_args):
        objs = gui.cmd.get_names("public_objects") or []
        if not objs:
            pdb_cache["raw"] = ""
            pdb_buf.set_text("# Load a structure in the 3D viewport, then click Reload from 3D.\n")
            pdb_stats.set_text("No structure loaded")
            return
        target = objs[0]
        pdb_cache["obj"] = target
        try:
            raw = gui.cmd.get_pdbstr(target)
        except Exception as exc:
            raw = f"# Failed to export PDB string: {exc}\n"
        pdb_cache["raw"] = raw
        pdb_filter.set_text("")
        pdb_buf.set_text(raw)
        _update_pdb_stats(raw)

    def _filter_pdb(*_args):
        q = pdb_filter.get_text().strip().upper()
        raw = pdb_cache["raw"]
        if not q:
            pdb_buf.set_text(raw)
            btn_apply_pdb.set_sensitive(True)
            btn_apply_pdb.set_tooltip_text("Replace the 3D object with the edited PDB text")
            _update_pdb_stats(raw)
            return
        filtered = "\n".join(ln for ln in raw.splitlines() if q in ln.upper())
        pdb_buf.set_text(filtered)
        btn_apply_pdb.set_sensitive(False)
        btn_apply_pdb.set_tooltip_text("Clear filter before applying to 3D to avoid deleting hidden lines")
        _update_pdb_stats(filtered)

    def _apply_pdb(*_args):
        if pdb_filter.get_text().strip():
            gui.show_toast("Clear the filter before applying edits to 3D")
            return
        start, end = pdb_buf.get_bounds()
        text = pdb_buf.get_text(start, end, True)
        if not text.strip():
            gui.show_toast("PDB buffer is empty")
            return
        obj = pdb_cache["obj"] or "edited_pdb"
        tmp_obj = "__pymol_gtk_pdb_edit_tmp__"

        def _gl():
            gui.cmd.delete(tmp_obj)
            gui.cmd.read_pdbstr(text, tmp_obj)
            n = gui.cmd.count_atoms(tmp_obj)
            if n <= 0:
                gui.cmd.delete(tmp_obj)
                raise ValueError("Edited PDB text produced 0 atoms; original object preserved.")
            gui.cmd.delete(obj)
            gui.cmd.set_name(tmp_obj, obj)
            gui.cmd.show("cartoon", f"({obj}) and polymer")
            gui.cmd.orient(obj)

        try:
            gui._call_with_opengl_context(_gl)
            gui.viewport.queue_draw()
            gui.show_toast(f"Applied PDB edits to {obj}")
        except Exception as exc:
            gui.show_toast(f"PDB apply failed: {exc}")

    def _save_pdb(*_args):
        dlg = Gtk.FileDialog(title="Save PDB File", initial_name=f"{pdb_cache['obj']}.pdb")
        def _done(d, res):
            try:
                f = d.save_finish(res)
                path = f.get_path()
                if not path:
                    gui.show_toast("Save failed: non-local file path is not supported")
                    return
                start, end = pdb_buf.get_bounds()
                text = pdb_buf.get_text(start, end, True)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(text)
                gui.show_toast(f"Saved {os.path.basename(path)}")
            except (GLib.Error, OSError) as exc:
                if not isinstance(exc, GLib.Error):
                    gui.show_toast(f"Save failed: {exc}")
        dlg.save(win, None, _done)

    btn_reload_pdb.connect("clicked", _reload_pdb)
    btn_apply_pdb.connect("clicked", _apply_pdb)
    btn_save_pdb.connect("clicked", _save_pdb)
    pdb_filter.connect("search-changed", _filter_pdb)
    _reload_pdb()

    # ------------------------------------------------------------------
    # Tab 2: Python Script Editor with Live Autocompletion
    # ------------------------------------------------------------------
    py_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    py_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    py_bar.set_margin_start(10)
    py_bar.set_margin_end(10)
    py_bar.set_margin_top(8)

    py_hint = Gtk.Label(
        label="Python 3 · Ctrl+Space for PyMOL &amp; Python autocompletion · `cmd` is pre-bound",
        use_markup=True,
        xalign=0,
        hexpand=True,
    )
    py_hint.add_css_class("dim-label")

    btn_open_py = Gtk.Button(label="Open .py…")
    btn_save_py = Gtk.Button(label="Save .py…")
    btn_run_py = Gtk.Button(label="Run in 3D")
    btn_run_py.add_css_class("suggested-action")
    for w in (py_hint, btn_open_py, btn_save_py, btn_run_py):
        py_bar.append(w)
    py_box.append(py_bar)

    py_buf = GtkSource.Buffer()
    py_lang = lang_mgr.get_language("python3")
    if py_lang is not None:
        py_buf.set_language(py_lang)
    if scheme is not None:
        py_buf.set_style_scheme(scheme)
    py_buf.set_text(
        "# PyMOL-GTK Python Script — press Ctrl+Space for autocompletion\n"
        "from pymol import cmd\n\n"
        "cmd.show('cartoon', 'polymer')\n"
        "cmd.color('cyan', 'polymer')\n"
        "cmd.orient()\n"
    )

    py_view = GtkSource.View(
        buffer=py_buf,
        show_line_numbers=True,
        highlight_current_line=True,
        auto_indent=True,
        indent_width=4,
        tab_width=4,
        insert_spaces_instead_of_tabs=True,
        monospace=True,
    )
    try:
        comp = py_view.get_completion()
        comp.add_provider(PyMOLPythonCompletionProvider(gui.cmd))
    except Exception as exc:
        print(f"Completion setup warning: {exc}")

    py_sc = Gtk.ScrolledWindow(child=py_view, vexpand=True, hexpand=True)
    py_box.append(py_sc)

    def _run_py(*_args):
        start, end = py_buf.get_bounds()
        code = py_buf.get_text(start, end, True)
        ns = {"cmd": gui.cmd, "__name__": "__main__"}
        try:
            def _exec():
                exec(compile(code, "<pymol-gtk-script>", "exec"), ns, ns)
            gui._call_with_opengl_context(_exec)
            gui.viewport.queue_draw()
            gui.show_toast("Executed Python script in 3D viewport")
        except Exception as exc:
            gui.show_toast(f"Script error: {exc}")
            gui._append_log(f"[Python Studio Error] {exc}\n")

    def _open_py(*_args):
        dlg = Gtk.FileDialog(title="Open Python Script")
        def _done(d, res):
            try:
                f = d.open_finish(res)
                path = f.get_path()
                if not path:
                    gui.show_toast("Open failed: non-local file path is not supported")
                    return
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    py_buf.set_text(fh.read())
            except (GLib.Error, OSError) as exc:
                if not isinstance(exc, GLib.Error):
                    gui.show_toast(f"Open failed: {exc}")
        dlg.open(win, None, _done)

    def _save_py(*_args):
        dlg = Gtk.FileDialog(title="Save Python Script", initial_name="script.py")
        def _done(d, res):
            try:
                f = d.save_finish(res)
                path = f.get_path()
                if not path:
                    gui.show_toast("Save failed: non-local file path is not supported")
                    return
                start, end = py_buf.get_bounds()
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(py_buf.get_text(start, end, True))
                gui.show_toast(f"Saved {os.path.basename(path)}")
            except (GLib.Error, OSError) as exc:
                if not isinstance(exc, GLib.Error):
                    gui.show_toast(f"Save failed: {exc}")
        dlg.save(win, None, _done)

    btn_run_py.connect("clicked", _run_py)
    btn_open_py.connect("clicked", _open_py)
    btn_save_py.connect("clicked", _save_py)

    stack.add_titled_with_icon(pdb_box, "pdb", "PDB Preview", "text-x-generic-symbolic")
    stack.add_titled_with_icon(py_box, "python", "Python Editor", "applications-engineering-symbolic")

    tv.set_content(stack)
    win.set_content(tv)
    win.present()
