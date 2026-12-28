"""Non-blocking Ray-Tracing Render Studio with publication presets."""

import time
from gi.repository import Gio, GLib, Gtk


def build_render_popover(gui) -> Gtk.Popover:
    pop = Gtk.Popover()
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.set_margin_top(12)
    box.set_margin_bottom(12)
    box.set_margin_start(12)
    box.set_margin_end(12)

    title = Gtk.Label(label="Render & Publication Export")
    title.add_css_class("heading")
    title.set_xalign(0)
    box.append(title)

    spin_w = Gtk.SpinButton.new_with_range(320, 8192, 16)
    spin_w.set_value(1920)
    spin_h = Gtk.SpinButton.new_with_range(240, 8192, 16)
    spin_h.set_value(1080)
    spin_dpi = Gtk.SpinButton.new_with_range(72, 600, 10)
    spin_dpi.set_value(300)

    preset_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    presets = (
        ("1080p", 1920, 1080, 150),
        ("4K", 3840, 2160, 300),
        ("1-Col 300dpi", 1050, 1050, 300),
        ("2-Col 300dpi", 2160, 1440, 300),
    )
    for label, pw, ph, pdpi in presets:
        b = Gtk.Button(label=label)
        b.add_css_class("flat")
        b.connect(
            "clicked",
            lambda _b, w=pw, h=ph, d=pdpi: (
                spin_w.set_value(w),
                spin_h.set_value(h),
                spin_dpi.set_value(d),
            ),
        )
        preset_row.append(b)
    box.append(preset_row)

    grid = Gtk.Grid(row_spacing=6, column_spacing=8)
    grid.attach(Gtk.Label(label="Width (px)", xalign=0), 0, 0, 1, 1)
    grid.attach(spin_w, 1, 0, 1, 1)
    grid.attach(Gtk.Label(label="Height (px)", xalign=0), 0, 1, 1, 1)
    grid.attach(spin_h, 1, 1, 1, 1)
    grid.attach(Gtk.Label(label="DPI", xalign=0), 0, 2, 1, 1)
    grid.attach(spin_dpi, 1, 2, 1, 1)
    box.append(grid)

    sw_opaque = Gtk.Switch(active=False)
    row_bg = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    row_bg.append(Gtk.Label(label="Transparent Background", hexpand=True, xalign=0))
    row_bg.append(sw_opaque)
    box.append(row_bg)

    gui._render_w = spin_w
    gui._render_h = spin_h
    gui._render_dpi = spin_dpi
    gui._render_transparent = sw_opaque

    btn_ray = Gtk.Button(label="Ray Trace Preview")
    btn_ray.connect("clicked", lambda _b: _start_async_ray(gui, None))
    box.append(btn_ray)

    btn_png = Gtk.Button(label="Ray & Save PNG…")
    btn_png.add_css_class("suggested-action")
    btn_png.connect("clicked", lambda _b: _save_png_dialog(gui))
    box.append(btn_png)

    btn_copy = Gtk.Button(label="Copy Viewport Image")
    btn_copy.connect("clicked", lambda _b: gui._copy_image())
    box.append(btn_copy)

    pop.set_child(box)
    return pop


def _save_png_dialog(gui):
    dialog = Gtk.FileDialog(title="Export Ray-Traced PNG", initial_name="pymol-figure.png")
    flt = Gtk.FileFilter()
    flt.set_name("PNG Images")
    flt.add_pattern("*.png")
    filters = Gio.ListStore.new(Gtk.FileFilter)
    filters.append(flt)
    dialog.set_filters(filters)
    dialog.save(gui, None, lambda d, res: _on_png_dialog_done(gui, d, res))


def _on_png_dialog_done(gui, dialog, result):
    try:
        gfile = dialog.save_finish(result)
    except GLib.Error:
        return
    path = gfile.get_path()
    if path:
        _start_async_ray(gui, path)


def _start_async_ray(gui, out_path: str | None):
    if getattr(gui, "_ray_active", False):
        gui.show_toast("Ray trace already in progress")
        return
    gui._ray_active = True

    w = int(gui._render_w.get_value())
    h = int(gui._render_h.get_value())
    dpi = int(gui._render_dpi.get_value())
    transparent = bool(gui._render_transparent.get_active())

    gui.cmd.set("ray_opaque_background", 0 if transparent else 1)
    gui.cmd.set("image_dots_per_inch", dpi)
    gui.record_pml(f"ray {w}, {h}" + (f"; png {out_path}, dpi={dpi}" if out_path else ""))

    start_ts = time.monotonic()
    try:
        gui.cmd.ray(w, h, async_=1)
    except Exception as exc:
        gui._ray_active = False
        gui.show_toast(f"Ray trace failed: {exc}")
        return
    gui.show_toast(f"Ray tracing {w}×{h} in background…")

    def _poll():
        if getattr(gui, "_closing", False):
            gui._ray_active = False
            return False
        prog = gui.cmd.get_progress()
        if prog >= 0.0:
            elapsed = time.monotonic() - start_ts
            eta_str = ""
            if prog > 0.05:
                eta = elapsed * (1.0 - prog) / prog
                eta_str = f" · ETA {eta:.0f}s"
            gui.progress_bar.set_fraction(max(0.0, min(1.0, prog)))
            gui.progress_bar.set_text(f"Ray {int(prog * 100)}%{eta_str}")
            gui.progress_bar.set_show_text(True)
            return True

        gui._ray_active = False
        gui.progress_bar.set_show_text(False)
        if out_path:
            try:
                gui.cmd.png(out_path, width=0, height=0, dpi=dpi, ray=0, quiet=1)
                gui.show_toast(f"Saved {w}×{h} @ {dpi} DPI PNG")
            except Exception as exc:
                gui.show_toast(f"PNG save failed: {exc}")
        else:
            gui.viewport.queue_draw()
            gui.show_toast(f"Ray trace preview complete ({w}×{h})")
        return False

    GLib.timeout_add(150, _poll)
