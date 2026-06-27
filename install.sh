#!/bin/bash
# =============================================================================
#  Nitro Control — install.sh
#  Instalare COMPLETĂ cap-coadă pentru Acer Nitro AN515-57 pe Ubuntu.
#
#  Rulează O SINGURĂ DATĂ:   sudo ./install.sh
#
#  Face tot, de la zero (gândit pentru după un reset/reinstall):
#    1. Dependințe (headers kernel, build tools, python3-tk, git)
#    2. Descarcă + compilează + instalează driverul Linuwu-Sense
#    3. Configurează încărcarea driverului la fiecare boot
#    4. Instalează daemon-ul de control (curbă pe temperatură) ca serviciu
#    5. Instalează aplicația GUI + iconiță în meniu
#
#  Daemon-ul reglează ventilatoarele după configurația ta și pornește singur
#  la boot. Aplicația doar editează configurația. Nimic manual.
# =============================================================================

set -e

R='\033[0;31m'; G='\033[0;32m'; Y='\033[1;33m'; B='\033[1;34m'; N='\033[0m'
say() { echo -e "${B}==>${N} $1"; }
ok()  { echo -e "${G} ✓${N} $1"; }

if [ "$EUID" -ne 0 ]; then
  echo -e "${R}Trebuie rulat cu sudo:${N}  sudo ./install.sh"
  exit 1
fi

REAL_USER="${SUDO_USER:-$(logname 2>/dev/null || echo "$USER")}"
SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
DRIVER_REPO="https://github.com/PXDiv/Div-Linuwu-Sense.git"
APP_DIR="/opt/nitro-control"
BUILD_DIR="$APP_DIR/Div-Linuwu-Sense"
CFG_DIR="/etc/nitro-control"

echo
echo "  ╔══════════════════════════════════════════╗"
echo "  ║   NITRO CONTROL — instalare AN515-57      ║"
echo "  ╚══════════════════════════════════════════╝"
echo "  Utilizator: $REAL_USER"
echo

# -----------------------------------------------------------------------------
say "[1/6] Instalez dependințele..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq git build-essential "linux-headers-$(uname -r)" python3 python3-tk >/dev/null
ok "Dependințe instalate."

# -----------------------------------------------------------------------------
say "[2/6] Descarc și compilez driverul Linuwu-Sense..."
mkdir -p "$APP_DIR"
if [ -d "$BUILD_DIR/.git" ]; then
  git -C "$BUILD_DIR" pull --ff-only >/dev/null 2>&1 || true
else
  rm -rf "$BUILD_DIR"
  git clone --depth 1 "$DRIVER_REPO" "$BUILD_DIR" >/dev/null 2>&1
fi
( cd "$BUILD_DIR" && make install )
ok "Driver compilat și instalat."

# -----------------------------------------------------------------------------
say "[3/6] Configurez încărcarea driverului la boot..."
echo "options linuwu_sense nitro_v4=1" > /etc/modprobe.d/linuwu_sense.conf
echo "linuwu_sense" > /etc/modules-load.d/linuwu_sense.conf
modprobe -r linuwu_sense 2>/dev/null || true
if modprobe linuwu_sense nitro_v4=1 2>/dev/null; then
  ok "Driver încărcat cu control pe ventilatoare."
else
  echo -e "${Y} !${N} Modulul nu s-a încărcat acum — verifică după reboot."
fi

# -----------------------------------------------------------------------------
say "[4/6] Instalez daemon-ul de control + serviciul..."
install -m 755 "$SRC_DIR/nitro_daemon.py" "$APP_DIR/nitro_daemon.py"
install -m 644 "$SRC_DIR/systemd/nitro-curve.service" /etc/systemd/system/nitro-curve.service
mkdir -p "$CFG_DIR"
if [ ! -f "$CFG_DIR/config.json" ]; then
  install -m 666 "$SRC_DIR/config.default.json" "$CFG_DIR/config.json"
else
  chmod 666 "$CFG_DIR/config.json"
fi
systemctl daemon-reload
systemctl enable nitro-curve.service >/dev/null 2>&1
systemctl restart nitro-curve.service >/dev/null 2>&1 || true
ok "Daemon activ (pornește la fiecare boot)."

# -----------------------------------------------------------------------------
say "[5/6] Instalez aplicația GUI + iconiță..."
install -m 755 "$SRC_DIR/nitro_control.py" "$APP_DIR/nitro_control.py"
[ -f "$SRC_DIR/assets/icon.svg" ] && install -m 644 "$SRC_DIR/assets/icon.svg" "$APP_DIR/icon.svg"
cat > /usr/share/applications/nitro-control.desktop <<EOF
[Desktop Entry]
Name=Nitro Control
GenericName=Control ventilatoare
Comment=Control ventilatoare și termică pentru Acer Nitro AN515-57
Exec=python3 $APP_DIR/nitro_control.py
Icon=$APP_DIR/icon.svg
Terminal=false
Type=Application
Categories=System;Utility;HardwareSettings;
Keywords=fan;ventilator;temperature;curve;nitro;acer;
EOF
ok "Aplicație instalată."

# -----------------------------------------------------------------------------
say "[6/6] Verificare finală..."
sleep 1
if systemctl is-active --quiet nitro-curve.service; then
  ok "Serviciul rulează."
else
  echo -e "${Y} !${N} Serviciul nu rulează încă — pornește după reboot."
fi

echo
echo -e "${G}  ════════════════════════════════════════════${N}"
echo -e "${G}   GATA!${N}"
echo
echo "   • Deschide ${B}Nitro Control${N} din meniul de aplicații"
echo "   • Alege ${B}Curbă${N} și trage punctele: la 60°C → X%, etc."
echo "   • Daemon-ul aplică automat și păstrează totul după reboot."
echo
echo -e "${Y}   Notă:${N} după update major de kernel, rulează din nou"
echo "     ${B}sudo ./install.sh${N} (recompilează driverul)."
echo -e "${G}  ════════════════════════════════════════════${N}"
echo
