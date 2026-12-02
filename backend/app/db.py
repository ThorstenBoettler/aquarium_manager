"""SQLite (SQLAlchemy): Zeitpläne. Später: Wasserwerte-Definitionen, Wasserwechsel, Erinnerungen."""
from __future__ import annotations

import logging
from contextlib import contextmanager
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from sqlalchemy import ForeignKey, String, create_engine, event, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker
from sqlalchemy.pool import StaticPool

from .config import get_config

log = logging.getLogger("aquarium.db")


class Base(DeclarativeBase):
    pass


class Slot(Base):
    __tablename__ = "schedule_slots"
    id: Mapped[int] = mapped_column(primary_key=True)
    schedule_id: Mapped[int] = mapped_column(ForeignKey("schedules.id", ondelete="CASCADE"))
    start: Mapped[str] = mapped_column(String(5))  # "HH:MM"
    end: Mapped[str] = mapped_column(String(5))    # Ende <= Start = über Mitternacht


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


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[str] = mapped_column(String(200))


# Startwerte (Süßwasser, tropisch) – in der App änderbar
DEFAULT_PARAMS = [
    # key, Name, Einheit, Nachkommastellen, min, max, Erinnerung (Tage)
    ("kh", "KH", "°dH", 1, 4.0, 8.0, 14),
    ("gh", "GH", "°dH", 1, 6.0, 12.0, 14),
    ("ph", "pH", "", 2, 6.5, 7.5, 7),
    ("leitwert", "Leitwert", "µS/cm", 0, 200.0, 500.0, 7),
    ("nitrat", "Nitrat (NO₃)", "mg/l", 0, 0.0, 25.0, 7),
    ("nitrit", "Nitrit (NO₂)", "mg/l", 2, 0.0, 0.1, 14),
    ("phosphat", "Phosphat (PO₄)", "mg/l", 2, 0.0, 0.5, 14),
]
SETTING_DEFAULTS = {"water_change_interval_days": "7"}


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


@lru_cache
def _factory() -> sessionmaker[Session]:
    path = get_config().app.db_path
    if path == ":memory:":
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    else:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _fk(dbapi_conn, _):  # noqa: ANN001
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)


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


def init_db() -> None:
    _factory()
    cfg = get_config()
    with session() as s:
        if not s.scalars(select(WaterParameter)).first():
            for i, (key, name, unit, dec, lo, hi, days) in enumerate(DEFAULT_PARAMS):
                s.add(WaterParameter(key=key, name=name, unit=unit, decimals=dec, target_min=lo,
                                     target_max=hi, interval_days=days, sort=i))
    if cfg.app.demo:  # Demo: einen Beispiel-Zeitplan anlegen
        with session() as s:
            if not s.scalars(select(Schedule)).first():
                s.add(Schedule(device_key="light", name="Täglich", days="0,1,2,3,4,5,6",
                               slots=[Slot(start="08:00", end="12:00"), Slot(start="16:00", end="21:00")]))
