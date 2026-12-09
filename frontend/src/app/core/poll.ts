import { DestroyRef } from '@angular/core';
import { Observable, Subscription } from 'rxjs';

export interface Poller {
  /** Sofort neu laden (läuft schon eine Anfrage, danach); der Takt beginnt von vorn. */
  refresh(): void;
}

/**
 * Lädt `request` sofort und danach wiederholt, solange die Seite sichtbar ist.
 *
 * - Die nächste Anfrage startet erst `ms` nach dem Ende der vorigen: Antwortet der Server (bzw. ioBroker) langsam,
 *   stapeln sich keine Anfragen.
 * - Ist der Tab bzw. die App im Hintergrund, ruht die Abfrage. Beim Zurückkommen wird sofort geladen, wenn der
 *   letzte Stand älter als `ms` ist, sonst zum fälligen Zeitpunkt.
 * - Fehler beendet nur diese eine Anfrage; die Auswertung (Fehlermeldung anzeigen …) gehört in `request` (tap).
 */
export function poll(destroyRef: DestroyRef, ms: number, request: () => Observable<unknown>, doc: Document = document): Poller {
  let sub: Subscription | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let lastDone = 0;
  let again = false;  // refresh() während einer laufenden Anfrage
  let stopped = false;

  const hidden = () => doc.visibilityState === 'hidden';
  const clear = () => { if (timer !== undefined) { clearTimeout(timer); timer = undefined; } };
  const schedule = (delay: number) => {
    clear();
    if (!stopped && !hidden()) timer = setTimeout(run, Math.max(0, delay));
  };
  const finish = (s: Subscription) => {
    if (sub !== s) return;
    sub = null;
    lastDone = Date.now();
    if (again) { again = false; queueMicrotask(run); } else schedule(ms);
  };
  function run() {
    clear();
    if (stopped) return;
    if (sub) { again = true; return; }
    const s = new Subscription();
    sub = s;
    s.add(request().subscribe({ error: () => finish(s), complete: () => finish(s) }));
  }
  const onVisibility = () => {
    if (hidden()) { clear(); return; }
    if (sub) return;  // läuft noch, danach geht es im Takt weiter
    schedule(lastDone + ms - Date.now());
  };

  doc.addEventListener('visibilitychange', onVisibility);
  destroyRef.onDestroy(() => {
    stopped = true;
    clear();
    sub?.unsubscribe();
    doc.removeEventListener('visibilitychange', onVisibility);
  });
  if (!hidden()) run();
  return { refresh: () => run() };
}
