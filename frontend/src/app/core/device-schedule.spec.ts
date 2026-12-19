import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { lang } from './i18n';
import type { PumpProfile } from './api';
import { cleanSteps, currentStep, entryText, gapText, hhmm, newStep, prefillFromApp, stepDetail, toMin } from './device-schedule';

describe('Zeitplan der SmartDrift (2.31.0)', () => {
  const before = lang();
  beforeAll(() => lang.set('de'));
  afterAll(() => lang.set(before));

  it('Uhrzeiten und Lücken', () => {
    expect(toMin('07:30')).toBe(450);
    expect(hhmm(450)).toBe('07:30');
    expect(hhmm(1440)).toBe('00:00');
    expect(gapText([[0, 420], [1320, 1440]])).toBe('00:00–07:00, 22:00–00:00');
    expect(gapText(undefined)).toBe('');
  });

  it('Texte zu Einträgen und Schritten', () => {
    expect(entryText({ start: '07:00', end: '12:00', mode: 'sine', flow: 60, frequency: 40 })).toBe('Sine 60 %, Frequenz 40 %');
    expect(entryText({ start: '00:00', end: '07:00', mode: 'constant', flow: 30 })).toBe('Constant 30 %');
    expect(entryText({ start: '12:00', end: '12:10', mode: 'feed', minutes: 10 })).toBe('Futterpause (10 Min.)');
    expect(entryText({ start: '22:00', end: '24:00', mode: 'gap' })).toBe('Lücke');
    expect(entryText(null)).toBe('–');
    expect(stepDetail({ time: '12:00', mode: 'feed', minutes: 10 }, null)).toBe('10 Min., danach weiter wie vorher');
    expect(stepDetail({ time: '22:00', mode: 'off', gap: true }, null)).toBe('kein Eintrag, die Pumpe steht');
    expect(stepDetail({ time: '22:00', mode: 'constant', flow: 30 }, '07:00')).toBe('30 % · über Nacht bis 07:00');
    expect(stepDetail({ time: '07:00', mode: 'random', flow: 70, frequency: 50 }, null)).toBe('70 % · Frequenz 50 %');
  });

  it('aktueller Schritt, vor dem ersten gilt der letzte vom Vortag', () => {
    const steps = [{ time: '07:00', mode: 'sine' as const }, { time: '22:00', mode: 'constant' as const }];
    expect(currentStep(steps, 6 * 60)).toBe(1);
    expect(currentStep(steps, 7 * 60)).toBe(0);
    expect(currentStep(steps, 23 * 60)).toBe(1);
  });

  it('neuer Schritt übernimmt Modus und Werte, aber nicht Futterpause/Aus', () => {
    expect(newStep('09:00', { time: '08:00', mode: 'sine', flow: 70, frequency: 30 })).toMatchObject({ time: '09:00', mode: 'sine', flow: 70, frequency: 30 });
    expect(newStep('09:00', { time: '08:00', mode: 'feed', minutes: 5 }).mode).toBe('constant');
  });

  it('Vorbelegung aus dem App-Pumpenplan', () => {
    const plan: PumpProfile = {
      id: 1, name: 'Tag', enabled: true, days: [0, 1, 2, 3, 4, 5, 6],
      steps: [{ time: '08:00', percent: 70 }, { time: '12:00', percent: 0 }, { time: '13:00', percent: 20 }],
    } as PumpProfile;
    const steps = prefillFromApp([plan], 'random', 40);
    expect(steps.map((s) => [s.time, s.mode, s.flow ?? null])).toEqual([['08:00', 'random', 70], ['12:00', 'off', null], ['13:00', 'random', 30]]);
    expect(prefillFromApp([], null, null)).toHaveLength(2);
  });

  it('nur die Felder, die für den Modus zählen', () => {
    expect(cleanSteps([
      { time: '08:00', mode: 'sine', flow: 60.4, frequency: 40, minutes: 10, wave_form: 'pulse' },
      { time: '12:00', mode: 'feed', flow: 60, minutes: 10 },
      { time: '22:00', mode: 'off', flow: 30, gap: true },
    ])).toEqual([
      { time: '08:00', mode: 'sine', flow: 60, frequency: 40, wave_form: 'pulse' },
      { time: '12:00', mode: 'feed', minutes: 10 },
      { time: '22:00', mode: 'off' },
    ]);
  });
});
