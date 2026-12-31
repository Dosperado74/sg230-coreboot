#!/bin/sh
# Installer fuer sg230-lcd (als root auf dem Proxmox-Host ausfuehren)
# Aufruf: sh install.sh [IP1,IP2,IP3]   mit IPs: Displays dieser Nodes synchronisieren
set -e
cd "$(dirname "$0")"

install -m 0755 sg230-lcd.py /usr/local/bin/sg230-lcd
[ -f /etc/sg230-lcd.conf ] || install -m 0644 sg230-lcd.conf /etc/sg230-lcd.conf
# Update: neue Seite "memory" in bestehende Konfiguration aufnehmen
if ! grep -q "^pages.*memory" /etc/sg230-lcd.conf; then
    sed -i 's/^pages = overview,/pages = overview,memory,/' /etc/sg230-lcd.conf
fi
# Update: Cluster-Abschnitt in bestehende Konfiguration aufnehmen
if ! grep -q "^sync_peers" /etc/sg230-lcd.conf; then
    { echo; sed -n '/^# Cluster:/,$p' sg230-lcd.conf; } >> /etc/sg230-lcd.conf
fi
if [ -n "$1" ]; then
    sed -i "s/^sync_peers.*/sync_peers = $1/" /etc/sg230-lcd.conf
fi
install -m 0644 sg230-lcd.service /etc/systemd/system/sg230-lcd.service

# Luefter-/Sensor-Treiber fuer den NCT6779D laden (auch nach Neustart)
echo nct6775 > /etc/modules-load.d/sg230-lcd.conf
modprobe nct6775 2>/dev/null || echo "Hinweis: nct6775 konnte nicht geladen werden (Luefterseite zeigt n/a)"

# Pruefen, ob die serielle Schnittstelle des LCD existiert
if ! grep -q "port:000002F8" /proc/tty/driver/serial 2>/dev/null; then
    echo "Hinweis: ttyS1 (0x2F8) nicht gefunden - device in /etc/sg230-lcd.conf pruefen"
fi

systemctl daemon-reload
systemctl enable sg230-lcd.service
systemctl restart sg230-lcd.service
sleep 2
systemctl --no-pager --lines=5 status sg230-lcd.service || true
echo
echo "Fertig. Konfiguration: /etc/sg230-lcd.conf   Tasten testen: systemctl stop sg230-lcd; sg230-lcd --keytest"
