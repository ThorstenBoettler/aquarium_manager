# Änderungen

Alle nennenswerten Änderungen am Aquarien Manager. Versionen folgen [Semantic Versioning](https://semver.org/lang/de/).

## [2.34.0]

### Wasserwerte aus LabCom: UnderRange als 0
- **„UnderRange als 0 speichern“** je Wasserwert unter Einstellungen → Wasserwerte aus LabCom (Standard aus, nicht beim
  pH-Wert): Lag die Messung unter dem Messbereich, speichert die App 0 mit dem Zeitpunkt der Messung, statt sie zu
  ignorieren. Sinnvoll z. B. bei Nitrit, Ammonium und Phosphat. Damit zählt sie auch als Messung für die Erinnerung. Die
  Kachel zeigt dazu „LabCom, unter dem Messbereich“.

### Behoben
- **Hinweis zum Messbereich nach Eingabe von Hand:** „Letzte Messung über dem Messbereich“ blieb auf der Kachel stehen,
  auch wenn danach ein Wert von Hand eingetragen war. Der Hinweis verschwindet jetzt, sobald ein neuerer Wert da ist.

## [2.33.0]

### Wasserwerte aus LabCom: eigener Skalierungsfaktor
- **Skalierungsfaktor je Wasserwert** unter Einstellungen → Wasserwerte aus LabCom: Die App multipliziert damit jeden
  neuen Messwert, z. B. macht Faktor 2 aus einer KH von 5,2 den Wert 10,4 (etwa bei 1:1 verdünnter Probe). Schon
  übernommene Werte bleiben, wie sie sind, ebenso die Grenzwerte aus LabCom. Unter Wasser → Parameter steht der Faktor
  neben dem Namen aus LabCom.
- Der bisherige Faktor für unpassende Einheiten heißt jetzt „Umrechnung der Einheit“.

### Behoben
- **Messung über dem Messbereich (OverRange):** LabCom liefert dafür teils eine riesige Zahl statt eines Textes (bei KH
  rund 56028 °dH). Die App hat sie als Messwert übernommen. Jetzt ignoriert sie solche Messungen, die Kachel zeigt den
  letzten brauchbaren Wert mit dem Hinweis „über dem Messbereich“. Bereits übernommene OverRange-Werte entfernt sie beim
  ersten Abruf nach dem Update.

## [2.32.0]

### Wasserwerte wahlweise aus der LabCom-Cloud
- **Neue Quelle LabCom** (Photometer PoolLab und PrimeLab, [labcom.cloud](https://labcom.cloud/)): Unter Einstellungen →
  **Wasserwerte aus LabCom** den API-Token eintragen, Messstelle auswählen und die Wasserwerte zuordnen (passende
  Namen schlägt die App vor). Standardmäßig aus. Von Hand eintragen geht weiterhin, auch für zugeordnete Werte.
- **Immer der letzte Messwert:** Die App fragt LabCom alle 15 Minuten ab (einstellbar) und übernimmt je Wasserwert die
  neueste Messung mit ihrem Zeitpunkt. Ampel, Trend, Diagramm, Erinnerung, Alarme, Salzrechner und Export arbeiten
  damit wie mit einem eingetragenen Wert. **Jetzt abrufen** auf der Seite Wasser fragt sofort. Wird die letzte
  Messung in LabCom berichtigt oder gelöscht, zieht die App nach; in der App geänderte oder gelöschte Werte bleiben so.
- **Grenzwerte:** Stehen in LabCom welche, gelten sie, sonst die aus dem Aquarien Manager. Je Wasserwert abwählbar.
  Die eigenen bleiben gespeichert und unter Wasser → Parameter änderbar.
- **Einheiten** rechnet die App um, z. B. Alkalinität von mg/l CaCO₃ in °dH. Passt eine Einheit nicht zusammen, wird
  der Wert erst mit eingetragenem Umrechnungsfaktor übernommen. Lag die letzte Messung außerhalb des Messbereichs,
  steht das auf der Kachel.

### Behoben
- **Einstellungen → System:** Bei „Sensorüberwachung“ und „WhatsApp-Versand“ stand statt des Namens der interne
  Textschlüssel.

## [2.31.0]

### Strömungspumpe: Zeitplan wahlweise von der App oder von der SmartDrift
- **Umschalter „Zeitplan von: App | Pumpe“** auf der Seite Zeitpläne (nur bei Ansteuerung über den SmartDrift-Adapter).
  **App** ist wie bisher: der Pumpenplan der App regelt nur die Strömung, mit Wochentagen. **Pumpe** heißt: die
  SmartDrift fährt ihren eigenen Zeitplan mit Modus, Strömung und Frequenz, auch wenn App oder ioBroker nicht laufen.
  Die App-Pumpenpläne ruhen dann (sie bleiben gespeichert). Standard bleibt „App“, die Wahl gilt sofort ohne Neustart.
- **Zeitplan der Pumpe ansehen:** Tageskurve in den Farben der Modi, „Jetzt …“ und der nächste Wechsel, darunter die
  Schritte („ab 07:00 Sine 60 %, Frequenz 40 %“). Unter „In der Pumpe: 7 von 48 Einträgen“ stehen die Einträge so, wie
  sie in der Pumpe gespeichert sind. Steht die Pumpe zu einer Zeit, weil dort kein Eintrag ist, steht das rot darunter;
  umschalten geht dann nur nach Rückfrage.
- **Zeitplan der Pumpe bearbeiten:** ein Plan für alle Tage aus Schritten „ab Uhrzeit gilt …“ (Classic, Sine, Random,
  Constant, Futterpause mit Dauer, Aus), auch über Mitternacht. Die App macht daraus lückenlose Einträge, prüft sie
  schon beim Tippen („Wird zu 7 Einträgen in der Pumpe (von 48), ohne Lücken“) und schreibt sie mit **In die Pumpe
  schreiben**. Das ersetzt den Plan in der Pumpe, auch einen aus der Aqua-Medic-App. Ist der Plan in der Pumpe leer,
  schlägt die App den heute aktiven App-Pumpenplan mit Modus und Frequenz aus der Steuerung vor. Die App merkt sich den
  zuletzt geschriebenen Plan und kann ihn zurückschreiben, falls die Pumpe ihn verliert. Vorbereiten geht auch im
  Betrieb „App“ (aufklappbar „Zeitplan in der Pumpe“).
- **Von Hand übersteuern und „Zurück zum Zeitplan“:** Strömung, Modus oder Frequenz in der Steuerung verstellen schaltet
  den Zeitplan der Pumpe bis zu dessen nächstem Eintrag aus, dann schaltet die App ihn von selbst wieder ein. Der Knopf
  **Zurück zum Zeitplan** in der Pumpenkarte tut das sofort. Fütterung, Wasserwechsel und Szenen mit Dauer schalten
  ihn nach ihrem Ende wieder ein, eine Szene ohne Dauer wirkt wie von Hand. Ist der Zeitplan der Pumpe aus, obwohl er
  gewählt ist (z. B. in der Aqua-Medic-App ausgeschaltet), schaltet die App ihn nach spätestens 30 Sekunden wieder ein;
  ist in den Einstellungen das Übersteuern durch Schalten von außen an, erst ab dem nächsten Eintrag. Ist er leer,
  meldet das die Übersicht.
- **Schaltprotokoll:** neuer Eintrag „Zeitplan der Pumpe“ (an/aus) mit Quelle App, Zeitplan, Extern, Fütterung,
  Wasserwechsel, Szene oder **Programm** (Spülprogramm des Adapters). Der Urlaubsbericht nennt einen ausgeschalteten
  Zeitplan der Pumpe.

### Verbessert
- **Strömung von Hand bei laufendem Zeitplan der Pumpe:** Modus und Frequenz sprangen dabei auf die zuletzt von Hand
  eingestellten Werte. Jetzt bleiben sie so, wie sie gerade aus dem Zeitplan kamen; nur die Strömung ändert sich.

## [2.30.2]

### Verbessert
- **Strömungspumpe nicht verbunden: Meldung jetzt auch auf der Übersicht.** Bei Ansteuerung über den
  SmartDrift-Adapter stand die rote Meldung bisher nur in der Steuerung. Jetzt steht sie zusätzlich oben auf der
  Startseite, z. B. **„Strömungspumpe nicht verbunden (SmartDrift-Adapter aquamedic-smartdrift.0). Die Leistung lässt
  sich gerade weder lesen noch setzen.“** mit dem Link **Zur Steuerung**. Genauso erscheinen dort eine in ioBroker
  nicht gefundene Adapter-Instanz und Fehler, die die Pumpe meldet (z. B. Trockenlauf). Die Meldung kommt und geht wie
  in der Steuerung ohne Verzögerung (die Übersicht fragt alle 5 Sekunden nach). Ist ioBroker selbst nicht erreichbar,
  bleibt es beim bekannten Hinweis in der Gerätekarte.

## [2.30.1]

### Behoben
- **Knöpfe fehlten ohne Erklärung, wenn man nicht angemeldet war:** Bei eingeschaltetem Gastzugang zeigt die App
  ohne Anmeldung alles nur zum Ansehen. Fütterung, Wasserwechsel, Urlaub, Spülen und andere Knöpfe verschwanden dann
  kommentarlos; nur das kleine Symbol oben rechts verriet, dass man als Gast unterwegs ist. Jetzt steht oben auf jeder
  Seite **„Nicht angemeldet: Du siehst die App nur als Gast …“** mit dem Link **Anmelden**, und an Stelle der
  ausgeblendeten Knöpfe steht **„Nur ansehen“** (für Gäste mit Link zur Anmeldung, für die Rolle Viewer mit dem Grund).
- **Ungültig gewordene Anmeldung führt zur Anmeldeseite:** War die gespeicherte Anmeldung eines Geräts nicht mehr gültig
  (abgelaufen, unter „Angemeldete Geräte“ abgemeldet, Passwort geändert), fiel die App bei eingeschaltetem Gastzugang
  still auf „Gast“ zurück. Jetzt kommt die Anmeldeseite mit dem Hinweis, dass die Anmeldung auf diesem Gerät nicht mehr
  gilt. „Ohne Anmeldung ansehen“ bleibt möglich.
- **Anmeldestatus wird nachgezogen:** Die App fragt ihn jede Minute und beim Zurückkommen in die App neu ab. Eine auf
  Handy oder Tablet nach Stunden wieder geöffnete Home-Bildschirm-App merkt so, wenn die Anmeldung inzwischen ungültig
  ist; ging die erste Abfrage beim Start ins Leere, fehlen die Knöpfe nicht mehr bis zum Neuladen. Geänderte Rollen und
  Funktionsschalter greifen ohne Neuladen.
- **Abgelehnte Anmeldungen im Journal:** Der Server schreibt einmal pro Stunde und Gerät, warum er eine Anmeldung nicht
  angenommen hat (Signatur passt nicht, abgelaufen, Sitzung abgemeldet oder unbekannt, Konto deaktiviert), mit einer
  kurzen Kennung, nie dem Token selbst: `journalctl -u aquarium | grep "Anmeldung eines Geräts"`.

## [2.30.0]

### SmartDrift: Modus, Frequenz und Spülen in der Steuerung
- **Modus:** Bei Ansteuerung über den SmartDrift-Adapter hat die Pumpenkarte jetzt einen Umschalter **Classic, Sine,
  Random, Constant** (Namen wie in der Aqua-Medic-App). Ein Tipp schaltet sofort (`control.mode`).
- **Frequenz:** zweiter Regler **Frequenz 5–100 %** mit Kurzwahl 5, 25, 50, 75, 100 % unter der **Strömung** 30–100 %
  (`control.frequency`). Wie bei der Strömung wird beim Loslassen gesendet. Im Modus Constant ist er ausgegraut, weil
  die Pumpe dann gleichmäßig läuft. Ist die Pumpe aus, gelten Modus und Frequenz beim nächsten Einschalten.
- **Spülen:** Knopf **Spülen starten** startet das Spülprogramm des Adapters (`programs.rinse`): die Pumpe läuft
  konstant mit der Leistung und Dauer aus den Einstellungen der Adapter-Instanz (Standard 75 % für 15 Min.), danach
  stellt der Adapter Modus, Strömung, Frequenz, Ein/Aus und den Zeitplan der Pumpe von vorher wieder her, auch wenn die
  App gerade nicht läuft. Die Karte zeigt Leistung und Dauer, während des Spülens die Restzeit, das Ende und die Werte
  danach; **Spülen beenden** bricht vorzeitig ab. Leistung und Dauer stellt man in ioBroker ein, die App liest sie nur.
- **Während des Spülens** sind Modus, Strömung und Frequenz gesperrt, der Pumpenplan wartet (der Wechsel zählt nicht als
  „von Hand übersteuert“). Fütterung, Wasserwechsel und Szenen mit Pumpen-Aktion beenden ein laufendes Spülen zuerst und
  merken sich den Zustand von davor. Während Fütterung oder Wasserwechsel lässt sich Spülen nicht starten.
- **Schaltprotokoll:** „Spülen“ steht wie die Fütterung mit Start, Ende, Quelle und Benutzer im Protokoll, auch wenn es
  in ioBroker gestartet wurde.
- **Pumpenplan, Szenen, Fütterung und Wasserwechsel** setzen weiterhin nur die Strömung; Modus und Frequenz bleiben, wie
  sie zuletzt eingestellt wurden. Läuft der eigene Zeitplan der Pumpe, zeigt die Karte dessen Modus und Frequenz; wer
  etwas verstellt, schaltet ihn aus.
- **Einstellungen:** „Adapter prüfen“ meldet zusätzlich Modus, Frequenz sowie Leistung und Dauer des Spülens.
- **Demo** und **Klicktest:** Die Demo simuliert Modus, Frequenz und das Spülprogramm; der Klicktest startet eine zweite
  Demo mit SmartDrift-Pumpe und prüft Modus, Frequenz, Spülen und den Protokolleintrag.
- Keine Datenbank-Migration, keine neuen Einstellungen.

## [2.29.0]

### WhatsApp-Benachrichtigungen über OpenWA (optional)
- **Zweiter Kanal neben Push:** Unter Einstellungen > Benachrichtigungen gibt es den Bereich **WhatsApp (OpenWA)** (nur
  Admin). Damit gehen ausgewählte Meldungen zusätzlich als WhatsApp-Nachricht an genau einen Empfänger, eine
  Telefonnummer oder eine Gruppe, über eine selbst betriebene [OpenWA](https://github.com/rmyndharis/OpenWA)-Instanz.
  Ein- und ausschaltbar; ohne Einrichtung ändert sich nichts.
- **Einrichtung in der App:** Server-URL, API-Token, Sitzung („Sitzungen laden“ oder Session ID einfügen) und Empfänger
  (Nummer mit Ländervorwahl in beliebiger Schreibweise oder Gruppe über „Gruppen laden“). „Verbindung prüfen &
  Testnachricht“ prüft Schritt für Schritt Server, Token, Sitzung und Empfänger und schickt eine Testnachricht.
- **Selbst wählen, was per WhatsApp kommt:** „Was gemeldet wird“ zeigt bei eingeschaltetem WhatsApp zwei Spalten,
  **Push** und **WhatsApp**. Standard für WhatsApp: alle Alarme, Entwarnung und Urlaubsbericht an, tägliche Übersicht
  und Vorrat aus.
- **Token sicher abgelegt:** Der API-Token wird verschlüsselt in der Datenbank gespeichert, nie wieder angezeigt und
  nur an den Server geschickt, für den er eingegeben wurde. Alternativ `AQUARIUM_OPENWA_TOKEN` in `aquarium.env`.
- **Zuverlässiger Versand:** eigene Hintergrundaufgabe, damit Push nie auf OpenWA wartet. Gleichzeitige Meldungen gehen
  als eine Nachricht raus, höchstens 20 Nachrichten pro Stunde, Wiederholung bis zu einer Stunde ohne doppelte
  Nachrichten. Die letzten Nachrichten mit Zustand stehen in den Einstellungen.
- **Neue Push-Meldung „WhatsApp-Versand gestört“:** wenn OpenWA länger als 15 Minuten (einstellbar) nicht erreichbar
  oder die Sitzung getrennt ist, sofort bei einer endgültig nicht zugestellten Nachricht, mit Entwarnung. Abschaltbar.
- **Push ohne Abo:** Ist WhatsApp eingerichtet, prüft die App die Alarme auch dann, wenn kein Gerät Push abonniert hat.
- **Demo:** simuliert OpenWA, sodass Einrichtung und Testnachricht ohne echte Instanz ausprobiert werden können.
- **Abhängigkeit:** `cryptography` steht jetzt direkt in `requirements.txt` (war schon über `pywebpush` installiert).

## [2.28.0]

### Strömungspumpe direkt über den SmartDrift-Adapter
- **Zweite Ansteuerung:** Unter Einstellungen > Pumpe gibt es jetzt „Ansteuerung“: wie bisher **0–10 V** über einen
  Datenpunkt (0–100 %) oder **SmartDrift-Adapter (direkt)** über den ioBroker-Adapter
  [aquamedic-smartdrift](https://github.com/ThorstenBoettler/ioBroker.aquamedic-smartdrift). Dafür trägt man nur die
  Instanz ein (Standard `aquamedic-smartdrift.0`); „Adapter prüfen“ zeigt, ob die Pumpe verbunden ist, wie sie läuft
  und ob sie Fehler meldet. Das Umschalten braucht einen Neustart. Bestehende Einstellungen bleiben bei 0–10 V.
- **Was die App über den Adapter regelt:** nur die Leistung. 0 % schaltet die Pumpe aus (`control.power`), sonst setzt
  die App `control.flow` und schaltet die Pumpe bei Bedarf ein. Wellenmodus und Frequenz bleiben, wie sie an der Pumpe
  eingestellt sind. Läuft der eigene Zeitplan der Pumpe oder ihre Futterpause, schaltet die App beides aus, sobald sie
  einen Wert setzt; bis dahin zeigt sie, was die Pumpe gerade tatsächlich tut.
- **30-%-Untergrenze:** Die SmartDrift läuft nicht unter 30 %. Die App setzt Werte von 1–29 % deshalb als 30 %, auch aus
  alten Pumpenplänen, Szenen und dem Schieberegler, damit Pumpenplan, Szenen und Wasserwechsel/Fütterung die Abweichung
  nicht für eine Änderung von außen halten. Neue Pumpenplan-Schritte und „Beim Füttern/Wasserwechsel auf“ unter 30 %
  (außer 0 %) lehnt sie mit einem Hinweis ab. Die Kurzwahl in der Steuerung bietet 0, 30, 50, 75 und 100 %.
- **Steuerung:** Die Pumpenkarte zeigt, wenn die Pumpe nicht verbunden ist (Regler gesperrt), Fehler meldet (z. B.
  Trockenlauf, Rotor blockiert), ihr eigener Zeitplan oder ihre Futterpause läuft oder ein Programm des Adapters läuft.
- **Push:** Neue Art „Strömungspumpe (SmartDrift)“ (Standard an): Meldung, wenn die Pumpe Fehler meldet oder länger als
  die Verbindungs-Wartezeit nicht verbunden ist, mit Entwarnung.
- **Pumpenplan, Szenen, Wasserwechsel und Fütterung** funktionieren mit beiden Ansteuerungen gleich. Ist die Pumpe beim
  Start von Fütterung/Wasserwechsel nicht verbunden, schaltet die App sie nach, sobald die Verbindung wieder steht.
- **Demo:** Mit `pump.interface: smartdrift` simuliert der Demo-Modus den Adapter (inklusive 30-%-Untergrenze).

## [2.27.0]

### Ausfall des Temperatursensors erkennen
- **Problem bisher:** Fiel der Temperatursensor aus, schrieb ioBroker (InfluxDB-Adapter mit „nur Änderungen“ und
  Wiederholung) den letzten Wert einfach weiter. Übersicht, Heizungsregelung und Sicherheitsabschaltung arbeiteten mit
  einem eingefrorenen Wert, und es kam keine Meldung.
- **Fühler direkt am Shelly abfragen:** Die App fragt den Fühler alle 30 Sekunden selbst am Shelly ab (ab Gen2,
  `Temperature.GetStatus`). Dieser Wert steuert jetzt Heizungsregelung, Sicherheitsabschaltung, Alarme und Übersicht;
  die InfluxDB liefert nur noch Verlauf und Statistik. Ein Shelly-Passwort kommt bei Bedarf als
  `AQUARIUM_SHELLY_PASS` in die `aquarium.env`.
- **Erkannte Ausfälle:** Fühler liefert keinen Wert (Kabel ab, defekt), unplausibler Wert (außerhalb 5–40 °C) oder
  Shelly zweimal hintereinander nicht erreichbar (offline; „App erreicht den Shelly nicht“, wenn ioBroker ihn noch
  sieht). Dazu prüft die App den Online-Datenpunkt und das Lebenszeichen in ioBroker (beim Shelly-Adapter `uptime`,
  Ausfall nach Standard 3 Minuten ohne Änderung). Solange der Shelly direkt einen gültigen Wert liefert, melden diese
  beiden nur „Verbindung zum Sensor gestört“, die Regelung läuft weiter. Ohne Direktabfrage gelten sie als Ausfall.
- **Reaktion:** Die Regelung reagiert sofort. Einstellbar ist, ob der Heizstab dann **an bleibt und sein eingebauter
  Regler übernimmt** (Standard, das Laufzeitlimit ruht solange) oder ausgeschaltet wird. Die Sicherheitsabschaltung
  löst wegen eines Ausfalls nur bei „ausschalten“ aus; Übertemperatur löst sie weiter aus. Von Hand geschaltet,
  Wasserwechsel und Fütterung haben Vorrang.
- **Meldung:** Push-Nachricht mit Ursache, z. B. „Temperaturfühler defekt“, wenn der Ausfall länger als eingestellt
  besteht (Standard 1 Minute), mit Entwarnung, sobald wieder 2 Minuten lang gültige Werte kommen. Bei offline oder
  ohne Lebenszeichen nennt sie auch die Geräte, die am selben Shelly hängen. Während eines Ausfalls kommen keine
  zusätzlichen Meldungen „Messwert veraltet“ oder „Temperatur zu niedrig“ mit dem eingefrorenen Wert.
- **Anzeige:** Die Temperaturkachel der Übersicht zeigt „Temperatursensor ausgefallen“ mit Ursache und Beginn, den
  letzten gültigen Wert ausgegraut. Die Heizungskarte zeigt „Sensor ausgefallen“. Im Temperaturverlauf erscheint der
  Ausfall als graues Störungsband (Tooltip z. B. „Sensorausfall: Shelly offline“).
- **Einstellungen → Temperatur & Heizstab-Schutz:** „Ersatzquelle ioBroker“ heißt jetzt „Temperatursensor und
  Ausfallerkennung“. Neu: Shelly-Adresse und Komponente, Online- und Lebenszeichen-Datenpunkt, Fristen und Verhalten
  bei Sensorausfall. „Vorschläge übernehmen“ füllt die Felder aus dem Temperatur-Datenpunkt (Shelly-Adresse aus
  `hostname`, `online`, `uptime`), „Überwachung testen“ zeigt z. B. „24,9 °C direkt vom Shelly · ioBroker 24,9 °C ·
  online · Lebenszeichen vor 9 s“. Ein Hinweis warnt, wenn statt des Fühlers die Innentemperatur des Shelly
  eingetragen ist. Alle Felder leer = keine Überwachung, alles gilt ohne Neustart.
- **Demo:** Die Demo hat einen simulierten Shelly, einen Sensorausfall vor zwei Tagen im Verlauf und in den
  Einstellungen Knöpfe „Shelly offline“, „Fühler defekt“ und „Lebenszeichen bleibt aus“.
- Kleine Migration beim Start: Die Alarm-Historie speichert jetzt auch die Ausfallursache.

## [2.26.1]

### Behoben
- **Einstellungen öffnen eingeklappt:** Beim Aufruf der Einstellungen war „Allgemein“ immer aufgeklappt (für
  Nicht-Admins „Konto“). Jetzt sind alle Bereiche zu, bis man einen antippt. Der Link „So aktualisieren“ im
  Update-Hinweis öffnet weiterhin direkt „System“.

## [2.26.0]

### Alarme in den Diagrammen
- **Neuer Knopf „Alarme“** (Glocke) neben „Wasserwechsel“ im Temperaturverlauf. Er blendet die Alarme ein und aus, ist
  standardmäßig an und wird je Browser gemerkt.
- **Jeder Alarm erscheint als Band** über die ganze Höhe, von Start bis Ende, mit einem kräftigen Streifen am oberen
  Rand. Temperatur zu niedrig oder zu hoch ist rot, „knapp außerhalb“ heller, „Alarmbereich“ kräftiger. Störungen sind
  grau: Temperaturwert veraltet, ioBroker oder InfluxDB nicht erreichbar, Sicherheitsabschaltung, Heizungsregelung
  ohne Messwerte, Heizstab lief zu lange. Läuft ein Alarm noch, reicht das Band bis jetzt.
- **Tooltip** z. B. „Temperatur zu niedrig (Alarm) 03:07–05:12, tiefster Wert 22,9 °C“ (in °F, wenn eingestellt),
  Legende darunter z. B. „1 Alarm · 1 Störung“. Wechselt ein Alarm von „knapp“ in den Alarmbereich, zählt das als
  ein Alarm mit zwei Abschnitten.
- **Neue Alarm-Historie:** Die App schreibt Start und Ende jedes Alarms in ihre Datenbank (neue Tabelle, Migration
  beim Start). Sie prüft dafür jede Minute wie bisher, jetzt aber auch ohne Push-Abo und bei abgeschalteter Push-Art.
  Es gilt dieselbe Logik wie bei den Push-Nachrichten (Grenzwerte, Hysterese). Verbindungsstörungen beginnen beim
  tatsächlichen Ausfall, ein veralteter Messwert beim letzten Wert. Nach einem Neustart läuft ein noch bestehender
  Alarm weiter, sonst endet er dort, wo die App ihn zuletzt gesehen hat.
- **Wasserwechsel:** Während der Temperaturalarm-Pause entsteht kein neuer Temperaturalarm. Läuft schon einer, endet
  sein Band mit dem Start des Wasserwechsels (Tooltip „unterbrochen: Wasserwechsel“); ist die Temperatur nach der
  Pause noch außerhalb, beginnt ein neues Band. Störungen laufen durch.
- Die Historie beginnt mit diesem Update; frühere Alarme gibt es nicht. Wasserwerte, „Wasserwechsel-Modus noch aktiv“,
  „Fütterung hängt“ sowie Sicherung und Hintergrundaufgaben erscheinen nicht im Diagramm. Übersicht, Wasserwerte und
  Strom bleiben unverändert.
- Neue Abfrage `GET /api/alarms/markers?start=…&end=…` (auch für Betrachter). Die Demo zeigt einen nächtlichen
  Heizstab-Ausfall vor drei Tagen und eine kurze ioBroker-Störung vor fünf Tagen.

## [2.25.0]

### Wasserwechsel in den Diagrammen
- **Neuer Knopf „Wasserwechsel“** neben „Tagebuch“ im Temperaturverlauf und bei den Wasserwerten. Er blendet die
  Wasserwechsel ein und aus, ist standardmäßig an und wird je Browser gemerkt (gilt für alle Diagramme).
- **Eingetragene Wasserwechsel** erscheinen als durchgezogene blaue Linie mit Tropfen. Der Tooltip zeigt Menge
  (Liter und %) und Notiz; ein Klick öffnet die Wasserwechsel-Seite und hebt den Eintrag hervor.
- **Wasserwechsel-Modus** (Start bis Ende laut Schaltprotokoll) erscheint im Temperaturverlauf als hellblaues Band über
  die ganze Höhe, mit Uhrzeit im Tooltip. So erklärt sich ein Knick in der Temperatur, wenn der Fühler kurz draußen war
  oder das Frischwasser kühler ist. Läuft der Modus noch, reicht das Band bis jetzt. Zeiten, in denen die App nicht
  lief, kennt das Schaltprotokoll nicht; dann fehlt das Band, die Linie bleibt.
- Bei den Wasserwerten gibt es nur die Linien. Wasserwechsel lange vor der ersten Messung im Zeitraum bleiben weg, damit
  die Achse nicht gestreckt wird; ein Wechsel nach der letzten Messung wird angezeigt.
- Die Übersicht (24-Stunden-Diagramm) bleibt unverändert.
- Neue Abfrage `GET /api/water/markers?start=…&end=…` (auch für Betrachter). Die Demo zeigt den Wasserwechsel von
  gestern samt Modus und Temperaturknick.

## [2.24.0]

### Fütterung und Wasserwechsel ohne ioBroker-Skript
- **Neuer Haken „Ablauf steuert die App (kein ioBroker-Skript nötig)“** unter Einstellungen → Pumpe & Fütterung, je
  bei Fütterung und Wasserwechsel. Standard aus; wirkt sofort, ohne Neustart.
- **Fütterung:** Die App setzt Trigger und Aktiv-Status in ioBroker, zählt die Restzeit herunter (alle 5 Sekunden) und
  beendet die Fütterung nach der eingestellten Dauer (neues Feld, Standard 10 Minuten). Danach kommen Geräte und
  Pumpe wie eingestellt zurück. Abbrechen geht per Knopf oder Trigger = false in ioBroker. Erneutes Auslösen während
  einer laufenden Fütterung startet die Zeit nicht neu.
- **Wasserwechsel:** Die App setzt den Aktiv-Status passend zu Start und Ende. Es gibt weiter kein automatisches Ende.
- **Start von außen:** Die App liest den Trigger mit und reagiert, wenn ihn jemand in ioBroker ändert (VIS, Taster,
  Sprachassistent), nach wenigen Sekunden.
- **Neustart und Ausfall:** Der Zustand steht in der Datenbank. Nach einem Neustart läuft die Fütterung weiter oder
  endet sofort, wenn ihre Zeit um ist. Ist ioBroker kurz weg, endet die Fütterung trotzdem pünktlich, und die App
  schreibt die Datenpunkte nach, sobald ioBroker wieder da ist.
- Beim Einschalten läuft ein gerade in ioBroker aktiver Modus in der App weiter. Die Meldung „Fütterung hängt“ gibt es
  mit dem Haken nicht mehr, weil die App die Fütterung selbst beendet.

**Umstellen:** Warten, bis weder Fütterung noch Wasserwechsel läuft, dann die Skripte in ioBroker stoppen (ein
Fütterungsskript stellt beim Stoppen oft die Pumpe zurück, wenn gerade gefüttert wird) und danach die Haken setzen. Soll
die Pumpe beim Füttern stehen, „Beim Füttern auf (%)“ auf 0 setzen. Die Datenpunkte bleiben; einen Datenpunkt für
gemerkte Gerätezustände aus dem Wasserwechsel-Skript braucht die App nicht.

## [2.23.0]

### Geräte bei Wasserwechsel und Fütterung
- **Je Gerät einstellbar:** Unter Einstellungen → Geräte gibt es die Haken „Beim Wasserwechsel ausschalten“ und „Beim
  Füttern ausschalten“, unter Pumpe „Beim Wasserwechsel auf (%)“ und „Beim Füttern auf (%)“ (leer = unverändert).
  Standard aus; die Haken wirken sofort, ohne Neustart.
- **Start:** Sobald der Modus läuft, schaltet die App die markierten Geräte aus, auch wenn er per Szene oder direkt in
  ioBroker gestartet wurde (dann nach wenigen Sekunden). Vorher merkt sie sich die Zustände; das übersteht einen
  Neustart der App. Im Schaltprotokoll steht als Quelle „Wasserwechsel“ bzw. „Fütterung“ mit dem Benutzer. Klappt das
  Schalten nicht, versucht die App es erneut, solange der Modus läuft.
- **Während des Modus:** Zeitpläne, Intervalle, automatisch ausgelöste Szenen und das Ende einer Szene schalten
  markierte Geräte nicht ein. Von Hand (auch per Szene) darf jeder schalten; das Gerät bleibt dann am Ende so. In der
  Steuerung steht „Aus wegen Wasserwechsel“ bzw. „Aus wegen Fütterung“. Ist der Heizstab der Regelung fürs Füttern
  markiert, wartet die Regelung bis zum Ende.
- **Ende:** Der Heizstab der Regelung geht an die Regelung zurück, Geräte mit Zeitplan bekommen den Planzustand, die
  Pumpe den Pumpenplan, alle anderen ihren Zustand von vorher. Was vorher schon aus war, bleibt aus. Endet der Modus,
  während die App nicht läuft, holt sie das beim nächsten Start nach.
- **Füttern während des Wasserwechsels:** Ein Gerät, das für beides markiert ist, kommt erst zurück, wenn beides vorbei
  ist, in den Zustand von vor dem ersten.
- **Anzeige:** Unter „Fütterung starten“ und beim Wasserwechsel-Modus steht, was ausgeht. Die Erinnerung
  „Wasserwechsel-Modus noch aktiv“ nennt die Geräte, die noch aus sind.
- **Hängende Fütterung:** Meldet ioBroker die Fütterung länger als 60 Minuten als aktiv, schaltet die App die Geräte
  trotzdem zurück und meldet „Fütterung hängt“ (Kategorie App/System).
- Wird ein Neustart-Abschnitt der Einstellungen unverändert gespeichert (z. B. Fütterung und Wasserwechsel zusammen
  mit der Pumpe), verlangt die Seite keinen Neustart mehr.

### Hinweis zum Update
- Schaltet dein ioBroker-Skript für Fütterung oder Wasserwechsel heute schon Geräte oder die Pumpe, nimm sie dort
  heraus, sobald du sie in der App markierst. Sonst schalten beide.
- Keine Datenbank-Änderung (der Zustand liegt in der vorhandenen Tabelle `settings`).

## [2.22.0]

### Wasserwechsel: Temperaturalarm pausiert
- **Kein Fehlalarm mehr beim Wasserwechsel:** Solange der Wasserwechsel-Modus läuft, hängt der Fühler meist an der
  Luft. Die Push-Meldungen „Temperatur knapp außerhalb“ und „Temperatur im Alarmbereich“ ruhen dann, egal ob der Modus
  in der App, per Szene oder direkt in ioBroker gestartet wurde.
- **Nachlaufzeit:** Nach dem Ende des Modus bleibt der Alarm noch eine einstellbare Zeit stumm (Standard 30 Minuten),
  bis sich das frische Wasser angeglichen hat. Danach wird ganz normal bewertet. Die Zeit zählt ab dem Ende laut
  ioBroker und übersteht auch einen Neustart der App; ein kurzer ioBroker-Aussetzer löst keinen Alarm aus.
- **Keine falsche Entwarnung:** Lief vor dem Wechsel schon ein Temperaturalarm, bleibt er bestehen und endet erst, wenn
  das Wasser nach der Nachlaufzeit wieder im Bereich ist.
- Weiter gemeldet werden „Temperaturwert veraltet“, die Sicherheitsabschaltung und die Meldungen der
  Heizungsregelung. Die Erinnerung „Wasserwechsel-Modus noch aktiv“ sagt jetzt dazu, dass Temperaturalarme pausiert
  sind.
- **Einstellung:** Einstellungen → Benachrichtigungen → Wasserwechsel, Schalter und Nachlaufzeit (0 bis 240 Minuten).
  Erscheint nur, wenn ein Wasserwechsel-Modus eingerichtet ist. Standard an.
- **Übersicht:** Bei der Temperatur steht „Temperaturalarm pausiert (Wasserwechsel)“ bzw. „pausiert bis 14:30“; der
  rote Temperaturhinweis entfällt in dieser Zeit, weil der Wert die Lufttemperatur ist.

### Hinweis zum Update
- Keine Datenbank-Änderung. Die Pause ist nach dem Update eingeschaltet.

## [2.21.1]

### Behoben
- **Update per `git pull` brach ab** mit „Your local changes to the following files would be overwritten by merge:
  frontend/package.json“. Der Frontend-Build in `deploy.sh` hatte die Datei im Projektordner verändert. `deploy.sh`
  merkt sich jetzt vor dem Build, welche der Dateien `frontend/package.json` und `frontend/package-lock.json`
  unverändert sind, und setzt sie nach dem Build wieder auf den Stand aus Git zurück. Die Änderung wird dabei kurz
  angezeigt. Eigene Änderungen an diesen Dateien bleiben unangetastet.
- **Install-Skripte für npm 11.18+ und 12 freigegeben:** Neuere npm-Versionen blockieren Install-Skripte von
  Paketen, die nicht in `allowScripts` stehen, und schlagen `npm install-scripts approve` vor. Genau so kam der
  geänderte `allowScripts`-Block in die `package.json` auf dem Server. Die Freigaben für esbuild, lmdb,
  msgpackr-extract, @parcel/watcher und fsevents stehen jetzt im Repo, ohne feste Versionsnummer, damit
  Paket-Updates sie nicht ungültig machen. Ältere npm-Versionen ignorieren das Feld.

### Hinweis zum Update
- Wer beim Update auf 2.21.0 hängen geblieben ist: einmal
  `cd ~/aquarium_manager && git checkout -- frontend/package.json && git pull && sudo bash deploy/deploy.sh`.
- Keine Datenbank-Änderung.

## [2.21.0]

### Zeitpläne: Intervall-Schaltung
- **Intervall statt durchgehend an:** Jedes Zeitfenster eines Zeitplans hat jetzt die Schaltart „Durchgehend an“ oder
  „Intervall“. Im Intervall schaltet das Gerät z. B. alle 3 Stunden für 15 Minuten ein. Abstand und Einschaltdauer
  lassen sich in Minuten oder Stunden eingeben (Abstand 5 Minuten bis 24 Stunden, Dauer kürzer als der Abstand).
- **Zeitfenster bleibt erhalten:** Von- und Bis-Zeit begrenzen das Intervall, z. B. nur von 8 bis 20 Uhr, auch mit
  Sonnenauf- und -untergang. „Ganzer Tag“ setzt 00:00 bis 00:00 und schaltet rund um die Uhr. Die erste Phase beginnt
  am Fensteranfang, die letzte endet spätestens mit dem Fenster.
- **Vorschau im Formular:** Unter den Eingaben stehen die Einschaltzeiten, z. B. „4× an, um 08:00, 11:00, 14:00,
  17:00, jeweils 15 min“. Tagesbalken, „Heute“ und der nächste Schaltpunkt zeigen die einzelnen Phasen; bei vielen
  Phasen fasst „Heute“ sie zusammen („12× an zwischen 00:00 und 22:15“).
- Intervall-Fenster lassen sich mit normalen Fenstern im selben Zeitplan mischen. Manuelles Schalten übersteuert wie
  bisher bis zum nächsten Schaltpunkt, bei Intervallen also bis zur nächsten Phase.
- Einige bisher fest deutsche Texte auf der Zeitpläne-Seite (Gerätestatus, Mo–Fr, Wochenende, Sonnenzeiten) sind
  jetzt auch auf Englisch übersetzt.

### Hinweis zum Update
- Datenbank-Migration `0012` (zwei neue Spalten an den Zeitfenstern, vorher automatische Sicherung). Bestehende
  Zeitpläne bleiben unverändert „durchgehend an“.

## [2.20.1]

### Wartung
- Keine neuen Funktionen und keine Änderung an der Bedienung. Diese Version bündelt die Paket-Updates seit 2.20.0.
- **Frontend:** Angular 22.3.2 (Fehlerbehebungen), Schriften Bricolage Grotesque und Figtree 5.3.1.
- **Entwicklung und Tests:** Vitest 5.1, Prettier 3.10.2. GitHub Actions auf aktuellen Hauptversionen
  (Checkout, Node, Python und die Docker-Schritte).
- **Dependabot** schlägt keine neue TypeScript-Hauptversion mehr vor, bis Angular TypeScript 7 unterstützt. Angular 22
  verlangt TypeScript 6.0, mit TypeScript 7 lässt sich das Frontend nicht installieren.

### Hinweis zum Update
- Keine Datenbank-Änderung. `deploy.sh` baut das Frontend wie gewohnt neu.

## [2.20.0]

### Bestand: Steckbrief und Wert des Besatzes
- **Steckbrief je Art:** Herkunft, Fortpflanzung, Temperatur, Wasserwerte, Verhalten, Haltung, Endgröße,
  Aquariengröße und Ernährung, alles optional. Kurze Angaben sind einzeilig (bis 200 Zeichen), längere Texte
  mehrzeilig (bis 2000 Zeichen). Die Detailseite zeigt ihn als eigene Karte; am Handy sind lange Texte zuerst
  gekürzt und klappen mit „mehr anzeigen“ auf. Leere Felder bleiben ausgeblendet.
- **Eigene Felder:** Bis zu 20 zusätzliche Felder mit eigener Bezeichnung, z. B. „Licht“ bei Pflanzen. Schon
  benutzte Bezeichnungen werden beim Tippen vorgeschlagen.
- **Abgleich mit dem Becken:** Temperatur und pH-Wert werden als Bereich „von bis“ eingetragen (Temperatur auch in
  °F). Der Steckbrief zeigt, ob die aktuelle Beckentemperatur und der zuletzt gemessene pH-Wert passen; passt etwas
  nicht, trägt die Kachel in der Übersicht ein Warndreieck.
- **Wert des Besatzes:** Neues Feld „Preis pro Stück“ bei der Art. Die Bestandsübersicht zeigt den Wert aller Tiere,
  die gerade im Becken sind, passend zum Typ-Filter, und nennt Arten ohne Preis. Ein Einzeltier mit eigenem
  Kaufpreis zählt mit diesem Preis; abgegebene und verstorbene Tiere zählen nicht mehr. Die Detailseite zeigt Preis
  und Wert der Art.
- Der CSV-Export des Bestands enthält Preis pro Stück, Wert und alle Steckbrief-Felder.
- Die Datenbank bekommt dafür neue Spalten (Migration 0011, läuft beim Start automatisch). Bestehende Arten bleiben
  unverändert.

## [2.19.0]

### Sprache je Benutzer
- **Push-Nachrichten in der eigenen Sprache:** Jede Person bekommt Alarme, Entwarnungen, Erinnerungen, Vorrat- und
  Urlaubsnachrichten in der Sprache, die sie in der App gewählt hat. Vorher galt eine Sprache für alle, und wer zuletzt
  umgeschaltet hatte, bestimmte die Sprache der Push-Nachrichten für den ganzen Haushalt.
- Antworten und Fehlermeldungen kommen in der Sprache des jeweiligen Geräts, ohne andere Geräte umzustellen.
- Für Meldungen ohne Empfänger gilt die Sprache, die ein Admin zuletzt gewählt hat (beim Gastzugang die zuletzt
  gewählte). Die Datenbank bekommt dafür eine Spalte (Migration 0010, läuft beim Start automatisch).

### Sicherheit
- **Zufälliges Startpasswort:** Eine neue Installation bekommt für `admin` ein zufälliges Passwort statt `aquarium`.
  `deploy.sh` zeigt es am Ende an, außerdem steht es in `/var/lib/aquarium/initial_password`; nach dem ersten
  Passwortwechsel wird die Datei gelöscht. Bestehende Installationen und der Demo-Modus bleiben unverändert.
- **API-Dokumentation aus:** `/api/docs` und `/api/openapi.json` waren ohne Anmeldung lesbar. Sie sind jetzt
  abgeschaltet und lassen sich mit `app.api_docs: true` in `config.yaml` einschalten.
- **Sicherheits-Header:** Die App darf nicht mehr in fremde Seiten eingebettet werden, der Browser errät keine
  Dateitypen, Adressen gehen nicht an fremde Seiten.
- **Nur über den Proxy:** Mit `AQUARIUM_HOST=127.0.0.1` in `aquarium.env` lauscht die App nur lokal, wenn Caddy o. Ä.
  im selben LXC davor steht. Ohne Eintrag bleibt alles wie bisher.
- **Dienst stärker abgeschottet:** `aquarium.service` schränkt Kernel-Zugriffe, Namensräume, Rechte und
  Netzwerkarten weiter ein. Schreiben darf der Dienst wie bisher nur in `/var/lib/aquarium` und eingehängte Ordner
  (NAS-Kopie der Sicherung).

### Zuverlässigere Updates
- **Feste Paketversionen:** Die Python-Pakete kommen aus `backend/requirements.lock` in genau den getesteten Versionen.
  Ein Update installiert sie in eine eigene Umgebung, **bevor** der neue Code kopiert wird. Klappt das nicht (z. B. kein
  Internet), bricht das Update ab und die bisherige Version läuft unverändert weiter. Haben sich die Pakete nicht
  geändert, entfällt die Installation, das Update geht schneller. Die vorige Umgebung bleibt für ein Zurück liegen.
- **Dependabot** schlägt wöchentlich Updates für Python- und npm-Pakete und GitHub Actions als Pull Request vor.

### Schneller
- **Aktuelle Temperatur:** Die InfluxDB liefert den letzten Messwert direkt, statt die letzten 7 Tage zu lesen, und
  das Ergebnis wird 10 Sekunden gehalten (Übersicht, Heizungsregelung, Failsafe und Alarme teilen es sich).
- **Übersicht:** Tagesstatistik, Trend und 24-h-Verlauf werden 30 Sekunden gehalten. Mehrere offene Geräte lösen so
  nur noch eine Abfrage aus.

### Dokumentation
- Die README beschränkt sich auf Installation und Update. Neu: [Anleitung](docs/ANLEITUNG.md) für alle im Haushalt,
  [Was tun bei welchem Alarm](docs/ALARME.md) und [Einrichtung und Betrieb](docs/EINRICHTUNG.md) mit Konfiguration,
  Funktionen im Detail, Push, HTTPS, Sicherung, Sicherheit, Docker und Fehlersuche.
- Hinweise wie „ab 2.17.0“ sind aus Anleitungen und Dokumentation entfernt; was wann kam, steht hier im CHANGELOG.

### Tests und Code
- Neue Tests für Failsafe, Push-Fehler, ioBroker- und InfluxDB-Zugriff, Sprache je Benutzer und die neuen
  Sicherheitsfunktionen.
- **Klicktest in der CI:** Bei jedem Push startet die Demo im Browser, öffnet jede Seite auf Desktop und Handy ohne
  Fehler, schaltet ein Gerät und bedient das Handy-Menü (`scripts/e2e.sh`).
- **ruff** prüft den Python-Code in der CI. Dabei gefundene Kleinigkeiten sind behoben.
- `datetime.utcnow()` (veraltet seit Python 3.12) ist ersetzt, der Testlauf ist ohne Warnungen.
- Wasserwert-Alarme hängen nicht mehr am Text der Meldung, ein Sprachwechsel löst also keinen zweiten Alarm aus.

### Hinweis zum Update
- Das erste Update baut die Python-Umgebung neu und braucht dafür Internet; es dauert einmalig etwas länger.
- Startet der Dienst danach in einem älteren LXC nicht (`status=226/NAMESPACE` im Log), steht die Abhilfe in
  [Einrichtung und Betrieb → Fehlersuche](docs/EINRICHTUNG.md#fehlersuche).

## [2.18.0]

### Handy
- **Neues Menü unten:** Übersicht, Steuerung, Wasser und Verlauf stehen in der Leiste, alle übrigen Seiten
  (Zeitpläne, Kosten, Vorrat, Tagebuch, Wartung, Protokoll, Einstellungen) unter **„Mehr“**. Vorher fehlten
  Zeitpläne, Wartung, Protokoll und Einstellungen im Handy-Menü und waren nur über Links auf der Steuerungsseite
  erreichbar; die übrigen Punkte standen mit sehr kleiner Schrift zu siebt nebeneinander.
- **Abzeichen am Handy sichtbar:** „Mehr“ zeigt die Summe der Abzeichen der Seiten darin (überfällige Wartung rot,
  knapper Vorrat gelb), im geöffneten Menü steht die Zahl an der jeweiligen Seite.
- Am Bildschirm bleibt die Seitenleiste mit allen Seiten wie bisher.

### Schneller und sparsamer
- **Keine Abfragen im Hintergrund:** Liegt die App im Hintergrund oder ist der Tab nicht sichtbar, fragt sie den
  Server nicht mehr ab (vorher alle 5 Sekunden auf der Steuerung, alle 30 Sekunden auf der Übersicht). Beim
  Zurückkommen lädt sie sofort, wenn der letzte Stand veraltet ist.
- **Keine gestapelten Anfragen:** Die nächste Abfrage startet erst, wenn die vorige beantwortet ist. Antwortet ioBroker
  langsam, laufen nicht mehr mehrere Anfragen gleichzeitig.

## [2.17.0]

### Neu: Ausfälle bemerken
- **Lebenszeichen nach außen:** Unter Einstellungen → System lässt sich eine Adresse eines externen Wächters eintragen
  (z. B. healthchecks.io oder Uptime Kuma, Monitor-Typ „Push“) und/oder ein ioBroker-Datenpunkt. Die App meldet sich
  dort regelmäßig (Standard jede Minute), solange alle Hintergrundaufgaben laufen. Stürzt sie ab, hängt sie oder ist der
  LXC aus, bleibt die Meldung aus und der Wächter schlägt Alarm. Anleitung in der README unter „Lebenszeichen“.
- **Hintergrundaufgaben werden überwacht:** Polling, Zeitpläne, Heizung, Benachrichtigungen, Vorrat und Sicherung melden
  jeden Durchlauf. Unter Einstellungen → System steht, wann jede zuletzt lief. Hängt eine, kommt eine Push-Nachricht
  (neue Kategorie „System“), und `/api/health` antwortet mit 503 (Docker markiert den Container dann als „unhealthy“).

### Neu: Automatische Sicherung
- Die App sichert die Datenbank **täglich** (Standard 03:30 Uhr) und behält je Tag die letzte Sicherung der letzten
  7 Tage und dazu je Woche die letzte der letzten 4 Wochen. War der Dienst zur Uhrzeit aus, holt er die Sicherung am
  selben Tag nach. Einstellbar unter Einstellungen → Sicherung.
- **Kopie auf die NAS:** Optional kopiert die App jede automatische Sicherung zusätzlich in einen Ordner, z. B. eine
  eingehängte Freigabe unter `/mnt`, und dünnt sie dort genauso aus. Fehlt der Ordner, bleibt die lokale Sicherung, es
  kommt eine Push-Nachricht und nach einer Stunde ein neuer Versuch.

### Wasserwerte in der App-Datenbank
- **Wasserwerte stehen jetzt in der App-Datenbank** und sind damit in jeder Sicherung enthalten. Beim ersten Start
  übernimmt die App alle vorhandenen Werte einmalig aus der InfluxDB (ist sie gerade nicht erreichbar, alle 10 Minuten
  ein neuer Versuch, bis dahin gilt die InfluxDB wie bisher).
- Die InfluxDB bekommt weiterhin jede Änderung (Anlegen, Ändern, Löschen), Auswertungen dort, z. B. in Grafana,
  funktionieren also weiter. Ist sie nicht erreichbar, wird der Wert trotzdem gespeichert.
- Schaltprotokoll, Temperatur- und Stromverlauf bleiben in der InfluxDB.

### Heizung robuster
- **Ersatzquelle für die Temperatur:** Unter Einstellungen → Temperatur lässt sich der ioBroker-Datenpunkt des Sensors
  eintragen. Liefert die InfluxDB nichts oder nur einen Wert, der älter als 5 Minuten ist, lesen Heizungsregelung,
  Sicherheitsabschaltung, Temperaturalarme und Übersicht den Sensor direkt aus ioBroker. Die Übersicht weist dann
  darauf hin; Verlauf und Statistik fehlen, bis die InfluxDB wieder da ist.
- **Laufzeitsperre und Pause überstehen einen Neustart:** Vorher hob ein Neustart der App eine Sperre nach zu langer
  Laufzeit oder eine manuelle Pause auf.

### Behoben
- Die Update-Anleitung unter Einstellungen → System nennt jetzt `git pull && sudo bash deploy/deploy.sh`.
- Demo-Modus und Tests: Die Datenbank liegt in einer Wegwerf-Datei statt im Speicher. Die geteilte Speicher-Datenbank
  konnte bei gleichzeitigen Zugriffen abstürzen (gelegentlich fehlschlagende Tests in GitHub Actions).

## [2.16.0]

### Robuster im Betrieb
- **Push-Alarme kommen zuverlässiger an:** Ist ein einzelnes Gerät nicht erreichbar oder antwortet sein Push-Dienst
  nicht, bekommen die übrigen Geräte die Nachricht trotzdem (vorher brach der Versand beim ersten Netzwerkfehler ab).
  Jede Zustellung hat ein Zeitlimit von 10 Sekunden. Kommt ein Alarm bei keinem Gerät an (z. B. Internet weg), gilt er
  nicht als gesendet, und die App versucht es alle 5 Minuten erneut. Alarme gehen mit hoher Dringlichkeit raus.
- **ioBroker weg = Zustand unbekannt:** Ist ioBroker nicht erreichbar, zeigt die App Geräte, Pumpe, Fütterung und
  Wasserwechsel-Modus als unbekannt, statt die letzten Werte stehen zu lassen. Heizungsregelung und Zeitpläne rechnen
  dann nicht mehr mit einem veralteten Zustand.
- **Eine ungültige Einstellung kostet nicht mehr alle:** Passt ein in der App gespeicherter Abschnitt nicht mehr (z. B.
  nach einem Update mit strengeren Grenzen), gilt nur dieser Abschnitt nicht. Vorher fielen alle Einstellungen aus der
  App weg und es galt nur noch `config.yaml`. Admins sehen oben unter Einstellungen, welcher Abschnitt betroffen ist.
- **Datenbank im WAL-Modus:** Lesen und Schreiben blockieren sich nicht mehr gegenseitig, bei kurzen Sperren wartet die
  App bis zu 15 Sekunden statt mit „database is locked“ abzubrechen. Neben `aquarium.db` liegen jetzt
  `aquarium.db-wal` und `aquarium.db-shm`. Bei laufendem Dienst die `.db`-Datei nicht allein kopieren, sondern
  Einstellungen → Sicherung verwenden; Sicherungen sind weiterhin einzelne, vollständige Dateien.
- Beim Beenden wartet die App auf ihre Hintergrundaufgaben und schließt die Datenbank sauber.

### Sicherheit
- **Push nur an bekannte Dienste:** Push-Abos werden nur noch für die Dienste von Google (Chrome, Edge, Android),
  Mozilla, Apple und Microsoft angenommen. Vorher hätte jeder mit Zugang zur App den Server Anfragen an beliebige
  Adressen im Heimnetz schicken lassen können.
- **InfluxDB-Abfragen abgesichert:** Gerätename (Schaltprotokoll, CSV-Export) und Parameter (Wasserwerte) aus der
  Adresse werden geprüft und in Flux-Abfragen maskiert, ebenso der Bucket-Name. Unbekannte Werte ergeben 404.

### Schneller
- **Komprimierung:** Der Server liefert Seiten, Skripte und API-Antworten mit gzip aus. Das Start-JavaScript schrumpft
  von gut 400 auf knapp 130 kB, die App lädt besonders auf dem Handy spürbar schneller.

## [2.15.0]

### Neu: Installation und Update in einem Schritt
- **`deploy/deploy.sh`** erledigt alles: Frontend bauen, Backend installieren, Dienst neu starten. Update aus Git:
  `cd ~/aquarium_manager && git pull && sudo bash deploy/deploy.sh`.
- **Kein root im Projektordner:** Das Frontend wird als Eigentümer des Ordners gebaut (also der Benutzer, der
  `git pull` ausführt), nicht als root. Build-Ordner, die noch root gehören, gibt das Skript zurück.
- **Nur bauen, wenn nötig:** Sind die Frontend-Quellen seit dem letzten Build unverändert (z. B. Release-Zip), entfällt
  der Build. `--build` erzwingt ihn, `--skip-build` überspringt ihn.
- **Node.js wird bei Bedarf mitgebracht:** Fehlt eine passende Version (Angular braucht 22.22+ oder 24.15+), lädt das
  Skript Node.js von nodejs.org nach `/opt/aquarium/node` (Prüfsumme wird geprüft). Das System-Node bleibt unberührt.
- Nach dem Neustart wartet das Skript, bis die App antwortet, und zeigt Version und Adresse. Bei einem Update mit
  gestopptem Dienst startet es ihn; bei der Erstinstallation erst, nachdem die Konfiguration ausgefüllt ist.
- `deploy/install.sh` bleibt unverändert und wird von `deploy.sh` aufgerufen.

## [2.14.1]

### Behoben: App-Icon auf dem iPhone (iOS 27)
- **„Zum Home-Bildschirm“ zeigt wieder das Aquarium-Icon** statt eines grauen Feldes mit dem Anfangsbuchstaben. iOS 27
  lädt das Icon zwar vom Server, verwendet es im Dialog aber nicht. Das `apple-touch-icon` (180×180, RGB ohne
  Transparenz) steckt deshalb jetzt als Data-URI direkt in der `index.html`.
- Das Manifest wird weiterhin als `application/manifest+json` ausgeliefert; ein neuer Test sichert das ab.
- Neues Skript `scripts/embed_apple_touch_icon.py` erzeugt die Zeile in `frontend/src/index.html` aus
  `frontend/public/apple-touch-icon.png` neu (`--check` prüft nur). Ein Test schlägt fehl, wenn Icon und `index.html`
  nicht zusammenpassen.
- Die übrigen Icons (192, 512, maskable) und das Manifest bleiben für Android und Desktop unverändert.
- **Nach dem Update auf dem iPhone:** App vom Home-Bildschirm löschen, unter Einstellungen → Apps → Safari → Erweitert →
  Websitedaten die Adresse der App löschen und die App über „Zum Home-Bildschirm“ neu hinzufügen.

## [2.14.0]

### Neu: Funktionen ein- und ausschalten
- **Einstellungen → Funktionen** (nur Admin): je ein Schalter für Szenen, Urlaubsmodus, Tagebuch, Bestand, Wartung,
  Vorrat und CSV-Export. Standard ist alles an, nach dem Update ändert sich also nichts.
- **Aus heißt:** Menüpunkt, Kacheln und Knöpfe verschwinden für alle Benutzer, auch auf Übersicht und Steuerung. Die
  übrigen Kacheln rücken ohne Lücke nach. Der Server sperrt die zugehörigen Schnittstellen, ein direkter Link führt zur
  Übersicht.
- **Die Daten bleiben erhalten**, auch in jeder Sicherung. Nach dem Einschalten ist alles wie vorher da.
- **Szenen aus:** Auch zeitgesteuerte Szenen laufen nicht. Eine laufende Szene wird vorher sauber beendet und stellt die
  Geräte zurück. Beim Einschalten werden verpasste Zeiten nicht nachgeholt.
- **Urlaub aus:** Ein laufender Urlaub wird beendet, Statusbericht und Zusammenfassung entfallen (auch nicht nachträglich).
- **Wartung aus:** keine Wartungsaufgaben auf der Übersicht und keine Wartungserinnerungen per Push.
- **Tagebuch aus:** Der Bestand bekommt den Menüpunkt des Tagebuchs. Veränderungen im Bestand legen keine Einträge an,
  die Markierungen in den Diagrammen entfallen.
- **Vorrat aus:** Der Salzrechner beim Wasserwechsel rechnet weiter die Mengen aus, aber ohne Vorschlag zum Abbuchen und
  ohne Abbuchung. Futter und Dünger werden nicht abgebucht, Einkaufsliste, Nachkauf-Pushs und der Futterabgleich im
  Urlaubsmodus entfallen. Feste Gaben aus der ausgeschalteten Zeit werden beim Einschalten nicht nachgebucht.
- **CSV-Export aus:** Alle CSV-Knöpfe und „Daten exportieren“ verschwinden. Die Datenbank-Sicherung bleibt.
- Auch in der `config.yaml` setzbar (Abschnitt `features`).

## [2.13.0]

### Neu: Szenen
- **Mehrere Geräte auf einmal schalten:** Szenen wie „Wartung“, „Nacht“ oder „Fotografieren“ mit Name, Symbol und
  Aktionen: Geräte an oder aus, Strömungspumpe auf einen Wert, Wasserwechsel-Modus starten oder beenden, Fütterung
  starten.
- **Auslösen per Tipp** oben auf der Steuerungsseite (Kacheln über die ganze Breite, auf dem Handy zwei nebeneinander).
  Schaltet eine Szene ein Gerät mit Rückfrage aus (z. B. Filter), fragt die Kachel vorher nach.
- **Mit Dauer und Zurückstellen:** z. B. „Wartung 30 Min.“. Danach kommt der vorherige Zustand zurück, „Beenden“ geht
  jederzeit. Geräte, die zwischendurch jemand anders geschaltet hat, bleiben so. Solange die Szene läuft, greifen
  Zeitpläne und Pumpenplan bei ihren Geräten nicht ein. Laufende Szenen überstehen einen Neustart.
- **Ohne Dauer** wirkt eine Szene wie Schalten von Hand: Zeitpläne gelten ab ihrem nächsten Schaltpunkt wieder.
- **Automatisch auslösen:** bis zu sechs Zeiten je Szene, als Uhrzeit oder nach Sonnenauf-/untergang, mit Wochentagen
  (z. B. „Nacht“ täglich um 22:00). Die Seite Zeitpläne zeigt die Szenen mit ihren Zeiten.
- **Sicherheit:** Den Heizstab der Temperaturregelung kann eine Szene nur ausschalten. Die Regelung pausiert so lange
  (die Heizungskarte zeigt, welche Szene) und übernimmt danach wieder. Die Sicherheitsabschaltung hat immer Vorrang.
- **Schaltprotokoll:** Einträge zeigen die Szene und wer sie ausgelöst hat, das Zurückstellen als „Wartung (Ende)“.
  Der CSV-Export hat dafür eine neue Spalte „Szene“.
- **Rechte:** Ansehen dürfen alle, auslösen, anlegen und ändern User und Admin.
- **Demo-Modus** mit Beispielszenen (Wartung, Nacht, Fotografieren, Urlaub). Der Urlaubsmodus bleibt eine eigene
  Funktion.

### Technik
- Neue Tabelle `scenes` (Migration 0008), API unter `/api/scenes`.

## [2.12.0]

### Neu: Bestandsbuch
- **Reiter Bestand im Tagebuch:** Arten bzw. Gruppen wie „Neonsalmler“ mit Name, wissenschaftlichem Namen (optional), Typ
  (Fisch, Wirbellose, Pflanze, Koralle, Sonstiges), Anzahl, Einsatzdatum, Notizen und Foto.
- **Übersicht** als Kacheln mit Foto (ohne Foto ein Symbol für den Typ), filterbar nach Typ, mit Zusammenfassung wie
  „42 Fische, 16 Wirbellose, 9 Arten“.
- **Veränderungen:** Zugang, Nachwuchs, Abgang, Verlust und „Gezählt“ (setzt die Anzahl) mit Datum und Anzahl. Die Anzahl
  wird automatisch angepasst, auch bei nachträglich eingetragenen Veränderungen. Jede Veränderung legt auf Wunsch einen
  Tagebucheintrag an, der damit auch als Markierung in den Diagrammen erscheint. Zurücknehmen löscht diesen Eintrag mit.
- **Archiv:** Ist eine Art ganz weg, wandert sie ins Archiv statt gelöscht zu werden. Ein neuer Zugang holt sie zurück.
- **Einzeltiere** (optional bei Fischen und Wirbellosen): Name oder Kennung, Einsatzdatum, Geschlecht, Foto, Herkunft
  (Händler, Nachzucht, Tausch), Kaufpreis und Notizen. Sie zählen zur Gesamtzahl, die nie kleiner sein kann als die Zahl
  der aktiven Einzeltiere. Ein Abgang oder Verlust mit ausgewähltem Tier senkt die Anzahl um 1 und legt das Tier im
  Archiv der Gruppe ab.
- **Detailseite** je Art mit Verlauf der Anzahl, allen Veränderungen, Einzeltieren und allen Tagebucheinträgen mit dem
  Schlagwort der Art (Standard: ihr Name, änderbar).
- **Rechte:** Ansehen dürfen alle, ändern User und Admin.
- **CSV-Export** des Bestands (Arten mit Einzeltieren) und der Veränderungen, auf der Seite und unter Einstellungen →
  Daten exportieren. Fotos liegen wie im Tagebuch in der Datenbank und stecken damit in jeder Sicherung.
- Tagebuch: neue Kategorie „Abgang“.

### Technik
- Neue Tabellen `stock_groups`, `stock_animals`, `stock_events` und `stock_photos` (Migration 0007), API unter `/api/stock`.
- Das Tagebuch liegt jetzt unter einem Reiter „Einträge“; Links wie `/tagebuch?eintrag=…` bleiben gültig.

## [2.11.0]

### Neu: Tagebuch mit Fotos
- **Neuer Menüpunkt Tagebuch:** Beobachtungen, Medikamentengaben, Nachwuchs, Neuzugänge, Verluste, Pflanzen und Pflege
  festhalten, mit Zeitpunkt (vorausgefüllt, änderbar), Titel, Notiz, Kategorie und freien Schlagworten wie „Garnelen“.
  Eigene Kategorien lassen sich direkt beim Eintrag anlegen.
- **Fotos:** beliebig viele (bis 12) je Eintrag, auf dem Handy direkt mit der Kamera aufgenommen oder aus der Galerie.
  Der Server verkleinert sie (lange Seite 1920 Pixel, JPEG), dreht sie nach den Kameradaten richtig und entfernt alle
  Metadaten wie die GPS-Position. Antippen öffnet das Foto groß, mit Blättern.
- **Medikamente:** Bei der Kategorie Medikament gibt es zusätzlich Mittel, Dosis und Dauer in Tagen; die Ansicht zeigt,
  bis wann die Behandlung läuft. Keine Erinnerung per Push.
- **Zeitstrahl** nach Monaten, filterbar nach Kategorie, Schlagwort, Suchtext und Zeitraum.
- **Markierungen im Diagramm:** Tagebucheinträge erscheinen als senkrechte Linie in der Farbe ihrer Kategorie im
  Temperaturverlauf und im Wasserwerte-Diagramm, mit Titel im Tooltip. Ein Klick öffnet den Eintrag. Der Knopf
  „Tagebuch“ am Diagramm blendet die Markierungen ein und aus (wird im Browser gemerkt).
- **Rechte:** Ansehen dürfen alle, schreiben User und Admin. Jeder Eintrag zeigt, wer ihn angelegt hat.
- **CSV-Export** der Einträge ohne Fotos (auf der Seite und unter Einstellungen → Daten exportieren).
- **Sicherung:** Fotos liegen in der Datenbank. Sie stecken damit in jeder Sicherung (auch vor Update und Migration)
  und im Docker-Volume `data/`, die Wiederherstellung bringt sie zurück. Die Datenbank wächst je Foto um etwa
  0,3 bis 0,6 MB.

### Technik
- Neue Tabellen `journal_entries` und `journal_photos` (Migration 0006), API unter `/api/journal`.
- Neue Abhängigkeit Pillow für die Bildverarbeitung; `install.sh` und das Docker-Image installieren sie automatisch.
- Handy: Die untere Menüleiste hat jetzt sieben Punkte, die Beschriftung ist auf schmalen Bildschirmen etwas kleiner.

## [2.10.0]

### Neu: Temperatur in °C oder °F
- **Einstellungen → Allgemein → Temperatureinheit:** Grad Celsius oder Grad Fahrenheit. Gilt für alle Anzeigen
  (Übersicht, Verlauf, Diagramme, Heizung, Urlaubsübersicht), für die Eingabefelder der Grenzwerte, Solltemperatur,
  Toleranz, Schaltabstand, Sicherheitsabschaltung und Alarm-Hysterese, für Push-Nachrichten, Urlaubsberichte und den
  CSV-Export der Temperatur. Sofort wirksam.
- Gespeichert und gerechnet wird weiter in °C. Der Temperatursensor muss °C liefern.
- Die Einheit steht in `/api/auth/status` (`temp_unit`), in der config.yaml unter `display.temperature_unit` (C oder F).

### Geändert
- Zielwert und Solltemperatur sind jetzt ein Wert: „Solltemperatur (°C)“ unter Temperatur & Heizstab-Schutz →
  Grenzwerte. Er ist die gestrichelte Linie im Diagramm und der Sollwert der Heizungsregelung. Das eigene Feld
  „Solltemperatur“ bei der Heizungsregelung entfällt.
- Übernahme: Wer in 2.9.0/2.9.1 schon einen Heizstab regeln ließ, behält dessen Solltemperatur (sie ersetzt den alten
  Zielwert). Ohne Heizstab bleibt der Zielwert wie er war. In der config.yaml heißt der Wert `temperature_limits.target`
  (`heating.target_c` wird noch gelesen und übernommen).
- Wird ein Heizstab geregelt, muss eine Solltemperatur eingetragen sein.

## [2.9.1]

### Verbessert
- Einstellungen: Eingabefelder im Raster stehen jetzt bündig in einer Linie, auch wenn eine Beschriftung zweizeilig ist
  (vorher z. B. „Längste Laufzeit am Stück“ nach oben verschoben).
- Heizungsregelung: klarere Beschriftungen für die Laufzeit nach einem Wasserwechsel und den neuen Versuch nach einer
  Abschaltung (Deutsch und Englisch).
- Steuerung: Kacheln neu angeordnet, ohne Lücke in der Mitte. Oben Geräte, Strömungspumpe und rechts Heizung mit
  Fütterung darunter, der Urlaub steht in der zweiten Reihe links. Auf dem Handy bleibt alles untereinander.
- CHANGELOG: hinter den Versionsnummern stehen kein Datum und kein „unveröffentlicht“ mehr.

## [2.9.0]

### Neu: Heizstab nach Temperatur regeln
- **Einstellungen → Temperatur & Heizstab-Schutz → Heizungsregelung:** Ein vorhandenes Gerät als Heizstab wählen
  (genau eines). Die App schaltet es dann nach der Solltemperatur statt nur von Hand: unter Soll − Schaltabstand an,
  über Soll + Schaltabstand aus, dazwischen bleibt der Zustand (Standard 25,0 ± 0,2 °C). Mindestlaufzeit und
  Mindestpause (je 2 Min.) schonen das Relais. Ohne Auswahl bleibt alles wie bisher. Sofort wirksam, ohne Neustart.
- Der Heizstab ist von Zeitplänen ausgenommen (alte Zeitpläne für ihn wirken nicht mehr, neue lassen sich nicht anlegen).
- **Sicherheit:** Kommt länger als 10 Min. kein Messwert (Sensor oder InfluxDB weg), schaltet die App den Heizstab
  aus und alarmiert; sobald wieder Werte kommen, regelt sie weiter. Läuft der Heizstab länger als 2 Std. am Stück,
  wird er abgeschaltet und gesperrt, mit Alarm (Hinweis auf defekten Sensor oder Heizstab). Die Sperre endet, wenn
  die Solltemperatur erreicht ist, nach einer Wartezeit (Standard 60 Min., 0 = nur von Hand) oder über
  „Regelung fortsetzen“.
- **Nach dem Wasserwechsel** braucht frisches Wasser länger: Für 12 Std. nach dem Wasserwechsel-Modus bzw. nach einem
  eingetragenen Wasserwechsel gilt ein höheres Laufzeitlimit (Standard 8 Std.). Während der Wasserwechsel-Modus läuft,
  schaltet die Regelung nicht (wie der Pumpenplan).
- Die **Sicherheitsabschaltung** bei Übertemperatur gilt jetzt automatisch dem gewählten Heizstab und läuft im selben
  Takt wie die Regelung (ein gemeinsamer Messwert). Soll + Schaltabstand muss unter ihrer Freigabe-Temperatur liegen.
- **Von Hand schalten** (App, Shelly-App, Taster) pausiert die Regelung 30 Min. (einstellbar); die Laufzeitgrenze
  gilt trotzdem. „Regelung fortsetzen“ beendet die Pause sofort (User und Admin).
- **Anzeige:** Karte „Heizung“ auf Übersicht und Steuerung mit Zustand, Soll, Ist und Laufzeit. Im Temperaturverlauf
  zeigen Streifen am unteren Rand, wann der Heizstab an war (bis 31 Tage). Im Schaltprotokoll heißt die Quelle „Regelung“.
- Push: neue Kategorie „Heizungsregelung“ (kein Messwert, Heizstab läuft zu lange), mit Entwarnung.
- Urlaubsmodus: Der Tagesbericht nennt die Heizzeit des Tages.
- API: `GET /api/heating`, `GET /api/heating/periods`, `POST /api/heating/resume`; Einstellungen unter
  `/api/settings/heating` (nur Admin). Keine Datenbankänderung (die Einstellungen liegen wie alle anderen in
  `config_overrides`).
- Empfehlung: Den Thermostat am Heizstab etwas über Soll stehen lassen, als zweite Absicherung.

## [2.8.0]

### Neu: Urlaubsmodus
- **Steuerung → Urlaub:** Zeitraum (von/bis) eintragen, optional mit Notiz wie „Nachbar schaut Mi vorbei“. Der
  Urlaubsmodus beginnt und endet automatisch, lässt sich ändern und vorzeitig beenden. Mehrere Urlaube können
  vorgeplant werden, sie dürfen sich nicht überschneiden (höchstens 90 Tage).
- **Futterabgleich:** Beim Eintragen rechnet die App aus, ob das Futter im Vorrat (Art „Futter“ oder Verbrauch „pro
  Fütterung“) bis zum Ende reicht, und warnt sonst mit dem Tag, an dem es ausgeht. Grundlage ist der Verbrauch der
  letzten 30 Tage; fehlt der, bei „pro Fütterung“ die Zahl der Fütterungen der letzten 14 Tage. Auch eine
  Haltbarkeit, die vor dem Urlaubsende abläuft, wird gemeldet. Es gibt keinen eigenen Futterplan, die normalen
  Fütterungen laufen weiter.
- **Täglicher Statusbericht per Push** zur einstellbaren Uhrzeit (Standard 19:00): Temperatur min/max des Tages,
  wie oft die Fütterung lief, ob Pumpe und Geräte normal sind (ioBroker erreichbar, keine Sicherheitsabschaltung,
  Geräte wie im Zeitplan, Geräte mit Ausschalt-Rückfrage wie Filter an, Pumpe wie im Pumpenplan) und die Zahl der
  Alarme. Der Bericht geht nur an die Geräte der Person, die den Urlaub eingetragen hat; hat sie kein Push-Abo, an
  die Admins. Alarme gehen wie bisher sofort an alle.
- **Sicherheit im Urlaub:** Verbindungsalarme (ioBroker/InfluxDB) schon nach 5 statt 10 Minuten, anhaltende Alarme
  alle 2 statt 6 Stunden (beides einstellbar). Wasserwechsel-, Mess- und Wartungserinnerungen ruhen und kommen nach
  dem Urlaub gesammelt in einer Nachricht. Die Einkaufsliste (Vorrat knapp) kommt weiter.
- **Nach dem Urlaub:** Push „Willkommen zurück“ mit Kurzfassung und eine Übersichtsseite mit Temperaturverlauf,
  Tagesberichten, Fütterungen, allen Alarmen, Stromverbrauch und verbrauchtem Vorrat. Sie ist 14 Tage lang über die
  Steuerung erreichbar (während des Urlaubs als „Bisheriger Verlauf“).
- Einstellungen → Benachrichtigungen: neuer Abschnitt „Urlaubsmodus“ (Berichtszeit, Wiederholung, Verbindungsalarm).
- Rechte: Urlaub eintragen, ändern und beenden dürfen User und Admin, ansehen alle.
- Datenbank: neue Tabelle `vacations` (Migration 0005, beim Start automatisch mit Sicherung).

## [2.7.1]

### Behoben: fehlende Übersetzungen
- Kosten: Die Überschrift des gewählten Zeitraums zeigte bei „Dieser Monat“, „Heute“ und „Dieses Jahr“ den rohen
  Schlüssel (z. B. `period.month`) statt des Textes.
- Kosten: Legende und Tooltip im Diagramm „Kosten pro Monat“ (Strom/Wasser) und die Tagesangabe beim eigenen Zeitraum
  waren immer Deutsch, jetzt folgen sie der gewählten Sprache.
- Pumpenplan: Der Name eines neuen Plans („Neuer Pumpenplan“) ist jetzt übersetzt.
- Neuer Test prüft, dass jeder im Code verwendete Übersetzungsschlüssel in Deutsch und Englisch vorhanden ist.

## [2.7.0]

### Neu: Daten als CSV exportieren
- Knopf **CSV** auf den Seiten Verlauf (genau der angezeigte Zeitraum, feiner aufgelöst), Wasserwerte (alle Messungen,
  eine Spalte je Parameter), Wasserwechsel, Protokoll (gewählter Zeitraum und Gerät), Kosten (je Tag, 12 Monate oder
  eigener Zeitraum), Wartung und Vorrat (Bestand und Buchungen).
- Alles gesammelt unter **Einstellungen → Daten exportieren**.
- Excel-freundlich: mit deutscher Oberfläche Semikolon, Dezimalkomma und deutsches Datum, UTF-8 mit BOM (Umlaute und
  °C stimmen per Doppelklick); mit englischer Oberfläche Komma und Dezimalpunkt. Zeiten in Ortszeit.
- Rechte: Exportieren darf jeder, der die Daten ansehen darf (auch Viewer und Gastzugang).
- Schutz vor Formeln: Texte wie Notizen, die mit `=`, `+`, `-` oder `@` beginnen, werden in Excel nicht als Formel ausgeführt.

## [2.6.0]

### Neu: Salze und Wasseraufbereiter im Vorrat, Ausbuchen beim Wasserwechsel
- Neue Art **Salze & Wasseraufbereitung** und neuer Verbrauch **„Beim Wasserwechsel“**, wahlweise
  - **fest je Liter** Wechselwasser (z. B. 0,1 ml Aufbereiter je Liter) oder
  - **Menge aus dem Salzrechner** für Salz 1 oder Salz 2 (Gramm, bei Einheit kg umgerechnet; mit zwei Salzen die
    berechnete Kombination).
- **Wasserwechsel eintragen** zeigt „Aus dem Vorrat ausbuchen“ mit vorgeschlagenen Mengen (aus Litern und Salzrechner),
  die sich vor dem Speichern ändern oder abwählen lassen. Der Verlauf nennt die ausgebuchten Mengen.
- **Wasserwechsel löschen bucht den Vorrat zurück.**
- Ohne Angaben (z. B. Eintrag über die API) werden nur die Artikel „je Liter“ ausgebucht.
- Datenbank: Migration 0004 (`supply_items.salt_link`, `supply_log.water_change_id`).

## [2.5.0]

### Neu: Vorrat für Futter, Dünger und Zusätze
- Neuer Menüpunkt **Vorrat** (auch auf dem Handy): Artikel mit Bestand, Einheit, Packungsgröße und Art
  (Futter, Dünger & Zusätze, Sonstiges), Füllstandsbalken und **Reichweite in Tagen**.
- **Verbrauch** wahlweise
  - von Hand („Verbraucht“),
  - **pro Fütterung**: wird bei jedem Start der Fütterung abgebucht, egal ob aus der App, per Zeitplan oder direkt in ioBroker,
  - als **feste Gabe**, z. B. täglich 5 ml oder alle 7 Tage 10 ml; wird zum Zeitpunkt der Gabe abgebucht, nach einer Pause
    der App auch nachträglich.
- Reichweite: bei fester Gabe aus der Einstellung, sonst aus dem Verbrauch der letzten 30 Tage.
- **Nachkauf-Hinweis** bei Mindestbestand und/oder wenn der Vorrat nur noch für eine wählbare Zahl von Tagen reicht,
  außerdem optional bei Ablauf der Haltbarkeit (14 Tage vorher). Hinweise erscheinen als **Einkaufsliste** oben auf der Seite,
  als Karte in der Übersicht, als Zahl am Menüpunkt und **per Push** (einmal, erneut bei „leer“; in der täglichen Übersicht
  als „Nachkaufen: …“). Abschaltbar unter Einstellungen > Benachrichtigungen („Vorrat wird knapp oder läuft ab“,
  `notifications.supplies`).
- **Nachfüllen** mit einem Tipp (Packungsgröße ist vorausgefüllt, optional neues Haltbarkeitsdatum), Bestand korrigieren
  (zählt nicht als Verbrauch), Buchungen mit Benutzer und „Rückgängig“.
- Rechte: User und Admin pflegen den Vorrat, Viewer sehen ihn nur.
- Datenbank: neue Tabellen `supply_items` und `supply_log` (Migration 0003, läuft beim Start automatisch).

## [2.4.0]

### Neu: Verlauf und Trend bei den Wasserwerten
- Jede Kachel unter **Wasser > Werte** zeigt jetzt einen Mini-Verlauf der letzten 90 Tage (mit Sollbereich als Band)
  und einen **Trendpfeil**: ↗ steigend, ↘ fallend, → stabil.
- Der Trend wird per linearer Regression aus den letzten Messungen berechnet (höchstens 8 aus den letzten 60 Tagen,
  mindestens 3 über eine Woche). „Stabil“ heißt: in 4 Wochen weniger als 15 % der Sollbereichsbreite Änderung
  (ohne Bereich: der halbe Wert als Maßstab).
- Rot markiert ist ein Trend, der vom Ziel wegführt **und** schon außerhalb liegt oder den Sollbereich voraussichtlich
  innerhalb von 60 Tagen verlässt; grün einer, der zurück Richtung Ziel geht.
- Im Diagramm des gewählten Parameters: gestrichelte Trendlinie, gepunktete Prognose bis zur Grenze und darüber
  „+0,6 mg/l pro Woche · Erreicht 20 mg/l voraussichtlich in 54 Tagen“.
- Auf dem Handy zwei Kacheln nebeneinander und ein etwas niedrigeres Diagramm.

### Behoben
- Sollbereich (Band) und Zielwert-Linie wurden in den Diagrammen nicht gezeichnet (Wasserwerte und Temperaturverlauf),
  weil die nötigen ECharts-Bausteine fehlten.

## [2.3.0]

### Neu: Sicherung und Wiederherstellung in den Einstellungen
- Neuer Bereich **Einstellungen > Sicherung** (nur Admin): Datenbank mit einem Klick sichern, Sicherungen herunterladen,
  löschen und wiederherstellen – aus der Liste oder aus einer hochgeladenen Datei.
- Die Liste zeigt auch die automatischen Sicherungen vor Migrationen (App-Start) und vor Updates (`deploy/install.sh`).
  Selbst erstellte Sicherungen: die letzten 10 bleiben, alle anderen Arten: je die letzten 5.
- Gesichert wird konsistent über die SQLite-Backup-API, auch während die App läuft.
- **Wiederherstellen ist abgesichert:** Die Datei wird zuerst geprüft (SQLite, Integrität, Datenbank dieser App, nicht
  von einer neueren Version), dann auf den aktuellen Datenbankstand migriert (auch Sicherungen von 1.x), der aktuelle
  Stand wird als „vor Wiederherstellung“ gesichert und erst dann ersetzt. Die Datenbankdatei bleibt dieselbe (Rechte,
  Eigentümer, Docker-Volume unverändert). Danach startet die App neu (systemd bzw. Docker).
- Enthält eine Sicherung noch keine Benutzerkonten (vor 2.0.0), gibt es danach wieder das Standard-Konto admin/aquarium.

### Neu: Hinweis auf neue Versionen
- Gibt es auf GitHub ein neueres Release, sehen **Admins** oben in der App einen Hinweis (pro Version ausblendbar) und
  unter Einstellungen > System, wie man aktualisiert (Docker bzw. Linux-Installation). Viewer und User sehen nichts,
  weil nur Admins aktualisieren können.
- Abfrage gecacht: höchstens alle 12 Stunden (`updates.interval_h`), nach Fehlern frühestens nach einer Stunde.
  „Jetzt prüfen“ fragt sofort.
- Abschaltbar in Einstellungen > System oder in `config.yaml` (`updates.enabled: false`).
- **Privates Repository:** Ohne Anmeldung antwortet GitHub mit „nicht gefunden“. Die App zeigt dann nur unter
  Einstellungen > System einen kurzen Hinweis, sonst nichts. Abhilfe: Repository öffentlich machen oder in
  `aquarium.env` ein Token mit Lesezugriff setzen (`AQUARIUM_GITHUB_TOKEN`, fein granuliert, „Contents: Read-only“ nur
  für dieses Repository).

### Hinweise
- Keine Datenbank-Migration nötig. Neuer Abschnitt `updates` in der Konfiguration (mit Standardwerten).

## [2.2.0]

### Neu: Push-Alarme mit Entwarnung
- **Entwarnung:** Ist ein Alarm vorbei, kommt eine Push-Nachricht „… wieder normal“ bzw. „… wieder erreichbar“
  (Temperatur, Sensor liefert wieder Werte, ioBroker, InfluxDB, Sicherheitsabschaltung). Sie ersetzt auf dem Gerät die
  Alarmmeldung. Abschaltbar unter Einstellungen > Benachrichtigungen.
- **Hysterese für Temperaturalarme** (Standard 0,3 °C): Ein Alarm endet erst, wenn der Wert so weit wieder im Bereich
  liegt. Ein Wert, der um den Grenzwert pendelt, löst nicht bei jedem Überschreiten eine neue Nachricht aus.
- **Verschärfung sofort, Entschärfung still:** Wird aus „knapp außerhalb“ ein Alarm, kommt sofort eine Nachricht; wird
  es wieder besser, erst die Entwarnung. Anhaltende Alarme wiederholen sich wie bisher nach `repeat_hours`.
- **Verbindungsalarm einstellbar:** ioBroker/InfluxDB melden sich nach `connection_after_min` Minuten Ausfall
  (Standard 10, bisher fest).
- **Sensor ohne Daten:** Findet sich in den letzten 7 Tagen gar kein Messwert, kommt jetzt ebenfalls ein Alarm.

### Behoben
- Ein InfluxDB-Ausfall löste bisher stillschweigend den Temperaturalarm auf; danach wurde derselbe Alarm erneut
  gesendet. Während die Werte nicht lesbar sind, bleibt der Alarmzustand jetzt erhalten.

### Hinweise
- Neue Einstellungen `notifications.all_clear`, `notifications.connection_after_min` und `notifications.hysteresis_c`
  (alle mit Standardwerten, nur Admins können sie ändern). Keine Datenbank-Migration nötig.

## [2.1.1]

### Behoben
- `docker-compose.yml` startete mit älteren Docker-Compose-Versionen nicht („services.aquarium.env_file.0 must be a
  string“). Die Datei nutzt jetzt die einfache Schreibweise `env_file: ./aquarium.env`, die jede Compose-Version kennt.
  Dafür muss `aquarium.env` vor dem ersten Start existieren (notfalls leer).

## [2.1.0]

### Neu: Docker als zusätzliche Installationsart
- **Docker-Image** (amd64 und arm64) in der GitHub Container Registry: `ghcr.io/thorstenboettler/aquarium_manager`.
  Die Action „Release“ baut und veröffentlicht es bei jedem Release-Tag (Tags `X.Y.Z`, `X.Y`, `latest`).
- `Dockerfile` in zwei Stufen: Node baut das Frontend, das Laufzeit-Image enthält nur Python, Backend und den fertigen
  Build. Ein veralteter Frontend-Build kann im Image nicht vorkommen.
- `docker-compose.yml` als Vorlage: Port 8081, `config/` und `data/` als Ordner neben der Datei, Geheimnisse aus
  `aquarium.env`, Zeitzone Europe/Berlin, `restart: unless-stopped`. Beim ersten Start legt der Container
  `config/config.yaml` aus der Vorlage an; die App läuft im Container ohne Root-Rechte.
- Der Neustart-Knopf funktioniert auch im Container (Docker startet die App neu).
- Neue, optionale Umgebungsvariablen `AQUARIUM_DB_PATH`, `AQUARIUM_FRONTEND_DIR` und `AQUARIUM_SUPERVISED`.

### Unverändert
- Die Installation direkt unter Linux mit `deploy/install.sh` und systemd funktioniert genau wie bisher; ohne die neuen
  Variablen gelten dieselben Pfade und Einstellungen.

## [2.0.0]

### Neu: Benutzerverwaltung mit Rollen
- **Anmeldung mit Benutzername und Passwort** statt gemeinsamer PIN. Passwörter mindestens 8 Zeichen, gespeichert
  als scrypt-Hash; die Login-Sperre nach Fehlversuchen gilt wie bisher.
- **Drei Rollen**, vom Server bei jeder Anfrage geprüft (die Oberfläche blendet nicht erlaubte Aktionen aus):
  - **Viewer:** nur ansehen.
  - **User:** zusätzlich schalten (Geräte, Pumpe, Fütterung, Wasserwechsel-Modus), Wasserwechsel eintragen,
    Zeitpläne, Pumpenplan, Wasserwerte und Wartung anlegen und ändern, Aufgaben abhaken, Messwerte eintragen.
  - **Admin:** alles, auch Einstellungen, Neustart und Benutzerverwaltung.
- **Benutzerverwaltung** (Einstellungen → Benutzer, nur Admin): Konten anlegen, Rolle ändern, Passwort
  zurücksetzen, deaktivieren (sofort abgemeldet, keine Anmeldung mehr) und löschen. Gelöschte Konten verlieren
  Sitzungen und Push-Abos, bleiben in Protokollen mit dem Zusatz „gelöscht“ stehen, und ihr Name kann nicht neu
  vergeben werden. Das eigene Konto und der letzte aktive Admin sind vor Herabstufen, Deaktivieren und Löschen
  geschützt. Neue Konten und vom Admin zurückgesetzte Passwörter müssen bei der nächsten Anmeldung geändert werden.
- **Gastzugang** (Schalter in der Benutzerverwaltung, Standard aus): ansehen ohne Anmeldung, Rechte wie Viewer.
- **Konto** in den Einstellungen: eigene Rolle, Passwort ändern (meldet die anderen Geräte des Kontos ab), Abmelden.
- **Angemeldete Geräte:** jeder sieht und verwaltet seine eigenen, Admins auf Wunsch die aller Benutzer.
- **Push:** jede Rolle kann Benachrichtigungen für das eigene Gerät einschalten; die Testnachricht geht nur an
  dieses Gerät. Was gemeldet wird, stellt der Admin ein.
- **Protokoll mit Benutzer:** Schaltprotokoll (Feld `user` in `device_state`), Wasserwechsel und erledigte
  Wartungsaufgaben speichern, wer es war.
- Notfall-Zugang: `bash scripts/reset_password.sh admin` (als root im LXC) setzt ein neues Passwort;
  mit `--admin` lässt sich auch ein neues Admin-Konto anlegen.

### Geändert
- `auth.mode` in der `config.yaml`: `users` (Standard; `pin` aus 1.x gilt genauso) oder `none`. `none` bedeutet
  jetzt Gastzugang an, solange er in der App nicht umgeschaltet wurde: ansehen geht ohne Anmeldung, **schalten und
  eintragen nur noch mit Konto**.
- `AQUARIUM_PIN_HASH` und `scripts/hash_pin.py` entfallen (ein noch gesetzter PIN-Hash wird ignoriert, das Log
  weist darauf hin).
- Migration `0002`: Tabelle `users`, Sitzungen und Push-Abos gehören einem Benutzer, Spalte `user` an
  Wasserwechseln und Wartungseinträgen.

### Upgrade – bitte lesen
- Wie immer: `git pull`, `bash scripts/build_frontend.sh`, `bash deploy/install.sh` (sichert die Datenbank vorher).
- **Alle Geräte werden abgemeldet** und melden sich einmal neu an.
- **Erste Anmeldung: Benutzer `admin`, Passwort `aquarium`.** Die App verlangt sofort ein eigenes Passwort; bis
  dahin geht nichts anderes. Danach unter Einstellungen → Benutzer weitere Konten anlegen.
- Wer bisher `auth.mode: none` nutzte: Ansehen geht weiter ohne Anmeldung, zum Schalten jetzt als `admin`
  anmelden (oder Konten anlegen). Gastzugang lässt sich unter Einstellungen → Benutzer abschalten.
- `AQUARIUM_PIN_HASH` kann aus `/etc/aquarium/aquarium.env` gelöscht werden.
- Zurück auf 1.9.0: Sicherung aus `/var/lib/aquarium/backups/` (`aquarium-vor-migration-…db`) zurückkopieren.

## [1.9.0]

### Geändert
- **Datenbank-Migrationen mit Alembic:** Das Schema der SQLite-Datenbank wird jetzt über versionierte
  Alembic-Migrationen gepflegt (`backend/app/migrations`) statt über `create_all` und handgeschriebene
  `ALTER TABLE` beim Start. Die App wendet ausstehende Migrationen beim Start selbst an.
- Bestehende Datenbanken (ohne Tabelle `alembic_version`, alle Stände bis 1.8.4) erkennt die Baseline-Migration
  `0001`: Sie legt fehlende Tabellen, Spalten und Indizes an, lässt alle Daten stehen und markiert die Datenbank
  als migriert. Angemeldete Geräte bleiben angemeldet.
- Neue Datenbanken entstehen komplett aus den Migrationen; der Demo-Modus funktioniert wie bisher.
- SQLite-Migrationen laufen mit `render_as_batch` und abgeschalteten Fremdschlüsseln, damit ein Neuaufbau von
  Tabellen nie über `ON DELETE CASCADE` abhängige Zeilen löscht.

### Neu
- **Sicherung vor jeder Migration:** Bevor die App eine vorhandene Datenbank migriert, legt sie eine Kopie in
  `backups/` neben der Datenbank an (`aquarium-vor-migration-<Zeit>.db`, die letzten 5 bleiben).
- `deploy/install.sh` sichert die Datenbank bei jedem Update (`aquarium-vor-update-<Zeit>.db`), bevor der Dienst
  neu startet, und bricht ab, wenn das nicht klappt.
- `python -m app.migrate status|upgrade` zeigt den Migrationsstand bzw. migriert von Hand.

### Upgrade
- Wie immer: `git pull`, `bash scripts/build_frontend.sh`, `bash deploy/install.sh`. Die neue Abhängigkeit
  `alembic` installiert `install.sh` mit. Beim ersten Start meldet das Log
  „Datenbank von vor Alembic erkannt“ und die Migration auf `0001`.
- Zurück auf 1.8.x: Sicherung aus `/var/lib/aquarium/backups/` zurückkopieren (die migrierte Datenbank läuft mit
  1.8.4 aber ebenfalls, Alembic hat nur die Tabelle `alembic_version` ergänzt).

## [1.8.4]

### Sicherheit
- **Login-Sperre hinter einem Reverse Proxy auf einem anderen Rechner:** Neue Einstellung `auth.trusted_proxies`
  (IP-Adressen oder Netze). Kommt eine Anfrage von einem dieser Proxys, ermittelt die App die Geräte-IP aus
  `X-Forwarded-For`, und zwar von rechts, damit ein Gerät sich keine fremde IP unterschieben kann. Vorher sahen
  alle Geräte wie der Proxy aus, und eine Sperre traf alle gemeinsam.
- Standard ist eine leere Liste: Der Header wird dann ignoriert, es ändert sich nichts.
- Ein Reverse Proxy im selben LXC (Caddy auf `127.0.0.1`) braucht keinen Eintrag, das erledigt uvicorn schon.
- Ungültige Einträge (z. B. Hostnamen) lehnt die App beim Start mit einer Fehlermeldung ab.

## [1.8.3]

### Sicherheit
- **Login-Sperre übersteht Neustarts:** Die Fehlversuche bei der PIN-Anmeldung lagen bisher nur im Speicher; ein
  Neustart des Dienstes hob eine laufende Sperre auf. Jetzt stehen sie in der Datenbank (Tabelle `login_failures`).
  Verfallene Einträge (älter als `auth.lockout_min`) werden bei jedem Anmeldeversuch gelöscht.

### Upgrade
- Nichts zu tun: Die neue Tabelle legt die App beim Start selbst an.

## [1.8.2]

### Sicherheit
- **Fehlender Secret Key:** War `AQUARIUM_SECRET_KEY` leer, wurden die Anmelde-Token mit einem leeren Schlüssel
  signiert. Jetzt gilt bei PIN-Anmeldung: Fehlt der Schlüssel, erzeugt die App beim Start einen zufälligen und
  speichert ihn neben der Datenbank (`/var/lib/aquarium/secret_key`, nur für den Dienst lesbar). Die App startet
  also weiterhin, nur nie mehr mit leerem Schlüssel. Ein Schlüssel unter 32 Zeichen wird im Log bemängelt.
- `deploy/install.sh` trägt einen fehlenden Secret Key selbst in `/etc/aquarium/aquarium.env` ein (bei Neuinstallation
  und Update). Ein vorhandener Schlüssel bleibt unverändert.
- Beim Start mit `auth.mode: pin`, aber ohne `AQUARIUM_PIN_HASH` steht jetzt eine Warnung im Log.

### Upgrade
- Wer schon einen Secret Key eingetragen hat, merkt nichts.
- Wer keinen hatte, muss sich nach dem Update **einmal auf jedem Gerät neu anmelden**. Der Dienst startet normal.

## [1.8.1]

### Hinzugefügt
- Einstellungen → System zeigt die Version. Passt die Oberfläche nicht zur Server-Version (z. B. alter
  Frontend-Build nach `git pull`), erscheint ein Hinweis mit den nötigen Schritten.
- `deploy/install.sh` bricht ab, wenn der Frontend-Build älter als der Quellcode ist
  (Rückfrage im Terminal; erzwingen mit `AQUARIUM_SKIP_BUILD_CHECK=1`).
- Die Version steht jetzt auch im Backend (`backend/app/__init__.py`); ein Test prüft, dass sie zu
  `frontend/package.json` und CHANGELOG passt.

### Geändert
- Einstellungen: Der Bereich „Angemeldete Geräte“ ist jetzt immer sichtbar. Ist die PIN-Anmeldung aus
  (`auth.mode: none`), erklärt er, wie man sie einschaltet, statt komplett zu fehlen.

## [1.8.0]

### Hinzugefügt
- **Token-Widerruf:** Jede PIN-Anmeldung ist jetzt eine Sitzung in der Datenbank (neue Tabelle `auth_sessions`,
  wird beim Start automatisch angelegt). Abmelden widerruft das Token auf dem Server, statt es nur im Browser zu löschen.
- Einstellungen → **Angemeldete Geräte**: Liste aller angemeldeten Geräte (Browser/System, angemeldet seit,
  zuletzt aktiv) mit „Abmelden“ je Gerät, „Alle anderen Geräte abmelden“ und „Überall abmelden“.
- API: `POST /api/auth/logout`, `GET /api/auth/sessions`, `DELETE /api/auth/sessions/{id}`, `DELETE /api/auth/sessions`.

### Geändert
- Eine neue PIN (`AQUARIUM_PIN_HASH`) meldet nach dem Neustart alle Geräte ab, wie bisher schon ein neuer Secret Key.
- Neues Token-Format `<Sitzungs-ID>.<Ablauf>.<Signatur>`. **Nach dem Update muss sich jedes Gerät einmal neu anmelden.**

## [1.7.3]

### Hinzugefügt
- Automatisierte Backend-Tests (pytest) für Lichtzeitpläne inkl. Sonnenauf-/untergang, Pumpenplan, Salzrechner,
  Wasserwert-Ampel und Erinnerungen, Preise, Konfiguration (YAML, Overrides, Demo-Modus), PIN-Login/Token/Sperre
  sowie API-Tests im Demo-Modus.
- Frontend-Tests (Vitest über `ng test`) für Zahlen-/Textformatierung und Übersetzungen
  (u. a. Prüfung, dass Deutsch und Englisch dieselben Schlüssel und Platzhalter haben).
- GitHub Action „Tests“: läuft bei jedem Push und Pull Request (Python 3.11 und 3.13, Frontend-Tests und -Build).
- GitHub Action „Release“: ein Tag `vX.Y.Z` baut das Installationspaket `aquarium-app-vX.Y.Z.zip`
  (inkl. Frontend-Build) und hängt es an das Release.
- Diese Änderungsübersicht; die Version steht jetzt auch in `frontend/package.json`.

### Unverändert
- Keine Änderungen am Verhalten der App. Installation und Update wie bisher mit `deploy/install.sh`.

## [1.7.2]

- Ausgangsstand vor Einführung der Änderungsübersicht.
