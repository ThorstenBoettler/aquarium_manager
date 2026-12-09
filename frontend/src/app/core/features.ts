import { ALL_FEATURES, Feature, Features } from './api';

/** Schalter vom Server; fehlt einer (älterer Server), gilt er als eingeschaltet. */
export function featuresFrom(raw?: Partial<Features> | null): Features {
  return { ...ALL_FEATURES, ...(raw ?? {}) };
}

export interface NavItem { path: string; label: string; icon: string; feature?: Feature }

export const STOCK_NAV: NavItem = { path: '/tagebuch/bestand', label: 'nav.stock',
  icon: 'M3 12c3-4 7-5 11-5 3 0 5 2 7 5-2 3-4 5-7 5-4 0-8-1-11-5zM3 12l-1-4M3 12l-1 4M16 11h.01' };

/** Menü ohne ausgeschaltete Funktionen. Tagebuch aus, Bestand an: Der Bestand übernimmt den Platz des Tagebuchs. */
export function visibleNav(items: NavItem[], on: (f: Feature) => boolean): NavItem[] {
  return items.flatMap((i) => {
    if (i.feature === 'journal' && !on('journal')) return on('stock') ? [STOCK_NAV] : [];
    return !i.feature || on(i.feature) ? [i] : [];
  });
}

/** Am Handy stehen diese Seiten unten in der Leiste (in dieser Reihenfolge), alle übrigen unter „Mehr“. */
export const MOBILE_MAIN = ['/', '/steuerung', '/wasser', '/verlauf'];

export function splitNav(items: NavItem[], main: string[] = MOBILE_MAIN): { main: NavItem[]; more: NavItem[] } {
  return {
    main: main.flatMap((p) => items.filter((i) => i.path === p)),
    more: items.filter((i) => !main.includes(i.path)),
  };
}

/** Gehört die Adresse zu diesem Menüpunkt? Die Übersicht nur exakt, sonst auch Unterseiten und Parameter. */
export function navActive(url: string, path: string): boolean {
  const u = url.split('#')[0];
  if (path === '/') return u === '/' || u.startsWith('/?');
  return u === path || u.startsWith(path + '/') || u.startsWith(path + '?');
}
