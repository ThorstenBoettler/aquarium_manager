import { ALL_FEATURES, Feature, Features } from './api';

/** Schalter vom Server; fehlt einer (älterer Server), gilt er als eingeschaltet. */
export function featuresFrom(raw?: Partial<Features> | null): Features {
  return { ...ALL_FEATURES, ...(raw ?? {}) };
}

export interface NavItem { path: string; label: string; icon: string; desktopOnly?: boolean; feature?: Feature }

export const STOCK_NAV: NavItem = { path: '/tagebuch/bestand', label: 'nav.stock',
  icon: 'M3 12c3-4 7-5 11-5 3 0 5 2 7 5-2 3-4 5-7 5-4 0-8-1-11-5zM3 12l-1-4M3 12l-1 4M16 11h.01' };

/** Menü ohne ausgeschaltete Funktionen. Tagebuch aus, Bestand an: Der Bestand übernimmt den Platz des Tagebuchs. */
export function visibleNav(items: NavItem[], on: (f: Feature) => boolean): NavItem[] {
  return items.flatMap((i) => {
    if (i.feature === 'journal' && !on('journal')) return on('stock') ? [STOCK_NAV] : [];
    return !i.feature || on(i.feature) ? [i] : [];
  });
}
