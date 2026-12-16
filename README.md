# Aquarium-App

Web-App zum Überwachen und Steuern eines Aquariums im Heimnetz: Temperatur, Steckdosen, Strömungspumpe, Fütterung,
Zeitpläne, Szenen, Stromverbrauch und Kosten, Wasserwerte und Wasserwechsel, Wartung, Vorrat, Tagebuch mit Bestand,
Urlaubsmodus und Push-Benachrichtigungen (optional auch per WhatsApp). Die Oberfläche gibt es auf Deutsch und
Englisch, am Handy als App installierbar.

**Technik:** Python/FastAPI (Backend), Angular (Frontend, PWA), SQLite (Daten der App), InfluxDB v2 (Messwerte),
ioBroker-REST-API (Schalten der Shelly-Geräte). Ein Prozess, als systemd-Dienst in einem Debian-LXC oder als
Docker-Container.

| Dokument | Für wen, was |
|---|---|
| [Anleitung](docs/ANLEITUNG.md) | alle im Haushalt: Anmelden, Seiten, häufige Handgriffe, Push einschalten |
| [Was tun bei welchem Alarm](docs/ALARME.md) | alle: jede Push-Nachricht und was dann zu tun ist |
| [Einrichtung und Betrieb](docs/EINRICHTUNG.md) | wer die App betreut: Konfiguration, Funktionen im Detail, Push, WhatsApp, HTTPS, Sicherung, Sicherheit, Docker, Sprachen, Fehlersuche |
| [Dokumentation](docs/DOKUMENTATION.md) | Technik: Architektur, Datenbank, Module, REST-API |
| [CHANGELOG](CHANGELOG.md) | was sich in welcher Version geändert hat |

## Voraussetzungen

