# Aquarium-App

Webseite zur Überwachung und Steuerung des Aquariums (Backend: Python/FastAPI, Frontend: Angular).

**Stand: Phase 1 bis 7**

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
- **Wasser (Phase 6):** Wasserwerte eintragen (mehrere gleichzeitig, auch nachträglich), aktueller Wert mit
  Ampelfarbe, Verlauf je Parameter, Einträge korrigieren/löschen, Wasserwechsel mit Menge und Notiz,
  Parameter und Sollbereiche in der App verwalten
- **Erinnerungen (Phase 7):** Karte „Fälligkeiten“ auf dem Dashboard (Messungen und Wasserwechsel),
  Warnbanner bei Wasserwerten außerhalb des Bereichs, rotes Badge am Menüpunkt „Wasser“ bei überfälligen Aufgaben
- Noch offen: Feinschliff, PWA/Installierbarkeit, Animationen (8)

## Erinnerungen

- Jede Aufgabe hat ein eigenes Intervall: pro Messwert (Tab „Parameter“) und für den Wasserwechsel (Tab „Wasserwechsel“).
- Fällig = letzter Eintrag + Intervall. Es gibt kein „Abhaken“: Ein neuer Messwert oder Wasserwechsel setzt die Erinnerung zurück.
- Stufen: in Ordnung, bald fällig (letzte 15 % des Intervalls, mindestens 1 Tag), überfällig.
- Das Dashboard zeigt nur offene Aufgaben; sind alle erledigt, steht dort die nächste Fälligkeit.
- Banner „außerhalb des Sollbereichs“ erscheinen für Messwerte der letzten 14 Tage. Ältere Werte meldet die Fälligkeit.
- Benachrichtigungen aufs Handy (Telegram über ioBroker, Web-Push) gibt es bewusst noch nicht, nur die Anzeige in der App.

## Wasserwerte und Wasserwechsel

- Startparameter mit Zielwert und akzeptablem Bereich: pH 8,2 (7,8–8,6), GH 12 °dH (8–15), KH 10 °dH (8–12),
  Ammonium/Ammoniak 0 mg/l, Nitrit 0 mg/l, Nitrat unter 20 mg/l. Zusätzlich Leitwert und Phosphat ohne
  Sollbereich. Alles änderbar im Tab „Parameter“, dort lassen sich auch eigene Werte anlegen.
- Bestehende Datenbanken werden beim Start angepasst: Startwerte aus Phase 6 werden durch die neuen ersetzt,
  sofern du sie nicht selbst verändert hast. Selbst geänderte oder gelöschte Parameter bleiben unangetastet.
- Temperatur: Bereich 24–27 °C, Zielwert 25,5 °C (`temperature_limits` in der `config.yaml`).
- **Ampel:** grün = im Sollbereich, gelb = knapp daneben (bis 25 % der Bereichsbreite), rot = weiter weg.
- Messwerte stehen in der InfluxDB (Bucket `aquarium`, Measurement `water_values`, Tag `parameter`).
  Parameter-Definitionen und Wasserwechsel stehen in SQLite.
- Das Korrigieren und Löschen einzelner Messwerte nutzt die Delete-API der InfluxDB; der Token braucht dafür
  Schreibrecht auf den Bucket `aquarium`.
- Erinnerung = letzter Eintrag + Intervall. „Bald fällig“ gilt in den letzten 15 % (mindestens 1 Tag) vor Fälligkeit.
- Beckeninhalt: `tank.volume_l` in der `config.yaml` (Standard 450 l), die App rechnet Liter und Prozent um.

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
