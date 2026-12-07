import { signal } from '@angular/core';

/** Temperatureinheit der Anzeige. Server und Datenbank rechnen immer in °C; umgerechnet wird nur für Anzeige und Eingabe. */
const KEY = 'aquarium.temp_unit';
function initial(): 'C' | 'F' {
  try { return localStorage.getItem(KEY) === 'F' ? 'F' : 'C'; } catch { return 'C'; }
}
export const tempUnit = signal<'C' | 'F'>(initial());

export function setTempUnit(u: string | null | undefined) {
  const v = u === 'F' ? 'F' : 'C';
  tempUnit.set(v);
  try { localStorage.setItem(KEY, v); } catch { /* ignorieren */ }
}

export const isF = () => tempUnit() === 'F';
export const uSym = () => (isF() ? '°F' : '°C');
/** °C -> Anzeigeeinheit */
export const toU = (c: number) => (isF() ? c * 9 / 5 + 32 : c);
/** Anzeigeeinheit -> °C */
export const fromU = (v: number) => (isF() ? (v - 32) * 5 / 9 : v);
/** Temperaturdifferenz °C -> Anzeigeeinheit */
export const dU = (c: number) => (isF() ? c * 9 / 5 : c);
/** Temperaturdifferenz Anzeigeeinheit -> °C */
export const dFromU = (v: number) => (isF() ? v * 5 / 9 : v);
