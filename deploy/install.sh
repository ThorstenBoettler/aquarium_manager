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
install -d -o aquarium -g aquarium /var/lib/aquarium

# Python-Pakete zuerst, mit den festen Versionen aus requirements.lock, in eine eigene Umgebung je Paketstand
# (venv-<Prüfsumme>). Erst wenn sie vollständig installiert ist, kommen Code und Umstellung. Scheitert pip
# (z. B. kein Netz), bleibt alles beim Alten. Unveränderte Pakete werden nicht neu installiert.
LOCK="$SRC/backend/requirements.lock"
HASH="$( { cat "$LOCK"; python3 -V; } | sha256sum | cut -c1-12)"
VENV="/opt/aquarium/venv-$HASH"
if [ ! -f "$VENV/.fertig" ]; then
  rm -rf "$VENV"
  echo "Python-Pakete installieren ..."
  if ! { python3 -m venv "$VENV" && "$VENV/bin/pip" install -q --upgrade pip && "$VENV/bin/pip" install -q -r "$LOCK"; }; then
    rm -rf "$VENV"
    echo "Python-Pakete konnten nicht installiert werden (Netz?). Es wurde nichts geändert, Abbruch."
    exit 1
  fi
  touch "$VENV/.fertig"
fi

rsync -a --delete --exclude __pycache__ "$SRC/backend/" /opt/aquarium/backend/
rsync -a --delete "$SRC/frontend/dist/" /opt/aquarium/frontend/dist/

# /opt/aquarium/venv zeigt auf die aktuelle Umgebung (bis 2.18 war es ein eigener Ordner)
if [ -d /opt/aquarium/venv ] && [ ! -L /opt/aquarium/venv ]; then
  rm -rf /opt/aquarium/venv-alt
  mv /opt/aquarium/venv /opt/aquarium/venv-alt
  PREV="venv-alt"
else
  PREV="$(basename "$(readlink /opt/aquarium/venv 2>/dev/null || echo -)")"
fi
ln -sfn "venv-$HASH" /opt/aquarium/venv.neu
mv -Tf /opt/aquarium/venv.neu /opt/aquarium/venv

[ -f /etc/aquarium/config.yaml ] || install -m 644 "$SRC/config/config.example.yaml" /etc/aquarium/config.yaml
[ -f /etc/aquarium/aquarium.env ] || install -m 600 -o root -g aquarium "$SRC/config/aquarium.env.example" /etc/aquarium/aquarium.env
chgrp aquarium /etc/aquarium/aquarium.env; chmod 640 /etc/aquarium/aquarium.env

# Secret Key zum Signieren der Anmelde-Token: fehlt er, einen erzeugen (übernimmt einen schon vom Dienst
# erzeugten Ersatzschlüssel, damit niemand erneut abgemeldet wird). Ein vorhandener Schlüssel bleibt unangetastet.
python3 - /etc/aquarium/aquarium.env /var/lib/aquarium/secret_key <<'PY'
import re, secrets, sys
from pathlib import Path
env, fallback = Path(sys.argv[1]), Path(sys.argv[2])
lines = env.read_text(encoding="utf-8").splitlines()
pat = re.compile(r"^\s*(?:export\s+)?AQUARIUM_SECRET_KEY\s*=\s*(.*)$")
values = [m.group(1).strip().strip("'\"").strip() for m in map(pat.match, lines) if m]
if values and values[-1]:
    sys.exit(0)
key = (fallback.read_text(encoding="utf-8").strip() if fallback.is_file() else "") or secrets.token_hex(32)
hits = [i for i, l in enumerate(lines) if pat.match(l)]
line = f"AQUARIUM_SECRET_KEY={key}"
if hits:
    lines[hits[0]] = line
    lines = [l for i, l in enumerate(lines) if i not in hits[1:]]
else:
    lines.append(line)
env.write_text("\n".join(lines) + "\n", encoding="utf-8")
print("Secret Key in /etc/aquarium/aquarium.env eingetragen.")
PY

# Datenbank vor dem Update sichern (nach /var/lib/aquarium/backups, die letzten 5 bleiben). Die App sichert
# zusätzlich selbst, bevor sie beim Start Migrationen anwendet.
AQUARIUM_CONFIG=/etc/aquarium/config.yaml PYTHONPATH=/opt/aquarium/backend /opt/aquarium/venv/bin/python - <<'PY' || { echo "Sicherung der Datenbank fehlgeschlagen, Abbruch."; exit 1; }
import shutil
from pathlib import Path
from app.config import get_config
from app.db import create_initial_password
from app.migrate import backup
path = get_config().app.db_path
if path != ":memory:" and not Path(path).exists():
    # Neue Installation: zufälliges erstes Passwort für „admin“, die App übernimmt es beim ersten Start
    pw_file, password = create_initial_password(Path(path))
    shutil.chown(pw_file, "aquarium", "aquarium")
    print(f"\nErstes Passwort für den Benutzer „admin“: {password}\n(steht auch in {pw_file}, die Datei verschwindet nach dem Ändern des Passworts)\n")
if path != ":memory:" and Path(path).is_file():
    target = backup(path, "vor-update")
    for p in (target.parent, *target.parent.iterdir()):  # der Dienst (User aquarium) muss dort selbst sichern können
        shutil.chown(p, "aquarium", "aquarium")
    for p in (Path(path + "-wal"), Path(path + "-shm")):  # WAL-Dateien (ab 2.16.0) gehören ebenfalls dem Dienst
        if p.exists():
            shutil.chown(p, "aquarium", "aquarium")
    print(f"Datenbank gesichert: {target}")
PY

install -m 644 "$SRC/deploy/aquarium.service" /etc/systemd/system/aquarium.service
systemctl daemon-reload
systemctl enable aquarium >/dev/null
# Bei einem Update läuft der Dienst schon: mit neuem Code und neuer Dienstdatei neu starten
systemctl is-active --quiet aquarium && systemctl restart aquarium && echo "Dienst neu gestartet." || true

# Alte Paket-Umgebungen aufräumen; die aktuelle und die vorige (zum Zurückgehen) bleiben
for d in /opt/aquarium/venv-*; do
  [ -d "$d" ] || continue
  case "$(basename "$d")" in "venv-$HASH"|"$PREV") ;; *) rm -rf "$d" ;; esac
done

cat <<MSG

Installation fertig. Noch zu tun:
  1. Eintragen:           nano /etc/aquarium/aquarium.env   (Influx-Token; Secret Key ist schon gesetzt)
  2. Anpassen:            nano /etc/aquarium/config.yaml    (Influx-URL, Bucket, Measurement ...)
  3. Starten:             systemctl restart aquarium
  4. Log ansehen:         journalctl -u aquarium -f
Danach erreichbar unter  http://<LXC-IP>:8081
Erste Anmeldung: Benutzer „admin“ mit dem oben angezeigten Passwort (neue Installation ab 2.19.0) bzw.
„aquarium“ bei älteren Installationen – die App verlangt sofort ein neues Passwort.
Nach einem Update von 1.x melden sich alle Geräte einmal neu an. Passwort vergessen:
  bash $SRC/scripts/reset_password.sh admin
MSG
