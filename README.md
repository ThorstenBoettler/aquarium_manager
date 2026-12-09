# Aquarium-App

Web-App zum Überwachen und Steuern eines Aquariums im Heimnetz: Temperatur, Steckdosen, Strömungspumpe, Zeitpläne, Stromverbrauch und Kosten, Wasserwerte, Wasserwechsel, Wartung und Benachrichtigungen. Die Oberfläche gibt es auf Deutsch und Englisch.

**Technik:** Python/FastAPI (Backend), Angular (Frontend, als PWA installierbar), InfluxDB v2 (Messwerte), SQLite (Zeitpläne, Wasserwechsel, Wartung), ioBroker-REST-API (Schalten der Shelly-Geräte). Ein Prozess, kein Docker, gedacht für einen Debian-LXC.

Eine ausführliche technische Beschreibung (Architektur, Datenbankmodelle, Module, API) steht in der [Dokumentation](docs/DOKUMENTATION.md).

## Funktionen

| Bereich | Inhalt |
|---|---|
| Übersicht | Wassertemperatur (Trend, Tief/Mittel/Hoch, 24-h-Verlauf), aktueller Stromverbrauch, fällige Aufgaben, Warnungen, Geräte-Schalter |
| Verlauf | Temperatur über 6 Std. bis 90 Tage oder frei wählbaren Zeitraum |
| Steuerung | Geräte schalten (Rückfrage beim Ausschalten möglich), Strömungspumpe 0–100 %, Fütterung mit Countdown und Abbrechen, Szenen, Urlaubsmodus |
| Zeitpläne | Licht-Zeitpläne (Wochentage, mehrere Zeitfenster, auch über Mitternacht, optional nach Sonnenauf-/-untergang), Pumpenplan mit Tageskurve |
| Kosten | Verbrauch je Gerät, Kosten für Strom und Wasser pro Zeitraum und Monat, feste oder dynamische Preise |
| Vorrat | Futter, Dünger und Zusätze mit Bestand, Reichweite und Nachkauf-Hinweis; Verbrauch von Hand, pro Fütterung, als feste Gabe oder beim Wasserwechsel (Salz aus dem Salzrechner) |
| Tagebuch | Beobachtungen, Medikamentengaben, Nachwuchs usw. mit Fotos, Kategorien und Schlagworten; Einträge auf Wunsch als Markierung im Temperatur- und Wasserwerte-Diagramm |
| Bestand | Arten mit Anzahl, Foto und optionalen Einzeltieren; Zugang, Nachwuchs, Abgang und Verlust passen die Anzahl an und landen auf Wunsch im Tagebuch; Archiv statt Löschen |
| Wartung | Wiederkehrende Aufgaben mit Intervall und Voralarm (z. B. UV-C-Röhre tauschen, pH-Sonde kalibrieren) |
| Protokoll | Wann war was an: Zeitleiste, Laufzeiten, Ereignisse mit Quelle (App, Zeitplan, Extern, Sicherheit, ioBroker-Log) |
| Wasser | Messwerte eintragen und auswerten, Sollbereiche, Wasserwechsel mit Kosten, Wasserwechsel-Modus, Salzrechner (auch mit zwei Salzen) |
| Einstellungen | Datenpunkte, Preise, Grenzwerte, Standort, Benachrichtigungen und mehr, ohne `config.yaml` zu bearbeiten |
| Funktionen | Szenen, Urlaub, Tagebuch, Bestand, Wartung, Vorrat und CSV-Export einzeln abschaltbar (Einstellungen → Funktionen), die Daten bleiben erhalten |
| Export | Temperatur, Wasserwerte, Wasserwechsel, Schaltprotokoll, Wartung, Strom/Kosten, Vorrat, Tagebuch und Bestand als CSV-Datei für Excel (auf den Seiten und unter Einstellungen) |

## Voraussetzungen

