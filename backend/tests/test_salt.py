import pytest

from app.config import SaltCfg, TapwaterCfg
from app.salt import berechne_salzmenge, salt_plan

# Beispielsalz: 10 g in 100 l erhöhen KH um 1 °dH und GH um 2 °dH
SALT = SaltCfg(name="Testsalz", grams=10, liters=100, delta_kh=1.0, delta_gh=2.0)
TAP = TapwaterCfg(kh=4.0, gh=6.0)


def test_salzmenge_haerte_halten():
    # 25 l von 100 l werden durch Wasser mit 4 °dH ersetzt: es fehlen 25 * (8 - 4) = 100 °dH*l -> 10 g
    assert berechne_salzmenge(100, 25, 8, 8, 4, 10, 100, 1) == 10.0


def test_salzmenge_aufhaerten():
    # zusätzlich 1 °dH im ganzen Becken anheben: + 100 °dH*l -> 20 g
    assert berechne_salzmenge(100, 25, 8, 9, 4, 10, 100, 1) == 20.0


def test_keine_negative_menge():
    assert berechne_salzmenge(100, 10, 12, 8, 10, 10, 100, 1) == 0.0
    assert berechne_salzmenge(100, 10, 12, 8, 10, 10, 100, 1, nur_aufhaerten=False) < 0


@pytest.mark.parametrize("args", [
    (0, 0, 8, 8, 4, 10, 100, 1),     # kein Volumen
    (100, 120, 8, 8, 4, 10, 100, 1),  # Wechsel größer als Becken
    (100, -1, 8, 8, 4, 10, 100, 1),   # negative Wechselmenge
    (100, 25, 8, 8, 4, 10, 0, 1),     # kein Referenzvolumen
    (100, 25, 8, 8, 4, 10, 100, 0),   # kein Härteanstieg
])
def test_ungueltige_eingaben(args):
    with pytest.raises(ValueError):
        berechne_salzmenge(*args)


def test_plan_meldet_fehlende_angaben():
    res = salt_plan(None, 25, TapwaterCfg(), SaltCfg(), 8, 12)
    assert res["ready"] is False
    assert len(res["missing"]) == 3


def test_plan_wechselmenge_pruefen():
    assert salt_plan(100, 0, TAP, SALT, 8, 12)["ready"] is False
    assert salt_plan(100, 150, TAP, SALT, 8, 12)["ready"] is False


def test_plan_kh_und_gh():
    res = salt_plan(100, 25, TAP, SALT, kh_before=8, gh_before=12)
    assert res["ready"] is True
    kh, gh = res["kh"], res["gh"]
    assert kh["after_water"] == 7.0  # (75 * 8 + 25 * 4) / 100
    assert kh["grams"] == 10.0
    assert kh["after_salt"] == pytest.approx(8.0)
    assert gh["after_water"] == 10.5  # (75 * 12 + 25 * 6) / 100
    assert gh["grams"] == 7.5        # 150 °dH*l / (2 °dH je 10 g in 100 l)
    assert gh["after_salt"] == pytest.approx(12.0)
    # Wechselwirkung: 10 g für das KH-Ziel heben GH um 2 °dH
    assert kh["gh_after"] == pytest.approx(12.5)
    assert gh["kh_after"] == pytest.approx(7.75)
    assert res["combo"] is None


def test_plan_ohne_messwert_vorher():
    res = salt_plan(100, 25, TAP, SALT, kh_before=None, gh_before=None)
    assert res["ready"] is False
    assert res["kh"] is None and res["gh"] is None


def test_zwei_salze_exakt():
    # Salz 1 hebt eher KH, Salz 2 eher GH: zusammen lassen sich beide Ziele genau treffen
    salt1 = SaltCfg(name="KH-Salz", grams=10, liters=100, delta_kh=2.0, delta_gh=1.0)
    salt2 = SaltCfg(name="GH-Salz", grams=10, liters=100, delta_kh=1.0, delta_gh=2.0)
    res = salt_plan(100, 25, TAP, salt1, kh_before=8, gh_before=12, salt2=salt2)
    combo = res["combo"]
    assert combo["exact"] is True
    assert combo["salt1"]["grams"] == pytest.approx(5 / 3, abs=0.01)
    assert combo["salt2"]["grams"] == pytest.approx(20 / 3, abs=0.01)
    assert combo["kh_after"] == pytest.approx(8.0)
    assert combo["gh_after"] == pytest.approx(12.0)


def test_zwei_gleiche_salze_naeherung():
    res = salt_plan(100, 25, TAP, SALT, kh_before=8, gh_before=12, salt2=SALT)
    combo = res["combo"]
    assert combo["exact"] is False
    assert combo["salt1"]["grams"] >= 0 and combo["salt2"]["grams"] >= 0
