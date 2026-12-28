# SPDX-License-Identifier: BSD-3-Clause
"""Tkinter dialog shims routing legacy PyMOL plugin calls to Libadwaita / Gtk.FileDialog."""

import importlib.abc
import importlib.util
import sys
import types

import gi

gi.require_version("Adw", "1")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, Gio, GLib, Gtk


def _get_parent():
    try:
        from pmg_gtk.pymol_gtk_gui import window
        return window
    except Exception:
        return None


def _run_modal_alert(heading, body, buttons, default_id=None, close_response=None, entry_widget=None):
    """Run an Adw.AlertDialog synchronously using a nested GLib.MainLoop."""
    loop = GLib.MainLoop.new(None, False)
    result = {"response": None}

    dlg = Adw.AlertDialog(heading=str(heading or ""), body=str(body or ""))
    if entry_widget is not None:
        dlg.set_extra_child(entry_widget)
    for resp_id, label in buttons:
        dlg.add_response(resp_id, label)
    if default_id:
        dlg.set_default_response(default_id)
    if close_response:
        dlg.set_close_response(close_response)

    def _on_response(_d, resp):
        result["response"] = resp
        if loop.is_running():
            loop.quit()

    dlg.connect("response", _on_response)
    dlg.present(_get_parent())
    loop.run()
    return result["response"]


def showinfo(title="", message="", **_kw):
    _run_modal_alert(title, message, [("ok", "OK")], default_id="ok")
    return "ok"


def showwarning(title="", message="", **_kw):
    return showinfo(title, message)


def showerror(title="", message="", **_kw):
    return showinfo(title, message)


def askyesno(title="", message="", **_kw):
    return _run_modal_alert(title, message, [("no", "No"), ("yes", "Yes")], default_id="yes") == "yes"


def askokcancel(title="", message="", **_kw):
    return _run_modal_alert(title, message, [("cancel", "Cancel"), ("ok", "OK")], default_id="ok") == "ok"


def askquestion(title="", message="", **_kw):
    return "yes" if askyesno(title, message) else "no"


def askretrycancel(title="", message="", **_kw):
    return _run_modal_alert(title, message, [("cancel", "Cancel"), ("retry", "Retry")], default_id="retry") == "retry"


def askyesnocancel(title="", message="", **_kw):
    r = _run_modal_alert(
        title, message, [("cancel", "Cancel"), ("no", "No"), ("yes", "Yes")],
        default_id="yes", close_response="cancel",
    )
    if r in ("cancel", "close", None):
        return None
    return r == "yes"


def _apply_filetypes(fdlg: Gtk.FileDialog, filetypes):
    if not filetypes:
        return
    filters = Gio.ListStore.new(Gtk.FileFilter)
    for entry in filetypes:
        if not isinstance(entry, (tuple, list)) or len(entry) != 2:
            continue
        desc, patterns = entry
        flt = Gtk.FileFilter()
        flt.set_name(str(desc))
        pats = patterns.split() if isinstance(patterns, str) else list(patterns)
        for pat in pats:
            flt.add_pattern(pat)
        filters.append(flt)
    if filters.get_n_items() > 0:
        fdlg.set_filters(filters)


def _run_file_dialog(mode, title="Select File", initialdir=None, initialfile=None, filetypes=None, **_kw):
    loop = GLib.MainLoop.new(None, False)
    out = {"value": "" if mode != "open_multiple" else ()}

    fdlg = Gtk.FileDialog(title=str(title or "Select File"))
    if initialdir:
        fdlg.set_initial_folder(Gio.File.new_for_path(str(initialdir)))
    if initialfile:
        fdlg.set_initial_name(str(initialfile))
    _apply_filetypes(fdlg, filetypes)

    parent = _get_parent()

    def _done(d, res):
        try:
            if mode == "open":
                gf = d.open_finish(res)
                out["value"] = gf.get_path() or ""
            elif mode == "open_multiple":
                glist = d.open_multiple_finish(res)
                out["value"] = tuple(
                    glist.get_item(i).get_path()
                    for i in range(glist.get_n_items())
                    if glist.get_item(i).get_path()
                )
            elif mode == "save":
                gf = d.save_finish(res)
                out["value"] = gf.get_path() or ""
            elif mode == "folder":
                gf = d.select_folder_finish(res)
                out["value"] = gf.get_path() or ""
        except GLib.Error:
            pass
        if loop.is_running():
            loop.quit()

    if mode == "open":
        fdlg.open(parent, None, _done)
    elif mode == "open_multiple":
        fdlg.open_multiple(parent, None, _done)
    elif mode == "save":
        fdlg.save(parent, None, _done)
    elif mode == "folder":
        fdlg.select_folder(parent, None, _done)

    loop.run()
    return out["value"]


