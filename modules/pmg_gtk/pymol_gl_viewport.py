# SPDX-License-Identifier: BSD-3-Clause
"""Offscreen EGL OpenGL Compatibility Viewport widget for PyMOL-GTK."""

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Graphene", "1.0")

from gi.repository import Gdk, GLib, Graphene, Gtk

import pymol
from pymol._gtk_gl import EGLCompatContext
from pymol2 import SingletonPyMOL

from .keymapping import gdk_key_to_pymol, gdk_modifiers_to_pymol


class PyMOLGLViewport(Gtk.Widget):
    """GTK4 widget hosting PyMOL's OpenGL Compatibility renderer via EGL FBO."""

    __gtype_name__ = "PyMOLGLViewport"

    def __init__(self, gui=None):
        super().__init__()
        self.gui = gui
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_focusable(True)
        self.set_can_focus(True)

        # Must run on GTK main thread (PIsGlutThread affinity in layer1/P.cpp)
        try:
            import pcatch
            pcatch._install()
        except ImportError:
            pass
        self.pymol = SingletonPyMOL()
        self.pymol.start()
        self.cmd = self.pymol.cmd

        self._egl = None
        self._last_px_w = 0
        self._last_px_h = 0
        self._last_cursor_x = 0.0
        self._last_cursor_y = 0.0
        self._idle_source_id = 0
        self._pinch_last_scale = 1.0
        self._pinch_last_angle = 0.0

        self._setup_controllers()

        self.connect("realize", self._on_realize)
        self.connect("unrealize", self._on_unrealize)
        self.connect("notify::scale-factor", self._on_scale_changed)

    def _setup_controllers(self):
        click = Gtk.GestureClick()
        click.set_button(0)  # Capture left, middle, right buttons
        click.connect("pressed", self._on_button_pressed)
        click.connect("released", self._on_button_released)
        self.add_controller(click)

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_motion)
        self.add_controller(motion)

        scroll = Gtk.EventControllerScroll.new(
            Gtk.EventControllerScrollFlags.VERTICAL
            | Gtk.EventControllerScrollFlags.DISCRETE
        )
        scroll.connect("scroll", self._on_scroll)
        self.add_controller(scroll)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_ctrl)

        zoom = Gtk.GestureZoom()
        zoom.connect("begin", lambda _g, _s: setattr(self, "_pinch_last_scale", 1.0))
        zoom.connect("scale-changed", self._on_zoom_changed)
        self.add_controller(zoom)

        rotate = Gtk.GestureRotate()
        rotate.connect("begin", lambda _g, _s: setattr(self, "_pinch_last_angle", 0.0))
        rotate.connect("angle-changed", self._on_rotate_changed)
        self.add_controller(rotate)

        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect("drop", self._on_drop)
        self.add_controller(drop)

    def __enter__(self):
        if self._egl is not None:
            self._egl.make_current()
            pymol._cmd._pushValidContext(self.cmd._COb)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._egl is not None:
            try:
                pymol._cmd._popValidContext(self.cmd._COb)
            finally:
                self._egl.done_current()

    def _on_realize(self, _widget):
        if self._egl is None:
            self._egl = EGLCompatContext()
        self._update_display_scale()
        if self._idle_source_id == 0:
            self._idle_source_id = GLib.timeout_add(20, self._pymol_process)

    def _on_unrealize(self, _widget):
        if self._idle_source_id:
            GLib.source_remove(self._idle_source_id)
            self._idle_source_id = 0
        self._egl = None

    def _on_scale_changed(self, _widget, _pspec):
        self._update_display_scale()
        self.queue_draw()

    def _update_display_scale(self):
        scale = max(1, int(self.get_scale_factor()))
        try:
            self.cmd.set("display_scale_factor", scale)
        except Exception:
            pass

    def _pymol_process(self):
        if not self.get_realized() or self._egl is None:
            return GLib.SOURCE_CONTINUE
        try:
            with self:
                idle_res = self.pymol.idle()
                redisp = self.pymol.getRedisplay()
                if idle_res or redisp:
                    self.queue_draw()
        except Exception:
            pass
        return GLib.SOURCE_CONTINUE

    def do_snapshot(self, snapshot):
        w = self.get_width()
        h = self.get_height()
        if w <= 0 or h <= 0 or self._egl is None:
            return

        scale = max(1, int(self.get_scale_factor()))
        px_w = max(1, w * scale)
        px_h = max(1, h * scale)

        with self:
            if px_w != self._last_px_w or px_h != self._last_px_h:
                self._egl.resize(px_w, px_h)
                self.pymol.reshape(px_w, px_h, True)
                self._last_px_w = px_w
                self._last_px_h = px_h

            self.pymol.draw()
            raw = self._egl.read_rgba_bytes()

        if not raw:
            return

        texture = Gdk.MemoryTexture.new(
            px_w,
            px_h,
            Gdk.MemoryFormat.R8G8B8A8,
            GLib.Bytes.new(raw),
            px_w * 4,
        )

        # OpenGL FBO origin is bottom-left; GTK snapshot origin is top-left
        snapshot.save()
        pt = Graphene.Point()
        pt.x = 0.0
        pt.y = float(h)
        snapshot.translate(pt)
        snapshot.scale(1.0, -1.0)
        rect = Graphene.Rect()
        rect.init(0.0, 0.0, float(w), float(h))
        snapshot.append_texture(texture, rect)
        snapshot.restore()

    def _to_pymol_coords(self, x: float, y: float):
        scale = max(1, int(self.get_scale_factor()))
        h = max(1, self.get_height())
        return int(round(scale * x)), int(round(scale * (h - y)))

    def _on_button_pressed(self, gesture, _n_press, x, y):
        self.grab_focus()
        btn_map = {1: 0, 2: 1, 3: 2}
        btn = btn_map.get(gesture.get_current_button())
        if btn is None:
            return
        px, py = self._to_pymol_coords(x, y)
        mod = gdk_modifiers_to_pymol(gesture.get_current_event_state())
        self._last_cursor_x, self._last_cursor_y = x, y
        with self:
            self.pymol.button(btn, 0, px, py, mod)
        self.queue_draw()

    def _on_button_released(self, gesture, _n_press, x, y):
        btn_map = {1: 0, 2: 1, 3: 2}
        btn = btn_map.get(gesture.get_current_button())
        if btn is None:
            return
        px, py = self._to_pymol_coords(x, y)
        mod = gdk_modifiers_to_pymol(gesture.get_current_event_state())
        with self:
            self.pymol.button(btn, 1, px, py, mod)
        self.queue_draw()

    def _on_motion(self, controller, x, y):
        self._last_cursor_x, self._last_cursor_y = x, y
        px, py = self._to_pymol_coords(x, y)
        mod = gdk_modifiers_to_pymol(controller.get_current_event_state())
        with self:
            self.pymol.drag(px, py, mod)
        self.queue_draw()

    def _on_scroll(self, controller, _dx, dy):
        if dy == 0:
            return False
        btn = 3 if dy < 0 else 4
        px, py = self._to_pymol_coords(self._last_cursor_x, self._last_cursor_y)
        mod = gdk_modifiers_to_pymol(controller.get_current_event_state())
        with self:
            self.pymol.button(btn, 0, px, py, mod)
            self.pymol.button(btn, 1, px, py, mod)
        self.queue_draw()
        return True

    def _on_key_pressed(self, controller, keyval, _keycode, state):
        mapped = gdk_key_to_pymol(keyval, state)
        if mapped is None:
            return False
        code, state_flag, mod = mapped
        with self:
            self.pymol.button(code, state_flag, 0, 0, mod)
        self.queue_draw()
        return True

    def _on_zoom_changed(self, _gesture, scale):
        if self._pinch_last_scale <= 0:
            self._pinch_last_scale = scale
            return
        delta = scale / self._pinch_last_scale
        self._pinch_last_scale = scale
        try:
            view = list(self.cmd.get_view())
            if abs(delta - 1.0) > 1e-4:
                view[11] /= delta
                self.cmd.set_view(view)
                self.queue_draw()
        except Exception:
            pass

    def _on_rotate_changed(self, _gesture, angle, _delta):
        import math

        deg = math.degrees(angle - self._pinch_last_angle)
        self._pinch_last_angle = angle
        if abs(deg) > 0.05:
            try:
                self.cmd.turn("z", -deg)
                self.queue_draw()
            except Exception:
                pass

    def _on_drop(self, _target, value, _x, _y):
        if not isinstance(value, Gdk.FileList):
            return False
        files = value.get_files()
        loaded = 0
        for gfile in files:
            path = gfile.get_path()
            if path:
                self.cmd.load(path, async_=1)
                loaded += 1
        if loaded and self.gui is not None:
            self.gui.show_toast(f"Loading {loaded} file(s)…")
        return loaded > 0
