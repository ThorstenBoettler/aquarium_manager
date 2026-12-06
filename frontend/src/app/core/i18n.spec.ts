import { afterEach, describe, expect, it } from 'vitest';
import { de } from '../i18n/de';
import { en } from '../i18n/en';
import { lang, t } from './i18n';

const placeholders = (s: string) => [...s.matchAll(/\{(\w+)[,}]/g)].map((m) => m[1]).sort();

describe('i18n', () => {
  const initial = lang();
  afterEach(() => lang.set(initial));

  it('übersetzt einen Schlüssel in der aktiven Sprache', () => {
    lang.set('de');
    expect(t('format.today')).toBe('heute');
    lang.set('en');
    expect(t('format.today')).toBe('today');
  });

  it('setzt Parameter ein', () => {
    lang.set('de');
    expect(t('format.target', { v: '8,2' })).toBe('Ziel 8,2');
  });

  it('wählt die Pluralform passend zur Zahl', () => {
    lang.set('de');
    expect(t('format.days_ago', { n: 1 })).toBe('vor 1 Tag');
    expect(t('format.days_ago', { n: 5 })).toBe('vor 5 Tagen');
    lang.set('en');
    expect(t('format.days_ago', { n: 1 })).toBe('1 day ago');
    expect(t('format.days_ago', { n: 3 })).toBe('3 days ago');
  });

  it('fällt bei unbekannter Sprache auf Deutsch und bei unbekanntem Schlüssel auf den Schlüssel zurück', () => {
    lang.set('xx');
    expect(t('format.today')).toBe('heute');
    expect(t('gibt.es.nicht')).toBe('gibt.es.nicht');
  });

  it('Deutsch und Englisch haben dieselben Schlüssel', () => {
    expect(Object.keys(en).sort()).toEqual(Object.keys(de).sort());
  });

  it('Übersetzungen nutzen dieselben Platzhalter wie das Deutsche', () => {
    const mismatch = Object.keys(de).filter((k) => k in en && placeholders(de[k]).join() !== placeholders(en[k]).join());
    expect(mismatch).toEqual([]);
  });
});
