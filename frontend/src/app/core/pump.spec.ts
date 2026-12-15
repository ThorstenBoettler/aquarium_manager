import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { lang } from './i18n';
import type { PumpInfo, SmartDriftInfo } from './api';
import { pumpNotes, pumpPresets, pumpRuns, smartDriftTestText } from './pump';

const device = (d: Partial<SmartDriftInfo> = {}): SmartDriftInfo => ({
  instance: 'aquamedic-smartdrift.0', known: true, found: true, connected: true, power: true,
  timer: false, feed: false, faults: [], program: null, ...d,
});
const pump = (d: Partial<SmartDriftInfo> | null): PumpInfo => ({
  name: 'Drift', speed: 60, min: 0, max: 100, interface: d ? 'smartdrift' : 'analog', floor: d ? 30 : null, device: d ? device(d) : null,
});

describe('Strömungspumpe (SmartDrift)', () => {
  const before = lang();
  beforeAll(() => lang.set('de'));
  afterAll(() => lang.set(before));

  it('Kurzwahl: 25 % wird bei der SmartDrift zu 30 %', () => {
    expect(pumpPresets(0, 100)).toEqual([0, 25, 50, 75, 100]);
    expect(pumpPresets(0, 100, 30)).toEqual([0, 30, 50, 75, 100]);
    expect(pumpPresets(40, 90, 30)).toEqual([50, 75]);
    expect(pumpRuns(20, 30)).toBe(30);
    expect(pumpRuns(0, 30)).toBe(0);
    expect(pumpRuns(20, null)).toBe(20);
  });

  it('Hinweise in der Steuerung', () => {
    expect(pumpNotes(pump(null))).toEqual([]);
    expect(pumpNotes(pump({}))).toEqual([]);
    expect(pumpNotes(pump({ known: false, connected: false }))).toEqual([]);   // noch nicht gelesen
    expect(pumpNotes(pump({ found: false, connected: false }))[0]).toEqual({
      text: 'Die Adapter-Instanz aquamedic-smartdrift.0 wurde in ioBroker nicht gefunden. Die Pumpe lässt sich nicht steuern.', alarm: true });
    expect(pumpNotes(pump({ connected: false, faults: ['Trockenlauf'] })).map((n) => n.text))
      .toEqual(['Pumpe nicht verbunden (SmartDrift-Adapter aquamedic-smartdrift.0). Die Leistung lässt sich gerade weder lesen noch setzen.']);
    const notes = pumpNotes(pump({ faults: ['Trockenlauf', 'Rotor blockiert'], timer: true, feed: true, program: 'Füttern' }));
    expect(notes.map((n) => !!n.alarm)).toEqual([true, false, false, false]);
    expect(notes[0].text).toBe('Pumpe meldet: Trockenlauf, Rotor blockiert');
    expect(notes[3].text).toContain('Programm „Füttern“');
  });

  it('Ergebnis von „Adapter prüfen“', () => {
    expect(smartDriftTestText({ ok: true, speed: 60, power: true })).toBe('✓ Verbunden: läuft mit 60 %');
    expect(smartDriftTestText({ ok: true, speed: 0, power: false, timer: true, faults: ['Trockenlauf'] }))
      .toBe('✓ Verbunden: aus, eigener Zeitplan aktiv, Fehler: Trockenlauf');
    expect(smartDriftTestText({ ok: true, demo: true })).toBe('✓ (Demo)');
    expect(smartDriftTestText({ ok: false, error: 'Instanz x.0 nicht gefunden.' })).toBe('✗ Instanz x.0 nicht gefunden.');
  });
});
