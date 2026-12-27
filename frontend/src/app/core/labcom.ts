import { LabcomMapping, LabcomParameter, LabcomStatus, LabcomValue, fmt } from './api';
import { dtf, lang, tl } from './i18n';

/** Wasserwerte aus der LabCom-Cloud (2.32.0): Texte für die Seite Wasserwerte und die Einstellungen. */

/** Uhrzeit, an anderen Tagen mit Datum davor. */
export function clock(ms: number, now = Date.now()): string {
  const time = dtf({ hour: '2-digit', minute: '2-digit' }).format(ms);
  return new Date(ms).toDateString() === new Date(now).toDateString() ? time : `${dtf({ day: '2-digit', month: '2-digit' }).format(ms)} ${time}`;
}

/** Zeile über den Wasserwerten, z. B. „LabCom (Aquarium): zuletzt abgerufen 20:41“; null = LabCom ist aus. */
export function labStatusText(s: LabcomStatus): { text: string; bad: boolean } | null {
  if (!s.enabled) return null;
  const n = s.account_name ? `LabCom (${s.account_name})` : 'LabCom';
  if (s.ok === null) return { text: `${n}: ${tl('lab.state_wait')}`, bad: false };
  if (s.ok) return { text: `${n}: ${tl('lab.state_ok', { t: clock(s.success ?? s.checked ?? Date.now()) })}`, bad: false };
  const last = s.success ? ' ' + tl('lab.state_last', { t: clock(s.success) }) : '';
  return { text: `${n}: ${s.error ?? ''}${last}`, bad: true };
}

/** Zusatz hinter dem Alter eines Werts: „ · LabCom“, bei UnderRange als 0 mit Hinweis; '' = nicht aus LabCom. */
export function labSource(v: LabcomValue | null | undefined): string {
  if (!v?.current) return '';
  return ' · LabCom' + (v.under ? `, ${tl('lab.below_range')}` : '');
}

/** Hinweis auf der Kachel, wenn die neueste LabCom-Messung keinen brauchbaren Wert hat. */
export function labIssueText(v: LabcomValue | null | undefined, ago: (ms: number) => string): string {
  if (!v?.issue || v.issue === 'empty') return '';
  if (v.issue === 'unit') return tl('lab.issue_unit', { u: v.unit });
  return tl('lab.issue_' + v.issue, { d: v.issue_t ? ago(v.issue_t) : '' });
}

/** Beispiel zum Skalierungsfaktor mit dem letzten Messwert, z. B. „aus 5,2 werden 10,4 °dH“; '' = nichts zu zeigen. */
export function labScaleExample(p: LabcomParameter, m: LabcomMapping, target: { key: string; unit: string; decimals: number }): string {
  const f = m.factor ?? p.factors[target.key] ?? null;
  if (p.value === null || f === null || !(m.scale > 0) || m.scale === 1) return '';
  const v = p.value * f;
  return tl('lab.scale_example', { a: fmt(v, target.decimals), b: fmt(v * m.scale, target.decimals) + (target.unit ? ' ' + target.unit : '') });
}

/** Zahl für ein Eingabefeld in der Schreibweise der Sprache, ohne Runden. */
export function plainNum(v: number): string {
  return lang() === 'de' ? String(v).replace('.', ',') : String(v);
}

export type LabPreview = { value: string; range: string; needsFactor: boolean };

/** Vorschau einer Zuordnung: letzter Messwert und Grenzwerte in der Einheit der App. */
export function labPreview(p: LabcomParameter, m: LabcomMapping, target: { key: string; unit: string; decimals: number },
  ago: (ms: number) => string): LabPreview {
  const f = m.factor ?? p.factors[target.key] ?? null;
  const conv = (v: number) => fmt(v * (f ?? 1), target.decimals);
  const unit = target.unit ? ' ' + target.unit : '';
  const when = p.t ? `, ${ago(p.t)}` : '';
  let value = '';
  if (p.value === null) value = tl('lab.no_number');
  else if (f === null) value = `${fmt(p.value, target.decimals)} ${p.unit}${when}`;
  else if (f === 1) value = `${conv(p.value)}${unit}${when}`;
  else value = `${fmt(p.value, p.value >= 100 ? 0 : 2)} ${p.unit} = ${conv(p.value)}${unit}${when}`;
  const range = f === null || (p.min === null && p.max === null) ? ''
    : p.min !== null && p.max !== null ? `${conv(p.min)}–${conv(p.max)}${unit}`
      : p.max !== null ? tl('format.up_to', { v: conv(p.max) + unit }) : tl('format.from', { v: conv(p.min!) + unit });
  return { value, range, needsFactor: f === null };
}
