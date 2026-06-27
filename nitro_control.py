#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Nitro Control — control ventilatoare + termică pentru Acer Nitro AN515-57.

  • Gauge-uri circulare animate pentru CPU / GPU
  • Trei moduri: Auto (BIOS) · Manual (slidere) · Curbă (automat după temperatură)
  • Editor de curbă cu puncte pe care le tragi cu mouse-ul
  • Profil termic + opțiuni sistem (baterie, USB, LCD, animație boot)
  • Totul persistă după închidere ȘI după reboot (daemon-ul aplică la boot)

Aplicația scrie doar configurația; daemon-ul (nitro_daemon.py) reglează fanii.
Rulează ca utilizator normal:   python3 nitro_control.py
"""

import os
import glob
import json
import math
import shlex
import subprocess
import tkinter as tk
from tkinter import messagebox

# ---------------------------------------------------------------------------
BASE = "/sys/devices/platform/acer-wmi"
NITRO = os.path.join(BASE, "nitro_sense")
FAN = os.path.join(NITRO, "fan_speed")
ACPI_PROFILE = "/sys/firmware/acpi/platform_profile"
ACPI_CHOICES = "/sys/firmware/acpi/platform_profile_choices"
CFG = "/etc/nitro-control/config.json"

DEFAULT_CONFIG = {
    "mode": "auto",
    "manual": {"cpu": 50, "gpu": 50},
    "curve": [
        {"temp": 50, "speed": 0}, {"temp": 60, "speed": 40},
        {"temp": 70, "speed": 65}, {"temp": 80, "speed": 85}, {"temp": 90, "speed": 100},
    ],
    "poll": 2,
}

# Paletă
BG, CARD, CARD2, LINE = "#0d0d15", "#171723", "#21212f", "#2c2c3d"
FG, MUTED, ACCENT = "#ececf2", "#7b7b91", "#ff3b47"
COOL, WARM, HOT, TRACK = "#3ddc84", "#ffc341", "#ff4d4d", "#262636"
FONT, MONO = "DejaVu Sans", "DejaVu Sans Mono"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except Exception:
        return None


def write(path, value):
    value = str(value)
    try:
        with open(path, "w") as f:
            f.write(value)
        return True, ""
    except PermissionError:
        try:
            subprocess.run(["pkexec", "bash", "-c",
                            f"printf '%s' {shlex.quote(value)} > {shlex.quote(path)}"], check=True)
            return True, ""
        except Exception as e:
            return False, str(e)
    except Exception as e:
        return False, str(e)


def supported(path):
    v = read(path)
    return v is not None and v.strip() != "-1"


def read_sensors():
    fans, temps = [], []
    for hw in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        name = read(os.path.join(hw, "name")) or "?"
        for fi in sorted(glob.glob(os.path.join(hw, "fan*_input"))):
            r = read(fi)
            if r is not None:
                lbl = read(fi.replace("_input", "_label")) or os.path.basename(fi).replace("_input", "")
                fans.append((name, lbl, r))
        for ti in sorted(glob.glob(os.path.join(hw, "temp*_input"))):
            v = read(ti)
            if v is None:
                continue
            try:
                lbl = read(ti.replace("_input", "_label")) or os.path.basename(ti).replace("_input", "")
                temps.append((name, lbl, int(v) / 1000.0))
            except ValueError:
                pass
    return fans, temps


def cpu_temp(temps):
    for nm, lbl, v in temps:
        if "coretemp" in nm and "Package" in lbl:
            return v
    cs = [v for nm, lbl, v in temps if "coretemp" in nm]
    return max(cs) if cs else max((v for _, _, v in temps), default=None)


def gpu_temp():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=2)
        return float(out.stdout.strip().splitlines()[0])
    except Exception:
        return None


def applied_speed():
    raw = read(FAN)
    if not raw:
        return None
    try:
        return int(float(raw.replace(" ", "").split(",")[0]))
    except (ValueError, IndexError):
        return None


def zone_color(t):
    if t is None:
        return MUTED
    return COOL if t < 60 else (WARM if t < 80 else HOT)


# ---------------------------------------------------------------------------
# Gauge circular animat
# ---------------------------------------------------------------------------
class Gauge:
    SWEEP, START = 270, 225

    def __init__(self, parent, size=150):
        self.size, self.target, self.current, self.has = size, 0.0, 0.0, False
        self.canvas = tk.Canvas(parent, width=size, height=size, bg=CARD, highlightthickness=0, bd=0)

    def pack(self, **kw):
        self.canvas.pack(**kw)

    def set_target(self, v):
        self.has = v is not None
        self.target = max(0.0, min(110.0, v)) if v is not None else 0.0

    def animate(self):
        self.current += (self.target - self.current) * 0.22
        if abs(self.target - self.current) < 0.15:
            self.current = self.target
        self._draw()

    def _draw(self):
        c, s = self.canvas, self.size
        c.delete("all")
        pad, stroke = s * 0.13, int(s * 0.085)
        box = (pad, pad, s - pad, s - pad)
        c.create_arc(*box, start=self.START, extent=-self.SWEEP, style=tk.ARC, width=stroke, outline=TRACK)
        pct = max(0.0, min(1.0, self.current / 100.0))
        if pct > 0 and self.has:
            c.create_arc(*box, start=self.START, extent=-self.SWEEP * pct, style=tk.ARC,
                         width=stroke, outline=zone_color(self.current))
        c.create_text(s / 2, s / 2 + 2, text=f"{self.current:.0f}" if self.has else "--",
                      fill=FG, font=(FONT, int(s * 0.26), "bold"))
        c.create_text(s / 2, s * 0.70, text="°C", fill=MUTED, font=(FONT, int(s * 0.10)))


# ---------------------------------------------------------------------------
# Segmented control
# ---------------------------------------------------------------------------
class Segmented:
    def __init__(self, parent, options, command, bg=CARD):
        self.command, self.value, self.buttons = command, None, {}
        self.frame = tk.Frame(parent, bg=bg)
        for i, opt in enumerate(options):
            b = tk.Label(self.frame, text=opt, bg=CARD2, fg=FG, font=(FONT, 10, "bold"),
                         padx=10, pady=9, cursor="hand2")
            b.pack(side="left", expand=True, fill="x", padx=(0 if i == 0 else 2, 0))
            b.bind("<Button-1>", lambda e, o=opt: self._select(o))
            b.bind("<Enter>", lambda e, o=opt: self._hover(o, True))
            b.bind("<Leave>", lambda e, o=opt: self._hover(o, False))
            self.buttons[opt] = b

    def _hover(self, opt, on):
        if self.value != opt:
            self.buttons[opt].config(bg=LINE if on else CARD2)

    def _select(self, opt):
        if self.value != opt:
            self.value = opt
            self._refresh()
            self.command(opt)

    def set_silent(self, opt):
        self.value = opt
        self._refresh()

    def _refresh(self):
        for o, b in self.buttons.items():
            a = (o == self.value)
            b.config(bg=ACCENT if a else CARD2, fg="#ffffff" if a else FG)

    def pack(self, **kw):
        self.frame.pack(**kw)


# ---------------------------------------------------------------------------
# Editor de curbă (puncte draggable)
# ---------------------------------------------------------------------------
class CurveEditor:
    TMIN, TMAX = 40, 95

    def __init__(self, parent, points, on_change):
        self.points = [dict(p) for p in points]
        self.on_change = on_change
        self.drag = None
        self.live = None   # (temp, speed)

        self.canvas = tk.Canvas(parent, height=185, bg=CARD, highlightthickness=0, bd=0)
        self.canvas.pack(fill="x", padx=4, pady=(2, 6))
        self.canvas.bind("<Configure>", lambda e: self._draw())
        self.canvas.bind("<Button-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._move)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<Double-Button-1>", self._remove_pt)

    # geometrie
    def _geo(self):
        w = self.canvas.winfo_width() or 390
        h = self.canvas.winfo_height() or 185
        pl, pr, pt, pb = 34, 14, 12, 22
        return w, h, pl, pr, pt, pb, w - pl - pr, h - pt - pb

    def _px(self, temp):
        _, _, pl, _, _, _, pw, _ = self._geo()
        return pl + (temp - self.TMIN) / (self.TMAX - self.TMIN) * pw

    def _py(self, speed):
        _, _, _, _, pt, _, _, ph = self._geo()
        return pt + (1 - speed / 100.0) * ph

    def _to_temp(self, x):
        _, _, pl, _, _, _, pw, _ = self._geo()
        return round((x - pl) / pw * (self.TMAX - self.TMIN) + self.TMIN)

    def _to_speed(self, y):
        _, _, _, _, pt, _, _, ph = self._geo()
        return round((1 - (y - pt) / ph) * 100)

    # interacțiune
    def _hit(self, x, y):
        for i, p in enumerate(self.points):
            if abs(self._px(p["temp"]) - x) < 15 and abs(self._py(p["speed"]) - y) < 15:
                return i
        return None

    def _press(self, e):
        self.drag = self._hit(e.x, e.y)

    def _move(self, e):
        if self.drag is None:
            return
        i = self.drag
        pts = self.points
        sp = max(0, min(100, self._to_speed(e.y)))
        lo = pts[i - 1]["temp"] + 1 if i > 0 else self.TMIN
        hi = pts[i + 1]["temp"] - 1 if i < len(pts) - 1 else self.TMAX
        tm = max(lo, min(hi, self._to_temp(e.x)))
        pts[i] = {"temp": tm, "speed": sp}
        self._draw()

    def _release(self, e):
        if self.drag is not None:
            self.drag = None
            self.on_change(self.get_points())

    def _remove_pt(self, e):
        i = self._hit(e.x, e.y)
        if i is not None and len(self.points) > 2:
            del self.points[i]
            self._draw()
            self.on_change(self.get_points())

    def add_point(self):
        pts = sorted(self.points, key=lambda p: p["temp"])
        # inserează la cel mai mare gol de temperatură
        gap, idx = -1, 0
        for k in range(len(pts) - 1):
            d = pts[k + 1]["temp"] - pts[k]["temp"]
            if d > gap:
                gap, idx = d, k
        nt = (pts[idx]["temp"] + pts[idx + 1]["temp"]) // 2
        ns = (pts[idx]["speed"] + pts[idx + 1]["speed"]) // 2
        self.points = pts
        self.points.insert(idx + 1, {"temp": nt, "speed": ns})
        self._draw()
        self.on_change(self.get_points())

    def reset(self):
        self.points = [dict(p) for p in DEFAULT_CONFIG["curve"]]
        self._draw()
        self.on_change(self.get_points())

    def get_points(self):
        return sorted((dict(p) for p in self.points), key=lambda p: p["temp"])

    def set_live(self, temp, speed):
        self.live = (temp, speed)
        self._draw()

    # desen
    def _draw(self):
        c = self.canvas
        w, h, pl, pr, pt, pb, pw, ph = self._geo()
        if pw <= 2:
            return
        c.delete("all")

        # grilă + etichete Y (0/50/100%)
        for s in (0, 50, 100):
            y = self._py(s)
            c.create_line(pl, y, w - pr, y, fill=LINE)
            c.create_text(pl - 6, y, text=f"{s}", fill=MUTED, font=(FONT, 8), anchor="e")
        # etichete X (°C)
        for t in range(self.TMIN, self.TMAX + 1, 10):
            x = self._px(t)
            c.create_line(x, pt, x, h - pb, fill=LINE)
            c.create_text(x, h - pb + 10, text=f"{t}", fill=MUTED, font=(FONT, 8))

        pts = self.get_points()
        # linie curbă (plat sub primul / peste ultimul)
        coords = [pl, self._py(pts[0]["speed"])]
        for p in pts:
            coords += [self._px(p["temp"]), self._py(p["speed"])]
        coords += [w - pr, self._py(pts[-1]["speed"])]
        c.create_line(*coords, fill=ACCENT, width=2, smooth=False)

        # marker live
        if self.live and self.live[0]:
            lt = max(self.TMIN, min(self.TMAX, self.live[0]))
            lx, ly = self._px(lt), self._py(self.live[1] or 0)
            c.create_line(lx, pt, lx, h - pb, fill=zone_color(self.live[0]), dash=(3, 3))
            c.create_oval(lx - 5, ly - 5, lx + 5, ly + 5, fill=zone_color(self.live[0]), outline="#ffffff")

        # puncte (handles)
        for p in pts:
            x, y = self._px(p["temp"]), self._py(p["speed"])
            c.create_oval(x - 6, y - 6, x + 6, y + 6, fill=ACCENT, outline="#ffffff", width=2)
            c.create_text(x, y - 14, text=f"{p['temp']}°→{p['speed']}%", fill=FG, font=(FONT, 8))


# ---------------------------------------------------------------------------
# Aplicația
# ---------------------------------------------------------------------------
class App:
    def __init__(self, root):
        self.root, self.alive = root, True
        self.config = self._load_config()
        root.title("Nitro Control")
        root.configure(bg=BG)
        root.geometry("470x880")
        root.minsize(450, 780)
        root.protocol("WM_DELETE_WINDOW", self._close)

        if not os.path.isdir(NITRO):
            self._driver_missing()
            return

        self._header()
        self._gauges()
        self._fan_section()
        self._profile_section()
        self._options_section()
        self._status_bar()

        self._sync_from_config()
        self._animate()
        self._poll()

    # ---- config ----
    def _load_config(self):
        try:
            with open(CFG) as f:
                return {**DEFAULT_CONFIG, **json.load(f)}
        except Exception:
            return json.loads(json.dumps(DEFAULT_CONFIG))

    def _save_config(self):
        ok, err = write(CFG, json.dumps(self.config))
        if not ok:
            self._set_status(f"Eroare salvare config: {err}", HOT)
        return ok

    # ---- ecrane ----
    def _driver_missing(self):
        f = tk.Frame(self.root, bg=BG)
        f.pack(expand=True, fill="both", padx=26, pady=26)
        tk.Label(f, text="Driver neîncărcat", bg=BG, fg=ACCENT, font=(FONT, 17, "bold")).pack(pady=(46, 10))
        tk.Label(f, text="Rulează instalarea:", bg=BG, fg=FG, font=(FONT, 11)).pack(pady=6)
        tk.Label(f, text="sudo ./install.sh", bg=CARD, fg=COOL, font=(MONO, 11), padx=18, pady=14).pack(pady=14)

    def _header(self):
        h = tk.Frame(self.root, bg=BG)
        h.pack(fill="x", padx=24, pady=(20, 4))
        left = tk.Frame(h, bg=BG)
        left.pack(side="left")
        tk.Label(left, text="NITRO", bg=BG, fg=FG, font=(FONT, 18, "bold")).pack(side="left")
        tk.Label(left, text="CONTROL", bg=BG, fg=ACCENT, font=(FONT, 18, "bold")).pack(side="left", padx=(6, 0))
        tk.Label(h, text="AN515-57", bg=BG, fg=MUTED, font=(FONT, 10)).pack(side="right", pady=(8, 0))

    def _gauges(self):
        card = tk.Frame(self.root, bg=CARD)
        card.pack(fill="x", padx=20, pady=10)
        wrap = tk.Frame(card, bg=CARD)
        wrap.pack(pady=16)
        for attr, name in (("g_cpu", "CPU"), ("g_gpu", "GPU")):
            col = tk.Frame(wrap, bg=CARD)
            col.pack(side="left", padx=16)
            g = Gauge(col)
            g.pack()
            setattr(self, attr, g)
            tk.Label(col, text=name, bg=CARD, fg=MUTED, font=(FONT, 11, "bold")).pack(pady=(2, 0))
        self.lbl_fans = tk.Label(card, text="…", bg=CARD, fg=MUTED, font=(FONT, 10))
        self.lbl_fans.pack(pady=(0, 14))

    def _fan_section(self):
        card = tk.Frame(self.root, bg=CARD)
        card.pack(fill="x", padx=20, pady=10)
        tk.Label(card, text="VENTILATOARE", bg=CARD, fg=MUTED,
                 font=(FONT, 9, "bold")).pack(anchor="w", padx=18, pady=(14, 8))
        self.fan_mode = Segmented(card, ["Auto", "Manual", "Curbă"], self._on_fan_mode)
        self.fan_mode.pack(fill="x", padx=18)

        # --- panou Manual ---
        self.manual_panel = tk.Frame(card, bg=CARD)
        self.cpu_val = tk.IntVar(value=self.config["manual"]["cpu"])
        self.gpu_val = tk.IntVar(value=self.config["manual"]["gpu"])
        self.s_cpu = self._slider(self.manual_panel, "CPU", self.cpu_val)
        self.s_gpu = self._slider(self.manual_panel, "GPU", self.gpu_val)
        mb = tk.Frame(self.manual_panel, bg=CARD)
        mb.pack(fill="x", padx=18, pady=(8, 4))
        self._btn(mb, "Max (100%)", self._set_max).pack(fill="x")

        # --- panou Curbă ---
        self.curve_panel = tk.Frame(card, bg=CARD)
        tk.Label(self.curve_panel, text="Trage punctele · dublu-click șterge un punct",
                 bg=CARD, fg=MUTED, font=(FONT, 9)).pack(anchor="w", padx=18, pady=(6, 0))
        holder = tk.Frame(self.curve_panel, bg=CARD)
        holder.pack(fill="x", padx=14)
        self.curve = CurveEditor(holder, self.config["curve"], self._on_curve_change)
        cb = tk.Frame(self.curve_panel, bg=CARD)
        cb.pack(fill="x", padx=18, pady=(2, 6))
        self._btn(cb, "+ Punct", lambda: self.curve.add_point()).pack(side="left", expand=True, fill="x", padx=(0, 4))
        self._btn(cb, "Reset", lambda: self.curve.reset()).pack(side="left", expand=True, fill="x", padx=(4, 0))

        tk.Frame(card, bg=CARD, height=12).pack()

    def _slider(self, parent, label, var):
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", padx=18, pady=(8, 0))
        head = tk.Frame(row, bg=CARD)
        head.pack(fill="x")
        tk.Label(head, text=label, bg=CARD, fg=FG, font=(FONT, 10, "bold")).pack(side="left")
        vlbl = tk.Label(head, text=f"{var.get()}%", bg=CARD, fg=ACCENT, font=(FONT, 10, "bold"))
        vlbl.pack(side="right")
        sc = tk.Scale(row, from_=0, to=100, orient="horizontal", variable=var, showvalue=False,
                      bg=CARD, fg=FG, troughcolor=TRACK, highlightthickness=0, bd=0,
                      sliderrelief="flat", activebackground=ACCENT, sliderlength=22,
                      command=lambda v, l=vlbl: l.config(text=f"{int(float(v))}%"))
        sc.bind("<ButtonRelease-1>", lambda e: self._apply_manual())
        sc.pack(fill="x", pady=(2, 4))
        return sc

    def _profile_section(self):
        if not os.path.exists(ACPI_PROFILE):
            self.profile = None
            return
        card = tk.Frame(self.root, bg=CARD)
        card.pack(fill="x", padx=20, pady=10)
        tk.Label(card, text="PROFIL TERMIC", bg=CARD, fg=MUTED,
                 font=(FONT, 9, "bold")).pack(anchor="w", padx=18, pady=(14, 8))
        choices = (read(ACPI_CHOICES) or "balanced performance").split()
        labels = [c.capitalize() for c in choices]
        self._profile_map = dict(zip(labels, choices))
        self.profile = Segmented(card, labels, self._on_profile)
        self.profile.pack(fill="x", padx=18, pady=(0, 16))

    def _options_section(self):
        card = tk.Frame(self.root, bg=CARD)
        card.pack(fill="x", padx=20, pady=10)
        tk.Label(card, text="OPȚIUNI SISTEM", bg=CARD, fg=MUTED,
                 font=(FONT, 9, "bold")).pack(anchor="w", padx=18, pady=(14, 8))
        self._toggle(card, "Limită încărcare baterie (80%)", os.path.join(NITRO, "battery_limiter"))
        self._toggle(card, "Animație + sunet la pornire", os.path.join(NITRO, "boot_animation_sound"))
        self._toggle(card, "LCD Override (reduce ghosting)", os.path.join(NITRO, "lcd_override"))
        usb = os.path.join(NITRO, "usb_charging")
        if supported(usb):
            row = tk.Frame(card, bg=CARD)
            row.pack(fill="x", padx=18, pady=5)
            tk.Label(row, text="Încărcare USB cu laptopul oprit", bg=CARD, fg=FG, font=(FONT, 10)).pack(side="left")
            self.usb_var = tk.StringVar(value=read(usb) or "0")
            om = tk.OptionMenu(row, self.usb_var, "0", "10", "20", "30",
                               command=lambda v: self._set_file(usb, v, "Încărcare USB"))
            om.config(bg=CARD2, fg=FG, activebackground=ACCENT, highlightthickness=0, bd=0,
                      font=(FONT, 9), width=4, takefocus=0)
            om["menu"].config(bg=CARD2, fg=FG, activebackground=ACCENT)
            om.pack(side="right")
        tk.Frame(card, bg=CARD, height=12).pack()

    def _toggle(self, parent, label, path):
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", padx=18, pady=5)
        ok = supported(path)
        var = tk.IntVar(value=1 if (read(path) or "0").strip() == "1" else 0)
        tk.Checkbutton(row, text=label if ok else f"{label}  (nesuportat)", variable=var,
                       command=lambda: self._set_file(path, var.get(), label),
                       bg=CARD, fg=FG if ok else MUTED, selectcolor=CARD2, activebackground=CARD,
                       activeforeground=FG, font=(FONT, 10), anchor="w", highlightthickness=0, bd=0,
                       state="normal" if ok else "disabled").pack(anchor="w")

    def _status_bar(self):
        self.status = tk.Label(self.root, text="Gata.", bg=BG, fg=MUTED, font=(FONT, 9), anchor="w")
        self.status.pack(fill="x", side="bottom", padx=26, pady=(2, 12))

    # ---- widget-uri ----
    def _btn(self, parent, text, cmd, accent=False):
        return tk.Button(parent, text=text, command=cmd, bg=ACCENT if accent else CARD2,
                         fg="#ffffff" if accent else FG, activebackground=HOT if accent else LINE,
                         activeforeground="#ffffff", font=(FONT, 10, "bold"), bd=0, relief="flat",
                         padx=10, pady=8, cursor="hand2")

    # ---- logică ----
    def _set_status(self, msg, color=MUTED):
        if self.alive:
            self.status.config(text=msg, fg=color)

    def _sync_from_config(self):
        mode = self.config.get("mode", "auto")
        self.fan_mode.set_silent({"manual": "Manual", "curve": "Curbă"}.get(mode, "Auto"))
        if mode == "manual":
            self.manual_panel.pack(fill="x")
        elif mode == "curve":
            self.curve_panel.pack(fill="x")
        if self.profile:
            cur = read(ACPI_PROFILE)
            for lbl, val in self._profile_map.items():
                if val == cur:
                    self.profile.set_silent(lbl)

    def _on_fan_mode(self, mode):
        self.manual_panel.pack_forget()
        self.curve_panel.pack_forget()
        if mode == "Manual":
            self.manual_panel.pack(fill="x")
            self.config["mode"] = "manual"
            self._save_config()
            self._apply_manual()
        elif mode == "Curbă":
            self.curve_panel.pack(fill="x")
            self.config["mode"] = "curve"
            self._save_config()
            self._set_status("Curbă activă · daemon reglează după temperatură", COOL)
            self.root.after(50, lambda: self.curve._draw())
        else:  # Auto
            self.config["mode"] = "auto"
            self._save_config()
            write(FAN, "0,0")
            self._set_status("Mod automat (BIOS)", COOL)

    def _apply_manual(self):
        if self.fan_mode.value != "Manual":
            return
        cpu, gpu = self.cpu_val.get(), self.gpu_val.get()
        self.config["mode"] = "manual"
        self.config["manual"] = {"cpu": cpu, "gpu": gpu}
        self._save_config()
        write(FAN, f"{cpu},{gpu}")   # aplicare instant
        self._set_status(f"Manual · CPU {cpu}%  GPU {gpu}%", COOL)

    def _set_max(self):
        self.cpu_val.set(100)
        self.gpu_val.set(100)
        self._apply_manual()

    def _on_curve_change(self, points):
        self.config["mode"] = "curve"
        self.config["curve"] = points
        self._save_config()
        self._set_status("Curbă salvată · se aplică automat", COOL)

    def _on_profile(self, label):
        val = self._profile_map.get(label, label.lower())
        ok, err = write(ACPI_PROFILE, val)
        self._set_status(f"Profil: {label}" if ok else f"Eroare profil: {err}", COOL if ok else HOT)

    def _set_file(self, path, value, label):
        ok, err = write(path, value)
        txt = "pornit" if str(value) == "1" else ("oprit" if str(value) == "0" else value)
        self._set_status(f"{label}: {txt}" if ok else f"Eroare: {err}", COOL if ok else HOT)

    # ---- bucle ----
    def _animate(self):
        if not self.alive:
            return
        self.g_cpu.animate()
        self.g_gpu.animate()
        self.root.after(33, self._animate)

    def _poll(self):
        if not self.alive:
            return
        fans, temps = read_sensors()
        ct, gt = cpu_temp(temps), gpu_temp()
        self.g_cpu.set_target(ct)
        self.g_gpu.set_target(gt)

        if fans:
            txt = "    ".join(f"{lbl}  {int(r)} rpm" for _, lbl, r in fans)
        else:
            sp = applied_speed()
            txt = f"viteză aplicată: {sp}%   (rpm neexpus de driver)" if sp is not None \
                else "rpm neexpus de driver"
        self.lbl_fans.config(text=txt)

        if self.fan_mode.value == "Curbă" and hasattr(self, "curve"):
            trig = max(ct or 0, gt or 0)
            self.curve.set_live(trig, applied_speed() or 0)

        self.root.after(1500, self._poll)

    def _close(self):
        self.alive = False
        self.root.destroy()


def main():
    root = tk.Tk()
    try:
        root.tk.call("tk", "scaling", 1.25)
    except Exception:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
