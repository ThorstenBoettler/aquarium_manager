import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { StockList } from './api';
import { lang } from './i18n';
import { dayInput, dayMs, eventDelta, summaryText } from './stock';

const list = (s: Partial<StockList['summary']>): StockList => ({
  groups: [],
  summary: { fish: { count: 0, groups: 0 }, invertebrate: { count: 0, groups: 0 }, plant: { count: 0, groups: 0 },
    coral: { count: 0, groups: 0 }, other: { count: 0, groups: 0 }, ...s },
});

const initial = lang();
beforeEach(() => lang.set('de'));
afterEach(() => lang.set(initial));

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
});
