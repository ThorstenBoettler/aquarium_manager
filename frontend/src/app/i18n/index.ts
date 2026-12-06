import { de } from './de';
import { en } from './en';

/**
 * Neue Sprache hinzufügen:
 *  1. Datei i18n/<code>.ts anlegen (Kopie von en.ts, Werte übersetzen),
 *  2. unten importieren und in LANGUAGES + DICTIONARIES eintragen.
 * Fehlende Schlüssel fallen automatisch auf Deutsch zurück.
 */
export const DEFAULT_LANG = 'de';

export const LANGUAGES: { code: string; label: string; locale: string }[] = [
  { code: 'de', label: 'Deutsch', locale: 'de-DE' },
  { code: 'en', label: 'English', locale: 'en-GB' },
];

export const DICTIONARIES: Record<string, Record<string, string>> = { de, en };
