# Anleitung für alle, die die App mitbenutzen

Die Aquarium-App zeigt, wie es dem Becken geht, und schaltet Licht, Filter, Heizstab, Pumpe und Fütterung. Sie läuft
im Heimnetz; die Adresse (z. B. `https://aquarium.heim.lan`) bekommst du von der Person, die die App betreut.

## Anmelden

Benutzername und erstes Passwort bekommst du ebenfalls von dort. Beim ersten Anmelden verlangt die App ein eigenes
Passwort (mindestens 8 Zeichen). Ändern geht später unter **Einstellungen → Konto → Passwort ändern**. Passwort
vergessen: Ein Admin setzt es zurück.

Was du darfst, hängt an deiner Rolle:

| Rolle | Darf |
|---|---|
| Viewer | alles ansehen, Push-Nachrichten auf dem eigenen Gerät |
| User | zusätzlich schalten, füttern, Szenen starten, Wasserwerte, Wasserwechsel, Wartung, Vorrat, Tagebuch und Zeitpläne pflegen, Urlaub eintragen |
| Admin | zusätzlich Einstellungen, Benutzer, Sicherung, Neustart |

Was du nicht darfst, blendet die App aus.

## Als App aufs Handy

- **iPhone/iPad:** Adresse in Safari öffnen, Teilen → „Zum Home-Bildschirm“.
- **Android:** In Chrome öffnen, Menü → „App installieren“.

Danach startet die App wie jede andere, ohne Browserleiste. Push-Nachrichten gehen auf dem iPhone nur so.

## Die Seiten

Am Handy stehen unten **Übersicht**, **Steuerung**, **Wasser** und **Verlauf**, alles andere unter **Mehr**. Am
Computer stehen alle Seiten links.

| Seite | Wofür |
|---|---|
| Übersicht | Wassertemperatur, Stromverbrauch, Warnungen, fällige Aufgaben und die wichtigsten Schalter auf einen Blick |
| Steuerung | Geräte ein- und ausschalten, Pumpe einstellen, Fütterung starten, Szenen (z. B. „Wartung“: mehrere Geräte auf einmal), Urlaub |
| Wasser | Messwerte eintragen und ansehen, Wasserwechsel eintragen, Wasserwechsel-Modus |
| Verlauf | Temperatur über Stunden bis Monate, auf Wunsch mit Tagebuch, Wasserwechseln und Alarmen |
| Zeitpläne | Wann Licht und andere Geräte von selbst schalten, Pumpenplan |
| Kosten | Strom- und Wasserkosten |
| Vorrat | Futter, Dünger, Salz: wie viel noch da ist und wann es nachgekauft werden muss |
| Tagebuch | Beobachtungen, Medikamente, Nachwuchs, mit Fotos; dort auch der **Bestand** (welche Tiere und Pflanzen im Becken sind) |
| Wartung | Wiederkehrende Aufgaben wie Filter reinigen |
| Protokoll | Wann was an und aus war und wer geschaltet hat |
| Einstellungen | Eigenes Konto, Benachrichtigungen, angemeldete Geräte; Admins zusätzlich alles andere |

Eine Zahl an einem Menüpunkt zählt, was dort fällig ist.

## Häufige Handgriffe

- **Füttern:** Steuerung → „Fütterung starten“. Ein Countdown läuft, abbrechen geht jederzeit. Unter dem Knopf steht,
  welche Geräte dabei ausgehen (z. B. der Filter); danach kommen sie von selbst zurück.
- **Gerät schalten:** Schalter antippen. Bei manchen Geräten (z. B. Filter) fragt die App vor dem Ausschalten nach.
  Von Hand schalten gilt bis zum nächsten Schaltpunkt des Zeitplans.
