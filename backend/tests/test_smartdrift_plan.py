"""Zeitplan der SmartDrift (2.31.0): Schritte ↔ Einträge, Lücken, nächster Wechsel (reine Logik)."""
from __future__ import annotations

from datetime import datetime

import pytest

from app import smartdrift_plan as plan

STEPS = [
    {"time": "07:00", "mode": "sine", "flow": 60, "frequency": 40},
    {"time": "12:00", "mode": "feed", "minutes": 10},
    {"time": "13:00", "mode": "random", "flow": 70, "frequency": 50},
    {"time": "20:00", "mode": "sine", "flow": 45, "frequency": 20},
    {"time": "22:00", "mode": "constant", "flow": 30},
]


def slots(steps: list[dict]) -> list[tuple]:
    return [(s["start"], s["end"], s["mode"], s.get("flow"), s.get("feedTime")) for s in
            plan.to_slots(plan.entries_from_steps(steps))]


def test_schritte_werden_lueckenlose_eintraege():
    assert slots(STEPS) == [
        ("00:00", "07:00", "constant", 30, None),   # die Nacht vom letzten Schritt
        ("07:00", "12:00", "sine", 60, None),
        ("12:00", "12:10", "feed", None, 10),
        ("12:10", "13:00", "sine", 60, None),       # nach der Futterpause weiter wie vorher
        ("13:00", "20:00", "random", 70, None),
        ("20:00", "22:00", "sine", 45, None),
        ("22:00", "23:59", "constant", 30, None),   # später kann ein Eintrag nicht enden
    ]
    entries = plan.entries_from_steps(STEPS)
    assert plan.gaps(entries) == []
    # Frequenz bei Constant: 100 % (wie der Adapter), Wellenform Puls
    assert plan.to_slots(entries)[0] == {"start": "00:00", "end": "07:00", "mode": "constant", "flow": 30,
                                         "frequency": 100, "waveForm": "pulse"}


def test_hin_und_zurueck():
    entries = plan.entries_from_steps(STEPS)
    steps = plan.steps_from_entries(entries)
    assert [(s["time"], s["mode"]) for s in steps] == [("07:00", "sine"), ("12:00", "feed"), ("13:00", "random"),
                                                       ("20:00", "sine"), ("22:00", "constant")]
    assert steps[1]["minutes"] == 10
    assert plan.key(plan.entries_from_steps(steps)) == plan.key(entries)
    # über JSON wie aus schedule.slots gelesen
    assert plan.key(plan.parse_slots(plan.to_slots(entries))) == plan.key(entries)


def test_ein_schritt_ist_ganztags_und_unsortiert_geht_auch():
    assert slots([{"time": "08:00", "mode": "constant", "flow": 50}]) == [("00:00", "24:00", "constant", 50, None)]
    assert slots(list(reversed(STEPS))) == slots(STEPS)
    # gleiche Nachbarn werden zusammengefasst
    assert slots([{"time": "06:00", "mode": "sine", "flow": 60, "frequency": 40},
                  {"time": "09:00", "mode": "sine", "flow": 60, "frequency": 40},
                  {"time": "21:00", "mode": "off"}]) == [
        ("00:00", "06:00", "off", None, None), ("06:00", "21:00", "sine", 60, None), ("21:00", "23:59", "off", None, None)]


def test_futterpause_ueber_mitternacht():
    s = slots([{"time": "08:00", "mode": "sine", "flow": 60, "frequency": 40}, {"time": "23:55", "mode": "feed", "minutes": 10}])
    assert s == [("00:00", "00:05", "feed", None, 5), ("00:05", "23:55", "sine", 60, None), ("23:55", "23:59", "feed", None, 4)]


