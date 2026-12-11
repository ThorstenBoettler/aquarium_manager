import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { lang } from './i18n';
import { markTarget, wcAmount, wcBandSeries, wcNear, wcPeriodAt, wcSeries, wcTooltip } from './wc-markers';
import { wcInRange } from '../pages/water-values';

const wc = (id: number, t: number, note = '') => ({ id, t, liters: 112.5, percent: 25, note });

describe('Wasserwechsel in Diagrammen', () => {
  const before = lang();
  beforeAll(() => lang.set('de'));
  afterAll(() => lang.set(before));

  it('beschreibt die Menge', () => {
    expect(wcAmount({ liters: 112.5, percent: 25 })).toBe('112,5 Liter (25 %)');
    expect(wcAmount({ liters: null, percent: 30 })).toBe('30 %');
    expect(wcAmount({ liters: 50, percent: null })).toBe('50 Liter');
    expect(wcAmount({ liters: null, percent: null })).toBe('');
  });

  it('findet Wechsel und Modus-Zeitraum zu einem Zeitpunkt, Tooltip maskiert die Notiz', () => {
    const changes = [wc(1, 1000, '<i>Vlies</i>'), wc(2, 9000)];
    expect(wcNear(changes, 1300, 500).map((c) => c.id)).toEqual([1]);
    expect(wcPeriodAt([[100, 200], [500, 900]], 600)).toEqual([500, 900]);
    expect(wcPeriodAt([[100, 200]], 300)).toBeUndefined();
    const tip = wcTooltip(wcNear(changes, 1300, 500), [500, 900]);
    expect(tip).toContain('Wasserwechsel-Modus');
    expect(tip).toContain('112,5 Liter (25 %)');
    expect(tip).toContain('&lt;i&gt;Vlies&lt;/i&gt;');
    expect(wcTooltip([])).toBe('');
  });

  it('baut Linien mit eigener Kennung und ein Band je Modus-Zeitraum', () => {
    expect(wcSeries([])).toEqual([]);
    expect(wcBandSeries([])).toEqual([]);
    const [line] = wcSeries([wc(7, 123)]) as any[];
    expect(line.markLine.data[0]).toMatchObject({ xAxis: 123, id: 'wc:7' });
    expect(line.markLine.symbolRotate).toBe(0);  // Tropfen steht aufrecht
    const [band] = wcBandSeries([[10, 20]]) as any[];
    expect(band.markArea.data).toEqual([[{ xAxis: 10 }, { xAxis: 20 }]]);
  });

  it('unterscheidet beim Klick Tagebuch und Wasserwechsel', () => {
    expect(markTarget({ componentType: 'markLine', data: { id: '12' } })).toEqual({ kind: 'journal', id: 12 });
    expect(markTarget({ componentType: 'markLine', data: { id: 'wc:5' } })).toEqual({ kind: 'wc', id: 5 });
    expect(markTarget({ componentType: 'markLine', data: {} })).toBeNull();  // z. B. Ziellinie
    expect(markTarget({ componentType: 'series', data: { id: '3' } })).toBeNull();
  });

  it('Wasserwerte: Wechsel lange vor der ersten Messung strecken die Achse nicht', () => {
    const day = 86_400_000;
    const points: [number, number][] = [[10 * day, 20], [20 * day, 25]];
    const changes = [wc(1, 2 * day), wc(2, 9.8 * day), wc(3, 15 * day), wc(4, 30 * day)];
    expect(wcInRange(changes, points).map((c) => c.id)).toEqual([2, 3, 4]);
    expect(wcInRange(changes, [])).toEqual([]);
  });
});
