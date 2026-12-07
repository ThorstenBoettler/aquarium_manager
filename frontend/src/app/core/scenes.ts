import { Scene, SceneAction, SceneTargets, SceneTimer, TimeMode } from './api';
import { dtf, tl } from './i18n';

/** Symbole für Szenen (24×24, nur Linien). Schlüssel wie im Backend (api_scenes.ICONS). */
export const SCENE_ICONS: Record<string, string> = {
  scene: 'M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1M15 4v4M9 10v4M17 16v4',
  wrench: 'M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z',
  moon: 'M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z',
  sun: 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4',
  palm: 'M12 22V11M12 11C9 7 5 7 3 9M12 11c3-4 7-4 9-2M12 11c-1-4-4-6-7-6M12 11c1-4 4-6 7-6M8 22h8',
  camera: 'M3 8h4l2-3h6l2 3h4v11H3zM12 10a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z',
  fish: 'M2 12c3-5 9-6 14-3l5-3v12l-5-3c-5 3-11 2-14-3zM7 11.5h.01',
  drop: 'M12 3s6 7 6 11a6 6 0 0 1-12 0c0-4 6-11 6-11z',
  pause: 'M8 5v14M16 5v14',
  leaf: 'M5 19c0-9 6-14 15-14 0 9-5 15-14 15M5 19l7-7',
  bolt: 'M13 2 4 14h7l-1 8 9-12h-7z',
  sparkle: 'M12 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2zM19 3v4M17 5h4',
};
export const sceneIcon = (k: string) => SCENE_ICONS[k] ?? SCENE_ICONS['scene'];

/** Kurzbezeichnungen der Wochentage (Mo … So) in der gewählten Sprache. */
export function weekdays(): string[] {
  const f = dtf({ weekday: 'short' });
  return [0, 1, 2, 3, 4, 5, 6].map((i) => f.format(new Date(2024, 0, 1 + i)).replace('.', ''));  // 1.1.2024 = Montag
}

export function daysText(days: number[]): string {
  const d = [...days].sort((a, b) => a - b).join();
  if (d === '0,1,2,3,4,5,6') return tl('schedules.taeglich');
  if (d === '0,1,2,3,4') return tl('scn.weekdays');
  if (d === '5,6') return tl('scn.weekend');
  const names = weekdays();
  return [...days].sort((a, b) => a - b).map((i) => names[i]).join(', ');
}

export function timeText(mode: TimeMode, time: string, offset: number): string {
  if (mode === 'fixed') return tl('scn.at_time', { t: time });
  const base = tl(mode === 'sunrise' ? 'schedules.sonnenaufgang' : 'schedules.sonnenuntergang');
  return offset ? `${base} ${offset > 0 ? '+' : '−'}${Math.abs(offset)} min` : base;
}

export function timerText(tm: SceneTimer): string {
  return `${daysText(tm.days)} ${timeText(tm.mode, tm.time, tm.offset)}`;
}

/** Eine Aktion als kurzer Text, z. B. „Filter aus“ oder „Pumpe 30 %“. */
export function actionText(a: SceneAction, targets: SceneTargets | null): string {
  switch (a.type) {
    case 'device': {
      const name = targets?.devices.find((d) => d.key === a.key)?.name ?? a.key;
      return tl(a.on ? 'scn.dev_on' : 'scn.dev_off', { name });
    }
    case 'pump': return tl('scn.pump_to', { name: targets?.pump?.name ?? tl('scn.pump'), p: a.percent });
    case 'feeding': return tl('scn.feeding_start');
    case 'waterchange': return tl(a.start ? 'scn.wc_start' : 'scn.wc_end');
  }
}

export function actionsText(s: Pick<Scene, 'actions'>, targets: SceneTargets | null): string {
  return s.actions.map((a) => actionText(a, targets)).join(' · ');
}

/** Dauer in Minuten lesbar: „30 Min.“, „2 Std.“, „1 Std. 30 Min.“ */
export function durationText(min: number): string {
  const h = Math.floor(min / 60), m = min % 60;
  if (!h) return tl('scn.min', { n: m });
  return m ? tl('scn.h_min', { h, m }) : tl('scn.h', { h });
}

/** Restzeit einer laufenden Szene, auf Minuten aufgerundet. */
export function remainingText(until: number, now: number): string {
  return durationText(Math.max(1, Math.ceil((until - now) / 60_000)));
}

/** Geräte, die beim Auslösen ausgeschaltet werden und vorher eine Rückfrage verlangen (confirm_off). */
export function needsConfirm(s: Pick<Scene, 'actions'>, targets: SceneTargets | null): string[] {
  if (!targets) return [];
  return s.actions.flatMap((a) => {
    if (a.type !== 'device' || a.on) return [];
    const d = targets.devices.find((x) => x.key === a.key);
    return d?.confirm_off ? [d.name] : [];
  });
}
