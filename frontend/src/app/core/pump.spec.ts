import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { lang } from './i18n';
import type { DeviceScheduleBrief, PumpInfo, SmartDriftInfo } from './api';
import { PUMP_MODES, deviceScheduleOff, modeName, programRunning, pumpAlerts, pumpNotes, pumpPresets, pumpRuns, remainingClock, rinseBack, rinseInfo, rinsing, smartDriftTestText } from './pump';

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

  it('Meldungen auf der Übersicht (2.30.2)', () => {
    expect(pumpAlerts(null)).toEqual([]);
    expect(pumpAlerts(pump(null))).toEqual([]);                                  // 0–10 V: kein Adapter
    expect(pumpAlerts(pump({}))).toEqual([]);                                    // verbunden, keine Fehler
    expect(pumpAlerts(pump({ known: false, connected: false }))).toEqual([]);    // ioBroker weg: eigener Hinweis
    expect(pumpAlerts(pump({ timer: true, feed: true, program: 'Füttern' }))).toEqual([]); // nur Rotes
    expect(pumpAlerts(pump({ connected: false, faults: ['Trockenlauf'] })))
      .toEqual(['Drift nicht verbunden (SmartDrift-Adapter aquamedic-smartdrift.0). Die Leistung lässt sich gerade weder lesen noch setzen.']);
    expect(pumpAlerts(pump({ found: false, connected: false })))
      .toEqual(['Drift: Die Adapter-Instanz aquamedic-smartdrift.0 wurde in ioBroker nicht gefunden. Die Pumpe lässt sich nicht steuern.']);
    expect(pumpAlerts(pump({ faults: ['Trockenlauf', 'Rotor blockiert'] }))).toEqual(['Drift meldet: Trockenlauf, Rotor blockiert']);
  });

  it('Ergebnis von „Adapter prüfen“', () => {
    expect(smartDriftTestText({ ok: true, speed: 60, power: true })).toBe('✓ Verbunden: läuft mit 60 %');
    expect(smartDriftTestText({ ok: true, speed: 0, power: false, timer: true, faults: ['Trockenlauf'] }))
      .toBe('✓ Verbunden: aus, eigener Zeitplan aktiv, Fehler: Trockenlauf');
    expect(smartDriftTestText({ ok: true, demo: true })).toBe('✓ (Demo)');
    expect(smartDriftTestText({ ok: false, error: 'Instanz x.0 nicht gefunden.' })).toBe('✗ Instanz x.0 nicht gefunden.');
  });

  it('Modus, Spülen und Restzeit (2.30.0)', () => {
    expect(PUMP_MODES).toEqual(['classic', 'sine', 'random', 'constant']);
    expect(modeName('sine')).toBe('Sine');
    expect(modeName(null)).toBe('–');
    const run = device({ program: 'Spülen', program_key: 'rinse', ends_at: 1, restore: { power: true, mode: 'random', flow: 55, frequency: 20 } });
    expect(rinsing(run) && programRunning(run)).toBe(true);
    expect(rinsing(device({ program: 'Füttern', program_key: 'feed' }))).toBe(false);
    expect(programRunning(device({ program_key: 'feed' }))).toBe(true);
    expect(programRunning(device({ program_key: 'rinse', connected: false }))).toBe(false);
    expect(rinseBack(run)).toBe('Danach wieder Random, Strömung 55 %, Frequenz 20 %.');
    expect(rinseBack(device({ restore: { power: false, mode: 'classic', flow: 30, frequency: 5 } }))).toBe('Danach ist die Pumpe wieder aus.');
    expect(rinseInfo(device({ rinse: { flow: 75, minutes: 15 } }))).toBe('75 % konstant für 15 Min., danach kommen Modus, Strömung und Frequenz von vorher zurück.');
    expect(rinseInfo(device())).toContain('Einstellungen der Adapter-Instanz');
    expect(pumpNotes(pump({ program: 'Spülen', program_key: 'rinse' })).map((n) => n.text))
      .toEqual(['Spülen läuft. Modus, Strömung und Frequenz sind bis zum Ende gesperrt.']);
    expect(remainingClock(10 * 60_000 + 5_000, 0)).toBe('10:05');
    expect(remainingClock(3_725_000, 0)).toBe('1:02:05');
    expect(remainingClock(0, 5_000)).toBe('0:00');
    expect(smartDriftTestText({ ok: true, speed: 60, power: true, mode: 'sine', frequency: 40, rinse: { flow: 75, minutes: 15 } }))
      .toBe('✓ Verbunden: läuft mit 60 %, Modus Sine, Frequenz 40 %, Spülen 75 % für 15 Min.');
  });

  it('Zeitplan der Pumpe gewählt (2.31.0)', () => {
    const brief = (d: Partial<DeviceScheduleBrief> = {}): DeviceScheduleBrief => ({
      timer: true, connected: true, override: false, override_until: null, empty: false, hold: null, ...d,
    });
    // Hinweis „eigener Zeitplan aktiv“ entfällt, die Zeile steht dann unten in der Karte
    expect(pumpNotes(pump({ timer: true }))).toHaveLength(1);
    expect(pumpNotes(pump({ timer: true }), brief())).toEqual([]);
    expect(deviceScheduleOff(null)).toBeNull();
    expect(deviceScheduleOff(brief())).toBeNull();
    expect(deviceScheduleOff(brief({ connected: false, timer: false }))).toBeNull();   // nicht verbunden: eigene Meldung
    expect(deviceScheduleOff(brief({ timer: false }))).toBe('off');
    expect(deviceScheduleOff(brief({ timer: false, override: true, override_until: 1 }))).toBeNull();
    expect(deviceScheduleOff(brief({ timer: false, hold: 'mode' }))).toBeNull();
    expect(deviceScheduleOff(brief({ empty: true }))).toBe('empty');
    expect(pumpAlerts(pump({}), brief({ timer: false })))
      .toEqual(['Drift: Der Zeitplan der Pumpe ist aus, obwohl er gewählt ist.']);
    expect(pumpAlerts(pump({}), brief({ empty: true })))
      .toEqual(['Drift: Im Zeitplan der Pumpe steht nichts, die Pumpe steht.']);
    expect(pumpAlerts(pump({}), brief())).toEqual([]);
  });
});
