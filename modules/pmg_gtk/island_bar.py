# SPDX-License-Identifier: BSD-3-Clause
"""Movable floating Island Command Bar overlay for PyMOL-GTK."""

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk

from .pymolish_studio_features import build_presets_popover
from .science_tools import build_science_tools_popover


class IslandCommandBar(Gtk.Box):
    """Draggable floating pill command bar hosted inside the viewport Gtk.Overlay."""

    def __init__(self, gui):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.gui = gui
        self._collapsed = False
        self._drag_origin_x = 0
        self._drag_origin_y = 0
        self._history = []
        self._hist_idx = 0

        self.set_halign(Gtk.Align.START)
        self.set_valign(Gtk.Align.START)
        self.add_css_class("island-command-bar")

        pos = gui.prefs_mgr.data.get("island_pos", [20, 20])
        self._pos_x = max(8, int(pos[0])) if isinstance(pos, list) and len(pos) == 2 else 20
        self._pos_y = max(8, int(pos[1])) if isinstance(pos, list) and len(pos) == 2 else 20
        self.set_margin_start(self._pos_x)
        self.set_margin_top(self._pos_y)

        # Drag grip handle
        grip = Gtk.Image.new_from_icon_name("view-grid-symbolic")
        grip.set_tooltip_text("Drag to move Island Command Bar")
        grip.set_cursor_from_name("grab")
        grip_box = Gtk.Box()
        grip_box.set_margin_start(4)
        grip_box.set_margin_end(2)
        grip_box.append(grip)

        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end)
        grip_box.add_controller(drag)
        self.append(grip_box)

        # Collapsible body (entry + quick actions)
        self._body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)

        self.entry = Gtk.Entry()
        self.entry.set_placeholder_text("Run command…")
        self.entry.set_width_chars(16)
        self.entry.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY, "go-next-symbolic")
        self.entry.connect("activate", self._on_activate)
        self.entry.connect("icon-press", lambda *_a: self._on_activate(self.entry))

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect("key-pressed", self._on_entry_key)
        self.entry.add_controller(key_ctrl)
        self._body.append(self.entry)

        btn_orient = Gtk.Button(label="Orient", tooltip_text="Orient all objects")
        btn_orient.add_css_class("flat")
        btn_orient.connect("clicked", lambda _b: self.gui._run_cmd("orient"))
        self._body.append(btn_orient)

        btn_rock = Gtk.ToggleButton(label="Rock", tooltip_text="Toggle gentle 3D rock")
        btn_rock.add_css_class("flat")
        btn_rock.connect("toggled", lambda _b: self.gui._run_cmd("rock"))
        self._body.append(btn_rock)

        btn_presets = Gtk.MenuButton(label="Presets", tooltip_text="Figure presets, palettes & Studio tools")
        btn_presets.add_css_class("flat")
        btn_presets.set_popover(build_presets_popover(self.gui))
        self._body.append(btn_presets)

        btn_sci = Gtk.MenuButton(label="Science", tooltip_text="Clean-room scientific tools")
        btn_sci.add_css_class("flat")
        btn_sci.set_popover(build_science_tools_popover(self.gui))
        self._body.append(btn_sci)

        self.append(self._body)

        self._btn_collapse = Gtk.Button(
            icon_name="pan-start-symbolic",
            tooltip_text="Collapse / Expand Island Command Bar",
        )
        self._btn_collapse.add_css_class("flat")
        self._btn_collapse.connect("clicked", self._on_toggle_collapse)
        self.append(self._btn_collapse)

        self.connect("map", lambda *_a: self._reclamp_current())
        self.connect("notify::parent", self._on_parent_changed)

    def _on_parent_changed(self, *_a):
        old_parent = getattr(self, "_watched_parent", None)
        if old_parent is not None:
            for sid in getattr(self, "_parent_sig_ids", ()):
                try:
                    old_parent.disconnect(sid)
                except Exception:
                    pass
        self._parent_sig_ids = ()
        parent = self.get_parent()
        self._watched_parent = parent
        if parent is not None:
            self._parent_sig_ids = (
                parent.connect("notify::width", lambda *_args: self._reclamp_current()),
                parent.connect("notify::height", lambda *_args: self._reclamp_current()),
            )

    def _reclamp_current(self):
        nx, ny = self._clamp_pos(self._pos_x, self._pos_y)
        if nx != self._pos_x or ny != self._pos_y:
            self._pos_x, self._pos_y = nx, ny
            self.set_margin_start(nx)
            self.set_margin_top(ny)

    def _clamp_pos(self, x: int, y: int) -> tuple[int, int]:
        parent = self.get_parent()
        if parent is not None:
            pw = max(120, parent.get_width())
            ph = max(80, parent.get_height())
            bw = max(60, self.get_width())
            bh = max(40, self.get_height())
            x = max(8, min(x, pw - bw - 8))
            y = max(8, min(y, ph - bh - 8))
        else:
            x = max(8, x)
            y = max(8, y)
        return x, y

    def _on_drag_begin(self, _gesture, _sx, _sy):
        self._drag_origin_x = self._pos_x
        self._drag_origin_y = self._pos_y

    def _on_drag_update(self, _gesture, dx, dy):
        nx, ny = self._clamp_pos(
            int(round(self._drag_origin_x + dx)),
            int(round(self._drag_origin_y + dy)),
        )
        self._pos_x, self._pos_y = nx, ny
        self.set_margin_start(nx)
        self.set_margin_top(ny)

    def _on_drag_end(self, _gesture, _dx, _dy):
        self.gui.prefs_mgr.data["island_pos"] = [self._pos_x, self._pos_y]
        self.gui.prefs_mgr.save()

    def _on_toggle_collapse(self, _btn):
        self._collapsed = not self._collapsed
        self._body.set_visible(not self._collapsed)
        self._btn_collapse.set_icon_name(
            "pan-end-symbolic" if self._collapsed else "pan-start-symbolic"
        )
        GLib.idle_add(lambda: (self._reclamp_current(), False)[1])

    def _on_activate(self, entry):
        text = entry.get_text().strip()
        if not text:
            return
        if not self._history or self._history[-1] != text:
            self._history.append(text)
        self._hist_idx = len(self._history)
        entry.set_text("")
        self.gui._run_cmd(text)

    def _on_entry_key(self, _ctrl, keyval, _keycode, _state):
        if keyval == Gdk.KEY_Up and self._history:
            self._hist_idx = max(0, self._hist_idx - 1)
            self.entry.set_text(self._history[self._hist_idx])
            self.entry.set_position(-1)
            return True
        if keyval == Gdk.KEY_Down and self._history:
            self._hist_idx = min(len(self._history), self._hist_idx + 1)
            txt = self._history[self._hist_idx] if self._hist_idx < len(self._history) else ""
            self.entry.set_text(txt)
            self.entry.set_position(-1)
            return True
        return False
