import { describe, expect, it } from 'vitest';
import { categoryColor, categoryLabel, isBuiltinCategory, markerSeries, markerTooltip, markersNear, parseTags } from './journal';

describe('Tagebuch', () => {
  it('zerlegt Schlagworte (Komma, #, doppelte, Leerzeichen)', () => {
    expect(parseTags('Garnelen, #Skalar,  red   fire ,garnelen,,')).toEqual(['Garnelen', 'Skalar', 'red fire']);
    expect(parseTags('')).toEqual([]);
  });

  it('kennt feste und eigene Kategorien', () => {
    expect(isBuiltinCategory('medication')).toBe(true);
    expect(isBuiltinCategory('Quarantäne')).toBe(false);
    expect(categoryLabel('Quarantäne')).toBe('Quarantäne');
    expect(categoryColor('Quarantäne')).toBe(categoryColor('other'));
  });

  it('findet Einträge nahe einem Zeitpunkt und maskiert den Titel', () => {
    const m = [{ id: 1, t: 1000, title: '<b>A</b>', category: 'loss' }, { id: 2, t: 5000, title: 'B', category: 'loss' }];
    expect(markersNear(m, 1200, 500).map((x) => x.id)).toEqual([1]);
    expect(markerTooltip(markersNear(m, 1200, 500))).toContain('&lt;b&gt;A&lt;/b&gt;');
  });

  it('baut senkrechte Markierungen mit Eintrags-ID', () => {
    expect(markerSeries([])).toEqual([]);
    const [s] = markerSeries([{ id: 7, t: 123, title: 'X', category: 'medication' }]) as any[];
    expect(s.markLine.data[0]).toMatchObject({ xAxis: 123, name: 'X', id: '7' });
  });
});
