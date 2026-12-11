import { Injectable, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { ApiService, WcMarker, WcMarkers, fmt } from './api';
import { dtf, tl } from './i18n';

const KEY = 'aq.wcMarkers';
const EMPTY: WcMarkers = { changes: [], periods: [], mode: false };

/** Schalter „Wasserwechsel in Diagrammen“ (gilt für alle Diagramme, im Browser gespeichert, Standard an). */
@Injectable({ providedIn: 'root' })
export class WaterChangeMarkers {
  private api = inject(ApiService);
  private readonly wanted = signal(read());
  readonly show = this.wanted.asReadonly();

  toggle() {
    const v = !this.wanted();
    this.wanted.set(v);
    try { localStorage.setItem(KEY, v ? '1' : '0'); } catch { /* egal */ }
  }

  /** Eingetragene Wechsel und (mit `periods`) Zeiträume des Wasserwechsel-Modus; Fehler = nichts anzeigen. */
  load(start: number, end: number, periods = true): Promise<WcMarkers> {
    return firstValueFrom(this.api.waterChangeMarkers(start, end, periods)).catch(() => EMPTY);
  }
}

function read(): boolean {
  try { return localStorage.getItem(KEY) !== '0'; } catch { return true; }
}

const css = (name: string, fallback: string) =>
  (typeof document !== 'undefined' && getComputedStyle(document.documentElement).getPropertyValue(name).trim()) || fallback;
/** Farbe der Wasserwechsel (Linie, Tropfen, Tooltip) bzw. des Modus-Bands, passend zum Hell/Dunkel-Thema. */
export const wcColor = () => css('--water', '#5b8cff');
export const wcBandColor = () => css('--water-band', 'rgba(91, 140, 255, 0.16)');

/** Tropfen als ECharts-Symbol (Spitze oben). */
const DROP = 'path://M12 2C12 2 5 10.2 5 14.6A7 7 0 0 0 19 14.6C19 10.2 12 2 12 2Z';
/** Kennung der Wasserwechsel-Markierungen im Diagramm (Tagebuch-Markierungen haben nur die Zahl). */
const PREFIX = 'wc:';

/** Menge eines Wechsels als Text, z. B. „112,5 Liter (25 %)“. */
export function wcAmount(m: Pick<WcMarker, 'liters' | 'percent'>): string {
  const l = m.liters !== null ? tl('wc.liter', { n: fmt(m.liters, m.liters % 1 ? 1 : 0) }) : '';
  const p = m.percent !== null ? `${fmt(m.percent, m.percent % 1 ? 1 : 0)} %` : '';
  return l && p ? `${l} (${p})` : l || p;
}

/** Wechsel in der Nähe eines Zeitpunkts (für den Tooltip). */
export function wcNear(changes: WcMarker[], t: number, tolerance: number): WcMarker[] {
  return changes.filter((m) => Math.abs(m.t - t) <= tolerance);
}

/** Modus-Zeitraum, in dem `t` liegt. */
export function wcPeriodAt(periods: [number, number][], t: number): [number, number] | undefined {
  return periods.find(([a, b]) => a <= t && t <= b);
}

/** Tooltip-Zeilen (HTML, Notiz maskiert): Modus-Zeitraum unter dem Mauszeiger und Wechsel in der Nähe. */
export function wcTooltip(changes: WcMarker[], period?: [number, number]): string {
  const hm = dtf({ hour: '2-digit', minute: '2-digit' });
  const dot = `<span style="color:${wcColor()}">●</span>`;
  let out = period ? `<br/>${dot} ${esc(tl('wcm.mode_span', { from: hm.format(period[0]), to: hm.format(period[1]) }))}` : '';
  for (const m of changes) {
    const amount = wcAmount(m);
    out += `<br/>${dot} ${esc(tl('wcm.title'))}${amount ? ' ' + esc(amount) : ''}${m.note ? ' · ' + esc(m.note) : ''}`;
  }
  return out;
}

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!);

/** Senkrechte, durchgezogene Linien mit Tropfen; Klick liefert die ID des Wechsels (siehe markTarget). */
export function wcSeries(changes: WcMarker[], compact = false): object[] {
  if (!changes.length) return [];
  const color = wcColor();
  return [{
    type: 'line', data: [], name: tl('wcm.title'), z: 4,
    markLine: {
      symbol: ['none', DROP], symbolSize: compact ? [8, 10] : [11, 14], symbolRotate: 0, animation: false,
      label: { show: false },
      emphasis: { label: { show: true, position: 'insideEndTop', formatter: '{b}', color: 'inherit', fontWeight: 600 }, lineStyle: { width: 2.5 } },
      data: changes.map((m) => ({
        xAxis: m.t, name: [tl('wcm.title'), wcAmount(m)].filter(Boolean).join(' '), id: PREFIX + m.id,
        lineStyle: { color, type: 'solid', width: 1.25, opacity: 0.7 },
        itemStyle: { color },
      })),
    },
  }];
}

/** Hellblaues Band über die volle Höhe je Zeitraum des Wasserwechsel-Modus (liegt hinter der Kurve). */
export function wcBandSeries(periods: [number, number][]): object[] {
  if (!periods.length) return [];
  return [{
    type: 'line', data: [], silent: true, name: tl('wcm.mode'), z: 1,
    markArea: { silent: true, itemStyle: { color: wcBandColor() }, data: periods.map(([a, b]) => [{ xAxis: a }, { xAxis: b }]) },
  }];
}

/** Was ein Klick im Diagramm getroffen hat: Tagebucheintrag oder Wasserwechsel (oder nichts). */
export function markTarget(p: { componentType?: string; data?: { id?: unknown } }): { kind: 'journal' | 'wc'; id: number } | null {
  if (p.componentType !== 'markLine' || p.data?.id == null) return null;
  const raw = String(p.data.id);
  const wc = raw.startsWith(PREFIX);
  const id = Number(wc ? raw.slice(PREFIX.length) : raw);
  return Number.isFinite(id) && id > 0 ? { kind: wc ? 'wc' : 'journal', id } : null;
}
