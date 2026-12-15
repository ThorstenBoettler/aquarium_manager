import { Injectable, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { AlarmMarker, ApiService, fmtT } from './api';
import { dtf, tl } from './i18n';
import { uSym } from './units';
import { sensorCauseText } from './sensor';

const KEY = 'aq.alarmMarkers';

/** Schalter „Alarme in Diagrammen“ (im Browser gespeichert, Standard an). */
@Injectable({ providedIn: 'root' })
export class AlarmMarkers {
  private api = inject(ApiService);
  private readonly wanted = signal(read());
  readonly show = this.wanted.asReadonly();

  toggle() {
    const v = !this.wanted();
    this.wanted.set(v);
    try { localStorage.setItem(KEY, v ? '1' : '0'); } catch { /* egal */ }
  }

  /** Alarm-Abschnitte im Zeitraum; Fehler = nichts anzeigen. */
  load(start: number, end: number): Promise<AlarmMarker[]> {
    return firstValueFrom(this.api.alarmMarkers(start, end)).then((r) => r.alarms).catch(() => []);
  }
}

function read(): boolean {
  try { return localStorage.getItem(KEY) !== '0'; } catch { return true; }
}

const css = (name: string, fallback: string) =>
  (typeof document !== 'undefined' && getComputedStyle(document.documentElement).getPropertyValue(name).trim()) || fallback;

/** Temperaturalarm (rot) oder Störung (grau: Sensor, Verbindung, Heizung). */
export const isTempAlarm = (a: Pick<AlarmMarker, 'kind'>) => a.kind === 'temp';

/** Bandfarbe: Temperatur „knapp“ hell, „Alarm“ kräftiger; Störungen grau. */
export function alarmBandColor(a: Pick<AlarmMarker, 'kind' | 'level'>): string {
  if (!isTempAlarm(a)) return css('--fault-band', 'rgba(160, 172, 186, 0.2)');
  return a.level >= 2 ? css('--alarm-band-strong', 'rgba(255, 122, 112, 0.28)') : css('--alarm-band', 'rgba(255, 122, 112, 0.13)');
}
/** Farbe des Punkts im Tooltip. */
export const alarmDotColor = (a: Pick<AlarmMarker, 'kind'>) => (isTempAlarm(a) ? css('--alarm', '#ff7a70') : css('--muted', '#8db3b8'));
/** Kräftiger Streifen am oberen Rand: macht auch schmale Bänder sichtbar und „knapp“ von einer Störung unterscheidbar. */
function alarmStrip(a: Pick<AlarmMarker, 'kind' | 'level'>): { color: string; opacity: number } {
  if (!isTempAlarm(a)) return { color: css('--muted', '#8db3b8'), opacity: 0.8 };
  return { color: css('--alarm', '#ff7a70'), opacity: a.level >= 2 ? 1 : 0.55 };
}

/** Name des Alarms, z. B. „Temperatur zu niedrig (Alarm)“ oder „ioBroker nicht erreichbar“. */
export function alarmTitle(a: Pick<AlarmMarker, 'key' | 'level' | 'dir'>): string {
  switch (a.key) {
    case 'temp': return tl(a.dir === 'high' ? 'alm.temp_high' : 'alm.temp_low', { level: tl(a.level >= 2 ? 'alm.level2' : 'alm.level1') });
    case 'temp:stale': return tl('alm.stale');
    case 'temp:sensor': return tl('alm.sensor', { cause: sensorCauseText(a.dir) });
    case 'temp:link': return tl('alm.link');
    case 'down:influx': return tl('alm.influx');
    case 'down:iobroker': return tl('alm.iobroker');
    case 'failsafe': return tl('alm.failsafe');
    case 'heating:no_data': return tl('alm.heat_nodata');
    case 'heating:runtime': return tl('alm.heat_runtime');
    default: return a.key;
  }
}

/** Zeitraum als Text: „03:12–05:40“, über Mitternacht mit Datum, laufend „seit 03:12“. */
export function alarmSpan(a: Pick<AlarmMarker, 'start' | 'end' | 'running'>): string {
  const hm = dtf({ hour: '2-digit', minute: '2-digit' });
  const dhm = dtf({ day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
  const day = dtf({ year: 'numeric', month: '2-digit', day: '2-digit' });
  const sameDay = day.format(a.start) === day.format(a.end);
  if (a.running) return tl('alm.since', { from: (sameDay ? hm : dhm).format(a.start) });
  return sameDay ? `${hm.format(a.start)}–${hm.format(a.end)}` : `${dhm.format(a.start)}–${dhm.format(a.end)}`;
}

/** Abschnitte, in denen `t` liegt. */
export function alarmsAt(alarms: AlarmMarker[], t: number): AlarmMarker[] {
  return alarms.filter((a) => a.start <= t && t <= a.end);
}

/** Tooltip-Zeilen (HTML) für die Abschnitte unter dem Mauszeiger. */
export function alarmTooltip(alarms: AlarmMarker[]): string {
  let out = '';
  for (const a of alarms) {
    const parts = [`${alarmTitle(a)} ${alarmSpan(a)}`];
    if (a.kind === 'temp' && a.peak != null) {
      parts.push(tl(a.dir === 'high' ? 'alm.highest' : 'alm.lowest', { v: `${fmtT(a.peak)} ${uSym()}` }));
    }
    if (a.ended === 'pause') parts.push(tl('alm.paused'));
    out += `<br/><span style="color:${alarmDotColor(a)}">●</span> ${esc(parts.join(', '))}`;
  }
  return out;
}

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!);

/** Anzahl Alarme und Störungen für die Legende; ein Stufenwechsel („knapp“ → „Alarm“) zählt nicht als neuer Alarm. */
export function alarmCounts(alarms: AlarmMarker[]): { alarms: number; faults: number } {
  let temp = 0, faults = 0;
  for (const a of alarms) {
    const continued = alarms.some((p) => p !== a && p.key === a.key && p.ended === 'change' && p.end === a.start);
    if (continued) continue;
    if (isTempAlarm(a)) temp++; else faults++;
  }
  return { alarms: temp, faults };
}

/**
 * Bänder über die volle Höhe (hinter der Kurve), auf den Bereich der Kurve `[lo, hi]` begrenzt, damit ein Alarm,
 * der vor dem ersten Messpunkt begann, die Zeitachse nicht streckt. Mit `strip` ([von, bis] auf der y-Achse) kommt
 * je Abschnitt ein kräftiger Streifen am oberen Rand dazu.
 */
export function alarmBandSeries(alarms: AlarmMarker[], range?: [number, number], strip?: [number, number]): object[] {
  const data = alarms.flatMap((a) => {
    const from = range ? Math.max(a.start, range[0]) : a.start;
    const to = range ? Math.min(a.end, range[1]) : a.end;
    if (to <= from) return [];
    const band = [{ xAxis: from, itemStyle: { color: alarmBandColor(a) } }, { xAxis: to }];
    return strip ? [band, [{ xAxis: from, yAxis: strip[0], itemStyle: alarmStrip(a) }, { xAxis: to, yAxis: strip[1] }]] : [band];
  });
  if (!data.length) return [];
  return [{ type: 'line', data: [], silent: true, name: tl('alm.markers'), z: 1, markArea: { silent: true, data } }];
}
