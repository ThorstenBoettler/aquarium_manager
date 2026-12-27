"""Klicktest im Browser gegen die laufende Demo (siehe e2e.sh): jede Seite lädt ohne Fehler, ein Gerät lässt sich
schalten, das Handy-Menü „Mehr“ funktioniert, der Bestand zeigt Wert und Steckbrief, Wasserwechsel und Alarme stehen
im Temperaturverlauf, die Einstellungen öffnen eingeklappt (Pumpe lässt sich auf den SmartDrift-Adapter umstellen), ein
simulierter Sensorausfall erscheint in der Übersicht, Gäste sehen den Hinweis „Nicht angemeldet“. Mit E2E_SMARTDRIFT (zweite Demo mit SmartDrift-Pumpe): Modus,
Frequenz und Spülen in der Steuerung, Meldung „nicht verbunden“ auf der Übersicht, Zeitplan der Pumpe (umschalten,
schreiben, übersteuern, „Zurück zum Zeitplan“).
Aufruf: python scripts/e2e.py http://127.0.0.1:8765"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.request

from playwright.sync_api import Page, sync_playwright

BASE = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:8765"
PASSWORD = "e2e-passwort-123"
PAGES = ["/", "/verlauf", "/steuerung", "/szenen", "/zeitplaene", "/strom", "/strom/kosten", "/vorrat", "/tagebuch",
         "/tagebuch/bestand", "/wartung", "/protokoll", "/wasser", "/wasser/wechsel", "/wasser/parameter", "/einstellungen"]


def api(path: str, body: dict | None = None, token: str | None = None, base: str | None = None,
        method: str | None = None) -> dict:
    req = urllib.request.Request((base or BASE) + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})},
                                 method=method)
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read() or b"{}")


def token(base: str | None = None) -> str:
    """Demo-Admin anmelden und das Startpasswort ändern (sonst leitet die App auf „Passwort ändern“ um)."""
    first = api("/api/auth/login", {"username": "admin", "password": "aquarium"}, base=base)["token"]
    api("/api/auth/password", {"current": "aquarium", "new": PASSWORD}, first, base=base)
    return api("/api/auth/login", {"username": "admin", "password": PASSWORD}, base=base)["token"]


def watch(page: Page, errors: list[str]) -> None:
    page.on("pageerror", lambda e: errors.append(f"{page.url}: {e}"))
    page.on("console", lambda m: errors.append(f"{page.url}: {m.text}") if m.type == "error" else None)


def check_pages(page: Page, label: str, errors: list[str]) -> None:
    for path in PAGES:
        page.goto(BASE + path)
        page.wait_for_load_state("networkidle")
        if not page.locator("main h1, main h2").first.is_visible():
            errors.append(f"{label} {path}: keine Überschrift sichtbar")
        print(f"  {label:7} {path}")


def toggle_device(page: Page, errors: list[str]) -> None:
    """Schaltet das erste bedienbare Gerät um (beim Ausschalten ggf. mit Rückfrage) und prüft den neuen Zustand."""
    page.goto(BASE + "/steuerung")
    first = page.locator("button[role=switch]:not([disabled])").first
    first.wait_for()
    name = first.get_attribute("aria-label")
    before = first.get_attribute("aria-checked")
    first.click()
    confirm = page.locator(".confirm .danger")
    if confirm.count():
        confirm.first.click()
    sw = page.locator(f"button[role=switch][aria-label={json.dumps(name)}]")
    want = "false" if before == "true" else "true"
    try:
        sw.and_(page.locator(f"[aria-checked={want}]")).wait_for(timeout=10_000)
        print(f"  Gerät „{name}“ geschaltet: {before} -> {want}")
    except Exception:
        errors.append(f"Steuerung: Gerät „{name}“ ließ sich nicht schalten")


def stock_profile(page: Page, label: str, errors: list[str]) -> None:
    """Bestand: Wert des Besatzes in der Übersicht, Steckbrief mit Abgleich auf der Detailseite (Demo-Art „Skalar“)."""
    page.goto(BASE + "/tagebuch/bestand")
    try:
        page.locator(".worth").wait_for(timeout=10_000)
        page.locator(".tile", has_text="Skalar").first.click()
        card = page.locator("app-stock-profile")
        card.wait_for(timeout=10_000)
        page.locator("app-stock-profile .fit").first.wait_for(timeout=10_000)
        text = card.inner_text()
        for want in ("Steckbrief", "Temperatur", "Ernährung", "Lebenserwartung"):
            if want not in text:
                errors.append(f"{label} Bestand: „{want}“ fehlt im Steckbrief")
        print(f"  {label:7} Bestand: Wert des Besatzes, Steckbrief „Skalar“")
    except Exception as e:  # noqa: BLE001
        errors.append(f"{label} Bestand: Wert oder Steckbrief fehlt ({e})")


def water_change_markers(page: Page, tok: str, errors: list[str]) -> None:
    """Temperaturverlauf (7 Tage): Demo-Wasserwechsel von gestern als Linie und Modus-Band, Knopf blendet beides aus;
    der Wechsel lässt sich auf der Wasserwechsel-Seite hervorheben."""
    import time

    now = int(time.time() * 1000)
    changes = api(f"/api/water/markers?start={now - 3 * 86_400_000}&end={now}", token=tok)["changes"]
    page.goto(BASE + "/verlauf")
    page.locator(".chips button", has_text="7 Tage").click()
    legend = page.locator(".legend", has_text="1 Wasserwechsel")
    band = page.locator(".legend", has_text="Wasserwechsel-Modus")
    try:
        legend.wait_for(timeout=10_000)
        band.wait_for(timeout=10_000)
        btn = page.locator("app-marker-toggle button", has_text="Wasserwechsel")
        btn.click()
        legend.wait_for(state="detached", timeout=5_000)
        if btn.get_attribute("aria-pressed") != "false" or band.count():
            errors.append("Verlauf: Knopf „Wasserwechsel“ blendet nicht aus")
        btn.click()
        legend.wait_for(timeout=5_000)
        print("  Verlauf: Wasserwechsel-Linie und Modus-Band, Knopf blendet aus und ein")
    except Exception as e:  # noqa: BLE001
        errors.append(f"Verlauf: Wasserwechsel fehlen im Diagramm ({e})")
    if len(changes) != 1:
        errors.append(f"Demo: genau ein Wasserwechsel in den letzten 3 Tagen erwartet, gefunden {len(changes)}")
        return
    page.goto(BASE + f"/wasser/wechsel?eintrag={changes[0]['id']}")
    try:
        page.locator(f"li.hl#wechsel-{changes[0]['id']}").wait_for(timeout=10_000)
        print("  Wasserwechsel-Seite: Eintrag aus dem Diagramm hervorgehoben")
    except Exception:  # noqa: BLE001
        errors.append("Wasserwechsel-Seite: Eintrag aus dem Diagramm nicht hervorgehoben")


def alarm_markers(page: Page, errors: list[str]) -> None:
    """Temperaturverlauf (7 Tage): Demo-Alarm (Heizstab nachts ausgefallen) und Störungen (ioBroker weg,
    Sensorausfall) als Band, der Knopf „Alarme“ blendet alles aus und wieder ein."""
    page.goto(BASE + "/verlauf")
    page.locator(".chips button", has_text="7 Tage").click()
    alarm = page.locator(".legend", has_text="1 Alarm")
    fault = page.locator(".legend", has_text="2 Störungen")
    try:
        alarm.wait_for(timeout=10_000)
        fault.wait_for(timeout=10_000)
        btn = page.locator("app-marker-toggle button", has_text="Alarme")
        btn.click()
        alarm.wait_for(state="detached", timeout=5_000)
        if btn.get_attribute("aria-pressed") != "false" or fault.count():
            errors.append("Verlauf: Knopf „Alarme“ blendet nicht aus")
        btn.click()
        alarm.wait_for(timeout=5_000)
        print("  Verlauf: Alarm- und Störungsband, Knopf blendet aus und ein")
    except Exception as e:  # noqa: BLE001
        errors.append(f"Verlauf: Alarme fehlen im Diagramm ({e})")


def sensor_outage(page: Page, tok: str, errors: list[str]) -> None:
    """Einstellungen → Temperatur: „Überwachung testen“ meldet den Demo-Shelly, „Fühler defekt“ simuliert einen Ausfall,
    die Übersicht zeigt ihn in der Temperaturkachel und der Heizungskarte."""
    # Demo hat keine Heizungsregelung: Heizstab dafür wählen (toggle_device hat ihn von Hand geschaltet → fortsetzen)
    heating = {**api("/api/settings", token=tok)["sections"]["heating"], "device": "heater"}
    req = urllib.request.Request(BASE + "/api/settings/heating", data=json.dumps({"value": heating}).encode(), method="PUT",
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {tok}"})
    urllib.request.urlopen(req, timeout=10).close()
    api("/api/heating/resume", {}, tok)
    page.goto(BASE + "/einstellungen")
    page.locator("section.card > button.head", has_text="Temperatur").click()
    page.locator("button.link", has_text="Überwachung testen").click()
    try:
        page.locator(".res", has_text="direkt vom Shelly").wait_for(timeout=10_000)
        page.locator("button.link", has_text="Fühler defekt").click()
        page.locator(".res", has_text="Ausfall simuliert").wait_for(timeout=10_000)
        page.goto(BASE + "/")
        page.locator(".tankcard.faulted", has_text="Temperatursensor ausgefallen").wait_for(timeout=10_000)
        page.locator(".tankcard", has_text="Fühler liefert keinen Wert").wait_for(timeout=5_000)
        page.locator("app-heating-card .state", has_text="Sensor ausgefallen").wait_for(timeout=5_000)
        print("  Sensorausfall: Test in den Einstellungen, Simulation, Anzeige in Übersicht und Heizungskarte")
    except Exception as e:  # noqa: BLE001
        errors.append(f"Sensorausfall: Anzeige fehlt ({e})")
    finally:
        api("/api/settings/simulate-sensor", {"cause": None}, tok)


def settings_collapsed(page: Page, errors: list[str]) -> None:
    """Einstellungen: alle Bereiche starten eingeklappt, ?bereich=system öffnet nur „System“."""
    page.goto(BASE + "/einstellungen")
    page.wait_for_load_state("networkidle")
    heads = page.locator("section.card > button.head")
    if not heads.count():
        errors.append("Einstellungen: keine Bereiche gefunden")
        return
    if page.locator('section.card > button.head[aria-expanded="true"]').count():
        errors.append("Einstellungen: ein Bereich ist beim Öffnen schon aufgeklappt")
    page.goto(BASE + "/einstellungen?bereich=system")
    page.wait_for_load_state("networkidle")
    opened = page.locator('section.card > button.head[aria-expanded="true"]')
    if opened.count() != 1 or "System" not in opened.first.inner_text():
        errors.append("Einstellungen: ?bereich=system öffnet nicht „System“")
    print(f"  Einstellungen: {heads.count()} Bereiche eingeklappt, ?bereich=system öffnet „System“")


def pump_settings(page: Page, errors: list[str]) -> None:
    """Einstellungen > Pumpe: Ansteuerung auf SmartDrift-Adapter umstellen zeigt die Instanz, „Adapter prüfen“ antwortet
    (nur ansehen, nicht speichern)."""
    page.goto(BASE + "/einstellungen")
    page.wait_for_load_state("networkidle")
    page.locator("section.card > button.head", has_text="Pumpe").click()
    page.locator('select[name="pif"]').select_option("smartdrift")
    inst = page.locator('input[name="psi"]')
    if not inst.is_visible() or inst.input_value() != "aquamedic-smartdrift.0" or page.locator('input[name="ps"]').count():
        errors.append("Einstellungen Pumpe: Feld für die Adapter-Instanz fehlt oder 0–10-V-Datenpunkt bleibt sichtbar")
    page.locator("button.link", has_text="Adapter prüfen").click()
    res = page.locator(".testrow .res", has_text="Demo")
    try:
        res.wait_for(timeout=5000)
    except Exception:  # noqa: BLE001
        errors.append("Einstellungen Pumpe: „Adapter prüfen“ zeigt kein Ergebnis")
    print("  Einstellungen Pumpe: SmartDrift-Adapter wählbar, „Adapter prüfen“ antwortet")


def smartdrift_dashboard(page: Page, base: str, errors: list[str]) -> None:
    """Übersicht mit SmartDrift-Pumpe: verbunden keine Meldung; meldet der Server die Pumpe als nicht verbunden, steht
    oben die rote Meldung mit Link zur Steuerung und verschwindet wieder, sobald sie verbunden ist. Die Demo-Pumpe ist
    immer verbunden, deshalb ändert der Browser die Antwort von /api/controls ab."""
    offline = {"on": False}

    def fake(route) -> None:
        resp = route.fetch()
        data = resp.json()
        if offline["on"] and (data.get("pump") or {}).get("device"):
            data["pump"]["device"]["connected"] = False
        route.fulfill(response=resp, json=data)

    page.route("**/api/controls", fake)
    try:
        page.goto(base + "/")
        page.locator("app-device-list").wait_for(timeout=10_000)
        alert = page.locator("p.alert.pump")
        if alert.count():
            errors.append("Übersicht SmartDrift: Pumpen-Meldung, obwohl die Pumpe verbunden ist")
        offline["on"] = True
        alert.wait_for(timeout=12_000)  # nächste Abfrage spätestens nach 5 s
        text = alert.inner_text()
        if "SmartDrift 7.1 nicht verbunden (SmartDrift-Adapter aquamedic-smartdrift.0)" not in text:
            errors.append(f"Übersicht SmartDrift: Meldung „nicht verbunden“ falsch: {text!r}")
        alert.locator("a", has_text="Zur Steuerung").click()
        page.wait_for_url(re.compile(r"/steuerung$"), timeout=10_000)
        page.locator("section.card.pump p.note.alarm", has_text="Pumpe nicht verbunden").wait_for(timeout=10_000)
        offline["on"] = False
        page.goto(base + "/")
        page.locator("app-device-list").wait_for(timeout=10_000)
        alert.wait_for(state="detached", timeout=12_000)
        print("  Übersicht SmartDrift: Meldung „nicht verbunden“ erscheint mit Link zur Steuerung und verschwindet wieder")
    except Exception as e:  # noqa: BLE001
        errors.append(f"Übersicht SmartDrift: {e}")
    finally:
        page.unroute("**/api/controls")


def smartdrift_control(browser, base: str, errors: list[str]) -> None:  # noqa: ANN001
    """Steuerung mit SmartDrift-Pumpe (zweite Demo): Meldung auf der Übersicht (siehe smartdrift_dashboard), Modus Sine
    wählen, Frequenz per Kurzwahl, Spülen starten (Restzeit, Bedienung gesperrt) und beenden (Modus von vorher wieder
    da), Eintrag im Schaltprotokoll."""
    tok = token(base)
    ctx = browser.new_context(locale="de-DE", viewport={"width": 1280, "height": 900})
    ctx.add_init_script(f"localStorage.setItem('aquarium.token', {json.dumps(tok)})")
    page = ctx.new_page()
    watch(page, errors)
    smartdrift_dashboard(page, base, errors)
    try:
        page.goto(base + "/steuerung")
        card = page.locator("section.card.pump")
        card.wait_for()
        card.locator(".seg button", has_text="Sine").click()
        card.locator('.seg button.on[aria-pressed="true"]', has_text="Sine").wait_for(timeout=10_000)
        card.locator(".presets button", has_text="25 %").last.click()
        page.wait_for_function("() => [...document.querySelectorAll('section.card.pump .num')].some(e => e.textContent.trim() === '25')", timeout=10_000)
        card.locator("button", has_text="Spülen starten").click()
        card.locator("button", has_text="Spülen beenden").wait_for(timeout=10_000)
        text = card.inner_text()
        if "Spülen läuft" not in text or "Danach wieder Sine" not in text or not re.search(r"\d{1,2}:\d{2}\s*min", text):
            errors.append("Steuerung SmartDrift: Spülen zeigt Hinweis, Restzeit oder Werte danach nicht")
        if not card.locator(".seg button").first.is_disabled():
            errors.append("Steuerung SmartDrift: Modus während des Spülens nicht gesperrt")
        card.locator("button", has_text="Spülen beenden").click()
        card.locator("button", has_text="Spülen starten").wait_for(timeout=15_000)
        card.locator('.seg button.on', has_text="Sine").wait_for(timeout=10_000)
        page.goto(base + "/protokoll")
        page.locator("text=Spülen").first.wait_for(timeout=10_000)
        print("  Steuerung SmartDrift: Modus Sine, Frequenz 25 %, Spülen gestartet und beendet, im Protokoll")
    except Exception as e:  # noqa: BLE001
        errors.append(f"Steuerung SmartDrift: {e}")
    try:
        smartdrift_device_schedule(page, base, errors)
    finally:
        ctx.close()


def smartdrift_device_schedule(page: Page, base: str, errors: list[str]) -> None:
    """Zeitplan der Pumpe (2.31.0, zweite Demo): auf „Pumpe“ umschalten, Plan im Editor ändern und in die Pumpe
    schreiben, in der Steuerung von Hand übersteuern und mit „Zurück zum Zeitplan“ zurück, Eintrag im Protokoll,
    am Ende wieder auf „App“."""
    try:
        page.goto(base + "/zeitplaene")
        dev = page.locator("app-pump-device-schedule")
        page.locator(".seg button", has_text="Pumpe").first.click()
        page.locator('.seg button.on[aria-pressed="true"]', has_text="Pumpe").wait_for(timeout=10_000)
        dev.locator("ul.steps").wait_for(timeout=10_000)
        if "In der Pumpe: 7 von 48" not in dev.inner_text():
            errors.append("Zeitplan der Pumpe: Anzahl der Einträge fehlt")
        dev.locator("button", has_text="Bearbeiten").click()
        dev.locator(".stp").first.locator('input[type="number"]').first.fill("65")  # Strömung des ersten Schritts
        dev.locator("p.ok", has_text="Wird zu 7 Einträgen").wait_for(timeout=10_000)
        dev.locator("button", has_text="In die Pumpe schreiben").click()
        dev.locator("ul.steps li", has_text="65 % · Frequenz 40 %").wait_for(timeout=15_000)
        page.goto(base + "/steuerung")
        card = page.locator("section.card.pump")
        card.locator("text=Zeitplan der Pumpe:").wait_for(timeout=10_000)
        card.locator(".presets button", has_text="50 %").first.click()
        card.locator("text=Manuell übersteuert bis").wait_for(timeout=10_000)
        card.locator("button", has_text="Zurück zum Zeitplan").click()
        card.locator("text=Manuell übersteuert bis").wait_for(state="detached", timeout=10_000)
        page.goto(base + "/protokoll")
        page.locator("text=Zeitplan der Pumpe").first.wait_for(timeout=10_000)
        page.goto(base + "/zeitplaene")
        page.locator(".seg button", has_text="App").first.click()
        page.locator('.seg button.on[aria-pressed="true"]', has_text="App").wait_for(timeout=10_000)
        print("  Zeitplan der Pumpe: umgeschaltet, geschrieben, übersteuert und zurück, im Protokoll")
    except Exception as e:  # noqa: BLE001
        errors.append(f"Zeitplan der Pumpe: {e}")


def whatsapp_settings(page: Page, errors: list[str]) -> None:
    """Einstellungen > Benachrichtigungen: WhatsApp einschalten zeigt Felder und die Spalte WhatsApp, „Verbindung prüfen
    & Testnachricht“ läuft gegen das simulierte OpenWA der Demo durch (nur ansehen, nicht speichern)."""
    page.goto(BASE + "/einstellungen")
    page.wait_for_load_state("networkidle")
    page.locator("section.card > button.head", has_text="Benachrichtigungen").click()
    page.locator('input[name="waOn"]').check()
    try:
        page.locator('input[name="waUrl"]').wait_for(timeout=5000)
        page.locator('input[name="w_temperature"]').wait_for(timeout=5000)
    except Exception:  # noqa: BLE001
        errors.append("Einstellungen WhatsApp: Felder oder Spalte WhatsApp fehlen nach dem Einschalten")
        return
    if "Telefonnummer +491711234567" not in page.locator("section.card").filter(has_text="WhatsApp (OpenWA)").inner_text():
        errors.append("Einstellungen WhatsApp: Vorschau des Empfängers fehlt")
    page.locator("button.btn", has_text="Verbindung prüfen").click()
    try:
        page.locator(".steps li", has_text="Testnachricht von OpenWA angenommen").wait_for(timeout=8000)
    except Exception:  # noqa: BLE001
        errors.append("Einstellungen WhatsApp: Testnachricht läuft nicht durch")
    print("  Einstellungen WhatsApp: Felder, Spalte WhatsApp, Testnachricht über simuliertes OpenWA")


def labcom_values(page: Page, errors: list[str]) -> None:
    """Einstellungen > Wasserwerte aus LabCom gegen die simulierte Cloud der Demo: einschalten, Messstellen laden,
    speichern; danach stehen Wert, Herkunft und Grenzwerte aus LabCom auf der Seite Wasserwerte."""
    try:
        page.goto(BASE + "/einstellungen")
        page.wait_for_load_state("networkidle")
        page.locator("section.card > button.head", has_text="Wasserwerte aus LabCom").click()
        page.locator('input[name="labOn"]').check()
        page.locator("button", has_text="Messstellen laden").click()
        page.locator(".res", has_text="Messstellen gefunden: 2").wait_for(timeout=8000)
        page.locator(".map li", has_text="171 mg/l CaCO3 = 9,6 °dH").wait_for(timeout=5000)
        page.locator('select[name="lab_nitrit"]').select_option("PL Nitrite")
        page.locator('input[name="labz_nitrit"]').check()
        if page.locator('input[name="labz_ph"]').count():
            errors.append("LabCom: „UnderRange als 0“ wird beim pH-Wert angeboten")
        page.locator('input[name="labs_kh"]').fill("2")
        page.locator(".map li", has_text="aus 9,6 werden 19,2 °dH").wait_for(timeout=5000)
        page.locator("app-labcom-settings button", has_text="Speichern").click()
        page.locator("app-labcom-settings .okbox", has_text="Gespeichert").wait_for(timeout=10_000)
        page.goto(BASE + "/wasser")
        page.locator("p.lab", has_text="LabCom (Aquarium Wohnzimmer): zuletzt abgerufen").wait_for(timeout=8000)
        ph = page.locator("button.tile", has_text="pH").first.inner_text()
        if "8,14" not in ph or "LabCom" not in ph or "7,90–8,50" not in ph:
            errors.append(f"LabCom: Kachel pH zeigt nicht Wert, Herkunft und Grenzwerte aus LabCom: {ph!r}")
        page.locator("button.tile", has_text="Nitrit").locator("text=LabCom, unter dem Messbereich").wait_for(timeout=5000)
        hint = page.locator("button.tile", has_text="Phosphat").locator("text=über dem Messbereich")
        hint.wait_for(timeout=5000)
        page.locator("button", has_text="Werte eintragen").click()
        page.locator("form.form label", has_text="Phosphat").locator("input").fill("0,31")
        page.locator("form.form button[type=submit]").click()
        page.locator("button.tile", has_text="Phosphat").locator("text=0,31").wait_for(timeout=5000)
        if hint.count():
            errors.append("LabCom: Hinweis zum Messbereich steht noch da, obwohl ein neuerer Wert von Hand eingetragen ist")
        kh = page.locator("button.tile", has_text="KH").first.inner_text()
        if "19,2" not in kh:
            errors.append(f"LabCom: Kachel KH ohne Skalierungsfaktor 2: {kh!r}")
        page.goto(BASE + "/wasser/parameter")
        page.locator("li", has_text="LabCom: PL T-Alka × 2").wait_for(timeout=5000)
        page.locator("li", has_text="LabCom: PL pH · Grenzwerte aus LabCom").locator("button").click()
        if page.locator('input[name="max"]').input_value() != "8,6":
            errors.append("LabCom: Im Formular stehen nicht die eigenen Grenzwerte")
        page.locator("p", has_text="Zurzeit gelten die Grenzwerte aus LabCom").wait_for(timeout=5000)
        print("  LabCom: eingerichtet, Werte übernommen, Grenzwerte aus LabCom, eigene bleiben bearbeitbar, UnderRange als 0, Hinweis nach Eingabe von Hand weg")
    except Exception as e:  # noqa: BLE001
        errors.append(f"LabCom: {e}")


def guest_hints(browser, tok: str, errors: list[str]) -> None:  # noqa: ANN001
    """Gastzugang an: Ohne Anmeldung steht oben „Nicht angemeldet“ und an Stelle der Knöpfe „Nur ansehen“; ein nicht
    mehr gültiges Token führt zur Anmeldeseite mit Hinweis, statt still als Gast weiterzumachen (2.30.1)."""
    api("/api/users/guest-access", {"enabled": True}, tok, method="PUT")
    try:
        ctx = browser.new_context(locale="de-DE", viewport={"width": 1280, "height": 800})
        page = ctx.new_page()
        watch(page, errors)
        page.goto(BASE + "/steuerung")
        page.wait_for_load_state("networkidle")
        banner = page.locator("main p.guest")
        if not banner.is_visible() or "Nicht angemeldet" not in banner.inner_text():
            errors.append("Gast: Hinweis „Nicht angemeldet“ oben fehlt")
        if page.locator("app-view-only p").count() == 0:
            errors.append("Gast: kein „Nur ansehen“ an Stelle der Knöpfe")
        if page.get_by_role("button", name="Urlaub eintragen").count():
            errors.append("Gast: Knopf „Urlaub eintragen“ sichtbar")
        ctx.close()

        ctx = browser.new_context(locale="de-DE", viewport={"width": 1280, "height": 800})
        ctx.add_init_script("localStorage.setItem('aquarium.token', 'abc.1.ungueltig')")
        page = ctx.new_page()
        page.goto(BASE + "/steuerung")
        page.wait_for_url(re.compile(r"/login$"), timeout=10_000)
        if not page.get_by_text("gilt nicht mehr").is_visible():
            errors.append("Ungültiges Token: Anmeldeseite ohne Hinweis")
        if not page.get_by_role("link", name="Ohne Anmeldung ansehen").is_visible():
            errors.append("Ungültiges Token: „Ohne Anmeldung ansehen“ fehlt")
        ctx.close()
        print("  Gast: Hinweis oben und in den Karten, ungültige Anmeldung → Anmeldeseite")
    except Exception as e:  # noqa: BLE001
        errors.append(f"Gast: {e}")
    finally:
        api("/api/users/guest-access", {"enabled": False}, tok, method="PUT")


def mobile_menu(page: Page, errors: list[str]) -> None:
    page.goto(BASE + "/")
    page.locator(".morebtn").click()
    page.locator('#more-menu a[href="/einstellungen"]').click()
    page.wait_for_url(BASE + "/einstellungen")
    if page.locator("#more-menu").count():
        errors.append("Handy-Menü: „Mehr“ schließt nach dem Seitenwechsel nicht")
    print("  Handy-Menü „Mehr“ -> Einstellungen")


def main() -> int:
    tok = token()
    errors: list[str] = []
    with sync_playwright() as pw:
        exe = os.environ.get("E2E_CHROMIUM") or None
        browser = pw.chromium.launch(executable_path=exe)
        for label, opts in (("Desktop", {"viewport": {"width": 1280, "height": 800}}),
                            ("Handy", {"viewport": {"width": 390, "height": 780}, "is_mobile": True, "has_touch": True})):
            ctx = browser.new_context(locale="de-DE", **opts)
            ctx.add_init_script(f"localStorage.setItem('aquarium.token', {json.dumps(tok)})")
            page = ctx.new_page()
            watch(page, errors)
            check_pages(page, label, errors)
            stock_profile(page, label, errors)
            if label == "Desktop":
                toggle_device(page, errors)
                water_change_markers(page, tok, errors)
                alarm_markers(page, errors)
                settings_collapsed(page, errors)
                pump_settings(page, errors)
                whatsapp_settings(page, errors)
                sensor_outage(page, tok, errors)
                labcom_values(page, errors)
            else:
                mobile_menu(page, errors)
            ctx.close()
        guest_hints(browser, tok, errors)
        if os.environ.get("E2E_SMARTDRIFT"):
            smartdrift_control(browser, os.environ["E2E_SMARTDRIFT"].rstrip("/"), errors)
        browser.close()
    if errors:
        print("\nFEHLER:")
        for e in errors:
            print("  " + e)
        return 1
    print(f"\nKlicktest bestanden: {len(PAGES)} Seiten je Desktop und Handy, Bestand, Gerät geschaltet, Wasserwechsel und Alarme im Verlauf, Einstellungen eingeklappt, Pumpe SmartDrift (Einstellungen, Modus, Frequenz, Spülen, Meldung auf der Übersicht, eigener Zeitplan), WhatsApp, Wasserwerte aus LabCom, Sensorausfall, Gast-Hinweise, Handy-Menü.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
