import { StockDetail, StockEventKind, StockGroup, StockKind, StockList, StockSummary, StockTank, StockTextField } from './api';
import { locale, tl } from './i18n';
import { toU, uSym } from './units';

/** Typen im Bestand (Schlüssel wie im Backend). */
export const STOCK_KINDS: StockKind[] = ['fish', 'invertebrate', 'plant', 'coral', 'other'];
/** Nur bei diesen Typen gibt es Einzeltiere. */
export const ANIMAL_KINDS: StockKind[] = ['fish', 'invertebrate'];
/** Veränderungen, die man eintragen kann (der Einsatz entsteht beim Anlegen). */
export const CHANGE_KINDS: Exclude<StockEventKind, 'start'>[] = ['add', 'offspring', 'remove', 'loss', 'count'];
export const DOWN_KINDS: StockEventKind[] = ['remove', 'loss'];

export const KIND_COLORS: Record<StockKind, string> = {
  fish: '#5aa9ff', invertebrate: '#f2a65a', plant: '#8fd36b', coral: '#ff8fa3', other: '#9b8cff',
};

/** Einfache Symbole je Typ (SVG-Pfade, 24er Raster, nur Linien). */
export const KIND_ICONS: Record<StockKind, string> = {
  fish: 'M2.5 12c3-5 9.5-6.5 14-3l5-3v12l-5-3c-4.5 3.5-11 2-14-3zM8 11v.01',
  invertebrate: 'M4 15c0-5 4.5-9 10-9 3.5 0 6 2 6 4.5S18 14 15.5 14H11M4 15c2.5 2.5 6 3.2 9 2M4 15l-2 3M7.5 17l-1 3M11 17.6v3M14 6l3-3.5M16.5 7.5l5-2',
  plant: 'M12 21V9M12 14c-4.5 0-7.5-3-7.5-8.5 4.5 0 7.5 3 7.5 8.5zM12 10.5c0-4.5 3-7.5 7.5-7.5 0 4.5-3 7.5-7.5 7.5z',
  coral: 'M12 21v-6M12 15c-3 0-5-2-5-5V6M12 15c3 0 5-2 5-5V4M7 9c-2 0-3-1-3-3M17 8c2 0 3-1 3-3M8.5 21h7',
  other: 'M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .8-1 1.5v.4M12 16.5v.01',
};

export const kindLabel = (k: StockKind) => tl('st.kind_' + k);
/** „42 Fische“, „1 Koralle“ … */
export const kindCount = (k: StockKind, n: number) => tl('st.n_' + k, { n });
export const eventLabel = (k: StockEventKind) => tl('st.ev_' + k);

/** Zusammenfassung wie „42 Fische, 30 Wirbellose, 9 Arten“ (nur Typen mit Bestand; mit Filter nur dieser Typ). */
export function summaryText(list: StockList, only?: StockKind | null): string {
  const kinds = only ? [only] : STOCK_KINDS;
  const parts = kinds.filter((k) => list.summary[k].groups > 0).map((k) => kindCount(k, list.summary[k].count));
  const species = kinds.reduce((n, k) => n + list.summary[k].groups, 0);
  if (!species) return '';
  return [...parts, tl('st.n_species', { n: species })].join(', ');
}

/** Wert des Besatzes über die Typen (mit Filter nur dieser Typ). value null = für keine Art ein Preis bekannt. */
export function valueOf(list: StockList, only?: StockKind | null): Pick<StockSummary, 'value' | 'unpriced'> {
  const rows = (only ? [only] : STOCK_KINDS).map((k) => list.summary[k]);
  const priced = rows.filter((r) => r.value !== null);
  return {
    value: priced.length ? Math.round(priced.reduce((n, r) => n + (r.value ?? 0), 0) * 100) / 100 : null,
    unpriced: rows.reduce((n, r) => n + r.unpriced, 0),
  };
}

// ------------------------------------------------------------------------------- Steckbrief
/** Einzeilige Felder (Kurzwerte) und mehrzeilige Texte des Steckbriefs, in Anzeigereihenfolge. */
export const SHORT_FIELDS: StockTextField[] = ['habitat', 'size', 'tank'];
export const LONG_FIELDS: StockTextField[] = ['breeding', 'behavior', 'keeping', 'diet'];
export const EXTRA_MAX = 20;

/** Bezeichnung eines Steckbrief-Felds, z. B. „Fortpflanzung“. */
export const fieldLabel = (k: StockTextField) => tl('st.f_' + k);

