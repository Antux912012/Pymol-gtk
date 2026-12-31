"""Bi-directional GTK4 Sequence Viewer Strip with Cairo virtualized rendering."""

from gi.repository import Gdk, Gio, Gtk

_AA3_TO_1 = {
    "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
    "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
    "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
    "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
    "HID": "H", "HIE": "H", "HIP": "H", "MSE": "M",
    "SEP": "S", "TPO": "T", "PTR": "Y", "CSO": "C", "DAL": "A",
    "DA": "A", "DC": "C", "DG": "G", "DT": "T",
    "A": "A", "C": "C", "G": "G", "U": "U",
}

_TILE_W = 20
_TILE_H = 28
_RULER_H = 14


class SequenceStrip(Gtk.Box):
    """Scrollable, Cairo-drawn sequence strip synced with PyMOL 3D selections."""

    def __init__(self, gui):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.gui = gui
        self._residues = []  # list of dicts: obj, chain, resi, resn, one, ss, b, selected
        self._hover_idx = -1
        self._cursor_idx = -1
        self._anchor_idx = -1
        self._ctx_res = None

        self.set_margin_start(8)
        self.set_margin_end(8)
        self.set_margin_top(4)
        self.set_margin_bottom(4)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.chain_model = Gtk.StringList()
        self.chain_drop = Gtk.DropDown(model=self.chain_model)
        self.chain_drop.set_tooltip_text("Select Object / Chain")
        self.chain_drop.connect("notify::selected", lambda *_: self.refresh_sequence())
        top.append(self.chain_drop)

        self.search_entry = Gtk.SearchEntry(placeholder_text="Jump resi or motif (e.g. 42 or RGD)…")
        self.search_entry.set_width_chars(24)
        self.search_entry.connect("activate", self._on_search)
        top.append(self.search_entry)

        self.hover_label = Gtk.Label(label="Hover a residue to inspect", xalign=1.0, hexpand=True)
        self.hover_label.add_css_class("dimmed")
        self.hover_label.add_css_class("numeric")
        top.append(self.hover_label)

        btn_refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh sequence")
        btn_refresh.add_css_class("flat")
        btn_refresh.connect("clicked", lambda _b: self.refresh_chains(force=True))
        top.append(btn_refresh)
        self.append(top)

        self.scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.AUTOMATIC, vscrollbar_policy=Gtk.PolicyType.NEVER)
        self.scrolled.set_min_content_height(_RULER_H + _TILE_H + 8)
        self.area = Gtk.DrawingArea()
        self.area.set_content_height(_RULER_H + _TILE_H + 4)
        self.area.set_focusable(True)
        self.area.set_can_focus(True)
        self.area.set_draw_func(self._on_draw)
        self.scrolled.set_child(self.area)
        self.append(self.scrolled)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.area.add_controller(key_ctrl)

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_motion)
        motion.connect("leave", self._on_leave)
        self.area.add_controller(motion)

        click_l = Gtk.GestureClick(button=1)
        click_l.connect("pressed", self._on_left_click)
        self.area.add_controller(click_l)

        click_r = Gtk.GestureClick(button=3)
        click_r.connect("pressed", self._on_right_click)
        self.area.add_controller(click_r)

        self._build_context_menu()

    def _build_context_menu(self):
        menu = Gio.Menu()
        for label, act in (
            ("Zoom Residue", "seq.zoom"),
            ("Center Residue", "seq.center"),
            ("Show Sticks", "seq.sticks"),
            ("Show Surface", "seq.surface"),
            ("Label CA", "seq.label"),
            ("Mutate Here…", "seq.mutate"),
        ):
            menu.append(label, act)
        self.popover = Gtk.PopoverMenu.new_from_model(menu)
        self.popover.set_parent(self.area)

        grp = Gio.SimpleActionGroup()
        for name, fn in (
            ("zoom", lambda *_: self._ctx_cmd("zoom ({sel}), 6, animate=0.4")),
            ("center", lambda *_: self._ctx_cmd("center ({sel}), animate=0.4")),
            ("sticks", lambda *_: self._ctx_cmd("show sticks, ({sel})")),
            ("surface", lambda *_: self._ctx_cmd("show surface, ({sel})")),
            ("label", lambda *_: self._ctx_cmd('label ({sel}) and name CA, "%s%s" % (resn, resi)')),
            ("mutate", lambda *_: self._ctx_mutate()),
        ):
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", fn)
            grp.add_action(a)
        self.area.insert_action_group("seq", grp)

    def _ctx_sel(self) -> str:
        r = self._ctx_res
        if not r:
            return "sele"
        return f"/{r['obj']}//{r['chain']}/{r['resi']}"

    def _ctx_cmd(self, template: str):
        sel = self._ctx_sel()
        self.gui._run_cmd(template.format(sel=sel))

    def _ctx_mutate(self):
        sel = self._ctx_sel()
        self.gui.cmd.select("sele", sel)
        self.gui.cmd.wizard("mutagenesis")
        if getattr(self.gui, "wizard_panel", None) is not None:
            self.gui.wizard_panel.refresh(force=True)
        self.gui.show_toast(f"Mutagenesis ready for {sel}")

    def refresh_chains(self, force: bool = False):
        """Populate the chain dropdown from currently loaded public objects."""
        pairs = []
        try:
            for obj in self.gui.cmd.get_names("public_objects") or []:
                chains = self.gui.cmd.get_chains(obj) or [""]
                for ch in chains:
                    pairs.append(f"{obj}:{ch}" if ch else obj)
        except Exception:
            pass
        cur = [self.chain_model.get_string(i) for i in range(self.chain_model.get_n_items())]
        if not force and cur == pairs:
            return
        self.chain_model.splice(0, self.chain_model.get_n_items(), pairs)
        if pairs:
            self.chain_drop.set_selected(0)
        self.refresh_sequence()

    def refresh_sequence(self):
        """Query PyMOL for polymer residues in the selected object/chain and redraw."""
        item = self.chain_drop.get_selected_item()
        self._residues.clear()
        if item is None:
            self.area.set_content_width(200)
            self.area.queue_draw()
            return
        raw = item.get_string()
        if ":" in raw:
            obj, ch_sel = raw.split(":", 1)
        else:
            obj, ch_sel = raw, ""
        sel = f"/{obj}//{ch_sel}/* and (name CA or name C4') and (alt ''+A)"
        sele_set = set()
        try:
            if "sele" in (self.gui.cmd.get_names("selections") or []):
                self.gui.cmd.iterate_state(
                    1,
                    "sele and (name CA or name C4')",
                    "sele_set.add((model, chain, resi))",
                    space={"sele_set": sele_set},
                )
            rows = []
            self.gui.cmd.iterate_state(
                1,
                sel,
                "rows.append({'obj': model, 'chain': chain, 'resi': resi, 'resn': resn, 'ss': ss, 'b': b})",
                space={"rows": rows},
            )
            for r in rows:
                r["one"] = _AA3_TO_1.get(r["resn"].upper(), r["resn"][:1] or "?")
                r["selected"] = (r["obj"], r["chain"], r["resi"]) in sele_set
            self._residues = rows
        except Exception:
            self._residues = []
        self.area.set_content_width(max(200, len(self._residues) * _TILE_W + 12))
        self.area.queue_draw()

    def _on_draw(self, _area, cr, width, height):
        if not self._residues:
            cr.set_source_rgba(0.6, 0.6, 0.6, 0.8)
            cr.move_to(10, 18)
            cr.show_text("No polymer sequence loaded")
            return
        hadj = self.scrolled.get_hadjustment()
        x0 = hadj.get_value() if hadj else 0.0
        vis_w = self.scrolled.get_allocated_width() or width
        start = max(0, int(x0 // _TILE_W) - 1)
        end = min(len(self._residues), int((x0 + vis_w) // _TILE_W) + 2)

        fg = self.area.get_color()
        for i in range(start, end):
            r = self._residues[i]
            x = i * _TILE_W + 4
            y = _RULER_H + 2
            # 14px ruler tick & label for first residue and every 10th residue
            if i == 0 or (i + 1) % 10 == 0:
                cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.55)
                cr.set_font_size(9)
                cr.move_to(x + 1, _RULER_H - 3)
                cr.show_text(str(r["resi"]))
            if r["selected"]:
                cr.set_source_rgba(0.90, 0.62, 0.00, 0.85)
            elif i == self._hover_idx:
                cr.set_source_rgba(0.34, 0.71, 0.91, 0.55)
            elif r["ss"] == "H":
                cr.set_source_rgba(0.84, 0.37, 0.00, 0.32)
            elif r["ss"] == "S":
                cr.set_source_rgba(0.00, 0.45, 0.70, 0.32)
            else:
                cr.set_source_rgba(0.50, 0.50, 0.50, 0.18)
            cr.rectangle(x, y, _TILE_W - 2, _TILE_H)
            cr.fill()

            if i == self._cursor_idx:
                cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.95)
                cr.set_line_width(1.5)
                cr.rectangle(x + 0.5, y + 0.5, _TILE_W - 3, _TILE_H - 1)
                cr.stroke()

            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.95)
            cr.set_font_size(11)
            cr.move_to(x + 5, y + 18)
            cr.show_text(r["one"])

    def _idx_at(self, x: float) -> int:
        idx = int((x - 4) // _TILE_W)
        return idx if 0 <= idx < len(self._residues) else -1

    def _on_motion(self, _ctrl, x, _y):
        idx = self._idx_at(x)
        if idx != self._hover_idx:
            self._hover_idx = idx
            if idx >= 0:
                r = self._residues[idx]
                ss = r["ss"] or "loop"
                self.hover_label.set_text(
                    f"{r['resn']} {r['resi']} (Chain {r['chain'] or '-'}) · SS:{ss} · B:{r['b']:.1f}"
                )
                try:
                    self.gui.cmd.indicate(f"/{r['obj']}//{r['chain']}/{r['resi']}")
                except Exception:
                    pass
            else:
                self.hover_label.set_text("Hover a residue to inspect")
            self.area.queue_draw()

    def _on_leave(self, _ctrl):
        self._hover_idx = -1
        self.area.queue_draw()

    def _announce_cursor(self, idx: int):
        if not (0 <= idx < len(self._residues)):
            return
        r = self._residues[idx]
        msg = f"{r['resn']} {r['resi']} chain {r['chain'] or '-'}"
        self.hover_label.set_text(
            f"{r['resn']} {r['resi']} (Chain {r['chain'] or '-'}) · SS:{r['ss'] or 'loop'} · B:{r['b']:.1f}"
        )
        if hasattr(self.area, "update_property"):
            try:
                self.area.update_property(
                    [Gtk.AccessibleProperty.DESCRIPTION],
                    [msg],
                )
            except Exception:
                pass
        if hasattr(self.area, "announce"):
            try:
                self.area.announce(msg, Gtk.AccessibleAnnouncementPriority.LOW)
            except Exception:
                pass

    def _select_span(self, start: int, end: int, zoom: bool = False):
        lo, hi = min(start, end), max(start, end)
        matched = self._residues[lo : hi + 1]
        if not matched:
            return
        sel = " or ".join(f"/{r['obj']}//{r['chain']}/{r['resi']}" for r in matched)
        self.gui.cmd.select("sele", sel)
        for i, item in enumerate(self._residues):
            item["selected"] = lo <= i <= hi
        if zoom:
            self.gui.cmd.zoom(sel, 6, animate=0.4)
        self.area.queue_draw()
        self.gui.viewport.queue_draw()

    def _on_key_pressed(self, _ctrl, keyval, _keycode, state):
        if not self._residues:
            return False
        n = len(self._residues)
        cur = self._cursor_idx if 0 <= self._cursor_idx < n else 0
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        if keyval == Gdk.KEY_Left:
            nxt = max(0, cur - 1)
        elif keyval == Gdk.KEY_Right:
            nxt = min(n - 1, cur + 1)
        elif keyval == Gdk.KEY_Home:
            nxt = 0
        elif keyval == Gdk.KEY_End:
            nxt = n - 1
        elif keyval in (Gdk.KEY_space, Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._select_span(cur, cur, zoom=keyval != Gdk.KEY_space)
            self._announce_cursor(cur)
            return True
        else:
            return False
        self._cursor_idx = nxt
        if shift:
            if self._anchor_idx < 0:
                self._anchor_idx = cur
            self._select_span(self._anchor_idx, nxt, zoom=False)
        else:
            self._anchor_idx = nxt
        hadj = self.scrolled.get_hadjustment()
        if hadj is not None:
            hadj.set_value(max(0.0, nxt * _TILE_W - 80))
        self._announce_cursor(nxt)
        self.area.queue_draw()
        return True

    def _on_left_click(self, _gesture, n_press, x, _y):
        idx = self._idx_at(x)
        if idx < 0:
            return
        self.area.grab_focus()
        self._cursor_idx = idx
        self._anchor_idx = idx
        self._select_span(idx, idx, zoom=n_press >= 2)
        self._announce_cursor(idx)

    def _on_right_click(self, _gesture, _n_press, x, y):
        idx = self._idx_at(x)
        if idx < 0:
            return
        self._ctx_res = self._residues[idx]
        rect = Gdk.Rectangle()
        rect.x = int(x)
        rect.y = int(y)
        rect.width = 1
        rect.height = 1
        self.popover.set_pointing_to(rect)
        self.popover.popup()

    def _on_search(self, entry):
        q = entry.get_text().strip().upper()
        if not q or not self._residues:
            return
        span_start, span_end = -1, -1
        for i, r in enumerate(self._residues):
            if str(r["resi"]).upper() == q:
                span_start = span_end = i
                break
        if span_start < 0:
            seq_str = "".join(r["one"] for r in self._residues)
            pos = seq_str.find(q)
            if pos >= 0:
                span_start, span_end = pos, pos + len(q) - 1
        if span_start >= 0:
            matched = self._residues[span_start : span_end + 1]
            sels = [f"/{r['obj']}//{r['chain']}/{r['resi']}" for r in matched]
            sel = " or ".join(sels)
            self.gui.cmd.select("sele", sel)
            self.gui.cmd.zoom(sel, 8, animate=0.4)
            for i, item in enumerate(self._residues):
                item["selected"] = (span_start <= i <= span_end)
            hadj = self.scrolled.get_hadjustment()
            if hadj is not None:
                hadj.set_value(max(0.0, span_start * _TILE_W - 60))
            self.area.queue_draw()
            self.gui.viewport.queue_draw()
            self.gui.show_toast(f"Jumped to {matched[0]['resn']} {matched[0]['resi']}")
        else:
            self.gui.show_toast(f"'{q}' not found in current chain")
