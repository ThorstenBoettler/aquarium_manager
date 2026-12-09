"""Klicktest im Browser gegen die laufende Demo (siehe e2e.sh): jede Seite lädt ohne Fehler, ein Gerät lässt sich
schalten, das Handy-Menü „Mehr“ funktioniert, der Bestand zeigt Wert und Steckbrief.
Aufruf: python scripts/e2e.py http://127.0.0.1:8765"""
from __future__ import annotations

import json
import os
import sys
import urllib.request

from playwright.sync_api import Page, sync_playwright

BASE = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:8765"
PASSWORD = "e2e-passwort-123"
PAGES = ["/", "/verlauf", "/steuerung", "/szenen", "/zeitplaene", "/strom", "/strom/kosten", "/vorrat", "/tagebuch",
         "/tagebuch/bestand", "/wartung", "/protokoll", "/wasser", "/wasser/wechsel", "/wasser/parameter", "/einstellungen"]


def api(path: str, body: dict | None = None, token: str | None = None) -> dict:
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read() or b"{}")


def token() -> str:
    """Demo-Admin anmelden und das Startpasswort ändern (sonst leitet die App auf „Passwort ändern“ um)."""
    first = api("/api/auth/login", {"username": "admin", "password": "aquarium"})["token"]
    api("/api/auth/password", {"current": "aquarium", "new": PASSWORD}, first)
    return api("/api/auth/login", {"username": "admin", "password": PASSWORD})["token"]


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
            else:
                mobile_menu(page, errors)
            ctx.close()
        browser.close()
    if errors:
        print("\nFEHLER:")
        for e in errors:
            print("  " + e)
        return 1
    print(f"\nKlicktest bestanden: {len(PAGES)} Seiten je Desktop und Handy, Bestand, Gerät geschaltet, Handy-Menü.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
