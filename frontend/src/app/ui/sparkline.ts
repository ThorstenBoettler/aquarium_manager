import { Component, computed, input } from '@angular/core';

const W = 120, H = 34, PAD = 3;

/** Mini-Verlauf als SVG (ohne ECharts, damit viele Kacheln leicht bleiben). Sollbereich als Band. */
@Component({
  selector: 'app-sparkline',
  template: `
    @if (geo(); as g) {
      <svg [attr.viewBox]="'0 0 ' + w + ' ' + h" preserveAspectRatio="none" aria-hidden="true">
        @if (g.band) { <rect class="band" x="0" [attr.y]="g.band.y" [attr.width]="w" [attr.height]="g.band.h" /> }
        <polyline [attr.points]="g.line" vector-effect="non-scaling-stroke" />
        <circle [attr.cx]="g.last[0]" [attr.cy]="g.last[1]" r="2.6" />
      </svg>
    }
  `,
  styles: `
    :host { display: block; width: 100%; height: 34px; }
    svg { width: 100%; height: 100%; overflow: visible; display: block; }
    .band { fill: var(--band); }
    polyline { fill: none; stroke: var(--accent); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
    circle { fill: var(--accent); stroke: var(--card); stroke-width: 1.5; vector-effect: non-scaling-stroke; }
  `,
})
export class Sparkline {
  points = input<[number, number][]>([]);
  min = input<number | null>(null);
  max = input<number | null>(null);
  readonly w = W;
  readonly h = H;

  geo = computed(() => {
    const pts = this.points();
    if (pts.length < 2) return null;
    const lo = this.min(), hi = this.max();
    const vals = pts.map((p) => p[1]);
    let a = Math.min(...vals), b = Math.max(...vals);
    // Band nur einbeziehen, wenn es nah an den Werten liegt – sonst wird die Linie platt gedrückt
    const span = Math.max(b - a, Math.abs(b) * 0.05, 1e-6);
    if (lo !== null && lo >= a - span) a = Math.min(a, lo);
    if (hi !== null && hi <= b + span) b = Math.max(b, hi);
    if (b - a < 1e-9) { a -= 1; b += 1; }
    const t0 = pts[0][0], t1 = pts[pts.length - 1][0];
    const x = (t: number) => t1 > t0 ? PAD + ((t - t0) / (t1 - t0)) * (W - 2 * PAD) : W / 2;
    const y = (v: number) => H - PAD - ((v - a) / (b - a)) * (H - 2 * PAD);
    const clampY = (v: number) => Math.min(H, Math.max(0, y(v)));
    let band: { y: number; h: number } | null = null;
    if (lo !== null || hi !== null) {
      const top = clampY(hi ?? b + span * 10), bottom = clampY(lo ?? a - span * 10);
      band = { y: top, h: Math.max(bottom - top, 1) };
    }
    const r = (n: number) => Math.round(n * 10) / 10;
    return {
      band,
      line: pts.map((p) => `${r(x(p[0]))},${r(y(p[1]))}`).join(' '),
      last: [r(x(t1)), r(y(pts[pts.length - 1][1]))],
    };
  });
}
