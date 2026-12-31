#!/usr/bin/python3
"""Retro Power: a tray light that shows whether the AC adapter is connected."""
import fcntl
import os
import signal
import sys
import time
from collections import deque
from pathlib import Path

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo

try:  # XApp is Mint's native tray API and supports hover text
    gi.require_version("XApp", "1.0")
    from gi.repository import XApp
except (ValueError, ImportError):
    XApp = None

SYSFS = Path(os.environ.get("RETRO_POWER_SYSFS", "/sys/class/power_supply"))
ICON_DIR = Path(GLib.get_user_cache_dir()) / "retro-power"
POLL_SECONDS = 2
GREEN, AMBER, RED = "#33ff66", "#ffb000", "#ff4433"
INK = (0.02, 0.09, 0.04)
BAR = 34  # title bar height


# ---------------------------------------------------------------- reading power

def read(dev, name):
    try:
        return (dev / name).read_text().strip()
    except (OSError, UnicodeDecodeError):
        return None


def num(dev, name, scale=1e6):
    """sysfs reports micro-units; return volts, amps, watts, Wh or Ah."""
    try:
        return int(read(dev, name)) / scale
    except (TypeError, ValueError):
        return None


def read_battery(dev):
    volts = num(dev, "voltage_now")
    design_volts = num(dev, "voltage_min_design") or volts

    def energy(kind):  # Wh, whether the firmware counts energy or charge
        wh = num(dev, "energy_" + kind)
        if wh is None:
            ah = num(dev, "charge_" + kind)
            if ah is not None and design_volts:
                wh = ah * design_volts
        return wh

    watts = num(dev, "power_now")
    if watts is None:
        amps = num(dev, "current_now")
        if amps is not None and volts:
            watts = amps * volts

    cycles = num(dev, "cycle_count", 1)
    temp = num(dev, "temp", 10)
    return {
        "name": " ".join(filter(None, (read(dev, "manufacturer"),
                                       read(dev, "model_name")))) or dev.name,
        "percent": num(dev, "capacity", 1),
        "status": read(dev, "status") or "Unknown",
        "tech": read(dev, "technology"),
        "watts": abs(watts) if watts is not None else None,
        "volts": volts,
        "now": energy("now"),
        "full": energy("full"),
        "design": energy("full_design"),
        "cycles": int(cycles) if cycles else None,  # 0 usually means "not reported"
        "temp": temp,
    }


def snapshot():
    """Return (plugged, batteries). plugged is None if nothing reports it."""
    mains, usb, batteries = [], [], []
    try:
        devices = sorted(SYSFS.iterdir())
    except OSError:
        devices = []
    for dev in devices:
        kind = read(dev, "type") or ""
        if read(dev, "scope") == "Device":  # mouse, keyboard, headset...
            continue
        if kind == "Battery":
            batteries.append(read_battery(dev))
        elif kind == "Mains" or kind.startswith("USB"):
            online = read(dev, "online")
            if online is not None:
                (mains if kind == "Mains" else usb).append(online != "0")
    # USB-C ports can report "online" for other reasons, so trust Mains first
    sources = mains or usb
    return (any(sources) if sources else None), batteries


# ---------------------------------------------------------------- formatting

def total(batteries, key):
    values = [b[key] for b in batteries]
    return sum(values) if values and None not in values else None


def percent_of(batteries):
    now, full = total(batteries, "now"), total(batteries, "full")
    if now is not None and full:
        return min(100, 100 * now / full)
    values = [b["percent"] for b in batteries if b["percent"] is not None]
    return sum(values) / len(values) if values else None


def bar(percent, width=10):
    filled = round(max(0, min(100, percent)) / 100 * width)
    return "█" * filled + "░" * (width - filled)


def clock(hours):
    minutes = round(hours * 60)
    return f"{minutes // 60}h {minutes % 60:02d}m"


