#!/bin/bash
# =============================================================================
#  Nitro Control — uninstall.sh
#  Elimină tot ce a instalat install.sh.   Rulează:  sudo ./uninstall.sh
# =============================================================================

set -e
R='\033[0;31m'; G='\033[0;32m'; B='\033[1;34m'; N='\033[0m'

if [ "$EUID" -ne 0 ]; then
  echo -e "${R}Rulează cu sudo:${N}  sudo ./uninstall.sh"
  exit 1
fi

echo -e "${B}==>${N} Opresc și șterg daemon-ul..."
systemctl disable --now nitro-curve.service 2>/dev/null || true
rm -f /etc/systemd/system/nitro-curve.service
systemctl daemon-reload 2>/dev/null || true

echo -e "${B}==>${N} Șterg configurarea de boot..."
rm -f /etc/modprobe.d/linuwu_sense.conf
rm -f /etc/modules-load.d/linuwu_sense.conf

echo -e "${B}==>${N} Șterg aplicația și iconița..."
rm -f /usr/share/applications/nitro-control.desktop

echo -e "${B}==>${N} Dezinstalez driverul (revin la acer_wmi standard)..."
if [ -d /opt/nitro-control/Div-Linuwu-Sense ]; then
  ( cd /opt/nitro-control/Div-Linuwu-Sense && make uninstall ) 2>/dev/null || true
fi
modprobe -r linuwu_sense 2>/dev/null || true
modprobe acer_wmi 2>/dev/null || true

echo -e "${B}==>${N} Curăț fișierele..."
rm -rf /opt/nitro-control
rm -rf /etc/nitro-control

echo
echo -e "${G} ✓ Dezinstalat complet.${N} Un reboot readuce totul la starea inițială."
echo
