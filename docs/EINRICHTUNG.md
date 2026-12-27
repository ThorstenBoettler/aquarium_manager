# Einrichtung und Betrieb

Für die Person, die die App installiert und pflegt. Installation und Update stehen in der [README](../README.md),
die Bedienung für alle anderen in der [Anleitung](ANLEITUNG.md), Hinweise zu den Push-Nachrichten unter
[Was tun bei welchem Alarm](ALARME.md). Die technische Beschreibung (Architektur, Datenbank, API) steht in der
[Dokumentation](DOKUMENTATION.md), was sich je Version geändert hat im [CHANGELOG](../CHANGELOG.md).

## Inhalt

- [Konfiguration](#konfiguration)
- [Funktionsweise im Detail](#funktionsweise-im-detail)
- [Benachrichtigungen (Browser-Push)](#benachrichtigungen-browser-push)
- [WhatsApp über OpenWA (optional)](#whatsapp-über-openwa-optional)
- [Wasserwerte aus LabCom (optional)](#wasserwerte-aus-labcom-optional)
- [HTTPS und Zugriff](#https-und-zugriff)
- [Sicherung](#sicherung)
- [Sicherheit](#sicherheit)
- [Installation mit Docker](#installation-mit-docker)
- [Sprachen](#sprachen)
- [Fehlersuche](#fehlersuche)

## Konfiguration

Es gibt drei Ebenen, die sich in dieser Reihenfolge überlagern:

1. `/etc/aquarium/config.yaml`: Grundkonfiguration, kommentierte Vorlage in `config/config.example.yaml`
2. **Einstellungen in der App**: gespeicherte Werte (in der Datenbank) haben je Abschnitt Vorrang vor der `config.yaml`; „Auf config.yaml zurücksetzen“ verwirft sie
3. `/etc/aquarium/aquarium.env`: Geheimnisse (Influx-Token, Secret Key, optional ioBroker-Zugangsdaten)

Sofort wirksam sind Beckeninhalt, Preise, Standort, Temperaturgrenzen, Salz/Leitungswasser und Benachrichtigungen. Für Sensor, Geräte, Pumpe, Fütterung, Wasserwechsel-Modus, Failsafe und Zeitplan-Optionen bietet die Seite „Jetzt neu starten“ an (nicht für die Haken „Beim Wasserwechsel/Füttern ausschalten“, die Pumpen-Drehzahl dafür, „Ablauf steuert die App“ und die Fütterungsdauer, die gelten sofort) (die App ist etwa 5 Sekunden weg und lädt sich selbst neu). Verbindungsdaten (Influx-URL/Org, ioBroker-URL, Anmeldung) und Tokens stehen bewusst nur in den Dateien.

### Datenpunkte und Messreihen

- **Temperatur:** In der InfluxDB (Data Explorer, Script-Editor) die Abfrage ansehen, mit der du die Temperatur anzeigst. Daraus kommen `bucket`, `measurement`, `field` und eventuelle `filter_tags`. Der ioBroker-Influx-Adapter nutzt meist die State-ID als Measurement.
- **Geräte:** Je Gerät die ioBroker-State-ID zum Schalten (`switch_id`). IDs mit Sonderzeichen wie `#` werden automatisch kodiert. Verlangt der REST-Adapter eine Anmeldung, `IOBROKER_USER` und `IOBROKER_PASS` in `aquarium.env` setzen.
- **Wasserwechsel und Fütterung:** Je Gerät „Beim Wasserwechsel ausschalten“ und „Beim Füttern ausschalten“, unter Pumpe „Beim Füttern auf (%)“ und „Beim Wasserwechsel auf (%)“ (leer = unverändert). Die App schaltet dann beim Start des Modus, egal ob er aus der App, einer Szene oder direkt aus ioBroker kommt, und stellt danach den vorherigen Zustand her; Geräte mit Zeitplan bekommen den Planzustand, der Heizstab der Regelung geht an die Regelung zurück. Wer selbst schaltet, gewinnt: so geschaltete Geräte bleiben am Ende, wie sie sind. Die Haken wirken ohne Neustart. **Wichtig:** Schaltet dein ioBroker-Skript für Fütterung oder Wasserwechsel dieselben Geräte oder die Pumpe, dort herausnehmen, sonst schalten beide.
- **Fütterung und Wasserwechsel ohne ioBroker-Skript:** Mit dem Haken „Ablauf steuert die App“ (unter Pumpe & Fütterung, je bei Fütterung und Wasserwechsel) setzt die App Aktiv-Status, Trigger und bei der Fütterung die Restzeit in ioBroker selbst und beendet die Fütterung nach der eingestellten Dauer (Standard 10 Minuten). Die Datenpunkte bleiben, VIS, Taster oder Sprachassistent können weiter den Trigger setzen; die App reagiert darauf innerhalb weniger Sekunden. Umstellen: warten, bis weder Fütterung noch Wasserwechsel läuft, dann die Skripte in ioBroker stoppen (ein Fütterungsskript stellt beim Stoppen oft die Pumpe zurück, wenn gerade gefüttert wird), dann die Haken setzen. Soll die Pumpe beim Füttern stehen, „Beim Füttern auf (%)“ auf 0 setzen. Ein Datenpunkt für gemerkte Gerätezustände aus dem Skript wird nicht mehr gebraucht.
- **Strom:** Pro Gerät `power:` (Leistung) und `energy:` (Zähler) mit dem Measurement aus der InfluxDB, `unit` muss `Wh` oder `kWh` entsprechen. Kosten und kWh stammen aus den Zählern (Tagesdifferenz, Zähler-Resets werden erkannt), die Leistung dient der Anzeige. Stimmt der Verbrauch um Faktor 1000 nicht, ist die Einheit falsch.
- Neben jedem Datenpunkt gibt es **„Testen“**: Die App liest den Wert und zeigt ihn an.

### Influx-Token und Buckets

Lesezugriff auf den Bucket mit Temperatur und Strom, Lese-/Schreibzugriff auf den Bucket `aquarium`. Dort speichert die App Schaltprotokoll und Preisverlauf und eine Kopie der Wasserwerte (die Werte selbst liegen in der App-Datenbank); er wird beim ersten Schreiben angelegt, wenn der Token das darf. Zum Löschen einzelner Wasserwerte wird die Delete-API genutzt, auch dafür braucht der Token Schreibrecht.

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
- Die Messwerte liegen in der App-Datenbank (und damit in jeder Sicherung). Jeder neue, geänderte oder gelöschte Wert wird zusätzlich in die InfluxDB geschrieben, z. B. für Grafana.
- Parameter mit Zielwert und Sollbereich verwaltest du im Tab „Parameter“. Die Ampel ist grün im Bereich, gelb knapp daneben (bis 25 % der Bereichsbreite), rot weiter weg.
- Jede Kachel zeigt zusätzlich einen Mini-Verlauf und einen Trendpfeil (steigend/fallend/stabil, aus den letzten bis zu 8 Messungen der letzten 60 Tage). Rot heißt: Der Wert entfernt sich vom Ziel und liegt schon außerhalb oder verlässt den Sollbereich voraussichtlich in den nächsten 60 Tagen. Das Diagramm zeigt die Trendlinie und wann die Grenze erreicht wird.
- Jeder Parameter und der Wasserwechsel haben ein Intervall. Fällig = letzter Eintrag + Intervall; „bald fällig“ gilt in den letzten 15 % des Intervalls (mindestens 1 Tag).
- Der **Wasserwechsel-Modus** (Knopf unter Wasser > Wasserwechsel) schreibt `true`/`false` in den Trigger-Datenpunkt unter `waterchange` (mit „Ablauf steuert die App“ auch den Aktiv-Status). Es gibt keinen Timer; nach 2 Stunden erinnert die App ans Beenden. Die Menge trägst du getrennt ein, Liter und Prozent werden über den Beckeninhalt umgerechnet.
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

### Heizstab nach Temperatur regeln (optional)
Unter Einstellungen > Temperatur & Heizstab-Schutz > Heizungsregelung ein Gerät als Heizstab wählen. Die App schaltet es dann nach der Solltemperatur unter Grenzwerte (dieselbe wie die Linie im Diagramm) mit Schaltabstand (z. B. 25,5 ± 0,2 °C), mit Mindestlaufzeit und Mindestpause; das Gerät ist von Zeitplänen ausgenommen. Fehlen Messwerte, bleibt der Heizstab aus; läuft er zu lange am Stück (Standard 2 Std., nach einem Wasserwechsel 12 Std. lang bis 8 Std.), wird er abgeschaltet und gesperrt. Beides meldet ein Push-Alarm. Von Hand schalten pausiert die Regelung 30 Minuten, während des Wasserwechsel-Modus greift sie nicht ein. Die Sicherheitsabschaltung unten gilt dann automatisch diesem Gerät. Den Thermostat am Heizstab selbst etwas über Soll stehen lassen, als zweite Absicherung. Sperre und Pause überstehen einen Neustart der App.

**Ersatzquelle für die Temperatur:** Unter Temperatur & Heizstab-Schutz → Temperatursensor und Ausfallerkennung den Datenpunkt des Temperatursensors eintragen. Liefert die InfluxDB keinen aktuellen Wert (Ausfall oder älter als 5 Minuten), liest die App die Temperatur direkt dort. Heizungsregelung, Sicherheitsabschaltung, Temperaturalarme und die Übersicht arbeiten dann weiter, nur Verlauf und Statistik fehlen solange.

### Ausfall des Temperatursensors erkennen (optional, ab 2.27.0)
Schreibt der InfluxDB-Adapter in ioBroker nur Änderungen und wiederholt den letzten Wert regelmäßig, bleibt ein ausgefallener Sensor sonst unbemerkt: Die Kurve wird flach, Regelung und Alarme arbeiten mit dem alten Wert. Einrichten unter Einstellungen > Temperatur & Heizstab-Schutz > Temperatursensor und Ausfallerkennung:

1. Datenpunkt des Fühlers eintragen. Beim Shelly mit Sensor-Add-on ist das `…#1.Ext.temperature100C`, **nicht** `…Light0.temperatureC` (Innentemperatur des Shelly; die App warnt davor).
2. „Vorschläge übernehmen“ füllt Shelly-Adresse (aus `hostname`), Komponente (100 = erster Fühler), Online-Datenpunkt (`…#1.online`) und Lebenszeichen (`…#1.uptime`).
3. „Überwachung testen“ zeigt, was ankommt, z. B. „✓ 24,9 °C direkt vom Shelly · ioBroker 24,9 °C · online · Lebenszeichen vor 9 s“. Kommt ein Hinweis zum Lebenszeichen, das Abfrageintervall der Shelly-Instanz prüfen (nicht 0).
4. Speichern. Gilt sofort, ohne Neustart.

Die App fragt den Fühler dann alle 30 Sekunden direkt am Shelly ab (ab Gen2) und nimmt diesen Wert für Regelung, Sicherheitsabschaltung, Alarme und Übersicht; die InfluxDB liefert nur noch den Verlauf. Ist am Shelly ein Passwort gesetzt, kommt es als `AQUARIUM_SHELLY_PASS` in die `aquarium.env`. Als Ausfall gelten: Fühler liefert keinen Wert, Wert außerhalb 5–40 °C, Shelly zweimal nicht erreichbar, und ohne Direktabfrage auch „offline“ oder ein ausbleibendes Lebenszeichen (Standard 3 Minuten). Mit Direktabfrage melden die beiden Letzteren nur eine Störung der Verbindung zu ioBroker. **Bei Sensorausfall** bleibt der Heizstab standardmäßig an und sein eingebauter Regler übernimmt (den Regler am Heizstab deshalb knapp über Soll stellen), alternativ wird er ausgeschaltet. Push nach „Melden nach“ (Standard 1 Minute), Entwarnung nach 2 Minuten mit gültigen Werten. Im Demo-Modus lässt sich ein Ausfall mit den Knöpfen darunter simulieren.

### Failsafe für den Heizstab (optional, standardmäßig aus)
Ist `failsafe.enabled: true`, schaltet die App den Heizstab ab `max_temp` aus und sperrt ihn (auch gegen Zeitpläne und Schalten von außen), bis die Temperatur unter `release_temp` fällt; optional auch bei fehlenden Messwerten (`off_if_no_data_min`). **Das ersetzt keinen Schutz in Hardware** (Thermostat, Shelly-Schutzfunktion, ioBroker-Skript); es läuft nur, solange App, InfluxDB und ioBroker laufen. Einmal gezielt testen, indem `max_temp` knapp unter die aktuelle Temperatur gesetzt wird.

## Benachrichtigungen (Browser-Push)

Unter Einstellungen > Benachrichtigungen pro Gerät aktivieren und wählen, was gemeldet wird: Temperatur, Sicherheitsabschaltung, auffällige Wasserwerte, tägliche Übersicht und Wartung, Vorrat knapp oder abgelaufen, vergessener Wasserwechsel-Modus, ioBroker/InfluxDB nicht erreichbar und die App selbst (Hintergrundaufgabe hängt, automatische Sicherung fehlgeschlagen). Anhaltende Störungen werden nach `repeat_hours` wiederholt, ist ein Alarm vorbei, kommt eine Entwarnung (abschaltbar). Temperaturalarme nutzen die Grenzwerte unter Temperatur & Heizstab-Schutz mit einer Hysterese (`hysteresis_c`), Verbindungsalarme kommen nach `connection_after_min` Minuten. Während des Wasserwechsel-Modus ruhen die Temperaturalarme (der Fühler hängt meist an der Luft), danach noch die Nachlaufzeit `waterchange_temp_after_min` (Standard 30 Minuten); abschaltbar mit `waterchange_temp_pause`. Trage als Absender deine E-Mail-Adresse ein (manche Push-Dienste verlangen sie).

- **Push und die Offline-Hülle der PWA funktionieren nur über HTTPS** (oder `localhost`). Im Heimnetz über `http://<LXC-IP>:8081` sind sie nicht möglich, die App läuft aber normal.
- **iPhone/iPad:** iOS 16.4 oder neuer; die App zuerst über „Zum Home-Bildschirm“ installieren und von dort öffnen.
- Die Push-Schlüssel entstehen beim ersten Aufruf und liegen in der Datenbank. Wird die Datenbank gelöscht, Push auf den Geräten neu aktivieren.
- Push läuft über den Dienst des Browsers: Google (Chrome, Edge, Android), Mozilla (Firefox), Apple (Safari, iPhone) und Microsoft (Windows). Andere Adressen nimmt der Server nicht an.
- Erreicht ein Alarm kein einziges Gerät (z. B. Internet weg), versucht die App es alle 5 Minuten erneut, bis er zugestellt ist.

### Lebenszeichen: Ausfall der App bemerken
Alle Alarme kommen aus der App. Fällt sie selbst aus (abgestürzt, hängt, LXC aus), meldet sie nichts mehr. Dafür gibt es unter Einstellungen → System → Lebenszeichen nach außen:

- **Adresse:** Die App ruft sie jede Minute auf, solange alle Hintergrundaufgaben laufen. Passt zu [healthchecks.io](https://healthchecks.io) (Ping-URL eintragen) und zu Uptime Kuma (Monitor-Typ „Push“, die angezeigte Push-URL eintragen). Bleiben die Aufrufe aus, meldet der Wächter das per E-Mail, Telegram usw. Der Wächter sollte nicht im selben LXC laufen.
- **ioBroker-Datenpunkt:** Alternativ schreibt die App die aktuelle Zeit (ms) in einen Datenpunkt, z. B. `0_userdata.0.aquarium.lebenszeichen` (vorher in ioBroker als Zahl anlegen). Ein ioBroker-Skript kann melden, wenn er sich länger nicht ändert.

Unter Einstellungen → System steht außerdem, wann jede Hintergrundaufgabe zuletzt lief. `GET /api/health` antwortet mit 503, sobald eine hängt (der Docker-Container gilt dann als „unhealthy“), und die App schickt dazu eine Push-Nachricht, solange sie noch senden kann.

## WhatsApp über OpenWA (optional)

Zusätzlich zu Push kann die App ausgewählte Meldungen als WhatsApp-Nachricht an **eine** Telefonnummer oder Gruppe
schicken. Dafür braucht es eine eigene [OpenWA](https://github.com/rmyndharis/OpenWA)-Instanz im Heimnetz (Docker oder
Proxmox-Community-Script, Standard-Port 2785). Ohne Einrichtung ist alles aus, und Push läuft unabhängig davon weiter.

**Zweitnummer:** Die OpenWA-Sitzung sollte mit einer eigenen Nummer laufen (Prepaid-SIM, auch WhatsApp Business), nicht
mit der eigenen. Nachrichten, die man selbst verschickt, lösen auf dem Handy keine Benachrichtigung aus, und ein Problem
mit OpenWA trifft dann nicht das eigene Konto. OpenWA nutzt WhatsApp Web; die App schickt deshalb nur wenige
Nachrichten an einen festen Empfänger und begrenzt sie pro Stunde.

**In OpenWA:**
1. Im Dashboard eine Sitzung anlegen und starten, den QR-Code mit dem Handy der Zweitnummer scannen (WhatsApp →
   Verknüpfte Geräte). Die Sitzung muss „ready“ (verbunden) zeigen.
2. Unter API-Schlüssel einen eigenen Schlüssel mit Rolle **Operator** anlegen, am besten beschränkt auf diese Sitzung
   und den Chat des Empfängers. Den Schlüssel gleich kopieren.
3. Vom eigenen Handy einmal an die Zweitnummer schreiben und sie als Kontakt speichern. Soll eine Gruppe die
   Nachrichten bekommen, die Zweitnummer in die Gruppe aufnehmen.

**In der App** (Admin, Einstellungen → Benachrichtigungen → WhatsApp (OpenWA)):
1. „Benachrichtigungen zusätzlich per WhatsApp senden“ einschalten.
2. **Server-URL**, z. B. `http://192.168.1.20:2785` (ein angehängtes `/api` entfernt die App selbst).
3. **API-Token** eintragen. Er wird verschlüsselt gespeichert und nie wieder angezeigt; das Feld zeigt danach höchstens die
   letzten vier Zeichen. „Entfernen“ löscht ihn.
4. **Sitzung:** „Sitzungen laden“ und auswählen oder die Session ID (UUID) aus dem Dashboard einfügen. Ist der
   Schlüssel auf einzelne Chats beschränkt, darf er die Liste nicht laden; dann die ID kopieren.
5. **Empfänger:** Telefonnummer mit Ländervorwahl (`+49 171 1234567`, `0049…` oder `49171…`) oder eine Gruppe über
   „Gruppen laden“. Eine Gruppen-ID (`120363…@g.us`) geht auch direkt. Unter dem Feld steht, wohin die Nachrichten
   gehen.
6. **„Verbindung prüfen & Testnachricht“** prüft nacheinander Server, Token, Sitzung und Empfänger und schickt eine
   Testnachricht. Danach speichern.
7. Unter „Was gemeldet wird“ gibt es jetzt die Spalten **Push** und **WhatsApp**. Standard für WhatsApp: alle Alarme,
   Entwarnung und Urlaubsbericht an, tägliche Übersicht und Vorrat aus.

Wie es arbeitet:

- **Versand:** über eine eigene Hintergrundaufgabe („WhatsApp-Versand“ unter Einstellungen → System), damit ein langsames
  OpenWA nie Push aufhält. Meldungen aus wenigen Sekunden gehen als eine Nachricht raus, höchstens 20 Nachrichten pro
  Stunde (`openwa.max_per_hour`); was darüber hinaus kommt, sammelt sich und geht danach gebündelt raus. Klappt der
  Versand nicht, versucht die App es bis zu einer Stunde lang erneut (nach 1, 2, 5, 10 und dann alle 15 Minuten), mit
  demselben Idempotency-Key, damit OpenWA nichts doppelt schickt. „Angenommen“ heißt: OpenWA hat die Nachricht
  übernommen, nicht dass sie schon auf dem Handy ist. Die Warteschlange liegt im Speicher; bei einem Neustart gehen
  noch nicht gesendete Nachrichten verloren.
- **Überwachung:** Alle 5 Minuten fragt die App den Status der Sitzung ab. Ist OpenWA länger als
  `monitor_after_min` (Standard 15) nicht erreichbar oder die Sitzung getrennt, kommt per Push „WhatsApp-Versand
  gestört“ (Kategorie „App selbst“), sofort, wenn eine Nachricht endgültig nicht zugestellt wurde. Läuft es wieder,
  kommt eine Entwarnung. Abschaltbar mit „Per Push melden, wenn der WhatsApp-Versand gestört ist“.
- **Token:** liegt verschlüsselt in der Datenbank (Schlüssel aus `AQUARIUM_SECRET_KEY`) und gilt nur für den Server, für
  den er eingegeben wurde. Wer die Server-URL auf einen anderen Rechner ändert, muss den Token neu eingeben; so geht er
  nie an einen anderen Server. Alternativ `AQUARIUM_OPENWA_TOKEN` in `aquarium.env` setzen: Er hat Vorrang, das Feld
  in der App ist dann gesperrt. Wird eine Sicherung auf einer Installation mit anderem Secret Key zurückgespielt, ist
  der gespeicherte Token nicht mehr lesbar und muss neu eingegeben werden.
- **Netz:** Die App folgt keinen Weiterleitungen von OpenWA (der Token soll nicht an eine andere Adresse gehen). Läuft
  OpenWA auf einem anderen Rechner, geht der Token per `http://` unverschlüsselt durchs Heimnetz; mit HTTPS vor OpenWA
  (Reverse Proxy) ist er geschützt.

## Wasserwerte aus LabCom (optional)

Wer mit einem PoolLab oder PrimeLab misst, kann die Werte aus der [LabCom-Cloud](https://labcom.cloud/) übernehmen statt
sie einzutippen. Die App liest dort nur und holt je Wasserwert den **letzten Messwert**.

**Einrichten** (Admin, Einstellungen → Wasserwerte aus LabCom):
1. In LabCom in den [Benutzereinstellungen unter GraphQL-API](https://labcom.cloud/pages/user-setting/graphql-api)
   einen API-Token anlegen und kopieren.
2. In der App „Wasserwerte aus der LabCom-Cloud abrufen“ einschalten, den Token einfügen und **Messstellen laden**.
3. Die Messstelle des Aquariums auswählen (gibt es nur eine, ist sie schon gewählt).
4. **Zuordnung** prüfen: Jeder Wasserwert der App bekommt einen Parameter aus LabCom oder „nicht aus LabCom“. Darunter
   stehen der letzte Messwert, umgerechnet in die Einheit der App, und die Grenzwerte aus LabCom.
5. Speichern. Die App ruft die Werte sofort ab, danach alle 15 Minuten (einstellbar).

Wie es arbeitet:

- **Letzter Messwert:** Die neueste Messung kommt mit ihrem Zeitpunkt zu den eigenen Wasserwerten. Ältere Messungen aus
  LabCom übernimmt die App nicht, der Verlauf wächst ab der Einrichtung. Von Hand eintragen geht weiter; es zählt der
  neueste Wert, egal woher.
- **Jede Messung einmal:** Wer einen übernommenen Wert in der App ändert oder löscht, bekommt ihn nicht wieder. Wird die
  letzte Messung in LabCom berichtigt oder gelöscht, ändert die App den übernommenen Wert mit.
- **Grenzwerte:** Hat LabCom für den Parameter einen
  [Idealbereich](https://labcom.cloud/pages/user-setting/ideal-ranges), gilt er für Ampel, Diagramm und Alarme, sonst gelten
  die Grenzwerte unter Wasser → Parameter. Dort bleiben die eigenen immer änderbar. Passt der Bereich aus LabCom nicht
  zum Aquarium (z. B. Vorgaben für Pools), in der Zuordnung den Haken „Grenzwerte aus LabCom nehmen“ entfernen. Der
  Zielwert kommt immer aus der App; liegt er außerhalb des Bereichs aus LabCom, zählt er nicht.
- **Einheiten:** mg/l und ppm gelten als gleich, Alkalinität und Härte in mg/l CaCO₃ rechnet die App in °dH um
  (17,848 mg/l = 1 °dH), µg/l in mg/l, mS/cm in µS/cm. Alles andere braucht einen **Umrechnungsfaktor** („Einheit
  anders umrechnen“), auch wenn LabCom z. B. Nitrat-Stickstoff misst und die App Nitrat zeigen soll (Faktor 4,43).
- **Skalierungsfaktor:** Je Wasserwert multipliziert die App neue Messwerte damit, zusätzlich zur Umrechnung der Einheit.
  Beispiel: Probe 1:1 mit destilliertem Wasser verdünnt, Faktor 2, aus 5,2 werden 10,4 °dH. Der Faktor gilt nur für
  Messungen, die danach dazukommen. Schon übernommene Werte und die Grenzwerte aus LabCom ändert er nicht.
- **Außerhalb des Messbereichs (OverRange/UnderRange):** Solche Messungen ignoriert die App, auch wenn LabCom dafür eine
  riesige Zahl liefert. Der letzte brauchbare Wert bleibt stehen und die Kachel weist darauf hin, bis ein neuerer Wert
  da ist (aus LabCom oder von Hand). Bei Werten wie Nitrit oder Phosphat heißt UnderRange meist „praktisch nichts drin“;
  mit **UnderRange als 0 speichern** in der Zuordnung zählt die Messung dort als 0.
- **Token:** liegt verschlüsselt in der Datenbank und geht nur an `backend.labcom.cloud`. Alternativ
  `AQUARIUM_LABCOM_TOKEN` in `aquarium.env` setzen; er hat Vorrang. Der Server braucht dafür Zugang zum Internet.

## HTTPS und Zugriff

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

**Nur über den Proxy erreichbar machen:** Läuft der Proxy im selben LXC, kann die App nur noch auf `127.0.0.1` lauschen.
Dann ist sie im Heimnetz nur über HTTPS erreichbar und niemand umgeht den Proxy über `http://<LXC-IP>:8081`. Dazu in
`/etc/aquarium/aquarium.env` eintragen:
```
AQUARIUM_HOST=127.0.0.1
```
und `systemctl restart aquarium`. Ohne diesen Eintrag lauscht die App wie bisher auf allen Adressen. Läuft der Proxy auf
einem anderen Rechner, den Eintrag weglassen.

## Sicherung

Vor jedem Update sichert `install.sh` die Datenbank nach `/var/lib/aquarium/backups/`, und die App legt vor jeder
Migration eine weitere Sicherung dort ab. Unter Einstellungen → Sicherung lassen sich Sicherungen auch selbst anlegen,
herunterladen und wiederherstellen.

**Von Hand sichern:** Die Datenbank läuft im WAL-Modus, neben `aquarium.db` liegen `aquarium.db-wal` und `aquarium.db-shm`. Bei laufendem Dienst ist die `.db`-Datei allein nicht vollständig. Für eine Kopie Einstellungen → Sicherung verwenden (oder den Dienst vorher stoppen); die Sicherungen dort sind einzelne, vollständige Dateien.

**Automatische Sicherung:** Die App sichert die Datenbank täglich (Standard 03:30 Uhr) nach `/var/lib/aquarium/backups/` und behält je Tag die letzte Sicherung der letzten 7 Tage und je Woche die letzte der letzten 4 Wochen. Einstellbar unter Einstellungen → Sicherung. Für eine Kopie außerhalb des LXC dort einen Zielordner eintragen, z. B. eine eingehängte NAS-Freigabe unter `/mnt/nas/aquarium`, auf die der Benutzer `aquarium` schreiben darf (Ordner unter `/home` gehen nicht, der Dienst sieht sie nicht). Im Docker-Container muss der Zielordner als Volume eingebunden sein. Schlägt eine Sicherung oder die Kopie fehl, kommt eine Push-Nachricht.

## Sicherheit

- **Startpasswort:** Bei einer neuen Installation erzeugt die App ein zufälliges Passwort für `admin`. `deploy.sh` zeigt es
  am Ende an, außerdem steht es in `/var/lib/aquarium/initial_password` (nur für den Dienst lesbar,
  `sudo cat /var/lib/aquarium/initial_password`). Nach der ersten Anmeldung verlangt die App ein eigenes Passwort und
  löscht die Datei. Installationen, die vor 2.19.0 eingerichtet wurden, behalten ihr Konto unverändert. Passwort vergessen:
  `bash scripts/reset_password.sh admin`.
- **API-Dokumentation:** `/api/docs` und `/api/openapi.json` sind abgeschaltet. Wer sie zum Entwickeln braucht, setzt in
  `config.yaml` unter `app:` den Wert `api_docs: true` und startet neu.
- **Browser-Schutz:** Die App schickt Sicherheits-Header mit (sie darf nicht in fremde Seiten eingebettet werden, der
  Browser errät keine Dateitypen, Adressen gehen nicht an fremde Seiten). Ein Reverse Proxy muss dafür nichts tun.
- **Dienst:** `aquarium.service` läuft als eigener Benutzer `aquarium` mit eingeschränkten Rechten: Systemordner nur lesbar,
  kein Zugriff auf `/home`, keine Rechte-Erweiterung, nur Netzwerkzugriff über IP. Schreiben darf der Dienst in
  `/var/lib/aquarium` (dort liegen auch die Einstellungen aus der App) und in eingehängte Ordner wie `/mnt/nas` für die
  Kopie der Sicherung.
- **Python-Pakete:** `install.sh` installiert die Pakete in genau den Versionen aus `backend/requirements.lock` und baut
  dafür eine neue Umgebung, bevor der neue Code kopiert wird. Klappt das nicht (z. B. kein Internet), bricht das Update
  ab und die laufende Version bleibt unverändert. Die vorige Umgebung bleibt für ein Zurück liegen.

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
5. Die App ist unter `http://<Docker-Host>:8081` erreichbar. Anmelden mit `admin` und dem Passwort aus
   `data/initial_password` (`cat data/initial_password`); die App verlangt danach ein eigenes Passwort.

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

## Sprachen

Der Knopf „DE/EN“ in der Menüleiste (auf dem Handy oben rechts) wechselt die Sprache; die Wahl wird im Browser gemerkt, beim ersten Start gilt die Browsersprache. Die App meldet sie auch dem Server, damit Fehlermeldungen, Hinweise und Push-Nachrichten dieselbe Sprache nutzen. Namen, die du selbst vergibst (Geräte, Parameter, Zeitpläne, Wartungsaufgaben), werden nicht übersetzt.

**Weitere Sprache hinzufügen** (z. B. Französisch):
1. Frontend: `frontend/src/app/i18n/en.ts` nach `fr.ts` kopieren und die Werte übersetzen (Schlüssel und Platzhalter wie `{p0}` oder `{n, plural, one {…} other {…}}` unverändert lassen). In `i18n/index.ts` importieren und in `LANGUAGES` und `DICTIONARIES` eintragen. Fehlende Schlüssel fallen auf Deutsch zurück.
2. Backend: `backend/app/locales/en.py` nach `fr.py` kopieren und übersetzen (Schlüssel sind die deutschen Originaltexte). Die Datei wird automatisch gefunden.
3. Frontend neu bauen und den Dienst neu starten.

Neue Texte im Code: Frontend `tr('bereich.schluessel')` im Template bzw. `tl('…')` in TypeScript, Backend `_("Deutscher Text")`.

## Fehlersuche

Log: `journalctl -u aquarium -f` (Docker: `docker compose logs -f`). Was bei einer Push-Nachricht zu tun ist, steht in [Was tun bei welchem Alarm](ALARME.md).

| Meldung in der App | Ursache |
|---|---|
| „InfluxDB nicht erreichbar“ | URL, Token oder Netzwerk prüfen |
| „Keine Temperaturdaten gefunden“ | Bucket, Measurement, Field oder Tags der Temperatur stimmen nicht |
| „Messwert ist X Minuten alt“ | Sensor oder ioBroker-Logging liefert nichts mehr. Ändert sich die Temperatur nur selten, kann auch das Logging „nur Änderungen“ ohne Wiederholung die Ursache sein; zuverlässiger ist die Ausfallerkennung (siehe oben) |
| „Temperatursensor ausgefallen“ (Übersicht) | Fühler, Shelly oder Verbindung; Ursache steht dabei, siehe [Was tun bei welchem Alarm](ALARME.md) |
| „ioBroker ist nicht erreichbar“ | URL/Port, Adapter läuft, Zugangsdaten. Solange gelten alle Gerätezustände als unbekannt |
| „InfluxDB liefert keine aktuellen Werte. Die Temperatur kommt solange direkt aus ioBroker …“ | InfluxDB weg oder das Logging des Sensors steht; die Ersatzquelle springt ein |
| Push „Hintergrundaufgabe hängt“ | Ein Takt der App läuft nicht mehr (Einstellungen → System zeigt welcher). App neu starten, Log prüfen |
| Push „Automatische Sicherung fehlgeschlagen“ | Platte voll, Rechte, oder der Zielordner (NAS) ist nicht eingehängt. Meldung steht unter Einstellungen → Sicherung |
| „Einige gespeicherte Einstellungen sind ungültig …“ (Einstellungen) | Ein in der App gespeicherter Abschnitt passt nicht mehr (z. B. nach einem Update mit strengeren Grenzen) und gilt deshalb nicht, die übrigen schon. Abschnitt prüfen und neu speichern oder zurücksetzen |
| „Unbekannter Push-Dienst“ | Der Browser nutzt einen Push-Dienst, den die App nicht kennt |
| WhatsApp: „OpenWA nicht erreichbar“ | Adresse oder Port falsch, OpenWA läuft nicht, oder eine Firewall dazwischen. Die URL ohne `/api` eintragen |
| WhatsApp: „OpenWA lehnt den API-Token ab“ | Schlüssel gelöscht, abgelaufen oder falsch kopiert. Neuen Schlüssel in OpenWA anlegen und eintragen |
| WhatsApp: „Für diesen Server ist noch kein API-Token gespeichert“ | Die Server-URL zeigt auf einen anderen Rechner als beim Speichern des Tokens. Token neu eingeben |
| WhatsApp: „Die WhatsApp-Sitzung ist nicht verbunden“ | Handy der Zweitnummer war lange offline oder die Verknüpfung wurde gelöst. Im OpenWA-Dashboard neu koppeln (QR-Code) |
| WhatsApp: Testnachricht „angenommen“, kommt aber nicht an | Einmal vom Handy an die Zweitnummer schreiben und sie als Kontakt speichern. Bei Gruppen muss die Zweitnummer Mitglied sein |
| WhatsApp: „Das ist die Nummer der OpenWA-Sitzung selbst“ | Als Empfänger ist die Zweitnummer eingetragen. Die eigene Nummer oder eine Gruppe eintragen |
| LabCom: „LabCom lehnt den API-Token ab“ | Token in LabCom gelöscht oder unvollständig kopiert. In LabCom unter Benutzereinstellungen einen neuen anlegen und eintragen |
| LabCom: „LabCom nicht erreichbar“ | Der Server kommt nicht ins Internet oder erreicht `backend.labcom.cloud` nicht (Firewall, DNS). Die bisherigen Werte bleiben stehen |
| LabCom: neue Messung fehlt | Die LabCom-App auf dem Handy muss erst synchronisieren. Danach auf der Seite Wasser „Jetzt abrufen“. Sonst die Zuordnung prüfen |
| LabCom: „Messung liegt in der Zukunft“ | Uhr am Photometer stellen. Die Messung zählt, sobald ihr Zeitpunkt erreicht ist |
| „Schaltprotokoll kann nicht gespeichert werden“ | Bucket `aquarium` fehlt oder der Token hat kein Schreibrecht |
| Stromverbrauch um Faktor 1000 falsch | `unit` (`Wh`/`kWh`) beim Energiezähler stimmt nicht |
| Push-Schalter nicht verfügbar | Seite läuft über HTTP statt HTTPS |
| Docker: InfluxDB/ioBroker nicht erreichbar | In `config.yaml` steht `localhost` statt der echten IP |
| Dienst startet nicht, im Log `status=226/NAMESPACE` | Der LXC erlaubt die Abschottung des Dienstes nicht (selten, ältere Proxmox-Versionen ohne „Nesting“). Im Proxmox unter Optionen → Funktionen „Nesting“ einschalten, oder mit `systemctl edit aquarium` die Zeilen `[Service]` und `PrivateTmp=no`, `ProtectHome=no`, `ProtectSystem=no` eintragen |
| Update bricht ab mit „Python-Pakete ließen sich nicht installieren“ | Kein Internet im LXC oder PyPI nicht erreichbar. Die alte Version läuft unverändert weiter, später erneut versuchen |
| Sicherung auf die NAS scheitert mit „Read-only file system“ | Der Zielordner liegt nicht unter `/mnt`, `/media` oder `/srv`, sondern in einem Systemordner. Freigabe unter `/mnt` einhängen |
