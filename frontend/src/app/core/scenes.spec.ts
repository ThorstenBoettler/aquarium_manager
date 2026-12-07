import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { SceneTargets } from './api';
import { lang } from './i18n';
import { actionsText, daysText, durationText, needsConfirm, remainingText, timerText } from './scenes';

const targets: SceneTargets = {
  devices: [
    { key: 'filter', name: 'Filter', heater: false, confirm_off: true },
    { key: 'light', name: 'Licht', heater: false, confirm_off: false },
  ],
  pump: { name: 'Strömungspumpe', min: 0, max: 100 }, feeding: true, waterchange: true,
};

const initial = lang();
beforeEach(() => lang.set('de'));
afterEach(() => lang.set(initial));

describe('Szenen', () => {
  it('beschreibt die Aktionen kurz', () => {
    expect(actionsText({ actions: [{ type: 'device', key: 'filter', on: false }, { type: 'pump', percent: 30 },
      { type: 'waterchange', start: true }] }, targets)).toBe('Filter aus · Strömungspumpe 30 % · Wasserwechsel starten');
  });

  it('fragt nur bei Geräten mit Rückfrage nach, die ausgeschaltet werden', () => {
    expect(needsConfirm({ actions: [{ type: 'device', key: 'filter', on: false }, { type: 'device', key: 'light', on: false }] }, targets)).toEqual(['Filter']);
    expect(needsConfirm({ actions: [{ type: 'device', key: 'filter', on: true }] }, targets)).toEqual([]);
  });

  it('zeigt Dauer, Restzeit und Zeitpläne lesbar', () => {
    expect(durationText(30)).toBe('30 Min.');
    expect(durationText(120)).toBe('2 Std.');
    expect(durationText(90)).toBe('1 Std. 30 Min.');
    expect(remainingText(10 * 60_000 + 1, 0)).toBe('11 Min.');
    expect(daysText([4, 3, 2, 1, 0])).toBe('Mo–Fr');
    expect(timerText({ time: '22:00', mode: 'fixed', offset: 0, days: [0, 1, 2, 3, 4, 5, 6], enabled: true })).toBe('Täglich 22:00');
    expect(timerText({ time: '00:00', mode: 'sunset', offset: -30, days: [5, 6], enabled: true })).toBe('Wochenende Sonnenuntergang −30 min');
    lang.set('en');
    expect(durationText(90)).toBe('1 h 30 min');
  });
});
