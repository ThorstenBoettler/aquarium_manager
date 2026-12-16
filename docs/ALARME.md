# Was tun bei welchem Alarm

Die App meldet sich per Push-Nachricht, wenn am Becken etwas nicht stimmt. Ein Tipp auf die Nachricht öffnet die
passende Seite. Hält ein Problem an, kommt die Nachricht nach einigen Stunden noch einmal (Standard alle 6 Stunden,
im Urlaubsmodus alle 2). Ist es vorbei, ersetzt eine **Entwarnung** die Meldung, z. B. „Temperatur wieder normal“.
Bei einer Entwarnung ist nichts zu tun.

Welche Meldungen kommen, stellt jede Person für ihr Gerät unter **Einstellungen → Benachrichtigungen** ein.
Push bekommen alle Rollen.

**WhatsApp (optional):** Hat ein Admin WhatsApp über OpenWA eingerichtet, kommen die dort ausgewählten Meldungen
zusätzlich als WhatsApp-Nachricht an eine Nummer oder Gruppe. Der Text ist derselbe wie bei Push, mit einem Zeichen
vorne: 🔴 Alarm, ⚠️ Warnung, ✅ Entwarnung, 🔔 Hinweis (Wartung, Vorrat, Übersicht, Urlaub). Kommen mehrere Meldungen
gleichzeitig, fasst die App sie zu einer Nachricht zusammen. Was zu tun ist, steht unten genauso wie für Push. Wer nur ansehen darf (Viewer), kann nicht schalten: Dann bitte der Person Bescheid geben,
die die App betreut.

**Grundregel:** Die App ist eine zusätzliche Absicherung, kein Ersatz für einen Blick ins Becken. Bei Temperatur-
und Heizstab-Alarmen immer zuerst am Thermometer im Becken nachsehen.

**Wann war was?** Im **Verlauf** zeigt der Knopf **Alarme** jeden Alarm als Band von Start bis Ende: Temperatur rot,
Störungen (Sensor, Verbindung, Heizstab) grau. Das gilt auch für Alarme, für die keine Push-Nachricht eingeschaltet
ist. Aufgezeichnet wird ab Version 2.26.0.

## Temperatur

### „Temperatur im Alarmbereich“ / „Temperatur knapp außerhalb“
Das Wasser ist wärmer oder kälter als eingestellt. „Knapp“ heißt: nur wenig daneben.

- **Zu warm:** Auf der Seite **Steuerung** nachsehen, ob der Heizstab an ist, und ihn ausschalten. Licht aus, Deckel
  einen Spalt öffnen, bei Hitze einen Ventilator auf die Wasseroberfläche richten. Die Temperatur langsam senken,
  nicht mit Eis oder viel kaltem Wasser auf einmal.
- **Zu kalt:** Prüfen, ob der Heizstab an ist und warm wird. Steht auf der Steuerung „Gesperrt“ oder
  „Sicherheitsabschaltung“, siehe unten. Ist der Heizstab an und das Wasser trotzdem kalt, ist er vielleicht defekt
  oder sein eigener Regler steht zu niedrig.
- Zeigt das Thermometer im Becken etwas anderes als die App, liegt es am Sensor (verrutscht, außerhalb des Wassers,
  Batterie leer).
- Während des Wasserwechsel-Modus kommen diese beiden Meldungen nicht, weil der Fühler dann meist an der Luft hängt.
  Nach dem Ende wartet die App noch eine Nachlaufzeit (Standard 30 Minuten), bis sich das frische Wasser angeglichen
  hat. Ein vorher schon gemeldeter Alarm bleibt bestehen. Einstellbar unter **Einstellungen → Benachrichtigungen →
  Wasserwechsel** (Admin).

### „Temperaturwert veraltet“ / „Keine Temperaturwerte“
Der Temperatursensor hat seit einer Weile nichts geliefert. Die App weiß dann nicht, wie warm das Wasser ist, und
lässt einen geregelten Heizstab aus.

- Thermometer im Becken ablesen.
- Sensor prüfen (Batterie, Funkverbindung). Für Admins: In ioBroker nachsehen, ob der Wert dort ankommt und in die
  InfluxDB geschrieben wird.

### Temperatursensor ausgefallen
„Temperaturfühler defekt“, „Unplausibler Temperaturwert“, „Temperatursensor offline“, „App erreicht den
Temperatursensor nicht“ oder „Keine Lebenszeichen vom Temperatursensor“: Die App bekommt keinen gültigen Wert mehr vom
Fühler (nur mit eingerichteter Ausfallerkennung). Die Übersicht zeigt den letzten gültigen Wert ausgegraut. Ein
geregelter Heizstab bleibt an und sein eingebauter Regler übernimmt (oder ist aus, wenn so eingestellt; das steht in
der Nachricht).

