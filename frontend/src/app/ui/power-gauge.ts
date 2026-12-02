import { Component, computed, input } from '@angular/core';
import { fmt } from '../core/api';

export interface GaugePart { name: string; value: number; color: string }

/** Leistungsanzeige: Ring (270°), der sich aus den Anteilen der Geräte in ihren Farben zusammensetzt. */
@Component({
  selector: 'app-power-gauge',
  template: `
    <div class="wrap" role="img" [attr.aria-label]="'Aktuelle Leistung ' + text() + ' Watt'">
      <svg viewBox="0 0 200 190" aria-hidden="true">
        <g transform="rotate(135 100 100)">
          <circle class="track" cx="100" cy="100" r="78" [attr.stroke-dasharray]="trackDash" />
          @for (s of segments(); track s.name) {
            <circle class="seg" cx="100" cy="100" r="78" [attr.stroke]="s.color"
                    [style.stroke-dasharray]="s.len + ' ' + (circ - s.len)" [style.stroke-dashoffset]="-s.start" />
          }
        </g>
        <text x="30" y="178" class="scale">0</text>
        <text x="170" y="178" class="scale" text-anchor="end">{{ fmtN(max(), 0) }} W</text>
      </svg>
      <div class="reading">
        <span class="num">{{ text() }}</span><span class="unit">W</span>
      </div>
    </div>
  `,
  styles: `
    :host { display: block; }
    .wrap { position: relative; max-width: 250px; margin: 0 auto; }
    svg { width: 100%; height: auto; display: block; }
    circle { fill: none; stroke-width: 15; }
    .track { stroke: var(--card-edge); stroke-opacity: 0.9; stroke-linecap: round; }
    .seg { stroke-linecap: butt; transition: stroke-dasharray 0.9s cubic-bezier(.3, .7, .2, 1), stroke-dashoffset 0.9s cubic-bezier(.3, .7, .2, 1); }
    .scale { fill: var(--muted); font-size: 11px; font-family: var(--font-body); }
    .reading { position: absolute; inset: 0 0 18% 0; display: flex; align-items: center; justify-content: center; gap: 4px; font-family: var(--font-display); }
    .num { font-size: clamp(2.2rem, 8vw, 3rem); font-weight: 700; letter-spacing: -0.03em; }
    .unit { font-size: 1.1rem; color: var(--muted); font-weight: 500; align-self: flex-end; padding-bottom: 0.45em; }
  `,
})
export class PowerGauge {
  parts = input.required<GaugePart[]>();
  max = input.required<number>();
  total = input<number | null>(null);
  fmtN = fmt;
  /** Bogenlängen in Bildeinheiten (unabhängig von pathLength): Umfang des Rings und Länge eines Grades. */
  readonly circ = 2 * Math.PI * 78;
  private readonly deg = this.circ / 360;
  readonly trackDash = `${270 * this.deg} ${90 * this.deg}`;

  text = computed(() => {
    const t = this.total();
    return t === null ? '–' : fmt(t, 0);
  });

  /** Segmente nacheinander entlang des 270°-Bogens; 1,2° Lücke zwischen den Teilen (Längen in Bildeinheiten). */
  segments = computed(() => {
    let start = 0;
    const out: { name: string; color: string; start: number; len: number }[] = [];
    for (const p of this.parts()) {
      const deg = Math.max(0, Math.min(270 - start, (p.value / this.max()) * 270));
      if (deg > 0.3) out.push({ name: p.name, color: p.color, start: start * this.deg, len: Math.max(0.1, deg - 1.2) * this.deg });
      start += deg;
    }
    return out;
  });
}
