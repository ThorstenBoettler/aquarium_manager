import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { AlarmMarker } from './api';
import { lang } from './i18n';
import { alarmBandSeries, alarmCounts, alarmSpan, alarmTitle, alarmTooltip, alarmsAt } from './alarm-markers';
import { tempUnit } from './units';

const H = 3_600_000;
const T0 = new Date(2026, 11, 10, 3, 12).getTime();  // lokale Zeit
const alarm = (o: Partial<AlarmMarker>): AlarmMarker => ({
  id: 1, key: 'temp', kind: 'temp', level: 1, dir: 'low', start: T0, end: T0 + H, running: false, peak: 23.8, ended: 'clear', ...o,
});

describe('Alarme in Diagrammen', () => {
  const before = lang();
  const unit = tempUnit();
  beforeAll(() => { lang.set('de'); tempUnit.set('C'); });
  afterAll(() => { lang.set(before); tempUnit.set(unit); });

  it('benennt Temperaturalarme nach Richtung und Stufe, Störungen nach Art', () => {
    expect(alarmTitle(alarm({}))).toBe('Temperatur zu niedrig (knapp)');
    expect(alarmTitle(alarm({ level: 2, dir: 'high' }))).toBe('Temperatur zu hoch (Alarm)');
    expect(alarmTitle(alarm({ key: 'down:iobroker', kind: 'connection' }))).toBe('ioBroker nicht erreichbar');
    expect(alarmTitle(alarm({ key: 'heating:runtime', kind: 'heating' }))).toBe('Heizstab lief zu lange');
    expect(alarmTitle(alarm({ key: 'temp:sensor', kind: 'sensor', level: 2, dir: 'offline' }))).toBe('Sensorausfall: Shelly offline');
    expect(alarmTitle(alarm({ key: 'temp:sensor', kind: 'sensor', level: 2, dir: 'implausible' }))).toBe('Sensorausfall: unplausibler Messwert');
    expect(alarmTitle(alarm({ key: 'temp:link', kind: 'connection', dir: 'silent' }))).toBe('Verbindung zum Sensor gestört');
  });

  it('schreibt den Zeitraum, über Mitternacht mit Datum, laufend als „seit“', () => {
    expect(alarmSpan(alarm({ end: T0 + 2.5 * H }))).toBe('03:12–05:42');
    expect(alarmSpan(alarm({ start: T0 - 4 * H }))).toBe('09.12., 23:12–10.12., 04:12');
    expect(alarmSpan(alarm({ running: true }))).toBe('seit 03:12');
  });

  it('Tooltip: Abschnitt unter dem Mauszeiger mit Extremwert und Hinweis auf die Wasserwechsel-Pause', () => {
    const list = [alarm({ id: 1 }), alarm({ id: 2, key: 'down:influx', kind: 'connection', start: T0 + 2 * H, end: T0 + 3 * H, peak: null })];
    expect(alarmsAt(list, T0 + 30 * 60_000).map((a) => a.id)).toEqual([1]);
    expect(alarmsAt(list, T0 + 1.5 * H)).toEqual([]);
    const tip = alarmTooltip([alarm({ level: 2, peak: 23.14, ended: 'pause' })]);
    expect(tip).toContain('Temperatur zu niedrig (Alarm) 03:12–04:12, tiefster Wert 23,1 °C, unterbrochen: Wasserwechsel');
    expect(alarmTooltip([alarm({ dir: 'high', peak: 27.66 })])).toContain('höchster Wert 27,7 °C');
    tempUnit.set('F');
    expect(alarmTooltip([alarm({ peak: 23.0 })])).toContain('tiefster Wert 73,4 °F');
    tempUnit.set('C');
    expect(alarmTooltip([alarm({ key: 'down:iobroker', kind: 'connection', peak: null })])).not.toContain('Wert');
  });

  it('zählt Alarme und Störungen; ein Stufenwechsel ist kein neuer Alarm', () => {
    const list = [
      alarm({ id: 1, ended: 'change', end: T0 + H }),
      alarm({ id: 2, level: 2, start: T0 + H, end: T0 + 2 * H, ended: 'change' }),
      alarm({ id: 3, start: T0 + 2 * H, end: T0 + 3 * H }),
      alarm({ id: 4, start: T0 + 9 * H, end: T0 + 10 * H }),
      alarm({ id: 5, key: 'down:iobroker', kind: 'connection' }),
    ];
    expect(alarmCounts(list)).toEqual({ alarms: 2, faults: 1 });
    expect(alarmCounts([])).toEqual({ alarms: 0, faults: 0 });
  });

  it('Bänder: Farbe je Stufe, auf den Bereich der Kurve begrenzt', () => {
    expect(alarmBandSeries([])).toEqual([]);
    const [band] = alarmBandSeries([
      alarm({ start: T0 - H, end: T0 + H }),
      alarm({ level: 2, start: T0 + H, end: T0 + 2 * H }),
      alarm({ key: 'down:influx', kind: 'connection', start: T0 + 5 * H, end: T0 + 6 * H }),
    ], [T0, T0 + 3 * H]) as any[];
    const data = band.markArea.data;
    expect(data.map((d: any[]) => [d[0].xAxis, d[1].xAxis])).toEqual([[T0, T0 + H], [T0 + H, T0 + 2 * H]]);  // Störung liegt außerhalb
    expect(data[0][0].itemStyle.color).not.toBe(data[1][0].itemStyle.color);  // knapp heller als Alarm
    expect(band.silent).toBe(true);
    const [withStrip] = alarmBandSeries([alarm({})], undefined, [27, 27.5]) as any[];
    expect(withStrip.markArea.data).toHaveLength(2);  // Band und Streifen am oberen Rand
    expect(withStrip.markArea.data[1].map((d: any) => d.yAxis)).toEqual([27, 27.5]);
  });
});