def report(plugged, batteries, aligned=True):
    title = {True: "AC ADAPTER: CONNECTED",
             False: "AC ADAPTER: NOT CONNECTED",
             None: "AC ADAPTER: UNKNOWN"}[plugged]
    lines = [title, "-" * 30]
    if not batteries:
        return "\n".join(lines + ["NO BATTERY DETECTED"])

    def row(label, value):
        lines.append(f"{label:<9}{value}" if aligned else f"{label}: {value}")

    percent = percent_of(batteries)
    if percent is not None:
        row("CHARGE", f"{bar(percent)} {percent:3.0f}%")
    full, design = total(batteries, "full"), total(batteries, "design")
    if full is not None and design:
        health = 100 * full / design
        row("HEALTH", f"{bar(health)} {health:3.0f}%")
    row("STATE", " / ".join(b["status"].upper() for b in batteries))

    watts = total(batteries, "watts")
    states = {b["status"] for b in batteries}
    if watts is not None:
        if "Discharging" in states:
            row("DRAW", f"{watts:.1f} W from battery")
            now = total(batteries, "now")
            if now is not None and watts > 0.5:
                row("LEFT", "about " + clock(now / watts))
        elif "Charging" in states:
            row("INTAKE", f"{watts:.1f} W into battery")
        else:
            row("FLOW", f"{watts:.1f} W at battery")

    if full is not None and design:
        row("CAPACITY", f"{full:.1f} of {design:.1f} Wh")
    for i, b in enumerate(batteries):
        if len(batteries) > 1:
            lines.append(f"[BATTERY {i + 1}]")
        if b["volts"] is not None:
            row("VOLTAGE", f"{b['volts']:.2f} V")
        if b["cycles"] is not None:
            row("CYCLES", b["cycles"])
        if b["temp"] is not None:
            row("TEMP", f"{b['temp']:.1f} °C")
        row("CELL", " ".join(filter(None, (b["name"], b["tech"])))[:28])
    return "\n".join(lines)


# ---------------------------------------------------------------- pixel icons

PLUG = [
    "................",
    ".....##..##.....",
    ".....##..##.....",
    ".....##..##.....",
    "...##########...",
    "...##########...",
    "...##########...",
    "...##########...",
    "....########....",
    ".....######.....",
    ".......##.......",
    ".......##.......",
    ".......##.......",
    "........##......",
    ".........##.....",
    "................",
]


