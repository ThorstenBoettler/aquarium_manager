import { Component, computed, inject, input } from '@angular/core';
import { t } from '../core/i18n';
import { JournalMarkers } from '../core/journal';
import { WaterChangeMarkers } from '../core/wc-markers';

/**
 * Schalter am Diagramm: Tagebuch-Markierungen (`kind="journal"`) bzw. Wasserwechsel (`kind="wc"`) ein/aus.
 * Gilt jeweils für alle Diagramme und wird im Browser gemerkt.
 */
@Component({
  selector: 'app-marker-toggle',
  template: `
    @if (available()) {
    <button type="button" class="mt" [class.on]="on()" [attr.aria-pressed]="on()" (click)="toggle()" [title]="tr(kind() === 'wc' ? 'wcm.markers_hint' : 'jr.markers_hint')">
      @if (kind() === 'wc') {
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3s-6.5 7.4-6.5 11.6a6.5 6.5 0 0 0 13 0C18.5 10.4 12 3 12 3z" /></svg>
        {{ tr('wcm.markers') }}
      } @else {
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h11a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM4 17a2 2 0 0 1 2-2h12M9 7h5" /></svg>
        {{ tr('jr.markers') }}
      }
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
  kind = input<'journal' | 'wc'>('journal');
  private jm = inject(JournalMarkers);
  private wm = inject(WaterChangeMarkers);
  /** Wasserwechsel gibt es immer; das Tagebuch nur, wenn es eingeschaltet ist. */
  available = computed(() => this.kind() === 'wc' || this.jm.available());
  on = computed(() => (this.kind() === 'wc' ? this.wm.show() : this.jm.show()));

  toggle() { if (this.kind() === 'wc') this.wm.toggle(); else this.jm.toggle(); }
}
