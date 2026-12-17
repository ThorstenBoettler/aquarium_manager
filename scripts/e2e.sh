#!/usr/bin/env bash
# Klicktest: startet die App im Demo-Modus mit dem gebauten Frontend und prüft im Browser jede Seite
# (lädt ohne Fehler), das Schalten eines Geräts und das Handy-Menü. Läuft in GitHub Actions („Tests“).
# Lokal aus dem Projektordner, nach `ng build` und mit den Python-Paketen aus backend/requirements.lock:
#   pip install playwright && python -m playwright install chromium && bash scripts/e2e.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="${PYTHON:-python3}"
PORT="${E2E_PORT:-8765}"
TMP="$(mktemp -d)"
PID=""
PID2=""
trap '[ -n "$PID" ] && kill "$PID" 2>/dev/null; [ -n "$PID2" ] && kill "$PID2" 2>/dev/null; rm -rf "$TMP"' EXIT

[ -f "$ROOT/frontend/dist/aquarium/browser/index.html" ] || { echo "Frontend-Build fehlt (cd frontend && npx ng build)."; exit 1; }
cat > "$TMP/config.yaml" <<YAML
app:
  demo: true
  db_path: $TMP/aquarium.db
  frontend_dir: $ROOT/frontend/dist/aquarium/browser
auth:
  mode: users
updates:
  enabled: false
YAML

# Zweite Demo mit Strömungspumpe über den SmartDrift-Adapter (Modus, Frequenz, Spülen in der Steuerung)
PORT2=$((PORT + 1))
mkdir -p "$TMP/sd"
sed -e "s#$TMP/aquarium.db#$TMP/sd/aquarium.db#" "$TMP/config.yaml" > "$TMP/sd/config.yaml"
cat >> "$TMP/sd/config.yaml" <<YAML
pump:
  interface: smartdrift
  name: SmartDrift 7.1
YAML

cd "$ROOT/backend"
AQUARIUM_CONFIG="$TMP/config.yaml" AQUARIUM_SECRET_KEY=e2e-schluessel \
  "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" >"$TMP/server.log" 2>&1 &
PID=$!
AQUARIUM_CONFIG="$TMP/sd/config.yaml" AQUARIUM_SECRET_KEY=e2e-schluessel \
  "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT2" >"$TMP/server-sd.log" 2>&1 &
PID2=$!
for p in "$PORT" "$PORT2"; do
  for _ in $(seq 60); do
    curl -fs "http://127.0.0.1:$p/api/health" >/dev/null 2>&1 && break
    sleep 1
  done
done
if ! E2E_SMARTDRIFT="http://127.0.0.1:$PORT2" "$PY" "$ROOT/scripts/e2e.py" "http://127.0.0.1:$PORT"; then
  echo "--- Server-Log ---"; tail -n 80 "$TMP/server.log"
  echo "--- Server-Log SmartDrift ---"; tail -n 40 "$TMP/server-sd.log"; exit 1
fi
