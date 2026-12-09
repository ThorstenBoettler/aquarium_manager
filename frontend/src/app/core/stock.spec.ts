import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { StockList, StockSummary } from './api';
import { lang } from './i18n';
import { dayInput, dayMs, eventDelta, fit, misfitText, numInput, phRange, summaryText, tempRange, valueOf } from './stock';
import { setTempUnit, tempUnit } from './units';

type Part = Pick<StockSummary, 'count' | 'groups'> & Partial<StockSummary>;
const row = (r: Part = { count: 0, groups: 0 }): StockSummary => ({ value: null, unpriced: 0, ...r });
const list = (s: Partial<Record<keyof StockList['summary'], Part>>): StockList => ({
  groups: [],
  summary: { fish: row(s.fish), invertebrate: row(s.invertebrate), plant: row(s.plant), coral: row(s.coral), other: row(s.other) },
});
const noRange = { temp_min: null, temp_max: null, ph_min: null, ph_max: null };

const initial = lang();
const initialUnit = tempUnit();
beforeEach(() => lang.set('de'));
afterEach(() => { lang.set(initial); setTempUnit(initialUnit); });

describe('Bestand', () => {
  it('fasst den Bestand zusammen, nur Typen mit Arten', () => {
    const l = list({ fish: { count: 42, groups: 5 }, plant: { count: 12, groups: 4 } });
    expect(summaryText(l)).toBe('42 Fische, 12 Pflanzen, 9 Arten');
    expect(summaryText(l, 'fish')).toBe('42 Fische, 5 Arten');
    expect(summaryText(list({ fish: { count: 1, groups: 1 } }))).toBe('1 Fisch, 1 Art');
    expect(summaryText(list({}))).toBe('');
  });

  it('zeigt Veränderungen mit Vorzeichen', () => {
    expect(eventDelta('add', 3)).toBe('+3');
    expect(eventDelta('loss', 1)).toBe('−1');
    expect(eventDelta('count', 12)).toBe('= 12');
  });

  it('rechnet Datumsfelder um: heute = jetzt, sonst Mittag', () => {
    const now = Date.now();
    expect(Math.abs(dayMs(dayInput(now))! - now)).toBeLessThan(1000);
    const t = dayMs('2026-03-15')!;
    expect(new Date(t).getHours()).toBe(12);
    expect(dayInput(t)).toBe('2026-03-15');
    expect(dayMs('')).toBeNull();
  });

  it('rechnet den Wert des Besatzes zusammen, mit Filter nur einen Typ', () => {
    const l = list({ fish: { count: 10, groups: 2, value: 120.5, unpriced: 1 }, invertebrate: { count: 6, groups: 1, value: 18 },
      plant: { count: 3, groups: 1, unpriced: 1 } });
    expect(valueOf(l)).toEqual({ value: 138.5, unpriced: 2 });
    expect(valueOf(l, 'plant')).toEqual({ value: null, unpriced: 1 });
    expect(valueOf(list({}))).toEqual({ value: null, unpriced: 0 });
  });

  it('gleicht Messwerte mit dem Bereich der Art ab', () => {
    expect(fit(24, 26, 25.4)).toBe('ok');
    expect(fit(24, 26, 26)).toBe('ok');
    expect(fit(24, 26, 23.9)).toBe('low');
    expect(fit(24, null, 30)).toBe('ok');
    expect(fit(null, 8.5, 8.6)).toBe('high');
    expect(fit(null, null, 25)).toBeNull();
    expect(fit(24, 26, null)).toBeNull();
  });

  it('zeigt Bereiche in der gewählten Einheit', () => {
    setTempUnit('C');
    expect(tempRange({ ...noRange, temp_min: 24, temp_max: 26 })).toBe('24–26 °C');
    expect(tempRange({ ...noRange, temp_min: 24.5 })).toBe('ab 24,5 °C');
    expect(tempRange(noRange)).toBe('');
    setTempUnit('F');
    expect(tempRange({ ...noRange, temp_min: 24, temp_max: 26 })).toBe('75,2–78,8 °F');
    expect(phRange({ ...noRange, ph_min: 7.5, ph_max: 8.5 })).toBe('pH 7,5–8,5');
    expect(phRange({ ...noRange, ph_max: 7 })).toBe('pH bis 7');
    expect(numInput(1234.5, 2)).toBe('1234,5');
    expect(numInput(null, 2)).toBe('');
    expect(numInput(14.9, 2, true)).toBe('14,90');
  });

  it('nennt, was nicht zum Becken passt', () => {
    const g = { temp_min: 24, temp_max: 26, ph_min: 7.5, ph_max: 8.5 };
    expect(misfitText(g, { temp: { t: 0, v: 27.1 }, ph: { t: 0, v: 7.2 } })).toBe('Temperatur zu hoch · pH zu niedrig');
    expect(misfitText(g, { temp: { t: 0, v: 25 }, ph: null })).toBe('');
    expect(misfitText(g, null)).toBe('');
  });
});
