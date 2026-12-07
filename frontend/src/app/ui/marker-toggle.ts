import { Component, inject } from '@angular/core';
import { t } from '../core/i18n';
import { JournalMarkers } from '../core/journal';

/** Schalter am Diagramm: Tagebuch-Markierungen ein/aus (gilt für alle Diagramme, wird im Browser gemerkt). */
@Component({
  selector: 'app-marker-toggle',
  template: `
    @if (jm.available()) {
    <button type="button" class="mt" [class.on]="jm.show()" [attr.aria-pressed]="jm.show()" (click)="jm.toggle()" [title]="tr('jr.markers_hint')">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h11a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM4 17a2 2 0 0 1 2-2h12M9 7h5" /></svg>
      {{ tr('jr.markers') }}
    </button>
    }
  `,
  styles: `
    :host { display: inline-flex; }
    .mt { display: inline-flex; align-items: center; gap: 6px; background: transparent; border: 1px solid var(--card-edge); border-radius: 999px;
      padding: 6px 14px; min-height: 40px; color: var(--muted); font-size: 0.9rem; }
    .mt.on { color: var(--text); border-color: var(--accent); background: color-mix(in srgb, var(--accent) 14%, transparent); }
    svg { width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
  `,
})
export class MarkerToggle {
  protected readonly tr = t;
  jm = inject(JournalMarkers);
}