- Thermometer im Becken ablesen. Ohne funktionierenden Sensor gibt es keinen Temperaturalarm.
- **Fühler defekt / unplausibel:** Kabel und Stecker des Fühlers am Shelly prüfen, Fühler im Wasser?
- **Offline / nicht erreichbar:** Hat der Shelly Strom und WLAN? Geräte am selben Shelly (z. B. die Pumpe) lassen sich
  solange auch nicht schalten; die Nachricht nennt sie. „App erreicht … nicht“ heißt: ioBroker sieht den Shelly, die
  App nicht, also das Netzwerk dazwischen prüfen.
- **Keine Lebenszeichen:** Für Admins: Läuft die Shelly-Adapter-Instanz in ioBroker, ist ihr Abfrageintervall nicht 0?
- Sobald 2 Minuten lang wieder gültige Werte kommen, folgt „Temperatursensor wieder in Ordnung“.

### „Shelly-Adapter meldet den Sensor offline“ / „Keine Lebenszeichen vom Shelly-Adapter“
Der Fühler selbst liefert direkt am Shelly gültige Werte, nur ioBroker bekommt nichts mehr. Temperaturanzeige, Alarme
und Heizungsregelung laufen weiter, Verlauf und das Schalten über diesen Shelly sind gestört. Für Admins: die
Shelly-Adapter-Instanz in ioBroker prüfen (oder neu starten).

## Heizstab

### „Sicherheitsabschaltung“
Die App hat den Heizstab abgeschaltet und gesperrt, weil das Wasser zu warm wurde (oder, falls so eingestellt, weil
keine Messwerte kamen oder der Temperatursensor ausgefallen ist). Sie gibt ihn selbst wieder frei, sobald die Temperatur unter die Freigabe-Grenze fällt; dann
kommt „Sicherheitsabschaltung aufgehoben“.

- Thermometer ablesen. Ist das Wasser wirklich zu warm und steigt weiter, obwohl der Heizstab laut App aus ist:
  **Stecker des Heizstabs ziehen.** Dann klemmt das Relais der Steckdose oder der Heizstab hängt an einer anderen
  Steckdose.
- Danach den Heizstab und seinen eingebauten Regler prüfen.

### „Heizstab lief zu lange“
Der Heizstab war länger am Stück an als erlaubt und ist jetzt gesperrt. Meist kommt die Wärme nicht am Sensor an:
Heizstab zu schwach oder defekt, Sensor sitzt falsch, sehr kalter Raum, viel kaltes Wasser beim Wasserwechsel.

- Thermometer ablesen und prüfen, ob der Heizstab warm wird.
- Ist alles in Ordnung, auf der Seite **Steuerung** unter Heizungsregelung „Regelung fortsetzen“ tippen. Sonst
  versucht die App es nach der eingestellten Wartezeit selbst wieder.

### „Heizungsregelung: keine Messwerte“
Wie „Temperaturwert veraltet“: Ohne Messwert bleibt der Heizstab aus. Sobald wieder Werte kommen, regelt die App
weiter („Heizungsregelung läuft wieder“). Im Winter das Wasser im Blick behalten, bis das behoben ist.

## Verbindungen

### „ioBroker nicht erreichbar“
Die App kann Geräte weder lesen noch schalten. Zeitpläne, Pumpenplan und Heizungsregelung greifen solange nicht. Die
Steckdosen behalten den Zustand, den sie zuletzt hatten.

- Geräte notfalls direkt schalten (Shelly-App oder Taster).
- Für Admins: Läuft ioBroker? Läuft der REST-API-Adapter (Port 8093)? Danach stellt die App den Soll-Zustand der
  Zeitpläne von selbst wieder her.

### „InfluxDB nicht erreichbar“
Die App bekommt keine Messwerte und Stromdaten. Steht in der Nachricht, dass die Temperatur direkt aus ioBroker kommt,
laufen Temperaturanzeige, Alarme und Heizstab-Regelung weiter, nur Verlauf und Strom fehlen. Sonst gilt das Gleiche wie
bei „Keine Temperaturwerte“.

- Für Admins: InfluxDB-Dienst bzw. -LXC prüfen, Speicherplatz, Token.

## Wasser

### „Wasserwert auffällig“
Ein eingetragener Messwert liegt außerhalb seines Sollbereichs (die Nachricht nennt Wert und Bereich).

