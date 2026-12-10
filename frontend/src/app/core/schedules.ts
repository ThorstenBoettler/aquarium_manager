/** Zeitpläne: Umrechnung der Intervall-Eingaben im Formular (2.21.0). */
import { Slot } from './api';

/** Zeitfenster im Formular: Intervall als Zahl plus Einheit (1 = Minuten, 60 = Stunden) */
export interface UiSlot extends Slot { ivl: boolean; evN: number | null; evU: number; onN: number | null; onU: number }

/** Minuten in Zahl plus Einheit zerlegen: volle Stunden als Stunden, sonst Minuten. */
export function splitMinutes(m: number | null | undefined): [number | null, number] {
  if (!m) return [null, 1];
  return m >= 60 && m % 60 === 0 ? [m / 60, 60] : [m, 1];
}

/** Dauer kurz lesbar: 15 min, 3 h, 1 h 30 min */
export function durText(m: number): string {
  if (m < 60) return `${m} min`;
  return m % 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m / 60} h`;
}

export function toUiSlot(x: Slot): UiSlot {
  const [evN, evU] = splitMinutes(x.interval_every);
  const [onN, onU] = splitMinutes(x.interval_on);
  return { ...x, ivl: !!(x.interval_on && x.interval_every), evN: evN ?? 3, evU: evN ? evU : 60, onN: onN ?? 15, onU: onN ? onU : 1 };
}

/** Formularwerte in das API-Format; null = Eingabe ungültig */
export function fromUiSlot(x: UiSlot): Slot | null {
  const { ivl, evN, evU, onN, onU, ...rest } = x;
  const base: Slot = { ...rest, start_offset: Math.round(Number(rest.start_offset) || 0), end_offset: Math.round(Number(rest.end_offset) || 0) };
  if (!ivl) return { ...base, interval_on: null, interval_every: null };
  const every = Math.round((Number(evN) || 0) * evU);
  const on = Math.round((Number(onN) || 0) * onU);
  if (every < 5 || every > 1440 || on < 1 || on >= every) return null;
  return { ...base, interval_on: on, interval_every: every };
}

/** Einschaltzeiten eines Intervall-Fensters mit festen Uhrzeiten (für die Vorschau im Formular) */
export function intervalStarts(start: string, end: string, every: number): number[] {
  const toMin = (v: string) => Number(v.slice(0, 2)) * 60 + Number(v.slice(3, 5));
  const a = toMin(start);
  let b = toMin(end);
  if (b <= a) b += 1440;
  const out: number[] = [];
  for (let m = a; m < b && every > 0; m += every) out.push(m);
  return out;
}
