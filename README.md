# Aquarium-App

Webseite zur Überwachung und Steuerung des Aquariums (Backend: Python/FastAPI, Frontend: Angular).

**Stand: Version 1.1** (Konzept vollständig umgesetzt, dazu Einstellungsseite, Sonnenzeiten, ioBroker-Log, Push, Salzrechner)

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
- **Wasserwechsel-Modus:** Knopf unter Wasser > Wasserwechsel startet/beendet den Modus in ioBroker (kein Timer)
- **Feinschliff (Phase 8):** installierbar als App (PWA), sanfte Animationen, Lade-Skelett, Hinweis bei
  verlorener Verbindung, optimierte Kacheln für kleine Displays, optionaler Heizstab-Failsafe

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
AQUARIUM_CONFIG=/tmp/demo.yaml .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8081
```

Dann `http://localhost:8081` bzw. von einem anderen Gerät `http://<IP-des-Rechners>:8081` öffnen (`--host 0.0.0.0` macht die App im Netzwerk erreichbar). Der Ordner `frontend/dist` ist bereits gebaut beigelegt.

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
4. `systemctl restart aquarium` – erreichbar unter `http://<LXC-IP>:8081`.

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
| API-Doku | `http://<LXC-IP>:8081/api/docs` |

## Struktur

```
backend/    FastAPI (config, auth, temperature, iobroker, controls, events, api_control, main)
frontend/   Angular (src/app/core, ui, pages)
config/     Beispiel-config.yaml und aquarium.env
deploy/     systemd-Service und install.sh
scripts/    hash_pin.py, build_frontend.sh
```


## Wasserwechsel-Modus

- Datenpunkte in der `config.yaml` unter `waterchange`: `trigger_id` (Schalter) und `active_id` (Status).
- Der Knopf schreibt `true` (starten) bzw. `false` (beenden) in den Trigger und prüft vorher den Status,
  damit nichts doppelt ausgelöst wird. Es gibt keinen Timer: Der Modus läuft, bis du ihn beendest.
- Das Dashboard zeigt ein Banner, solange der Modus aktiv ist, und fragt nach 2 Stunden, ob du das Beenden vergessen hast.
- Start und Ende stehen im Schaltprotokoll. Das Eintragen der Menge (Liter/Prozent) bleibt ein getrennter Schritt.

## Als App installieren (PWA)

- **iPhone/iPad (Safari):** Teilen > „Zum Home-Bildschirm“. **Android (Chrome):** Menü > „Zum Startbildschirm“ bzw. „App installieren“.
  Die App öffnet danach ohne Browserleiste.
- Der Service Worker (App-Hülle offline, nie die API) funktioniert nur über **HTTPS** oder `localhost`. Im Heimnetz über
  reines `http://<LXC-IP>:8081` funktioniert das Hinzufügen zum Home-Bildschirm, aber ohne Offline-Hülle.
  Wer HTTPS möchte, setzt einen Reverse Proxy davor (z. B. Caddy oder Nginx Proxy Manager mit lokalem Zertifikat).
- Änderungen am Frontend erscheinen nach dem Neuladen automatisch; `index.html` und der Service Worker werden nie dauerhaft zwischengespeichert.

## Failsafe für den Heizstab (optional)

Standardmäßig **aus** (`failsafe.enabled: false`). Aktiviert prüft die App alle 30 Sekunden die Temperatur:

- ab `max_temp` wird der Heizstab ausgeschaltet und gesperrt (auch gegen Zeitpläne, die App und Schalten von außen);
- freigegeben wird er erst wieder unterhalb `release_temp` (Hysterese gegen ständiges Schalten);
- optional `off_if_no_data_min`: auch abschalten, wenn so lange kein Temperaturwert kommt (z. B. Sensorausfall);
- Meldung als Banner auf Dashboard und Steuerung; im Schaltprotokoll mit Quelle „Sicherheit“.

**Wichtig:** Das ist eine zusätzliche Absicherung. Sie läuft nur, solange die App, die InfluxDB und ioBroker laufen.
Der eigentliche Schutz gehört in die Hardware (Heizstab-Thermostat) und direkt in den Shelly bzw. ein ioBroker-Skript.
Teste den Failsafe einmal gezielt, indem du `max_temp` kurz knapp unter die aktuelle Temperatur setzt.


