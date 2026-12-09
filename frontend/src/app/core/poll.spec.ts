import { DestroyRef } from '@angular/core';
import { Subject, of, throwError } from 'rxjs';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { poll } from './poll';

/** Minimaler Ersatz für document (Sichtbarkeit) und DestroyRef. */
function fakeDoc() {
  const listeners = new Set<() => void>();
  const doc = {
    visibilityState: 'visible' as DocumentVisibilityState,
    addEventListener: (_: string, fn: () => void) => listeners.add(fn),
    removeEventListener: (_: string, fn: () => void) => listeners.delete(fn),
  };
  const set = (v: DocumentVisibilityState) => { doc.visibilityState = v; listeners.forEach((fn) => fn()); };
  return { doc: doc as unknown as Document, set, listeners };
}
function fakeDestroy() {
  const fns: (() => void)[] = [];
  return { ref: { onDestroy: (fn: () => void) => { fns.push(fn); return () => undefined; } } as unknown as DestroyRef, destroy: () => fns.forEach((f) => f()) };
}

describe('poll', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('lädt sofort und danach im Takt', () => {
    const { doc } = fakeDoc();
    const d = fakeDestroy();
    const req = vi.fn(() => of(1));
    poll(d.ref, 5000, req, doc);
    expect(req).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(4999);
    expect(req).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(1);
    expect(req).toHaveBeenCalledTimes(2);
    d.destroy();
    vi.advanceTimersByTime(60_000);
    expect(req).toHaveBeenCalledTimes(2);
  });

  it('stapelt keine Anfragen, solange die vorige läuft', () => {
    const { doc } = fakeDoc();
    const d = fakeDestroy();
    const pending: Subject<number>[] = [];
    const req = vi.fn(() => { const s = new Subject<number>(); pending.push(s); return s; });
    poll(d.ref, 5000, req, doc);
    vi.advanceTimersByTime(30_000);  // erste Anfrage hängt
    expect(req).toHaveBeenCalledTimes(1);
    pending[0].next(1); pending[0].complete();
    vi.advanceTimersByTime(5000);
    expect(req).toHaveBeenCalledTimes(2);
    d.destroy();
    expect(pending[1].observed).toBe(false);  // laufende Anfrage wird beim Verlassen abgebrochen
  });

  it('macht nach einem Fehler weiter', () => {
    const { doc } = fakeDoc();
    const d = fakeDestroy();
    const req = vi.fn(() => throwError(() => new Error('weg')));
    poll(d.ref, 1000, req, doc);
    vi.advanceTimersByTime(1000);
    expect(req).toHaveBeenCalledTimes(2);
    d.destroy();
  });

  it('ruht im Hintergrund und lädt beim Zurückkommen, wenn der Stand veraltet ist', () => {
    const { doc, set, listeners } = fakeDoc();
    const d = fakeDestroy();
    const req = vi.fn(() => of(1));
    poll(d.ref, 5000, req, doc);
    set('hidden');
    vi.advanceTimersByTime(60_000);
    expect(req).toHaveBeenCalledTimes(1);
    set('visible');
    expect(req).toHaveBeenCalledTimes(1);  // fällig, startet im nächsten Timer-Tick
    vi.advanceTimersByTime(0);
    expect(req).toHaveBeenCalledTimes(2);
    // kurz weg und gleich zurück: nicht sofort, sondern zum fälligen Zeitpunkt
    vi.advanceTimersByTime(1000);
    set('hidden'); set('visible');
    vi.advanceTimersByTime(3999);
    expect(req).toHaveBeenCalledTimes(2);
    vi.advanceTimersByTime(1);
    expect(req).toHaveBeenCalledTimes(3);
    d.destroy();
    expect(listeners.size).toBe(0);
  });

  it('startet im Hintergrund erst beim Sichtbarwerden', () => {
    const { doc, set } = fakeDoc();
    set('hidden');
    const d = fakeDestroy();
    const req = vi.fn(() => of(1));
    poll(d.ref, 5000, req, doc);
    vi.advanceTimersByTime(10_000);
    expect(req).not.toHaveBeenCalled();
    set('visible');
    vi.advanceTimersByTime(0);
    expect(req).toHaveBeenCalledTimes(1);
    d.destroy();
  });

  it('refresh lädt sofort bzw. direkt nach der laufenden Anfrage', async () => {
    const { doc } = fakeDoc();
    const d = fakeDestroy();
    const pending: Subject<number>[] = [];
    const req = vi.fn(() => { const s = new Subject<number>(); pending.push(s); return s; });
    const p = poll(d.ref, 5000, req, doc);
    p.refresh();
    expect(req).toHaveBeenCalledTimes(1);
    pending[0].complete();
    await Promise.resolve();
    expect(req).toHaveBeenCalledTimes(2);
    d.destroy();
  });
});
