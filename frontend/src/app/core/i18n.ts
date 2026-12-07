import { HttpInterceptorFn } from '@angular/common/http';
import { Injectable, signal } from '@angular/core';
import { DICTIONARIES, LANGUAGES, DEFAULT_LANG } from '../i18n';
import { isF } from './units';

export type Params = Record<string, string | number | null | undefined>;

const KEY = 'aq.lang';

function initial(): string {
  try {
    const s = localStorage.getItem(KEY);
    if (s && LANGUAGES.some(l => l.code === s)) return s;
  } catch { /* storage nicht verfügbar */ }
  const nav = (typeof navigator !== 'undefined' ? navigator.language : '').slice(0, 2).toLowerCase();
  return LANGUAGES.some(l => l.code === nav) ? nav : DEFAULT_LANG;
}

/** Aktive Sprache (Signal – Templates und computed() reagieren darauf). */
export const lang = signal<string>(initial());

export const locale = (): string => LANGUAGES.find(l => l.code === lang())?.locale ?? 'de-DE';

const dtfCache = new Map<string, Intl.DateTimeFormat>();
/** Locale-abhängiger DateTimeFormat (gecacht pro Sprache und Optionen). */
export function dtf(opts: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  const k = locale() + JSON.stringify(opts);
  let f = dtfCache.get(k);
  if (!f) { f = new Intl.DateTimeFormat(locale(), opts); dtfCache.set(k, f); }
  return f;
}

function plural(rule: string, n: number): string {
  const cat = new Intl.PluralRules(locale()).select(n);
  const re = new RegExp(`(?:^|\\s)${cat}\\s*\\{([^}]*)\\}`);
  const other = /(?:^|\s)other\s*\{([^}]*)\}/;
  const m = re.exec(rule) ?? other.exec(rule);
  return (m?.[1] ?? '').replace(/#/g, String(n));
}

function format(text: string, p?: Params): string {
  if (!p) return text;
  let out = text.replace(/\{(\w+),\s*plural,((?:[^{}]|\{[^{}]*\})*)\}/g, (_, name: string, rule: string) =>
    plural(rule, Number(p[name] ?? 0)));
  out = out.replace(/\{(\w+)\}/g, (_, name: string) => {
    const v = p[name];
    return v === null || v === undefined ? '' : String(v);
  });
  return out;
}

/** Übersetzt einen Schlüssel. Fallback: Deutsch, dann der Schlüssel selbst. */
export function t(key: string, p?: Params): string {
  const code = lang();
  const text = DICTIONARIES[code]?.[key] ?? DICTIONARIES[DEFAULT_LANG]?.[key] ?? key;
  const out = format(text, p);
  // Gewählte Einheit (Zahlen rechnen die Aufrufer um); die Texte zur Einheitenwahl selbst bleiben wie sie sind
  return isF() && out.includes('°C') && !key.startsWith('unit.') ? out.replaceAll('°C', '°F') : out;
}

/** Meldet die gewählte Sprache bei jeder API-Anfrage; das Backend übersetzt damit seine Meldungen. */
export const langInterceptor: HttpInterceptorFn = (req, next) =>
  next(req.url.startsWith('/api') ? req.clone({ setHeaders: { 'X-Lang': lang() } }) : req);

/** Alias für Komponenten-Code, in dem lokale Variablen `t` heißen können. */
export const tl = t;

@Injectable({ providedIn: 'root' })
export class I18n {
  readonly lang = lang;
  readonly languages = LANGUAGES;
  readonly tr = t;

  set(code: string): void {
    if (!LANGUAGES.some(l => l.code === code)) return;
    lang.set(code);
    try { localStorage.setItem(KEY, code); } catch { /* ignorieren */ }
    document.documentElement.lang = code;
    // Backend informieren (Push-Nachrichten und Hinweise folgen derselben Sprache)
    fetch('/api/health', { headers: { 'X-Lang': code } }).catch(() => undefined);
  }

  cycle(): void {
    const i = LANGUAGES.findIndex(l => l.code === lang());
    this.set(LANGUAGES[(i + 1) % LANGUAGES.length].code);
  }
}
