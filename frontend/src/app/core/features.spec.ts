import { describe, expect, it } from 'vitest';
import { ALL_FEATURES, Feature } from './api';
import { NavItem, STOCK_NAV, featuresFrom, visibleNav } from './features';

const NAV: NavItem[] = [
  { path: '/', label: 'nav.overview', icon: '' },
  { path: '/vorrat', label: 'nav.supplies', icon: '', feature: 'supplies' },
  { path: '/tagebuch', label: 'nav.journal', icon: '', feature: 'journal' },
  { path: '/wartung', label: 'nav.maintenance', icon: '', feature: 'maintenance', desktopOnly: true },
];
const only = (off: Feature[]) => (f: Feature) => !off.includes(f);

describe('Funktionsschalter', () => {
  it('nimmt fehlende Schalter als eingeschaltet (älterer Server)', () => {
    expect(featuresFrom(undefined)).toEqual(ALL_FEATURES);
    expect(featuresFrom({ scenes: false })).toEqual({ ...ALL_FEATURES, scenes: false });
  });

  it('blendet ausgeschaltete Funktionen im Menü aus', () => {
    expect(visibleNav(NAV, only([])).map((i) => i.path)).toEqual(['/', '/vorrat', '/tagebuch', '/wartung']);
    expect(visibleNav(NAV, only(['supplies', 'maintenance'])).map((i) => i.path)).toEqual(['/', '/tagebuch']);
  });

  it('gibt dem Bestand den Menüpunkt, wenn das Tagebuch aus ist', () => {
    expect(visibleNav(NAV, only(['journal']))).toContain(STOCK_NAV);
    expect(visibleNav(NAV, only(['journal'])).map((i) => i.path)).toEqual(['/', '/vorrat', '/tagebuch/bestand', '/wartung']);
    expect(visibleNav(NAV, only(['journal', 'stock'])).map((i) => i.path)).toEqual(['/', '/vorrat', '/wartung']);
  });
});