---

# Erweiterungen in Version 1.1

## Update einer bestehenden Installation

1. Neues Paket entpacken, dann als root `bash deploy/install.sh` (aktualisiert Code, Abhängigkeiten und die Dienstdatei und startet den Dienst neu).
2. `config.yaml` und `aquarium.env` bleiben unberührt. Neue Abschnitte sind optional, ohne sie gelten Standardwerte.
3. Die Datenbank wird beim Start automatisch erweitert. Bestehende Zeitpläne, Wasserwerte und Wasserwechsel bleiben erhalten.
4. Die Dienstdatei verwendet jetzt `Restart=always`, damit der Neustart über die Einstellungsseite funktioniert.
   Wer eine eigene Dienstdatei pflegt, setzt das selbst und führt `systemctl daemon-reload` aus.

## Einstellungsseite

- Menüpunkt „Einstellungen“ (am Handy über den Link unten auf der Seite „Steuerung“). Dort verwaltest du Beckeninhalt,
  Strompreis, Standort, Temperatursensor und Grenzwerte, Failsafe, alle Geräte samt Datenpunkten und Strom-Messreihen,
  Pumpe, Fütterung, Wasserwechsel-Modus, Zeitplan-Optionen, Leitungswasser/Salz und Benachrichtigungen.
- Die Schaltfläche **„Testen“** neben Datenpunkten liest den ioBroker-Datenpunkt bzw. sucht die Messreihe in der InfluxDB
  und zeigt den aktuellen Wert. So erkennst du Tippfehler sofort.
- **Vorrang:** In der App gespeicherte Werte (liegen in der SQLite-Datenbank) überschreiben die `config.yaml` je Abschnitt.
  „Auf config.yaml zurücksetzen“ verwirft sie wieder.
- **Sofort wirksam:** Beckeninhalt, Strompreis, Standort, Temperatur-Grenzwerte, Leitungswasser/Salz, Benachrichtigungen.
  **Neustart nötig:** Sensor, Geräte, Pumpe, Fütterung, Wasserwechsel-Modus, Failsafe, Zeitplan-Optionen. Die Seite
  zeigt dann einen Hinweis mit Knopf „Jetzt neu starten“; die App ist für etwa 5 Sekunden weg und lädt sich selbst neu.
- Bewusst nicht in der App: Verbindungsdaten (Influx-URL/Org, ioBroker-URL, Anmeldung) und Geheimnisse (Tokens, PIN).
  Die stehen nur in `config.yaml` bzw. `aquarium.env`.
- Hinweis: Wer einen Abschnitt in der App speichert, entkoppelt ihn von der YAML-Datei. Spätere Änderungen daran in
  der `config.yaml` greifen dann erst nach „Auf config.yaml zurücksetzen“.

## Zeitpläne nach Sonnenauf- und -untergang

- Unter Einstellungen > Allgemein Breiten- und Längengrad eintragen. Ohne Standort ist die Funktion aus.
- Im Zeitplan-Editor lässt sich jede Ein- und Aus-Zeit einzeln auf „Uhrzeit“, „Sonnenaufgang“ oder „Sonnenuntergang“ stellen,
  mit Versatz in Minuten (z. B. Sonnenaufgang +30, Sonnenuntergang −15). Mischen mit festen Uhrzeiten ist möglich.
- Die Seite zeigt Auf- und Untergang des heutigen Tages. Das Tagesband und der nächste Schaltpunkt nutzen die berechneten Zeiten.
- Polartag/-nacht (kein Auf-/Untergang): Das betroffene Zeitfenster entfällt an diesen Tagen.

## Schaltprotokoll aus dem ioBroker-Log auffüllen

- In ioBroker für den Schalt-Datenpunkt jedes Geräts das Influx-Logging aktivieren (Änderungen aufzeichnen; optional Wert
  regelmäßig wiederholen). Dann bei dem Gerät unter Einstellungen > Geräte „Schaltzustand im ioBroker-Log“ eintragen
  (oder in der `config.yaml` unter `state:`).
