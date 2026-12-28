"""Scrollable native GTK4 Wizard Inspector panel solving clipped OpenGL wizard UIs."""

from gi.repository import Adw, Gtk


class WizardPanel(Gtk.Box):
    """Renders active PyMOL wizard prompts, buttons, and menus inside a scrollable GTK4 box."""

    def __init__(self, gui):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.gui = gui
        self._last_signature = None

        self.set_margin_top(10)
        self.set_margin_bottom(10)
        self.set_margin_start(10)
        self.set_margin_end(10)

        self.status_banner = Adw.Banner(title="No active wizard")
        self.status_banner.set_revealed(True)
        self.append(self.status_banner)

        quick_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for label, wiz in (("Mutagenesis", "mutagenesis"), ("Measurement", "measurement"), ("Pair Fit", "pair_fit")):
            b = Gtk.Button(label=label)
            b.add_css_class("flat")
            b.connect("clicked", lambda _b, w=wiz: self._launch_wizard(w))
            quick_row.append(b)
        self.append(quick_row)

        scrolled = Gtk.ScrolledWindow(vexpand=True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.controls_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        scrolled.set_child(self.controls_box)
        self.append(scrolled)

        self.btn_done = Gtk.Button(label="Done / Close Wizard")
        self.btn_done.add_css_class("destructive-action")
        self.btn_done.connect("clicked", lambda _b: self._close_wizard())
        self.btn_done.set_visible(False)
        self.append(self.btn_done)

    def _launch_wizard(self, name: str):
        self.gui.cmd.wizard(name)
        self.refresh(force=True)

    def _close_wizard(self):
        self.gui.cmd.wizard()
        self.refresh(force=True)

    def refresh(self, force: bool = False):
        try:
            wiz = self.gui.cmd.get_wizard()
        except Exception:
            wiz = None

        if wiz is None:
            if self._last_signature != "none" or force:
                self._last_signature = "none"
                self.status_banner.set_title("Launch Mutagenesis, Measurement, or Pair Fit above")
                self.btn_done.set_visible(False)
                self._clear_controls()
            return

        try:
            prompt = wiz.get_prompt() or []
            panel = wiz.get_panel() or []
            sig = (wiz.__class__.__name__, tuple(prompt), repr(panel))
        except Exception:
            return
        if sig == self._last_signature and not force:
            return
        self._last_signature = sig

        prompt_text = " ".join(str(p) for p in prompt).strip() or wiz.__class__.__name__
        self.status_banner.set_title(prompt_text)
        self.btn_done.set_visible(True)
        self._clear_controls()

        for item in panel:
            if not isinstance(item, (list, tuple)) or len(item) < 3:
                continue
            kind, text, action = item[0], str(item[1]), item[2]
            if kind == 1:  # Header / label
                lbl = Gtk.Label(label=text, xalign=0)
                lbl.add_css_class("heading")
                self.controls_box.append(lbl)
            elif kind == 2:  # Action button
                btn = Gtk.Button(label=text)
                btn.connect("clicked", lambda _b, cmd_str=action: self._exec_wizard_cmd(cmd_str))
                self.controls_box.append(btn)
            elif kind == 3:  # Menu button
                mb = Gtk.MenuButton(label=text)
                pop = self._build_wizard_menu_popover(wiz, action)
                mb.set_popover(pop)
                self.controls_box.append(mb)

    def _build_wizard_menu_popover(self, wiz, tag: str) -> Gtk.Popover:
        pop = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(6)
        box.set_margin_end(6)
        try:
            entries = wiz.get_menu(tag) or []
        except Exception:
            entries = []
        self._populate_wizard_menu(box, entries, pop)
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_propagate_natural_height(True)
        scrolled.set_propagate_natural_width(True)
        scrolled.set_max_content_height(420)
        scrolled.set_child(box)
        pop.set_child(scrolled)
        return pop

    def _populate_wizard_menu(self, box: Gtk.Box, entries, pop: Gtk.Popover):
        for entry in entries:
            if not isinstance(entry, (list, tuple)) or len(entry) < 1:
                continue
            ekind = entry[0]
            if ekind == 0:
                sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
                sep.set_margin_top(4)
                sep.set_margin_bottom(4)
                box.append(sep)
                continue
            if len(entry) < 3:
                continue
            label, cmd_str = str(entry[1]), entry[2]
            if ekind == 2:
                lbl = Gtk.Label(label=label, xalign=0)
                lbl.add_css_class("caption-heading")
                lbl.add_css_class("dim-label")
                lbl.set_margin_top(4)
                lbl.set_margin_start(6)
                box.append(lbl)
            elif ekind == 1:
                if isinstance(cmd_str, list):
                    exp = Gtk.Expander(label=label)
                    sub_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                    sub_box.set_margin_start(12)
                    sub_box.set_margin_top(2)
                    sub_box.set_margin_bottom(2)
                    self._populate_wizard_menu(sub_box, cmd_str, pop)
                    exp.set_child(sub_box)
                    box.append(exp)
                elif isinstance(cmd_str, str) and cmd_str:
                    b = Gtk.Button(label=label)
                    b.add_css_class("flat")
                    lbl_widget = b.get_child()
                    if isinstance(lbl_widget, Gtk.Label):
                        lbl_widget.set_xalign(0.0)
                    b.connect("clicked", lambda _b, c=cmd_str, p=pop: (p.popdown(), self._exec_wizard_cmd(c)))
                    box.append(b)

    def _exec_wizard_cmd(self, cmd_str: str):
        if isinstance(cmd_str, str) and cmd_str:
            self.gui.cmd.do(cmd_str)
            self.gui.viewport.queue_draw()
            self.refresh(force=True)

    def _clear_controls(self):
        child = self.controls_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.controls_box.remove(child)
            child = nxt