- Debian-LXC (oder anderer Linux-Rechner) mit Python 3.11+ und systemd, **oder** ein Rechner mit Docker (siehe [Installation mit Docker](docs/EINRICHTUNG.md#installation-mit-docker))
- InfluxDB v2 mit der Temperatur (und optional Leistung/Energie der Geräte), Token mit Lesezugriff auf diese Buckets und Lese-/Schreibzugriff auf den Bucket `aquarium`
- ioBroker mit REST-API-Adapter (Port 8093)
- Zum Bauen des Frontends: Node.js 22.22+ oder 24.15+. `deploy/deploy.sh` lädt es bei Bedarf selbst nach `/opt/aquarium/node`; im Release-Zip liegt das Frontend schon gebaut bei

## Installation

1. Repository im LXC klonen (oder das Release-Zip entpacken) und alles in einem Schritt installieren:
   ```bash
   git clone https://github.com/ThorstenBoettler/aquarium_manager.git ~/aquarium_manager
   cd ~/aquarium_manager && sudo bash deploy/deploy.sh
   ```
   `deploy.sh` baut das Frontend (als Eigentümer des Ordners, nicht als root), installiert das Backend über
   `deploy/install.sh` und legt den Dienst `aquarium` an (Code in `/opt/aquarium`, Konfiguration in `/etc/aquarium`,
   Datenbank in `/var/lib/aquarium`). Ohne passendes Node.js lädt es Node einmalig nach `/opt/aquarium/node`.
   Optionen: `--build` (Frontend immer neu bauen), `--skip-build` (vorhandenen Build verwenden).
2. In `/etc/aquarium/aquarium.env` den Influx-Token eintragen (`INFLUX_TOKEN`).
3. In `/etc/aquarium/config.yaml` mindestens eintragen: Influx-URL/Org/Bucket/Measurement der Temperatur, ioBroker-URL
   und die Datenpunkte der Geräte (Hilfe dazu in [Einrichtung und Betrieb](docs/EINRICHTUNG.md#konfiguration)).
4. `sudo systemctl restart aquarium`. Die App ist unter `http://<LXC-IP>:8081` erreichbar.
5. Mit Benutzer `admin` und dem Startpasswort anmelden, das `deploy.sh` am Ende anzeigt (es steht auch in
   `/var/lib/aquarium/initial_password`, lesbar mit `sudo cat`). Die App verlangt sofort ein eigenes Passwort. Weitere
   Konten (Rollen Viewer, User, Admin) unter Einstellungen → Benutzer. Passwort vergessen:
   `bash scripts/reset_password.sh admin`.

Alles Weitere (Datenpunkte, Preise, Grenzwerte, Benachrichtigungen) lässt sich danach unter **Einstellungen** ändern.
Für Push-Nachrichten und die Installation als App braucht die App HTTPS, siehe
[HTTPS und Zugriff](docs/EINRICHTUNG.md#https-und-zugriff).

## Update

```bash
cd ~/aquarium_manager && git pull && sudo bash deploy/deploy.sh
```

`deploy.sh` baut das Frontend nur neu, wenn sich die Quellen geändert haben, installiert das Backend, startet den
Dienst neu und wartet, bis die App antwortet. Aus dem Release-Zip genauso: entpacken, `sudo bash deploy/deploy.sh`
(das Frontend liegt dort schon gebaut bei).

- Bricht `git pull` mit „Your local changes to the following files would be overwritten“ bei `frontend/package.json`
  ab (Build bis 2.21.0), einmal `git checkout -- frontend/package.json` ausführen und erneut aktualisieren. Ab 2.21.1
  setzt `deploy.sh` solche Änderungen des Builds selbst zurück.
- `config.yaml`, `aquarium.env` und die Datenbank bleiben erhalten. Vor dem Update sichert `install.sh` die Datenbank
  nach `/var/lib/aquarium/backups/`, die App migriert sie beim Start automatisch.
- Die Python-Pakete kommen in festen Versionen aus `backend/requirements.lock` und werden installiert, bevor der neue
  Code kopiert wird. Scheitert das (z. B. kein Internet), bricht das Update ab und die bisherige Version läuft weiter.
- Die installierte Version steht unter Einstellungen → System; Admins sehen dort auch, wenn es ein neueres Release gibt.
- `deploy/install.sh` allein installiert nur das Backend mit dem vorhandenen Frontend-Build und bricht ab, wenn der Build
  älter als der Quellcode ist (erzwingen mit `AQUARIUM_SKIP_BUILD_CHECK=1`).

**Docker:** `docker compose pull && docker compose up -d`. Installation mit Docker:
[Einrichtung und Betrieb](docs/EINRICHTUNG.md#installation-mit-docker).

## Ausprobieren ohne InfluxDB und ioBroker (Demo)

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.lock
printf 'app: { demo: true }\nauth: { mode: none }\n' > /tmp/demo.yaml   # none = ansehen ohne Anmeldung; schalten: admin / aquarium
AQUARIUM_CONFIG=/tmp/demo.yaml .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8081
```

## Entwicklung

**Tests** laufen per GitHub Action bei jedem Push und Pull Request: Backend mit ruff und pytest, Frontend mit Vitest
und Build, dazu ein Klicktest im Browser (Demo: jede Seite auf Desktop und Handy, ein Gerät schalten, Handy-Menü).
Lokal:

```bash
# Backend (ohne InfluxDB/ioBroker, nutzt den Demo-Modus)
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/ruff check . && .venv/bin/python -m pytest

# Frontend
cd frontend && npm ci && npx ng test --watch=false && npx ng build

# Klicktest (nach dem Frontend-Build, mit den Backend-Paketen)
pip install -r scripts/requirements-e2e.txt && python -m playwright install chromium && bash scripts/e2e.sh
```

**Python-Pakete:** in `backend/requirements.txt` eintragen, dann
`cd backend && uv pip compile requirements.txt --universal --python-version 3.11 -o requirements.lock`. Dependabot
schlägt Updates wöchentlich als Pull Request vor.

**Frontend bauen** erledigt `deploy.sh`. Von Hand (Node.js 22.22+ oder 24.15+): `scripts/build_frontend.sh`.

**Release:** Die Versionsnummer steht in `CHANGELOG.md`, `frontend/package.json` und `backend/app/__init__.py` (ein Test
prüft den Gleichstand). Ein Tag `vX.Y.Z` auf `master` startet die Action „Release“: Tests, Frontend-Build,
`aquarium-app-vX.Y.Z.zip` (mit `frontend/dist`, direkt mit `deploy/deploy.sh` installierbar) am GitHub-Release und das
Docker-Image `ghcr.io/thorstenboettler/aquarium_manager` (amd64/arm64, Tags `X.Y.Z`, `X.Y`, `latest`).

## Projektstruktur

```
backend/    FastAPI (app/: Module und api_*.py, migrations/, locales/; tests/: pytest)
frontend/   Angular (src/app/: core, ui, pages, i18n; Tests: *.spec.ts)
config/     config.example.yaml, aquarium.env.example
docs/       ANLEITUNG.md, ALARME.md, EINRICHTUNG.md, DOKUMENTATION.md
deploy/     aquarium.service, deploy.sh (Komplettinstallation), install.sh (Backend + Dienst)
docker/     entrypoint.sh (Start im Container); Dockerfile und docker-compose.yml im Hauptordner
scripts/    build_frontend.sh, reset_password.sh, e2e.sh (Klicktest)
```