- Die Zeitleiste und die Laufzeiten stammen für diese Geräte dann lückenlos aus dem Log, auch wenn die App zeitweise nicht lief.
- Beim Start und danach alle 6 Stunden trägt die App Zustandswechsel der letzten 14 Tage nach, die sie nicht selbst
  beobachtet hat. Sie erscheinen mit der Quelle „ioBroker-Log“ (wer geschaltet hat, ist unbekannt). Bereits bekannte Wechsel
  (±90 Sekunden) werden nicht doppelt eingetragen.
- Gilt für die Steckdosen, nicht für Fütterung und Wasserwechsel-Modus.

## Leitungswasser und Salzrechner

- Unter Einstellungen > Leitungswasser & Salz: KH, GH, pH des Leitungswassers und die Herstellerangabe des Salzes
  („X g in Y l erhöhen die KH um … und die GH um … °dH“). Der pH wird nur gespeichert, nicht berechnet.
- Auf der Seite Wasser > Wasserwechsel erscheint nach Eingabe der Wechselmenge der Rechner. KH und GH vor dem Wechsel
  werden mit dem zuletzt gemessenen Wert vorbelegt (änderbar), das Ziel ist standardmäßig der Wert vor dem Wechsel.
- Formel (Beckeninhalt `V`, Wechselmenge `Vw`): Gramm = (V · (Ziel − Ist) + Vw · (Ist − Leitungswasser)) · Salz-Gramm / (Referenzliter · Härteanstieg).
  Beispiele aus deiner Vorlage ergeben 9,23 g bzw. 9,84 g. Der Beckeninhalt kommt aus den Einstellungen (Standard 450 l).
- Das Salz erhöht KH und GH zugleich. Die App nennt deshalb zu jedem Ziel auch die Wirkung auf den anderen Wert.
  Angenommen wird, dass nach dem Wechsel auf das volle Volumen aufgefüllt wird. Nach dem Auffüllen messen und nachjustieren.

## Benachrichtigungen (Browser-Push)

- Einstellungen > Benachrichtigungen: „Auf diesem Gerät aktivieren“ (pro Handy/Browser einmal), danach per Schalter wählen,
  was gemeldet wird: Temperatur, Sicherheitsabschaltung, auffällige Wasserwerte, tägliche Übersicht fälliger Aufgaben,
  Wasserwechsel-Modus vergessen, ioBroker/InfluxDB nicht erreichbar. Dort auch eine Testnachricht senden.
- Eine Störung wird einmal gemeldet, bei Fortbestehen nach `repeat_hours` erneut, nach Behebung beim nächsten Auftreten wieder neu.
- **Voraussetzung HTTPS:** Browser erlauben Push nur über HTTPS (oder `localhost`). Im Heimnetz über `http://<LXC-IP>:8081` ist
  Push nicht möglich. Die Seite zeigt das mit einem Hinweis an.
- **iPhone/iPad:** iOS 16.4 oder neuer, App zuerst über „Zum Home-Bildschirm“ installieren und von dort öffnen.
- Trage unter „Absender“ deine E-Mail-Adresse ein; manche Push-Dienste (z. B. Apple) verlangen sie.
- Die Schlüssel (VAPID) werden beim ersten Aufruf erzeugt und in der Datenbank gespeichert. Wer die Datenbank löscht,
  muss Push auf den Geräten neu aktivieren.

## HTTPS einrichten (für Push und Offline-App)

Am einfachsten mit einem Reverse Proxy vor der App, z. B. Caddy im selben LXC:

```
aquarium.heim.lan {
    tls internal
    reverse_proxy 127.0.0.1:8081
}
```

- `tls internal` erzeugt ein eigenes Zertifikat. Die Wurzelzertifikat-Datei von Caddy muss auf den Handys als vertrauenswürdig
  installiert werden, sonst warnt der Browser. Alternativ ein Zertifikat von Let's Encrypt über eine eigene Domain (DNS-Challenge),
  etwa mit Nginx Proxy Manager. Der Name muss im Heimnetz auflösen (Router-DNS oder Pi-hole).
- Dieses Vorgehen ist nicht Teil der App und von mir nicht getestet. Zum schnellen Testen am PC erlaubt Chrome unter
  `chrome://flags/#unsafely-treat-insecure-origin-as-secure` die Adresse der App als „sicher“.

