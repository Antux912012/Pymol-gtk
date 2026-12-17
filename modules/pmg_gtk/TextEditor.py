# SPDX-License-Identifier: BSD-3-Clause
"""PyMOL script and pymolrc editor built on GtkSourceView 5 and Adw.Dialog."""

import os
import re

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
gi.require_version("GtkSource", "5")

from gi.repository import Adw, GLib, Gtk, GtkSource


def open_text_editor(parent, cmd, filepath=None):
    """Open a GtkSourceView 5 editor dialog for .pml / .py / pymolrc files."""
    title = os.path.basename(filepath) if filepath else "Script Editor"
    dlg = Adw.Dialog(title=title, content_width=680, content_height=520)

    tv = Adw.ToolbarView()
    hb = Adw.HeaderBar()

    btn_save = Gtk.Button(label="Save")
    btn_save.add_css_class("suggested-action")
    btn_run = Gtk.Button(label="Run Script")
    hb.pack_start(btn_run)
    hb.pack_end(btn_save)
    tv.add_top_bar(hb)

    buf = GtkSource.Buffer()
    lang_mgr = GtkSource.LanguageManager.get_default()
    if filepath and filepath.endswith(".py"):
        lang = lang_mgr.get_language("python3")
        if lang is not None:
            buf.set_language(lang)

    tag_comment = buf.create_tag("pml-comment", foreground="#64748b", style=2)
    tag_kw = buf.create_tag("pml-kw", foreground="#38bdf8", weight=700)
    tag_str = buf.create_tag("pml-str", foreground="#a3e635")

    _PML_KW = re.compile(
        r"\b(fetch|load|save|as|show|hide|color|util|select|set|unset|bg_color|"
        r"cartoon|sticks|spheres|surface|mesh|ray|png|zoom|center|orient|align|"
        r"super|cealign|scene|mset|mdo|viewport|reinitialize|python|run|cd)\b"
    )
    _PML_STR = re.compile(r"(\"[^\"]*\"|'[^']*')")

    def _highlight_pml(*_args):
        if filepath and filepath.endswith(".py"):
            return
        start, end = buf.get_bounds()
        buf.remove_all_tags(start, end)
        text = buf.get_text(start, end, True)
        offset = 0
        for line in text.splitlines(keepends=True):
            hash_pos = line.find("#")
            code_part = line[:hash_pos] if hash_pos >= 0 else line
            for m in _PML_KW.finditer(code_part):
                buf.apply_tag(tag_kw, buf.get_iter_at_offset(offset + m.start()), buf.get_iter_at_offset(offset + m.end()))
            for m in _PML_STR.finditer(code_part):
                buf.apply_tag(tag_str, buf.get_iter_at_offset(offset + m.start()), buf.get_iter_at_offset(offset + m.end()))
            if hash_pos >= 0:
                buf.apply_tag(tag_comment, buf.get_iter_at_offset(offset + hash_pos), buf.get_iter_at_offset(offset + len(line)))
            offset += len(line)

    if filepath and os.path.isfile(filepath):
        try:
            with open(filepath, "r", encoding="utf-8", errors="replace") as fh:
                buf.set_text(fh.read())
        except OSError:
            pass
    _highlight_pml()
    buf.connect("changed", _highlight_pml)

    view = GtkSource.View(
        buffer=buf,
        show_line_numbers=True,
        monospace=True,
        tab_width=4,
        insert_spaces_instead_of_tabs=True,
    )
    scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
    scrolled.set_child(view)
    tv.set_content(scrolled)

    def _get_text():
        start, end = buf.get_bounds()
        return buf.get_text(start, end, True)

    def _save_to(path):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(_get_text())
        if hasattr(parent, "show_toast"):
            parent.show_toast(f"Saved {os.path.basename(path)}")

    def _on_save(_btn):
        if filepath:
            _save_to(filepath)
            return
        fdlg = Gtk.FileDialog(title="Save Script", initial_name="script.pml")

        def _done(d, res):
            try:
                gf = d.save_finish(res)
            except GLib.Error:
                return
            p = gf.get_path()
            if p:
                _save_to(p)

        fdlg.save(parent, None, _done)

    def _on_run(_btn):
        text = _get_text()
        if filepath and filepath.endswith((".py", ".pym")):
            cmd.run(filepath)
        else:
            for line in text.splitlines():
                s = line.strip()
                if s and not s.startswith("#"):
                    cmd.do(s)
        if hasattr(parent, "viewport"):
            parent.viewport.queue_draw()

    btn_save.connect("clicked", _on_save)
    btn_run.connect("clicked", _on_run)

    dlg.set_child(tv)
    dlg.present(parent)