- Messung wiederholen, Tippfehler ausschließen (falscher Wert: auf der Seite **Wasser** korrigieren).
- Bestätigt sich der Wert: Wasserwechsel, weniger füttern, Ursache suchen. Die Seite **Wasser** zeigt den Verlauf und
  ob der Wert schon länger in diese Richtung läuft.

### „Wasserwechsel-Modus noch aktiv“
Der Wasserwechsel-Modus läuft seit über 2 Stunden. Vermutlich vergessen: Unter **Wasser → Wasserwechsel** beenden.
Solange er läuft, greifen Pumpenplan und Heizungsregelung nicht ein und Temperaturalarme sind pausiert (das sagt
die Meldung dann dazu). Die Meldung nennt auch die Geräte, die der Modus noch ausgeschaltet hält, z. B. den Filter.

### „Fütterung hängt“
ioBroker meldet die Fütterung seit über einer Stunde als aktiv (nur wenn ein ioBroker-Skript die Fütterung steuert, nicht
mit „Ablauf steuert die App“). Die App hat die Geräte, die beim Füttern ausgehen,
trotzdem wieder in den vorherigen Zustand gebracht, damit z. B. der Filter nicht stundenlang steht. Für Admins: das
Fütterungsskript in ioBroker prüfen und die Fütterung unter **Steuerung** abbrechen.

## Erinnerungen

### „Wartung fällig“ / „Wartung bald fällig“
Eine Aufgabe wie „UV-C-Röhre tauschen“ steht an. Bei „bald fällig“ bleibt Zeit, Material zu besorgen. Nach dem
Erledigen unter **Wartung** auf „Erledigt“ tippen.

### „Nachkaufen: …“ / „Haltbarkeit prüfen“
Futter, Dünger oder Salz gehen zur Neige oder laufen ab. Nach dem Kauf unter **Vorrat** „Nachfüllen“ tippen.

### „Fällige Aufgaben“ / „Einkaufsliste“
Die tägliche Übersicht: was überfällig ist und was nachgekauft werden muss. Nichts Dringendes.

### Urlaub: „Urlaubsbericht“, „Willkommen zurück“, „Nach dem Urlaub fällig“
Nur zur Info. Der Bericht kommt täglich an die Person, die den Urlaub eingetragen hat. Steht dort „Auffällig: …“,
z. B. ein Gerät weicht vom Zeitplan ab, lohnt ein Blick auf die Seite **Steuerung**.

## Die App selbst

### „Hintergrundaufgabe hängt“
Ein Teil der App arbeitet nicht mehr (die Nachricht sagt welcher, z. B. Zeitpläne). Für Admins: App neu starten
(Einstellungen → System → „App neu starten“, oder `sudo systemctl restart aquarium`) und das Log ansehen
(`journalctl -u aquarium -n 200`). Kommt die Meldung wieder, das Log mit der Fehlermeldung aufheben.

### „Automatische Sicherung fehlgeschlagen“
Die nächtliche Sicherung oder ihre Kopie auf die NAS hat nicht geklappt. Der Grund steht in der Nachricht und unter
**Einstellungen → Sicherung**. Häufig: NAS nicht eingehängt, Platte voll. Danach dort „Jetzt sichern“ tippen.

### „WhatsApp-Versand gestört“
Die WhatsApp-Nachrichten kommen gerade nicht an. Diese Meldung kommt nur per Push: wenn OpenWA länger als die
eingestellte Zeit (Standard 15 Minuten) nicht erreichbar ist oder die Sitzung dort nicht verbunden ist, und sofort,
wenn eine Nachricht auch nach einer Stunde Wiederholen nicht zugestellt werden konnte. Der Grund steht in der Nachricht.
Push-Alarme laufen davon unabhängig normal weiter. Für Admins: unter **Einstellungen → Benachrichtigungen →
WhatsApp** „Verbindung prüfen & Testnachricht“ tippen. Häufig: OpenWA-Server aus, Handy der Zweitnummer lange offline
(Sitzung getrennt, im OpenWA-Dashboard neu koppeln), API-Schlüssel gelöscht oder abgelaufen. Läuft der Versand wieder,
kommt eine Entwarnung.

### Meldung vom Wächter (healthchecks.io, Uptime Kuma, ioBroker-Skript)
Wenn ein Lebenszeichen eingerichtet ist und eine solche Meldung kommt, läuft die App gar nicht mehr und kann selbst
nichts melden. Dann kommen auch keine anderen Alarme. Für Admins: Ist der LXC an? `sudo systemctl status aquarium`
und das Log prüfen. Bis das behoben ist, das Becken selbst im Blick behalten.
