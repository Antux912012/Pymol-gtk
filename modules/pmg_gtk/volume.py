# SPDX-License-Identifier: BSD-3-Clause
"""PyMOL Volume Transfer Function & Color Ramp Editor using Cairo + Gtk.DrawingArea."""

import gi

gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, Gdk, Gtk

_PRESETS = {
    "Default": [
        (0.25, 0.2, 0.6, 1.0, 0.0),
        (0.45, 0.2, 0.8, 0.6, 0.35),
        (0.65, 1.0, 0.7, 0.2, 0.75),
        (0.85, 1.0, 0.2, 0.2, 0.0),
    ],
    "2Fo-Fc (Blue/Cyan)": [
        (0.30, 0.1, 0.4, 0.9, 0.0),
        (0.45, 0.2, 0.7, 1.0, 0.45),
        (0.65, 0.4, 0.9, 1.0, 0.8),
        (0.85, 1.0, 1.0, 1.0, 0.0),
    ],
    "ESP (Red/White/Blue)": [
        (0.15, 0.9, 0.1, 0.1, 0.65),
        (0.35, 0.9, 0.5, 0.5, 0.0),
        (0.65, 0.5, 0.6, 0.9, 0.0),
        (0.85, 0.1, 0.3, 0.95, 0.65),
    ],
}