## Darstellung

- Hintergrundverlauf: eine feste Ebene statt wiederholtem Hintergrundbild, dadurch kein harter Farbschnitt mehr beim Scrollen auf dem Smartphone.
- Wochentags-Kreise im Zeitplan-Editor sind exakt zentriert und passen auf schmalen Displays in eine Reihe.


## Wasserkosten und Gesamtkosten (Version 1.2)

- **Preise:** Einstellungen > Allgemein: Wasserpreis (€ pro m³) und optional Abwasserpreis. Beides wird addiert; 1 m³ = 1000 Liter.
- **Wasserwechsel:** Im Formular steht live „Wasserkosten dieses Wechsels“, in der Historie die Kosten je Eintrag.
  Einträge nur mit Prozent werden über den Beckeninhalt in Liter umgerechnet; Einträge ohne jede Mengenangabe können nicht berechnet werden
  (die Seite weist darauf hin).
- **Gesamtkosten:** Strom & Kosten > „Gesamtkosten“: Heute, 7 Tage, Monat, 30 Tage, Jahr, dazu Kosten pro Monat (12 Monate),
  die Aufteilung nach Geräten und ein frei wählbarer Zeitraum (bis rund 13 Monate zurück). Strom kommt aus den Energiezählern,
  Wasser aus den Wasserwechseln.
- Es gilt immer der aktuell eingestellte Preis, auch rückwirkend. Preisänderungen werden nicht historisiert.
- Nicht enthalten: Salz, Wasseraufbereiter und andere Betriebskosten.

## Zeitplan-Editor und Salzrechner (Korrekturen in Version 1.2)

- Die Zeitfelder im Zeitplan-Editor stehen in zwei gleich breiten Spalten und überlappen auf schmalen Displays nicht mehr.
  Die Auswahl „Uhrzeit / Sonnenaufgang / Sonnenuntergang“ erscheint nur, wenn ein Standort eingetragen ist.
- Der Salzrechner rechnet automatisch, sobald oben die Wechselmenge eingegeben ist (Liter oder Prozent). Fehlen Angaben
  (Leitungswasser, Salz-Dosierung, KH/GH-Messung), nennt er genau, was fehlt.


## Version 1.3

- Menüpunkt „Strom“ heißt jetzt **„Kosten“** (enthält Verbrauch und Gesamtkosten für Strom und Wasser). „Einstellungen“ steht am Ende der Liste.
- Im Schaltprotokoll heißt der Eintrag jetzt „Wasserwechsel“ statt „Wasserwechsel-Modus“ (auch für bereits gespeicherte Ereignisse).
- Übersicht: Das Panel „Strom“ ist durch eine **Stromverbrauch-Karte** ersetzt: Ring mit der aktuellen Gesamtleistung, zusammengesetzt aus den
  Anteilen der Geräte in ihren Farben (dieselben Farben wie auf der Kosten-Seite), Aufschlüsselung je Gerät, 24-Stunden-Verlauf und
  der Tagesverbrauch in kWh und Euro. Die Skala des Rings richtet sich nach der Spitzenleistung der letzten 24 Stunden und springt
  daher nicht bei jedem Heizvorgang. Die Karte erscheint nur, wenn Leistungswerte konfiguriert sind.


---

# Version 1.4

## Übersicht

- Die Stromanzeige auf der Übersicht ist jetzt eine kleine Zeile **unter der Wassertemperatur** mit nur dem aktuellen Gesamtverbrauch in Watt
  (ein Tipp darauf öffnet die Kosten-Seite). Die Wassersäule ist etwas kleiner, damit beides gut auf den Bildschirm passt.

## Preise von außen über ioBroker (auch dynamische Strompreise)

- Einstellungen > Allgemein > „Preise von außen über ioBroker“: Datenpunkte für Strompreis (€/kWh oder ct/kWh), Wasserpreis (€/m³)
  und optional Abwasserpreis (€/m³). Die Knöpfe „Datenpunkt testen“ zeigen den aktuellen Wert. Ohne Datenpunkt gelten die festen Preise.
