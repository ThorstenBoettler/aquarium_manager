#!/usr/bin/env bash
# Baut das Angular-Frontend (benötigt Node.js 20+). Am besten auf dem PC ausführen.
set -euo pipefail
cd "$(dirname "$0")/../frontend"
npm ci
npx ng build
echo "Fertig: frontend/dist/aquarium/browser"
