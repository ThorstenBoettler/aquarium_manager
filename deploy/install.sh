#!/usr/bin/env bash
# Installation im Debian-LXC. Als root aus dem entpackten Projektordner starten:
#   bash deploy/install.sh
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Bitte als root ausführen."; exit 1; }
SRC="$(cd "$(dirname "$0")/.." && pwd)"

[ -f "$SRC/frontend/dist/aquarium/browser/index.html" ] || {
  echo "Frontend-Build fehlt (frontend/dist). Zuerst scripts/build_frontend.sh ausführen."; exit 1; }

# Veralteter Build? (z. B. nach git pull ohne neuen Frontend-Build). Überspringen: AQUARIUM_SKIP_BUILD_CHECK=1
if [ "${AQUARIUM_SKIP_BUILD_CHECK:-0}" != 1 ]; then
  NEWER="$(find "$SRC/frontend/src" "$SRC/frontend/public" "$SRC/frontend/package.json" -type f \
           -newer "$SRC/frontend/dist/aquarium/browser/index.html" 2>/dev/null | head -n 5)"
  if [ -n "$NEWER" ]; then
    echo "WARNUNG: Der Frontend-Build ist älter als der Quellcode, z. B.:"
    echo "$NEWER" | sed "s|^$SRC/|  |"
    echo "Ohne neuen Build läuft die alte Oberfläche. Zuerst scripts/build_frontend.sh ausführen."
    if [ -t 0 ]; then
      read -r -p "Trotzdem mit dem alten Build installieren? [j/N] " answer
      case "$answer" in j|J|y|Y) ;; *) echo "Abgebrochen."; exit 1 ;; esac
    else
      echo "Abgebrochen. Erzwingen mit AQUARIUM_SKIP_BUILD_CHECK=1."; exit 1
    fi
  fi
fi

apt-get update -qq
apt-get install -y -qq python3 python3-venv rsync

id aquarium &>/dev/null || useradd --system --home /var/lib/aquarium --shell /usr/sbin/nologin aquarium

mkdir -p /opt/aquarium /etc/aquarium
mkdir -p /opt/aquarium/backend /opt/aquarium/frontend
rsync -a --delete --exclude __pycache__ "$SRC/backend/" /opt/aquarium/backend/
rsync -a --delete "$SRC/frontend/dist/" /opt/aquarium/frontend/dist/

python3 -m venv /opt/aquarium/venv
/opt/aquarium/venv/bin/pip install -q --upgrade pip
/opt/aquarium/venv/bin/pip install -q -r /opt/aquarium/backend/requirements.txt

[ -f /etc/aquarium/config.yaml ] || install -m 644 "$SRC/config/config.example.yaml" /etc/aquarium/config.yaml
[ -f /etc/aquarium/aquarium.env ] || install -m 600 -o root -g aquarium "$SRC/config/aquarium.env.example" /etc/aquarium/aquarium.env
chgrp aquarium /etc/aquarium/aquarium.env; chmod 640 /etc/aquarium/aquarium.env

install -m 644 "$SRC/deploy/aquarium.service" /etc/systemd/system/aquarium.service
systemctl daemon-reload
systemctl enable aquarium >/dev/null
# Bei einem Update läuft der Dienst schon: mit neuem Code und neuer Dienstdatei neu starten
systemctl is-active --quiet aquarium && systemctl restart aquarium && echo "Dienst neu gestartet." || true

cat <<MSG

Installation fertig. Noch zu tun:
  1. PIN erzeugen:        python3 $SRC/scripts/hash_pin.py
  2. Eintragen:           nano /etc/aquarium/aquarium.env   (Influx-Token, PIN-Hash, Secret Key)
  3. Anpassen:            nano /etc/aquarium/config.yaml    (Influx-URL, Bucket, Measurement ...)
  4. Starten:             systemctl restart aquarium
  5. Log ansehen:         journalctl -u aquarium -f
Danach erreichbar unter  http://<LXC-IP>:8081
MSG
