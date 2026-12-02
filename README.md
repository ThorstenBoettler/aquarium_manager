# Aquarium-App

Webseite zur Überwachung und Steuerung des Aquariums (Backend: Python/FastAPI, Frontend: Angular).

**Stand: Phase 1 bis 5**

- Dashboard mit Temperatur (Wassersäule, Trend, Tief/Hoch/Mittel, 24-h-Verlauf) und Geräte-Schaltern
- Verlauf: 6 Std. bis 90 Tage oder eigener Zeitraum
- **Steuerung:** Heizstab, Filter, Licht, UV-C schalten (Rückfrage beim Ausschalten von Filter/UV-C),
  Strömungspumpe 0-100 %, Fütterung mit Countdown und Abbrechen
- **Schaltprotokoll:** Zeitleiste, Laufzeiten, Einschaltzyklen und Ereignisliste mit Quelle
  (App, Extern, Unbekannt; Zeitplan und Sicherheit folgen mit Phase 4)
- **Lichtzeitpläne (Phase 4):** mehrere Zeitpläne pro Gerät, je mit Wochentagen und bis zu 6 Zeitfenstern
  (auch über Mitternacht), einzeln aktivierbar. Läuft im Backend (SQLite), Abgleich alle 30 Sekunden:
  nach Neustart, Stromausfall oder Verbindungsproblemen wird der Soll-Zustand wieder hergestellt.
- **Strom (Phase 5):** aktuelle Gesamtleistung, kWh und Kosten für heute/gestern/7 Tage/Monat inklusive
  Monatsprognose, Leistungsverlauf (gestapelt je Gerät), Verbrauch pro Tag, Anteil je Gerät
- Noch offen: Wasserwerte (6), Erinnerungen (7)

## Strom

Die App liest die Werte aus der InfluxDB, wo ioBroker sie bereits loggt. Pro Gerät in der `config.yaml`:

```yaml
devices:
  heater:
    switch_id: ...
    power:  { measurement: "shelly.0.shellyplug-s#AAAA#1.Relay0.Power" }
    energy: { measurement: "shelly.0.shellyplug-s#AAAA#1.Relay0.Energy", unit: Wh }
```

- **kWh und Kosten** kommen aus den Energie-Zählern (Differenz je Tag, lokale Zeit), nicht aus der Leistung.
  Zähler-Resets (z. B. Shelly-Neustart) werden erkannt. Ohne `energy` zeigt die App nur die Leistung.
- `unit` muss zum Adapter passen (`Wh` oder `kWh`). Stimmt der Tagesverbrauch um Faktor 1000 nicht, ist das die Ursache.
- Die Measurement-Namen findest du im Influx-Data-Explorer; meist ist es die ioBroker-State-ID.
- Strompreis: `electricity_price_eur_kwh`.
- Leistungswerte, die älter als 10 Minuten sind, werden als „keine Daten“ gewertet.

## Zeitpläne

- Ein Gerät bekommt Zeitpläne, wenn in der `config.yaml` `schedulable: true` gesetzt ist.
- Gibt es für ein Gerät keinen aktiven Zeitplan, schaltet die App es nie von selbst.
  Zeitplan **deaktivieren** = Gerät wieder rein manuell (z. B. für einen Urlaubsmodus).
- Mehrere aktive Zeitpläne eines Geräts werden vereinigt: An ist, wenn irgendein Fenster passt.
- **Manuell übersteuern:** Schaltest du das Gerät von Hand, bleibt das bis zum nächsten Schaltpunkt des Zeitplans
  so. Mit `scheduler.external_overrides: false` zählt nur das Schalten in dieser App; ein Shelly,
  der nach einem Stromausfall im falschen Zustand startet, wird dann sofort korrigiert, ein Schalten per
  Taster oder Shelly-App aber auch zurückgesetzt.
- Die Zeitplan-Schaltungen stehen im Schaltprotokoll mit der Quelle „Zeitplan“.
- Datenbank: `/var/lib/aquarium/aquarium.db` (`app.db_path`).
- Zeiten bezogen auf Sonnenauf-/untergang sind bewusst noch nicht enthalten.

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
