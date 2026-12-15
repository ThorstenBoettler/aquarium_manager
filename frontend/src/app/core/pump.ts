import { tl } from './i18n';
import type { PumpInfo, SmartDriftTest } from './api';

/** Hinweis zur Strömungspumpe in der Steuerung; alarm = rot umrandet */
export interface PumpNote { text: string; alarm?: boolean }

/** Kurzwahl-Werte für die Leistung. Bei der SmartDrift (floor 30) wird aus 25 % der kleinste Wert, mit dem sie läuft. */
export function pumpPresets(min: number, max: number, floor?: number | null): number[] {
  const out: number[] = [];
  for (const v of [0, 25, 50, 75, 100]) {
    const w = floor && v > 0 && v < floor ? floor : v;
    if (w >= min && w <= max && !out.includes(w)) out.push(w);
  }
  return out;
}

/** Wert, mit dem die Pumpe bei diesem Sollwert läuft (SmartDrift: 1–29 % → 30 %). */
export function pumpRuns(percent: number, floor?: number | null): number {
  return floor && percent > 0 && percent < floor ? floor : percent;
}

/** Zustand der SmartDrift, soweit er für die Steuerung wichtig ist (Verbindung, Fehler, eigene Programme der Pumpe). */
export function pumpNotes(p: PumpInfo): PumpNote[] {
  const d = p.device;
  if (!d || !d.known) return []; // noch nicht gelesen bzw. ioBroker weg: das meldet die Seite schon
  if (!d.found) return [{ text: tl('pump.n_not_found', { inst: d.instance }), alarm: true }];
  if (!d.connected) return [{ text: tl('pump.n_offline', { inst: d.instance }), alarm: true }];
  const out: PumpNote[] = [];
  if (d.faults.length) out.push({ text: tl('pump.n_faults', { list: d.faults.join(', ') }), alarm: true });
  if (d.feed) out.push({ text: tl('pump.n_feed') });
  if (d.timer) out.push({ text: tl('pump.n_timer') });
  if (d.program) out.push({ text: tl('pump.n_program', { p: d.program }) });
  return out;
}

/** Ergebnis von „Adapter prüfen“ in den Einstellungen; beginnt mit ✓ bzw. ✗. */
export function smartDriftTestText(r: SmartDriftTest): string {
  if (!r.ok) return `✗ ${r.error ?? ''}`;
  if (r.demo) return tl('pump.t_demo');
  const parts = [r.power === false ? tl('pump.t_off') : tl('pump.t_on', { p: Math.round(r.speed ?? 0) })];
  if (r.timer) parts.push(tl('pump.t_timer'));
  if (r.feed) parts.push(tl('pump.t_feed'));
  if (r.program) parts.push(tl('pump.t_program', { p: r.program }));
  if (r.faults?.length) parts.push(tl('pump.t_faults', { list: r.faults.join(', ') }));
  return tl('pump.t_ok', { list: parts.join(', ') });
}
