import { Component, DestroyRef, OnInit, inject, signal } from '@angular/core';
import { t } from '../core/i18n';
import { RouterLink } from '@angular/router';
import { ApiService, PowerOverview, fmt } from '../core/api';

/** Kleine Anzeige des aktuellen Gesamtverbrauchs (unter der Wassertemperatur auf der Übersicht). */
@Component({
  selector: 'app-power-now',
  imports: [RouterLink],
  template: `
    @if (ov(); as o) {
      @if (o.configured) {
        <a class="card now" routerLink="/strom" [attr.aria-label]="tr('power_now.aktueller_stromverbrauch_details_oeffnen')">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M13 3L5 14h6l-1 7 8-11h-6z" /></svg>
          <span class="label">{{ tr('power_now.aktueller_verbrauch') }}</span>
          <span class="val"><strong>{{ o.total_w === null ? '–' : fmtN(o.total_w, 0) }}</strong><small> W</small></span>
        </a>
      }
    }
  `,
  styles: `
    :host { display: block; }
    :host(:empty) { display: none; }
    .now { display: flex; align-items: center; gap: 12px; padding: 14px 18px; text-decoration: none; color: var(--text); }
    .now:hover { border-color: var(--accent); }
    svg { width: 22px; height: 22px; flex: none; fill: none; stroke: var(--accent); stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
    .label { flex: 1; color: var(--muted); }
    .val strong { font-family: var(--font-display); font-size: 1.7rem; letter-spacing: -0.02em; }
    .val small { font-size: 1rem; color: var(--muted); font-weight: 500; }
  `,
})
export class PowerNow implements OnInit {
  protected readonly tr = t;
  private api = inject(ApiService);
  private destroyRef = inject(DestroyRef);
  ov = signal<PowerOverview | null>(null);
  fmtN = fmt;

  ngOnInit() {
    this.load();
    const t = setInterval(() => this.load(), 30_000);
    this.destroyRef.onDestroy(() => clearInterval(t));
  }

  private load() { this.api.powerOverview().subscribe({ next: (o) => this.ov.set(o), error: () => this.ov.set(null) }); }
}