def icon(plugged, percent):
    """Write a 16x16 pixel-art SVG and return its path."""
    pixels = []  # (x, y, width, height)
    if plugged:
        name, colour = "plug", GREEN
        pixels = [(x, y, 1, 1) for y, line in enumerate(PLUG)
                  for x, c in enumerate(line) if c == "#"]
    elif plugged is None:
        name, colour = "unknown", RED
        pixels = [(5, 3, 6, 2), (9, 5, 2, 3), (7, 7, 2, 3), (7, 12, 2, 2)]
    else:
        level = 0 if percent is None else max(1, min(4, int(percent // 25) + 1))
        colour = RED if percent is not None and percent <= 20 else AMBER
        name = f"battery-{level}-{colour[1:]}"
        pixels = [(6, 1, 4, 2),                     # terminal
                  (3, 3, 10, 1), (3, 14, 10, 1),    # top, bottom
                  (3, 4, 1, 10), (12, 4, 1, 10)]    # sides
        pixels += [(5, 12 - 2 * i, 6, 1) for i in range(level)]
    def rects(grow):
        return "".join(f'<rect x="{x - grow}" y="{y - grow}" '
                       f'width="{w + 2 * grow}" height="{h + 2 * grow}"/>'
                       for x, y, w, h in pixels)

    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" '
           'viewBox="0 0 16 16" shape-rendering="crispEdges">'
           f'<g fill="#0b140d">{rects(0.5)}</g>'
           f'<g fill="{colour}">{rects(0)}</g></svg>')
    path = ICON_DIR / f"{name}.svg"
    if not path.exists() or path.read_text() != svg:
        ICON_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(svg)
    return str(path)


# ---------------------------------------------------------------- CRT window

class Terminal(Gtk.Window):
    """Frameless window that draws its own title bar and square buttons."""

    def __init__(self):
        super().__init__(title="RETRO POWER")
        self.set_decorated(False)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.text, self.colour, self.history = "", GREEN, []
        self.base = (0, 0)  # natural size of the contents
        self.maximized = False
        self.area = Gtk.DrawingArea()
        self.area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.area.connect("draw", self.draw)
        self.area.connect("button-press-event", self.click)
        self.add(self.area)
        self.connect("delete-event", lambda w, e: w.hide() or True)
        self.connect("window-state-event", self.state_changed)
        self.connect("key-press-event",
                     lambda w, e: e.keyval == Gdk.KEY_Escape and w.hide())

    def update(self, text, colour, history, icon_path):
        self.text, self.colour, self.history = text, colour, history
        self.set_icon_from_file(icon_path)
        width, height = self.layout(self.area).get_pixel_size()
        base = (max(width, 320) + 48, height + 130)
        if base != self.base:
            self.base = base
            self.area.set_size_request(base[0], base[1] + BAR)
            if not self.maximized:
                self.resize(base[0], base[1] + BAR)
        self.area.queue_draw()

    def state_changed(self, _window, event):
        self.maximized = bool(event.new_window_state & Gdk.WindowState.MAXIMIZED)

    def minimized(self):
        window = self.get_window()
        return bool(window and window.get_state() & Gdk.WindowState.ICONIFIED)

    def buttons(self):
        """(name, x, y, size) of minimise, maximise and close."""
        width = self.area.get_allocated_width()
        return [(name, width - 30 * (3 - i), 6, 22)
                for i, name in enumerate(("min", "max", "close"))]

    def click(self, _area, event):
        if event.button != 1:
            return
        for name, x, y, size in self.buttons():
            if x <= event.x <= x + size and y <= event.y <= y + size:
                if event.type == Gdk.EventType.BUTTON_PRESS:
                    {"min": self.iconify, "max": self.toggle_max,
                     "close": self.hide}[name]()
                return True
        if event.y < BAR:
            if event.type == Gdk.EventType.DOUBLE_BUTTON_PRESS:
                self.toggle_max()
            else:
                self.begin_move_drag(1, int(event.x_root), int(event.y_root),
                                     event.time)

    def toggle_max(self):
        self.unmaximize() if self.maximized else self.maximize()

    def layout(self, widget, text=None, font="Monospace Bold 11"):
        layout = widget.create_pango_layout(self.text if text is None else text)
        layout.set_font_description(Pango.FontDescription(font))
        return layout

    def write(self, cr, x, y, layout):
        cr.move_to(x, y)
        PangoCairo.show_layout(cr, layout)

    def draw(self, area, cr):
        width, height = area.get_allocated_width(), area.get_allocated_height()
        rgb = [int(self.colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        cr.set_source_rgb(*(c * 0.9 for c in rgb))
        cr.paint()

        # title bar
        cr.set_source_rgb(*INK)
        cr.rectangle(0, 0, width, BAR)
        cr.fill()
        cr.set_source_rgb(*rgb)
        self.write(cr, 12, 8, self.layout(area, "■ RETRO POWER"))
        cr.set_line_width(2)
        for name, x, y, size in self.buttons():
            cr.rectangle(x, y, size, size)
            cr.stroke()
            if name == "min":
                cr.rectangle(x + 5, y + size - 8, size - 10, 3)
                cr.fill()
            elif name == "max":
                inset = 7 if self.maximized else 5
                cr.rectangle(x + inset, y + inset,
                             size - 2 * inset, size - 2 * inset)
                cr.stroke()
            else:
                for start, end in ((6, size - 6), (size - 6, 6)):
                    cr.move_to(x + start, y + 6)
                    cr.line_to(x + end, y + size - 6)
                cr.stroke()

        # contents, scaled up and centred when the window is larger
        base_w, base_h = self.base
        scale = max(1, min(width / base_w, (height - BAR) / base_h))
        cr.save()
        cr.translate((width - base_w * scale) / 2,
                     BAR + (height - BAR - base_h * scale) / 2)
        cr.scale(scale, scale)
        cr.set_source_rgb(*INK)
        self.write(cr, 24, 20, self.layout(area))

        base = base_h - 18
        peak = max([w for w in self.history if w is not None] + [10])
        self.write(cr, 24, base - 78, self.layout(
            area, f"BATTERY WATTS  (peak scale {peak:.0f})", "Monospace Bold 8"))
        step = (base_w - 48) / 60
        for i, watts in enumerate(self.history):
            if watts is None:
                continue
            for block in range(max(1, round(watts / peak * 10))):
                cr.rectangle(24 + i * step, base - block * 5 - 4, step - 1, 4)
        cr.fill()
        cr.restore()

        cr.set_source_rgba(0, 0, 0, 0.12)  # scanlines
        for y in range(BAR, height, 3):
            cr.rectangle(0, y, width, 1)
        cr.fill()
        cr.set_source_rgb(*INK)  # frame
        cr.set_line_width(4)
        cr.rectangle(0, 0, width, height)
        cr.stroke()


# ---------------------------------------------------------------- tray

class Tray:
    def __init__(self):
        self.window = Terminal()
        self.history = deque(maxlen=60)
        self.last_sample = 0
        self.menu = Gtk.Menu()
        for label, action in (("Show details", self.show), ("Quit", Gtk.main_quit)):
            item = Gtk.MenuItem(label=label)
            item.connect("activate", lambda _i, a=action: a())
            self.menu.append(item)
        self.menu.show_all()

        if XApp:
            self.icon = XApp.StatusIcon()
            self.icon.set_name("retro-power")
            self.icon.set_secondary_menu(self.menu)
            self.icon.connect("activate", lambda *a: self.toggle())
        else:
            self.icon = Gtk.StatusIcon()
            self.icon.connect("activate", lambda *a: self.toggle())
            self.icon.connect("popup-menu", lambda _i, button, when:
                              self.menu.popup(None, None, None, None, button, when))
        self.refresh()
        GLib.timeout_add_seconds(POLL_SECONDS, self.refresh)

    def refresh(self):
        plugged, batteries = snapshot()
        if time.monotonic() - self.last_sample >= POLL_SECONDS - 0.5:
            self.history.append(total(batteries, "watts"))
            self.last_sample = time.monotonic()
        percent = percent_of(batteries)
        path = icon(plugged, percent)
        text = report(plugged, batteries)
        if XApp:
            self.icon.set_icon_name(path)
        else:
            self.icon.set_from_file(path)
        self.icon.set_tooltip_text(report(plugged, batteries, aligned=False))
        colour = GREEN if plugged else RED if plugged is None else AMBER
        self.window.update(text, colour, list(self.history), path)
        return True  # keep the timer running

    def show(self):
        self.refresh()
        self.window.show_all()
        self.window.deiconify()
        self.window.present()

    def toggle(self):
        if self.window.get_visible() and not self.window.minimized():
            self.window.hide()
        else:
            self.show()


def main():
    if "--status" in sys.argv:
        print(report(*snapshot()))
        return
    if "--icon" in sys.argv:  # used by the installer for the app icon
        target = Path(sys.argv[sys.argv.index("--icon") + 1])
        target.write_text(Path(icon(True, None)).read_text())
        return
    # these make the taskbar match the window to retro-power.desktop
    GLib.set_prgname("retro-power")
    Gdk.set_program_class("retro-power")

    lock = open(Path(GLib.get_user_runtime_dir()) / "retro-power.lock", "a+")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.seek(0)
        pid = lock.read().strip()
        if "--show" in sys.argv and pid.isdigit():
            os.kill(int(pid), signal.SIGUSR1)  # ask the running copy to open
            return
        sys.exit("Retro Power is already running.")

    tray = Tray()
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1,
                         lambda: tray.show() or True)
    lock.truncate(0)
    lock.write(str(os.getpid()))
    lock.flush()
    if "--show" in sys.argv:
        tray.show()
    Gtk.main()


if __name__ == "__main__":
    main()