/** Ist im Steckbrief einer Art etwas eingetragen? */
export function hasProfile(g: StockDetail): boolean {
  return Object.values(g.profile).some((v) => !!v) || g.extra.length > 0
    || [g.temp_min, g.temp_max, g.ph_min, g.ph_max].some((v) => v !== null);
}

/** Zahl für ein Eingabefeld: mit Dezimalzeichen der Sprache, ohne Tausenderpunkte, höchstens `digits` Nachkommastellen
 * (mit `fixed` genau so viele, z. B. für Preise). */
export function numInput(n: number | null, digits: number, fixed = false): string {
  if (n === null) return '';
  return n.toLocaleString(locale(), { maximumFractionDigits: digits, minimumFractionDigits: fixed ? digits : 0, useGrouping: false });
}

export type Fit = 'ok' | 'low' | 'high';
type Ranges = Pick<StockGroup, 'temp_min' | 'temp_max' | 'ph_min' | 'ph_max'>;

/** Liegt ein Messwert im Bereich der Art? null = kein Bereich oder kein Messwert. */
export function fit(min: number | null, max: number | null, v: number | null | undefined): Fit | null {
  if (v === null || v === undefined || (min === null && max === null)) return null;
  if (min !== null && v < min) return 'low';
  if (max !== null && v > max) return 'high';
  return 'ok';
}

const num = (n: number, digits: number) => n.toLocaleString(locale(), { maximumFractionDigits: digits });

/** „24–26“, „ab 24“, „bis 26“ */
function range(min: number | null, max: number | null, digits: number, conv: (n: number) => number = (n) => n): string {
  const a = min === null ? null : num(conv(min), digits), b = max === null ? null : num(conv(max), digits);
  if (a !== null && b !== null) return a === b ? a : `${a}–${b}`;
  if (a !== null) return tl('st.range_from', { v: a });
  if (b !== null) return tl('st.range_to', { v: b });
  return '';
}

/** Temperaturbereich in der gewählten Einheit, z. B. „24–26 °C“ (leer ohne Bereich). */
export function tempRange(g: Ranges): string {
  const r = range(g.temp_min, g.temp_max, 1, toU);
  return r ? `${r} ${uSym()}` : '';
}

/** pH-Bereich, z. B. „pH 7,5–8,5“ (leer ohne Bereich). */
export function phRange(g: Ranges): string {
  const r = range(g.ph_min, g.ph_max, 2);
  return r ? `pH ${r}` : '';
}

/** Was an der Art nicht zu den aktuellen Beckenwerten passt, z. B. „Temperatur zu hoch · pH zu niedrig“ (leer = passt). */
export function misfitText(g: Ranges, tank: StockTank | null): string {
  if (!tank) return '';
  const out: string[] = [];
  const temp = fit(g.temp_min, g.temp_max, tank.temp?.v);
  const ph = fit(g.ph_min, g.ph_max, tank.ph?.v);
  if (temp && temp !== 'ok') out.push(tl('st.misfit_temp_' + temp));
  if (ph && ph !== 'ok') out.push(tl('st.misfit_ph_' + ph));
  return out.join(' · ');
}

/** Vorzeichen und Menge einer Veränderung, z. B. „+3“, „−1“, „= 12“. */
export function eventDelta(kind: StockEventKind, amount: number): string {
  if (kind === 'count') return `= ${amount}`;
  return (DOWN_KINDS.includes(kind) ? '−' : '+') + amount;
}

const pad = (n: number) => String(n).padStart(2, '0');

/** ms → Wert für <input type="date"> (lokale Zeit). */
export function dayInput(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return '';
  const d = new Date(ms);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** Datum aus <input type="date"> → ms: heute = jetzt, sonst 12 Uhr Ortszeit. Leer → null. */
export function dayMs(v: string): number | null {
  if (!v) return null;
  if (v === dayInput(Date.now())) return Date.now();
  const t = new Date(v + 'T12:00:00').getTime();
  return Number.isNaN(t) ? null : t;
}

/** Fehlermeldung aus einer Server-Antwort. */
export function errText(e: unknown, fallback: string): string {
  const err = e as { error?: { detail?: unknown } };
  const d = err?.error?.detail;
  if (typeof d === 'string') return d;
  if (Array.isArray(d) && d[0]?.msg) return String(d[0].msg).replace(/^Value error, /, '');
  return fallback;
}
