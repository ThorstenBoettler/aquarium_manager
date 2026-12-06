"""Mineralsalz für den Wasserwechsel: Härte nach dem Wechsel wieder auf den Zielwert bringen."""
from __future__ import annotations
from .i18n import _

from .config import SaltCfg, TapwaterCfg


def berechne_salzmenge(
    v_gesamt: float,
    v_wechsel: float,
    wert_ist: float,
    wert_ziel: float,
    wert_leitung: float,
    m_packung: float,
    v_ref: float,
    delta_wert_ref: float,
    nur_aufhaerten: bool = True,
) -> float:
    """
    Benötigte Menge Aufhärtesalz (in Gramm) für einen Wasserwechsel.

    v_gesamt: Nettowasservolumen des Aquariums (L)      v_wechsel: gewechselte Menge (L)
    wert_ist: GH/KH im Becken vor dem Wechsel           wert_ziel: GH/KH nach dem Wechsel
    wert_leitung: GH/KH des Leitungswassers             m_packung/v_ref/delta_wert_ref: Herstellerangabe
        (m_packung Gramm in v_ref Litern erhöhen die Härte um delta_wert_ref)
    nur_aufhaerten: keine negative Salzmenge, wenn der Wert bereits über dem Ziel liegt.
    """
    if v_gesamt <= 0 or v_wechsel < 0 or v_wechsel > v_gesamt:
        raise ValueError(_("Ungültige Wasservolumina angegeben."))
    if v_ref <= 0 or delta_wert_ref == 0:
        raise ValueError(_("Referenzvolumen und Härteanstieg müssen ungleich 0 sein."))

    # Nach dem Wechsel liegt der Wert bei ((V - Vw) * ist + Vw * leitung) / V.
    fehlende_haerte_liter = v_gesamt * (wert_ziel - wert_ist) + v_wechsel * (wert_ist - wert_leitung)
    if nur_aufhaerten:
        fehlende_haerte_liter = max(0.0, fehlende_haerte_liter)
    salz_pro_haerteliter = m_packung / (v_ref * delta_wert_ref)
    return round(fehlende_haerte_liter * salz_pro_haerteliter, 2)


def _block(name: str, v_total: float, v_change: float, before: float | None, target: float | None,
           tap: float | None, grams_ref: float | None, liters_ref: float | None, delta: float | None) -> dict | None:
    if before is None or tap is None or not grams_ref or not liters_ref or not delta:
        return None
    target = before if target is None else target
    mix = ((v_total - v_change) * before + v_change * tap) / v_total
    grams = berechne_salzmenge(v_total, v_change, before, target, tap, grams_ref, liters_ref, delta)
    return {"name": name, "before": before, "target": target, "tap": tap, "after_water": round(mix, 2), "grams": grams,
            "after_salt": round(mix + grams * delta * liters_ref / (grams_ref * v_total), 2)}


def salt_plan(v_total: float | None, v_change: float, tap: TapwaterCfg, salt: SaltCfg,
              kh_before: float | None, gh_before: float | None,
              kh_target: float | None = None, gh_target: float | None = None) -> dict:
    """Berechnung für KH und GH. Das Salz erhöht beide Werte gleichzeitig: Je Ziel wird auch die Wirkung auf den anderen Wert genannt."""
    missing: list[str] = []
    if not v_total:
        missing.append(_("Beckeninhalt (Einstellungen > Allgemein)"))
    if not (salt.grams and salt.liters and (salt.delta_kh or salt.delta_gh)):
        missing.append(_("Salz-Dosierung (Einstellungen > Leitungswasser & Salz)"))
    if tap.kh is None and tap.gh is None:
        missing.append(_("Leitungswasser-Werte (Einstellungen > Leitungswasser & Salz)"))
    if missing:
        return {"ready": False, "missing": missing, "kh": None, "gh": None}
    if v_change <= 0:
        return {"ready": False, "missing": [_("Wechselmenge in Litern")], "kh": None, "gh": None}
    if v_change > v_total:
        return {"ready": False, "missing": [_("Wechselmenge ({c:g} l) ist größer als der Beckeninhalt ({t:g} l)", c=v_change, t=v_total)], "kh": None, "gh": None}

    kh = _block("KH", v_total, v_change, kh_before, kh_target, tap.kh, salt.grams, salt.liters, salt.delta_kh)
    gh = _block("GH", v_total, v_change, gh_before, gh_target, tap.gh, salt.grams, salt.liters, salt.delta_gh)
    # Gegenseitige Wirkung: Dosierung für das KH-Ziel verändert auch GH und umgekehrt
    if kh and gh and salt.delta_gh and salt.delta_kh:
        kh["gh_after"] = round(gh["after_water"] + kh["grams"] * salt.delta_gh * salt.liters / (salt.grams * v_total), 2)
        gh["kh_after"] = round(kh["after_water"] + gh["grams"] * salt.delta_kh * salt.liters / (salt.grams * v_total), 2)
    return {"ready": bool(kh or gh), "missing": [] if (kh or gh) else ["KH/GH vor dem Wechsel (zuletzt gemessener Wert)"],
            "kh": kh, "gh": gh, "volume_l": v_total, "change_l": v_change, "product": salt.name}