def askopenfilename(**kw):
    return _run_file_dialog("open", **kw)


def askopenfilenames(**kw):
    return _run_file_dialog("open_multiple", **kw)


def asksaveasfilename(**kw):
    return _run_file_dialog("save", **kw)


def askdirectory(**kw):
    return _run_file_dialog("folder", **kw)


def askstring(title="", prompt="", initialvalue="", **_kw):
    entry = Gtk.Entry(text=str(initialvalue or ""))
    resp = _run_modal_alert(
        title, prompt, [("cancel", "Cancel"), ("ok", "OK")], default_id="ok", entry_widget=entry
    )
    return entry.get_text() if resp == "ok" else None


def askinteger(title="", prompt="", initialvalue="", **_kw):
    val = askstring(title, prompt, initialvalue=initialvalue)
    if val is None:
        return None
    try:
        return int(val)
    except ValueError:
        return None


def askfloat(title="", prompt="", initialvalue="", **_kw):
    val = askstring(title, prompt, initialvalue=initialvalue)
    if val is None:
        return None
    try:
        return float(val)
    except ValueError:
        return None


def _build_submodules():
    mb = types.ModuleType("tkinter.messagebox")
    for fn in (showinfo, showwarning, showerror, askyesno, askokcancel, askquestion, askretrycancel, askyesnocancel):
        setattr(mb, fn.__name__, fn)

    fd = types.ModuleType("tkinter.filedialog")
    for fn in (askopenfilename, askopenfilenames, asksaveasfilename, askdirectory):
        setattr(fd, fn.__name__, fn)

    sd = types.ModuleType("tkinter.simpledialog")
    for fn in (askstring, askinteger, askfloat):
        setattr(sd, fn.__name__, fn)

    return mb, fd, sd


class _MimicTkLoader(importlib.abc.Loader):
    def __init__(self, mod):
        self._mod = mod

    def create_module(self, spec):
        return self._mod

    def exec_module(self, module):
        pass


class _MimicTkFinder(importlib.abc.MetaPathFinder):
    def __init__(self, mapping):
        self._mapping = mapping

    def find_spec(self, fullname, path, target=None):
        mod = self._mapping.get(fullname)
        if mod is None:
            return None
        is_pkg = fullname == "tkinter"
        return importlib.util.spec_from_loader(fullname, _MimicTkLoader(mod), is_package=is_pkg)


def install_tk_shims():
    """Register tkinter / tkMessageBox / tkFileDialog / tkSimpleDialog shims."""
    mb, fd, sd = _build_submodules()

    tk_pkg = sys.modules.get("tkinter")
    if tk_pkg is None:
        tk_pkg = types.ModuleType("tkinter")
        tk_pkg.__path__ = []
        sys.modules["tkinter"] = tk_pkg

    tk_pkg.messagebox = mb
    tk_pkg.filedialog = fd
    tk_pkg.simpledialog = sd

    mapping = {
        "tkinter": tk_pkg,
        "tkinter.messagebox": mb,
        "tkinter.filedialog": fd,
        "tkinter.simpledialog": sd,
        "tkMessageBox": mb,
        "tkFileDialog": fd,
        "tkSimpleDialog": sd,
    }
    for name, mod in mapping.items():
        sys.modules[name] = mod

    if not any(isinstance(f, _MimicTkFinder) for f in sys.meta_path):
        sys.meta_path.insert(0, _MimicTkFinder(mapping))
