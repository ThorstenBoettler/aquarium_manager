"""SQLite (SQLAlchemy): Zeitpläne. Später: Wasserwerte-Definitionen, Wasserwechsel, Erinnerungen."""
from __future__ import annotations

import logging
from contextlib import contextmanager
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
    if cfg.app.demo:  # Demo: einen Beispiel-Zeitplan anlegen
        with session() as s:
            if not s.scalars(select(Schedule)).first():
                s.add(Schedule(device_key="light", name="Täglich", days="0,1,2,3,4,5,6",
                               slots=[Slot(start="08:00", end="12:00"), Slot(start="16:00", end="21:00")]))
