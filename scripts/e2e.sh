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
trap '[ -n "$PID" ] && kill "$PID" 2>/dev/null; rm -rf "$TMP"' EXIT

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

cd "$ROOT/backend"
AQUARIUM_CONFIG="$TMP/config.yaml" AQUARIUM_SECRET_KEY=e2e-schluessel \
  "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" >"$TMP/server.log" 2>&1 &
PID=$!
for _ in $(seq 60); do
  curl -fs "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1 && break
  sleep 1
done
if ! "$PY" "$ROOT/scripts/e2e.py" "http://127.0.0.1:$PORT"; then
  echo "--- Server-Log ---"; tail -n 80 "$TMP/server.log"; exit 1
fi
