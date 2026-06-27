#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
nitro_daemon.py — creierul Nitro Control (rulează ca serviciu, ca root).

Singurul proces care scrie viteza ventilatoarelor. Citește configurația din
/etc/nitro-control/config.json și aplică modul ales:

  • auto   -> lasă BIOS-ul (scrie 0,0)
  • manual -> viteză fixă CPU,GPU
  • max    -> 100,100
  • curve  -> reglează automat după temperatură (interpolare între punctele tale)

La pornire dă și permisiuni pe fișierele sysfs, ca aplicația GUI să poată scrie
opțiunile (baterie, LCD, profil) ca utilizator normal, fără parolă.
"""

import os
import sys
import glob
import json
import time
import signal
import subprocess

BASE = "/sys/devices/platform/acer-wmi"
NITRO = os.path.join(BASE, "nitro_sense")
FAN = os.path.join(NITRO, "fan_speed")
KB = os.path.join(BASE, "four_zoned_kb")
ACPI_PROFILE = "/sys/firmware/acpi/platform_profile"
CFG = "/etc/nitro-control/config.json"

DEFAULT_CONFIG = {
    "mode": "auto",                       # auto | manual | max | curve
    "manual": {"cpu": 50, "gpu": 50},
    "curve": [
        {"temp": 50, "speed": 0},
        {"temp": 60, "speed": 40},
        {"temp": 70, "speed": 65},
        {"temp": 80, "speed": 85},
        {"temp": 90, "speed": 100},
    ],
    "poll": 2,                            # secunde între citiri
}

_last_good = dict(DEFAULT_CONFIG)
_running = True


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except Exception:
        return None


def _write_fan(value):
    try:
        with open(FAN, "w") as f:
            f.write(value)
        return True
    except Exception:
        return False


def wait_for_sysfs(timeout=30):
    for _ in range(timeout * 2):
        if os.path.exists(FAN):
            return True
        time.sleep(0.5)
    return False


def grant_permissions():
    """Face fișierele de control writable -> GUI rulează ca user normal."""
    for d in (NITRO, KB):
        if os.path.isdir(d):
            for root, _, files in os.walk(d):
                for fn in files:
                    try:
                        os.chmod(os.path.join(root, fn), 0o666)
                    except Exception:
                        pass
    if os.path.exists(ACPI_PROFILE):
        try:
            os.chmod(ACPI_PROFILE, 0o666)
        except Exception:
            pass


def load_config():
    global _last_good
    try:
        with open(CFG) as f:
            c = json.load(f)
        for k, v in DEFAULT_CONFIG.items():
            c.setdefault(k, v)
        _last_good = c
        return c
    except Exception:
        return _last_good        # la eroare/parțial scris, păstrăm ultima config bună


def cpu_temp():
    best = None
    for hw in glob.glob("/sys/class/hwmon/hwmon*"):
        if "coretemp" in (_read(os.path.join(hw, "name")) or ""):
            for ti in glob.glob(os.path.join(hw, "temp*_input")):
                v = _read(ti)
                if not v:
                    continue
                try:
                    t = int(v) / 1000.0
                except ValueError:
                    continue
                lbl = _read(ti.replace("_input", "_label")) or ""
                if "Package" in lbl:
                    return t
                best = t if best is None else max(best, t)
    return best


def gpu_temp():
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=2,
        )
        return float(out.stdout.strip().splitlines()[0])
    except Exception:
        return None


def curve_speed(curve, temp):
    """Interpolare liniară între punctele curbei. Sub primul punct / peste ultimul = plat."""
    pts = sorted((p for p in curve if "temp" in p and "speed" in p), key=lambda p: p["temp"])
    if not pts:
        return 0
    if temp <= pts[0]["temp"]:
        return int(pts[0]["speed"])
    if temp >= pts[-1]["temp"]:
        return int(pts[-1]["speed"])
    for a, b in zip(pts, pts[1:]):
        if a["temp"] <= temp <= b["temp"]:
            span = b["temp"] - a["temp"]
            if span == 0:
                return int(b["speed"])
            r = (temp - a["temp"]) / span
            return int(round(a["speed"] + r * (b["speed"] - a["speed"])))
    return int(pts[-1]["speed"])


def compute_target(cfg):
    mode = cfg.get("mode", "auto")
    if mode == "manual":
        m = cfg.get("manual", {})
        return f"{int(m.get('cpu', 50))},{int(m.get('gpu', 50))}"
    if mode == "max":
        return "100,100"
    if mode == "curve":
        ct = cpu_temp() or 0.0
        gt = gpu_temp() or 0.0
        trigger = max(ct, gt)
        sp = max(0, min(100, curve_speed(cfg.get("curve", []), trigger)))
        return f"{sp},{sp}"
    return "0,0"   # auto


def _stop(*_):
    global _running
    _running = False


def main():
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    if not wait_for_sysfs():
        sys.stderr.write("nitro_daemon: sysfs indisponibil (driver neîncărcat?)\n")
        sys.exit(1)

    grant_permissions()

    last = None
    while _running:
        cfg = load_config()
        poll = max(1, int(cfg.get("poll", 2)))
        target = compute_target(cfg)
        if target != last:
            if _write_fan(target):
                last = target
        time.sleep(poll)

    _write_fan("0,0")   # la oprire, lasă fanii pe auto (siguranță termică)


if __name__ == "__main__":
    main()
