import { describe, expect, it } from 'vitest';
import { Slot } from './api';
import { durText, fromUiSlot, intervalStarts, splitMinutes, toUiSlot } from './schedules';

const base: Slot = { start: '08:00', end: '20:00', start_mode: 'fixed', start_offset: 0, end_mode: 'fixed', end_offset: 0 };

describe('Zeitpläne: Intervall', () => {
  it('zerlegt Minuten in Stunden oder Minuten', () => {
    expect(splitMinutes(180)).toEqual([3, 60]);
    expect(splitMinutes(90)).toEqual([90, 1]);
    expect(splitMinutes(15)).toEqual([15, 1]);
    expect(splitMinutes(null)).toEqual([null, 1]);
  });

  it('liest Dauern kurz', () => {
    expect(durText(15)).toBe('15 min');
    expect(durText(180)).toBe('3 h');
    expect(durText(90)).toBe('1 h 30 min');
  });

  it('übernimmt ein gespeichertes Intervall ins Formular und zurück', () => {
    const ui = toUiSlot({ ...base, interval_on: 15, interval_every: 180 });
    expect(ui).toMatchObject({ ivl: true, evN: 3, evU: 60, onN: 15, onU: 1 });
    expect(fromUiSlot(ui)).toMatchObject({ interval_on: 15, interval_every: 180 });
  });

  it('schlägt für neue Fenster „alle 3 Stunden für 15 Minuten“ vor, speichert ohne Intervall aber leer', () => {
    const ui = toUiSlot(base);
    expect(ui).toMatchObject({ ivl: false, evN: 3, evU: 60, onN: 15, onU: 1 });
    expect(fromUiSlot(ui)).toMatchObject({ interval_on: null, interval_every: null });
    expect(fromUiSlot(ui)).not.toHaveProperty('ivl');
  });

  it('weist ungültige Intervalle ab', () => {
    const ui = toUiSlot({ ...base, interval_on: 15, interval_every: 180 });
    expect(fromUiSlot({ ...ui, onN: 3, onU: 60 })).toBeNull();   // Dauer = Abstand
    expect(fromUiSlot({ ...ui, evN: 4, evU: 1, onN: 1 })).toBeNull(); // Abstand unter 5 Minuten
    expect(fromUiSlot({ ...ui, evN: 25 })).toBeNull();              // über 24 Stunden
    expect(fromUiSlot({ ...ui, onN: null })).toBeNull();
  });

  it('berechnet die Einschaltzeiten für die Vorschau', () => {
    expect(intervalStarts('08:00', '20:00', 180)).toEqual([480, 660, 840, 1020]);
    expect(intervalStarts('00:00', '00:00', 360)).toEqual([0, 360, 720, 1080]);
    expect(intervalStarts('22:00', '02:00', 120)).toEqual([1320, 1440]);
  });
});
