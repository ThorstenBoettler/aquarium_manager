import { Injectable, computed, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { ApiService, JournalMarker } from './api';
import { tl } from './i18n';
import { Session } from './session';

/** Feste Kategorien des Tagebuchs (Schlüssel wie im Backend); eigene Kategorien sind freier Text. */
export const JOURNAL_CATEGORIES = ['observation', 'medication', 'offspring', 'new_animal', 'departure', 'loss', 'plants', 'maintenance', 'other'] as const;

const COLORS: Record<string, string> = {
  observation: '#5aa9ff', medication: '#ff8fa3', offspring: '#f2a65a', new_animal: '#35d0c0', departure: '#c7a6ff',
  loss: '#a7b0ba', plants: '#8fd36b', maintenance: '#f0d56e', other: '#9b8cff',
};

export const isBuiltinCategory = (c: string) => (JOURNAL_CATEGORIES as readonly string[]).includes(c);
export const categoryLabel = (c: string) => (isBuiltinCategory(c) ? tl('jr.cat_' + c) : c);
export const categoryColor = (c: string) => COLORS[c] ?? COLORS['other'];

/** Schlagworte aus einer Eingabe wie „Garnelen, #Skalar  Nachzucht“ (Komma oder Zeilenumbruch trennt). */
export function parseTags(raw: string): string[] {
  const out: string[] = [];
  for (const part of raw.split(/[,;\n]/)) {
    const tag = part.trim().replace(/^#+/, '').replace(/\s+/g, ' ').trim();
    if (tag && !out.some((t) => t.toLocaleLowerCase() === tag.toLocaleLowerCase())) out.push(tag);
  }
  return out;
}

const KEY = 'aq.journalMarkers';

/** Schalter „Tagebuch-Markierungen in Diagrammen“ (gilt für alle Diagramme, im Browser gespeichert). */
@Injectable({ providedIn: 'root' })
export class JournalMarkers {
  private api = inject(ApiService);
  private session = inject(Session);
  private readonly wanted = signal(read());
  /** Tagebuch eingeschaltet: nur dann gibt es Markierungen und den Schalter. */
  readonly available = computed(() => this.session.on('journal'));
  readonly show = computed(() => this.wanted() && this.available());

  toggle() {
    const v = !this.wanted();
    this.wanted.set(v);
    try { localStorage.setItem(KEY, v ? '1' : '0'); } catch { /* egal */ }
  }

  load(start: number, end: number): Promise<JournalMarker[]> {
    if (!this.available()) return Promise.resolve([]);
    return firstValueFrom(this.api.journalMarkers(start, end)).then((r) => r.markers).catch(() => []);
  }
}

function read(): boolean {
  try { return localStorage.getItem(KEY) !== '0'; } catch { return true; }
}

/** Einträge in der Nähe eines Zeitpunkts (für den Tooltip im Diagramm). */
export function markersNear(markers: JournalMarker[], t: number, tolerance: number): JournalMarker[] {
  return markers.filter((m) => Math.abs(m.t - t) <= tolerance);
}

/** Tooltip-Zeilen für Tagebucheinträge (HTML, Text maskiert). */
export function markerTooltip(markers: JournalMarker[]): string {
  return markers.map((m) => `<br/><span style="color:${categoryColor(m.category)}">●</span> ${esc(m.title)}`).join('');
}

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!);

/** ECharts-Serie mit senkrechten Linien je Eintrag; Klick liefert die Eintrags-ID (data.id). */
export function markerSeries(markers: JournalMarker[], compact = false): object[] {
  if (!markers.length) return [];
  return [{
    type: 'line', data: [], name: tl('jr.title'), z: 4,
    markLine: {
      symbol: ['none', 'circle'], symbolSize: compact ? 6 : 9, animation: false,
      label: { show: false },
      emphasis: { label: { show: true, position: 'insideEndTop', formatter: '{b}', color: 'inherit', fontWeight: 600 }, lineStyle: { width: 2.5 } },
      data: markers.map((m) => ({
        xAxis: m.t, name: m.title, id: String(m.id),
        lineStyle: { color: categoryColor(m.category), type: 'dashed', width: 1.5, opacity: 0.9 },
        itemStyle: { color: categoryColor(m.category) },
      })),
    },
  }];
}

export type PhotoSource = 'journal' | 'stock';

/** Lädt Fotos mit Anmeldung (Token im Header) und hält sie als Object-URL vor. */
@Injectable({ providedIn: 'root' })
export class PhotoCache {
  private api = inject(ApiService);
  private cache = new Map<string, Promise<string>>();

  /** `source` stock = Foto aus dem Bestand (eigene Nummern). */
  url(id: number, thumb: boolean, source: PhotoSource = 'journal'): Promise<string> {
    const key = `${source === 'stock' ? 's' : ''}${id}:${thumb ? 't' : 'f'}`;
    let p = this.cache.get(key);
    if (!p) {
      const req = source === 'stock' ? this.api.stockPhotoBlob(id, thumb) : this.api.journalPhoto(id, thumb);
      p = firstValueFrom(req).then((b) => URL.createObjectURL(b));
      p.catch(() => this.cache.delete(key));
      this.cache.set(key, p);
      if (this.cache.size > 300) this.evict();
    }
    return p;
  }

  forget(id: number, source: PhotoSource = 'journal') {
    const pre = source === 'stock' ? 's' : '';
    for (const k of [`${pre}${id}:t`, `${pre}${id}:f`]) {
      this.cache.get(k)?.then((u) => URL.revokeObjectURL(u)).catch(() => undefined);
      this.cache.delete(k);
    }
  }

  private evict() {
    const [k, p] = this.cache.entries().next().value!;
    this.cache.delete(k);
    p.then((u) => URL.revokeObjectURL(u)).catch(() => undefined);
  }
}
