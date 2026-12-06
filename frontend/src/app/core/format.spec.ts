import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DAY, ago, crossText, deviceName, parseNum, remText, targetText, trendLabel, trendRate } from './format';
import { WaterTrend } from './api';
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

describe('Trendtexte', () => {
  const now = new Date('2026-06-15T12:00:00Z').getTime();
  const initial = lang();
  const tr = (o: Partial<WaterTrend>): WaterTrend => ({ direction: 'up', rating: 'bad', per_week: 2, n: 4, since: now - 21 * DAY,
    line: [[now - 21 * DAY, 10], [now, 16]], cross: null, ...o });
  const nitrat = { decimals: 0, unit: 'mg/l' };

  beforeEach(() => { lang.set('de'); vi.useFakeTimers(); vi.setSystemTime(now); });
  afterEach(() => { vi.useRealTimers(); lang.set(initial); });

  it('Richtung und Rate', () => {
    expect(trendLabel(tr({}))).toBe('steigend');
    expect(trendLabel(tr({ direction: 'stable' }))).toBe('stabil');
    expect(trendRate(tr({}), nitrat)).toBe('+2 mg/l pro Woche');
    expect(trendRate(tr({ direction: 'down', per_week: -0.04 }), { decimals: 2, unit: '' })).toBe('−0,04 pro Woche');
    expect(trendRate(tr({ per_week: 0.3 }), nitrat)).toBe('+0,3 mg/l pro Woche');  // sonst stünde da +0
    expect(trendRate(tr({ direction: 'stable', per_week: 0.01 }), nitrat)).toBe('');
  });

  it('Grenze erreicht', () => {
    expect(crossText(tr({}), nitrat)).toBe('');
    expect(crossText(tr({ cross: { t: now + 12.2 * DAY, bound: 20 } }), nitrat)).toBe('Erreicht 20 mg/l voraussichtlich in 13 Tagen');
    expect(crossText(tr({ cross: { t: now - DAY, bound: 20 } }), nitrat)).toBe('Hat 20 mg/l laut Trend vermutlich schon erreicht – neu messen');
  });
});

describe('deviceName', () => {
  it('erkennt Browser und System', () => {
    expect(deviceName('Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36')).toBe('Chrome · Android');
    expect(deviceName('Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1')).toBe('Safari · iOS');
    expect(deviceName('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 Edg/131.0')).toBe('Edge · Windows');
    expect(deviceName('Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0')).toBe('Firefox · Linux');
  });

  it('fällt auf den Rohtext bzw. „unbekannt“ zurück', () => {
    expect(deviceName('curl/8.5.0')).toBe('curl/8.5.0');
    expect(deviceName('')).toBe(lang() === 'en' ? 'Unknown device' : 'Unbekanntes Gerät');
  });
});