- **Wasserwechsel:** Wasser → Wasserwechsel. Vorher den Wasserwechsel-Modus starten (je nach Einrichtung gehen dann
  z. B. Filter und Heizstab aus, die Seite zeigt welche), danach die Menge mit „Wasserwechsel eintragen“ festhalten und
  den Modus beenden. Die Geräte kommen dann zurück wie vorher, Geräte mit Zeitplan nach Plan. Was du zwischendurch
  selbst schaltest, bleibt so. In der Steuerung steht bei den Geräten „Aus wegen Wasserwechsel“.
  Solange der Modus läuft und eine halbe Stunde danach kommen keine Temperaturalarme, weil der Fühler meist an der
  Luft hängt. Die Übersicht zeigt das mit „Temperaturalarm pausiert“ an.
  Der Salzrechner zeigt, wie viel Salz in das neue Wasser gehört.
- **Wasserwerte:** Wasser → „Werte eintragen“. Die Farbe zeigt, ob der Wert im Sollbereich liegt.
  Kommen Werte aus LabCom, steht „LabCom“ auf der Kachel; „Jetzt abrufen“ holt eine neue Messung sofort, sobald die
  LabCom-App auf dem Handy synchronisiert hat.
- **Wartung erledigt:** Wartung → bei der Aufgabe „Erledigt“.
- **Vorrat gekauft:** Vorrat → beim Artikel „Nachfüllen“.
- **Tagebuch:** Tagebuch → „Neuer Eintrag“, auf dem Handy direkt mit Foto aus der Kamera.
- **Bestand:** Tagebuch → Bestand → „Neue Art“. Unter „Steckbrief“ stehen Herkunft, Temperatur, pH, Endgröße,
  Haltung, Ernährung usw., dazu eigene Felder wie „Licht“ bei Pflanzen. Liegt die Beckentemperatur oder der zuletzt
  gemessene pH-Wert außerhalb des Bereichs der Art, zeigt die Kachel ein Warndreieck. Mit „Preis pro Stück“ rechnet
  die App den **Wert des Besatzes** aus: alle Tiere, die gerade im Becken sind; ein Einzeltier mit eigenem Kaufpreis
  zählt mit diesem Preis.

## Benachrichtigungen

Unter **Einstellungen → Benachrichtigungen** „Auf diesem Gerät aktivieren“ tippen und auswählen, was gemeldet werden
soll. Mit „Testnachricht senden“ prüfen, ob es ankommt. Das geht nur, wenn die Adresse mit `https://` beginnt. Jedes
Gerät wird einzeln eingeschaltet.

Hat ein Admin **WhatsApp** eingerichtet, kommen ausgewählte Meldungen zusätzlich als WhatsApp-Nachricht an eine feste
Nummer oder Gruppe (z. B. die Familiengruppe). Das stellt nur ein Admin ein; Push auf dem eigenen Gerät bleibt davon
unberührt.

Was bei welcher Nachricht zu tun ist, steht unter [Was tun bei welchem Alarm](ALARME.md).

## Sprache

Der Knopf **DE/EN** (auf dem Handy oben rechts) wechselt zwischen Deutsch und Englisch. Die App merkt sich die Wahl
für dein Konto; Push-Nachrichten kommen dann ebenfalls in dieser Sprache, auch wenn andere im Haushalt eine andere
Sprache nutzen.

## Wenn etwas nicht geht

- **„Keine Verbindung zum Server“:** Das Handy ist nicht im Heimnetz (oder das VPN ist aus), oder die App wird gerade
  neu gestartet. Kurz warten.
- **Anmelden gesperrt:** Nach mehreren falschen Passwörtern sperrt die App das Gerät für einige Minuten.
- **Schalter grau:** Der Zustand des Geräts ist gerade unbekannt (ioBroker nicht erreichbar), oder deine Rolle darf
  nicht schalten.
- **Abmelden:** Knopf „Abmelden“ im Menü. Unter Einstellungen → Angemeldete Geräte lassen sich auch andere Geräte
  abmelden, z. B. ein verlorenes Handy.
