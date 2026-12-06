import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { tl } from './i18n';

export type ExportParams = Record<string, string | number | null | undefined>;

/** Dateiname aus Content-Disposition (filename="…"). */
export function fileNameFrom(header: string | null, fallback: string): string {
  const m = /filename="?([^";]+)"?/i.exec(header ?? '');
  return m?.[1] ?? fallback;
}

/** Lädt CSV-Exporte (/api/export/…) mit Anmeldung herunter und speichert sie als Datei. */
@Injectable({ providedIn: 'root' })
export class ExportService {
  private http = inject(HttpClient);

  async download(path: string, params: ExportParams = {}): Promise<void> {
    const clean: Record<string, string> = {};
    for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== '') clean[k] = String(v);
    try {
      const res = await firstValueFrom(this.http.get(`/api/export/${path}`, { params: clean, responseType: 'blob', observe: 'response' }));
      const name = fileNameFrom(res.headers.get('Content-Disposition'), `aquarium-${path.replace(/\W+/g, '-')}.csv`);
      const url = URL.createObjectURL(res.body!);
      const a = document.createElement('a');
      a.href = url; a.download = name;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
    } catch (e) {
      throw new Error(await errorText(e));
    }
  }
}

async function errorText(e: unknown): Promise<string> {
  if (e instanceof HttpErrorResponse && e.error instanceof Blob) {
    try { return JSON.parse(await e.error.text()).detail ?? tl('export.fehlgeschlagen'); } catch { /* kein JSON */ }
  }
  return tl('export.fehlgeschlagen');
}
