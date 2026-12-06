# Änderungen

Alle nennenswerten Änderungen am Aquarien Manager. Versionen folgen [Semantic Versioning](https://semver.org/lang/de/).

## [1.9.0] – unveröffentlicht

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

## [1.8.4] – unveröffentlicht

### Sicherheit
- **Login-Sperre hinter einem Reverse Proxy auf einem anderen Rechner:** Neue Einstellung `auth.trusted_proxies`
  (IP-Adressen oder Netze). Kommt eine Anfrage von einem dieser Proxys, ermittelt die App die Geräte-IP aus
  `X-Forwarded-For`, und zwar von rechts, damit ein Gerät sich keine fremde IP unterschieben kann. Vorher sahen
  alle Geräte wie der Proxy aus, und eine Sperre traf alle gemeinsam.
- Standard ist eine leere Liste: Der Header wird dann ignoriert, es ändert sich nichts.
- Ein Reverse Proxy im selben LXC (Caddy auf `127.0.0.1`) braucht keinen Eintrag, das erledigt uvicorn schon.
- Ungültige Einträge (z. B. Hostnamen) lehnt die App beim Start mit einer Fehlermeldung ab.

## [1.8.3] – 2026-12-06

### Sicherheit
- **Login-Sperre übersteht Neustarts:** Die Fehlversuche bei der PIN-Anmeldung lagen bisher nur im Speicher; ein
  Neustart des Dienstes hob eine laufende Sperre auf. Jetzt stehen sie in der Datenbank (Tabelle `login_failures`).
  Verfallene Einträge (älter als `auth.lockout_min`) werden bei jedem Anmeldeversuch gelöscht.

### Upgrade
- Nichts zu tun: Die neue Tabelle legt die App beim Start selbst an.

## [1.8.2] – 2026-12-06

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

## [1.8.1] – 2026-12-06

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
