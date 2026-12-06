import { SupplyItem } from './api';
import { locale, tl } from './i18n';

type Status = Pick<SupplyItem, 'state' | 'expiry' | 'quantity' | 'unit' | 'days_left'> & { enabled?: boolean; rate_per_day?: number | null; mode?: SupplyItem['mode'] };

/** Menge ohne überflüssige Nachkommastellen, z. B. „12,5“. */
export const qty = (n: number) => n.toLocaleString(locale(), { maximumFractionDigits: 2 });

/** Ampelstufe, Abzeichen und kurzer Text („Noch 40 g, reicht etwa 5 Tage“) für Vorratsartikel. */
export function supplyStatus(x: Status): { level: 'ok' | 'warn' | 'alarm'; badge: string; text: string } {
  if (x.enabled === false) return { level: 'ok', badge: '', text: '' };
  const parts: string[] = [];
  let level: 'ok' | 'warn' | 'alarm' = 'ok';
  let badge = '';
  if (x.state === 'empty') { level = 'alarm'; badge = tl('sup.badge_empty'); parts.push(tl('sup.st_empty')); }
  else if (x.state === 'low') {
    level = 'warn'; badge = tl('sup.badge_low');
    parts.push(x.days_left !== null ? tl('sup.st_low_days', { q: qty(x.quantity), u: x.unit, n: Math.max(1, Math.floor(x.days_left)) })
      : tl('sup.st_low', { q: qty(x.quantity), u: x.unit }));
  }
  if (x.expiry === 'expired') { level = 'alarm'; badge ||= tl('sup.badge_expired'); parts.push(tl('sup.st_expired')); }
  else if (x.expiry === 'soon') { if (level === 'ok') level = 'warn'; badge ||= tl('sup.badge_expiry'); parts.push(tl('sup.st_expiry')); }
  return { level, badge, text: parts.join(', ') };
}

/** Reichweite, z. B. „reicht etwa 19 Tage“. */
export function rangeText(x: Pick<SupplyItem, 'quantity' | 'days_left' | 'rate_per_day' | 'mode' | 'enabled'>): string {
  if (x.quantity <= 0) return tl('sup.st_empty');
  if (x.days_left === null) return x.mode === 'manual' ? tl('sup.range_unknown_manual') : tl('sup.range_unknown');
  if (x.days_left > 365) return tl('sup.range_year');
  return tl('sup.range_days', { n: Math.max(0, Math.floor(x.days_left)) });
}