- Debian-LXC (oder anderer Linux-Rechner) mit Python 3.11+ und systemd, **oder** ein Rechner mit Docker (siehe [Installation mit Docker](#installation-mit-docker))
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
3. In `/etc/aquarium/config.yaml` mindestens eintragen: Influx-URL/Org/Bucket/Measurement der Temperatur, ioBroker-URL und die Datenpunkte der Geräte.
4. `systemctl restart aquarium`. Die App ist unter `http://<LXC-IP>:8081` erreichbar.
5. Anmelden mit Benutzer `admin` und Passwort `aquarium`; die App verlangt sofort ein eigenes Passwort. Weitere Konten (Rollen Viewer, User, Admin) unter Einstellungen → Benutzer anlegen. Passwort vergessen: `bash scripts/reset_password.sh admin`.

Alles Weitere (Datenpunkte, Preise, Grenzwerte, Benachrichtigungen) lässt sich danach unter **Einstellungen** ändern.

**Update:**
```bash
cd ~/aquarium_manager && git pull && sudo bash deploy/deploy.sh
```
`deploy.sh` baut das Frontend nur neu, wenn sich die Quellen seit dem letzten Build geändert haben, installiert das Backend, startet den Dienst neu und wartet, bis die App antwortet. Aus dem Release-Zip genauso: entpacken, `sudo bash deploy/deploy.sh` (das Frontend liegt dort schon gebaut bei). `deploy/install.sh` allein installiert nur das Backend mit dem vorhandenen Build und bricht ab, wenn der Frontend-Build älter als der Quellcode ist (erzwingen mit `AQUARIUM_SKIP_BUILD_CHECK=1`). Die installierte Version steht unter Einstellungen → System. `config.yaml`, `aquarium.env` und die Datenbank bleiben erhalten, die Datenbank migriert die App beim Start automatisch (Alembic). Vorher sichert `install.sh` sie nach `/var/lib/aquarium/backups/`, und die App legt vor jeder Migration eine weitere Sicherung dort ab. Ab 2.3.0 lassen sich Sicherungen unter Einstellungen → Sicherung auch selbst anlegen, herunterladen und wiederherstellen, und Admins sehen in der App einen Hinweis, sobald auf GitHub ein neueres Release liegt (bei privatem Repository nur mit `AQUARIUM_GITHUB_TOKEN` in `aquarium.env`, abschaltbar mit `updates.enabled: false`).

**Datenbank sichern:** Ab 2.16.0 läuft die Datenbank im WAL-Modus, neben `aquarium.db` liegen `aquarium.db-wal` und `aquarium.db-shm`. Bei laufendem Dienst ist die `.db`-Datei allein nicht vollständig. Für eine Kopie Einstellungen → Sicherung verwenden (oder den Dienst vorher stoppen); die Sicherungen dort sind einzelne, vollständige Dateien.

**Automatische Sicherung (ab 2.17.0):** Die App sichert die Datenbank täglich (Standard 03:30 Uhr) nach `/var/lib/aquarium/backups/` und behält je Tag die letzte Sicherung der letzten 7 Tage und je Woche die letzte der letzten 4 Wochen. Einstellbar unter Einstellungen → Sicherung. Für eine Kopie außerhalb des LXC dort einen Zielordner eintragen, z. B. eine eingehängte NAS-Freigabe unter `/mnt/nas/aquarium`, auf die der Benutzer `aquarium` schreiben darf (Ordner unter `/home` gehen nicht, der Dienst sieht sie nicht). Im Docker-Container muss der Zielordner als Volume eingebunden sein. Schlägt eine Sicherung oder die Kopie fehl, kommt eine Push-Nachricht.

**Ausprobieren ohne InfluxDB und ioBroker (Demo):**
```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
printf 'app: { demo: true }\nauth: { mode: none }\n' > /tmp/demo.yaml   # none = ansehen ohne Anmeldung; schalten: admin / aquarium
AQUARIUM_CONFIG=/tmp/demo.yaml .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8081
```

## Installation mit Docker

Zusätzlich zur Installation oben gibt es ein fertiges Docker-Image (amd64 und arm64). Beide Wege sind gleichwertig;
die Installation per `install.sh` bleibt unverändert bestehen. Im Container gelten dieselben Pfade
(`/etc/aquarium`, `/var/lib/aquarium`), sie liegen nur als Ordner neben der `docker-compose.yml`.

1. Ordner anlegen und `docker-compose.yml` aus dem Repository (oder dem Release-Zip) hineinlegen:
   ```bash
   mkdir aquarium && cd aquarium
   # docker-compose.yml hierher kopieren
   ```
2. Geheimnisse in `aquarium.env` neben der `docker-compose.yml` eintragen (Vorlage: `config/aquarium.env.example`),
   mindestens `INFLUX_TOKEN`. Die Datei muss vor dem ersten Start existieren, sonst bricht `docker compose` ab. `AQUARIUM_SECRET_KEY` darf leer bleiben: Die App erzeugt dann einen und speichert ihn in
   `data/secret_key`.
3. `docker compose up -d`. Beim ersten Start legt der Container `config/config.yaml` aus der Vorlage an.
4. `config/config.yaml` anpassen (wie bei der normalen Installation) und `docker compose restart`.
   **Wichtig:** `localhost` ist im Container der Container selbst. Für InfluxDB und ioBroker die echte IP-Adresse
   eintragen, z. B. `http://192.168.1.20:8093`. Läuft einer davon auf demselben Rechner wie Docker, geht auch
   `host.docker.internal` (dazu `extra_hosts` in der `docker-compose.yml` einkommentieren).
5. Die App ist unter `http://<Docker-Host>:8081` erreichbar, Anmeldung wie oben mit `admin` / `aquarium`.

| Ordner/Datei | Inhalt |
|---|---|
| `config/config.yaml` | Konfiguration (im Container `/etc/aquarium/config.yaml`) |
| `aquarium.env` | Geheimnisse, als Umgebungsvariablen übergeben |
| `data/` | Datenbank, `secret_key`, `backups/` (im Container `/var/lib/aquarium`), in Backups aufnehmen (bei laufendem Container nur zusammen mit `aquarium.db-wal`/`-shm`, besser die Sicherung aus der App) |

**Update:** `docker compose pull && docker compose up -d`. Die Datenbank migriert die App beim Start wie gewohnt und
legt vorher eine Sicherung in `data/backups/` ab. Bestimmte Version statt `latest`: z. B.
`image: ghcr.io/thorstenboettler/aquarium_manager:2.1`.

**Neustart-Knopf** (Einstellungen → System): Die App beendet sich, Docker startet den Container wegen
`restart: unless-stopped` neu. Ohne Neustart-Regel bleibt der Container aus.

**Passwort vergessen:** `docker compose exec -u aquarium aquarium python -m app.users passwort admin`
(mit `--admin` am Ende lässt sich auch ein neues Admin-Konto anlegen).

**Log:** `docker compose logs -f`

**Selbst bauen** statt das fertige Image zu laden: in der `docker-compose.yml` `image:` durch `build: .` ersetzen und
`docker compose up -d --build` im Projektordner ausführen. Das Frontend wird dabei im Image gebaut, Node.js ist auf dem
Rechner nicht nötig.

**Umzug von der normalen Installation:** `/etc/aquarium/config.yaml` nach `config/`, den Inhalt von `/var/lib/aquarium/`
nach `data/` und die Werte aus `/etc/aquarium/aquarium.env` in `aquarium.env` kopieren (den `AQUARIUM_SECRET_KEY`
mitnehmen, sonst müssen sich alle Geräte neu anmelden). Den alten Dienst mit `systemctl disable --now aquarium` stoppen.
Der Container passt beim Start die Eigentümer in `data/` an.

**Image nicht ladbar („denied“)?** Solange das Repository privat ist, ist auch das Image privat. Entweder unter
GitHub → Packages → aquarium_manager → Package settings die Sichtbarkeit auf „Public“ stellen oder auf dem Docker-Host
`docker login ghcr.io` mit einem Token (Recht `read:packages`) ausführen.

Für Fachleute: Statt der festen Pfade aus `config.yaml` lassen sich Datenbank und Frontend auch per
`AQUARIUM_DB_PATH` und `AQUARIUM_FRONTEND_DIR` setzen; diese Variablen haben dann Vorrang vor `app.db_path` bzw.
`app.frontend_dir`. `AQUARIUM_SUPERVISED=1` (im Image gesetzt) sagt der App, dass ein Neustart automatisch erfolgt.

## Konfiguration

Es gibt drei Ebenen, die sich in dieser Reihenfolge überlagern:

1. `/etc/aquarium/config.yaml`: Grundkonfiguration, kommentierte Vorlage in `config/config.example.yaml`
2. **Einstellungen in der App**: gespeicherte Werte (in der Datenbank) haben je Abschnitt Vorrang vor der `config.yaml`; „Auf config.yaml zurücksetzen“ verwirft sie
3. `/etc/aquarium/aquarium.env`: Geheimnisse (Influx-Token, Secret Key, optional ioBroker-Zugangsdaten)

Sofort wirksam sind Beckeninhalt, Preise, Standort, Temperaturgrenzen, Salz/Leitungswasser und Benachrichtigungen. Für Sensor, Geräte, Pumpe, Fütterung, Wasserwechsel-Modus, Failsafe und Zeitplan-Optionen bietet die Seite „Jetzt neu starten“ an (die App ist etwa 5 Sekunden weg und lädt sich selbst neu). Verbindungsdaten (Influx-URL/Org, ioBroker-URL, Anmeldung) und Tokens stehen bewusst nur in den Dateien.

### Datenpunkte und Messreihen

- **Temperatur:** In der InfluxDB (Data Explorer, Script-Editor) die Abfrage ansehen, mit der du die Temperatur anzeigst. Daraus kommen `bucket`, `measurement`, `field` und eventuelle `filter_tags`. Der ioBroker-Influx-Adapter nutzt meist die State-ID als Measurement.
- **Geräte:** Je Gerät die ioBroker-State-ID zum Schalten (`switch_id`). IDs mit Sonderzeichen wie `#` werden automatisch kodiert. Verlangt der REST-Adapter eine Anmeldung, `IOBROKER_USER` und `IOBROKER_PASS` in `aquarium.env` setzen.
- **Strom:** Pro Gerät `power:` (Leistung) und `energy:` (Zähler) mit dem Measurement aus der InfluxDB, `unit` muss `Wh` oder `kWh` entsprechen. Kosten und kWh stammen aus den Zählern (Tagesdifferenz, Zähler-Resets werden erkannt), die Leistung dient der Anzeige. Stimmt der Verbrauch um Faktor 1000 nicht, ist die Einheit falsch.
- Neben jedem Datenpunkt gibt es **„Testen“**: Die App liest den Wert und zeigt ihn an.

### Influx-Token und Buckets

Lesezugriff auf den Bucket mit Temperatur und Strom, Lese-/Schreibzugriff auf den Bucket `aquarium`. Dort speichert die App Schaltprotokoll und Preisverlauf und eine Kopie der Wasserwerte (ab 2.17.0 liegen diese selbst in der App-Datenbank); er wird beim ersten Schreiben angelegt, wenn der Token das darf. Zum Löschen einzelner Wasserwerte wird die Delete-API genutzt, auch dafür braucht der Token Schreibrecht.

## Funktionsweise im Detail

### Zeitpläne und manuelles Schalten
- Zeitpläne laufen im Backend; alle 30 Sekunden wird der Soll- mit dem Ist-Zustand abgeglichen. Nach Neustart, Stromausfall oder Verbindungsproblem wird der Soll-Zustand wieder hergestellt.
- Ein Gerät bekommt Zeitpläne, wenn `schedulable: true` gesetzt ist. Ohne aktiven Zeitplan schaltet die App es nie von selbst; Zeitplan deaktivieren = rein manuell.
- Mehrere aktive Zeitpläne eines Geräts werden vereinigt (an, wenn irgendein Fenster passt).
- Manuelles Schalten übersteuert den Zeitplan bis zum nächsten Schaltpunkt. Mit `scheduler.external_overrides: false` zählt nur das Schalten in der App; Schalten per Shelly-App oder Taster wird dann zurückgesetzt.
- **Sonnenauf-/-untergang:** Unter Einstellungen > Allgemein Breiten- und Längengrad eintragen, dann lässt sich jede Ein-/Aus-Zeit auf Sonnenauf- oder -untergang mit Versatz in Minuten stellen.
- **Pumpenplan:** Schritte aus Uhrzeit und Prozent; ab jeder Uhrzeit gilt der Wert bis zum nächsten Schritt (auch über Mitternacht). Pro Wochentag nur ein aktiver Plan. Bei Fütterung oder Wasserwechsel greift der Plan nicht ein und stellt danach die geplante Drehzahl wieder her.

### Schaltprotokoll
Die App protokolliert, was sie beobachtet (Abfrage alle 5 Sekunden). Lücken, etwa wenn die App nicht lief, lassen sich aus dem ioBroker-Log füllen: Für den Schalt-Datenpunkt das Influx-Logging in ioBroker aktivieren und beim Gerät den Schaltzustand als Messreihe eintragen (`state:`). Beim Start und alle 6 Stunden werden die letzten 14 Tage nachgetragen (Quelle „ioBroker-Log“).

### Wasserwerte, Erinnerungen und Wasserwechsel
- Ab 2.17.0 liegen die Messwerte in der App-Datenbank (und damit in jeder Sicherung). Jeder neue, geänderte oder gelöschte Wert wird zusätzlich in die InfluxDB geschrieben, z. B. für Grafana. Beim ersten Start nach dem Update übernimmt die App die vorhandenen Werte einmal aus der InfluxDB; ist sie dabei nicht erreichbar, versucht sie es alle 10 Minuten erneut und arbeitet bis dahin wie bisher direkt mit der InfluxDB.
- Parameter mit Zielwert und Sollbereich verwaltest du im Tab „Parameter“. Die Ampel ist grün im Bereich, gelb knapp daneben (bis 25 % der Bereichsbreite), rot weiter weg.
- Ab 2.4.0 zeigt jede Kachel zusätzlich einen Mini-Verlauf und einen Trendpfeil (steigend/fallend/stabil, aus den letzten bis zu 8 Messungen der letzten 60 Tage). Rot heißt: Der Wert entfernt sich vom Ziel und liegt schon außerhalb oder verlässt den Sollbereich voraussichtlich in den nächsten 60 Tagen. Das Diagramm zeigt die Trendlinie und wann die Grenze erreicht wird.
- Jeder Parameter und der Wasserwechsel haben ein Intervall. Fällig = letzter Eintrag + Intervall; „bald fällig“ gilt in den letzten 15 % des Intervalls (mindestens 1 Tag).
- Der **Wasserwechsel-Modus** (Knopf unter Wasser > Wasserwechsel) schreibt `true`/`false` in den Trigger-Datenpunkt unter `waterchange`. Es gibt keinen Timer; nach 2 Stunden erinnert die App ans Beenden. Die Menge trägst du getrennt ein, Liter und Prozent werden über den Beckeninhalt umgerechnet.
- **Salzrechner:** Unter Einstellungen > Leitungswasser & Salz KH/GH des Leitungswassers und die Herstellerangabe des Salzes eintragen („X g in Y l erhöhen KH um … und GH um … °dH“). Beim Wasserwechsel rechnet die App die Menge für das KH- und das GH-Ziel. Mit einem **zweiten Salz** berechnet sie zusätzlich die Kombination beider Salze, die KH und GH gleichzeitig auf das Ziel bringt; ist das nicht exakt möglich, zeigt sie die beste Näherung mit Hinweis.

### Wartung
Aufgaben mit Name, Intervall (Tage), optionalem Voralarm und Notiz. „Erledigt“ startet das Intervall neu, der Verlauf bleibt erhalten. Fällige Aufgaben stehen auf der Übersicht und als Zahl am Menüpunkt. Per Push kommt eine Nachricht beim Voralarm (z. B. 5 Tage vorher, um Material zu besorgen) und einmal, wenn die Aufgabe überfällig wird; danach erscheint sie in der täglichen Übersicht.

### Tagebuch
Einträge mit Zeitpunkt, Titel, Notiz, Kategorie (Beobachtung, Medikament, Nachwuchs, Neuzugang, Verlust, Pflanzen, Pflege, Sonstiges oder eine eigene) und Schlagworten. Bis zu 12 Fotos je Eintrag, auf dem Handy direkt mit der Kamera; der Server verkleinert sie und entfernt die Metadaten. Bei Medikamenten zusätzlich Mittel, Dosis und Dauer (ohne Erinnerung). Die Einträge erscheinen als Markierung im Temperaturverlauf und im Wasserwerte-Diagramm; der Knopf **Tagebuch** am Diagramm blendet sie aus und ein, ein Klick auf eine Markierung öffnet den Eintrag. Fotos liegen in der Datenbank und sind damit in jeder Sicherung enthalten. Schreiben dürfen User und Admin.

### Bestand
Reiter **Bestand** im Tagebuch. Jede Art (Gruppe) hat Name, optional den wissenschaftlichen Namen, Typ (Fisch, Wirbellose, Pflanze, Koralle, Sonstiges), Anzahl, Einsatzdatum, Notizen und ein Foto. Die Übersicht zeigt Kacheln, filterbar nach Typ, und eine Zusammenfassung wie „42 Fische, 9 Arten“. **Veränderungen** (Zugang, Nachwuchs, Abgang, Verlust, Gezählt) passen die Anzahl an und legen auf Wunsch einen Tagebucheintrag an, der auch als Markierung in den Diagrammen erscheint. Fällt die Anzahl auf 0, wandert die Art ins Archiv. Bei Fischen und Wirbellosen lassen sich **Einzeltiere** erfassen (Name, Geschlecht, Herkunft, Kaufpreis, Foto); sie zählen zur Gesamtzahl. Die Detailseite zeigt den Verlauf der Anzahl und alle Tagebucheinträge mit dem Schlagwort der Art. Ansehen dürfen alle, ändern User und Admin.

### Vorrat
Artikel mit Bestand, Einheit und Packungsgröße. Verbrauch von Hand, **pro Fütterung** (wird bei jedem Start der Fütterung abgebucht, auch wenn ioBroker sie startet) als **feste Gabe** (z. B. täglich 5 ml Dünger) oder **beim Wasserwechsel** (Salz und Aufbereiter: fest je Liter oder die Menge aus dem Salzrechner; beim Eintragen des Wasserwechsels vorgeschlagen und änderbar, Löschen bucht zurück). Die App zeigt die Reichweite in Tagen und meldet per Push, in der Übersicht und auf der Einkaufsliste, wenn der Mindestbestand erreicht ist, der Vorrat nur noch für die eingestellten Tage reicht oder die Haltbarkeit abläuft. „Nachfüllen“ schlägt die Packungsgröße vor. Viewer sehen den Vorrat nur.

### Szenen
Szenen wie „Wartung“ oder „Nacht“ schalten mehrere Geräte mit einem Tipp oben auf der Seite **Steuerung**: Geräte an oder aus, Pumpe auf einen Wert, Wasserwechsel-Modus starten oder beenden, Fütterung starten. Optional mit Dauer (z. B. „Wartung“ 30 Minuten): danach kommt der vorherige Zustand zurück, „Beenden“ geht jederzeit. Szenen lassen sich auch automatisch zu festen Zeiten oder nach Sonnenauf-/untergang auslösen. Den Heizstab der Temperaturregelung kann eine Szene nur ausschalten, die Sicherheitsabschaltung hat immer Vorrang. Das Schaltprotokoll zeigt Szene und Benutzer. Anlegen und auslösen dürfen User und Admin.

### Urlaubsmodus
Unter **Steuerung → Urlaub** einen Zeitraum mit optionaler Notiz eintragen; der Modus beginnt und endet automatisch. Vorher prüft die App, ob das Futter im Vorrat bis zum Ende reicht, und warnt sonst. Während des Urlaubs kommt täglich zur eingestellten Zeit (Standard 19:00) ein kurzer Statusbericht per Push (Temperatur min/max, Fütterungen, Pumpe und Geräte, Zahl der Alarme) an die Geräte der Person, die den Urlaub eingetragen hat (ohne deren Push-Abo an die Admins). Alarme kommen wie gewohnt an alle, Verbindungsalarme schneller und Wiederholungen öfter. Wasserwechsel-, Mess- und Wartungserinnerungen ruhen und kommen danach gesammelt. Nach dem Urlaub gibt es eine Zusammenfassung als Push und als Seite (Temperaturverlauf, Tagesberichte, Fütterungen, Alarme, Strom, verbrauchter Vorrat). Eintragen dürfen User und Admin.

### CSV-Export
Auf den Seiten Verlauf, Wasserwerte, Wasserwechsel, Protokoll, Kosten, Wartung und Vorrat lädt der Knopf **CSV** die Daten als Datei herunter, gesammelt auch unter **Einstellungen → Daten exportieren**. Mit deutscher Oberfläche: Semikolon als Trenner, Dezimalkomma, Datum `TT.MM.JJJJ`, UTF-8 mit BOM, also per Doppelklick richtig in Excel. Mit englischer Oberfläche: Komma und Dezimalpunkt. Zeiten in Ortszeit (`app.timezone`). Exportieren darf jede Rolle, die die Daten auch ansehen darf (Viewer, User, Admin, Gastzugang).

### Preise und Kosten
Feste Preise (Strom €/kWh, Wasser und Abwasser €/m³) stehen in den Einstellungen. Optional liefert ioBroker über Datenpunkte den aktuellen Preis (z. B. dynamischer Strompreis). Die App schreibt jede Änderung mit und bewertet Strom stundengenau und Wasserwechsel mit dem Preis zum Zeitpunkt des Wechsels. Dynamische Preise gelten erst ab dem Zeitpunkt, ab dem die App sie mitschreibt; davor und bei Ausfall gilt der feste Preis. Ohne dynamische Preise gilt der eingestellte Preis auch rückwirkend. Nicht enthalten: Salz, Aufbereiter und andere Betriebskosten.

### Temperatureinheit
Unter Einstellungen > Allgemein lässt sich zwischen °C und °F wählen. Anzeige, Eingaben, Push-Nachrichten und CSV-Export folgen der Auswahl, gespeichert wird weiter in °C (der Sensor muss °C liefern).

### Heizstab nach Temperatur regeln (optional, ab 2.9.0)
Unter Einstellungen > Temperatur & Heizstab-Schutz > Heizungsregelung ein Gerät als Heizstab wählen. Die App schaltet es dann nach der Solltemperatur unter Grenzwerte (dieselbe wie die Linie im Diagramm) mit Schaltabstand (z. B. 25,5 ± 0,2 °C), mit Mindestlaufzeit und Mindestpause; das Gerät ist von Zeitplänen ausgenommen. Fehlen Messwerte, bleibt der Heizstab aus; läuft er zu lange am Stück (Standard 2 Std., nach einem Wasserwechsel 12 Std. lang bis 8 Std.), wird er abgeschaltet und gesperrt. Beides meldet ein Push-Alarm. Von Hand schalten pausiert die Regelung 30 Minuten, während des Wasserwechsel-Modus greift sie nicht ein. Die Sicherheitsabschaltung unten gilt dann automatisch diesem Gerät. Den Thermostat am Heizstab selbst etwas über Soll stehen lassen, als zweite Absicherung. Sperre und Pause überstehen ab 2.17.0 einen Neustart der App.

**Ersatzquelle für die Temperatur (ab 2.17.0):** Unter Temperatur & Heizstab-Schutz → Ersatzquelle ioBroker den Datenpunkt des Temperatursensors eintragen. Liefert die InfluxDB keinen aktuellen Wert (Ausfall oder älter als 5 Minuten), liest die App die Temperatur direkt dort. Heizungsregelung, Sicherheitsabschaltung, Temperaturalarme und die Übersicht arbeiten dann weiter, nur Verlauf und Statistik fehlen solange.

### Failsafe für den Heizstab (optional, standardmäßig aus)
Ist `failsafe.enabled: true`, schaltet die App den Heizstab ab `max_temp` aus und sperrt ihn (auch gegen Zeitpläne und Schalten von außen), bis die Temperatur unter `release_temp` fällt; optional auch bei fehlenden Messwerten (`off_if_no_data_min`). **Das ersetzt keinen Schutz in Hardware** (Thermostat, Shelly-Schutzfunktion, ioBroker-Skript); es läuft nur, solange App, InfluxDB und ioBroker laufen. Einmal gezielt testen, indem `max_temp` knapp unter die aktuelle Temperatur gesetzt wird.

## Benachrichtigungen (Browser-Push)

Unter Einstellungen > Benachrichtigungen pro Gerät aktivieren und wählen, was gemeldet wird: Temperatur, Sicherheitsabschaltung, auffällige Wasserwerte, tägliche Übersicht und Wartung, Vorrat knapp oder abgelaufen, vergessener Wasserwechsel-Modus, ioBroker/InfluxDB nicht erreichbar und die App selbst (Hintergrundaufgabe hängt, automatische Sicherung fehlgeschlagen). Anhaltende Störungen werden nach `repeat_hours` wiederholt, ist ein Alarm vorbei, kommt eine Entwarnung (abschaltbar). Temperaturalarme nutzen die Grenzwerte unter Temperatur & Heizstab-Schutz mit einer Hysterese (`hysteresis_c`), Verbindungsalarme kommen nach `connection_after_min` Minuten. Trage als Absender deine E-Mail-Adresse ein (manche Push-Dienste verlangen sie).

- **Push und die Offline-Hülle der PWA funktionieren nur über HTTPS** (oder `localhost`). Im Heimnetz über `http://<LXC-IP>:8081` sind sie nicht möglich, die App läuft aber normal.
- **iPhone/iPad:** iOS 16.4 oder neuer; die App zuerst über „Zum Home-Bildschirm“ installieren und von dort öffnen.
- Die Push-Schlüssel entstehen beim ersten Aufruf und liegen in der Datenbank. Wird die Datenbank gelöscht, Push auf den Geräten neu aktivieren.
- Push läuft über den Dienst des Browsers: Google (Chrome, Edge, Android), Mozilla (Firefox), Apple (Safari, iPhone) und Microsoft (Windows). Andere Adressen nimmt der Server nicht an.
- Erreicht ein Alarm kein einziges Gerät (z. B. Internet weg), versucht die App es alle 5 Minuten erneut, bis er zugestellt ist.

### Lebenszeichen: Ausfall der App bemerken (ab 2.17.0)
Alle Alarme kommen aus der App. Fällt sie selbst aus (abgestürzt, hängt, LXC aus), meldet sie nichts mehr. Dafür gibt es unter Einstellungen → System → Lebenszeichen nach außen:

- **Adresse:** Die App ruft sie jede Minute auf, solange alle Hintergrundaufgaben laufen. Passt zu [healthchecks.io](https://healthchecks.io) (Ping-URL eintragen) und zu Uptime Kuma (Monitor-Typ „Push“, die angezeigte Push-URL eintragen). Bleiben die Aufrufe aus, meldet der Wächter das per E-Mail, Telegram usw. Der Wächter sollte nicht im selben LXC laufen.
- **ioBroker-Datenpunkt:** Alternativ schreibt die App die aktuelle Zeit (ms) in einen Datenpunkt, z. B. `0_userdata.0.aquarium.lebenszeichen` (vorher in ioBroker als Zahl anlegen). Ein ioBroker-Skript kann melden, wenn er sich länger nicht ändert.

Unter Einstellungen → System steht außerdem, wann jede Hintergrundaufgabe zuletzt lief. `GET /api/health` antwortet mit 503, sobald eine hängt (der Docker-Container gilt dann als „unhealthy“), und die App schickt dazu eine Push-Nachricht, solange sie noch senden kann.

### HTTPS einrichten
Am einfachsten mit einem Reverse Proxy im selben LXC, z. B. Caddy:
```
aquarium.heim.lan {
    tls internal
    reverse_proxy 127.0.0.1:8081
}
```
Das Wurzelzertifikat von Caddy muss auf den Geräten als vertrauenswürdig installiert werden; der Name muss im Heimnetz auflösen (Router-DNS oder Pi-hole). Alternativ ein Let's-Encrypt-Zertifikat über eine eigene Domain, etwa mit Nginx Proxy Manager. (Nicht Teil der App.)

**Login-Sperre hinter dem Proxy:** Läuft der Proxy im selben LXC (wie oben), ist nichts zu tun. Läuft er auf einem anderen Rechner oder LXC, dessen IP in `config.yaml` eintragen, sonst sieht die App alle Geräte als eines und sperrt bei Fehlversuchen alle gemeinsam:
```yaml
auth:
  trusted_proxies: ["192.168.1.5"]   # IP des Proxys, auch Netze wie "10.0.0.0/24"
```
Danach `systemctl restart aquarium`. Nur Proxys eintragen, die `X-Forwarded-For` selbst setzen (Caddy, Nginx Proxy Manager und Traefik tun das).

## Als App installieren
iPhone/iPad (Safari): Teilen > „Zum Home-Bildschirm“. Android (Chrome): Menü > „App installieren“. Die App startet dann ohne Browserleiste.

Am Handy stehen unten Übersicht, Steuerung, Wasser und Verlauf, alle anderen Seiten (auch Einstellungen, Wartung, Vorrat, Tagebuch und Protokoll) unter **Mehr**. Die Zahl an „Mehr“ zählt überfällige Wartung und knappen Vorrat zusammen. Liegt die App im Hintergrund, fragt sie den Server nicht ab; beim Zurückholen aktualisiert sie sich sofort.

**iPhone zeigt nur einen Buchstaben statt des Icons?** Das passiert, wenn die App vor Version 2.14.1 hinzugefügt wurde
oder Safari noch alte Daten hat. Nach dem Update: App vom Home-Bildschirm löschen, unter Einstellungen → Apps → Safari →
Erweitert → Websitedaten die Adresse der App (z. B. `aquarium.heim.lan` oder die IP) löschen und die App über
„Zum Home-Bildschirm“ neu hinzufügen.

## Sprachen
Der Knopf „DE/EN“ in der Menüleiste (auf dem Handy oben rechts) wechselt die Sprache; die Wahl wird im Browser gemerkt, beim ersten Start gilt die Browsersprache. Die App meldet sie auch dem Server, damit Fehlermeldungen, Hinweise und Push-Nachrichten dieselbe Sprache nutzen. Namen, die du selbst vergibst (Geräte, Parameter, Zeitpläne, Wartungsaufgaben), werden nicht übersetzt.

**Weitere Sprache hinzufügen** (z. B. Französisch):
1. Frontend: `frontend/src/app/i18n/en.ts` nach `fr.ts` kopieren und die Werte übersetzen (Schlüssel und Platzhalter wie `{p0}` oder `{n, plural, one {…} other {…}}` unverändert lassen). In `i18n/index.ts` importieren und in `LANGUAGES` und `DICTIONARIES` eintragen. Fehlende Schlüssel fallen auf Deutsch zurück.
2. Backend: `backend/app/locales/en.py` nach `fr.py` kopieren und übersetzen (Schlüssel sind die deutschen Originaltexte). Die Datei wird automatisch gefunden.
3. Frontend neu bauen und den Dienst neu starten.

Neue Texte im Code: Frontend `tr('bereich.schluessel')` im Template bzw. `tl('…')` in TypeScript, Backend `_("Deutscher Text")`.

## Frontend neu bauen
Erledigt `sudo bash deploy/deploy.sh` automatisch. Von Hand (Node.js 22.22+ oder 24.15+): `scripts/build_frontend.sh`, danach `sudo bash deploy/install.sh`.

## Tests

Die Tests laufen automatisch per GitHub Action bei jedem Push und Pull Request. Lokal:

```bash
# Backend (pytest, ohne InfluxDB/ioBroker – nutzt den Demo-Modus)
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && .venv/bin/python -m pytest

# Frontend (Vitest über die Angular CLI)
cd frontend && npm ci && npx ng test --watch=false
```

## Release

Änderungen stehen in `CHANGELOG.md`. Die Versionsnummer steht in `CHANGELOG.md`, `frontend/package.json` und `backend/app/__init__.py` (ein Test prüft den Gleichstand). Ein neues Release entsteht durch einen Tag `vX.Y.Z` auf `master`: Die Action
„Release“ führt die Tests aus, baut das Frontend und hängt `aquarium-app-vX.Y.Z.zip` (inkl. `frontend/dist`, direkt mit
`deploy/deploy.sh` installierbar) an das GitHub-Release. Außerdem baut sie das Docker-Image für amd64 und arm64 und
veröffentlicht es als `ghcr.io/thorstenboettler/aquarium_manager` mit den Tags `X.Y.Z`, `X.Y` und `latest`
(Workflow „Docker“, der bei Pull Requests mit geänderten Docker-Dateien das Image nur probeweise baut).

## Fehlersuche

Log: `journalctl -u aquarium -f` (Docker: `docker compose logs -f`) · API-Dokumentation: `http://<LXC-IP>:8081/api/docs`

| Meldung in der App | Ursache |
|---|---|
| „InfluxDB nicht erreichbar“ | URL, Token oder Netzwerk prüfen |
| „Keine Temperaturdaten gefunden“ | Bucket, Measurement, Field oder Tags der Temperatur stimmen nicht |
| „Messwert ist X Minuten alt“ | Sensor oder ioBroker-Logging liefert nichts mehr |
| „ioBroker ist nicht erreichbar“ | URL/Port, Adapter läuft, Zugangsdaten. Solange gelten alle Gerätezustände als unbekannt |
| „InfluxDB liefert keine aktuellen Werte. Die Temperatur kommt solange direkt aus ioBroker …“ | InfluxDB weg oder das Logging des Sensors steht; die Ersatzquelle springt ein |
| Push „Hintergrundaufgabe hängt“ | Ein Takt der App läuft nicht mehr (Einstellungen → System zeigt welcher). App neu starten, Log prüfen |
| Push „Automatische Sicherung fehlgeschlagen“ | Platte voll, Rechte, oder der Zielordner (NAS) ist nicht eingehängt. Meldung steht unter Einstellungen → Sicherung |
| „Einige gespeicherte Einstellungen sind ungültig …“ (Einstellungen) | Ein in der App gespeicherter Abschnitt passt nicht mehr (z. B. nach einem Update mit strengeren Grenzen) und gilt deshalb nicht, die übrigen schon. Abschnitt prüfen und neu speichern oder zurücksetzen |
| „Unbekannter Push-Dienst“ | Der Browser nutzt einen Push-Dienst, den die App nicht kennt |
| „Schaltprotokoll kann nicht gespeichert werden“ | Bucket `aquarium` fehlt oder der Token hat kein Schreibrecht |
| Stromverbrauch um Faktor 1000 falsch | `unit` (`Wh`/`kWh`) beim Energiezähler stimmt nicht |
| Push-Schalter nicht verfügbar | Seite läuft über HTTP statt HTTPS |
| Docker: InfluxDB/ioBroker nicht erreichbar | In `config.yaml` steht `localhost` statt der echten IP |

## Projektstruktur

```
backend/    FastAPI (tests/: pytest; app/: config, auth, controls, schedules, pump_plan, power, costs, water, salt, push, notifier, api_*.py, i18n.py, locales/)
frontend/   Angular (src/app/: core, ui, pages, i18n; Tests: *.spec.ts)
config/     config.example.yaml, aquarium.env.example
docs/       DOKUMENTATION.md
deploy/     aquarium.service, deploy.sh (Komplettinstallation), install.sh (Backend + Dienst)
docker/     entrypoint.sh (Start im Container); Dockerfile und docker-compose.yml im Hauptordner
scripts/    build_frontend.sh, reset_password.sh
```
