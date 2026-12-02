import { Reminder, WaterParam, fmt } from './api';

export const DAY = 86_400_000;

/** "3,5" oder "3.5" -> 3.5; leer/ungültig -> null */
export function parseNum(v: string | number | null | undefined): number | null {
  if (v === null || v === undefined) return null;
  const s = String(v).trim().replace(',', '.');
  if (s === '') return null;
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
}

export const toLocalInput = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);

export function ago(ms: number): string {
  const days = Math.floor((Date.now() - ms) / DAY);
  if (days < 1) return 'heute';
  if (days === 1) return 'gestern';
  if (days <= 60) return `vor ${days} Tagen`;
  return `vor ${Math.round(days / 7)} Wochen`;
}

export function remText(r: Reminder | null): string {
  if (!r) return '';
  if (r.never) return 'Noch nie eingetragen';
  const d = (r.due! - Date.now()) / DAY;
  if (r.state === 'overdue') {
    const n = Math.max(1, Math.ceil(-d));
    return `Seit ${n} ${n === 1 ? 'Tag' : 'Tagen'} überfällig`;
  }
  const n = Math.ceil(d);
  return n <= 1 ? 'Heute oder morgen fällig' : `In ${n} Tagen fällig`;
}

/** Z. B. "Ziel 8,2 (7,8–8,6)", "Soll bis 20" oder "Ziel 0". */
export function targetText(p: Pick<WaterParam, 'decimals' | 'target_value' | 'target_min' | 'target_max'>): string {
  const f = (n: number) => fmt(n, p.decimals);
  const { target_value: tv, target_min: lo, target_max: hi } = p;
  const range = lo !== null && hi !== null ? (lo === hi ? f(lo) : `${f(lo)}–${f(hi)}`)
    : hi !== null ? `bis ${f(hi)}` : lo !== null ? `ab ${f(lo)}` : '';
  if (tv !== null) return `Ziel ${f(tv)}` + (range && range !== f(tv) ? ` (${range})` : '');
  return range ? `Soll ${range}` : '';
}
