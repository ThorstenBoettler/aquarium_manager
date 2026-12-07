import { Component, inject, input, signal } from '@angular/core';
import { t } from '../core/i18n';
import { ExportParams, ExportService } from '../core/export';
import { Session } from '../core/session';

/** Knopf „CSV“: lädt einen Export herunter; Fehler erscheinen direkt daneben. Ist der CSV-Export ausgeschaltet, bleibt er unsichtbar. */
@Component({
  selector: 'app-export-button',
  host: { '[style.display]': "session.on('export') ? null : 'none'" },
  template: `
    <button type="button" class="exp" [disabled]="busy()" (click)="run()" [title]="tr('export.hinweis')">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m0 0-5-5m5 5 5-5M4 19h16" /></svg>
      {{ busy() ? tr('export.laedt') : (label() || tr('export.csv')) }}
    </button>
    @if (error()) { <span class="err" role="alert">{{ error() }}</span> }
  `,
  styles: `
    :host { display: inline-flex; align-items: center; gap: 8px; flex-wrap: wrap; }
    .exp { display: inline-flex; align-items: center; gap: 6px; background: transparent; border: 1px solid var(--card-edge);
      border-radius: 999px; padding: 6px 14px; min-height: 36px; color: var(--muted); font-size: 0.9rem; }
    .exp:hover:not(:disabled) { color: var(--text); border-color: var(--accent); }
    .exp:disabled { opacity: 0.6; cursor: default; }
    svg { width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
    .err { color: var(--alarm, #e5484d); font-size: 0.85rem; }
  `,
})
export class ExportButton {
  private exp = inject(ExportService);
  protected session = inject(Session);
  /** Pfad unter /api/export/, z. B. "water-changes". */
  path = input.required<string>();
  params = input<ExportParams>({});
  label = input<string>('');
  busy = signal(false);
  error = signal('');
  tr = t;

  async run() {
    this.busy.set(true); this.error.set('');
    try { await this.exp.download(this.path(), this.params()); }
    catch (e) { this.error.set((e as Error).message); }
    finally { this.busy.set(false); }
  }
}
