# Aquarium-App – Dokumentation

Technische Dokumentation der Anwendung: Funktionen, Architektur, Datenhaltung, Module und Schnittstellen. Installation und Update stehen in der [README](../README.md), Einrichtung, Betrieb und Fehlersuche in [EINRICHTUNG.md](EINRICHTUNG.md), die Bedienung in der [Anleitung](ANLEITUNG.md) und was bei welcher Push-Nachricht zu tun ist in [ALARME.md](ALARME.md).

## Inhalt

1. [Überblick](#1-überblick)
2. [Funktionen](#2-funktionen)
3. [Architektur](#3-architektur)
4. [Datenhaltung](#4-datenhaltung)
5. [Konfiguration](#5-konfiguration)
6. [Backend-Module](#6-backend-module)
7. [REST-API](#7-rest-api)
8. [Frontend](#8-frontend)
9. [Mehrsprachigkeit](#9-mehrsprachigkeit)
10. [Sicherheit](#10-sicherheit)
11. [Demo-Modus](#11-demo-modus)
12. [Erweitern](#12-erweitern)

---

## 1. Überblick

Die Aquarium-App überwacht und steuert ein Aquarium im Heimnetz. Sie liest Messwerte aus einer **InfluxDB v2**, schaltet Geräte (Shelly-Steckdosen, Strömungspumpe, Fütterung) über die **REST-API von ioBroker** und bietet dazu Zeitpläne, Verbrauchs- und Kostenauswertung, Wasserwerte, Wartungsintervalle und Push-Benachrichtigungen. Die Oberfläche ist eine als PWA installierbare Single-Page-App (Deutsch und Englisch).

**Grundprinzipien**

- **Ein Prozess, keine Zusatzdienste.** Ein uvicorn-Prozess liefert API und Frontend aus und führt alle Hintergrundaufgaben als asyncio-Tasks aus.
- **ioBroker bleibt die Schaltzentrale.** Die App schreibt nur Datenpunkte (Schalter, Pumpe, Trigger) und liest Zustände. Messreihen kommen aus der InfluxDB, in die ioBroker sie bereits schreibt.
- **Zwei Speicher mit klarer Aufgabe.** SQLite hält Stammdaten (Zeitpläne, Parameter, Wartung, Einstellungen), die InfluxDB hält Zeitreihen (Messwerte, Schaltprotokoll, Preisverlauf).
- **Konfiguration in Schichten.** `config.yaml` als Grundlage, Überschreibungen aus der Einstellungsseite in der Datenbank, Geheimnisse nur in Umgebungsvariablen.
- **Fehlertolerant.** Fällt InfluxDB oder ioBroker aus, bleibt die App erreichbar und meldet das; Zeitpläne stellen den Soll-Zustand nach Rückkehr wieder her.

**Technik**

| Schicht | Technik |
|---|---|
| Backend | Python 3.11+, FastAPI, uvicorn, Pydantic v2 |
| Datenbank | SQLite über SQLAlchemy 2, Migrationen mit Alembic |
| Zeitreihen | InfluxDB v2 (`influxdb-client`, Flux) |
| Geräte | ioBroker REST-API (`httpx`, Port 8093) |
| Zeitpläne | `astral` (Sonnenauf-/-untergang), `zoneinfo` |
| Push | `pywebpush` (Web Push mit VAPID) |
| Frontend | Angular (Standalone-Komponenten, Signals), ECharts, PWA mit Service Worker |
| Betrieb | systemd, Debian-LXC, oder Docker-Image |

---

## 2. Funktionen

### 2.1 Übersicht (Dashboard)
- **Wassertemperatur** als Gauge mit Sollbereich und Zielwert, Trend (steigend/fallend/stabil), Tief/Mittel/Hoch der letzten 24 Stunden und 24-Stunden-Verlauf.
- **Status** der Temperatur: *ok* im Bereich, *Warnung* knapp außerhalb (bis `warn_margin`), *Alarm* darüber hinaus; zusätzlich eine Warnung bei veraltetem Messwert.
- **Aktueller Stromverbrauch** aller Geräte, **fällige Aufgaben** (Messungen, Wasserwechsel, Wartung), Hinweise zu Wasserwerten außerhalb des Sollbereichs, Geräte-Schalter.
- **Strömungspumpe über den SmartDrift-Adapter** (ab 2.30.2): ist die Pumpe nicht verbunden, die Adapter-Instanz in ioBroker nicht vorhanden oder meldet die Pumpe Fehler, steht oben dieselbe rote Meldung wie in der Steuerung mit Link dorthin (`pumpAlerts` in `core/pump.ts`, aus `GET /api/controls`, alle 5 s). Ist ioBroker selbst nicht erreichbar, bleibt es beim Hinweis in der Gerätekarte.

### 2.2 Verlauf
Temperaturverlauf für 6 Std., 24 Std., 7, 30 und 90 Tage oder einen frei wählbaren Zeitraum (maximal 366 Tage). Die Auflösung wird automatisch gewählt (Ziel: etwa 360 Punkte, gerundet auf feste Fensterbreiten von 1 Min. bis 1 Tag).

**Alarme im Diagramm** (ab 2.26.0): Knopf „Alarme“ (`localStorage` `aq.alarmMarkers`, Standard an). Jeder Abschnitt aus der Alarm-Historie (siehe 6.12) wird ein Band über die volle Höhe (`markArea`, auf den Bereich der Kurve begrenzt) mit kräftigem Streifen am oberen Rand: Temperatur rot (`--alarm-band` für Stufe 1, `--alarm-band-strong` für Stufe 2), Störungen grau (`--fault-band`). Tooltip mit Name, Zeitraum, tiefstem bzw. höchstem Wert und ggf. „unterbrochen: Wasserwechsel“; Legende zählt Alarme und Störungen (Stufenwechsel zählen nicht neu). Daten: `GET /api/alarms/markers?start&end`. Helfer in `core/alarm-markers.ts`. Nur im Temperaturverlauf.

### 2.3 Steuerung
- **Geräte** ein-/ausschalten, optional mit Sicherheitsabfrage beim Ausschalten (`confirm_off`).
- **Strömungspumpe** stufenlos 0–100 % (begrenzt durch `speed_min`/`speed_max`). Ansteuerung `pump.interface`: `analog` (ein Datenpunkt `speed_id`, z. B. Shelly mit 0–10-V-Ausgang) oder `smartdrift` (direkt über den ioBroker-Adapter aquamedic-smartdrift, Instanz `smartdrift_instance`, siehe 6.4c). Bei `smartdrift` zusätzlich Strömungsmodus (Classic, Sine, Random, Constant), Frequenz 5–100 % und ein Knopf für das Spülprogramm des Adapters (ab 2.30.0).
- **Fütterung** starten und abbrechen, mit Restzeit-Anzeige. Den Ablauf (Aktiv-Status, Restzeit, Ende) führt entweder ein ioBroker-Skript (die App setzt den Trigger und liest den Status) oder mit `feeding.managed` die App selbst (Dauer `duration_min`, siehe 6.4b).
- **Wasserwechsel-Modus** an-/ausschalten (Trigger-Datenpunkt in ioBroker, kein Timer; mit `waterchange.managed` setzt die App auch den Status selbst).
- **Geräte bei Wasserwechsel und Fütterung:** Je Gerät „Beim Wasserwechsel ausschalten“ (`off_waterchange`) und „Beim Füttern ausschalten“ (`off_feeding`), für die Pumpe eine feste Drehzahl (`waterchange_percent`, `feeding_percent`). Die App schaltet beim Start des Modus (egal ob App, Szene oder ioBroker) und stellt danach den vorherigen Zustand bzw. den Zeitplan her, siehe 6.4a.
- **Szenen** oben auf der Seite, siehe 2.3a.

### 2.3a Szenen
- Eine Szene hat Name, Symbol und eine Liste von Aktionen: Gerät an/aus, Pumpe auf %, Wasserwechsel-Modus starten/beenden, Fütterung starten. Jedes Ziel höchstens einmal. Angelegt und geändert unter `/szenen` (Link auf der Steuerungsseite), ausgelöst per Tipp auf der Steuerungsseite. Schaltet eine Szene ein Gerät mit `confirm_off` aus, fragt die Kachel vorher nach.
- **Ohne Dauer** wirkt eine Szene wie Schalten von Hand: Zeitpläne und Pumpenplan gelten erst ab ihrem nächsten Schaltpunkt wieder.
- **Mit Dauer** (1–1440 Min.) merkt sich die Szene die vorherigen Zustände (`scenes.run_restore`) und stellt sie nach Ablauf oder bei „Beenden“ wieder her. Ziele, die zwischendurch anders geschaltet wurden, bleiben so. Solange sie läuft, lassen Zeitpläne und Pumpenplan ihre Geräte in Ruhe; danach stellen sie den Sollzustand sofort wieder her (statt des gemerkten Werts). Startet eine zweite Szene mit Dauer auf denselben Geräten, übernimmt sie den gemerkten Ausgangszustand. Laufende Szenen überstehen einen Neustart.
- **Automatisch auslösen:** bis zu 6 Zeiten je Szene (Uhrzeit oder Sonnenauf-/untergang mit Versatz, Wochentage). Der Takt des Zeitplans (`scheduler.interval_s`) prüft sie; nach einem Neustart werden verpasste Zeiten nicht nachgeholt. Die Zeitpläne-Seite zeigt die Szenen mit ihren Zeiten.
- **Sicherheit:** Den Heizstab der Temperaturregelung kann eine Szene nur ausschalten; die Regelung pausiert dann bis zum Ende der Szene (ohne Dauer: `heating.manual_pause_min`) und übernimmt danach wieder. Die Sicherheitsabschaltung hat immer Vorrang: Einschalten des gesperrten Geräts schlägt fehl, die übrigen Aktionen laufen trotzdem.
- **Protokoll:** Quelle `szene` mit Szenenname (Tag `scene` in InfluxDB) und Benutzer; das Zurückstellen erscheint als „Name (Ende)“.
- **Rechte:** Ansehen alle, auslösen, beenden, anlegen und ändern User und Admin. Im Demo-Modus gibt es Beispielszenen (Wartung, Nacht, Fotografieren, Urlaub). Der Urlaubsmodus bleibt eine eigene Funktion; die Szene „Urlaub“ ist nur ein Beispiel.

### 2.4 Zeitpläne
- **Gerätezeitpläne:** mehrere Zeitpläne je Gerät, Wochentage, mehrere Zeitfenster je Plan, Fenster über Mitternacht. Ein- und Ausschaltzeit sind wahlweise feste Uhrzeiten oder **Sonnenaufgang/-untergang mit Versatz** (Minuten).
- **Intervall:** Ein Zeitfenster kann statt „durchgehend an“ auch im Intervall schalten, z. B. alle 3 Stunden für 15 Minuten. Das Fenster begrenzt die Zeit (z. B. nur 8–20 Uhr, auch mit Sonnenzeiten); gleiche Von- und Bis-Uhrzeit heißt „ganzer Tag“. Die Einschaltphasen beginnen am Fensteranfang und wiederholen sich im angegebenen Abstand (5 Minuten bis 24 Stunden); die letzte endet spätestens mit dem Fenster. Die Einschaltdauer muss kürzer als der Abstand sein. Geschaltet wird im Takt des Zeitplans (`scheduler.interval_s`, Standard 30 s), Schaltpunkte können sich also um bis zu diesen Takt verschieben.
- **Pumpenplan:** Schritte aus Uhrzeit und Prozent; ein Wert gilt ab seiner Uhrzeit bis zum nächsten Schritt, auch über Mitternacht und über Tage hinweg. Pro Wochentag ist nur ein aktiver Plan zulässig; höchstens 24 Schritte je Plan, jede Uhrzeit nur einmal, Prozentwerte innerhalb von `speed_min`–`speed_max`.
- **Zeitplan der SmartDrift** (ab 2.31.0, nur bei `pump.interface: smartdrift`): Umschalter „Zeitplan von: App | Pumpe“ über dem Pumpenplan (DB-Setting `pump_schedule_source`, Standard `app`, gilt sofort). Bei **Pumpe** fährt die SmartDrift ihren eigenen Zeitplan (`control.timer`) mit Modus, Strömung und Frequenz, die App-Pumpenpläne ruhen. Die App zeigt ihn als Tageskurve und als Schritte „ab Uhrzeit gilt …“ und schreibt ihn auf Wunsch neu (ein Plan für alle Tage, höchstens 24 Schritte bzw. 48 Einträge in der Pumpe, lückenlos, siehe 6.4c). Übersteuern von Hand gilt bis zum nächsten Eintrag des Pumpen-Zeitplans; „Zurück zum Zeitplan“ in der Steuerung schaltet ihn sofort wieder ein.
- **Übersteuern:** Manuelles Schalten (in der App, optional auch von außen) übersteuert den Plan bis zum nächsten Schaltpunkt.

### 2.5 Schaltprotokoll
Zeitleiste und Ereignisliste je Gerät mit Quelle (*App*, *Zeitplan*, *Extern*, *Sicherheit*, *ioBroker-Log*, *unbekannt*), Laufzeiten je Tag in Stunden. Lücken (App war nicht aktiv) werden aus dem ioBroker-Log in der InfluxDB nachgetragen.

### 2.6 Strom und Kosten
- Aktuelle Leistung je Gerät, Verbrauch heute/gestern/7 Tage/Monat, Monatsprognose, Tagesverlauf der letzten 30 Tage.
- Kosten für Strom und Wasser pro Zeitraum und Monat, mit festen oder dynamischen Preisen (siehe 6.10).

### 2.7 Wasserwerte und Wasserwechsel
- **Parameter** (pH, GH, KH, Ammonium, Nitrit, Nitrat, Leitwert, Phosphat und eigene) mit Einheit, Nachkommastellen, Zielwert, Sollbereich und Erinnerungsintervall.
- **Messwerte** erfassen, korrigieren, löschen (in der App-Datenbank, Kopie in der InfluxDB, siehe 6.11); Verläufe über 30 Tage bis alle Daten; Ampel (ok/warn/alarm); Mini-Verlauf und Trendpfeil je Parameter, Trendlinie mit Prognose bis zur Grenze (`trend()` in `water.py`).
- **LabCom-Cloud** als wählbare zweite Quelle: letzter Messwert je zugeordnetem Parameter, Grenzwerte aus LabCom oder eigene (siehe 6.11a).
- **Wasserwechsel** mit Menge in Litern oder Prozent, Notiz, Kosten; Erinnerungsintervall.
- **Wasserwechsel in Diagrammen** (ab 2.25.0): Knopf „Wasserwechsel“ neben „Tagebuch“ (`localStorage` `aq.wcMarkers`, Standard an). Eingetragene Wechsel = durchgezogene Linie mit Tropfen (`markLine`-`id` `wc:<id>`, Klick öffnet `/wasser/wechsel?eintrag=<id>` mit hervorgehobenem Eintrag), im Temperaturverlauf zusätzlich die Zeiträume des Wasserwechsel-Modus als Band über die volle Höhe (`markArea`). Daten: `GET /api/water/markers?start&end[&periods=false]` liefert `changes` (aus `water_changes`), `periods` (Gerät `waterchange` im Schaltprotokoll über `events.build_intervals`, höchstens 400 Tage, läuft der Modus noch, endet der letzte Zeitraum jetzt; ohne erreichbares Protokoll leer) und `mode`. Helfer in `core/wc-markers.ts`; die Wasserwerte zeigen nur Linien ab der ersten Messung im Zeitraum. Die Übersicht zeigt keine Wasserwechsel.
- **Salzrechner** für KH und GH nach dem Wasserwechsel, mit einem oder zwei Salzen (siehe 6.11).

### 2.8 Wartung
Wiederkehrende Aufgaben (z. B. UV-C-Röhre tauschen, pH-Sonde kalibrieren) mit Intervall in Tagen, optionalem **Voralarm** und Notiz. „Erledigt“ startet das Intervall neu, der Verlauf bleibt erhalten.

### 2.8a Vorrat
Futter, Dünger & Zusätze und Sonstiges mit Bestand, Einheit, Packungsgröße, optionalem Mindestbestand, Warnschwelle in Tagen und Haltbarkeit. Verbrauch (`mode`): `manual` (nur Buchungen „Verbraucht“), `feeding` (`amount` je Fütterung; gebucht in `api_supplies.note_change`, das in `main.py` an `controls.on_change` hängt und bei jedem Wechsel der Fütterung auf „an“ auslöst, auch von außen) oder `dose` (`amount` alle `interval_days` Tage ab `next_dose`; `api_supplies.run` bucht jede Minute fällige Gaben, nach einer Pause bis zu 400 nachträglich). Reichweite = Bestand / Tagesverbrauch; bei `dose` aus der Einstellung, sonst aus den Buchungen `use`/`auto` der letzten 30 Tage (frühestens nach 2 Tagen). Zustand `ok`/`low`/`empty`, Haltbarkeit `soon` (≤ 14 Tage)/`expired`. Knappe Artikel liefert `/api/water/reminders` unter `supplies` (Übersicht, Menü-Zahl). Push: `Notifier.supplies_low` meldet einmal je Zustand (`supply_items.notified`), die tägliche Übersicht nennt „Nachkaufen: …“. Rechte: Lesen Viewer, Buchen und Pflegen User.
Zusätzlich `mode` `waterchange` (Art `salt` = Salze & Wasseraufbereitung): `amount` je Liter Wechselwasser oder, mit `salt_link` `salt`/`salt2`, die Menge aus dem Salzrechner (Gramm; Einheit `kg` wird umgerechnet, mit zwei Salzen die Kombination). `POST /api/water/changes` nimmt `supplies: [{id, amount}]` (Mengen in der Einheit des Artikels, die Oberfläche schlägt sie vor); fehlt die Liste, werden nur die Artikel „je Liter“ gebucht. Buchungen haben `kind` `wc` und `water_change_id`; Löschen des Wasserwechsels nimmt sie zurück (`api_supplies.revert_water_change`).

### 2.8b Urlaubsmodus
Tabelle `vacations`, Modul `api_vacation.py` (`/api/vacations`, Lesen Viewer, Schreiben User). Ein Urlaub ist aktiv, solange `start <= jetzt < end` (UTC). `food_check` vergleicht für Artikel mit `category` `food` oder `mode` `feeding` den Bestand mit Tagesverbrauch × verbleibende Tage (bis `end`); Tagesverbrauch aus `api_supplies.daily_rate`, ersatzweise `amount` × Fütterungen pro Tag (Schaltprotokoll, 14 Tage). `Notifier.tick` ruft jede Minute `api_vacation.tick`: Tagesbericht zur Zeit `notifications.vacation_report_time` (einmal je Tag, `last_report`; nur wenn der Urlaub zu dieser Zeit schon lief), nach dem Ende einmal Zusammenfassung (`finished`) und `catch_up_reminders` (gesammelte Erinnerungen an alle, danach `api_maintenance.mark_notified`, damit Wartung nicht doppelt kommt). Bericht und Zusammenfassung gehen per `push.send_all(user_id=…)` an den Anleger, ohne dessen Abo an die Admins. Während des Urlaubs: `connection_after_min` und `repeat_hours` höchstens `vacation_connection_after_min`/`vacation_repeat_hours`, `maintenance_due` stumm, tägliche Übersicht nur mit Vorrat; gesendete Alarme schreibt `record_alarm` in `vacations.alarms`. Seite `/urlaub/:id` zeigt `GET /api/vacations/{id}/summary`.

### 2.8c Tagebuch
Seite `/tagebuch`, Modul `api_journal.py` (`/api/journal`, Lesen Viewer, Schreiben User). Einträge mit `t` (ms), `title`, `text`, `category` (feste Schlüssel `observation`, `medication`, `offspring`, `new_animal`, `departure`, `loss`, `plants`, `maintenance`, `other` oder freier Text bis 40 Zeichen = eigene Kategorie), `tags` (Liste, ohne `#`, Dubletten ohne Groß/klein entfernt, höchstens 20 à 30 Zeichen) und nur bei `medication` `medication`, `dose`, `days`. `GET /api/journal` filtert nach `category`, `tag`, `q` (Titel, Text, Schlagworte, Mittel), `start`/`end` (ms), seitenweise (`limit`, `offset`) und liefert alle verwendeten Kategorien und Schlagworte mit Anzahl. `GET /api/journal/markers?start&end` liefert die schlanke Liste für die Diagramme.
Fotos: `POST /api/journal/{id}/photos` mit den Bilddaten als Body (kein Formular), höchstens 30 MB und 12 Fotos je Eintrag. `photos.py` (Pillow) dreht nach EXIF, wandelt in RGB (Transparenz auf Weiß), speichert JPEG mit langer Seite 1920 px (Qualität 82) und eine Vorschau mit 480 px, ohne Metadaten. Abruf `GET /api/journal/photos/{id}` (`?thumb=true` für die Vorschau); die Oberfläche lädt sie mit Anmeldung als Blob (`core/journal.ts`, `PhotoCache`). HEIC nur, wenn `pillow-heif` installiert ist (iPhones liefern beim Hochladen im Browser normalerweise JPEG).
Diagramme: `core/journal.ts` `markerSeries` baut eine leere Linienserie mit senkrechten `markLine`s (Farbe je Kategorie, Titel beim Überfahren, `id` = Eintrag); `ui/temp-chart.ts` und `ui/echart.ts` melden Klicks darauf, die Seiten öffnen `/tagebuch?eintrag=<id>`. Der Schalter `ui/marker-toggle.ts` gilt für alle Diagramme (`localStorage` `aq.journalMarkers`).

### 2.8d Bestand
Reiter **Bestand** im Tagebuch (`/tagebuch/bestand`, Detailseite `/tagebuch/bestand/<id>`), Modul `api_stock.py` (`/api/stock`, Lesen Viewer, Schreiben User). Eine **Gruppe** (Art) hat Name, wissenschaftlichen Namen, Typ (`fish`, `invertebrate`, `plant`, `coral`, `other`), Anzahl, Einsatzdatum, Notizen, ein Foto und ein **Schlagwort** (`tag`, Standard = Name). Das Schlagwort verbindet die Art mit dem Tagebuch: Die Detailseite zeigt alle Einträge mit diesem Schlagwort (ohne Groß/klein).
**Anzahl** = immer die Gesamtzahl. Sie ändert sich nur über **Veränderungen** (`start` beim Anlegen, `add`, `offspring`, `remove`, `loss`, `count` = gezählt, setzt die Anzahl). Nach jeder Änderung rechnet `recompute()` alle Veränderungen in zeitlicher Reihenfolge neu (`count_after` je Veränderung = Verlauf im Diagramm), lehnt Zwischenstände unter 0 ab und eine Anzahl unter der Zahl aktiver Einzeltiere. Bei 0 bekommt die Gruppe `archived` (Archiv), ein späterer Zugang holt sie zurück. Jede Veränderung kann einen Tagebucheintrag anlegen (Kategorie `new_animal`, `offspring`, `departure`, `loss` bzw. `observation`, Schlagwort der Gruppe, damit auch Markierung in den Diagrammen). Zurücknehmen (`DELETE …/events/<id>`) löscht diesen Eintrag mit und macht ein betroffenes Einzeltier wieder aktiv; der Einsatz lässt sich nicht zurücknehmen. Wird der Tagebucheintrag selbst gelöscht, bleibt die Veränderung (ohne Verweis).
**Einzeltiere** (nur Fische und Wirbellose): Name/Kennung, Einsatzdatum, Geschlecht, Herkunft (`dealer`, `bred`, `trade`), Kaufpreis, Notizen, Foto. Sie zählen zur Gesamtzahl; mit `added` erhöht das Anlegen die Anzahl um 1 (Zugang). Abgang oder Verlust mit `animal_id` setzt `gone`/`gone_kind` (Archiv des Tiers) und senkt die Anzahl um 1. Löschen eines Einzeltiers oder einer Gruppe ist für Fehleinträge gedacht (Tagebucheinträge bleiben).
Fotos: `PUT …/photo` bzw. `PUT …/animals/<id>/photo` mit den Bilddaten als Body, verarbeitet wie im Tagebuch (`photos.py`), Abruf `GET /api/stock/photos/<id>` (`?thumb=true`). Ersetzen legt eine neue Zeile an und löscht die alte. CSV: `/api/export/stock` (Gruppen mit ihren Einzeltieren, Preis, Wert und Steckbrief) und `/api/export/stock-events`.
**Steckbrief** (alles optional): einzeilig bis 200 Zeichen `habitat` (Herkunft), `water` (weitere Wasserwerte), `size` (Endgröße), `tank` (Aquariengröße); mehrzeilig bis 2000 Zeichen `breeding`, `behavior`, `keeping`, `diet`; Bereiche `temp_min`/`temp_max` (°C, 0–45, Oberfläche rechnet bei °F um) und `ph_min`/`ph_max` (0–14), „von“ nicht größer als „bis“. Dazu bis zu 20 **eigene Felder** (`extra`, JSON-Liste `{label, text}`, Bezeichnung bis 40 Zeichen; leere fallen weg, Text ohne Bezeichnung wird abgelehnt). `GET /api/stock/labels` liefert die schon benutzten Bezeichnungen als Vorschläge. Beim Ändern (`PUT`) gelten Preis und Steckbrief nur, wenn sie im Body stehen (`model_fields_set`), damit ein Gerät mit altem Formular sie nicht löscht. Die Liste liefert je Gruppe nur die Bereiche, die Detailseite zusätzlich `profile` und `extra`.
**Abgleich mit dem Becken:** `GET /api/stock/tank` liefert die aktuelle Temperatur (`temperature.current()`, wie die Übersicht) und den letzten pH-Wert (Parameter `ph` aus `water.get_store().latest()`), fehlende Werte als `null`. Die Oberfläche vergleicht sie mit den Bereichen (`core/stock.ts`: `fit`, `misfitText`): Warndreieck auf der Kachel, „passt“ bzw. „zu warm/zu kalt/zu hoch/zu niedrig“ im Steckbrief (`ui/stock-profile.ts`).
**Wert des Besatzes:** `price` = Preis pro Stück der Gruppe. `value_of()`: aktive Einzeltiere mit eigenem Kaufpreis zählen mit diesem, alle übrigen Tiere der Anzahl mit `price`; ohne `price` zählen nur die Einzeltiere, der Rest steht in `unpriced`. Archivierte Gruppen, abgegebene und verstorbene Tiere zählen nicht, Nachwuchs zählt zum Stückpreis. Die Liste summiert je Typ (`summary[kind].value`, `unpriced` = Zahl der Gruppen mit Tieren ohne Preis); die Übersicht zeigt die Summe passend zum Typ-Filter, sobald irgendwo ein Preis eingetragen ist.

### 2.9 Benachrichtigungen
Web-Push für Temperatur, Sicherheitsabschaltung, auffällige Wasserwerte, tägliche Übersicht fälliger Aufgaben, Wartung (Voralarm und überfällig), knappen oder ablaufenden Vorrat, vergessenen Wasserwechsel-Modus, Verbindungsstörungen und hängende Hintergrundaufgaben oder eine fehlgeschlagene automatische Sicherung (siehe 6.12), dazu Fehler und fehlende Verbindung der Strömungspumpe beim SmartDrift-Adapter (6.4c). Optional gehen ausgewählte Meldungen zusätzlich als WhatsApp-Nachricht über eine selbst betriebene OpenWA-Instanz an eine Nummer oder Gruppe (6.12a); was per WhatsApp kommt, wird getrennt von Push gewählt.

### 2.10 Einstellungen
Datenpunkte, Preise, Grenzwerte, Standort, Salze, Benachrichtigungen u. a. werden in der App bearbeitet (siehe 5.2). Zu Datenpunkten gibt es einen Verbindungstest. Unter „System“ steht die Version; passt die Oberfläche nicht zum Server (alter Frontend-Build), erscheint ein Hinweis. „System“ zeigt außerdem, wann jede Hintergrundaufgabe zuletzt lief, und enthält die Einstellungen für das Lebenszeichen (siehe 6.15). Konfiguration und System sehen nur Admins. Für alle sichtbar: „Konto“ (Rolle, Passwort ändern, Abmelden), „Benachrichtigungen“ (Push für dieses Gerät) und „Angemeldete Geräte“ (eigene Anmeldungen mit Browser/System, angemeldet seit, zuletzt aktiv; einzelne, alle anderen oder alle abmelden; Admins wahlweise die Geräte aller Benutzer).

### 2.10d Funktionen ein- und ausschalten
**Einstellungen → Funktionen** (nur Admin, Abschnitt `features`, sofort wirksam): `scenes`, `vacation`, `journal`, `stock`, `maintenance`, `supplies`, `export`, Standard alle `true`. `features.py` bündelt die Logik: `features.on(name)`, die Router-Abhängigkeit `features.require(name)` (404 „Diese Funktion ist ausgeschaltet.“, nach der Rollenprüfung) und `features.changed()` nach dem Speichern (Szenen aus: laufende Szenen per `scenes.stop` beenden; Urlaub aus: laufenden Urlaub mit `finished=True` ohne Zusammenfassung schließen, beim Einschalten ebenso für inzwischen beendete; Vorrat ein: `next_dose` überfälliger Gaben ohne Nachbuchen in die Zukunft schieben). Hintergrundaufgaben fragen den Schalter selbst ab (`scenes.tick`, `notifier`, `api_supplies.run/note_change`, `api_vacation`), damit auch ein Umschalten per `config.yaml` wirkt. Einzelne Exporte prüfen zusätzlich ihre Funktion (z. B. `/api/export/maintenance`). Die Oberfläche bekommt die Schalter über `GET /api/auth/status` (`features`), `Session.on()` blendet aus, `featureGuard` leitet direkte Links zur Übersicht um (Tagebuch aus, Bestand an: `/tagebuch` → `/tagebuch/bestand`, Menüpunkt „Bestand“). Daten werden nie gelöscht.

### 2.10a Benutzer und Rollen
Anmeldung mit Benutzername und Passwort (mind. 8 Zeichen). Rollen: **Viewer** (nur ansehen), **User** (zusätzlich schalten, Wasserwechsel, Zeitpläne, Pumpenplan, Wasserwerte und Wartung pflegen, Aufgaben abhaken, Messwerte eintragen), **Admin** (alles, auch Einstellungen, Neustart und Benutzerverwaltung). Der Server prüft die Rolle bei jeder Anfrage (`auth.guard`), die Oberfläche blendet nicht Erlaubtes aus. Unter Einstellungen → Benutzer legt der Admin Konten an, ändert Rollen, setzt Passwörter zurück, deaktiviert (sofort abgemeldet) oder löscht Konten (Sitzungen und Push-Abos weg, Name bleibt gesperrt, Protokolle zeigen den Namen mit „gelöscht“). Eigenes Konto und letzter aktiver Admin sind geschützt. Neue Konten und zurückgesetzte Passwörter müssen bei der nächsten Anmeldung geändert werden; bis dahin antwortet der Server mit 403 und `X-Auth-Reason: password_change_required`. Gastzugang (Standard aus) erlaubt Ansehen ohne Anmeldung mit Viewer-Rechten; die Oberfläche zeigt Gästen oben den Hinweis „Nicht angemeldet“ mit Link zur Anmeldung und an Stelle ausgeblendeter Knöpfe „Nur ansehen“ (`ui/view-only.ts`). Kennt der Server ein mitgeschicktes Token nicht (mehr), antwortet `/api/auth/status` mit Gast bzw. nicht angemeldet (kein 401); das Frontend löscht das Token dann und zeigt die Anmeldeseite mit Hinweis (`loadAuthStatus`, auch jede Minute und beim Zurückkommen in die App). Den Grund schreibt `auth._rejected` einmal pro Stunde und Token ins Journal („Anmeldung eines Geräts abgelehnt …“). Bei einer neuen Installation bzw. dem Update von 1.x legt die App das Konto `admin` mit einem zufälligen Passwort an (`db._ensure_admin`). Es steht in `initial_password` neben der Datenbank (Rechte 0600) und wird nach dem ersten Passwortwechsel gelöscht (`db.forget_initial_password`). Bei einer neuen Installation erzeugt `install.sh` die Datei schon vor dem ersten Start (`db.create_initial_password`) und zeigt das Passwort an; die App übernimmt eine vorhandene Datei. Im Demo-Modus und mit `:memory:` gilt `admin`/`aquarium`. Notfall: `bash scripts/reset_password.sh <name> [--admin]` (als root).

### 2.10b Sicherung und Hinweis auf neue Versionen
**Einstellungen → Sicherung** (nur Admin): Datenbank sichern, Sicherungen herunterladen, löschen und wiederherstellen (aus der Liste oder per Datei-Upload). Die Liste zeigt alle Dateien in `backups/` neben der Datenbank, also auch die automatischen Sicherungen „vor Migration“ (App-Start) und „vor Update“ (`install.sh`). Aufbewahrung: manuelle Sicherungen die letzten 10, automatische nach Tagen und Wochen (siehe unten), jede andere Art die letzten 5. Ablauf beim Wiederherstellen (`backup.py`): Datei prüfen (SQLite-Kopf, `PRAGMA quick_check`, Tabellen der App, Alembic-Revision bekannt – Sicherungen einer neueren Version werden abgelehnt), Kopie auf die neueste Revision migrieren, aktuellen Stand als `…-vor-wiederherstellung-…` sichern, Inhalt per SQLite-Backup-API in die laufende Datenbankdatei kopieren (Datei, Rechte und Volume bleiben), Standardwerte/Standard-Admin wie beim Start ergänzen, dann Neustart über systemd bzw. Docker. Nicht enthalten: `config.yaml`, `aquarium.env`, `secret_key` und die InfluxDB (Temperatur- und Stromverlauf, Schaltprotokoll, Preisverlauf). Wasserwerte stehen in der Datenbank und sind damit enthalten.

**Automatische Sicherung (Abschnitt `backup`):** `backup.run` prüft jede Minute; einmal am Tag ab `backup.time` (Standard 03:30, lokale Zeit) legt `create_auto()` `aquarium-automatisch-<Zeit>.db` an (SQLite-Backup-API wie die manuelle Sicherung). War der Dienst zur Uhrzeit aus, holt er die Sicherung am selben Tag nach. `prune_auto()` behält je Tag die letzte für die letzten `keep_days` Tage (Standard 7) und dazu je Kalenderwoche die letzte für `keep_weeks` Wochen (Standard 4); die Zeit kommt aus dem Dateinamen. Mit `copy_to` (absoluter Pfad, z. B. eingehängte NAS-Freigabe) wird die Datei zusätzlich dorthin kopiert (erst als `.…tmp`, dann umbenannt) und dort genauso ausgedünnt. Fehlt der Ordner oder schlägt die Kopie fehl, bleibt die lokale Sicherung, der Fehler steht unter Einstellungen → Sicherung, geht als Push (Kategorie `system`) und der nächste Versuch folgt nach einer Stunde. Zustand in `settings`: `backup_auto_last` (Datum der letzten erfolgreichen Sicherung) und `backup_auto_status` (JSON mit Zeit, Name, Ziel, Fehler). Im Demo-Modus gibt es keine automatische Sicherung.

**Hinweis auf neue Versionen** (`updates.py`): Der Server fragt `GET /repos/<updates.repo>/releases/latest` bei GitHub ab, höchstens alle `updates.interval_h` Stunden (Fehler: nach 1 Stunde), und vergleicht `tag_name` mit der eigenen Version. Nur Admins sehen den Hinweis (Banner oben, pro Version ausblendbar, und Einstellungen → System mit Update-Anleitung). Privates Repository ohne Token: GitHub antwortet 404, die App zeigt unter System „nicht abrufbar“ mit Hinweis auf `AQUARIUM_GITHUB_TOKEN` (fein granuliertes Token, nur Lesezugriff) und sonst nichts. Abschaltbar mit `updates.enabled`.

### 2.10c CSV-Export
`api_export.py` liefert unter `/api/export/…` CSV-Dateien (`Content-Disposition: attachment`), gebaut mit `export.Table`: Sprache aus `X-Lang` (Deutsch: `;`, Dezimalkomma, `TT.MM.JJJJ HH:MM:SS`; Englisch: `,`, Punkt, ISO-Datum), immer UTF-8 mit BOM und `\r\n`, Zeiten in `app.timezone`. Text, der mit `=`, `+`, `-` oder `@` beginnt und keine Zahl ist, bekommt ein `'` vorangestellt (keine Formeln in Excel). Exporte: Temperatur (Zeitraum wie die Verlaufsseite, max. 366 Tage, Mittel über 1 Minute bis 1 Stunde, höchstens 60 000 Zeilen), Wasserwerte (eine Spalte je Parameter, Werte ungerundet), Wasserwechsel (mit Kosten und ausgebuchtem Vorrat), Schaltprotokoll (24h bis 1y, optional ein Gerät), Wartung (erledigte Aufgaben), Kosten je Tag (Strom je Gerät in kWh, Strom €, Wasser l/€, gesamt; Standard letzte 365 Tage), Vorrat-Buchungen und -Bestand, Tagebuch (ohne Fotos, mit deren Anzahl), Bestand (Gruppen und Einzeltiere) und Bestands-Veränderungen. Gelöschte Benutzer erscheinen als „name (gelöscht)“. Rechte: nur GET, also Viewer (wie das Ansehen). Oberfläche: `ui/export-button.ts` (Download per `HttpClient` als Blob, Dateiname aus dem Header) auf den Seiten und gesammelt unter Einstellungen → Daten exportieren.

### 2.11 Failsafe (optional)
Zusätzliche Software-Absicherung des Heizstabs bei Übertemperatur oder fehlenden Messwerten (siehe 6.6). Ersetzt keinen Hardware-Schutz.

### 2.11a Ausfall des Temperatursensors (optional, ab 2.27.0)
Die App fragt den Fühler alle 30 Sekunden direkt am Shelly ab (ab Gen2) und prüft in ioBroker den Online-Datenpunkt und ein Lebenszeichen (beim Shelly-Adapter `uptime`). So fällt ein Ausfall auf, auch wenn die InfluxDB den letzten Wert weiterschreibt. Bei einem Ausfall nutzen Heizungsregelung, Sicherheitsabschaltung, Alarme und Übersicht den Wert nicht mehr; der Heizstab bleibt an und sein eingebauter Regler übernimmt (oder wird ausgeschaltet, einstellbar). Push mit Ursache, graues Störungsband im Verlauf. Einstellungen → Temperatur & Heizstab-Schutz → „Temperatursensor und Ausfallerkennung“. Siehe 6.2a.

### 2.12 Heizungsregelung (optional)
Ein Gerät mit der Rolle Heizstab (`heating.device`) wird nach Temperatur geschaltet statt nach Zeitplan, mit Schaltabstand, Mindestzeiten, Abschaltung bei fehlenden Messwerten und Laufzeitgrenze (nach Wasserwechsel höher). Laufzeitsperre und Pause überstehen einen Neustart, und mit einer Ersatzquelle in ioBroker regelt sie auch bei InfluxDB-Ausfall weiter (siehe 6.2). Siehe 6.6a.

---

## 3. Architektur

### 3.1 Systemüberblick

```
 Browser / PWA (Angular)
        │  HTTP (JSON), Bearer-Token
        ▼
 ┌──────────────────────────── uvicorn: ein Prozess ─────────────────────────────┐
 │  FastAPI                                                                      │
 │   ├─ Router api_*.py ── Fachlogik (controls, schedules, power, costs, water…) │
 │   └─ statische Dateien (Frontend-Build, SPA-Fallback)                         │
 │                                                                               │
 │  asyncio-Hintergrundtasks (Start in lifespan)                                 │
 │   poll_loop 5 s │ Scheduler 30 s │ Failsafe 30 s │ Notifier 60 s │ Statelog 6 h│
 └───────┬──────────────────────┬───────────────────────┬────────────────────────┘
         │ SQLAlchemy           │ Flux (influxdb-client)│ REST (httpx)
         ▼                      ▼                       ▼
     SQLite-Datei           InfluxDB v2             ioBroker REST-API :8093
  (Zeitpläne, Parameter,   (Temperatur, Strom,       (Shelly-Schalter, Pumpe,
   Wartung, Einstellungen)  Schaltprotokoll,          Fütterung, Trigger,
                            Wasserwerte, Preise)      dynamische Preise)
```

Ein Webpush-Dienst des Browsers (FCM, Mozilla, Apple, Windows) wird nur für ausgehende Benachrichtigungen angesprochen.

### 3.2 Schichten im Backend

| Schicht | Module | Aufgabe |
|---|---|---|
| HTTP | `main.py`, `api_*.py` | Routing, Validierung (Pydantic), Fehlerübersetzung in HTTP-Status |
| Fachlogik | `controls`, `schedules`, `pump_plan`, `failsafe`, `power`, `costs`, `prices`, `water`, `salt`, `notifier` | Regeln und Berechnungen |
| Zugriff | `iobroker`, `influx`, `temperature`, `events`, `db`, `push`, `whatsapp` | Adapter zu den externen Systemen, jeweils mit Demo-Variante |
| Querschnitt | `config`, `auth`, `i18n` | Konfiguration, Anmeldung, Übersetzung |

Reine Rechenlogik (`pump_plan`, `salt`, `events.build_intervals`, `schedules.is_active`) hat keine Ein-/Ausgabe und ist dadurch einzeln testbar.

### 3.3 Ablauf beim Start (`lifespan` in `main.py`)
1. `init_db()`: ausstehende Alembic-Migrationen anwenden (vorher Sicherung), Standard-Parameter einspielen.
2. Gespeicherte Sprache laden.
3. Hooks verbinden: `Controls.on_change` → `Scheduler.note_change`, `Controls.on_pump_change` → `Scheduler.note_pump_change`.
4. Tasks starten: Polling, Scheduler, Schaltprotokoll-Abgleich, Notifier, Vorrat, die Heizungsregelung (enthält den Failsafe) und automatische Sicherung, Übernahme der Wasserwerte, WhatsApp-Versand, LabCom-Abruf und Lebenszeichen. Vorher setzt `watchdog.reset()` die Zeiten der Hintergrundaufgaben zurück.
5. Frontend-Dateien einhängen (falls ein Build vorhanden ist), sonst läuft nur die API.

Beim Beenden bricht die App die Tasks ab, wartet auf sie und schließt danach die Datenbankverbindungen (`db.close()`).

### 3.4 Hintergrundtasks

| Task | Start nach | Intervall | Aufgabe |
|---|---|---|---|
| `Controls.poll_loop` | sofort | `iobroker.poll_interval_s` (Standard 5 s, mind. 2 s) | Gerätestatus lesen, Statuswechsel erkennen und protokollieren, Preise aktualisieren |
| `Scheduler.run` | 3 s | `scheduler.interval_s` (Standard 30 s, mind. 5 s) | Szenen beenden bzw. per Zeit auslösen, Soll-/Ist-Abgleich für Gerätezeitpläne und Pumpenplan |
| `statelog.run` | 25 s | 6 Std. | Lücken im Schaltprotokoll aus dem ioBroker-Log füllen |
| `Notifier.run` | 20 s | 60 s | Lage prüfen, Alarm-Historie schreiben, Push senden, Wartung, tägliche Übersicht |
| `api_supplies.run` | sofort | 60 s | Feste Gaben aus dem Vorrat abbuchen |
| `Heating.run` | 5 s | kleinerer Wert aus `heating.interval_s` und (bei aktivem Failsafe) `failsafe.interval_s`, mind. 5 s | Gespeicherte Sperre/Pause laden, Messwert einmal lesen (mit Ersatzquelle), Failsafe prüfen, Heizstab regeln |
| `backup.run` | 60 s | 60 s | Tägliche automatische Sicherung (siehe 2.10b) |
| `water.import_loop` | sofort | einmalig, bei Fehler alle 10 Min. | Wasserwerte einmalig aus der InfluxDB übernehmen (siehe 6.11) |
| `whatsapp.Sender.run` | sofort | 2 s (`whatsapp.LOOP_S`) | Warteschlange der WhatsApp-Nachrichten abarbeiten, Status der OpenWA-Sitzung alle 5 Minuten prüfen (nur mit eingerichtetem WhatsApp, siehe 6.12a) |
| `labcom.Syncer.run` | sofort | 5 s (`labcom.LOOP_S`) | Alle `labcom.interval_min` Minuten die letzten Messwerte aus der LabCom-Cloud holen, nach geänderten Einstellungen sofort (nur mit eingerichtetem LabCom, siehe 6.11a) |
| `SensorWatch.run` | 3 s | 30 s (`sensor_watch.POLL_S`) | Fühler direkt am Shelly abfragen, Sensorausfall bewerten (nur mit eingerichteter Überwachung, siehe 6.2a) |
| `watchdog.run` | 30 s | `heartbeat.interval_s` (Standard 60 s) | Lebenszeichen senden, wenn alle Aufgaben laufen (siehe 6.15) |

Blockierende Aufrufe (InfluxDB, SQLite, Push) laufen über `asyncio.to_thread`, damit die Ereignisschleife frei bleibt. Jeder Task fängt Fehler selbst ab und läuft nach dem Intervall weiter. Polling, Scheduler, Heizung, Notifier, Vorrat, Sicherung und WhatsApp-Versand melden jeden Durchlauf mit `watchdog.beat(name)`; bleibt eine Meldung länger als ihre Frist aus, gilt die Aufgabe als hängend (siehe 6.15).

### 3.5 Zeit und Zeitzonen
- Intern gilt UTC. In SQLite stehen Zeitstempel als UTC ohne Zeitzone (`datetime` naive), das Frontend und die API nutzen Millisekunden seit 1970.
- Zeitpläne, Tageswerte und Kosten rechnen in `app.timezone` (Standard `Europe/Berlin`). Zeitplan-Berechnungen laufen in lokaler Zeit ohne Zeitzone.

---

## 4. Datenhaltung

### 4.1 SQLite (SQLAlchemy, `db.py`)

Pfad: `app.db_path` (Standard `/var/lib/aquarium/aquarium.db`). Fremdschlüssel sind aktiv (`PRAGMA foreign_keys=ON`), abhängige Zeilen werden per `ON DELETE CASCADE` gelöscht.

Die Datei läuft im **WAL-Modus** (`PRAGMA journal_mode=WAL`, Wartezeit bei Sperren 15 s, `db.BUSY_TIMEOUT_S`): Lesen und Schreiben blockieren sich nicht gegenseitig. Daneben liegen `aquarium.db-wal` und `aquarium.db-shm`; bei laufendem Dienst ist die `.db`-Datei allein nicht vollständig. Sicherungen entstehen deshalb immer über die SQLite-Backup-API und werden danach auf `journal_mode=DELETE` gestellt (`migrate.standalone`), sind also eine einzelne, eigenständige Datei. Hochgeladene oder vorhandene Sicherungen öffnet `backup.py` nur lesend (`immutable=1`), damit dort keine `-wal`/`-shm`-Dateien entstehen.

```
schedules 1──n schedule_slots          pump_profiles 1──n pump_steps
maintenance_tasks 1──n maintenance_log
water_parameters      water_changes      push_subscriptions      settings      config_overrides
auth_sessions      login_failures
```

#### `schedules` – Gerätezeitpläne
| Spalte | Typ | Bedeutung |
|---|---|---|
| `id` | Integer, PK | |
| `device_key` | String(50) | Schlüssel des Geräts aus `devices` |
| `name` | String(80) | Anzeigename |
| `enabled` | Boolean | Plan aktiv |
| `days` | String(20) | Wochentage kommagetrennt, 0 = Montag (`"0,1,2,3,4,5,6"`) |

#### `schedule_slots` – Zeitfenster eines Plans
| Spalte | Typ | Bedeutung |
|---|---|---|
| `id` | Integer, PK | |
| `schedule_id` | FK → `schedules.id` | |
| `start`, `end` | String(5) | `HH:MM`; Ende ≤ Start bedeutet über Mitternacht |
| `start_mode`, `end_mode` | String(10) | `fixed`, `sunrise` oder `sunset` |
| `start_offset`, `end_offset` | Integer | Versatz in Minuten bei Sonnenmodus |
| `interval_on`, `interval_every` | Integer, nullable | Intervall: alle `interval_every` Minuten für `interval_on` Minuten an; beide leer = durchgehend an. Bei Intervall bedeutet Start = Ende ein 24-Stunden-Fenster |

#### `pump_profiles` und `pump_steps` – Pumpenplan
`pump_profiles`: `id`, `name` (80), `enabled`, `days` (wie bei `schedules`). `pump_steps`: `id`, `profile_id` (FK, Cascade), `time` (`HH:MM`), `percent` (Integer).

#### `water_parameters` – Wasserwert-Definitionen
| Spalte | Typ | Bedeutung |
|---|---|---|
| `id` | Integer, PK | |
| `key` | String(40), eindeutig | Tag in der InfluxDB, unveränderlich (aus dem Namen erzeugt, z. B. `kh`) |
| `name`, `unit` | String | Anzeigename (60), Einheit (20) |
| `decimals` | Integer | Nachkommastellen |
| `target_value` | Float, optional | Zielwert |
| `target_min`, `target_max` | Float, optional | Sollbereich |
| `interval_days` | Integer, optional | Erinnerungsintervall, leer = keine Erinnerung |
| `enabled` | Boolean | |
| `sort` | Integer | Reihenfolge |

#### `water_changes` – Wasserwechsel
`id`, `time` (UTC), `liters` (optional), `percent` (optional), `note` (200). Ist nur `percent` gesetzt, wird mit dem Beckeninhalt (`tank.volume_l`) in Liter umgerechnet; fehlen beide, zählt der Wechsel bei den Kosten als „nicht berechenbar“.

#### `maintenance_tasks` – Wartungsaufgaben
| Spalte | Typ | Bedeutung |
|---|---|---|
| `id` | Integer, PK | |
| `name` | String(80) | |
| `interval_days` | Integer | Intervall, 1–3650 |
| `note` | String(200) | |
| `enabled` | Boolean | |
| `pre_alert_days` | Integer, optional | Voralarm: so viele Tage vor Fälligkeit melden |
| `notified_due` | Integer, optional | Fälligkeit (ms), für die „überfällig“ schon gemeldet wurde |
| `notified_pre` | Integer, optional | Fälligkeit (ms), für die der Voralarm schon kam |

#### `maintenance_log` – Erledigt-Einträge
`id`, `task_id` (FK, Cascade), `time` (UTC), `note` (200), `user` (40, Benutzername als Text, leer bei Einträgen vor 2.0.0). Die letzte Erledigung bestimmt die nächste Fälligkeit.

#### `supply_items` und `supply_log` – Vorrat
`supply_items`: `name`, `category` (`food`/`fertilizer`/`salt`/`other`), `unit`, `quantity`, `pack_size`, `min_quantity`, `warn_days`, `mode` (`manual`/`dose`/`feeding`/`waterchange`), `amount`, `salt_link` (`salt`/`salt2`), `interval_days`, `next_dose` (UTC), `expires` (UTC), `note`, `enabled`, `created`, `notified` (zuletzt gemeldeter Zustand). `supply_log`: `item_id` (FK, Cascade), `time`, `kind` (`refill`/`use`/`auto`/`wc`/`set`), `amount` (Änderung, vorzeichenbehaftet), `note`, `user`, `water_change_id`. Automatische Buchungen (`auto`) werden nach 400 Tagen gelöscht und in der Oberfläche nicht gelistet.

#### `journal_entries` und `journal_photos` – Tagebuch
`journal_entries`: `time` (UTC, Index), `title` (120), `text`, `category` (40), `tags` (JSON-Liste), `medication`, `dose` (je 80), `days`, `user` (Name als Text), `created`, `updated`. `journal_photos`: `entry_id` (FK, Cascade), `sort`, `width`, `height`, `size`, `created`, `data` und `thumb` (JPEG als BLOB, nur bei Abruf geladen). Fotos liegen bewusst in der Datenbank, damit Sicherung, Wiederherstellung und Docker-Volume sie ohne Zusatzschritt enthalten.

#### `stock_groups`, `stock_animals`, `stock_events`, `stock_photos` – Bestand
`stock_groups`: `name` (80), `scientific` (120), `kind` (20), `count`, `introduced` (UTC), `notes`, `tag` (30), `photo_id` (FK `stock_photos`), `archived` (UTC oder leer, Index), `user`, `created`, `updated`, `price` (Preis pro Stück), Steckbrief `habitat`, `water`, `size`, `tank` (je 200), `breeding`, `behavior`, `keeping`, `diet` (Text), `temp_min`, `temp_max` (°C), `ph_min`, `ph_max`, `extra` (JSON-Liste eigener Felder). `stock_animals`: `group_id` (FK, Cascade), `name` (80), `introduced`, `sex`, `origin`, `price`, `notes`, `photo_id`, `gone`, `gone_kind` (`remove`/`loss`), `created`. `stock_events`: `group_id` (FK, Cascade), `time` (Index), `kind`, `amount` (immer positiv; bei `count` die neue Anzahl), `count_after`, `animal_id` (FK, SET NULL), `journal_id` (FK `journal_entries`, SET NULL), `note`, `user`, `created`. `stock_photos`: `width`, `height`, `size`, `created`, `data`, `thumb` (JPEG als BLOB).

#### `scenes` – Szenen
`id`, `name` (60), `icon` (20), `sort`, `actions` (JSON-Liste, z. B. `{"type": "device", "key": "filter", "on": false}`), `duration_min` (leer = ohne Dauer), `timers` (JSON-Liste `{time, mode, offset, days, enabled}`), `user`, `created`, dazu der Laufzustand `run_started`, `run_until` (UTC), `run_restore` (JSON `{Ziel: vorheriger Wert}`), `run_user`.

#### `vacations` – Urlaub
`id`, `start`, `end` (UTC), `note` (200), `user` (40, Name als Text), `user_id` (FK `users`, SET NULL), `created`, `last_report` (lokales Datum des letzten Tagesberichts), `finished` (Ende verarbeitet), `reports` (JSON: Tagesberichte), `alarms` (JSON: während des Urlaubs gesendete Alarme, höchstens 300).

#### `alarm_periods` – Alarm-Historie
`id`, `key` (40, Schlüssel wie beim Push, z. B. `temp`, `down:iobroker`), `level` (1 knapp/Warnung, 2 Alarm), `dir` (12, `low`/`high` bei der Temperatur, Ursache beim Sensorausfall wie `offline`, `read`), `start`, `end` (UTC; leer = läuft noch), `last_seen` (zuletzt als bestehend oder unbekannt gesehen), `peak` (tiefster bzw. höchster Wert in °C), `ended` (10: `clear`, `change` = andere Stufe/Richtung, `pause` = Wasserwechsel, `restart` = App lief nicht). Indizes auf `start` und `end`. Ein Abschnitt je Alarm und Stufe; geschrieben von `alarm_log.record` (siehe 6.12).

#### `push_subscriptions` – Browser-Abonnements
`id`, `endpoint` (600, eindeutig), `p256dh` (200), `auth` (100), `user_agent` (200), `created`, `user_id` (FK `users`, leer bei Gästen und Abos von vor 2.0.0). Abonnements, die der Push-Dienst mit 404/410 ablehnt, werden automatisch gelöscht.

#### `auth_sessions` – angemeldete Geräte
`id`, `sid` (64, eindeutig; zufällige Sitzungs-ID, steht im Token), `user_id` (FK `users`), `created`, `expires`, `last_seen` (alle UTC), `user_agent` (200). Jede Anmeldung legt eine Zeile an; Abmelden löscht sie und widerruft damit das Token. `last_seen` wird höchstens alle 5 Minuten aktualisiert, abgelaufene Zeilen werden bei der nächsten Anmeldung entfernt.

#### `users` – Benutzerkonten
`id`, `username` (40, eindeutig, klein geschrieben), `password_hash` (scrypt), `role` (`viewer`/`user`/`admin`), `active`, `must_change_password`, `created`, `last_login`, `deleted` (Zeitpunkt; gelöschte Konten bleiben als Zeile, damit der Name gesperrt bleibt), `language` (5, Sprache der Oberfläche dieses Kontos, leer = Serversprache; siehe 9). Wasserwechsel (`water_changes.user`) und Wartung (`maintenance_log.user`) speichern den Namen als Text.

#### `login_failures` – fehlgeschlagene Anmeldungen
`id`, `client` (64; Schlüssel der Sperre, derzeit die Client-IP), `time` (UTC). Eine Zeile je fehlgeschlagener Anmeldung; Grundlage der Login-Sperre, übersteht Neustarts. Einträge älter als `auth.lockout_min` werden bei jedem Anmeldeversuch gelöscht, eine erfolgreiche Anmeldung löscht die Einträge dieses Clients.

#### `water_values` – Wasserwerte
`parameter` (60, `key` aus `water_parameters`, kein Fremdschlüssel: Werte gelöschter Parameter bleiben wie bisher erhalten), `t` (Millisekunden seit 1970, UTC, Index), `value`. Eindeutig je `parameter` und `t`; ein zweiter Wert zum selben Zeitpunkt ersetzt den ersten (wie in der InfluxDB).

#### `labcom_readings` – zuletzt aus LabCom übernommen
Eine Zeile je Wasserwert: `parameter` (PK, `key` aus `water_parameters`), `account_id`, `name` (Parameter in LabCom), `measurement_id`, `t` (ms, UTC), `raw` und `unit` (wie geliefert), `value` (umgerechnet mal `scale`, so auch in `water_values`), `scale` (Skalierungsfaktor bei der Übernahme), `ideal_low`, `ideal_high` (Grenzwerte in der LabCom-Einheit), `issue`/`issue_t` (`over`, `under`, `text`, `unit`, `future`, `empty`).

#### `settings` – einfache Schlüssel/Wert-Paare
| Schlüssel | Inhalt |
|---|---|
| `language` | Serversprache (`de`, `en`, …): für Push an Geräte ohne Konto-Sprache, Hintergrundmeldungen und den Gastzugang (siehe 9) |
| `water_change_interval_days` | Intervall für die Wasserwechsel-Erinnerung (Standard 7) |
| `water_defaults_version` | Version der eingespielten Standard-Parameter |
| `vapid_private_pem` | privater VAPID-Schlüssel für Web Push (wird beim ersten Bedarf erzeugt) |
| `backup_auto_last`, `backup_auto_status` | automatische Sicherung: Datum der letzten erfolgreichen, Ergebnis der letzten (JSON) |
| `heating_state` | Laufzeitsperre und Pause der Heizungsregelung (JSON) |
| `water_values_imported` | Zeitpunkt der Übernahme der Wasserwerte aus der InfluxDB; leer = noch nicht übernommen |
| `openwa_token`, `openwa_token_host` | API-Token für OpenWA, verschlüsselt (Fernet, Schlüssel per HMAC aus dem Secret Key abgeleitet), und der Server (`host:port`), für den er eingegeben wurde (siehe 6.12a) |
| `labcom_token` | API-Token für LabCom, verschlüsselt wie `openwa_token` (`vault.fernet`, eigener Schlüssel) |

#### `config_overrides` – Einstellungen aus der App
`section` (PK), `value` (JSON). Wird von `config.py` direkt per `sqlite3` gelesen und geschrieben (nicht über SQLAlchemy), weil die Konfiguration vor der Datenbank-Initialisierung gebraucht wird.

#### Migration
Das Schema wird mit **Alembic** gepflegt (`backend/app/migrations`, Revisionen in `versions/`). `init_db()` ruft beim Start `migrate.upgrade()` auf:

- Steht die Datenbank schon auf der neuesten Revision, passiert nichts.
- Sonst sichert die App eine vorhandene Datenbank per SQLite-Backup-API nach `backups/aquarium-vor-migration-<Zeit>.db` (neben der Datenbank, die letzten 5 bleiben) und wendet die Migrationen an. Dabei sind die Fremdschlüssel abgeschaltet, damit ein Neuaufbau einer Tabelle (Batch-Modus, `render_as_batch`) keine abhängigen Zeilen per `ON DELETE CASCADE` löscht; danach prüft `PRAGMA foreign_key_check`.
- **Baseline `0001`** entspricht dem Schema von v1.8.4 und arbeitet idempotent: Auf einer leeren Datenbank legt sie alles an, auf einer Datenbank von vor Alembic (bis v1.8.4, ohne `alembic_version`) nur, was fehlt (Tabellen wie `auth_sessions`/`login_failures`, früher per `ALTER TABLE` ergänzte Spalten, Indizes). Danach steht die Datenbank auf `0001`.
- **`0002` (2.0.0, Benutzerverwaltung):** Tabelle `users`, `user_id` an `auth_sessions` (alle alten PIN-Sitzungen werden gelöscht, jedes Gerät meldet sich neu an) und `push_subscriptions`, Spalte `user` an `water_changes` und `maintenance_log`. Das Standard-Admin-Konto legt danach `db.init_db()` an, wenn es noch kein Konto gibt.
- **`0009` (2.17.0):** Tabelle `water_values` mit Eindeutigkeit `parameter`+`t` und Index auf `t`. Die Werte selbst übernimmt die App nach dem Start aus der InfluxDB (`water.import_loop`).
- **`0010` (2.19.0):** Spalte `language` an `users` (Sprache je Benutzer).
- **`0011` (2.20.0):** Steckbrief, eigene Felder und Preis pro Stück an `stock_groups` (Texte leer, Zahlen leer, `extra` = `[]`).
- **`0012` (2.21.0):** Intervall-Schaltung: `interval_on` und `interval_every` an `schedule_slots` (leer = durchgehend an, bestehende Zeitpläne bleiben unverändert).
- **`0013` (2.26.0):** Tabelle `alarm_periods` (Alarm-Historie für die Diagramme), leer; sie füllt sich ab dem Update.
- **`0014` (2.27.0):** `alarm_periods.dir` von 4 auf 12 Zeichen (Ausfallursache des Temperatursensors).
- `config_overrides` legt die Baseline mit an; Autogenerate ignoriert sie (`include_object` in `env.py`), weil sie nicht über SQLAlchemy läuft.

Neue Migration (Entwicklung): Modell in `db.py` ändern, dann `cd backend && alembic revision --autogenerate -m "…"` (Datenbank aus `AQUARIUM_CONFIG` bzw. `sqlalchemy.url` in `alembic.ini`), Skript prüfen; Änderungen an bestehenden Tabellen gehören in `op.batch_alter_table`. `alembic check` meldet, ob Modelle und Migrationen auseinanderlaufen. Im Betrieb: `python -m app.migrate status` bzw. `upgrade`.

`tests/test_migrations.py` prüft neue Datenbanken und Schema-Abzüge alter Stände (`tests/legacy_schemas`: früher Stand, v1.7.2, v1.8.4) auf Gleichstand mit den Modellen und auf erhaltene Daten.

`_apply_defaults()` spielt die Standard-Parameter ein; unveränderte Parameter aus älteren Standardwerten werden aktualisiert, selbst gelöschte nicht zurückgeholt.

### 4.2 InfluxDB

**Gelesen** (Bucket von ioBroker, Name aus `influx.temperature.bucket` bzw. `MeterCfg.bucket`): Temperatur, Leistung, Energiezähler und der von ioBroker geloggte Schaltzustand. Die Abfrage richtet sich nach `bucket`, `measurement`, `field` (Standard `value`) und optionalen `filter_tags`.

**Geschrieben** (Bucket `influx.app_bucket`, Standard `aquarium`; wird bei Bedarf angelegt):

| Measurement | Tags | Field | Inhalt |
|---|---|---|---|
| `device_state` | `device`, `source` | `on` (0/1) | Schaltprotokoll: ein Punkt je Zustandswechsel. `device` ist der Geräteschlüssel, zusätzlich `feeding` und `waterchange`. `source`: `app`, `zeitplan`, `extern`, `failsafe`, `regelung` (Heizungsregelung), `szene`, `wasserwechsel`, `fuetterung`, `programm` (Programm des SmartDrift-Adapters, ab 2.31.0), `iobroker`, `unbekannt`. Ab 2.31.0 zusätzlich `device` = `pump_timer` (Zeitplan der SmartDrift an/aus) |
| `water_values` | `parameter` | `value` | Wasserwerte; `parameter` ist der `key` aus `water_parameters`. Nur noch Kopie (Quelle ist SQLite): Anlegen, Ändern und Löschen werden gespiegelt, z. B. für Grafana. Löschen über die Delete-API |
| `price` | `kind` (`electricity`, `water`, `sewage`) | `value` | Preisverlauf bei dynamischen Preisen: ein Punkt je Preisänderung |

### 4.3 Hierarchie und Eigentum der Daten

| Daten | Speicherort | Geschrieben von |
|---|---|---|
| Zeitpläne, Pumpenplan, Parameter, Wasserwerte, Wasserwechsel, Wartung | SQLite | App |
| Einstellungen aus der App | SQLite (`config_overrides`) | App |
| Messwerte, Strom, ioBroker-Log | InfluxDB (ioBroker-Bucket) | ioBroker |
| Schaltprotokoll, Preisverlauf, Kopie der Wasserwerte | InfluxDB (`aquarium`) | App |
| Geheimnisse | `aquarium.env` | Administrator |

---

## 5. Konfiguration

### 5.1 Schichten
1. **`config.yaml`** (Pfad über `AQUARIUM_CONFIG`, im Betrieb `/etc/aquarium/config.yaml`): Grundkonfiguration, wird mit Pydantic-Modellen (`Config` in `config.py`) validiert.
2. **Überschreibungen** aus der Einstellungsseite (`config_overrides`): ersetzen je **Abschnitt** den Wert aus der Datei. „Auf config.yaml zurücksetzen“ löscht die Überschreibung. Ist ein gespeicherter Abschnitt ungültig (z. B. nach einem Update mit strengeren Grenzen), gilt nur dieser nicht, die übrigen bleiben wirksam (`config.valid_overrides`). Der Fehler steht im Log, und Admins sehen ihn oben auf der Einstellungsseite (`GET /api/settings` → `invalid`), bis der Abschnitt neu gespeichert oder zurückgesetzt ist.
3. **Umgebungsvariablen** (`aquarium.env`) für Geheimnisse, nie in der Datenbank:

| Variable | Bedeutung |
|---|---|
| `INFLUX_TOKEN` | Token der InfluxDB |
| `IOBROKER_USER`, `IOBROKER_PASS` | optional, wenn der REST-Adapter eine Anmeldung verlangt |
| `AQUARIUM_SECRET_KEY` | Schlüssel zum Signieren der Anmelde-Token (mind. 32 Zeichen). `install.sh` trägt ihn ein, wenn er fehlt; fehlt er trotzdem, erzeugt die App einen und speichert ihn in `secret_key` neben der Datenbank |
| `AQUARIUM_OPENWA_TOKEN` | optional: API-Token für OpenWA (WhatsApp). Hat Vorrang vor dem in der App gespeicherten Token und gilt für jeden Server |
| `AQUARIUM_LABCOM_TOKEN` | optional: API-Token für die LabCom-Cloud. Hat Vorrang vor dem in der App gespeicherten Token |

Weitere Umgebungsvariablen für den Betrieb (vor allem für Docker; ohne sie gilt alles wie bisher):

| Variable | Bedeutung |
|---|---|
| `AQUARIUM_DB_PATH` | Pfad der SQLite-Datenbank, hat Vorrang vor `app.db_path` (auch im Demo-Modus) |
| `AQUARIUM_FRONTEND_DIR` | Ordner des gebauten Frontends, hat Vorrang vor `app.frontend_dir` |
| `AQUARIUM_SUPERVISED` | `1` = ein Dienstverwalter startet die App nach dem Beenden neu (im Docker-Image gesetzt; unter systemd erkennt die App das an `INVOCATION_ID`) |
| `AQUARIUM_HOST` | Adresse, auf der der Dienst lauscht (nur `aquarium.service`, Standard `0.0.0.0`; `127.0.0.1` = nur für einen Proxy im selben LXC) |

### 5.2 Abschnitte der Einstellungsseite

Verbindungsdaten (Influx-URL/Org, ioBroker-URL, Anmeldung) und Geheimnisse sind absichtlich nur in den Dateien änderbar.

| Abschnitt | Pfad in der Konfiguration | Sofort wirksam |
|---|---|---|
| `tank` | `tank` | ja |
| `electricity` | `electricity_price_eur_kwh` | ja |
| `location` | `location` | ja |
| `water` | `water` | ja |
| `price_sources` | `price_sources` | ja |
| `tapwater` | `tapwater` | ja |
| `salt`, `salt2` | `salt`, `salt2` | ja |
| `notifications` | `notifications` | ja |
| `openwa` | `openwa` | ja (Token über eigene Endpunkte, nicht im Abschnitt) |
| `labcom` | `labcom` | ja (Token über eigene Endpunkte, nicht im Abschnitt) |
| `temperature_limits` | `temperature_limits` | ja |
| `temperature_series` | `influx.temperature` | Neustart |
| `devices` | `devices` | Neustart |
| `pump` | `pump` | Neustart |
| `feeding` | `feeding` | Neustart (`managed`, `duration_min` sofort) |
| `waterchange` | `waterchange` | Neustart (`managed` sofort) |
| `failsafe` | `failsafe` | Neustart |
| `heating` | `heating` | sofort |
| `display` | `display` | sofort |
| `scheduler` | `scheduler` | Neustart |
| `features` | `features` | sofort |
| `temperature_source` | `temperature_source` | sofort |
| `heartbeat` | `heartbeat` | sofort |
| `backup` | `backup` | sofort |

Bei sofort wirksamen Abschnitten ersetzt `_apply_hot()` den Wert in der laufenden Konfiguration. Für die übrigen bietet die App „Jetzt neu starten“ (`POST /api/system/restart`) an: Der Prozess beendet sich selbst (SIGTERM), systemd startet ihn wegen `Restart=always` neu, im Container Docker wegen `restart: unless-stopped`. Ohne beides (`info.supervised` falsch) bleibt der Dienst aus. Im Demo-Modus gibt es keinen Neustart.

### 5.3 Konfigurationsmodelle (Auszug)

| Modell | Wichtige Felder |
|---|---|
| `AppCfg` | `demo`, `timezone`, `db_path`, `frontend_dir`, `title`, `api_docs` (Swagger UI unter `/api/docs`, Standard aus) |
| `InfluxCfg` | `url`, `org`, `temperature` (`SeriesCfg`), `app_bucket` |
| `IoBrokerCfg` | `url`, `poll_interval_s`, `timeout_s` |
| `DeviceCfg` | `name`, `switch_id`, `confirm_off`, `schedulable`, `off_waterchange`, `off_feeding`, `power`, `energy`, `state` (je `MeterCfg`) |
| `MeterCfg` | `measurement`, `bucket`, `field`, `filter_tags`, `unit` (`Wh`/`kWh`, nur Energiezähler) |
| `PumpCfg` | `name`, `interface` (`analog`/`smartdrift`), `speed_id` (nur `analog`), `smartdrift_instance` (nur `smartdrift`, Standard `aquamedic-smartdrift.0`), `speed_min`, `speed_max`, `power`, `energy`, `waterchange_percent`, `feeding_percent` (0–100, leer = unverändert; bei `smartdrift` 0 oder ab 30). `clamp()` = Wert, mit dem die Pumpe tatsächlich läuft, `floor` = 30 bei `smartdrift` |
| `FeedingCfg` | `trigger_id`, `active_id`, `remaining_id`, `managed` (App führt den Ablauf, Standard aus), `duration_min` (1–60, Standard 10) |
| `WaterchangeCfg` | `trigger_id`, `active_id`, `managed` |
| `FailsafeCfg` | `enabled`, `device` (nur ohne Heizungsregelung, sonst gilt `heating.device`), `max_temp`, `release_temp`, `off_if_no_data_min`, `interval_s` |
| `DisplayCfg` | `temperature_unit` (`C`/`F`). Intern bleibt alles in °C; `units.py` rechnet Zahlen in Texten um, `i18n._` und das Frontend-`t()` tauschen „°C“ gegen „°F“. Frontend: `core/units.ts` (`toU`, `fromU`, `dU`, `fmtT`), Einheit aus `/api/auth/status` |
| `HeatingCfg` | `device`, `hysteresis_c`, `min_on_min`, `min_off_min`, `manual_pause_min`, `no_data_min`, `max_on_min`, `waterchange_max_on_min`, `waterchange_window_h`, `retry_after_min`, `interval_s` |
| `SchedulerCfg` | `interval_s`, `external_overrides` |
| `TemperatureLimits` | `min`, `max`, `target` (Solltemperatur: Diagrammlinie und Sollwert der Heizungsregelung; ein altes `heating.target_c` wird beim Laden übernommen), `warn_margin`, `stale_after_min` |
| `TankCfg`, `LocationCfg` | `volume_l`; `latitude`, `longitude` |
| `TapwaterCfg` | `kh`, `gh`, `ph` |
| `SaltCfg` | `name`, `grams`, `liters`, `delta_kh`, `delta_gh` |
| `WaterCostCfg` | `price_eur_m3`, `sewage_eur_m3` |
| `PriceSourcesCfg` | `electricity_id`, `electricity_unit` (`EUR`/`ct`), `water_id`, `sewage_id` |
| `NotificationsCfg` | `contact`, Kategorien (`temperature`, `failsafe`, `reminders`, `water_values`, `waterchange_mode`, `connection`, `system`), `reminder_time`, `repeat_hours`, `all_clear`, `connection_after_min`, `hysteresis_c`, `waterchange_temp_pause`, `waterchange_temp_after_min`, `vacation_report_time`, `vacation_repeat_hours`, `vacation_connection_after_min` |
| `OpenWaCfg` | `enabled`, `url` (http/https, ein angehängtes `/api` wird entfernt), `session_id` (`[A-Za-z0-9-]`, meist UUID), `session_name`, `target` (beim Speichern über `whatsapp.normalize_target` in eine Chat-ID umgewandelt: `…@c.us`, `…@g.us` oder `…@lid`), `target_name`, `send` (`OpenWaSendCfg`: je Kategorie wie in `notifications` plus `vacation` und `all_clear`; Standard Alarme, Urlaub und Entwarnung an, `reminders` und `supplies` aus), `monitor`, `monitor_after_min` (1–1440, Standard 15), `max_per_hour` (1–200, Standard 20). Eingeschaltet nur mit URL, Sitzung und Empfänger. Kein Token: der steht in `settings` bzw. `AQUARIUM_OPENWA_TOKEN` |
| `LabcomCfg` | `enabled`, `account_id` (Messstelle), `account_name` (nur Anzeige), `interval_min` (5–1440, Standard 15), `parameters`: Schlüssel des Wasserwerts → `{parameter, limits, factor, scale, under_zero}` (Name in LabCom; Grenzwerte aus LabCom nehmen, Standard an; Umrechnung der Einheit, leer = automatisch; Skalierungsfaktor für neue Messwerte, Standard 1; Messung unter dem Messbereich als 0 übernehmen, Standard aus). Eingeschaltet nur mit Messstelle und mindestens einer Zuordnung |
| `AuthCfg` | `mode` (`pin`/`none`), `token_days`, `max_attempts`, `lockout_min`, `trusted_proxies` |
| `TemperatureSourceCfg` | `fallback_state`: ioBroker-Datenpunkt des Temperatursensors (Ersatzquelle, Grundlage der Vorschläge); Sensorüberwachung (jede Prüfung einzeln, leer = aus): `shelly_url` (Fühler direkt abfragen, `http://` wird ergänzt), `shelly_component` (Standard 100 = erster Add-on-Fühler), `online_state`, `heartbeat_state`, `heartbeat_timeout_min` (1–60, Standard 3), `notify_after_min` (0–60, Standard 1), `on_fault` (`thermostat` Standard / `off`). Shelly-Passwort aus `AQUARIUM_SHELLY_PASS` (Digest, Benutzer `admin`) |
| `HeartbeatCfg` | `url` (nur http/https, wird per GET aufgerufen), `iobroker_state` (bekommt die Zeit in ms), `interval_s` (30–600, Standard 60) |
| `BackupCfg` | `auto` (Standard an), `time` (`HH:MM`, Standard 03:30), `keep_days` (1–90, Standard 7), `keep_weeks` (0–52, Standard 4), `copy_to` (absoluter Pfad oder leer) |

Die kommentierte Vorlage mit allen Feldern ist `config/config.example.yaml`.

---

## 6. Backend-Module

### 6.1 `main.py` – Einstieg
Erzeugt die FastAPI-App, verwaltet den Lebenszyklus (siehe 3.3) und enthält die Middleware für Komprimierung (gzip für Antworten ab 1 KB, wenn der Browser es anbietet; das Start-JavaScript schrumpft so von gut 400 auf knapp 130 kB) und Sprache, die öffentlichen Routen (`/api/auth/*`, `/api/health`: `{ok, tasks}` aus `watchdog.status()`, 503 bei hängender Aufgabe), `GET /api/dashboard` (mit `source` der Temperatur; bei InfluxDB-Ausfall mit Ersatzwert ohne Mittel, Statistik und Verlauf) und `GET /api/temperature/history`. Alle übrigen Router sind eingebunden. Das Frontend wird über eine Catch-all-Route ausgeliefert: Dateien mit Hash im Namen (`-XXXXXXXX.js/css`) bekommen `immutable`-Caching, alles andere `no-cache`; unbekannte Pfade fallen auf `index.html` zurück (SPA-Routing). Pfade unter `/api/` liefern 404.

### 6.2 `temperature.py` – Temperatur
Schnittstelle `Provider` mit `last()`, `mean()`, `stats()` und `series()`. `InfluxProvider` baut Flux-Abfragen aus der `SeriesCfg`; `series()` nutzt `aggregateWindow(mean)`. `last()` fragt die letzten 7 Tage mit einem bloßen `last()` direkt nach Bucket/Measurement/Field/Tags ab (ohne `toFloat`/`group` davor), damit die InfluxDB das Ergebnis aus dem Index liefert statt alle Punkte zu lesen; nicht numerische Werte werden übersprungen, das Ergebnis 10 s zwischengespeichert (`LAST_CACHE_S`). Tagesstatistik, Trend und 24-h-Verlauf der Übersicht hält `main._overview` 30 s (`OVERVIEW_CACHE_S`), nur bei der echten InfluxDB. `DemoProvider` erzeugt einen Tagesgang mit Heizzyklen. Der Trend im Dashboard ist die Differenz des Mittels der letzten 15 Minuten zum Mittel von vor 60–80 Minuten (≥ 0,1 °C = steigend, ≤ −0,1 °C = fallend).

**Ersatzquelle:** `temperature.current()` liefert den aktuellen Messwert für Heizungsregelung, Failsafe, Notifier und Dashboard als `Reading(point, source, influx_error)`. Ist `temperature_source.fallback_state` gesetzt und liefert die InfluxDB einen Fehler, nichts oder einen Wert, der älter als 5 Minuten ist (`FALLBACK_AFTER_S`), liest `read_fallback()` den Datenpunkt direkt über ioBroker (`val` als Zahl, Zeit aus `ts`, sonst `lc`); der neuere der beiden Werte gewinnt, `source` ist dann `iobroker`. Nicht als Zahl lesbare Werte werden ignoriert. Verlauf, Mittel und Statistik kommen weiter nur aus der InfluxDB. Im Demo-Modus gibt es keine Ersatzquelle.

**Direktwert (ab 2.27.0):** Ist `temperature_source.shelly_url` gesetzt und hat `sensor_watch` einen frischen gültigen Wert (höchstens 75 s alt), liefert `current()` diesen mit `source` = `shelly`; die InfluxDB wird trotzdem abgefragt, damit ihr Ausfall auffällt. Bei einem Sensorausfall trägt `Reading.fault` die Ursache; der Wert ist dann der letzte gültige (bzw. der Wert aus InfluxDB/Ersatzquelle) und gilt für Regelung, Failsafe und Alarme nicht.

### 6.2a `sensor_watch.py` – Ausfall des Temperatursensors
`SensorWatch` (Singleton `get_watch()`) sammelt drei Quellen und bewertet sie in `_raw()`:
- **Direktabfrage** (`poll()`, alle 30 s): `GET <shelly_url>/rpc/Temperature.GetStatus?id=<shelly_component>` (5 s Zeitlimit, Digest-Anmeldung mit `AQUARIUM_SHELLY_PASS`). `judge()`: `tC` null oder `errors` → `read`, außerhalb 5–40 °C → `implausible`. Zwei Fehlschläge in Folge → `offline` bzw. `unreachable`, wenn ioBroker den Shelly gleichzeitig als online meldet.
- **Online-Datenpunkt** und **Lebenszeichen** aus dem Polling von `controls.refresh()` (`note_states`). Das Lebenszeichen gilt als ausgeblieben, wenn die App seit `heartbeat_timeout_min` keine Änderung seines Zeitstempels gesehen hat (eigene Uhr, unabhängig von der Uhr des ioBroker-Hosts). Der Shelly-Adapter schreibt `uptime` bei jeder HTTP-Abfrage (Abfrageintervall der Instanz, Standard 15 s); der Zeitstempel der Temperatur selbst taugt nicht, weil Shelly und Adapter nur bei Änderung melden.
- Mit Direktabfrage und gültigem Wert melden offline/Lebenszeichen nur eine Strecken-Störung (`link`), ohne Direktabfrage einen Ausfall. Ohne Direktabfrage prüft die App zusätzlich den ioBroker-Wert (nicht lesbar, unplausibel).

Ein Ausfall (`Episode`) beginnt sofort für Regelung und Failsafe; `confirmed` (Push, Diagramm) wird er nach `notify_after_min` am Stück. Er endet erst nach 2 Minuten (`RECOVER_S`) mit gültigen Werten. Eine geänderte Einstellung setzt alles zurück. Folgen: `heating.regulate` → Zustand `sensor`, Heizstab an (`on_fault: thermostat`, Laufzeitlimit ruht und zählt danach neu) bzw. aus (`off`); Failsafe, manuelle Pause, Wasserwechsel und Fütterung haben Vorrang. `failsafe.tick` löst nur bei `off` aus (Grund `sensor`) und bewertet Übertemperatur/fehlende Werte während des Ausfalls nicht. Notifier: `temp:sensor` (Kategorie `temperature`, Stufe Alarm, Text je Ursache, nennt bei offline/Lebenszeichen die Geräte am selben Gerät, `affected()`), `temp:link` (Kategorie `connection`); `temp` und `temp:stale` stehen während eines Ausfalls in `unknown`. `snapshot()` steht in `/api/dashboard` unter `temperature.sensor`.

`suggest(state)` liest die Elternobjekte des Temperatur-Datenpunkts (`common.statusStates.onlineId`, Typ `device`) und schlägt beim Shelly-Adapter `<Gerät>.online`, `<Gerät>.uptime`, `http://<hostname>` und die Komponente aus `Ext.temperature<n>C` vor.

### 6.3 `iobroker.py` – ioBroker-Zugriff
`IoBroker` spricht die REST-API: Lesen über `GET /v1/state/<id>` (alle IDs parallel), Schreiben über `PATCH` mit `{"val": …, "ack": false}` (Befehl; Status, den die App selbst führt, mit `ack: true`), bei 404/405 Rückfall auf `GET …?value=…`. State-IDs werden vollständig URL-kodiert (wichtig für `#` bei Shelly). Nicht erreichbare oder unlesbare IDs liefern `None`; erreichbar gilt die Verbindung, sobald mindestens eine ID antwortet. `DemoIoBroker` simuliert Geräte, Pumpe, Fütterung (10 Minuten) und Wasserwechsel im Speicher; die Fütterung und den Wasserwechsel wie ein ioBroker-Skript, mit `managed` als einfache Datenpunkte.

### 6.4 `controls.py` – Gerätesteuerung und Protokollierung
Zentrale Klasse `Controls` (Singleton über `get_controls()`):

- **Polling** (`refresh`): liest alle konfigurierten Datenpunkte, aktualisiert Zustand von Geräten, Pumpe, Fütterung, Wasserwechsel-Modus und Preisen und erkennt Zustandswechsel. Ein Lock verhindert parallele Abfragen; `ensure_fresh()` liest bei Bedarf nach.
- **ioBroker nicht erreichbar:** Antwortet keine ID, setzt `refresh` alle Zustände (Geräte, Pumpe, Fütterung, Wasserwechsel-Modus) auf unbekannt (`None`), statt die letzten Werte stehen zu lassen. Führt die App Fütterung bzw. Wasserwechsel selbst (`managed`), gilt deren Zustand weiter (`mode_runner.apply_offline`). Zeitpläne lassen solche Geräte aus, die Heizungsregelung zeigt „unbekannt“ und rechnet nicht mit einem veralteten Zustand.
- **Herkunft eines Wechsels:** Vor jedem Befehl merkt sich die App (`_actions`) Zeit, Quelle und Zielzustand. Taucht innerhalb von 30 s (`ACTION_WINDOW_S`) der passende Wechsel auf, gilt die Quelle des Befehls (`app`, `zeitplan`, `failsafe`), sonst `extern`. Beim ersten Durchlauf wird der Zustand mit dem letzten protokollierten verglichen; Abweichungen werden als `unbekannt` eingetragen, außer das Gerät hat einen ioBroker-Log (`state`), den `statelog` mit echter Zeit nachträgt.
- **Schalten** (`set_device`): lehnt „An“ für das gesperrte Gerät ab, solange das Failsafe ausgelöst hat (`Blocked`, HTTP 409). Danach 0,8 s warten und neu lesen.
- **Pumpe** (`set_speed`): begrenzt über `PumpCfg.clamp` auf `speed_min`/`speed_max` (SmartDrift: 1–29 % → 30 %). Bei `smartdrift` schreibt sie die Befehle aus `smartdrift.commands` und lehnt ab, solange die Pumpe nicht verbunden ist (`Unavailable`, HTTP 409). Eine von außen veränderte Drehzahl (mehr als 1 % Abweichung, kein eigener Befehl, keine laufende Fütterung/Wasserwechsel) wird dem Pumpenplan gemeldet.
- **Fütterung und Wasserwechsel-Modus:** setzen den Trigger-Datenpunkt, mit `managed` den Zustand in `mode_runner` (6.4b); liefern `False`, wenn nichts zu tun war (läuft bereits bzw. läuft nicht).
- **Ansichten:** `snapshot()` (Geräte, Pumpe, Fütterung, Wasserwechsel, Failsafe, Fehlerzustand; je Gerät und Pumpe die Markierungen für Wasserwechsel/Fütterung und `hold`, den Modus, der das Ziel gerade hält), `events()` und `timeline()` fürs Protokoll.
- **Hook `on_change(key, on, source, user)`:** in `main.py` gesetzt; meldet jeden Wechsel an Zeitplan, Vorrat, Heizungsregelung und `modes`.

### 6.4a `modes.py` – Geräte bei Wasserwechsel und Fütterung
Ziele sind `dev:<key>` für Geräte mit `off_waterchange`/`off_feeding` (immer aus) und `pump` mit `waterchange_percent`/`feeding_percent`. Der Zustand liegt im Speicher und als JSON in `settings.modes_state` (übersteht einen Neustart): `active` (laufende Modi mit Start und Benutzer), `holds` (Ziel → vorheriger Wert `prev`, Sollwert `value`, haltende Modi, `done`, `manual`) und `releasing` (Zurückschalten steht noch aus).
- **Start:** `note_change()` erkennt den Wechsel von `feeding`/`waterchange` (auch von außen) und startet eine Aufgabe; `tick()` im Zeitplan-Takt holt verpasste Starts und Enden nach (z. B. während eines Neustarts). Beim Start wird `prev` gemerkt und das Ziel geschaltet (Quelle `wasserwechsel` bzw. `fuetterung`, Benutzer des Modus). Scheitert das Schalten, versucht `tick()` es erneut, solange der Modus läuft. `settle()` wartet auf laufende Moduswechsel; `POST /api/waterchange` und `/api/feeding` antworten erst danach, Szenen führen ihre übrigen Aktionen erst danach aus.
- **Halten:** `held()` sperrt die Ziele für Zeitpläne und Intervalle (`Scheduler.tick`), automatisch ausgelöste Szenen (`scenes.run` ohne Benutzer) und das Zurückstellen am Szenenende. Hält das Ziel schon der andere Modus, wird nur der Modus ergänzt (Pumpe: der kleinere Wert gilt). Schaltet jemand ein gehaltenes Gerät (Quelle nicht `wasserwechsel`/`fuetterung`), wird es `manual` und bleibt am Ende so. Die Heizungsregelung wartet, solange die Fütterung ihren Heizstab hält (Zustand `feeding`); beim Wasserwechsel greift sie ohnehin nicht ein.
- **Ende:** Ein Ziel wird erst frei, wenn kein Modus es mehr hält. Zurückgestellt wird nur, was der Modus selbst geschaltet hat und noch im Sollzustand ist: Heizstab der Regelung → die Regelung entscheidet; Gerät mit Zeitplan → Übersteuerung löschen, `Scheduler.tick()` stellt den Plan her; Pumpe mit Pumpenplan → `tick_pump()`; sonst `prev` (vorher aus bleibt aus). Scheitert das Zurückschalten, versucht `tick()` es bis zu 30 Minuten lang erneut.
- **Hängende Fütterung** (nur ohne `feeding.managed`): Meldet ioBroker die Fütterung länger als 60 Minuten als aktiv, gibt `tick()` ihre Ziele trotzdem frei (wie beim Ende) und `Notifier.gather()` meldet `feed:long` (Kategorie `system`).
- **Einstellungen:** Die Felder `off_waterchange`/`off_feeding`, `waterchange_percent`/`feeding_percent` und `managed`/`duration_min` gelten sofort (`api_settings.HOT_FIELDS`), obwohl `devices`, `pump`, `feeding` und `waterchange` sonst einen Neustart brauchen; ein unverändert gespeicherter Neustart-Abschnitt verlangt keinen Neustart mehr.

### 6.4b `mode_runner.py` – Fütterung und Wasserwechsel ohne ioBroker-Skript
Mit `feeding.managed` bzw. `waterchange.managed` führt die App den Ablauf selbst, ein ioBroker-Skript ist nicht mehr nötig. Der Zustand liegt als JSON in `settings.mode_runs`: `runs` (laufender Modus mit `since`, `until` (nur Fütterung) und Benutzer), `ended` (letztes Ende) und `seen` (zuletzt gesehener oder geschriebener Wert des Triggers).
- **Abgleich:** `controls.refresh()` liest dann auch die Trigger und ruft `sync()`. Weicht der Trigger von `seen` ab, hat ihn jemand in ioBroker geändert (VIS, Taster): Start bzw. Ende (Quelle `extern`). Verglichen wird mit `seen`, nicht mit dem Zustand, damit ein nicht geschriebener Trigger nicht als Abbruch gilt; erneutes Auslösen startet die Zeit nicht neu. Danach gelten `feed_active`/`feed_remaining`/`wc_active`/`wc_changed` aus dem Zustand der App, und Aktiv-Status, Trigger und Restzeit werden in ioBroker nachgeführt (`ack: true`, Restzeit höchstens alle 5 Sekunden, nur vorhandene Datenpunkte, Fehler holt der nächste Durchlauf nach).
- **Befehle:** `Controls.feeding()`/`waterchange()` rufen `command()` und dann `refresh()`; das Schaltprotokoll zeigt Quelle und Benutzer wie bisher. Die Fütterung endet nach `duration_min` Minuten (Quelle `app`), der Wasserwechsel nie von selbst.
- **Neustart und Ausfall:** Der Zustand übersteht einen Neustart; eine inzwischen abgelaufene Fütterung endet beim ersten Abgleich. Ist ioBroker nicht erreichbar, gilt der Zustand der App trotzdem (`apply_offline`), die Fütterung endet pünktlich, die Datenpunkte folgen, sobald ioBroker wieder antwortet.
- **Umschalten:** Beim Einschalten übernimmt `sync()` einen in ioBroker laufenden Modus (Beginn = `lc` des Aktiv-Status). Beim Ausschalten wird der gemerkte Zustand verworfen.

### 6.4c `smartdrift.py` – Strömungspumpe über den SmartDrift-Adapter (ab 2.28.0)
Mit `pump.interface: smartdrift` liest `controls.refresh()` statt `speed_id` die Datenpunkte der Instanz (`STATES`: `info.connection`, `control.power`, `control.flow`, `control.mode`, `control.frequency`, `control.timer`, `control.feed`, `schedule.mode`, `schedule.flow`, `schedule.frequency`, `schedule.slots`, `faults.list`, `programs.active`, `programs.endsAt`, `programs.saved`) und hält sie als `Controls.pump_device` (`Status`).
- **Leistung** (`Status.speed`): `None`, solange die Instanz fehlt oder nicht mit der Pumpe verbunden ist (Pumpenplan, Szenen und `modes` greifen dann nicht ein bzw. holen es später nach); 0 bei ausgeschalteter Pumpe oder laufender Futterpause der Pumpe; bei laufendem eigenem Zeitplan dessen Leistung (`schedule.mode` 0 bzw. 5 = steht); sonst `control.flow`.
- **Befehle** (`commands`): Werte ≤ 0 → Zeitplan aus, `control.power = false`. Sonst nacheinander Futterpause aus, Zeitplan aus, `control.power = true`, `control.flow` (nach dem Ausschalten des Zeitplans immer, weil die Pumpe dessen Leistung behält). Was schon stimmt, wird nicht geschrieben; alle Befehle mit `ack: false`, der Adapter bestätigt mit `ack: true`. Wellenmodus und Frequenz bleiben unangetastet, außer der Zeitplan der Pumpe lief (dann wie gerade aus dem Zeitplan, ab 2.31.0).
- **Untergrenze:** `PumpCfg.clamp` macht aus 1–29 % 30 % (die Pumpe täte es sonst selbst, und `Scheduler.tick_pump` würde bei einem 20-%-Schritt jede Runde neu schreiben). `api_pump` lehnt neue Schritte von 1–29 % ab, `scenes.validate_actions` speichert sie als 30 %, `scenes.value` vergleicht mit dem geklemmten Wert.
- **Modus und Frequenz** (ab 2.30.0, `POST /api/pump/wave` mit `mode` 0–3 und/oder `frequency`): `Controls.set_wave` schreibt `wave_commands`. Läuft der eigene Zeitplan der Pumpe, wird er ausgeschaltet und danach Leistung (bzw. `control.power = false`, wenn der Zeitplan sie angehalten hatte), Modus und Frequenz so geschrieben, wie sie angezeigt waren. Frequenz 0–4 % wird zu 5 % (`clamp_frequency`). `Status.wave_mode`/`wave_frequency` liefern bei laufendem Zeitplan dessen Werte (`schedule.mode` zählt ab 1).
- **Spülen** (ab 2.30.0, `POST /api/pump/rinse` mit `start`): `Controls.rinse` schreibt `programs.rinse`; den Ablauf (konstant, danach Werte zurück) macht der Adapter. Leistung und Dauer liest `_read_rinse_settings` alle 10 Minuten aus `system.adapter.<instanz>` (`native.rinseFlow`/`rinseMinutes`). Solange ein Programm läuft (`pump_program()`), lehnen `set_speed`/`set_wave` mit 409 ab, `Scheduler.tick_pump` und `modes._switch` warten, Änderungen der Leistung zählen bis 30 s nach dem Ende nicht als „von außen“. `modes._start` und `scenes._run` (bei Pumpen-Aktion) rufen vorher `end_program()`, das das Programm beendet und bis zu 15 s wartet, bis `programs.active` leer ist. Im Schaltprotokoll ist `rinse` ein eigener Eintrag („Spülen“); endet es nach Ablauf, trägt es die Quelle des Starts.
- **Zeitplan der Pumpe** (ab 2.31.0): `schedule.slots` (JSON-Liste, bis 48 Einträge `{slot,start,end,mode,flow,frequency,waveForm,feedTime}`, Modi `off`/`classic`/`sine`/`random`/`constant`/`feed`) liest `Status.slots` über `smartdrift_plan.parse_slots`. Die reine Logik steht in `smartdrift_plan.py`: `timeline`/`gaps` (in Lücken und bei leerem Plan steht die Pumpe), `entry_at`/`next_change`, `steps_from_entries` (Einträge → Schritte „ab Uhrzeit“, Lücken als `off` mit `gap`), `entries_from_steps` (Schritte → lückenlose Einträge: Futterpause max. 60 Min., danach weiter wie der Schritt davor; Teilung an Mitternacht, letzter Eintrag endet 23:59, ein einzelner Eintrag 00:00–24:00) und `to_slots`. `Controls.write_slots` schreibt die Liste und wartet bis zu 10 s, bis der Adapter sie meldet (sonst 502). `resume_commands` (Futterpause aus, Pumpe ein, `control.timer = true`) bzw. `release_commands` (Zeitplan aus, Strömung/Modus/Frequenz wie gerade aus dem Zeitplan) nutzen `Controls.resume_schedule`/`release_schedule`. Setzt die App bei laufendem Zeitplan die Leistung (`commands`), schreibt sie ab 2.31.0 auch Modus und Frequenz wie gerade aus dem Zeitplan mit. Im Schaltprotokoll ist `pump_timer` („Zeitplan der Pumpe“) ein eigener Eintrag.
- **Betrieb „Pumpe“** (`Scheduler`, `pump_schedule_source = "pump"`): `compute_pump` liefert keinen Sollwert, `_tick_device` schaltet den Zeitplan der Pumpe wieder ein (Quelle `zeitplan`), sobald nichts ihn mehr erklärt: keine Übersteuerung (`dev_override`, endet beim nächsten Eintrag bzw. um Mitternacht), kein Programm des Adapters, keine Fütterung/kein Wasserwechsel, keine Szene mit Dauer (`pump_hold`), Plan nicht leer. Übersteuerung setzen `note_pump_change` (Quelle `app`, `wave` = Modus/Frequenz, `extern` nur mit `external_overrides`, solange der Zeitplan nicht läuft) und `_tick_device`, wenn der Zeitplan von außen ausgeschaltet wurde und `external_overrides` an ist. `modes` und `scenes` rufen am Ende `release_pump()` (App: `tick_pump`, Pumpe: Zeitplan sofort wieder an). `compute_device` liefert die Anzeige (`GET /api/pump/schedules` → `device`, `snapshot()["pump_device_schedule"]`) und merkt sich den Plan als Kopie (`pump_schedule_copy`) zum Wiederherstellen. Der Urlaubsbericht (`api_vacation.device_issues`) meldet einen ausgeschalteten Zeitplan, die Übersicht einen leeren bzw. ausgeschalteten.
- **Anzeige und Push:** `snapshot()["pump"]` hat `interface`, `floor` und `device` (gefunden, verbunden, Fehler übersetzt, eigener Zeitplan, Futterpause, Programm). Der Notifier meldet `pump:fault` (Stufe 2) und `pump:offline` (nach `connection_after_min`) in der Kategorie `notifications.pump`; ist ioBroker weg, gelten beide als unbekannt. `POST /api/settings/test-smartdrift` liest eine Instanz für „Adapter prüfen“. Der Demo-Modus simuliert den Adapter (`DemoIoBroker._smartdrift`).

### 6.5 `schedules.py` und `pump_plan.py` – Zeitpläne
**Reine Logik** (`schedules.py`): `is_active()`, `today_intervals()`, `next_change()` berechnen aus Plänen und lokaler Zeit den Soll-Zustand, die heutigen Fenster und den nächsten Schaltpunkt. Fenster über Mitternacht wirken auf den Folgetag, mehrere aktive Pläne eines Geräts werden vereinigt (ein Gerät ist an, wenn irgendein Fenster passt). Sonnenzeiten kommen aus `astral` (gecacht je Tag), ohne Standort oder bei Polartag/-nacht entfällt das Fenster. `_spans()` zerlegt ein Intervall-Fenster in seine Einschaltphasen; alle drei Funktionen rechnen nur noch mit diesen Phasen.

**Dienst** (`Scheduler`):
- Gerätezeitpläne gelten nur für Geräte mit `schedulable: true` und mindestens einem aktiven Plan. Ohne aktiven Plan schaltet die App das Gerät nie von selbst. Geräte, die eine Szene mit Dauer oder Wasserwechsel/Fütterung halten (`scenes.held()`, `modes.held()`), lässt `tick()` aus.
- `tick()` vergleicht Soll und Ist und schaltet bei Abweichung (Quelle `zeitplan`); ist der Ist-Zustand unbekannt, passiert nichts. So wird der Soll-Zustand nach Neustart, Stromausfall oder Verbindungsproblem wiederhergestellt.
- **Übersteuern:** `note_change()` merkt ein manuelles Schalten (Quelle `app`, bei `external_overrides: true` auch `extern`). Die Übersteuerung endet, sobald sich der Soll-Zustand ändert (nächster Schaltpunkt).
- **Pumpenplan** (`pump_plan.py`): `pump_percent()` sucht den zuletzt gültigen Schritt (bis zu 7 Tage zurück), `next_pump_change()` den nächsten, `day_curve()` liefert die Tageskurve fürs Diagramm. `tick_pump()` setzt die Drehzahl bei mehr als 1 % Abweichung; während Fütterung oder Wasserwechsel greift er nicht ein und stellt danach den Planwert wieder her. Übersteuerung wie bei Geräten.

### 6.6 `failsafe.py` – Übertemperatur-Schutz
Nur aktiv bei `failsafe.enabled` und wenn das Gerät (`Config.failsafe_device()`: der Heizstab der Regelung, sonst `failsafe.device`) in `devices` existiert. Läuft seit 2.9.0 im Takt der Heizungsregelung, die den Messwert einmal liest und an `Failsafe.tick(last)` übergibt:
- `temp ≥ max_temp` → ausgelöst (Grund `overtemp`).
- Optional: kein Messwert oder älter als `off_if_no_data_min` → ausgelöst (Grund `no_data`).
- Freigabe erst, wenn Messwerte vorliegen und `temp ≤ release_temp` (Hysterese).
- Solange ausgelöst, wird das Gerät ausgeschaltet (Quelle `failsafe`, bei Misserfolg im nächsten Durchlauf erneut) und jedes „An“ aus App und Zeitplan wird abgelehnt.

Der Schutz arbeitet nur, solange App, InfluxDB und ioBroker laufen, und ersetzt keinen Hardware-Schutz.

### 6.6a `heating.py`, `api_heating.py` – Heizungsregelung
`Heating.regulate(last, now)` arbeitet für `Config.heater_key()` (nur wenn `heating.device` in `devices` existiert) in dieser Reihenfolge:
1. Zustand unbekannt (ioBroker weg) → nichts tun.
2. Kein Messwert oder älter als `no_data_min` → ausschalten, Zustand `no_data` (Push `heating:no_data`).
3. An und länger als das Limit am Stück an → ausschalten, Sperre `lock` (Push `heating:runtime`). „An seit“ kommt aus dem ioBroker-Zeitstempel `lc`. Limit = `max_on_min`, oder `waterchange_max_on_min`, solange der Wasserwechsel-Modus läuft, er vor weniger als `waterchange_window_h` Stunden endete oder ein Wasserwechsel so kurz zurück eingetragen ist. Die Sperre endet bei Soll erreicht, nach `retry_after_min` oder über `POST /api/heating/resume`.
4. Failsafe ausgelöst, manuelle Pause (`note_change` bei Quelle `app`/`extern`, `manual_pause_min`), Wasserwechsel-Modus aktiv oder Heizstab von der Fütterung gehalten (`modes.reason`, Zustand `feeding`) → nicht eingreifen.
5. Zweipunktregler: aus und `temp < target − hysteresis` und mindestens `min_off_min` aus → an; an und `temp > target + hysteresis` und mindestens `min_on_min` an → aus. Quelle im Protokoll: `regelung`.

Laufzeitsperre (`lock`) und Pause (`pause_until`) speichert `save_state()` bei jeder Änderung als JSON in `settings.heating_state`; `run()` lädt sie mit `load_state()` vor dem ersten Takt (abgelaufene Pause fällt weg). Der Messwert kommt aus `temperature.current()`, also bei InfluxDB-Ausfall aus der Ersatzquelle. `snapshot()` steht in `/api/controls` unter `heating` (mit `source`). `periods()` liefert Heizphasen aus dem Schaltprotokoll (bzw. ioBroker-Log) für `GET /api/heating/periods` (max. 31 Tage, Diagramm) und `on_seconds()` für den Urlaubsbericht. Zeitpläne ignorieren das Gerät (`schedules.compute_status`, `api_schedules._check_device`).

### 6.7 `events.py` und `statelog.py` – Schaltprotokoll
`EventStore` (Protokoll `write`, `states_before`, `query`) mit `InfluxEventStore` (Measurement `device_state`) und `MemoryEventStore` (Demo, vorbefüllt mit einer Woche). Auswertung: `build_intervals()` macht aus Ereignissen Ein-Intervalle, `split_by_day()` summiert Stunden je lokalem Kalendertag.

`statelog.backfill()` liest für Geräte mit `state`-Messreihe die Zustandswechsel der letzten 14 Tage aus dem ioBroker-Log, reduziert wiederholte Werte auf echte Wechsel (`extract_transitions`) und schreibt jene mit Quelle `iobroker`, zu denen die App im Umkreis von 90 s kein eigenes Ereignis kennt. Lauf: 25 s nach dem Start, dann alle 6 Stunden.

### 6.8 `power.py` – Stromverbrauch
Verbraucher sind alle Geräte mit `power` oder `energy` sowie die Pumpe. Je Verbraucher:
- **Leistung:** letzter Wert; älter als 10 Minuten (`STALE_POWER_S`) gilt als „keine Daten“.
- **Energie:** aus dem Zähler. `difference(nonNegative: true)` bildet Tages- bzw. Stundensummen; Zählerrücksetzungen werden dadurch nicht als negativer Verbrauch gewertet. Einheit `Wh` wird mit 0,001 in kWh umgerechnet.
- `overview()` (20 s Cache) liefert Leistung gesamt, Zeiträume heute/gestern/7 Tage/Monat (kWh und Kosten), Monatsprognose (Hochrechnung auf den Monat ab dem 2. Tag) und die Tageswerte der letzten 30 Tage. `history()` liefert Leistungsverläufe.

### 6.9 `costs.py` – Kosten
`electricity_data()` (120 s Cache, 400 Tage Historie) liefert kWh und Kosten je Tag und Gerät: bei festem Preis Tages-kWh × Preis, bei dynamischem Preis Stunden-kWh × Preis der Stunde. `water_daily()` rechnet Wasserwechsel in Liter (oder Prozent × Beckeninhalt) und bewertet sie mit dem Preis zum Zeitpunkt des Wechsels (Wasser + Abwasser, in €/m³). `summarize()` fasst einen Zeitraum zusammen, `overview()` liefert Monate und Summen. Nicht enthalten: Salz, Aufbereiter und andere Betriebskosten.

### 6.10 `prices.py` – Preise
Preisarten `electricity` (€/kWh), `water` und `sewage` (€/m³). Je Art gilt entweder der **feste Preis** aus der Konfiguration oder ein **dynamischer Preis** aus einem ioBroker-Datenpunkt (`price_sources`; Strom optional in ct/kWh). Der `PriceBook`:
- übernimmt nur plausible Werte (0 bis `LIMITS`: Strom 10 €/kWh, Wasser/Abwasser 100 €/m³),
- schreibt jede **Preisänderung** als Punkt in die InfluxDB (`price`), damit Kosten später mit dem damals gültigen Preis berechnet werden können,
- liefert mit `steps()` den Preisverlauf; `price_at()` findet den zu einem Zeitpunkt gültigen Preis, mit dem festen Preis als Rückfall (vor Beginn der Aufzeichnung oder bei Ausfall).

### 6.11 `water.py`, `api_water.py`, `salt.py` – Wasserwerte
**Speicher:** `WaterStore` mit `SqlWaterStore` (Tabelle `water_values`), `InfluxWaterStore` (Measurement `water_values`, Tag `parameter`) und `MemoryWaterStore` (Demo). `get_store()` liefert im Demo-Modus den Speicher-Store, sonst nach der Übernahme `MirroredWaterStore`: Lesen aus SQLite; Schreiben und Löschen zuerst in SQLite, danach dieselbe Änderung in der InfluxDB (best effort: ein Fehler dort wird nur protokolliert, der Wert ist trotzdem gespeichert). Vor der Übernahme gilt wie bis 2.16 die InfluxDB.

**Übernahme (`import_from_influx`, einmalig):** `water.import_loop` liest nach dem Start alle Werte (`range(start: 0)`), übernimmt die fehlenden (`add_missing`, gleicher Parameter und Zeitpunkt bleibt) und setzt `settings.water_values_imported`. Danach liest es die InfluxDB ein zweites Mal, damit nichts fehlt, was während der Übernahme noch direkt dort landete. Ist die InfluxDB nicht erreichbar, folgt alle 10 Minuten ein neuer Versuch (`IMPORT_RETRY_S`); bis dahin bleibt die InfluxDB der Speicher.

**Bewertung (`value_status`):** *ok* im Sollbereich; *warn* bis 25 % der Bereichsbreite daneben (bei Bereich ohne Breite, z. B. 0 mg/l, ein kleiner fester Spielraum; bei einseitigen Grenzen 10 % des Grenzwerts, mindestens 0,1); darüber *alarm*.

**Erinnerung (`reminder`):** fällig = letzter Eintrag + Intervall. *Überfällig* nach Ablauf (oder wenn nie erfasst), *bald fällig* in den letzten 15 % des Intervalls (mindestens 1 Tag), sonst *ok*.

**`/api/water/reminders`** vereint Messungen, Wasserwechsel und Wartung zu einer Liste (sortiert nach Dringlichkeit und Fälligkeit) und ergänzt Hinweise zu Werten außerhalb des Sollbereichs, sofern der letzte Wert höchstens 14 Tage alt ist.

**Salzrechner (`salt.py`):**
- *Einzelsalz:* Nach dem Wechsel liegt der Wert bei `mix = ((V − Vw)·ist + Vw·Leitung) / V`. Die fehlende Härte ist `V·(Ziel − ist) + Vw·(ist − Leitung)` (nie negativ), die Salzmenge `fehlend · m_ref / (V_ref · Δ_ref)`. Das Ergebnis enthält zusätzlich die Wirkung auf den jeweils anderen Wert (Salz hebt KH und GH gleichzeitig).
- *Zwei Salze (`_combo`):* gesucht sind Mengen *x* (Salz 1) und *y* (Salz 2) mit `x·a_kh + y·b_kh = ΔKH` und `x·a_gh + y·b_gh = ΔGH` (a, b = °dH je Gramm im ganzen Becken). Das 2×2-System wird per Determinante gelöst. Sind beide Mengen nichtnegativ, ist die Lösung **exakt** (`exact: true`). Sonst, oder bei zu ähnlichen Salzen (Determinante ≈ 0), wird die beste nichtnegative Näherung mit kleinstem quadratischem Fehler in °dH gewählt (`exact: false`). Fehlende Eingaben werden als Liste `missing` gemeldet.
- Fehlende KH/GH-Vorwerte ergänzt die API aus der letzten Messung.

### 6.11a `labcom.py` – Wasserwerte aus der LabCom-Cloud
GraphQL per POST an `https://backend.labcom.cloud/graphql`, der Token unverändert im Header `Authorization`, keine Weiterleitungen, höchstens 60 s je Abruf. Eine Abfrage: `CloudAccount { Accounts(id: [n]) { id forename surname Measurements(from: <Unix-Sekunden>) { id parameter unit value ideal_low ideal_high timestamp } } }`, zurück bis `LOOKBACK_DAYS` (1095). Die Schnittstelle ist nicht öffentlich dokumentiert; Felder und Anmeldung folgen den bestehenden Clients für ioBroker und Home Assistant.

- **Auswahl (`judge`):** neueste Messung je Parametername, dazu die neueste mit brauchbarem Zahlenwert. Mehr als 5 Minuten in der Zukunft zählt noch nicht.
- **Außerhalb des Messbereichs (`range_issue`):** Text (`OVERRANGE`, `UNDERRANGE`, `>…`, `<…`) oder Zahl: Das Photometer schreibt 1000000 bzw. -1000000 (Hersteller: „PoolLab 2.0 WSAPI reference“, 7.2.1), LabCom kann sie in die Einheit umgerechnet liefern (°dH: rund 56028). Deshalb zählt ab `OUT_OF_RANGE` je Art der Einheit alles als außerhalb (z. B. 100 g/l). `apply` entfernt dazu passende Werte, die 2.32.0 noch übernommen hatte (`_drop_out_of_range`), von Hand berichtigte bleiben. Mit `under_zero` gilt „unter dem Messbereich“ als Messwert 0 (`Measurement.usable`), ohne Umrechnung der Einheit. Den Hinweis auf der Kachel liefert `param_view` nur, solange in der App kein neuerer Wert steht.
- **Skalierungsfaktor (`scale`):** multipliziert den umgerechneten Messwert, nicht die Grenzwerte. Eine Messung behält den Faktor, mit dem sie übernommen wurde (`labcom_readings.scale`); eine geänderte Umrechnung (`factor`) gilt auch für den letzten Wert.
- **Abgleich (`apply`):** schreibt über `water.get_store()` (also mit Kopie in die InfluxDB) nur, wenn sich Messungs-ID, Zeitpunkt oder umgerechneter Wert gegenüber `labcom_readings` geändert haben. Bei gleicher ID mit neuem Zeitpunkt oder wenn die übernommene Messung in LabCom fehlt und eine ältere die letzte ist, wird der alte Eintrag gelöscht, sofern er in der App noch unverändert ist (`_holds`). Steht die ältere Messung schon in der App, bleibt sie, wie sie dort ist.
- **Einheiten (`auto_factor`):** Art und Faktor je Einheit; Masse ↔ Härte über 17,848 mg/l CaCO₃ je °dH. `None` = nicht umrechenbar, dann nur mit `factor` aus der Zuordnung.
- **Grenzwerte (`limits`):** `ideal_low`/`ideal_high` der neuesten Messung, umgerechnet; leer, 0–0 oder verdreht zählt als nicht gepflegt. Alle Auswertungen in `api_water.py` nehmen `labcom.limits(p)`; `/water/parameters` liefert die geltenden als `target_*`, die eigenen als `own` und `limits_source` (`app`/`labcom`).
- **Fehler:** `LabcomError` mit `kind`; der letzte Stand und die Grenzwerte bleiben stehen, nächster Versuch nach dem Intervall, bei 429 nach `Retry-After`.

### 6.12 `notifier.py` und `push.py` – Benachrichtigungen
**Notifier (jede Minute):** `gather()` ermittelt die aktuellen Meldungen mit Kategorie, Titel, Text und Ziel-Seite:

| Schlüssel | Kategorie | Auslöser |
|---|---|---|
| `temp:stale` | `temperature` | Messwert älter als `stale_after_min` oder gar kein Wert in 7 Tagen |
| `temp` | `temperature` | außerhalb des Bereichs, Stufe 1 bis / Stufe 2 über `warn_margin` (mit Hysterese) |
| `down:influx` | `connection` | InfluxDB länger als `connection_after_min` nicht erreichbar |
| `down:iobroker` | `connection` | ioBroker länger als `connection_after_min` nicht erreichbar |
| `failsafe` | `failsafe` | Sicherheitsabschaltung aktiv |
| `wc:long` | `waterchange_mode` | Wasserwechsel-Modus länger als 2 Stunden aktiv (nennt die Geräte, die er noch aus hält) |
| `feed:long` | `system` | Fütterung laut ioBroker länger als 60 Minuten aktiv, Geräte wurden trotzdem zurückgeschaltet (nur ohne `feeding.managed`) |
| `wv:<Parameter>:<Zeitpunkt>` | `water_values` | Wasserwert außerhalb des Sollbereichs (je Messung) |
| `system:tasks` | `system` | eine Hintergrundaufgabe hängt (`watchdog.stuck()`), Stufe Alarm |
| `system:backup` | `system` | letzte automatische Sicherung oder ihre Kopie fehlgeschlagen |

Eine Meldung wird gesendet, sobald sie auftritt, und nach `repeat_hours` wiederholt, solange sie anhält. Steigt ihre Stufe (Temperatur knapp außerhalb → Alarm), wird sofort gemeldet; sinkt sie, nicht. Verschwindet der Zustand, wird der Merker gelöscht und – bei `all_clear` – eine Entwarnung mit demselben Push-Tag gesendet (ersetzt die Alarmmeldung auf dem Gerät; nicht für Wasserwerte und Wasserwechsel-Modus). Schlüssel, deren Zustand gerade nicht ermittelbar ist (Temperatur bei InfluxDB-Ausfall ohne Ersatzquelle), bleiben unverändert. Mit Ersatzquelle prüft der Notifier die Temperatur auch während eines InfluxDB-Ausfalls; `down:influx` weist dann darauf hin, dass die Werte aus ioBroker kommen. Kategorien lassen sich einzeln abschalten.

**Sprache je Empfänger:** `gather()` läuft zuerst in der Serversprache; haben Empfänger eine andere Sprache (`push.recipient_languages()`), läuft es für jede davon noch einmal unter `i18n.use(lang)` (nur wenn überhaupt eine Kategorie aktiv ist). Die Meldungen werden als Funktionen an `push.send_all` übergeben und dort je Sprache erzeugt; dasselbe gilt für Entwarnung, Wartung, Vorrat, Übersicht und Urlaub. Das Ermitteln ist ohne Nebenwirkung und nutzt die Caches aus 6.2.

**Wasserwechsel-Pause (`temp_alarm_pause`):** Mit `waterchange_temp_pause` (Standard an) ruht `temp`, solange der Wasserwechsel-Modus läuft und danach `waterchange_temp_after_min` Minuten (Standard 30, 0–240). Das Ende ist der ioBroker-Zeitstempel `lc` des Status-Datenpunkts bzw. mit `waterchange.managed` das von der App gemerkte Ende (übersteht beides einen Neustart) bzw. `Controls.wc_last_active`, der letzte Moment, in dem die App den Modus aktiv gesehen hat; ist der Modus unbekannt (ioBroker weg), gilt mindestens eine Schonfrist von 5 Minuten. Während der Pause steht `temp` in `unknown` und die Stufe bleibt eingefroren: ein schon gemeldeter Alarm bleibt stehen, es gibt weder neue Alarme noch eine Entwarnung. `temp:stale`, Sicherheitsabschaltung und Heizungsregelung sind nicht betroffen. `wc:long` erwähnt die Pause, `/api/dashboard` liefert sie als `temperature.alarm_pause` (`{until}` in ms, `null` = solange der Modus läuft) und lässt dann den roten Temperaturhinweis weg.

**Sensorausfall (ab 2.27.0):** `temp:sensor` (Kategorie `temperature`, Stufe Alarm) und `temp:link` (Kategorie `connection`) aus `sensor_watch`, gemeldet erst nach `temperature_source.notify_after_min`; siehe 6.2a.

**Alarm-Historie (`alarm_log.py`, ab 2.26.0):** `Notifier.history()` übergibt nach jedem `gather()` die Lage an `alarm_log.record()`, auch ohne Push-Abo und unabhängig von den Kategorie-Schaltern (Push sendet der Notifier weiterhin nur mit Abonnement). Erfasst werden die Schlüssel aus `alarm_log.KINDS`: `temp` (Art `temp`), `temp:stale` und `temp:sensor` (`sensor`, Ursache in `dir`), `temp:link` (`connection`), `down:influx`/`down:iobroker` (`connection`), `failsafe`, `heating:no_data`, `heating:runtime` (`heating`); Wasserwerte, `wc:long`, `feed:long` und `system:*` nicht. Je Alarm und Stufe ein Abschnitt in `alarm_periods`: neuer Alarm → Start (bei Verbindungen `io_down_since`/`influx_down_since`, beim veralteten Messwert dessen Zeitpunkt, bei Failsafe/Heizung deren `since`; nie vor dem Ende des vorigen Abschnitts desselben Schlüssels), andere Stufe oder Richtung → Ende `change` und nahtlos neuer Abschnitt, vorbei → Ende `clear`, in `unknown` → läuft weiter. Bei der Temperatur werden Richtung (`low` unterhalb der Bereichsmitte) und Extremwert (`peak`) mitgeschrieben. Wasserwechsel-Pause: ein offener `temp`-Abschnitt endet mit `pause` beim Start des Modus (`wc_changed`, sonst jetzt), während der Pause entsteht keiner. Lag der letzte Durchlauf länger als 5 Minuten zurück (`GAP_S`: Neustart, Dienst hing), endet ein vorbeigegangener Alarm mit `restart` bei `last_seen`; ein noch bestehender läuft weiter. `alarm_log.periods()` liefert die Abschnitte eines Zeitraums, offene mit `running` bis jetzt (bzw. bis `last_seen`, wenn der Dienst sie länger nicht gesehen hat). Demo: `seed_demo()` rechnet mit `temp_level` über den Demo-Heizstab-Ausfall (`demo_cold_window`, Temperaturknick in `DemoProvider._cold_effect`) und legt eine ioBroker-Störung an (`demo_outage`).

**Hysterese (`temp_level`):** Die Temperaturstufe 0/1/2 wird erst verlassen, wenn der Wert um `hysteresis_c` wieder auf der besseren Seite der jeweiligen Schwelle liegt (z. B. max 27 °C, Hysterese 0,3: Alarm ab 27,0x °C, Ende erst unter 26,7 °C).

**Wartung (`maintenance_due`, Kategorie `reminders`):** Je Aufgabe einmal beim Voralarm („bald fällig“, Hinweis auf Materialbeschaffung) und einmal bei Überfälligkeit. Die Merker `notified_pre`/`notified_due` speichern die Fälligkeit, für die gemeldet wurde; nach „Erledigt“ verschiebt sich die Fälligkeit und die Meldungen sind wieder möglich.

**Tägliche Übersicht (`digest`):** einmal täglich ab `reminder_time` (lokal) eine Sammelmeldung aller nicht-„ok“-Aufgaben.

**Push (`push.py`):** Web Push mit VAPID. Das Schlüsselpaar wird beim ersten Bedarf erzeugt und in `settings` abgelegt. Als Absender dient `notifications.contact` (E-Mail oder https-Adresse). `send_all(title, body, …)` nimmt Texte oder Funktionen, die den Text in der aktiven Sprache liefern, und baut die Nachricht je Sprache der Empfänger (Sprache des Kontos, sonst Serversprache). Es sendet an alle Abonnements (TTL 1 Stunde, Zeitlimit 10 s je Abonnement) und entfernt ungültige; ein Fehler bei einem Abonnement (Netz, Zeitüberschreitung) hält die übrigen nicht auf. Rückgabe ist die Zahl der Zustellungen. Alarme gehen mit `Urgency: high`. Erreicht ein Alarm kein Gerät, merkt sich der Notifier ihn nicht als gesendet und versucht es nach 5 Minuten erneut (`RETRY_S`). `/push/subscribe` nimmt nur https-Adressen bekannter Push-Dienste an (`push.PUSH_HOSTS`: FCM, Mozilla, Apple, Windows), sonst 422.

### 6.12a `whatsapp.py` – WhatsApp über OpenWA
Zweiter, optionaler Kanal neben Push über eine selbst betriebene [OpenWA](https://github.com/rmyndharis/OpenWA)-Instanz (REST-API unter `<url>/api`, Anmeldung mit Header `X-API-Key`, der Token steht nie in einer URL). Genutzt werden `POST /sessions/{id}/messages/send-text` (`{chatId, text}`, höchstens 4096 Zeichen, Header `Idempotency-Key`), `GET /sessions/{id}` (Status, `ready` = verbunden), `GET /sessions` und `GET /sessions/{id}/groups` (Auswahl in den Einstellungen) sowie `GET /sessions/{id}/contacts/check/{nummer}` (Test). Weiterleitungen werden nicht verfolgt; Zeitlimit 20 s (OpenWA simuliert vor dem Senden bis zu 5 s Tippen), Verbindungsaufbau 5 s.

- **Einreihen:** `enqueue(key, title, body, icon, clear)` legt eine Meldung in die Warteschlange (nur wenn `enabled()`); eine neuere Meldung mit demselben Schlüssel ersetzt die wartende, eine Entwarnung für einen noch wartenden Alarm streicht beide. `wants(category)` sagt, ob eine Kategorie per WhatsApp rausgeht. Aufrufer: der Notifier (Alarme, Entwarnung, Wartung, Vorrat, Übersicht über `Notifier.send`) und der Urlaubsmodus (`api_vacation`).
- **Versand (`Sender`, eigene Hintergrundaufgabe `whatsapp`):** Meldungen, die seit `BUNDLE_S` (3 s) warten, gehen als eine Nachricht raus (`message_text`: eine Meldung `<Zeichen> *<Titel der App>: <Titel>*` plus Text, mehrere als Liste; zu lang = gekürzt mit „… und n weitere Meldungen“). Text in der Serversprache. Höchstens `max_per_hour` Nachrichten in 60 Minuten, danach sammelt sich der Rest. Fehler `unreachable`, `timeout`, `not_ready`, `server` und `pacing` (429, `retryAfterSeconds`) werden mit demselben Idempotency-Key wiederholt (`BACKOFF_S` 1, 2, 5, 10, dann 15 Minuten) bis `GIVE_UP_S` (1 Stunde); Token-, Rechte- und Formatfehler sofort nicht. 409 `IDEMPOTENCY_OUTCOME_UNKNOWN` = unklar, ob gesendet, wird nicht wiederholt. Die letzten 20 Nachrichten mit Zustand (`sent`, `retry`, `failed`, `unclear`, `test`) zeigt die Einstellungsseite. Die Warteschlange liegt nur im Speicher.
- **Überwachung:** Mit `monitor` prüft `check()` alle 5 Minuten (und sofort nach geänderter URL/Sitzung/Empfänger) `GET /sessions/{id}`. `problem()` liefert eine Störung, die der Notifier als `whatsapp:down` (Kategorie `system`, nur Push, nie per WhatsApp) nach `monitor_after_min` meldet, sofort bei einer endgültig verlorenen Nachricht; Entwarnung bei `all_clear`. Solange der Zustand noch nicht geprüft ist, steht der Schlüssel in `unknown`.
- **Token:** `set_token()` prüft das Format (8–1000 druckbare Zeichen ohne Leerzeichen) und speichert ihn mit Fernet verschlüsselt in `settings` (`openwa_token`), dazu `openwa_token_host` = `host:port` der URL. `token_for(url)` gibt ihn nur für denselben Server zurück, `AQUARIUM_OPENWA_TOKEN` hat Vorrang. `token_info()` liefert nur `set`, `source` (`env`/`db`), `hint` (`…` + letzte 4 Zeichen, ab 16 Zeichen), `other_host` und `unreadable` (mit anderem Secret Key verschlüsselt, z. B. nach Wiederherstellen einer fremden Sicherung). Der Token steht in keiner API-Antwort und keinem Log; Fehlertexte von httpx werden nur mit dem Typnamen weitergegeben.
- **Einstellungsseite:** `probe_sessions`, `probe_groups` und `run_test` (Schritte `reach`, `token`, `session`, `target`, `send`; erkennt, wenn der Empfänger die Nummer der Sitzung selbst ist; 403 beim Nummern-Check = Schlüssel auf Chats beschränkt, kein Fehler). Gespeichert wird ein eingeschalteter Abschnitt nur, wenn für den Server ein Token vorliegt (`api_settings._check`).
- **Demo:** Ohne eigenen Abschnitt `openwa` ist WhatsApp vorbelegt (`DEMO_URL`, `DEMO_SESSION`, Empfänger `491711234567@c.us`, noch aus); `_demo` simuliert OpenWA per `httpx.MockTransport` (Sitzung „aquarium“, Gruppe „Aquarium-Alarm“), Token `demo`.

### 6.13 `api_maintenance.py` – Wartung
Zustand je Aufgabe über die Fälligkeitslogik von 6.11. Mit Voralarm gilt *bald fällig* ab `pre_alert_days` Tagen vor der Fälligkeit (statt der 15-%-Regel), *überfällig* nach Ablauf. Beim Anlegen kann der Zeitpunkt der letzten Erledigung angegeben werden. `reminder_items()` liefert die Aufgaben in der gleichen Form wie die Messwert-Erinnerungen (Art `maintenance`), damit Übersicht, Menü-Badge und Push einheitlich arbeiten.

### 6.14 `config.py`, `auth.py`, `i18n.py`
Siehe Abschnitte 5, 10 und 9.

### 6.15 `watchdog.py` – Lebenszeichen
Jede Hintergrundaufgabe ruft nach jedem Durchlauf `beat(name)` (`polling`, `scheduler`, `heating`, `notifier`, `supplies`, `backup`, `whatsapp`). `status()` vergleicht die Zeit seit dem letzten Durchlauf mit einer Frist je Aufgabe (`_limits()`: Polling 6 Takte, Scheduler und Heizung 4 Takte, jeweils mindestens 2 Minuten; Notifier, Vorrat und Sicherung 5 Minuten, WhatsApp-Versand 2 Minuten). Direkt nach dem Start gelten Aufgaben ohne Durchlauf noch 2 Minuten zusätzlich als in Ordnung (`STARTUP_GRACE_S`). Genutzt wird das an drei Stellen:

- `GET /api/health` (öffentlich, ohne Anmeldung) liefert `{ok, tasks: {name: true/false}}` und Status 503, wenn eine Aufgabe hängt. Der Docker-`HEALTHCHECK` und `deploy/deploy.sh` fragen diese Route ab.
- Der Notifier meldet hängende Aufgaben als `system:tasks` (siehe 6.12).
- `run()` sendet alle `heartbeat.interval_s` Sekunden ein Lebenszeichen, aber nur, wenn keine Aufgabe hängt: `GET` auf `heartbeat.url` (Zeitlimit 10 s, Weiterleitungen erlaubt, Status ab 400 = Fehler) und/oder die aktuelle Zeit in ms in `heartbeat.iobroker_state`. Bleibt es aus (App abgestürzt, hängt, Rechner aus), schlägt der externe Wächter Alarm, z. B. healthchecks.io, Uptime Kuma (Monitor-Typ „Push“) oder ein ioBroker-Skript, das das Alter des Datenpunkts prüft. Das Ergebnis des letzten Versuchs steht in `last_ping` und unter Einstellungen → System.

---

## 7. REST-API

Basis: `/api`. Interaktive Dokumentation (Swagger UI) unter `/api/docs` und OpenAPI-Schema unter `/api/openapi.json` nur mit `app.api_docs: true` (Standard aus, sonst 404). Alle Routen außer den öffentlichen verlangen `Authorization: Bearer <Token>` (bei Gastzugang dürfen Gäste lesen). Lesen (GET) braucht mindestens Viewer, Schreiben mindestens User; Einstellungen, System und `/users` nur Admin. Ausnahmen für Viewer: Push für das eigene Gerät, Salzrechner, eigenes Passwort und eigene Geräte. Fehlende Rolle → 403. Zeiten sind Millisekunden seit 1970 (UTC). Fehler kommen als `{"detail": "…"}` in der aktiven Sprache.

### Öffentlich
| Methode | Pfad | Zweck |
|---|---|---|
| GET | `/auth/status` | `{authenticated, user, role, guest_access, title, version}` |
| POST | `/auth/login` | `{username, password}` → `{token, user}`; 401 bei falschen Daten, 429 bei Sperre |
| POST | `/auth/logout` | Widerruft das mitgeschickte Token (ohne gültiges Token ohne Wirkung) |
| GET | `/health` | Lebenszeichen: `{ok, tasks}`, 503 wenn eine Hintergrundaufgabe hängt (siehe 6.15) |

### Anmeldung (angemeldet)
| Methode | Pfad | Zweck |
|---|---|---|
| GET | `/auth/me` | Eigenes Konto `{id, username, role, must_change_password}` |
| POST | `/auth/password` | `{current, new}` – eigenes Passwort ändern, meldet die anderen Geräte des Kontos ab |
| GET | `/auth/sessions?all_users=false` | Eigene Geräte `[{id, user, user_agent, created, last_seen, expires, current}]`; Admin mit `all_users=true` alle (leer für Gäste) |
| DELETE | `/auth/sessions/{id}` | Ein Gerät abmelden (eigenes; Admin jedes); 404, wenn unbekannt |
| DELETE | `/auth/sessions?keep_current=true` | Alle anderen eigenen Geräte abmelden (`false`: auch dieses) → `{revoked}` |

### Benutzerverwaltung (Admin)
| Methode | Pfad | Zweck |
|---|---|---|
| GET | `/users` | `{users, guest_access, roles, min_password}` |
| POST | `/users` | `{username, password, role}` → Konto (muss Passwort beim ersten Anmelden ändern); 409 bei vergebenem oder gesperrtem Namen |
| PUT | `/users/{id}` | `{role?, active?}`; 409 für eigenes Konto bzw. letzten Admin |
| POST | `/users/{id}/password` | `{password}` – zurücksetzen, meldet ab, erzwingt Änderung |
| DELETE | `/users/{id}` | Löschen (Name bleibt gesperrt) |
| PUT | `/users/guest-access` | `{enabled}` – Gastzugang |

### Übersicht und Temperatur
| Methode | Pfad | Zweck |
|---|---|---|
| GET | `/dashboard` | Temperatur mit Status/Trend/Statistik, 24-h-Verlauf, Warnungen |
| GET | `/temperature/history?range=6h\|24h\|7d\|30d\|90d` oder `?start=&end=` | Verlauf mit Statistik und Fensterbreite |
| GET | `/alarms/markers?start=&end=` | Alarm-Abschnitte für das Diagramm: `alarms` mit `key`, `kind` (`temp`/`sensor`/`connection`/`heating`), `level`, `dir`, `start`, `end` (ms; laufende bis jetzt), `running`, `peak` (°C), `ended` |

### Steuerung und Protokoll
| Methode | Pfad | Zweck |
|---|---|---|
| GET | `/controls` | Zustand aller Geräte, Pumpe, Fütterung, Wasserwechsel-Modus, Failsafe |
| POST | `/devices/{key}/state` | `{on}`; 404 unbekannt, 409 durch Failsafe gesperrt, 502 ioBroker |
| POST | `/pump/speed` | `{percent}` 0–100 |
| POST | `/feeding` | `{start}` |
| POST | `/waterchange` | `{start}` |
| GET | `/log/timeline?range=24h\|7d\|30d` | Zeitleiste, Laufzeiten |
| GET | `/log/events?range=&device=&limit=` | Ereignisliste (limit 1–1000) |

### Zeitpläne
| Methode | Pfad | Zweck |
|---|---|---|
| GET / POST | `/schedules` | Gerätezeitpläne auflisten / anlegen |
| PUT / DELETE | `/schedules/{id}` | ändern / löschen |
| GET / POST | `/pump/schedules` | Pumpenpläne auflisten / anlegen |
| PUT / DELETE | `/pump/schedules/{id}` | ändern / löschen |
| PUT | `/pump/schedule-source` | `{source: "app"\|"pump", force}`; „pump“ mit leerem Plan 422, mit Lücken ohne `force` 422 (ab 2.31.0) |
| POST | `/pump/device-schedule/check` | `{steps}` prüfen, liefert die Einträge, wie sie in die Pumpe kämen (`count`, `max`, `slots`) |
| PUT | `/pump/device-schedule` | `{steps}` in die Pumpe schreiben; 502, wenn der Adapter sie nicht übernimmt |
| POST | `/pump/device-schedule/restore` | zuletzt geschriebenen Plan aus der Kopie der App zurückschreiben |
| POST | `/pump/device-schedule/resume` | „Zurück zum Zeitplan“: Zeitplan der Pumpe sofort wieder an (409, wenn nicht gewählt) |

### Strom und Kosten
| Methode | Pfad | Zweck |
|---|---|---|
| GET | `/power/overview` | Leistung, Zeiträume, Prognose, Tageswerte |
| GET | `/power/history?range=24h\|7d\|30d` | Leistungsverlauf |
| GET | `/costs/overview` | Kosten je Zeitraum und Monat |
| GET | `/costs/range?start=&end=` | Kosten eines Zeitraums (Datum, höchstens 399 Tage zurück) |

### Wasser
| Methode | Pfad | Zweck |
|---|---|---|
| GET / POST | `/water/parameters` | Parameter auflisten (mit letztem Wert, Status, Erinnerung) / anlegen |
| PUT / DELETE | `/water/parameters/{key}` | ändern / löschen |
| POST | `/water/values` | Messwerte eintragen |
| PUT / DELETE | `/water/values/{key}/{t}` | Messwert korrigieren / löschen |
| GET | `/water/values/{key}?range=30d\|90d\|1y\|all` | Verlauf eines Parameters |
| GET | `/water/entries` | letzte Einträge |
| GET / POST | `/water/changes` | Wasserwechsel auflisten / eintragen |
| DELETE | `/water/changes/{id}` | löschen |
| PUT | `/water/settings` | Intervall der Wasserwechsel-Erinnerung |
| GET | `/water/reminders` | Fälligkeiten (Messung, Wasserwechsel, Wartung) und Hinweise |
| GET | `/water/labcom` | LabCom: an/aus, letzter Abruf, Fehler |
| POST | `/water/labcom/refresh` | jetzt abrufen (fragt LabCom höchstens alle 15 s) |
| POST | `/water/salt-calc` | Salzrechner; Eingabe Liter, optional KH/GH vorher und Ziele |

### Wartung
| Methode | Pfad | Zweck |
|---|---|---|
| GET / POST | `/maintenance` | Aufgaben auflisten / anlegen |
| PUT / DELETE | `/maintenance/{id}` | ändern / löschen |
| POST | `/maintenance/{id}/done` | als erledigt eintragen (`t` optional, `note`) |
| DELETE | `/maintenance/{id}/log/{log_id}` | Erledigt-Eintrag löschen |

### Benachrichtigungen
| Methode | Pfad | Zweck |
|---|---|---|
| GET | `/push/config` | öffentlicher VAPID-Schlüssel, Zahl der Abonnements, ob dieses Gerät abonniert hat, ob eine Kontaktadresse gesetzt ist |
| POST | `/push/subscribe` | Abonnement speichern (nur bekannte Push-Dienste, sonst 422) |
| POST | `/push/unsubscribe` | Abonnement entfernen |
| POST | `/push/test` | Testnachricht senden |

### Export (CSV)
| Methode | Pfad | Zweck |
|---|---|---|
| GET | `/export/temperature` | Temperatur; `range` (6h…90d) oder `start`/`end` (ISO, max. 366 Tage) |
| GET | `/export/water-values` | alle Messungen, `days` (Standard 1095) |
| GET | `/export/water-changes` | Wasserwechsel mit Kosten und Vorrat |
| GET | `/export/log` | Schaltprotokoll; `range` 24h/7d/30d/90d/1y, `device` |
| GET | `/export/maintenance` | erledigte Wartungsaufgaben |
| GET | `/export/costs` | Strom und Wasser je Tag; `start`/`end` (Datum, Standard letzte 365 Tage) |
| GET | `/export/supplies` | Vorrat-Buchungen |
| GET | `/export/supplies/stock` | Vorrat-Bestand |

### Einstellungen und System
| Methode | Pfad | Zweck |
|---|---|---|
| GET | `/settings` | alle Abschnitte, überschriebene Abschnitte, ungültige gespeicherte Abschnitte (`invalid`), Abschnitte mit Neustart, Systeminfos; `health` (Hintergrundaufgaben mit Alter und Frist) und `heartbeat` (letztes Lebenszeichen) |
| PUT | `/settings/{section}` | Abschnitt speichern (`{value}`); Antwort enthält `restart_required` |
| DELETE | `/settings/{section}` | auf `config.yaml` zurücksetzen |
| POST | `/settings/test-state` | ioBroker-Datenpunkt lesen |
| POST | `/settings/test-series` | InfluxDB-Messreihe prüfen |
| POST | `/settings/test-sensor` | Sensorüberwachung einmal prüfen (`{value: temperature_source}`): Temperatur, Online, Lebenszeichen, Direktabfrage, Hinweise |
| POST | `/settings/suggest-sensor` | Vorschläge aus dem Temperatur-Datenpunkt (`{state}`) |
| PUT | `/settings/openwa/token` | `{token, url}`: OpenWA-Token verschlüsselt speichern, gebunden an den Server der URL; Antwort ohne Token |
| DELETE | `/settings/openwa/token` | gespeicherten OpenWA-Token löschen |
| POST | `/settings/openwa/sessions` | Sitzungen in OpenWA (`{value: openwa, token?}`; ohne `token` der gespeicherte für diesen Server) |
| POST | `/settings/openwa/groups` | Gruppen der Sitzung zur Auswahl als Empfänger |
| POST | `/settings/openwa/test` | Server, Token, Sitzung und Empfänger prüfen, Testnachricht senden → `{ok, steps}` |
| GET | `/settings/labcom` | Abschnitt `labcom`, Token-Status, Zustand, Wasserwerte zum Zuordnen |
| PUT / DELETE | `/settings/labcom/token` | LabCom-Token verschlüsselt speichern (Antwort ohne Token) / löschen |
| POST | `/settings/labcom/probe` | Messstellen mit Parametern, letztem Messwert, Grenzwerten, Umrechnung und Vorschlag für die Zuordnung (`{token?}`, speichert nichts) |
| POST | `/settings/simulate-sensor` | nur Demo: Ausfall simulieren (`{cause: offline\|read\|silent}`, 5 Minuten) oder beenden (`null`) |
| POST | `/system/restart` | Dienst beenden, systemd bzw. Docker startet ihn neu |
| GET | `/system/backups` | Sicherungen (Name, Größe, Zeit, Art), Ordner, Datenbankgröße; `auto` (Ergebnis der letzten automatischen Sicherung) |
| POST | `/system/backups` | Sicherung erstellen |
| GET | `/system/backups/{name}` | Sicherung herunterladen |
| DELETE | `/system/backups/{name}` | Sicherung löschen |
| POST | `/system/backups/{name}/restore` | aus Sicherung wiederherstellen, danach Neustart |
| POST | `/system/restore` | aus hochgeladener Datei wiederherstellen (Datei als Body, `application/octet-stream`, max. 512 MB) |
| GET | `/system/update` | Hinweis auf neue Version (`?force=true` fragt sofort) |

### Fehlercodes
`400` ungültige Eingabe (z. B. unbekannter Zeitraum), `422` verletzte Regel (z. B. Pumpenplan-Überschneidung), `401` nicht angemeldet bzw. Anmeldedaten falsch, `403` Rolle reicht nicht oder Passwort muss erst geändert werden, `404` nicht gefunden, `409` Sperre durch Failsafe, `429` zu viele Anmeldeversuche, `502` InfluxDB oder ioBroker nicht erreichbar.

---

## 8. Frontend

Angular mit Standalone-Komponenten, Signals und lazy geladenen Routen; Diagramme mit ECharts; Das Layout passt sich an: ab 860 px Breite eine Seitenleiste links mit allen Seiten, darunter (Handy) eine Leiste unten mit Übersicht, Steuerung, Wasser und Verlauf (`MOBILE_MAIN` in `core/features.ts`) und „Mehr“ für alle übrigen Seiten. „Mehr“ öffnet ein Feld über der Leiste, trägt die Summe der Abzeichen seiner Seiten (rot, sobald eines rot ist) und ist hervorgehoben, wenn die offene Seite darin liegt; es schließt beim Seitenwechsel, Tippen daneben oder Escape. Die Umschalter für Sprache, Design und Abmelden stehen am Handy fest oben rechts.

### 8.1 Verzeichnisse (`frontend/src/app/`)

| Ordner | Inhalt |
|---|---|
| `core/` | Dienste: `api.ts` (typisierte HTTP-Aufrufe), `session.ts` (Token, Guard, Interceptor, Theme), `connection.ts` (Erreichbarkeit), `controls.ts` (Gerätestatus, alle 5 s), `reminders.ts` (Fälligkeiten), `poll.ts` (wiederholte Abfragen, siehe 8.5), `push.ts`, `i18n.ts`, `title.ts`, `format.ts` |
| `pages/` | Seiten (siehe 8.2) und die Hülle `shell.ts` mit Navigation |
| `ui/` | wiederverwendbare Bausteine: `tank-gauge`, `temp-chart`, `echart`, `device-list`, `power-now`, `pump-schedules` |
| `i18n/` | Wörterbücher `de.ts`, `en.ts`, `index.ts` |

### 8.2 Routen

| Pfad | Seite |
|---|---|
| `/login` | Anmeldung (Benutzername, Passwort) |
| `/passwort` | Passwort ändern (nach der ersten Anmeldung erzwungen) |
| `/` | Übersicht |
| `/verlauf` | Temperaturverlauf |
| `/steuerung` | Geräte, Pumpe, Fütterung |
| `/zeitplaene` | Gerätezeitpläne und Pumpenplan bzw. Zeitplan der SmartDrift |
| `/strom`, `/strom/kosten` | Stromverbrauch, Kosten |
| `/protokoll` | Schaltprotokoll |
| `/wasser`, `/wasser/wechsel`, `/wasser/parameter` | Messwerte, Wasserwechsel mit Salzrechner, Parameter |
| `/wartung` | Wartungsintervalle |
| `/einstellungen` | Einstellungen |

Alle Seiten außer dem Login liegen hinter einem `authGuard`. Unbekannte Pfade führen zur Übersicht.

### 8.3 HTTP-Schicht
Drei Interceptor: Anmelde-Token als `Authorization`-Header (bei 401 Abmeldung), Verbindungsüberwachung (Status 0 → Banner „Server nicht erreichbar“, ohne Extra-Polling) und `X-Lang` mit der gewählten Sprache. Das Token liegt in `localStorage`; ebenso Sprache und Design (Hell/Dunkel).

### 8.4 PWA
`manifest.webmanifest` und Icons machen die App installierbar; `sw.js` liefert die Offline-Hülle und zeigt Push-Nachrichten an (Klick öffnet die in der Nachricht genannte Seite). Service Worker und Push funktionieren nur über HTTPS oder `localhost`.

**Icons:** `frontend/public/` enthält `icon-192.png`, `icon-512.png` und `icon-maskable-512.png` (im Manifest, für Android und Desktop) sowie `apple-touch-icon.png` (180×180, 8 Bit RGB, ohne Transparenz, denn iOS ignoriert transparente Icons). iOS 27 lädt das `apple-touch-icon` zwar vom Server (im Log Status 200 für den User-Agent „NetworkingExtension … iOS/27“), zeigt bei „Zum Home-Bildschirm“ aber trotzdem nur den Anfangsbuchstaben. Deshalb steht das Icon als Data-URI (`data:image/png;base64,…`) direkt im `href` des `apple-touch-icon`-Links in `frontend/src/index.html`. Das passiert bewusst in der Quelldatei und nicht nachträglich im Build, damit Build und Service Worker dieselbe Datei sehen. Nach einer Änderung am Icon `python3 scripts/embed_apple_touch_icon.py` ausführen; `tests/test_pwa_icons.py` schlägt fehl, wenn PNG und `index.html` nicht zusammenpassen.

**Manifest-Content-Type:** Der Server liefert `manifest.webmanifest` als `application/manifest+json` aus (`static_media_type` in `main.py`). Ein Reverse Proxy, der nur weiterleitet (Caddy, Nginx Proxy Manager), übernimmt den Header. Liefert ein eigener nginx die Frontend-Dateien selbst aus, im `location`-Block für das Manifest `types { } default_type application/manifest+json;` setzen, **nicht** `add_header Content-Type …` (das ergibt einen doppelten Header, und `application/octet-stream` gewinnt):
```nginx
location = /manifest.webmanifest {
    types { }
    default_type application/manifest+json;
}
```

**Nach dem Deploy auf dem iPhone:** App vom Home-Bildschirm löschen, unter Einstellungen → Apps → Safari → Erweitert → Websitedaten die Domain löschen und die App über „Zum Home-Bildschirm“ neu hinzufügen. Sonst bleibt das alte Ersatz-Icon.

### 8.5 Aktualisierung der Daten
Wiederholte Abfragen laufen über `poll()` (`core/poll.ts`): Gerätestatus alle 5 s (solange eine Seite ihn nutzt), Übersicht und Stromverbrauch alle 30 s, Pumpenplan alle 60 s (nicht während der Bearbeitung), Fälligkeiten für die Abzeichen alle 5 Minuten. Die nächste Abfrage startet erst den Takt nach dem Ende der vorigen, langsame Antworten stapeln sich also nicht. Ist der Tab bzw. die App im Hintergrund (`document.visibilityState`), ruht die Abfrage; beim Zurückkommen lädt sie sofort, wenn der letzte Stand älter als der Takt ist. Beim Verlassen der Seite wird eine laufende Anfrage abgebrochen. Alle übrigen Daten kommen beim Öffnen einer Seite bzw. nach Aktionen. Der Server verhindert zusätzliche Last durch kurze Caches (letzter Temperaturwert 10 s, Tagesstatistik und 24-h-Verlauf der Übersicht 30 s, Strom 20 s, Kosten 120 s) und ein Lesen höchstens im Polling-Takt.

---

## 9. Mehrsprachigkeit

Deutsch ist die Basissprache; Englisch ist mitgeliefert. Weitere Sprachen sind Dateien ohne Codeänderung (Anleitung in [EINRICHTUNG.md](EINRICHTUNG.md#sprachen)).

**Frontend** (`core/i18n.ts`, `i18n/*.ts`): Wörterbücher mit Schlüsseln wie `bereich.name`. In Templates übersetzt `tr('schlüssel')`, in TypeScript `tl('schlüssel')`. Platzhalter: `{p0}` oder benannt; Mehrzahl: `{n, plural, one {# Tag} other {# Tage}}`. Datum und Zahlen formatieren `dtf()` und `locale()` mit `Intl`. Fehlende Schlüssel fallen auf Deutsch zurück. Erstwahl ist die Browsersprache; die Auswahl liegt in `localStorage`.

**Backend** (`i18n.py`, `locales/<code>.py`): `_("Deutscher Text", n=3)`; der deutsche Text ist zugleich der Schlüssel, `MESSAGES = {"Deutscher Text": "translation"}` je Sprache. Die Sprachdateien werden automatisch gefunden. Das Frontend sendet die gewählte Sprache bei jeder Anfrage (`X-Lang`). Die Middleware setzt sie nur für diese Anfrage (`ContextVar`, `i18n.set_request_lang`), Antworten und Fehlermeldungen kommen also in der Sprache des Geräts, ohne andere Geräte zu beeinflussen. `auth.token_session` merkt sie sich am Benutzerkonto (`users.language`), damit Push-Nachrichten je Empfänger in seiner Sprache ankommen (siehe 6.12). Die **Serversprache** (`settings.language`, `i18n.set_lang`) gilt für Hintergrundmeldungen ohne Empfänger und Konten ohne gespeicherte Sprache; sie folgt der Sprache, die ein Admin wählt (beim Gastzugang ohne Anmeldung der zuletzt gewählten). Hintergrundaufgaben wechseln die Sprache mit `with i18n.use(code):`.

Namen, die der Benutzer vergibt (Geräte, Parameter, Zeitpläne, Wartungsaufgaben), werden nicht übersetzt.

---

## 10. Sicherheit

- **Zielumgebung:** Heimnetz. Die App ist nicht für die direkte Veröffentlichung im Internet gedacht; für Fernzugriff ein VPN oder einen Reverse Proxy mit HTTPS verwenden.
- **Anmeldung (`auth.py`, `users.py`):** Benutzerkonten mit Passwort (mind. 8 Zeichen). Gespeichert wird nur der scrypt-Hash (`N=2^14, r=8, p=1`, zufälliges Salz); Vergleich mit `hmac.compare_digest`, bei unbekanntem Namen wird ein Pseudo-Hash geprüft (gleiche Antwortzeit). Nach erfolgreicher Anmeldung erhält der Client ein **Token** der Form `<Sitzungs-ID>.<Ablauf>.<HMAC-SHA256>` (Standardgültigkeit 90 Tage), signiert mit einem Schlüssel aus `AQUARIUM_SECRET_KEY`: ein neuer Secret Key macht nach dem Neustart alle Token ungültig. Ein Token gilt nur für ein aktives, nicht gelöschtes Konto. **Rollen** prüft `auth.guard` als Router-Abhängigkeit: GET braucht die Lese-, alles andere die Schreibrolle des Routers, einzelne Endpunkte weichen per `@auth.min_role` ab. So ist jeder neue schreibende Endpunkt automatisch mindestens auf User beschränkt; `tests/test_users.py` prüft jede Route für jede Rolle. Gültig ist ein Token nur, solange seine Sitzung in `auth_sessions` steht; Abmelden (Knopf in der Navigation) und „Angemeldete Geräte“ in den Einstellungen löschen sie (**Widerruf**). Token im alten Format (bis 1.7.3) gelten nicht mehr, nach dem Update ist eine neue Anmeldung nötig.
- **Sperre:** nach `max_attempts` Fehlversuchen von einer IP innerhalb von `lockout_min` Minuten antwortet der Server mit 429 und der Restzeit. Die Fehlversuche stehen in der Datenbank (`login_failures`) und überstehen einen Neustart; verfallene Einträge räumt die App bei jedem Anmeldeversuch auf. Gezählt wird je Geräte-IP (`auth.client_key`): Normalerweise ist das die IP der Verbindung. Kommt die Verbindung von einem Proxy aus `auth.trusted_proxies`, liest die App `X-Forwarded-For` von rechts und nimmt den ersten Eintrag, der kein vertrauenswürdiger Proxy ist; weiter links stehende (vom Gerät fälschbare) Einträge werden nie verwendet. Ein Proxy im selben LXC auf `127.0.0.1` braucht keinen Eintrag, weil uvicorn `X-Forwarded-For` von localhost schon selbst auswertet (Standard `--forwarded-allow-ips 127.0.0.1`).
- **Geheimnisse** (Influx-Token, ioBroker-Zugang, Secret Key) stehen nur in `aquarium.env` (Rechte beschränken), nie in der Datenbank oder der API. Ausnahmen sind der LabCom-Token (verschlüsselt in `settings`, geht nur an `backend.labcom.cloud`, 6.11a) und der OpenWA-Token, die ein Admin in der App eingeben kann. Der OpenWA-Token liegt verschlüsselt in `settings`, ist an den Server gebunden, für den er eingegeben wurde, und verlässt den Server nur im Header `X-API-Key` an genau diesen (6.12a). Wer ihn lieber in der Datei hat, setzt `AQUARIUM_OPENWA_TOKEN`.
- **Eingabevalidierung:** Pydantic-Modelle mit Grenzen für alle Schreib-Endpunkte; Flux-Abfragen maskieren Zeichenketten aus Konfiguration und Eingaben (`influx.esc`, auch Bucket, Gerät und Parameter). Gerätenamen und Parameter-Schlüssel aus der URL prüft der Server vorher gegen die Konfiguration bzw. das Muster `[a-z0-9_]` (sonst 404).
- **Push:** Abonnements nur zu bekannten Push-Diensten über https, damit der Server keine beliebigen Adressen im Netz anspricht.
- **Lebenszeichen und Sicherung:** `/api/health` ist öffentlich und verrät nur, welche Hintergrundaufgaben laufen. Die Lebenszeichen-Adresse (`heartbeat.url`, nur http/https) und der Zielordner der Sicherung (`backup.copy_to`, nur absolute Pfade) kann nur ein Admin setzen. Die Adresse steht in der Datenbank wie andere Einstellungen; ein Ping-Link von healthchecks.io o. Ä. erlaubt nur das Melden, ist also kein Geheimnis wie die Zugangsdaten in `aquarium.env`. Der Dienst läuft mit `ProtectHome=true` und `ProtectSystem=full`: Ein Sicherungsziel unter `/home` ist für ihn nicht sichtbar, unter `/mnt` oder `/media` muss der Benutzer `aquarium` schreiben dürfen.
- **Statische Dateien:** Pfade werden aufgelöst und müssen innerhalb des Frontend-Ordners liegen.
- **HTTP-Header:** Jede Antwort trägt `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, `Cross-Origin-Opener-Policy: same-origin` und `Content-Security-Policy: frame-ancestors 'none'; base-uri 'self'; object-src 'none'` (Middleware `security_headers` in `main.py`). Skripte und Styles schränkt die CSP bewusst nicht ein, weil Angular Inline-Styles nutzt.
- **API-Dokumentation:** `/api/docs` und `/api/openapi.json` nur mit `app.api_docs: true`.
- **Startpasswort:** zufällig je Installation (siehe 2.10a), nicht mehr `aquarium`.
- **Netz:** Der Dienst lauscht auf `AQUARIUM_HOST` (Standard `0.0.0.0`, in `aquarium.env` z. B. `127.0.0.1`, wenn ein Proxy im selben LXC davor steht).
- **Dienst:** läuft als eigener Benutzer `aquarium` (`deploy/aquarium.service`) mit `NoNewPrivileges`, `ProtectSystem=full`, `ProtectHome`, `PrivateTmp`, Schutz von Kernel-Einstellungen, -Modulen, -Log und cgroups, `RestrictSUIDSGID`, `RestrictNamespaces`, `LockPersonality`, `RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK` und leerem `CapabilityBoundingSet`. Systemordner wie `/etc` und `/usr` sind damit nur lesbar; die App schreibt nur neben die Datenbank (`/var/lib/aquarium`). `ProtectSystem=strict` ist bewusst nicht gesetzt, weil das Sicherungsziel (`backup.copy_to`) ein beliebiger eingehängter Ordner sein kann.
- **Abhängigkeiten:** Python-Pakete aus `backend/requirements.lock` (mit `uv pip compile --universal` aus `requirements.txt` erzeugt), Frontend aus `package-lock.json`. Dependabot schlägt wöchentlich Updates vor (`.github/dependabot.yml`). `install.sh` baut die Python-Umgebung je Stand der Lock-Datei unter `/opt/aquarium/venv-<Prüfsumme>` und schaltet den Link `/opt/aquarium/venv` erst um, wenn die Installation geklappt hat.

---

## 11. Demo-Modus

`app.demo: true` ersetzt alle externen Systeme durch Simulationen, ganz ohne InfluxDB und ioBroker:

| Komponente | Demo-Variante |
|---|---|
| Datenbank | `db_path: ":memory:"`: Wegwerf-Datei im Temp-Ordner (beim Beenden gelöscht; eine echte In-Memory-Datenbank vertrüge keine gleichzeitigen Zugriffe aus mehreren Threads), Beispiel-Zeitplan „Täglich“ und Wasserwechsel der letzten Monate |
| Temperatur | `DemoProvider` (Tagesgang und Heizzyklen) |
| ioBroker | `DemoIoBroker` (Geräte `heater`, `filter`, `light`, `uvc`, Pumpe, Fütterung, Wasserwechsel) |
| Schaltprotokoll | `MemoryEventStore` mit einer simulierten Woche |
| Strom | `power.DemoProvider` |
| Wasserwerte, Preise | `MemoryWaterStore`, `MemoryPriceStore`, dynamischer Strompreis `demo.price.electricity` |
| WhatsApp | Ohne eigenen Abschnitt `openwa`: vorbelegt (aus), simuliertes OpenWA mit Sitzung „aquarium“ und Gruppe „Aquarium-Alarm“; Verbindungstest und Versand laufen ohne Netz durch |
| LabCom | Ohne eigenen Abschnitt `labcom`: vorbelegt (aus), simulierte Cloud mit den Messstellen „Aquarium Wohnzimmer“ und „Pool Garten“, eine Messung über dem Messbereich |
| Temperatursensor | Ohne eigenen Abschnitt `temperature_source`: Datenpunkt `demo.temp` mit `.online` und `.uptime` (Zeitstempel alle 15 s), simulierter Shelly `http://demo-shelly.local`; Sensorausfall vor zwei Tagen im Verlauf; Knöpfe zum Simulieren in den Einstellungen |

Die Demo-Daten sind deutsch beschriftet (Gerätenamen, Parameter, Zeitplan) und werden nicht übersetzt. Nach einem Neustart sind alle Änderungen weg.

---

## 12. Erweitern

**Neues Gerät:** in `devices` (YAML oder Einstellungen) mit `switch_id` eintragen; optional `power`, `energy`, `state`, `schedulable`, `confirm_off`. Es erscheint automatisch in Steuerung, Strom und Protokoll.

**Neuer Wasserparameter:** in der App unter „Parameter“ anlegen; der `key` entsteht aus dem Namen und bleibt fest.

**Neue Einstellung:** Feld im passenden Pydantic-Modell in `config.py` ergänzen, falls ein neuer Abschnitt nötig ist in `SECTIONS` eintragen (zweites Tupel-Element: sofort wirksam ja/nein), in `pages/settings.ts` ein Formular ergänzen.

**Neue Tabelle oder Spalte:** Modell in `db.py` ergänzen und eine Alembic-Migration anlegen (siehe 4.1, Migration).

**Neue Seite:** Komponente in `pages/`, Route in `app.routes.ts` (mit Titel-Schlüssel), Menüeintrag in `shell.ts` (am Handy automatisch unter „Mehr“), Texte in `i18n/de.ts` und `en.ts`, API-Aufrufe in `core/api.ts`, Router im Backend in `main.py` registrieren.

**Neue Benachrichtigung:** in `Notifier.gather()` einen Eintrag mit Schlüssel, Kategorie, Titel, Text und Ziel ergänzen; eine neue Kategorie zusätzlich in `NotificationsCfg` und in den Einstellungen. Eigene Push-Texte außerhalb von `gather()` als Funktion übergeben (`lambda: _("…")`), damit jeder Empfänger seine Sprache bekommt.

**Entwicklung:** Backend `uvicorn app.main:app --reload` im Ordner `backend` mit `AQUARIUM_CONFIG=<yaml>` (für den Demo-Modus genügt `app: { demo: true }` und `auth: { mode: none }`); Frontend mit `npx ng build` im Ordner `frontend` bauen (Ausgabe `frontend/dist/aquarium/browser`).

**Prüfen vor dem Commit:** `cd backend && ruff check . && python -m pytest`, `cd frontend && npx ng test --watch=false`. Die GitHub Action „Tests“ führt das aus und startet zusätzlich den Klicktest `scripts/e2e.sh` (Demo im Browser: jede Seite auf Desktop und Handy ohne Fehler, ein Gerät schalten, Handy-Menü). Neue Python-Pakete in `requirements.txt` eintragen und `uv pip compile requirements.txt --universal --python-version 3.11 -o requirements.lock` ausführen; ein Test prüft, dass die Lock-Datei alle Pakete enthält. Zeiten in der Datenbank mit `db.utcnow()` statt `datetime.utcnow()`.
