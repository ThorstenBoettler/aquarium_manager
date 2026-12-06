import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { lang } from './i18n';
import { rangeText, supplyStatus } from './supplies';

const initial = lang();
beforeEach(() => lang.set('de'));
afterEach(() => lang.set(initial));

const base = { quantity: 40, unit: 'g', days_left: 5.7, state: 'low' as const, expiry: null, enabled: true };

describe('supplyStatus', () => {
  it('meldet knappen Vorrat mit Reichweite', () => {
    const s = supplyStatus(base);
    expect(s.level).toBe('warn');
    expect(s.badge).toBe('Nachkaufen');
    expect(s.text).toBe('Noch 40 g, reicht etwa 5 Tage');
  });

  it('leer und abgelaufen ist Alarm', () => {
    const s = supplyStatus({ ...base, quantity: 0, state: 'empty', expiry: 'expired' });
    expect(s.level).toBe('alarm');
    expect(s.badge).toBe('Leer');
    expect(s.text).toBe('Aufgebraucht, Haltbarkeit abgelaufen');
  });

  it('läuft bald ab bei sonst ausreichendem Bestand', () => {
    const s = supplyStatus({ ...base, state: 'ok', expiry: 'soon' });
    expect(s).toEqual({ level: 'warn', badge: 'Läuft ab', text: 'Läuft bald ab' });
  });

  it('nicht in Gebrauch: kein Hinweis', () => {
    expect(supplyStatus({ ...base, enabled: false }).badge).toBe('');
  });
});

describe('rangeText', () => {
  const x = { quantity: 100, days_left: 19.4, rate_per_day: 5, mode: 'dose' as const, enabled: true };
  it('Tage, Jahr, unbekannt', () => {
    expect(rangeText(x)).toBe('reicht etwa 19 Tage');
    expect(rangeText({ ...x, days_left: 1.2 })).toBe('reicht etwa 1 Tag');
    expect(rangeText({ ...x, days_left: 500 })).toBe('reicht über ein Jahr');
    expect(rangeText({ ...x, days_left: null, mode: 'manual' })).toBe('Reichweite: Verbrauch eintragen');
    expect(rangeText({ ...x, quantity: 0 })).toBe('Aufgebraucht');
  });
});
