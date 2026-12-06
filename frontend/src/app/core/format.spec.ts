import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DAY, ago, parseNum, remText, targetText } from './format';
import { lang } from './i18n';

describe('parseNum', () => {
  it('akzeptiert Komma und Punkt', () => {
    expect(parseNum('3,5')).toBe(3.5);
    expect(parseNum('3.5')).toBe(3.5);
    expect(parseNum(' 7 ')).toBe(7);
    expect(parseNum(0)).toBe(0);
  });

  it('liefert null für leere oder ungültige Eingaben', () => {
    expect(parseNum('')).toBeNull();
    expect(parseNum('   ')).toBeNull();
    expect(parseNum('abc')).toBeNull();
    expect(parseNum(null)).toBeNull();
    expect(parseNum(undefined)).toBeNull();
    expect(parseNum('Infinity')).toBeNull();
  });
});

describe('Textbausteine', () => {
  const now = new Date('2026-06-15T12:00:00Z').getTime();
  const initial = lang();

  beforeEach(() => {
    lang.set('de');
    vi.useFakeTimers();
    vi.setSystemTime(now);
  });
  afterEach(() => {
    vi.useRealTimers();
    lang.set(initial);
  });

  it('ago: heute, gestern, Tage, Wochen', () => {
    expect(ago(now - 3600_000)).toBe('heute');
    expect(ago(now - DAY)).toBe('gestern');
    expect(ago(now - 5 * DAY)).toBe('vor 5 Tagen');
    expect(ago(now - 70 * DAY)).toBe('vor 10 Wochen');
  });

  it('remText: nie, überfällig, bald, später', () => {
    expect(remText(null)).toBe('');
    expect(remText({ due: null, state: 'overdue', never: true })).toBe('Noch nie eingetragen');
    expect(remText({ due: now - 2.5 * DAY, state: 'overdue', never: false })).toBe('Seit 3 Tagen überfällig');
    expect(remText({ due: now + 0.5 * DAY, state: 'soon', never: false })).toBe('Heute oder morgen fällig');
    expect(remText({ due: now + 4 * DAY, state: 'ok', never: false })).toBe('In 4 Tagen fällig');
  });

  it('targetText: Ziel, Bereich, Obergrenze', () => {
    expect(targetText({ decimals: 1, target_value: 8.2, target_min: 7.8, target_max: 8.6 })).toBe('Ziel 8,2 (7,8–8,6)');
    expect(targetText({ decimals: 0, target_value: null, target_min: null, target_max: 20 })).toBe('Soll bis 20');
    expect(targetText({ decimals: 0, target_value: null, target_min: 5, target_max: null })).toBe('Soll ab 5');
    expect(targetText({ decimals: 2, target_value: 0, target_min: 0, target_max: 0 })).toBe('Ziel 0,00');
    expect(targetText({ decimals: 1, target_value: null, target_min: null, target_max: null })).toBe('');
  });
});
