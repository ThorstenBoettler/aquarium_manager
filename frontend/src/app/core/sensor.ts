import { SensorTestResult, fmtT } from './api';
import { tl } from './i18n';
import { uSym } from './units';

/** Sensorüberwachung (2.27.0): Texte für Übersicht, Diagramm und Einstellungen. */
const CAUSES = new Set(['offline', 'unreachable', 'read', 'implausible', 'silent']);

/** Ursache eines Sensorausfalls als Text, z. B. „Shelly offline“. */
export const sensorCauseText = (cause: string | null | undefined) =>
  tl(cause && CAUSES.has(cause) ? 'sensor.cause_' + cause : 'sensor.cause_other');

/** Ergebnis von „Überwachung testen“ in einer Zeile, z. B. „✓ 24,9 °C direkt vom Shelly · ioBroker 24,9 °C · online · Lebenszeichen vor 9 s“. */
export function sensorTestText(r: SensorTestResult): string {
  const deg = (v: unknown) => `${fmtT(Number(v))} ${uSym()}`;
  const age = (n: number) => (n < 120 ? tl('sys.age_s', { n }) : tl('sys.age_min', { n: Math.round(n / 60) }));
  const parts: string[] = [];
  if (r.direct) parts.push(r.direct.ok ? tl('sensor.t_direct', { v: deg(r.direct.value) }) : tl('sensor.t_direct_bad', { e: r.direct.error ?? '' }));
  if (r.iobroker_error) parts.push(r.iobroker_error);
  else {
    if (r.temp) parts.push(r.temp.value != null ? tl(r.temp.ok ? 'sensor.t_io' : 'sensor.t_io_bad', { v: deg(r.temp.value) }) : tl('sensor.t_io_err', { e: r.temp.error ?? '' }));
    if (r.online) parts.push(r.online.ok ? tl('sensor.t_online') : tl('sensor.t_online_bad', { e: r.online.error ?? '' }));
    if (r.heartbeat) parts.push(r.heartbeat.age_s != null ? tl(r.heartbeat.ok ? 'sensor.t_hb' : 'sensor.t_hb_old', { age: age(r.heartbeat.age_s) }) : tl('sensor.t_hb_err', { e: r.heartbeat.error ?? '' }));
  }
  return `${r.ok ? '✓' : '✗'} ${parts.join(' · ')}`;
}
