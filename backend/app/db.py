"""SQLite (SQLAlchemy): Zeitpläne. Später: Wasserwerte-Definitionen, Wasserwechsel, Erinnerungen."""
from __future__ import annotations

import atexit
import json
import logging
import shutil
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from sqlalchemy import BigInteger, ForeignKey, LargeBinary, String, Text, UniqueConstraint, create_engine, event, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

from .config import get_config

log = logging.getLogger("aquarium.db")


def utcnow() -> datetime:
    """Jetzt in UTC ohne Zeitzone – so stehen Zeitpunkte in der Datenbank (Ersatz für das veraltete datetime.utcnow)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Slot(Base):
    __tablename__ = "schedule_slots"
    id: Mapped[int] = mapped_column(primary_key=True)
    schedule_id: Mapped[int] = mapped_column(ForeignKey("schedules.id", ondelete="CASCADE"))
    start: Mapped[str] = mapped_column(String(5))  # "HH:MM"
    end: Mapped[str] = mapped_column(String(5))    # Ende <= Start = über Mitternacht
    # fixed = Uhrzeit (start/end), sunrise/sunset = Sonnenauf-/untergang plus Versatz in Minuten
    start_mode: Mapped[str] = mapped_column(String(10), default="fixed", server_default="fixed")
    start_offset: Mapped[int] = mapped_column(default=0, server_default="0")
    end_mode: Mapped[str] = mapped_column(String(10), default="fixed", server_default="fixed")
    end_offset: Mapped[int] = mapped_column(default=0, server_default="0")
    # Intervall (2.21.0): im Zeitfenster alle interval_every Minuten für interval_on Minuten an; leer = durchgehend an
    interval_on: Mapped[int | None] = mapped_column(default=None)
    interval_every: Mapped[int | None] = mapped_column(default=None)


class Schedule(Base):
    __tablename__ = "schedules"
    id: Mapped[int] = mapped_column(primary_key=True)
    device_key: Mapped[str] = mapped_column(String(50))
    name: Mapped[str] = mapped_column(String(80))
    enabled: Mapped[bool] = mapped_column(default=True)
    days: Mapped[str] = mapped_column(String(20), default="0,1,2,3,4,5,6")  # 0 = Montag
    slots: Mapped[list[Slot]] = relationship(cascade="all, delete-orphan", order_by=Slot.start, lazy="selectin")

    @property
    def day_list(self) -> list[int]:
        return [int(d) for d in self.days.split(",") if d != ""]


class WaterParameter(Base):
    __tablename__ = "water_parameters"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(40), unique=True)  # Tag in der InfluxDB, unveränderlich
    name: Mapped[str] = mapped_column(String(60))
    unit: Mapped[str] = mapped_column(String(20), default="")
    decimals: Mapped[int] = mapped_column(default=1)
    target_value: Mapped[float | None] = mapped_column(default=None)  # Zielwert
    target_min: Mapped[float | None] = mapped_column(default=None)
    target_max: Mapped[float | None] = mapped_column(default=None)
    interval_days: Mapped[int | None] = mapped_column(default=None)  # Erinnerung, leer = keine
    enabled: Mapped[bool] = mapped_column(default=True)
    sort: Mapped[int] = mapped_column(default=0)


class WaterChange(Base):
    __tablename__ = "water_changes"
    id: Mapped[int] = mapped_column(primary_key=True)
    time: Mapped[datetime]  # UTC, ohne Zeitzone gespeichert
    liters: Mapped[float | None] = mapped_column(default=None)
    percent: Mapped[float | None] = mapped_column(default=None)
    note: Mapped[str] = mapped_column(String(200), default="")
    user: Mapped[str] = mapped_column(String(40), default="", server_default="")  # Benutzername (Text, bleibt nach Löschen)


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"
    id: Mapped[int] = mapped_column(primary_key=True)
    endpoint: Mapped[str] = mapped_column(String(600), unique=True)
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(100))
    user_agent: Mapped[str] = mapped_column(String(200), default="")
    created: Mapped[datetime] = mapped_column(default=utcnow)
    # Wer das Abo angelegt hat (leer = Gast oder Abo von vor 2.0.0)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), default=None, index=True)


class PumpStep(Base):
    __tablename__ = "pump_steps"
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("pump_profiles.id", ondelete="CASCADE"))
    time: Mapped[str] = mapped_column(String(5))  # "HH:MM"
    percent: Mapped[int]


class PumpProfile(Base):
    """Pumpenplan: ab jeder Uhrzeit gilt der Prozentwert, bis der nächste Schritt kommt."""
    __tablename__ = "pump_profiles"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    enabled: Mapped[bool] = mapped_column(default=True)
    days: Mapped[str] = mapped_column(String(20), default="0,1,2,3,4,5,6")
    steps: Mapped[list[PumpStep]] = relationship(cascade="all, delete-orphan", order_by=PumpStep.time, lazy="selectin")

    @property
    def day_list(self) -> list[int]:
        return [int(d) for d in self.days.split(",") if d != ""]


class MaintenanceTask(Base):
    """Wiederkehrende Wartung (UV-Röhre tauschen, pH-Sonde kalibrieren, ...) mit Intervall in Tagen."""
    __tablename__ = "maintenance_tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    interval_days: Mapped[int]
    note: Mapped[str] = mapped_column(String(200), default="")
    enabled: Mapped[bool] = mapped_column(default=True)
    notified_due: Mapped[int | None] = mapped_column(default=None)  # Fälligkeit (ms), für die schon gemeldet wurde
    pre_alert_days: Mapped[int | None] = mapped_column(default=None)  # Voralarm: so viele Tage vor der Fälligkeit melden
    notified_pre: Mapped[int | None] = mapped_column(default=None)  # Fälligkeit (ms), für die der Voralarm schon kam
    logs: Mapped[list[MaintenanceLog]] = relationship(cascade="all, delete-orphan", order_by="MaintenanceLog.time.desc()", lazy="selectin")


class MaintenanceLog(Base):
    __tablename__ = "maintenance_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("maintenance_tasks.id", ondelete="CASCADE"))
    time: Mapped[datetime]  # UTC, ohne Zeitzone
    note: Mapped[str] = mapped_column(String(200), default="")
    user: Mapped[str] = mapped_column(String(40), default="", server_default="")  # Benutzername (Text)


class SupplyItem(Base):
    """Vorrat (Futter, Dünger, Zusätze ...): Bestand mit Einheit, Verbrauch manuell oder automatisch."""
    __tablename__ = "supply_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    category: Mapped[str] = mapped_column(String(20), default="food")  # food | fertilizer | salt | other
    unit: Mapped[str] = mapped_column(String(20), default="g")
    quantity: Mapped[float] = mapped_column(default=0.0)  # aktueller Bestand
    pack_size: Mapped[float | None] = mapped_column(default=None)  # Packungsgröße (Vorschlag beim Nachfüllen)
    min_quantity: Mapped[float | None] = mapped_column(default=None)  # Mindestbestand
    warn_days: Mapped[int | None] = mapped_column(default=None)  # Hinweis, wenn die Reichweite darunter fällt
    # manual = nur von Hand, dose = alle interval_days Tage `amount`, feeding = `amount` pro Fütterung,
    # waterchange = beim Wasserwechsel (`amount` je Liter oder, mit `salt_link`, die Menge aus dem Salzrechner)
    mode: Mapped[str] = mapped_column(String(10), default="manual")
    salt_link: Mapped[str | None] = mapped_column(String(10), default=None)  # salt | salt2 (Salzrechner)
    amount: Mapped[float | None] = mapped_column(default=None)
    interval_days: Mapped[int] = mapped_column(default=1)
    next_dose: Mapped[datetime | None] = mapped_column(default=None)  # UTC: nächste automatische Gabe (mode dose)
    expires: Mapped[datetime | None] = mapped_column(default=None)  # Mindesthaltbarkeit (UTC, Tagesbeginn)
    note: Mapped[str] = mapped_column(String(200), default="")
    enabled: Mapped[bool] = mapped_column(default=True)
    created: Mapped[datetime] = mapped_column(default=utcnow)
    notified: Mapped[str | None] = mapped_column(String(20), default=None)  # zuletzt per Push gemeldeter Zustand
    logs: Mapped[list[SupplyLog]] = relationship(cascade="all, delete-orphan", order_by="SupplyLog.time.desc()", lazy="selectin")


class SupplyLog(Base):
    """Buchung: refill (nachgefüllt), use (verbraucht), auto (automatisch), wc (Wasserwechsel), set (Bestand gesetzt).
    `amount` = Änderung."""
    __tablename__ = "supply_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("supply_items.id", ondelete="CASCADE"), index=True)
    time: Mapped[datetime]  # UTC, ohne Zeitzone
    kind: Mapped[str] = mapped_column(String(10))
    amount: Mapped[float]
    note: Mapped[str] = mapped_column(String(200), default="")
    user: Mapped[str] = mapped_column(String(40), default="", server_default="")  # Benutzername (Text)
    # Wasserwechsel, zu dem die Buchung gehört (wird mit ihm zurückgenommen)
    water_change_id: Mapped[int | None] = mapped_column(ForeignKey("water_changes.id", ondelete="SET NULL"), default=None, index=True)


class User(Base):
    """Benutzerkonto. Gelöschte Konten bleiben als Zeile mit `deleted` stehen, damit der Name gesperrt bleibt."""
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(40), unique=True)  # immer klein geschrieben
    password_hash: Mapped[str] = mapped_column(String(200), default="")
    role: Mapped[str] = mapped_column(String(10), default="viewer")  # viewer | user | admin
    active: Mapped[bool] = mapped_column(default=True)
    must_change_password: Mapped[bool] = mapped_column(default=False)
    created: Mapped[datetime] = mapped_column(default=utcnow)
    last_login: Mapped[datetime | None] = mapped_column(default=None)
    deleted: Mapped[datetime | None] = mapped_column(default=None)  # Zeitpunkt des Löschens
    language: Mapped[str | None] = mapped_column(String(5), default=None)  # Sprache der Oberfläche, für Push (ab 2.19.0)


class AuthSession(Base):
    """Angemeldetes Gerät: jedes Token verweist über `sid` auf eine Zeile. Zeile weg = Token widerrufen."""
    __tablename__ = "auth_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    sid: Mapped[str] = mapped_column(String(64), unique=True)  # zufällige Sitzungs-ID, steht im Token
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created: Mapped[datetime] = mapped_column(default=utcnow)  # UTC, ohne Zeitzone
    expires: Mapped[datetime]
    last_seen: Mapped[datetime] = mapped_column(default=utcnow)
    user_agent: Mapped[str] = mapped_column(String(200), default="")


class LoginFailure(Base):
    """Fehlgeschlagener Anmeldeversuch; überdauert Neustarts. `client` ist der Schlüssel der Sperre (heute die
    Client-IP, siehe auth.client_key) und bewusst allgemein benannt, damit z. B. eine Proxy-IP-Auswertung passt."""
    __tablename__ = "login_failures"
    id: Mapped[int] = mapped_column(primary_key=True)
    client: Mapped[str] = mapped_column(String(64), index=True)
    time: Mapped[datetime] = mapped_column(index=True)  # UTC, ohne Zeitzone


class Vacation(Base):
    """Urlaub: Zeitraum (UTC, ohne Zeitzone), in dem täglich ein Statusbericht kommt, Alarme schneller melden und
    Erinnerungen bis zum Ende ruhen. Tagesberichte und Alarme werden für die Zusammenfassung mitgeschrieben (JSON)."""
    __tablename__ = "vacations"
    id: Mapped[int] = mapped_column(primary_key=True)
    start: Mapped[datetime]
    end: Mapped[datetime]
    note: Mapped[str] = mapped_column(String(200), default="")
    user: Mapped[str] = mapped_column(String(40), default="")  # Benutzername (Text, bleibt nach Löschen)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), default=None)
    created: Mapped[datetime] = mapped_column(default=utcnow)
    last_report: Mapped[str | None] = mapped_column(String(10), default=None)  # lokales Datum des letzten Berichts
    finished: Mapped[bool] = mapped_column(default=False)  # Ende verarbeitet (Zusammenfassung, Erinnerungen nachgeholt)
    reports: Mapped[str] = mapped_column(Text, default="[]")
    alarms: Mapped[str] = mapped_column(Text, default="[]")


class JournalEntry(Base):
    """Tagebuch: Beobachtung, Medikamentengabe, Nachwuchs ... mit optionalen Fotos. `category` ist ein fester Schlüssel
    (observation, medication, ...) oder ein eigener Text; `tags` als JSON-Liste."""
    __tablename__ = "journal_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    time: Mapped[datetime] = mapped_column(index=True)  # UTC, ohne Zeitzone
    title: Mapped[str] = mapped_column(String(120))
    text: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(40), default="observation")
    tags: Mapped[str] = mapped_column(Text, default="[]")
    medication: Mapped[str] = mapped_column(String(80), default="")  # nur Kategorie „medication“: Mittel
    dose: Mapped[str] = mapped_column(String(80), default="")        # Dosis (freier Text, z. B. „10 ml“)
    days: Mapped[int | None] = mapped_column(default=None)            # Dauer der Behandlung in Tagen
    user: Mapped[str] = mapped_column(String(40), default="")  # Benutzername (Text, bleibt nach Löschen)
    created: Mapped[datetime] = mapped_column(default=utcnow)
    updated: Mapped[datetime | None] = mapped_column(default=None)
    photos: Mapped[list[JournalPhoto]] = relationship(cascade="all, delete-orphan", order_by="JournalPhoto.sort, JournalPhoto.id",
                                                      lazy="selectin")


class JournalPhoto(Base):
    """Foto eines Tagebucheintrags, auf dem Server verkleinert (JPEG). Liegt in der Datenbank, damit es in jeder
    Sicherung steckt; die Bilddaten werden nur beim Abruf geladen."""
    __tablename__ = "journal_photos"
    id: Mapped[int] = mapped_column(primary_key=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("journal_entries.id", ondelete="CASCADE"), index=True)
    sort: Mapped[int] = mapped_column(default=0)
    width: Mapped[int]
    height: Mapped[int]
    size: Mapped[int]  # Bytes des verkleinerten Bilds
    created: Mapped[datetime] = mapped_column(default=utcnow)
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    thumb: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)


class StockPhoto(Base):
    """Foto einer Bestandsgruppe oder eines Einzeltiers (verkleinert, JPEG). Beim Ersetzen entsteht eine neue Zeile."""
    __tablename__ = "stock_photos"
    id: Mapped[int] = mapped_column(primary_key=True)
    width: Mapped[int]
    height: Mapped[int]
    size: Mapped[int]
    created: Mapped[datetime] = mapped_column(default=utcnow)
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    thumb: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)


class StockGroup(Base):
    """Bestand: eine Art bzw. Gruppe (z. B. „Neonsalmler“). `count` ist immer die Gesamtzahl; sie ändert sich nur über
    StockEvent. Bei 0 wandert die Gruppe ins Archiv (`archived` gesetzt), ein Zugang holt sie zurück."""
    __tablename__ = "stock_groups"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    scientific: Mapped[str] = mapped_column(String(120), default="")
    kind: Mapped[str] = mapped_column(String(20), default="fish")  # fish, invertebrate, plant, coral, other
    count: Mapped[int] = mapped_column(default=0)
    introduced: Mapped[datetime] = mapped_column()  # Einsatzdatum (UTC, ohne Zeitzone)
    notes: Mapped[str] = mapped_column(Text, default="")
    tag: Mapped[str] = mapped_column(String(30), default="")  # Schlagwort im Tagebuch, verbindet Einträge mit der Art
    photo_id: Mapped[int | None] = mapped_column(ForeignKey("stock_photos.id", ondelete="SET NULL"), default=None)
    archived: Mapped[datetime | None] = mapped_column(default=None, index=True)
    user: Mapped[str] = mapped_column(String(40), default="")
    created: Mapped[datetime] = mapped_column(default=utcnow)
    updated: Mapped[datetime | None] = mapped_column(default=None)
    # Preis pro Stück (€) für den Wert des Besatzes; Einzeltiere mit eigenem Kaufpreis zählen mit diesem
    price: Mapped[float | None] = mapped_column(default=None)
    # Steckbrief (alles optional). Temperatur in °C und pH als Bereich: beides wird mit den Beckenwerten abgeglichen.
    habitat: Mapped[str] = mapped_column(String(200), default="", server_default="")  # Herkunft (Lebensraum)
    breeding: Mapped[str] = mapped_column(Text, default="", server_default="")  # Fortpflanzung
    temp_min: Mapped[float | None] = mapped_column(default=None)
    temp_max: Mapped[float | None] = mapped_column(default=None)
    ph_min: Mapped[float | None] = mapped_column(default=None)
    ph_max: Mapped[float | None] = mapped_column(default=None)
    water: Mapped[str] = mapped_column(String(200), default="", server_default="")  # weitere Wasserwerte (GH, KH …)
    behavior: Mapped[str] = mapped_column(Text, default="", server_default="")  # Verhalten
    keeping: Mapped[str] = mapped_column(Text, default="", server_default="")  # Haltung
    size: Mapped[str] = mapped_column(String(200), default="", server_default="")  # Endgröße
    tank: Mapped[str] = mapped_column(String(200), default="", server_default="")  # Aquariengröße
    diet: Mapped[str] = mapped_column(Text, default="", server_default="")  # Ernährung
    extra: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")  # eigene Felder, JSON [{label, text}]
    animals: Mapped[list[StockAnimal]] = relationship(cascade="all, delete-orphan", order_by="StockAnimal.id", lazy="selectin",
                                                      back_populates="group")
    events: Mapped[list[StockEvent]] = relationship(cascade="all, delete-orphan", order_by="StockEvent.time, StockEvent.id",
                                                    lazy="selectin", back_populates="group")


class StockAnimal(Base):
    """Einzeltier einer Gruppe (nur Fische und Wirbellose). `gone` gesetzt = abgegeben oder verstorben (Archiv)."""
    __tablename__ = "stock_animals"
    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("stock_groups.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    introduced: Mapped[datetime | None] = mapped_column(default=None)
    sex: Mapped[str] = mapped_column(String(10), default="unknown")  # male, female, unknown
    origin: Mapped[str] = mapped_column(String(20), default="")  # dealer, bred, trade oder leer
    price: Mapped[float | None] = mapped_column(default=None)
    notes: Mapped[str] = mapped_column(Text, default="")
    photo_id: Mapped[int | None] = mapped_column(ForeignKey("stock_photos.id", ondelete="SET NULL"), default=None)
    gone: Mapped[datetime | None] = mapped_column(default=None)
    gone_kind: Mapped[str] = mapped_column(String(20), default="")  # remove (abgegeben) oder loss (verstorben)
    created: Mapped[datetime] = mapped_column(default=utcnow)
    group: Mapped[StockGroup] = relationship(back_populates="animals")


class StockEvent(Base):
    """Veränderung der Anzahl: start (Einsatz), add (Zugang), offspring (Nachwuchs), remove (Abgang), loss (Verlust),
    count (gezählt, setzt die Anzahl). `count_after` wird bei jeder Änderung aus allen Ereignissen neu berechnet."""
    __tablename__ = "stock_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("stock_groups.id", ondelete="CASCADE"), index=True)
    time: Mapped[datetime] = mapped_column(index=True)
    kind: Mapped[str] = mapped_column(String(20))
    amount: Mapped[int]  # immer positiv; bei „count“ die neue Anzahl
    count_after: Mapped[int] = mapped_column(default=0)
    animal_id: Mapped[int | None] = mapped_column(ForeignKey("stock_animals.id", ondelete="SET NULL"), default=None)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey("journal_entries.id", ondelete="SET NULL"), default=None)
    note: Mapped[str] = mapped_column(Text, default="")
    user: Mapped[str] = mapped_column(String(40), default="")
    created: Mapped[datetime] = mapped_column(default=utcnow)
    group: Mapped[StockGroup] = relationship(back_populates="events")


class Scene(Base):
    """Szene: schaltet mehrere Geräte auf einmal. `actions` als JSON-Liste ({"type": "device"|"pump"|"feeding"|
    "waterchange", ...}), `timers` als JSON-Liste automatischer Auslösungen. Läuft die Szene mit Dauer, merkt sich
    `run_restore` die vorherigen Zustände (JSON {Ziel: Wert}), die bei `run_until` (UTC) zurückgestellt werden."""
    __tablename__ = "scenes"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60))
    icon: Mapped[str] = mapped_column(String(20), default="scene")
    sort: Mapped[int] = mapped_column(default=0)
    actions: Mapped[str] = mapped_column(Text, default="[]")
    duration_min: Mapped[int | None] = mapped_column(default=None)  # leer = bleibt so, sonst Zurücksetzen nach n Minuten
    timers: Mapped[str] = mapped_column(Text, default="[]")
    user: Mapped[str] = mapped_column(String(40), default="")  # angelegt von (Text, bleibt nach Löschen)
    created: Mapped[datetime] = mapped_column(default=utcnow)
    run_started: Mapped[datetime | None] = mapped_column(default=None)
    run_until: Mapped[datetime | None] = mapped_column(default=None)
    run_restore: Mapped[str] = mapped_column(Text, default="{}")
    run_user: Mapped[str] = mapped_column(String(40), default="")


class WaterValue(Base):
    """Gemessener Wasserwert (ab 2.17.0 hier, zusätzlich in die InfluxDB gespiegelt). `t` = Zeitpunkt in ms (UTC);
    je Parameter und Zeitpunkt ein Wert, wie in der InfluxDB."""
    __tablename__ = "water_values"
    __table_args__ = (UniqueConstraint("parameter", "t", name="uq_water_values_parameter_t"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    parameter: Mapped[str] = mapped_column(String(60))
    t: Mapped[int] = mapped_column(BigInteger, index=True)
    value: Mapped[float]


class LabcomReading(Base):
    """Zuletzt aus LabCom übernommener Messwert je Wasserwert (2.32.0, app/labcom.py), dazu die Grenzwerte aus LabCom.
    `t`/`value` stehen so auch in water_values; `raw`, `unit`, `ideal_low`, `ideal_high` sind wie von LabCom geliefert."""
    __tablename__ = "labcom_readings"
    parameter: Mapped[str] = mapped_column(String(60), primary_key=True)  # Schlüssel aus water_parameters
    account_id: Mapped[int] = mapped_column(BigInteger)
    name: Mapped[str] = mapped_column(String(120))  # Parameter in LabCom
    measurement_id: Mapped[str | None] = mapped_column(String(40), default=None)
    t: Mapped[int | None] = mapped_column(BigInteger, default=None)  # Zeitpunkt der Messung in ms (UTC)
    raw: Mapped[str | None] = mapped_column(String(40), default=None)
    unit: Mapped[str] = mapped_column(String(40), default="")
    value: Mapped[float | None] = mapped_column(default=None)  # umgerechnet in die Einheit der App, mal scale
    # Skalierungsfaktor, mit dem dieser Messwert übernommen wurde (2.33.0)
    scale: Mapped[float] = mapped_column(default=1.0, server_default="1")
    ideal_low: Mapped[float | None] = mapped_column(default=None)
    ideal_high: Mapped[float | None] = mapped_column(default=None)
    issue: Mapped[str | None] = mapped_column(String(12), default=None)  # over, under, text, unit, future, empty
    issue_t: Mapped[int | None] = mapped_column(BigInteger, default=None)


class AlarmPeriod(Base):
    """Alarm-Historie (2.26.0): ein Abschnitt je Alarm und Stufe, für die Bänder im Temperaturverlauf. Zeiten in UTC
    ohne Zeitzone; `end` leer = läuft noch. Geschrieben vom Benachrichtigungsdienst (alarm_log.record)."""
    __tablename__ = "alarm_periods"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(40))  # Schlüssel wie beim Push, z. B. "temp", "down:iobroker"
    level: Mapped[int] = mapped_column(default=1)  # 1 = knapp außerhalb/Warnung, 2 = Alarm
    # Temperatur: "low" bzw. "high"; Sensorausfall (2.27.0): Ursache, z. B. "offline", "read", "implausible"
    dir: Mapped[str | None] = mapped_column(String(12), default=None)
    start: Mapped[datetime] = mapped_column(index=True)
    end: Mapped[datetime | None] = mapped_column(default=None, index=True)
    last_seen: Mapped[datetime]  # zuletzt als bestehend (oder unbekannt) gesehen, für das Ende nach einem Neustart
    peak: Mapped[float | None] = mapped_column(default=None)  # Temperatur: tiefster bzw. höchster Wert (°C)
    # Warum der Abschnitt endete: clear = vorbei, change = andere Stufe/Richtung, pause = Wasserwechsel,
    # restart = App lief nicht (Ende = zuletzt gesehen)
    ended: Mapped[str | None] = mapped_column(String(10), default=None)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[str] = mapped_column(String(200))


# Startwerte – in der App änderbar
DEFAULT_PARAMS = [
    # key, Name, Einheit, Nachkommastellen, Zielwert, Bereich von, Bereich bis, Erinnerung (Tage)
    ("ph", "pH", "", 2, 8.2, 7.8, 8.6, 7),
    ("gh", "GH", "°dH", 1, 12.0, 8.0, 15.0, 14),
    ("kh", "KH", "°dH", 1, 10.0, 8.0, 12.0, 14),
    ("ammonium", "Ammonium/Ammoniak", "mg/l", 2, 0.0, 0.0, 0.0, 14),
    ("nitrit", "Nitrit (NO₂)", "mg/l", 2, 0.0, 0.0, 0.0, 14),
    ("nitrat", "Nitrat (NO₃)", "mg/l", 0, None, None, 20.0, 7),
    ("leitwert", "Leitwert", "µS/cm", 0, None, None, None, 7),
    ("phosphat", "Phosphat (PO₄)", "mg/l", 2, None, None, None, 14),
]
# Startwerte aus Phase 6: werden nur ersetzt, wenn sie nicht verändert wurden
OLD_DEFAULTS = {
    "kh": ("KH", "°dH", 1, 4.0, 8.0, 14), "gh": ("GH", "°dH", 1, 6.0, 12.0, 14), "ph": ("pH", "", 2, 6.5, 7.5, 7),
    "leitwert": ("Leitwert", "µS/cm", 0, 200.0, 500.0, 7), "nitrat": ("Nitrat (NO₃)", "mg/l", 0, 0.0, 25.0, 7),
    "nitrit": ("Nitrit (NO₂)", "mg/l", 2, 0.0, 0.1, 14), "phosphat": ("Phosphat (PO₄)", "mg/l", 2, 0.0, 0.5, 14),
}
DEFAULTS_VERSION = "2"
SETTING_DEFAULTS = {"water_change_interval_days": "7", "language": "de", "guest_access": "",
                    "backup_auto_last": "", "backup_auto_status": "", "heating_state": "", "water_values_imported": "",
                    "modes_state": "", "mode_runs": "", "pump_schedule_source": "app", "pump_schedule_copy": ""}


def get_setting(key: str) -> str:
    with session() as s:
        row = s.get(Setting, key)
        return row.value if row else SETTING_DEFAULTS[key]


def set_setting(key: str, value: str) -> None:
    with session() as s:
        row = s.get(Setting, key)
        if row:
            row.value = value
        else:
            s.add(Setting(key=key, value=value))


def _apply_defaults(s: Session) -> None:
    ver = s.get(Setting, "water_defaults_version")
    if ver and ver.value == DEFAULTS_VERSION:
        return
    existing = {p.key: p for p in s.scalars(select(WaterParameter))}
    fresh = not existing
    for i, (key, name, unit, dec, target, lo, hi, days) in enumerate(DEFAULT_PARAMS):
        p = existing.get(key)
        if p is None:
            if fresh or key not in OLD_DEFAULTS:  # gelöschte Alt-Parameter nicht zurückholen
                s.add(WaterParameter(key=key, name=name, unit=unit, decimals=dec, target_value=target, target_min=lo,
                                     target_max=hi, interval_days=days, sort=i))
            continue
        untouched = key in OLD_DEFAULTS and p.target_value is None and (
            p.name, p.unit, p.decimals, p.target_min, p.target_max, p.interval_days) == OLD_DEFAULTS[key]
        if untouched:
            p.name, p.unit, p.decimals, p.target_value = name, unit, dec, target
            p.target_min, p.target_max, p.interval_days = lo, hi, days
        p.sort = i
    if ver:
        ver.value = DEFAULTS_VERSION
    else:
        s.add(Setting(key="water_defaults_version", value=DEFAULTS_VERSION))


BUSY_TIMEOUT_S = 15
_temp_dirs: list[str] = []


def _temp_file() -> str:
    """Datei für `db_path: ":memory:"` (Demo-Modus, Tests), wird beim Beenden gelöscht.

    Eine echte In-Memory-Datenbank müssten sich alle Threads über EINE Verbindung teilen. Greifen zwei gleichzeitig
    darauf zu (Anfrage im Threadpool, Hintergrundtakt per asyncio.to_thread), wirft sqlite3 InterfaceError oder stürzt
    ab. Mit einer Datei hat jeder Thread seine eigene Verbindung, und SQLite regelt den gleichzeitigen Zugriff."""
    d = tempfile.mkdtemp(prefix="aquarium-demo-")
    _temp_dirs.append(d)
    return str(Path(d) / "aquarium.db")


@atexit.register
def _remove_temp() -> None:
    while _temp_dirs:
        shutil.rmtree(_temp_dirs.pop(), ignore_errors=True)


@lru_cache
def _factory() -> sessionmaker[Session]:
    path = get_config().app.db_path
    temp = path == ":memory:"
    file = _temp_file() if temp else path
    Path(file).parent.mkdir(parents=True, exist_ok=True)
    # timeout: so lange (s) auf eine Sperre warten, bevor „database is locked“ kommt
    engine = create_engine(f"sqlite:///{file}", connect_args={"check_same_thread": False, "timeout": BUSY_TIMEOUT_S})

    @event.listens_for(engine, "connect")
    def _fk(dbapi_conn, _):  # noqa: ANN001
        dbapi_conn.execute("PRAGMA foreign_keys=ON")
        # WAL: Lesen blockiert Schreiben nicht und umgekehrt (z. B. Foto-Upload während der Hintergrundtakte).
        # Neben der Datenbank liegen dann zusätzlich -wal und -shm; Sicherungen bleiben einzelne Dateien.
        dbapi_conn.execute("PRAGMA journal_mode=WAL")
        if temp:
            dbapi_conn.execute("PRAGMA synchronous=OFF")  # Wegwerf-Datenbank: kein Warten auf die Platte

    from .migrate import upgrade

    upgrade(engine, path)
    return sessionmaker(engine, expire_on_commit=False)


def close() -> None:
    """Offene Verbindungen schließen (beim Beenden der App). SQLite übernimmt dabei den Inhalt der -wal-Datei in die
    Datenbank, die danach wieder für sich allein vollständig ist."""
    # dispose() schließt nur freie Verbindungen; eine gerade benutzte (z. B. ein noch laufender Hintergrund-Thread aus
    # asyncio.to_thread) bleibt unberührt und wird beim Zurückgeben geschlossen.
    if _factory.cache_info().currsize:
        _factory().kw["bind"].dispose()


@contextmanager
def session():
    s = _factory()()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


DEFAULT_ADMIN = ("admin", "aquarium")  # Benutzername und Passwort für Demo/Tests – muss nach der ersten Anmeldung geändert werden
INITIAL_PASSWORD_FILE = "initial_password"  # neben der Datenbank: erstes Passwort einer neuen Installation


def _initial_password_path(db_file: Path) -> Path:
    return db_file.parent / INITIAL_PASSWORD_FILE


def create_initial_password(db_file: Path) -> tuple[Path, str]:
    """Zufälliges erstes Passwort für „admin“ anlegen (install.sh, sonst die App beim ersten Start). Eine schon
    vorhandene Datei bleibt, damit install.sh und App dasselbe Passwort nennen."""
    import os
    import secrets

    path = _initial_password_path(db_file)
    if path.is_file() and path.read_text(encoding="utf-8").strip():
        return path, path.read_text(encoding="utf-8").strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    password = secrets.token_urlsafe(9)  # 12 Zeichen
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(password + "\n")
    return path, password


def forget_initial_password() -> None:
    """Nach dem ersten Passwortwechsel: Datei mit dem ersten Passwort entfernen."""
    path = get_config().app.db_path
    if path != ":memory:":
        try:
            _initial_password_path(Path(path)).unlink(missing_ok=True)
        except OSError as e:
            log.warning("Erstes Passwort konnte nicht gelöscht werden: %s", e)


def _ensure_admin(s: Session) -> None:
    """Ohne jedes Benutzerkonto (neue Installation oder Update von 1.x) das Admin-Konto anlegen. Im Demo-Modus mit
    dem bekannten Passwort, sonst mit einem zufälligen (Datei neben der Datenbank, siehe create_initial_password)."""
    if s.scalars(select(User.id)).first() is not None:
        return
    from .auth import hash_password

    cfg = get_config().app
    name, password = DEFAULT_ADMIN
    if not cfg.demo and cfg.db_path != ":memory:":
        path, password = create_initial_password(Path(cfg.db_path))
        log.warning("Konto „%s“ angelegt. Das erste Passwort steht in %s – anmelden und Passwort ändern", name, path)
    else:
        log.warning("Standard-Konto „%s“ mit Standardpasswort angelegt – bitte anmelden und Passwort ändern", name)
    s.add(User(username=name, password_hash=hash_password(password), role="admin", must_change_password=True))


def _demo_scenes(s: Session, cfg) -> None:  # noqa: ANN001
    """Beispielszenen für den Demo-Modus (nur mit Geräten, die es gibt)."""
    dev = lambda k, on: {"type": "device", "key": k, "on": on} if k in cfg.devices else None  # noqa: E731
    pump = lambda p: {"type": "pump", "percent": p} if cfg.pump else None  # noqa: E731
    week = [0, 1, 2, 3, 4, 5, 6]
    for i, (name, icon, actions, duration, timers) in enumerate((
        ("Wartung", "wrench", [dev("filter", False), dev("uvc", False), dev("heater", False), pump(0), dev("light", True)], 30, []),
        ("Nacht", "moon", [dev("light", False), pump(30)], None,
         [{"time": "22:00", "mode": "fixed", "offset": 0, "days": week, "enabled": True}]),
        ("Fotografieren", "camera", [dev("light", True), pump(0)], 15, []),
        ("Urlaub", "palm", [dev("uvc", False), pump(50)], None, []),
    )):
        acts = [a for a in actions if a]
        if acts:
            s.add(Scene(name=name, icon=icon, sort=i, actions=json.dumps(acts), duration_min=duration,
                        timers=json.dumps(timers), user="admin"))


def demo_water_change_times(now: datetime | None = None) -> list[datetime]:
    """Demo: Zeitpunkte der Wasserwechsel (UTC ohne Zeitzone), gestern 10 Uhr UTC und dann wöchentlich zurück.
    Schaltprotokoll (Wasserwechsel-Modus) und Temperaturverlauf der Demo richten sich danach."""
    base = (now or utcnow()).replace(hour=10, minute=0, second=0, microsecond=0)
    return [base - timedelta(days=7 * w + 1) for w in range(39)]


def init_db() -> None:
    _factory()
    cfg = get_config()
    with session() as s:
        _apply_defaults(s)
        _ensure_admin(s)
    if cfg.app.demo:  # Demo: einen Beispiel-Zeitplan und Wasserwechsel anlegen
        with session() as s:
            if not s.scalars(select(WaterChange)).first():
                for t in demo_water_change_times():
                    s.add(WaterChange(time=t, liters=112.5, percent=25.0, note="Demo"))
        with session() as s:
            seed_alarms = not s.scalars(select(AlarmPeriod)).first()
        if seed_alarms:
            from .alarm_log import seed_demo

            seed_demo()
        with session() as s:
            if not s.scalars(select(SupplyItem)).first():
                now = utcnow()
                start = now - timedelta(days=20)

                def demo_item(name, category, unit, qty, used_per_day, **kw):  # noqa: ANN001, ANN003
                    it = SupplyItem(name=name, category=category, unit=unit, created=start, quantity=qty, **kw)
                    for d in range(20):
                        it.logs.append(SupplyLog(time=start + timedelta(days=d, hours=9), kind="auto" if kw.get("mode", "manual") != "manual" else "use",
                                                 amount=-used_per_day, user="" if kw.get("mode", "manual") != "manual" else "admin"))
                    it.logs.append(SupplyLog(time=start - timedelta(days=3), kind="refill", amount=qty + 20 * used_per_day, note="Demo", user="admin"))
                    s.add(it)

                demo_item("Granulatfutter", "food", "g", 38.0, 2.0, pack_size=100.0, warn_days=21, mode="feeding", amount=1.0)
                demo_item("Frostfutter Mysis", "food", "Würfel", 14.0, 1.0, pack_size=40.0, min_quantity=10.0)
                demo_item("Spurenelemente", "fertilizer", "ml", 420.0, 5.0, pack_size=500.0, warn_days=14, mode="dose", amount=5.0,
                          interval_days=1, next_dose=now.replace(hour=9, minute=0, second=0, microsecond=0) + timedelta(days=1),
                          expires=now + timedelta(days=200))
                demo_item("Aminosäuren", "fertilizer", "ml", 18.0, 1.5, pack_size=100.0, warn_days=14, mode="dose", amount=3.0,
                          interval_days=2, next_dose=now + timedelta(hours=20))
                demo_item("Malawi-Salz", "salt", "kg", 2.4, 0.06, pack_size=5.0, min_quantity=1.0, expires=now + timedelta(days=9),
                          mode="waterchange", salt_link="salt")
                demo_item("Wasseraufbereiter", "salt", "ml", 180.0, 1.6, pack_size=500.0, warn_days=30, mode="waterchange", amount=0.1)
        with session() as s:
            if not s.scalars(select(JournalEntry)).first():
                now = utcnow().replace(second=0, microsecond=0)
                for days, cat, title, text, tags, extra in (
                    (1, "observation", "Skalare laichen", "Gelege am Amazonasschwert, die Eltern bewachen es.", ["Skalar"], {}),
                    (4, "medication", "Weißpünktchen behandelt", "Zwei Salmler mit Pünktchen, Temperatur leicht erhöht.",
                     ["Salmler"], {"medication": "Ektol cri", "dose": "20 ml", "days": 5}),
                    (9, "new_animal", "10 Amanogarnelen eingesetzt", "Langsam angeglichen, alle wohlauf.", ["Garnelen"], {}),
                    (15, "plants", "Pflanzen geschnitten", "Wasserpest stark gekürzt, Stängel neu gesteckt.", [], {}),
                ):
                    s.add(JournalEntry(time=now - timedelta(days=days, hours=3), category=cat, title=title, text=text,
                                       tags=json.dumps(tags, ensure_ascii=False), user="admin", **extra))
        with session() as s:
            if not s.scalars(select(StockGroup)).first():
                now = utcnow().replace(second=0, microsecond=0)

                def demo_group(name, sci, kind, tag, start_days, start, changes=(), animals=(), **profile):
                    g = StockGroup(name=name, scientific=sci, kind=kind, tag=tag, introduced=now - timedelta(days=start_days),
                                   user="admin", **profile)
                    g.events.append(StockEvent(time=g.introduced, kind="start", amount=start, user="admin"))
                    for days, k, n in changes:
                        g.events.append(StockEvent(time=now - timedelta(days=days), kind=k, amount=n, user="admin"))
                    for a in animals:
                        g.animals.append(StockAnimal(**a))
                    c = 0
                    for e in sorted(g.events, key=lambda e: e.time):
                        c = e.amount if e.kind == "count" else c + e.amount if e.kind in ("start", "add", "offspring") else c - e.amount
                        e.count_after = c
                    g.count = c
                    s.add(g)

                demo_group("Neonsalmler", "Paracheirodon innesi", "fish", "Salmler", 160, 12, [(60, "loss", 1), (4, "loss", 1)],
                           price=2.49, habitat="Oberer Amazonas (Peru, Kolumbien)", temp_min=21.0, temp_max=27.0,
                           size="ca. 4 cm", tank="ab 60 Liter", keeping="Schwarmfisch, mindestens 10 Tiere.")
                demo_group("Skalar", "Pterophyllum scalare", "fish", "Skalar", 120, 4, [(30, "add", 2)], [
                    {"name": "Skalar mit Fleck", "sex": "male", "origin": "dealer", "price": 24.9, "introduced": now - timedelta(days=120)},
                    {"name": "Silberne Dame", "sex": "female", "origin": "trade", "introduced": now - timedelta(days=30)}],
                    price=14.9, habitat="Amazonasbecken, ruhige und pflanzenreiche Uferzonen",
                    breeding="Offenbrüter. Die Eltern legen die Eier an Blätter oder Wurzeln und bewachen Gelege und Jungfische.",
                    temp_min=24.0, temp_max=30.0, ph_min=6.0, ph_max=7.5, water="GH 5–15 °dH",
                    behavior="Ruhig, bildet Paare. Zur Laichzeit revierbildend; sehr kleine Fische werden gefressen.",
                    keeping="Gruppe ab 5 Tieren in einem hohen Becken mit Ruhezonen.", size="ca. 15 cm, 25 cm hoch",
                    tank="ab 250 Liter, 60 cm hoch", diet="Allesfresser: Flocken- und Granulatfutter, dazu Frost- und Lebendfutter.",
                    extra=json.dumps([{"label": "Lebenserwartung", "text": "etwa 10 Jahre"}], ensure_ascii=False))
                demo_group("Amanogarnele", "Caridina multidentata", "invertebrate", "Garnelen", 9, 10, [(2, "offspring", 6)],
                           price=2.99, temp_min=18.0, temp_max=28.0, ph_min=6.5, ph_max=8.5, diet="Algen und Futterreste")
                demo_group("Amazonas-Schwertpflanze", "Echinodorus grisebachii", "plant", "Pflanzen", 200, 3, price=6.5,
                           extra=json.dumps([{"label": "Licht", "text": "mittel bis hoch"}], ensure_ascii=False))
                demo_group("Wasserpest", "Egeria densa", "plant", "Pflanzen", 200, 5, [(15, "count", 8)])
        with session() as s:
            if not s.scalars(select(Scene)).first():
                _demo_scenes(s, cfg)
        with session() as s:
            if not s.scalars(select(Schedule)).first():
                s.add(Schedule(device_key="light", name="Täglich", days="0,1,2,3,4,5,6",
                               slots=[Slot(start="08:00", end="12:00"), Slot(start="16:00", end="21:00")]))
