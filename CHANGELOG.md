# Änderungen

Alle nennenswerten Änderungen am Aquarien Manager. Versionen folgen [Semantic Versioning](https://semver.org/lang/de/).

## [1.8.1] – unveröffentlicht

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

## [1.8.0] – 2026-12-06

### Hinzugefügt
- **Token-Widerruf:** Jede PIN-Anmeldung ist jetzt eine Sitzung in der Datenbank (neue Tabelle `auth_sessions`,
  wird beim Start automatisch angelegt). Abmelden widerruft das Token auf dem Server, statt es nur im Browser zu löschen.
- Einstellungen → **Angemeldete Geräte**: Liste aller angemeldeten Geräte (Browser/System, angemeldet seit,
  zuletzt aktiv) mit „Abmelden“ je Gerät, „Alle anderen Geräte abmelden“ und „Überall abmelden“.
- API: `POST /api/auth/logout`, `GET /api/auth/sessions`, `DELETE /api/auth/sessions/{id}`, `DELETE /api/auth/sessions`.

### Geändert
- Eine neue PIN (`AQUARIUM_PIN_HASH`) meldet nach dem Neustart alle Geräte ab, wie bisher schon ein neuer Secret Key.
- Neues Token-Format `<Sitzungs-ID>.<Ablauf>.<Signatur>`. **Nach dem Update muss sich jedes Gerät einmal neu anmelden.**

## [1.7.3] – 2026-12-06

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
