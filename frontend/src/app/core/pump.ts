import { locale, tl } from './i18n';
import type { DeviceScheduleBrief, PumpInfo, PumpMode, SmartDriftInfo, SmartDriftTest } from './api';

/** Hinweis zur Strömungspumpe in der Steuerung; alarm = rot umrandet */
export interface PumpNote { text: string; alarm?: boolean }

/** Strömungsmodi der SmartDrift in der Reihenfolge des Adapters (control.mode 0–3) */
export const PUMP_MODES: readonly PumpMode[] = ['classic', 'sine', 'random', 'constant'];

/** Kleinste Frequenz der SmartDrift; darunter hebt die Pumpe selbst an */
export const FREQ_MIN = 5;

/** Kurzwahl-Werte für die Frequenz */
export const FREQ_PRESETS: readonly number[] = [5, 25, 50, 75, 100];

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

/** Name eines Strömungsmodus (wie in der Aqua-Medic-App) */
export function modeName(m: PumpMode | null | undefined): string {
  return m ? tl('pump.mode_' + m) : '–';
}

/** Läuft gerade das Spülprogramm des Adapters? */
export function rinsing(d: SmartDriftInfo | null | undefined): boolean {
  return !!d && d.connected && d.program_key === 'rinse';
}

/** Läuft ein Programm des Adapters (Spülen bzw. Füttern)? Dann sind Modus, Strömung und Frequenz gesperrt. */
export function programRunning(d: SmartDriftInfo | null | undefined): boolean {
  return !!d && d.connected && !!d.program_key;
}

/** Zeile unter „Spülen starten“: was das Programm tut (Leistung und Dauer aus der Instanz, falls lesbar) */
export function rinseInfo(d: SmartDriftInfo): string {
  return d.rinse ? tl('pump.rinse_info', { flow: d.rinse.flow, min: d.rinse.minutes }) : tl('pump.rinse_info_unknown');
}

/** Was nach dem Spülen zurückkommt */
export function rinseBack(d: SmartDriftInfo): string {
  const r = d.restore;
  if (!r) return tl('pump.rinse_back_unknown');
  if (!r.power) return tl('pump.rinse_back_off');
  return tl('pump.rinse_back', { mode: modeName(r.mode), flow: r.flow, f: r.frequency });
}

/** Uhrzeit des Programmendes, z. B. „18:42“ */
export function endsAtText(ms: number): string {
  return new Date(ms).toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit' });
}

/** Restzeit als m:ss (bzw. h:mm:ss) aus dem Ende in Serverzeit */
export function remainingClock(endsAt: number, serverNow: number): string {
  const s = Math.max(0, Math.round((endsAt - serverNow) / 1000));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = String(s % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`;
}

/** Zustand der SmartDrift, soweit er für die Steuerung wichtig ist (Verbindung, Fehler, eigene Programme der Pumpe). */
export function pumpNotes(p: PumpInfo, sched?: DeviceScheduleBrief | null): PumpNote[] {
  const d = p.device;
  if (!d || !d.known) return []; // noch nicht gelesen bzw. ioBroker weg: das meldet die Seite schon
  if (!d.found) return [{ text: tl('pump.n_not_found', { inst: d.instance }), alarm: true }];
  if (!d.connected) return [{ text: tl('pump.n_offline', { inst: d.instance }), alarm: true }];
  const out: PumpNote[] = [];
  if (d.faults.length) out.push({ text: tl('pump.n_faults', { list: d.faults.join(', ') }), alarm: true });
  if (d.feed) out.push({ text: tl('pump.n_feed') });
  // Betrieb „Pumpe“ (2.31.0): die Zeile zum Zeitplan der Pumpe steht unten in der Karte
  if (d.timer && !sched) out.push({ text: tl('pump.n_timer') });
  if (d.program_key === 'rinse') out.push({ text: tl('pump.n_rinse') });
  else if (d.program) out.push({ text: tl('pump.n_program', { p: d.program }) });
  return out;
}

/**
 * Rote Meldungen zur SmartDrift für die Übersicht (2.30.2): Instanz fehlt, Pumpe nicht verbunden, Fehler der Pumpe.
 * Wie in der Steuerung sofort und ohne Verzögerung; ist ioBroker weg (known false), meldet das die Übersicht schon.
 */
export function pumpAlerts(p: PumpInfo | null | undefined, sched?: DeviceScheduleBrief | null): string[] {
  const d = p?.device;
  if (!p || !d || !d.known) return [];
  if (!d.found) return [tl('pump.d_not_found', { name: p.name, inst: d.instance })];
  if (!d.connected) return [tl('pump.d_offline', { name: p.name, inst: d.instance })];
  const out = d.faults.length ? [tl('pump.d_faults', { name: p.name, list: d.faults.join(', ') })] : [];
  const off = deviceScheduleOff(sched);
  if (off) out.push(tl(off === 'empty' ? 'pdev.d_empty' : 'pdev.d_off', { name: p.name }));
  return out;
}

/** Zeitplan der Pumpe gewählt, läuft aber nicht, obwohl nichts ihn übersteuert ('off'), bzw. ist leer ('empty'). */
export function deviceScheduleOff(s: DeviceScheduleBrief | null | undefined): 'off' | 'empty' | null {
  if (!s || !s.connected) return null;
  if (s.empty) return 'empty';
  return !s.timer && !s.override && !s.hold ? 'off' : null;
}

/** Ergebnis von „Adapter prüfen“ in den Einstellungen; beginnt mit ✓ bzw. ✗. */
export function smartDriftTestText(r: SmartDriftTest): string {
  if (!r.ok) return `✗ ${r.error ?? ''}`;
  if (r.demo) return tl('pump.t_demo');
  const parts = [r.power === false ? tl('pump.t_off') : tl('pump.t_on', { p: Math.round(r.speed ?? 0) })];
  if (r.mode) parts.push(tl('pump.t_mode', { m: modeName(r.mode), f: Math.round(r.frequency ?? 0) }));
  if (r.timer) parts.push(tl('pump.t_timer'));
  if (r.feed) parts.push(tl('pump.t_feed'));
  if (r.program) parts.push(tl('pump.t_program', { p: r.program }));
  if (r.rinse) parts.push(tl('pump.t_rinse', { flow: r.rinse.flow, min: r.rinse.minutes }));
  if (r.faults?.length) parts.push(tl('pump.t_faults', { list: r.faults.join(', ') }));
  return tl('pump.t_ok', { list: parts.join(', ') });
}