class VolumePanel(Gtk.Box):
    """Embeddable volume transfer function editor with histogram overlay and presets."""

    def __init__(self, cmd, name="", on_refresh_viewport=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.cmd = cmd
        self.volume_name = name
        self._on_refresh = on_refresh_viewport
        self.set_margin_start(8)
        self.set_margin_end(8)
        self.set_margin_top(8)
        self.set_margin_bottom(8)

        self.points = list(_PRESETS["Default"])
        self._active_idx = 1
        self._hist_target = None
        self._hist_cache = []

        # Preset selector
        preset_names = list(_PRESETS.keys())
        preset_dd = Gtk.DropDown.new_from_strings(preset_names)
        preset_dd.connect(
            "notify::selected",
            lambda d, _p: self._apply_preset(preset_names[d.get_selected()]),
        )
        self.append(preset_dd)

        self.drawing_area = Gtk.DrawingArea(hexpand=True)
        self.drawing_area.set_size_request(-1, 140)
        self.drawing_area.set_draw_func(self._on_draw)

        click = Gtk.GestureClick()
        click.connect("pressed", self._on_pressed)
        self.drawing_area.add_controller(click)
        self.append(self.drawing_area)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        btn_add = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Add Control Point")
        btn_add.connect("clicked", lambda _b: self._add_point())
        btn_del = Gtk.Button(icon_name="list-remove-symbolic", tooltip_text="Remove Selected Point")
        btn_del.connect("clicked", lambda _b: self._remove_point())
        btn_color = Gtk.Button(label="Color…")
        btn_color.connect("clicked", self._pick_color)
        btn_apply = Gtk.Button(label="Apply")
        btn_apply.add_css_class("suggested-action")
        btn_apply.set_hexpand(True)
        btn_apply.connect("clicked", lambda _b: self.apply_ramp())

        for w in (btn_add, btn_del, btn_color, btn_apply):
            btn_row.append(w)
        self.append(btn_row)

    def _apply_preset(self, name):
        self.points = list(_PRESETS[name])
        self._active_idx = min(self._active_idx, len(self.points) - 1)
        self.drawing_area.queue_draw()

    def _add_point(self):
        self.points.append((0.5, 0.8, 0.8, 0.8, 0.5))
        self.points.sort(key=lambda p: p[0])
        self._active_idx = min(range(len(self.points)), key=lambda i: abs(self.points[i][0] - 0.5))
        self.drawing_area.queue_draw()

    def _remove_point(self):
        if len(self.points) <= 2:
            return
        self.points.pop(self._active_idx)
        self._active_idx = max(0, self._active_idx - 1)
        self.drawing_area.queue_draw()

    def _get_histogram(self):
        target = self.volume_name
        if not target:
            vols = self.cmd.get_names_of_type("object:volume")
            target = vols[0] if vols else ""
        if not target:
            self._hist_target = None
            self._hist_cache = []
            return []
        if target == self._hist_target and self._hist_cache:
            return self._hist_cache
        try:
            data = self.cmd.get_volume_histogram(target)
            self._hist_target = target
            self._hist_cache = list(data) if data else []
            return self._hist_cache
        except Exception:
            return []

    def _on_draw(self, _area, cr, width, height):
        pad = 10.0
        plot_w = max(1.0, width - 2.0 * pad)
        plot_h = max(1.0, height - 2.0 * pad)

        cr.set_source_rgb(0.11, 0.13, 0.16)
        cr.rectangle(0, 0, width, height)
        cr.fill()

        # Grid
        cr.set_source_rgba(1, 1, 1, 0.1)
        cr.set_line_width(1.0)
        for frac in (0.25, 0.5, 0.75):
            cr.move_to(pad, pad + plot_h * frac)
            cr.line_to(pad + plot_w, pad + plot_h * frac)
            cr.move_to(pad + plot_w * frac, pad)
            cr.line_to(pad + plot_w * frac, pad + plot_h)
        cr.stroke()

        # Density histogram overlay (if a volume object is loaded)
        hist = self._get_histogram()
        if hist and len(hist) > 4:
            mx = max(hist[4:]) or 1.0
            bins = hist[4:]
            bw = plot_w / max(1, len(bins))
            cr.set_source_rgba(0.7, 0.75, 0.8, 0.22)
            for i, val in enumerate(bins):
                bh = (val / mx) * plot_h * 0.85
                cr.rectangle(pad + i * bw, pad + plot_h - bh, max(1.0, bw - 0.5), bh)
            cr.fill()

        # Transfer curve
        cr.set_source_rgba(0.53, 0.75, 0.82, 0.9)
        cr.set_line_width(2.0)
        for i, (x, _r, _g, _b, a) in enumerate(self.points):
            px, py = pad + x * plot_w, pad + (1.0 - a) * plot_h
            if i == 0:
                cr.move_to(px, py)
            else:
                cr.line_to(px, py)
        cr.stroke()

        # Nodes
        for i, (x, r, g, b, a) in enumerate(self.points):
            px, py = pad + x * plot_w, pad + (1.0 - a) * plot_h
            cr.arc(px, py, 6.0 if i == self._active_idx else 4.5, 0, 6.283185)
            cr.set_source_rgb(r, g, b)
            cr.fill_preserve()
            cr.set_source_rgb(1, 1, 1)
            cr.set_line_width(1.5)
            cr.stroke()

    def _on_pressed(self, _gesture, _n_press, x, y):
        pad = 10.0
        plot_w = max(1.0, self.drawing_area.get_width() - 2.0 * pad)
        plot_h = max(1.0, self.drawing_area.get_height() - 2.0 * pad)
        nx = max(0.0, min(1.0, (x - pad) / plot_w))
        na = max(0.0, min(1.0, 1.0 - (y - pad) / plot_h))
        best = min(range(len(self.points)), key=lambda i: abs(self.points[i][0] - nx))
        _, r, g, b, _ = self.points[best]
        updated = (nx, r, g, b, na)
        self.points[best] = updated
        self.points.sort(key=lambda p: p[0])
        self._active_idx = self.points.index(updated)
        self.drawing_area.queue_draw()

    def _pick_color(self, _btn):
        dlg = Gtk.ColorDialog(title="Control Point Color")
        _, r, g, b, a = self.points[self._active_idx]
        rgba = Gdk.RGBA(red=r, green=g, blue=b, alpha=max(0.1, a))

        def _done(d, res):
            try:
                c = d.choose_rgba_finish(res)
            except Exception:
                return
            if 0 <= self._active_idx < len(self.points):
                x, _r, _g, _b, _old_a = self.points[self._active_idx]
                self.points[self._active_idx] = (x, c.red, c.green, c.blue, c.alpha)
                self.drawing_area.queue_draw()

        dlg.choose_rgba(self.get_root(), rgba, None, _done)

    def apply_ramp(self):
        ramp = []
        for x, r, g, b, a in self.points:
            sigma = round(-2.0 + x * 6.0, 2)
            ramp.extend([sigma, r, g, b, a])
        target = self.volume_name
        if not target:
            vols = self.cmd.get_names_of_type("object:volume")
            target = vols[0] if vols else ""
        if target:
            self.cmd.volume_color(target, ramp)
            if self._on_refresh:
                self._on_refresh()


def show_volume_dialog(parent, cmd, name=""):
    dlg = Adw.Dialog(title=f"Volume Ramp — {name or 'Active'}", content_width=420, content_height=310)
    tv = Adw.ToolbarView()
    tv.add_top_bar(Adw.HeaderBar())
    tv.set_content(VolumePanel(cmd, name=name))
    dlg.set_child(tv)
    dlg.present(parent)
