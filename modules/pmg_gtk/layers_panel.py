"""Original PyMOL-style Objects & Layers Panel (A / S / H / L / C) for GTK4."""

import gi

gi.require_version("Gio", "2.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, Gtk


class LayersPanel(Gtk.Box):
    """Displays PyMOL objects and selections with A/S/H/L/C action menus."""

    def __init__(self, gui):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.gui = gui
        self._last_state = None

        self.set_margin_top(8)
        self.set_margin_bottom(8)
        self.set_margin_start(8)
        self.set_margin_end(8)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        title = Gtk.Label(label="Objects & Layers", xalign=0, hexpand=True)
        title.add_css_class("heading")
        header.append(title)

        btn_ref = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh layers")
        btn_ref.add_css_class("flat")
        btn_ref.connect("clicked", lambda _b: self.refresh(force=True))
        header.append(btn_ref)
        self.append(header)

        scrolled = Gtk.ScrolledWindow(vexpand=True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.listbox.add_css_class("boxed-list")
        scrolled.set_child(self.listbox)
        self.append(scrolled)

    def refresh(self, force: bool = False):
        try:
            objs = list(self.gui.cmd.get_names("public_objects") or [])
            enabled = set(self.gui.cmd.get_names("public_objects", enabled_only=1) or [])
            sels = list(self.gui.cmd.get_names("selections") or [])
        except Exception:
            return

        sig = (tuple(objs), tuple(sorted(enabled)), tuple(sels))
        if not force and sig == self._last_state:
            return
        self._last_state = sig

        child = self.listbox.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.listbox.remove(child)
            child = nxt

        self._append_layer_row("all", is_obj=False, is_enabled=True)
        for name in objs:
            self._append_layer_row(name, is_obj=True, is_enabled=(name in enabled))
        for sel in sels:
            self._append_layer_row(sel, is_obj=False, is_enabled=True, is_selection=True)

    def _append_layer_row(self, name: str, is_obj: bool, is_enabled: bool, is_selection: bool = False):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        row.set_margin_top(2)
        row.set_margin_bottom(2)
        row.set_margin_start(4)
        row.set_margin_end(4)

        label_text = f"({name})" if is_selection else name
        btn_name = Gtk.ToggleButton(label=label_text, active=is_enabled, hexpand=True)
        btn_name.add_css_class("flat")
        if is_obj:
            btn_name.set_tooltip_text(f"Toggle visibility of {name}")
            btn_name.connect("toggled", self._on_toggle_obj, name)
        elif is_selection:
            btn_name.set_tooltip_text(f"Zoom to selection {name}")
            btn_name.connect("toggled", lambda _b, s=name: self.gui._run_cmd(f"zoom {s}, animate=0.4"))
        else:
            btn_name.set_tooltip_text("Zoom all objects")
            btn_name.connect("toggled", lambda _b: self.gui._run_cmd("zoom all, animate=0.4"))
        row.append(btn_name)

        ashlc = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=1)
        ashlc.add_css_class("linked")
        ashlc.add_css_class("compact-ashlc")
        for letter, tip, builder in (
            ("A", "Actions", self._build_action_menu),
            ("S", "Show Representation", self._build_show_menu),
            ("H", "Hide Representation", self._build_hide_menu),
            ("L", "Labels", self._build_label_menu),
            ("C", "Color", self._build_color_menu),
        ):
            mb = Gtk.MenuButton(label=letter, tooltip_text=f"{tip} ({name})")
            mb.add_css_class("flat")
            mb.set_menu_model(builder(name, is_obj))
            ashlc.append(mb)
        row.append(ashlc)

        grp = Gio.SimpleActionGroup()
        self._install_row_actions(grp, name)
        row.insert_action_group("layer", grp)
        self.listbox.append(row)

    def _on_toggle_obj(self, btn, name: str):
        if btn.get_active():
            self.gui._run_cmd(f"enable {name}")
        else:
            self.gui._run_cmd(f"disable {name}")

    def _install_row_actions(self, grp: Gio.SimpleActionGroup, name: str):
        cmds = {
            "zoom": f"zoom ({name}), animate=0.4",
            "center": f"center ({name}), animate=0.4",
            "orient": f"orient ({name}), animate=0.4",
            "duplicate": f"copy {name}_copy, ({name})",
            "rm_waters": f"remove solvent and ({name})",
            "h_add": f"h_add ({name})",
            "preset_lig": f"preset.ligand_sites_trans_hq('{name}')",
            "delete": f"delete {name}",
            "s_cartoon": f"show cartoon, ({name})",
            "s_sticks": f"show sticks, ({name})",
            "s_spheres": f"show spheres, ({name})",
            "s_surface": f"show surface, ({name})",
            "s_lines": f"show lines, ({name})",
            "s_ribbon": f"show ribbon, ({name})",
            "s_mesh": f"show mesh, ({name})",
            "s_dots": f"show dots, ({name})",
            "h_all": f"hide everything, ({name})",
            "h_cartoon": f"hide cartoon, ({name})",
            "h_sticks": f"hide sticks, ({name})",
            "h_spheres": f"hide spheres, ({name})",
            "h_surface": f"hide surface, ({name})",
            "h_lines": f"hide lines, ({name})",
            "h_waters": f"hide everything, solvent and ({name})",
            "l_res": f'label ({name}) and name CA, "%s%s" % (resn, resi)',
            "l_chain": f"label ({name}) and name CA, chain",
            "l_atom": f"label ({name}), name",
            "l_b": f'label ({name}) and name CA, "%.1f" % b',
            "l_clear": f'label ({name}), ""',
            "c_chain": f"util.cbc('{name}')",
            "c_elem": f"util.cbaw('{name}')",
            "c_viridis": f"spectrum b, viridis, ({name})",
            "c_cividis": f"spectrum b, cividis, ({name})",
            "c_red": f"color red, ({name})",
            "c_green": f"color green, ({name})",
            "c_blue": f"color marine, ({name})",
            "c_cyan": f"color cyan, ({name})",
            "c_yellow": f"color yellow, ({name})",
            "c_white": f"color white, ({name})",
        }
        for act_name, cmd_str in cmds.items():
            act = Gio.SimpleAction.new(act_name, None)
            act.connect("activate", lambda *_a, c=cmd_str: (self.gui._run_cmd(c), self.refresh(force=True)))
            grp.add_action(act)

    def _build_action_menu(self, name: str, is_obj: bool) -> Gio.Menu:
        m = Gio.Menu()
        for lbl, act in (
            ("Zoom", "layer.zoom"),
            ("Center", "layer.center"),
            ("Orient", "layer.orient"),
            ("Preset: Ligand Sites", "layer.preset_lig"),
            ("Add Hydrogens", "layer.h_add"),
            ("Remove Waters", "layer.rm_waters"),
        ):
            m.append(lbl, act)
        if is_obj:
            m.append("Duplicate", "layer.duplicate")
        if name != "all":
            m.append("Delete", "layer.delete")
        return m

    def _build_show_menu(self, _name: str, _is_obj: bool) -> Gio.Menu:
        m = Gio.Menu()
        for lbl, act in (
            ("Cartoon", "layer.s_cartoon"),
            ("Sticks", "layer.s_sticks"),
            ("Spheres", "layer.s_spheres"),
            ("Surface", "layer.s_surface"),
            ("Lines", "layer.s_lines"),
            ("Ribbon", "layer.s_ribbon"),
            ("Mesh", "layer.s_mesh"),
            ("Dots", "layer.s_dots"),
        ):
            m.append(lbl, act)
        return m

    def _build_hide_menu(self, _name: str, _is_obj: bool) -> Gio.Menu:
        m = Gio.Menu()
        for lbl, act in (
            ("Everything", "layer.h_all"),
            ("Cartoon", "layer.h_cartoon"),
            ("Sticks", "layer.h_sticks"),
            ("Spheres", "layer.h_spheres"),
            ("Surface", "layer.h_surface"),
            ("Lines", "layer.h_lines"),
            ("Waters", "layer.h_waters"),
        ):
            m.append(lbl, act)
        return m

    def _build_label_menu(self, _name: str, _is_obj: bool) -> Gio.Menu:
        m = Gio.Menu()
        for lbl, act in (
            ("Residues (CA)", "layer.l_res"),
            ("Chains", "layer.l_chain"),
            ("Atom Names", "layer.l_atom"),
            ("B-Factor", "layer.l_b"),
            ("Clear Labels", "layer.l_clear"),
        ):
            m.append(lbl, act)
        return m

    def _build_color_menu(self, _name: str, _is_obj: bool) -> Gio.Menu:
        m = Gio.Menu()
        for lbl, act in (
            ("By Chain (cbc)", "layer.c_chain"),
            ("By Element (cbaw)", "layer.c_elem"),
            ("Viridis B-Factor", "layer.c_viridis"),
            ("Cividis B-Factor", "layer.c_cividis"),
            ("Red", "layer.c_red"),
            ("Green", "layer.c_green"),
            ("Marine Blue", "layer.c_blue"),
            ("Cyan", "layer.c_cyan"),
            ("Yellow", "layer.c_yellow"),
            ("White", "layer.c_white"),
        ):
            m.append(lbl, act)
        return m
