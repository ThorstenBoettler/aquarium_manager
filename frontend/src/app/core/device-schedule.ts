import { tl } from './i18n';
import type { DeviceEntry, DeviceMode, DeviceStep, PumpMode, PumpProfile } from './api';
import { modeName } from './pump';

/** Eigener Zeitplan der SmartDrift (2.31.0): Texte, Farben und Hilfen für Anzeige und Editor. */

export const DEVICE_MODES: readonly DeviceMode[] = ['classic', 'sine', 'random', 'constant', 'feed', 'off'];
export const FEED_MAX = 60;
export const MAX_STEPS = 24;

export const toMin = (hhmm: string) => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5));
export const hhmm = (m: number) => `${String(Math.floor(m / 60) % 24).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;

/** Farbe je Modus (CSS-Variable bzw. Farbwert), gleich in Kurve, Liste und Legende */
export function modeColor(m: DeviceMode | 'gap' | string): string {
  switch (m) {
    case 'constant': return 'var(--accent)';
    case 'sine': return 'var(--water)';
    case 'random': return 'var(--warn)';
    case 'classic': return '#9b8cff';
    case 'feed': return '#a0acba';
    case 'gap': return 'var(--alarm)';
    default: return 'var(--muted)';
  }
}

export function deviceModeName(m: DeviceMode | 'gap' | string | null | undefined): string {
  if (m === 'feed') return tl('pdev.mode_feed');
  if (m === 'off') return tl('pdev.mode_off');
  if (m === 'gap') return tl('pdev.mode_gap');
  return modeName(m as PumpMode);
}

/** „Sine 60 %, Frequenz 40 %“ bzw. „Futterpause (10 Min.)“ */
export function entryText(e: DeviceEntry | DeviceStep | null | undefined): string {
  if (!e) return '–';
  if (e.mode === 'feed') return tl('pdev.feed_text', { n: e.minutes ?? 0 });
  if (e.mode === 'off' || e.mode === 'gap') return deviceModeName(e.mode);
  if (e.mode === 'constant') return tl('pdev.wave_constant', { m: deviceModeName(e.mode), flow: e.flow ?? 0 });
  return tl('pdev.wave_text', { m: deviceModeName(e.mode), flow: e.flow ?? 0, f: e.frequency ?? 100 });
}

/** Zeile hinter einem Schritt in der Liste */
export function stepDetail(s: DeviceStep, until: string | null): string {
  let txt: string;
  if (s.mode === 'feed') txt = tl('pdev.step_feed', { n: s.minutes ?? 0 });
  else if (s.mode === 'off') txt = s.gap ? tl('pdev.step_gap') : tl('pdev.step_off');
  else if (s.mode === 'constant') txt = `${s.flow} %`;
  else txt = tl('pdev.step_wave', { flow: s.flow ?? 0, f: s.frequency ?? 100 });
  return until ? `${txt} · ${tl('pdev.until_next_day', { t: until })}` : txt;
}

/** Index des Schritts, der zur Minute gilt (vor dem ersten Schritt gilt der letzte vom Vortag) */
export function currentStep(steps: DeviceStep[], minute: number): number {
  let idx = steps.length - 1;
  steps.forEach((s, i) => { if (toMin(s.time) <= minute) idx = i; });
  return idx;
}

export function gapText(gaps: [number, number][] | undefined): string {
  return (gaps ?? []).map(([a, b]) => `${hhmm(a)}–${hhmm(b)}`).join(', ');
}

/** Neuer Schritt im Editor (Werte wie zuletzt bzw. sinnvolle Vorgaben) */
export function newStep(time: string, like?: DeviceStep): DeviceStep {
  const base = like && like.mode !== 'feed' && like.mode !== 'off' ? like : null;
  return { time, mode: base?.mode ?? 'constant', flow: base?.flow ?? 50, frequency: base?.frequency ?? 50, minutes: 10, wave_form: base?.wave_form ?? 'pulse' };
}

/** Vorbelegung, wenn in der Pumpe noch nichts steht: der heute aktive App-Pumpenplan mit Modus und Frequenz aus der Steuerung */
export function prefillFromApp(profiles: PumpProfile[], mode: PumpMode | null | undefined, frequency: number | null | undefined, floor = 30): DeviceStep[] {
  const today = (new Date().getDay() + 6) % 7;
  const plan = profiles.find((p) => p.enabled && p.days.includes(today)) ?? profiles.find((p) => p.enabled);
  const m: PumpMode = mode ?? 'constant';
  const f = Math.round(frequency ?? 50);
  if (!plan?.steps.length) return [newStep('08:00', { time: '08:00', mode: m, flow: 60, frequency: f }), { time: '21:00', mode: 'constant', flow: floor, frequency: 100, wave_form: 'pulse' }];
  return plan.steps.map((s) => s.percent <= 0
    ? { time: s.time, mode: 'off' as DeviceMode }
    : { time: s.time, mode: m, flow: Math.max(floor, s.percent), frequency: f, minutes: 10, wave_form: 'pulse' as const });
}

/** Schritte so, wie die API sie erwartet (nur die Felder, die für den Modus zählen) */
export function cleanSteps(steps: DeviceStep[]): DeviceStep[] {
  return steps.map((s) => {
    if (s.mode === 'feed') return { time: s.time, mode: s.mode, minutes: Math.round(Number(s.minutes)) };
    if (s.mode === 'off') return { time: s.time, mode: s.mode };
    return { time: s.time, mode: s.mode, flow: Math.round(Number(s.flow)), frequency: Math.round(Number(s.frequency ?? 100)), wave_form: s.wave_form ?? 'pulse' };
  });
}
