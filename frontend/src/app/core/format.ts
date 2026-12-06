import { Reminder, WaterParam, fmt } from './api';
import { tl } from './i18n';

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
  if (days < 1) return tl('format.today');
  if (days === 1) return tl('format.yesterday');
  if (days <= 60) return tl('format.days_ago', { n: days });
  return tl('format.weeks_ago', { n: Math.round(days / 7) });
}

export function remText(r: Reminder | null): string {
  if (!r) return '';
  if (r.never) return tl('format.never');
  const d = (r.due! - Date.now()) / DAY;
  if (r.state === 'overdue') {
    const n = Math.max(1, Math.ceil(-d));
    return tl('format.overdue', { n });
  }
  const n = Math.ceil(d);
  return n <= 1 ? tl('format.soon') : tl('format.due_in', { n });
}

/** Z. B. "Ziel 8,2 (7,8–8,6)", "Soll bis 20" oder "Ziel 0". */
export function targetText(p: Pick<WaterParam, 'decimals' | 'target_value' | 'target_min' | 'target_max'>): string {
  const f = (n: number) => fmt(n, p.decimals);
  const { target_value: tv, target_min: lo, target_max: hi } = p;
  const range = lo !== null && hi !== null ? (lo === hi ? f(lo) : `${f(lo)}–${f(hi)}`)
    : hi !== null ? tl('format.up_to', { v: f(hi) }) : lo !== null ? tl('format.from', { v: f(lo) }) : '';
  if (tv !== null) return tl('format.target', { v: f(tv) }) + (range && range !== f(tv) ? ` (${range})` : '');
  return range ? tl('format.range', { v: range }) : '';
}
