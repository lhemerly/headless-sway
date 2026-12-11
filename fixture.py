import json, os
from pathlib import Path
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib

root = Path(os.environ["XDG_RUNTIME_DIR"])
app = Gtk.Application(application_id="local.sway.LabFixture")
def activate(app):
    Gtk.Settings.get_default().set_property('gtk-cursor-blink', False)
    win = Gtk.ApplicationWindow(application=app, title="Sway Agent Fixture", decorated=False)
    win.set_default_size(640, 480)
    grid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18,
                   halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
    title = Gtk.Label(label="Before: waiting for a pointer click")
    button = Gtk.Button(label="Verify click")
    entry = Gtk.Entry(placeholder_text="Keyboard verification")
    for item in (title, button, entry):
        grid.append(item)
    win.set_child(grid)
    count = 0
    def record():
        path = root / "fixture.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"clicks": count, "typed": entry.get_text()}))
        tmp.replace(path)
    def on_click(*_):
        nonlocal count
        count += 1
        title.set_label(f"After: confirmed pointer click {count}")
        entry.grab_focus()
        record()
    button.connect("clicked", on_click)
    entry.connect("changed", lambda *_: record())
    win.present()
    def ready():
        ok, rect = button.compute_bounds(win)
        if not ok or rect.get_width() < 1:
            return True
        (root / "fixture.bounds").write_text(json.dumps({
            "x": int(rect.get_x() + rect.get_width() / 2),
            "y": int(rect.get_y() + rect.get_height() / 2)}))
        record()
        return False
    GLib.timeout_add(250, ready)

app.connect("activate", activate)
app.run(None)