@pytest.mark.parametrize("steps, text", [
    ([], "mindestens einen Schritt"),
    ([{"time": "08:00", "mode": "sine", "flow": 20, "frequency": 40}], "30–100 %"),
    ([{"time": "08:00", "mode": "sine", "flow": 50, "frequency": 2}], "Frequenz"),
    ([{"time": "08:00", "mode": "feed", "minutes": 90}], "1–60 Minuten"),
    ([{"time": "08:00", "mode": "feed", "minutes": 10}], "anderen Modus als Futterpause"),
    ([{"time": "08:00", "mode": "sine", "flow": 50}, {"time": "08:00", "mode": "off"}], "nur einmal"),
    ([{"time": "08:00", "mode": "sine", "flow": 50}, {"time": "12:00", "mode": "feed", "minutes": 30},
      {"time": "12:15", "mode": "off"}], "reicht in den nächsten Schritt um 12:15"),
    ([{"time": "25:00", "mode": "off"}], "Uhrzeit"),
    ([{"time": "08:00", "mode": "turbo"}], "Modus"),
])
def test_ungueltige_schritte(steps, text):  # noqa: ANN001
    with pytest.raises(plan.PlanError, match=text):
        plan.entries_from_steps(steps)


def test_plan_aus_der_aqua_medic_app_mit_luecken():
    raw = ('[{"slot":0,"start":"08:00","end":"12:00","mode":"sine","flow":60,"frequency":40,"waveForm":"crossflow"},'
           '{"slot":1,"start":"13:00","end":"21:48","mode":"constant","flow":50,"frequency":100,"waveForm":"pulse"}]')
    entries = plan.parse_slots(raw)
    assert plan.gaps(entries) == [(0, 480), (720, 780), (1308, 1439)]
    steps = plan.steps_from_entries(entries)
    assert [(s["time"], s["mode"], s.get("gap", False)) for s in steps] == [
        ("08:00", "sine", False), ("12:00", "off", True), ("13:00", "constant", False), ("21:48", "off", True)]
    assert steps[0]["wave_form"] == "crossflow"  # bleibt beim Speichern erhalten
    again = plan.entries_from_steps(steps)
    assert plan.gaps(again) == [] and plan.to_slots(again)[1]["waveForm"] == "crossflow"
    # Lücken werden zu „Aus“, die Pumpe steht dort ohnehin
    assert [e.mode for e in again] == ["off", "sine", "off", "constant", "off"]


def test_lesen():
    assert plan.parse_slots("") is None and plan.parse_slots("kein json") is None and plan.parse_slots({}) is None
    assert plan.parse_slots("[]") == []
    whole = plan.parse_slots([{"start": "00:00", "end": "24:00", "mode": "classic", "flow": 50, "frequency": 100}])
    assert len(whole) == 1 and whole[0].end == plan.DAY and plan.gaps(whole) == []
    assert plan.to_slots(whole)[0]["end"] == "24:00"
    odd = plan.parse_slots([{"start": "10:00", "end": "11:00", "mode": 7}, {"start": "x", "end": "1", "mode": "off"}])
    assert [(e.start, e.mode) for e in odd] == [(600, "off")]  # unbekannter Modus: steht; Unlesbares fällt weg
    assert plan.gaps([]) == [(0, plan.LAST_END)]


def test_naechster_wechsel_und_aktueller_eintrag():
    entries = plan.entries_from_steps(STEPS)
    at, nxt = plan.next_change(entries, datetime(2026, 12, 19, 11, 17))
    assert at == datetime(2026, 12, 19, 12, 0) and nxt.mode == "feed"
    at, nxt = plan.next_change(entries, datetime(2026, 12, 19, 12, 5))
    assert at == datetime(2026, 12, 19, 12, 10) and nxt.mode == "sine"
    # 0 Uhr ist kein Wechsel (die Nacht läuft weiter): nächster ist 07:00 am Folgetag
    at, nxt = plan.next_change(entries, datetime(2026, 12, 19, 23, 0))
    assert at == datetime(2026, 12, 20, 7, 0) and (nxt.mode, nxt.flow) == ("sine", 60)
    assert plan.next_change(plan.entries_from_steps([{"time": "00:00", "mode": "constant", "flow": 50}]),
                            datetime(2026, 12, 19, 9, 0)) is None
    assert plan.entry_at(entries, 12 * 60 + 5).mode == "feed"
    assert plan.entry_at(entries, 23 * 60 + 59).mode == "constant"  # die letzte Minute zählt zum letzten Eintrag
    assert plan.entry_at(plan.parse_slots("[]"), 600).mode == plan.GAP
    assert plan.curve(entries)[2] == [720, 730, "feed", 0]