- Die App liest den Preis alle paar Sekunden und **schreibt jede Änderung mit** (InfluxDB, Bucket `aquarium`, Measurement `price`).
  Daraus ergibt sich der Preisverlauf, der für die Kosten verwendet wird:
  - **Strom:** Der Verbrauch wird je Stunde (aus den Energiezählern) mit dem Preis dieser Stunde bewertet. Dadurch stimmen auch
    stark schwankende Preise. Kosten-Seite, Verbrauchs-Seite und Monatsdiagramm nutzen dieselbe Berechnung.
  - **Wasser:** Jeder Wasserwechsel wird mit dem Preis zum Zeitpunkt des Wechsels bewertet.
- Wichtig: Dynamische Preise gelten erst ab dem Zeitpunkt, ab dem die App sie mitschreibt. Davor und bei Ausfall des Datenpunkts
  wird der feste Preis verwendet. Werte außerhalb des plausiblen Bereichs (über 10 €/kWh bzw. 100 €/m³, negativ) werden ignoriert.
- Der Influx-Token braucht Schreibrecht auf den Bucket `aquarium` (wie für das Schaltprotokoll).
- Hinweis: Bei vielen Geräten und dynamischem Strompreis werden Stundenwerte über bis zu 400 Tage abgefragt (kurz zwischengespeichert).
  Die Kosten-Seite kann dadurch beim ersten Öffnen etwas länger laden.

## Pumpenplan (Seite „Zeitpläne“)

- Neue Karte „Strömungspumpe“ unter den Licht-Zeitplänen: Mehrere **Schritte aus Uhrzeit und Drehzahl in Prozent**, pro Plan mit Wochentagen.
  Ab jeder Uhrzeit gilt der Wert, bis der nächste Schritt kommt, auch über Mitternacht und an Tagen ohne Plan (dann gilt der letzte Wert weiter).
- Oben zeigt ein **Liniendiagramm den Tagesverlauf** (Zeit/Prozent) als Treppenkurve, mit Markierung für „jetzt“ und der tatsächlichen Drehzahl.
- Pro Wochentag darf nur ein Plan aktiv sein; die Werte müssen im Bereich der Pumpe liegen (Einstellungen > Pumpe: Minimum/Maximum).
- **Manuell übersteuern:** Wer die Drehzahl in der App (oder von außen, je nach `external_overrides`) verstellt, übersteuert den Plan bis zum nächsten Schritt.
  Bei laufender Fütterung oder laufendem Wasserwechsel greift der Plan nicht ein; danach stellt er die geplante Drehzahl wieder her.
- Auf der Seite „Steuerung“ steht bei der Pumpe der nächste geplante Schritt.
- Die Pläne liegen in der SQLite-Datenbank. Ohne aktiven Plan stellt die App die Drehzahl nie selbst ein.

## Sprachen / Languages (Version 1.5)

Die App gibt es auf **Deutsch** und **Englisch**. Der Knopf „DE/EN“ unten in der Menüleiste wechselt die Sprache; die Wahl wird im Browser gemerkt (beim ersten Start gilt die Browsersprache). Datum, Uhrzeit, Zahlen und Währung folgen der Sprache. Die App meldet ihre Sprache auch dem Server, damit Fehlermeldungen, Hinweise auf der Übersicht und Push-Nachrichten dieselbe Sprache nutzen (zuletzt gewählte Sprache, gespeichert in der Datenbank).

Nicht übersetzt werden Namen, die du selbst vergibst oder aus der config.yaml stammen (Gerätenamen, Namen der Wasserparameter, Zeitplan-Namen).

### Neue Sprache hinzufügen (z. B. Französisch)

1. **Frontend:** `frontend/src/app/i18n/en.ts` nach `fr.ts` kopieren und die Werte übersetzen (Schlüssel und Platzhalter wie `{p0}` oder `{n, plural, one {# Tag} other {# Tage}}` unverändert lassen). In `frontend/src/app/i18n/index.ts` importieren und in `LANGUAGES` (`{ code: 'fr', label: 'Français', locale: 'fr-FR' }`) und `DICTIONARIES` eintragen. Fehlende Schlüssel fallen auf Deutsch zurück.
2. **Backend:** `backend/app/locales/en.py` nach `fr.py` kopieren und die Texte übersetzen (die Schlüssel sind die deutschen Originaltexte). Die Datei wird automatisch gefunden.
3. Frontend neu bauen (`scripts/build_frontend.sh`) und den Dienst neu starten. Der Sprachknopf wechselt dann reihum durch alle Sprachen.

