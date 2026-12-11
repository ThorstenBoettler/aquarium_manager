import { Controls, DeviceInfo } from './api';
import { tl } from './i18n';

export type Mode = 'waterchange' | 'feeding';

/** Was beim Wasserwechsel bzw. Füttern umgeschaltet wird, als kurzer Satz (leer = nichts eingestellt). */
export function modeText(c: Controls, mode: Mode): string {
  const names = c.devices.filter((d) => (mode === 'waterchange' ? d.off_waterchange : d.off_feeding)).map((d) => d.name);
  const pct = c.pump ? (mode === 'waterchange' ? c.pump.waterchange_percent : c.pump.feeding_percent) : null;
  const parts: string[] = [];
  if (names.length) parts.push(tl('modes.off_list', { list: names.join(', ') }));
  if (c.pump && pct !== null && pct !== undefined) parts.push(tl('modes.pump_to', { name: c.pump.name, p: pct }));
  return parts.join(' ');
}

/** Hinweis am Gerät, solange Wasserwechsel oder Fütterung es halten. */
export function holdText(d: Pick<DeviceInfo, 'hold' | 'on'>): string {
  if (!d.hold) return '';
  const mode = tl(d.hold === 'waterchange' ? 'modes.waterchange' : 'modes.feeding');
  return tl(d.on ? 'modes.hold_manual' : 'modes.hold_off', { mode });
}
