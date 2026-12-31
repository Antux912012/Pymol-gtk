# SPDX-License-Identifier: BSD-3-Clause
"""Offscreen EGL OpenGL Compatibility Viewport widget for SilMOriL."""

import math
import os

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

    _IDLE_FAST_MS = 20
    _IDLE_SLOW_MS = 250
    _IDLE_BACKOFF_TICKS = 10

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
        self._idle_interval_ms = self._IDLE_FAST_MS
        self._idle_miss_count = 0
        self._dirty = True
        self._cached_texture = None
        self._dmabuf_enabled = (
            os.environ.get("PYMOL_GTK_DMABUF") == "1"
            and hasattr(Gdk, "DmabufTextureBuilder")
        )
        self._dmabuf_failures = 0
        self._surface = None
        self._surface_scale_handler = 0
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
        drop.connect("enter", lambda *_a: (self.add_css_class("card"), Gdk.DragAction.COPY)[-1])
        drop.connect("leave", lambda *_a: self.remove_css_class("card"))
        drop.connect("drop", self._on_drop)
        self.add_controller(drop)

    def __enter__(self):
        if self._egl is not None:
            try:
                self._egl.make_current()
                pymol._cmd._pushValidContext(self.cmd._COb)
            except Exception as exc:
                print(f"GL make_current warning: {exc}")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._egl is not None:
            try:
                pymol._cmd._popValidContext(self.cmd._COb)
            except Exception:
                pass
            finally:
                try:
                    self._egl.done_current()
                except Exception:
                    pass

    def _set_idle_interval(self, interval_ms: int):
        if self._idle_source_id:
            GLib.source_remove(self._idle_source_id)
            self._idle_source_id = 0
        self._idle_interval_ms = interval_ms
        if self.get_realized():
            self._idle_source_id = GLib.timeout_add(interval_ms, self._pymol_process)

    def _wake_idle_timer(self):
        self._idle_miss_count = 0
        if self._idle_interval_ms != self._IDLE_FAST_MS and self.get_realized():
            self._set_idle_interval(self._IDLE_FAST_MS)

    def queue_draw(self):
        """Mark the FBO dirty, wake the fast idle timer, and schedule a GTK redraw."""
        self._dirty = True
        self._wake_idle_timer()
        super().queue_draw()

    def _current_scale(self) -> float:
        native = self.get_native()
        if native is not None:
            surface = native.get_surface()
            if surface is not None and hasattr(surface, "get_scale"):
                try:
                    return max(1.0, float(surface.get_scale()))
                except Exception:
                    pass
        return max(1.0, float(self.get_scale_factor()))

    def _on_realize(self, _widget):
        if self._egl is None:
            try:
                self._egl = EGLCompatContext()
            except Exception:
                import traceback
                traceback.print_exc()
                return
        native = self.get_native()
        surface = native.get_surface() if native is not None else None
        if surface is not None and hasattr(surface, "get_scale"):
            self._surface = surface
            self._surface_scale_handler = surface.connect(
                "notify::scale", self._on_scale_changed
            )
        self._update_display_scale()
        self._dirty = True
        self._idle_miss_count = 0
        if self._idle_source_id == 0:
            self._idle_interval_ms = self._IDLE_FAST_MS
            self._idle_source_id = GLib.timeout_add(self._IDLE_FAST_MS, self._pymol_process)

    def _on_unrealize(self, _widget):
        if self._surface is not None and self._surface_scale_handler:
            try:
                self._surface.disconnect(self._surface_scale_handler)
            except Exception:
                pass
        self._surface = None
        self._surface_scale_handler = 0
        if self._idle_source_id:
            GLib.source_remove(self._idle_source_id)
            self._idle_source_id = 0
        self._cached_texture = None
        self._last_px_w = 0
        self._last_px_h = 0
        self._dirty = True
        if self._egl is not None:
            for cleanup in ("destroy", "close"):
                fn = getattr(self._egl, cleanup, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
                    break
        self._egl = None

    def _on_scale_changed(self, _widget, _pspec):
        self._update_display_scale()
        self.queue_draw()

    def _update_display_scale(self):
        scale = max(1, int(round(self._current_scale())))
        try:
            self.cmd.set("display_scale_factor", scale)
        except Exception:
            pass

    def _pymol_process(self):
        if not self.get_realized() or self._egl is None:
            return GLib.SOURCE_CONTINUE
        if not self.get_mapped():
            if self._idle_interval_ms != self._IDLE_SLOW_MS:
                self._set_idle_interval(self._IDLE_SLOW_MS)
                return GLib.SOURCE_REMOVE
            return GLib.SOURCE_CONTINUE
        try:
            with self:
                idle_res = self.pymol.idle()
                redisp = self.pymol.getRedisplay()
            if idle_res or redisp:
                self._idle_miss_count = 0
                self.queue_draw()
            else:
                self._idle_miss_count += 1
                if (
                    self._idle_miss_count >= self._IDLE_BACKOFF_TICKS
                    and self._idle_interval_ms != self._IDLE_SLOW_MS
                ):
                    self._set_idle_interval(self._IDLE_SLOW_MS)
                    return GLib.SOURCE_REMOVE
        except Exception as exc:
            import logging
            logging.getLogger(__name__).debug("PyMOL idle tick error: %s", exc)
        return GLib.SOURCE_CONTINUE

    def _record_dmabuf_failure(self):
        self._dmabuf_failures += 1
        if self._dmabuf_failures >= 3:
            self._dmabuf_enabled = False

    def _try_build_dmabuf_texture(self, px_w: int, px_h: int):
        if not self._dmabuf_enabled or self._egl is None:
            return None
        exported = self._egl.export_dmabuf()
        if not exported:
            self._record_dmabuf_failure()
            return None
        fds, width, height, modifier, strides, offsets, fourcc = exported
        try:
            builder = Gdk.DmabufTextureBuilder()
            display = self.get_display()
            if display is not None:
                builder.set_display(display)
            builder.set_width(width)
            builder.set_height(height)
            builder.set_fourcc(fourcc)
            builder.set_modifier(modifier)
            builder.set_premultiplied(False)
            builder.set_n_planes(len(fds))
            for idx, (fd, stride, offset) in enumerate(zip(fds, strides, offsets)):
                builder.set_fd(idx, fd)
                builder.set_stride(idx, stride)
                builder.set_offset(idx, offset)
            tex = builder.build()
            if tex is None:
                self._record_dmabuf_failure()
                return None
            self._dmabuf_failures = 0
            return tex
        except Exception:
            self._record_dmabuf_failure()
            return None
        finally:
            for fd in fds:
                if fd >= 0:
                    try:
                        os.close(fd)
                    except OSError:
                        pass

    def do_snapshot(self, snapshot):
        w = self.get_width()
        h = self.get_height()
        if w <= 0 or h <= 0 or self._egl is None:
            return

        scale = self._current_scale()
        px_w = max(1, int(round(w * scale)))
        px_h = max(1, int(round(h * scale)))

        needs_render = (
            self._dirty
            or self._cached_texture is None
            or px_w != self._last_px_w
            or px_h != self._last_px_h
        )
        if needs_render:
            texture = None
            with self:
                if px_w != self._last_px_w or px_h != self._last_px_h:
                    resized = self._egl.resize(px_w, px_h)
                    if isinstance(resized, (tuple, list)) and len(resized) == 2:
                        actual_w, actual_h = int(resized[0]), int(resized[1])
                    else:
                        actual_w, actual_h = px_w, px_h
                    if actual_w <= 0 or actual_h <= 0:
                        return
                    self.pymol.reshape(actual_w, actual_h, True)
                    self._last_px_w = actual_w
                    self._last_px_h = actual_h

                tex_w = self._last_px_w or px_w
                tex_h = self._last_px_h or px_h
                self.pymol.draw()
                if self._dmabuf_enabled:
                    texture = self._try_build_dmabuf_texture(tex_w, tex_h)
                if texture is None:
                    raw = self._egl.read_bgra_bytes()
                    if raw:
                        texture = Gdk.MemoryTexture.new(
                            tex_w,
                            tex_h,
                            Gdk.MemoryFormat.B8G8R8A8,
                            GLib.Bytes.new(raw),
                            tex_w * 4,
                        )
            if texture is None:
                return
            self._cached_texture = texture
            self._dirty = False

        # OpenGL FBO origin is bottom-left; GTK snapshot origin is top-left
        snapshot.save()
        pt = Graphene.Point()
        pt.x = 0.0
        pt.y = float(h)
        snapshot.translate(pt)
        snapshot.scale(1.0, -1.0)
        rect = Graphene.Rect()
        rect.init(0.0, 0.0, float(w), float(h))
        snapshot.append_texture(self._cached_texture, rect)
        snapshot.restore()

    def _to_pymol_coords(self, x: float, y: float):
        scale = self._current_scale()
        h = max(1, self.get_height())
        return int(round(scale * x)), int(round(scale * (h - y)))

    def _on_button_pressed(self, gesture, _n_press, x, y):
        if self._egl is None:
            return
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
        if self._egl is None:
            return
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
        if self._egl is None:
            return
        self._last_cursor_x, self._last_cursor_y = x, y
        state = controller.get_current_event_state()
        if not (
            state
            & (
                Gdk.ModifierType.BUTTON1_MASK
                | Gdk.ModifierType.BUTTON2_MASK
                | Gdk.ModifierType.BUTTON3_MASK
            )
        ):
            return
        px, py = self._to_pymol_coords(x, y)
        mod = gdk_modifiers_to_pymol(state)
        with self:
            self.pymol.drag(px, py, mod)
        self.queue_draw()

    def _on_scroll(self, controller, _dx, dy):
        if self._egl is None or dy == 0:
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
            with self:
                view = list(self.cmd.get_view())
                if abs(delta - 1.0) > 1e-4:
                    view[11] /= delta
                    self.cmd.set_view(view)
            self.queue_draw()
        except Exception:
            pass

    def _on_rotate_changed(self, _gesture, angle, _delta):
        deg = math.degrees(angle - self._pinch_last_angle)
        self._pinch_last_angle = angle
        if abs(deg) > 0.05:
            try:
                with self:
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
                if self.gui is not None and hasattr(self.gui, "open_path"):
                    self.gui.open_path(path)
                elif self.gui is not None and hasattr(self.gui, "load_dialog"):
                    self.gui.load_dialog(path)
                else:
                    self.cmd.load(path, async_=1)
                loaded += 1
        if loaded and self.gui is not None:
            self.gui.show_toast(f"Loaded {loaded} dropped file(s)")
        return loaded > 0
