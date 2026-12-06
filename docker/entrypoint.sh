#!/bin/sh
# Start im Container: legt beim ersten Start eine config.yaml aus der Vorlage an, sorgt dafür, dass der
# Benutzer „aquarium“ in /var/lib/aquarium schreiben darf, und startet die App dann ohne Root-Rechte.
set -eu

CONFIG="${AQUARIUM_CONFIG:-/etc/aquarium/config.yaml}"
DATA_DIR="$(dirname "${AQUARIUM_DB_PATH:-/var/lib/aquarium/aquarium.db}")"

if [ ! -f "$CONFIG" ]; then
  if cp /opt/aquarium/config/config.example.yaml "$CONFIG" 2>/dev/null; then
    chmod 644 "$CONFIG"
    echo "Keine Konfiguration gefunden: Vorlage nach $CONFIG kopiert. Bitte anpassen und den Container neu starten."
  else
    echo "Keine Konfiguration unter $CONFIG und der Ordner ist nicht beschreibbar."
    echo "Vorlage: config/config.example.yaml aus dem Repository dorthin kopieren."
    exit 1
  fi
fi

if [ "$(id -u)" = 0 ]; then
  mkdir -p "$DATA_DIR"
  # Nur geänderte Eigentümer korrigieren (z. B. nach Übernahme der Daten aus einer normalen Installation)
  find "$DATA_DIR" ! -user aquarium -exec chown aquarium:aquarium {} + 2>/dev/null || true
  exec setpriv --reuid=aquarium --regid=aquarium --init-groups -- "$@"
fi
exec "$@"
