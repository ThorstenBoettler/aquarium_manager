import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { Controls } from './api';
import { lang } from './i18n';
import { holdText, modeText } from './modes';

const initial = lang();
beforeEach(() => lang.set('de'));
afterEach(() => lang.set(initial));

const dev = (key: string, name: string, wc: boolean, feed: boolean) =>
  ({ key, name, on: true, confirm_off: false, schedulable: false, changed: null, schedule: null, off_waterchange: wc, off_feeding: feed, hold: null });

const controls = (wcPct: number | null, feedPct: number | null) => ({
  devices: [dev('filter', 'Filter', true, true), dev('uvc', 'UV-C', true, false), dev('light', 'Licht', false, false)],
  pump: { name: 'Strömungspumpe', speed: 60, min: 0, max: 100, waterchange_percent: wcPct, feeding_percent: feedPct },
} as unknown as Controls);

describe('Wasserwechsel und Fütterung', () => {
  it('nennt die Geräte und die Pumpe', () => {
    expect(modeText(controls(0, null), 'waterchange')).toBe('Geht dabei aus: Filter, UV-C. Strömungspumpe läuft dabei mit 0 %.');
    expect(modeText(controls(0, null), 'feeding')).toBe('Geht dabei aus: Filter.');
    expect(modeText(controls(null, 20), 'feeding')).toBe('Geht dabei aus: Filter. Strömungspumpe läuft dabei mit 20 %.');
  });

  it('ist leer ohne Einstellung', () => {
    const c = { devices: [dev('light', 'Licht', false, false)], pump: null } as unknown as Controls;
    expect(modeText(c, 'waterchange')).toBe('');
  });

  it('beschreibt gehaltene Geräte', () => {
    expect(holdText({ hold: 'waterchange', on: false })).toBe('Aus wegen Wasserwechsel');
    expect(holdText({ hold: 'feeding', on: true })).toBe('Fütterung läuft, von Hand geschaltet');
    expect(holdText({ hold: null, on: false })).toBe('');
  });
});