Neue Texte im Code: Frontend `tr('bereich.schluessel')` im Template bzw. `tl('…')` in TypeScript, Backend `_("Deutscher Text")`.

### Kleine Korrekturen in Version 1.5

- Das Mond-Symbol des Design-Knopfs sitzt auf dem iPad im Querformat jetzt mittig.
- Im Schaltprotokoll („Wann war was an?“) haben lange Namen wie „Wasserwechsel“ nun immer Abstand zum Balken.

### Version 1.5.1

- Übersicht: Nach „Im Sollbereich“ folgt ein Zeilenumbruch, die Temperaturen stehen darunter.
- Wassergrafik: Der Temperaturwert ist jetzt exakt im Becken zentriert.
- Hochformat (Handy): Die Knöpfe für Sprache und Farbschema stehen oben rechts und sind auch dort bedienbar.

## Wartung (Version 1.6)

Unter **Wartung** legst du wiederkehrende Aufgaben mit Intervall an, z. B. „UV-C-Röhre tauschen“ (alle 180 Tage) oder „pH-Sonde kalibrieren“ (alle 30 Tage). Beim Anlegen gibst du an, wann die Aufgabe zuletzt erledigt wurde (leer = noch nie). „Erledigt“ trägt den aktuellen Zeitpunkt ein und startet das Intervall neu; im Bearbeiten-Dialog steht der Verlauf, einzelne Einträge lassen sich löschen.

- Fällige Aufgaben erscheinen in der Übersicht unter „Fälligkeiten“ und als Zahl am Menüpunkt „Wartung“.
- **Push:** Sobald eine Aufgabe überfällig wird, kommt einmalig sofort eine Nachricht. Danach steht sie (wie die Wasserwerte) in der täglichen Zusammenfassung. Beides lässt sich unter Einstellungen > Benachrichtigungen mit „Tägliche Übersicht fälliger Aufgaben“ abschalten.
- Auf dem Handy erreichst du die Seite über den Link auf der Seite „Steuerung“.

Außerdem: Die Wassergrafik zeigt keine Einheit mehr am Messwert, die Grenzwerte tragen jetzt „°C“.

### Voralarm für Wartung (Version 1.6.1)

Bei jeder Wartungsaufgabe lässt sich ein **Voralarm** in Tagen einstellen (z. B. 5). Dann kommt so viele Tage vor der Fälligkeit einmalig eine Push-Nachricht („Wartung bald fällig“), damit noch Zeit bleibt, Material zu besorgen. Die Aufgabe steht ab diesem Zeitpunkt auch als „bald fällig“ (gelb) in der Übersicht. Ohne Voralarm gilt wie bisher die Standardregel (die letzten 15 % des Intervalls) nur für die Anzeige, ohne Push. Bestehende Datenbanken werden beim Start automatisch ergänzt.

## Zwei Salze kombinieren (Version 1.7)

Unter **Einstellungen > Leitungswasser & Salz** lässt sich neben „Mineralsalz 1“ ein **zweites Mineralsalz** mit eigener Herstellerangabe eintragen (Gramm, Liter, Anhebung von KH und GH). Hebt ein Salz KH und GH nicht im passenden Verhältnis an, berechnet der Salzrechner beim Wasserwechsel zusätzlich die **Kombination**: wie viel Gramm von Salz 1 und wie viel von Salz 2 nötig sind, damit KH und GH gleichzeitig wieder auf dem Zielwert liegen. Die Einzelwerte je Salz bleiben daneben stehen.

Rechnerisch ist das ein Gleichungssystem mit zwei Unbekannten (Gramm je Salz). Wirken beide Salze zu ähnlich (gleiches KH/GH-Verhältnis) oder wäre eine negative Menge nötig, zeigt die App die beste Näherung und weist darauf hin, dass das Ziel nicht exakt erreichbar ist. Ist kein zweites Salz eingetragen, erscheint die Kombination nicht.
