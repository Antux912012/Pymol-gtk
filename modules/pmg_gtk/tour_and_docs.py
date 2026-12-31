# SPDX-License-Identifier: BSD-3-Clause
"""Interactive SilMOriL Guided Tour and Dynamic Complete Command Reference."""

import inspect

import gi

gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, Gdk, Gtk

from .constants import APP_NAME


def show_command_reference(parent, cmd, on_insert_cli, on_run_cmd):
    """Present the complete PyMOL command reference generated from cmd.keyword."""
    dlg = Adw.Dialog(title="PyMOL Command Reference", content_width=860, content_height=580)

    split = Adw.NavigationSplitView()
    split.set_min_sidebar_width(250)
    split.set_max_sidebar_width(320)

    # Sidebar: Search + All cmd.keyword commands
    sb_tv = Adw.ToolbarView()
    sb_tv.add_top_bar(Adw.HeaderBar())
    sb_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    sb_box.set_margin_start(8)
    sb_box.set_margin_end(8)
    sb_box.set_margin_bottom(8)

    search = Gtk.SearchEntry(placeholder_text="Filter all PyMOL commands…")
    sb_box.append(search)

    scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
    listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
    scrolled.set_child(listbox)
    sb_box.append(scrolled)
    sb_tv.set_content(sb_box)
    split.set_sidebar(Adw.NavigationPage.new(sb_tv, "Commands"))

    # Detail pane
    det_tv = Adw.ToolbarView()
    det_hb = Adw.HeaderBar()
    btn_insert = Gtk.Button(label="Insert in PyMOL>")
    btn_insert.add_css_class("suggested-action")
    det_hb.pack_end(btn_insert)
    det_tv.add_top_bar(det_hb)

    det_scroll = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
    det_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    det_box.set_margin_start(18)
    det_box.set_margin_end(18)
    det_box.set_margin_top(14)
    det_box.set_margin_bottom(18)

    lbl_cmd = Gtk.Label(xalign=0, wrap=True, selectable=True)
    lbl_cmd.add_css_class("title-2")
    lbl_doc = Gtk.Label(xalign=0, yalign=0, wrap=True, selectable=True)
    lbl_doc.add_css_class("pymol-log")
    det_box.append(lbl_cmd)
    det_box.append(lbl_doc)
    det_scroll.set_child(det_box)
    det_tv.set_content(det_scroll)
    split.set_content(Adw.NavigationPage.new(det_tv, "Documentation"))

    selected_name = {"name": ""}

    def _select_cmd(name, fn):
        selected_name["name"] = name
        try:
            sig = inspect.signature(fn)
            params = [
                str(p) for pname, p in sig.parameters.items()
                if not pname.startswith("_") and pname not in ("quiet", "self")
            ]
            sig_str = "(" + ", ".join(params) + ")"
        except Exception:
            sig_str = "()"
        lbl_cmd.set_text(f"{name}{sig_str}")
        doc = inspect.getdoc(fn) or "No documentation available."
        lbl_doc.set_text(doc)

    btn_insert.connect(
        "clicked",
        lambda _b: (dlg.close(), on_insert_cli(f"{selected_name['name']} ")) if selected_name["name"] else None,
    )

    all_cmds = []
    for k, val in sorted(cmd.keyword.items()):
        if k.startswith("_"):
            continue
        fn = val[0] if isinstance(val, (tuple, list)) and val else val
        if callable(fn):
            all_cmds.append((k, fn))

    def _rebuild(*_a):
        while True:
            r = listbox.get_row_at_index(0)
            if r is None:
                break
            listbox.remove(r)
        q = search.get_text().strip().lower()
        first_pair = None
        for k, fn in all_cmds:
            if q and q not in k.lower():
                continue
            lbl = Gtk.Label(label=k, xalign=0)
            lbl.set_margin_start(6)
            lbl.set_margin_end(6)
            lbl.set_margin_top(4)
            lbl.set_margin_bottom(4)
            row = Gtk.ListBoxRow()
            row.set_child(lbl)
            row._cmd_pair = (k, fn)
            listbox.append(row)
            if first_pair is None:
                first_pair = (k, fn)
        if first_pair is not None:
            _select_cmd(*first_pair)
        else:
            selected_name["name"] = ""
            lbl_cmd.set_text("No matching commands")
            lbl_doc.set_text("")

    listbox.connect("row-selected", lambda _lb, r: _select_cmd(*r._cmd_pair) if r and hasattr(r, "_cmd_pair") else None)
    search.connect("search-changed", _rebuild)
    _rebuild()

    dlg.set_child(split)
    dlg.present(parent)


