'''
Lighting Settings Plugin

(c) 2013-2017 Schrodinger Inc.
'''


def _lightingsettings_gtk():
    import gi
    gi.require_version('Adw', '1')
    gi.require_version('Gtk', '4.0')
    from gi.repository import Adw, Gtk
    from pymol import cmd, gui

    parent = gui.get_gtkwindow()
    dlg = Adw.Dialog(title='Lighting Settings', content_width=400)
    tv = Adw.ToolbarView()
    tv.add_top_bar(Adw.HeaderBar())

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    box.set_margin_start(16)
    box.set_margin_end(16)
    box.set_margin_top(12)
    box.set_margin_bottom(16)

    grp = Adw.PreferencesGroup(title='OpenGL &amp; Ray Lighting')
    params = [
        ('ambient', 'Ambient', 0.0, 1.0, 0.05),
        ('direct', 'Direct', 0.0, 1.0, 0.05),
        ('reflect', 'Reflect', 0.0, 2.0, 0.05),
        ('specular', 'Specular', 0.0, 1.0, 0.05),
        ('shininess', 'Shininess', 1.0, 128.0, 1.0),
        ('power', 'Power', 0.0, 2.0, 0.05),
    ]
    for sname, label, lo, hi, step in params:
        row = Adw.SpinRow.new_with_range(lo, hi, step)
        row.set_title(label)
        try:
            row.set_value(float(cmd.get(sname)))
        except Exception:
            pass
        row.connect('notify::value', lambda r, _p, s=sname: cmd.set(s, r.get_value(), log=1))
        grp.add(row)

    box.append(grp)
    tv.set_content(box)
    dlg.set_child(tv)
    dlg.present(parent)


def lightingsettings():
    from pymol import plugins
    if plugins.HAVE_GTK:
        return _lightingsettings_gtk()
    from . import main
    return main.lightingsettings()


def __init_plugin__(self=None):
    from pymol import plugins
    if plugins.HAVE_GTK:
        plugins.addmenuitemgtk('Lighting Settings', lightingsettings)
    else:
        plugins.addmenuitemqt('Lighting Settings', lightingsettings)
