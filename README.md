# Aquarium-App

Webseite zur Überwachung und Steuerung des Aquariums (Backend: Python/FastAPI, Frontend: Angular).

**Stand: Phase 1 und 2** – Gerüst, PIN-Login, Aquarium-Theme (dunkel/hell), Dashboard mit
Temperatur (Wassersäule, Trend, Tief/Hoch/Mittel, 24-h-Verlauf), Verlaufsseite (6 Std. bis 90 Tage
oder eigener Zeitraum). Steuerung, Strom, Wasserwerte und Erinnerungen folgen in den nächsten Phasen.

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

**Influx-Token:** Lesezugriff auf den Temperatur-Bucket genügt für diese Phase.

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
| API-Doku | `http://<LXC-IP>:8080/api/docs` |

## Struktur

```
backend/    FastAPI (app/config.py, auth.py, temperature.py, main.py)
frontend/   Angular (src/app/core, ui, pages)
config/     Beispiel-config.yaml und aquarium.env
deploy/     systemd-Service und install.sh
scripts/    hash_pin.py, build_frontend.sh
```
