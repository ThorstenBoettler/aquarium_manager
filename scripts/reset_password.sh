#!/usr/bin/env bash
# Notfall: Passwort eines Kontos neu setzen (z. B. wenn kein Admin mehr hineinkommt). Als root im LXC:
#   bash scripts/reset_password.sh admin            # Passwort für „admin“ neu setzen
#   bash scripts/reset_password.sh retter --admin   # Konto anlegen bzw. zum Admin machen
# Das neue Passwort muss bei der nächsten Anmeldung geändert werden; die Geräte des Kontos werden abgemeldet.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Bitte als root ausführen."; exit 1; }
[ $# -ge 1 ] || { sed -n '2,5p' "$0"; exit 2; }
cd /opt/aquarium/backend
exec runuser -u aquarium -- env AQUARIUM_CONFIG=/etc/aquarium/config.yaml \
  /opt/aquarium/venv/bin/python -m app.users passwort "$@"
