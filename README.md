# Aquarium-App

Webseite zur Überwachung und Steuerung des Aquariums (Backend: Python/FastAPI, Frontend: Angular).

**Stand: Phase 1 bis 3**

- Dashboard mit Temperatur (Wassersäule, Trend, Tief/Hoch/Mittel, 24-h-Verlauf) und Geräte-Schaltern
- Verlauf: 6 Std. bis 90 Tage oder eigener Zeitraum
- **Steuerung:** Heizstab, Filter, Licht, UV-C schalten (Rückfrage beim Ausschalten von Filter/UV-C),
  Strömungspumpe 0-100 %, Fütterung mit Countdown und Abbrechen
- **Schaltprotokoll:** Zeitleiste, Laufzeiten, Einschaltzyklen und Ereignisliste mit Quelle
  (App, Extern, Unbekannt; Zeitplan und Sicherheit folgen mit Phase 4)
- Noch offen: Lichtzeitpläne (4), Strom (5), Wasserwerte (6), Erinnerungen (7)

## Schnell ausprobieren (Demo, ohne InfluxDB)

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cat > /tmp/demo.yaml <<'YAML'
app: { demo: true }
auth: { mode: none }
YAML
AQUARIUM_CONFIG=/tmp/demo.yaml .venv/bin/uvicorn app.main:app --port 8080
```

Dann `http://localhost:8080` öffnen. Der Ordner `frontend/dist` ist bereits gebaut beigelegt.

## Installation im Debian-LXC

1. Projektordner in den LXC kopieren und entpacken, dann als root:
   ```bash
   bash deploy/install.sh
   ```
2. PIN erzeugen und Ausgabe in `/etc/aquarium/aquarium.env` eintragen:
   ```bash
   python3 scripts/hash_pin.py
   ```
3. Influx-Token in `/etc/aquarium/aquarium.env`, Influx-URL, Bucket, Measurement und Field in
   `/etc/aquarium/config.yaml` anpassen.
4. `systemctl restart aquarium` – erreichbar unter `http://<LXC-IP>:8080`.

PIN abschalten: in der `config.yaml` `auth.mode: none` setzen.

**Influx-Token:** Lesezugriff auf den Temperatur-Bucket und Lese-/Schreibzugriff auf den Bucket
`aquarium` (Schaltprotokoll). Der Bucket wird beim ersten Schreiben automatisch angelegt, wenn der Token
dafür berechtigt ist (sonst von Hand anlegen).

## ioBroker anbinden

- Der REST-API-Adapter (Port 8093) liest per `GET /v1/state/<id>` und schreibt per `PATCH`.
  IDs mit Sonderzeichen wie `#` (Shelly) werden automatisch kodiert.
- Verlangt der Adapter eine Anmeldung, `IOBROKER_USER` und `IOBROKER_PASS` (Basic Auth) in der `aquarium.env` setzen.
- Die State-IDs der Geräte, der Pumpe und der Fütterung stehen in der `config.yaml`.
- Quelle im Schaltprotokoll: Was die App schaltet, steht als „App“; Statuswechsel ohne App-Befehl
  (Shelly-App, ioBroker, Taster) als „Extern“. Wechsel, während die App nicht lief, als „Unbekannt“.
- Das Protokoll enthält nur, was die App beobachtet hat (Abfrage alle 5 Sekunden). Das spätere Einlesen
  der von ioBroker geloggten Schaltzustände aus der Influx schließt auch Lücken bei App-Ausfall.

## Frontend neu bauen (nur bei Änderungen am Frontend)

Benötigt Node.js 20+, am besten auf dem PC: `scripts/build_frontend.sh`. Danach den Ordner
`frontend/dist` in den LXC kopieren und `deploy/install.sh` erneut ausführen (Config bleibt erhalten).

## Temperatur-Daten in der Influx finden

Im InfluxDB-Data-Explorer (Script-Editor) die Abfrage ansehen, mit der du die Temperatur anzeigst.
Daraus kommen `bucket`, `_measurement` (`measurement`), `_field` (`field`) und eventuelle Tags
(`filter_tags`). Der ioBroker-Influx-Adapter nutzt meist die State-ID oder die Einheit als Measurement.

## Fehlersuche

| Meldung in der App | Ursache |
|---|---|
| „InfluxDB nicht erreichbar“ | URL, Token oder Netzwerk prüfen (`journalctl -u aquarium -f`) |
| „Keine Temperaturdaten gefunden“ | Bucket, Measurement, Field oder Tags in der `config.yaml` stimmen nicht |
| „Messwert ist X Minuten alt“ | Sensor oder ioBroker-Logging liefert nichts mehr |
| „ioBroker ist nicht erreichbar“ | URL/Port, Adapter läuft, Zugangsdaten; Log: `journalctl -u aquarium -f` |
| „Schaltprotokoll kann nicht gespeichert werden“ | Bucket `aquarium` fehlt oder Token ohne Schreibrecht |
| API-Doku | `http://<LXC-IP>:8080/api/docs` |

## Struktur

```
backend/    FastAPI (config, auth, temperature, iobroker, controls, events, api_control, main)
frontend/   Angular (src/app/core, ui, pages)
config/     Beispiel-config.yaml und aquarium.env
deploy/     systemd-Service und install.sh
scripts/    hash_pin.py, build_frontend.sh
```