def build_guided_tour_card(win) -> Gtk.Widget:
    """Create a non-blocking floating Guided Tour card overlaid on the 3D viewport."""
    steps = [
        (
            f"1 / 6 · Welcome to {APP_NAME}",
            f"{APP_NAME} pairs PyMOL's native OpenGL 3D viewport with a fast GNOME/Libadwaita shell. "
            "Let's load a sample peptide so you can test the interface live.",
            "Load Sample Peptide",
            "fab ACDEFGHIK, tour_pep; orient; as cartoon; util.cbc",
        ),
        (
            "2 / 6 · Quick Style & Representations",
            "Use the Quick Style button (palette icon in the header bar) to switch representations "
            "(Cartoon, Sticks, Surface), coloring (By Chain, Rainbow, B-Factor), and background without typing.",
            "Try Sticks + Rainbow",
            "as sticks; spectrum count, rainbow, tour_pep; orient",
        ),
        (
            "3 / 6 · Quick Command Palette (Ctrl+K)",
            "Press Ctrl+K anywhere to open the Quick Command Palette. Search any PyMOL command, "
            "inspect its arguments, or type a 4-character PDB ID (like 1UBQ) to fetch it directly.",
            "Show Cartoon + Surface",
            "as cartoon; show surface, tour_pep; set transparency, 0.45",
        ),
        (
            "4 / 6 · Builder, Scenes & Volume Sidebar",
            "Press F8 (or the sidebar button) to open the Utility Inspector: build fragments, save/recall "
            "camera scenes with thumbnails, edit volume ramps, or search all PyMOL settings.",
            "Store Scene F1",
            "scene F1, store",
        ),
        (
            "5 / 6 · Studio Presets, AlphaFold & Ligand 2D",
            "Open Presets in the floating Island Command Bar (or the Studio menu) for Figure Presets, "
            "7 palettes, AlphaFold DB fetching, Ligand 2D maps, Object Property Table, and packed .psex sessions.",
            "Show Clean Cartoon",
            "hide surface; show cartoon, tour_pep; util.cbc; orient",
        ),
        (
            "6 / 6 · Render, Ray-Trace & Command Reference",
            "Use the Camera button in the header bar for fast Draw or publication Ray-tracing, "
            "and open Help → Command Reference (F1) to browse every PyMOL command.",
            "Reset Camera",
            "show cartoon, tour_pep; orient; mstop",
        ),
    ]

    idx = {"i": 0}
    card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    card.add_css_class("empty-overlay-card")
    card.set_halign(Gtk.Align.END)
    card.set_valign(Gtk.Align.START)
    card.set_margin_top(14)
    card.set_margin_end(14)
    card.set_size_request(300, -1)
    card.set_visible(False)

    def _close_tour(*_a):
        card.set_visible(False)
        prefs_mgr = getattr(win, "prefs_mgr", None)
        if prefs_mgr is not None:
            prefs_mgr.data["tour_completed"] = True
            prefs_mgr.save()

    top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    lbl_title = Gtk.Label(xalign=0, hexpand=True)
    lbl_title.add_css_class("heading")
    btn_close = Gtk.Button(icon_name="window-close-symbolic", tooltip_text="Close Tour (Esc)")
    btn_close.add_css_class("flat")
    btn_close.connect("clicked", _close_tour)
    top.append(lbl_title)
    top.append(btn_close)
    card.append(top)

    key_ctrl = Gtk.EventControllerKey()
    key_ctrl.connect(
        "key-pressed",
        lambda _c, kv, _kc, _st: (_close_tour(), True)[1] if kv == Gdk.KEY_Escape else False,
    )
    card.add_controller(key_ctrl)

    lbl_body = Gtk.Label(xalign=0, wrap=True)
    lbl_body.set_max_width_chars(44)
    card.append(lbl_body)

    nav = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    btn_prev = Gtk.Button(label="Back")
    btn_try = Gtk.Button()
    btn_try.add_css_class("suggested-action")
    btn_try.set_hexpand(True)
    btn_next = Gtk.Button(label="Next")

    def _render_step():
        title, body, try_lbl, _cmd_str = steps[idx["i"]]
        lbl_title.set_text(title)
        lbl_body.set_text(body)
        btn_try.set_label(try_lbl)
        btn_prev.set_sensitive(idx["i"] > 0)
        btn_next.set_label("Finish" if idx["i"] == len(steps) - 1 else "Next")

    btn_prev.connect("clicked", lambda _b: (idx.__setitem__("i", max(0, idx["i"] - 1)), _render_step()))
    btn_next.connect(
        "clicked",
        lambda _b: _close_tour() if idx["i"] == len(steps) - 1 else (idx.__setitem__("i", idx["i"] + 1), _render_step()),
    )
    btn_try.connect("clicked", lambda _b: win._run_cmd(steps[idx["i"]][3]))

    nav.append(btn_prev)
    nav.append(btn_try)
    nav.append(btn_next)
    card.append(nav)

    def _start():
        idx["i"] = 0
        _render_step()
        card.set_visible(True)

    card.start_tour = _start
    _render_step()
    return card
