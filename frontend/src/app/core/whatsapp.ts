import { WaStatus } from './api';
import { tl } from './i18n';

/** WhatsApp über OpenWA (2.29.0): Empfänger-Vorschau und Statustexte für die Einstellungen. */
export type WaTarget = { kind: 'phone' | 'group' | 'lid'; chat: string } | { error: string };

const COUNTRY = 'wa.err_country';

/**
 * Empfänger, wie der Server ihn speichern wird (gleiche Regeln wie app/whatsapp.normalize_target):
 * +49 171 1234567 → 491711234567@c.us, Gruppen-ID → …@g.us. Leer = null. Fehler als Übersetzungsschlüssel.
 */
export function waTarget(raw: string | null | undefined): WaTarget | null {
  const v = String(raw ?? '').trim();
  if (!v) return null;
  if (v.toLowerCase().includes('chat.whatsapp.com')) return { error: 'wa.err_invite' };
  if (v.includes('@')) {
    const at = v.indexOf('@');
    const local = v.slice(0, at);
    let host = v.slice(at + 1).toLowerCase();
    if (host === 's.whatsapp.net') host = 'c.us';
    if (!['c.us', 'g.us', 'lid'].includes(host) || !/^\d+(-\d+)?$/.test(local)) return { error: 'wa.err_format' };
    if (host === 'c.us') { const e = phoneError(local); if (e) return { error: e }; }
    return { kind: host === 'c.us' ? 'phone' : host === 'g.us' ? 'group' : 'lid', chat: `${local}@${host}` };
  }
  if (/^\d{6,}-\d{6,}$/.test(v)) return { kind: 'group', chat: `${v}@g.us` };
  const compact = v.replace('(0)', '').replace(/[\s()/.-]/g, '');
  let digits: string;
  if (compact.startsWith('+')) digits = compact.slice(1);
  else if (compact.startsWith('00')) digits = compact.slice(2);
  else if (compact.startsWith('0')) return { error: COUNTRY };
  else digits = compact;
  if (!/^\d+$/.test(digits)) return { error: 'wa.err_format' };
  if (digits.length > 15) return { kind: 'group', chat: `${digits}@g.us` };
  const e = phoneError(digits);
  return e ? { error: e } : { kind: 'phone', chat: `${digits}@c.us` };
}

function phoneError(digits: string): string | null {
  if (digits.startsWith('0')) return COUNTRY;
  return digits.length < 7 || digits.length > 15 ? 'wa.err_length' : null;
}

/** Zeile unter dem Empfänger-Feld, z. B. „Wird gesendet an: Telefonnummer +491711234567“. */
export function waTargetText(raw: string | null | undefined, groupName?: string | null): { text: string; ok: boolean } | null {
  const t = waTarget(raw);
  if (!t) return null;
  if ('error' in t) return { text: tl(t.error), ok: false };
  const n = t.chat.split('@')[0];
  if (t.kind === 'phone') return { text: tl('wa.to_phone', { n: '+' + n }), ok: true };
  if (t.kind === 'group') return { text: tl('wa.to_group', { n: groupName || t.chat }), ok: true };
  return { text: tl('wa.to_lid', { n: t.chat }), ok: true };
}

/** Zustand der gespeicherten Verbindung in einer Zeile; `bad` = als Warnung anzeigen. */
export function waStatusText(st: WaStatus, when: (ms: number) => string): { text: string; bad: boolean } | null {
  if (!st.enabled) return null;
  if (st.ok === true) {
    const who = [st.name ? `„${st.name}“` : '', st.phone ? `+${st.phone}` : ''].filter(Boolean).join(' · ');
    return { text: tl('wa.state_ok', { who: who ? ` (${who})` : '', t: st.checked ? when(st.checked) : '–' }), bad: false };
  }
  if (st.ok === false) return { text: tl('wa.state_bad', { t: st.since ? when(st.since) : '–', e: st.error ?? '' }), bad: true };
  return { text: tl('wa.state_unknown'), bad: false };
}

/** Ergebnis einer Nachricht in der Liste „Letzte Nachrichten“. */
export const waStateText = (state: string) => tl('wa.msg_' + (['sent', 'retry', 'failed', 'unclear', 'test'].includes(state) ? state : 'failed'));
