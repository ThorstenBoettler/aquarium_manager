import { Component, computed, input } from '@angular/core';
import { TempState, fmt } from '../core/api';

/** Wassersäule: Der Füllstand zeigt, wo die Temperatur im Sollbereich liegt. */
@Component({
  selector: 'app-tank-gauge',
  template: `
    <div class="wrap" [attr.data-state]="state()" role="img"
         [attr.aria-label]="'Wassertemperatur ' + text() + ' Grad Celsius'">
      <svg viewBox="0 0 250 380" aria-hidden="true">
        <defs>
          <clipPath id="tank"><rect x="14" y="14" width="152" height="352" rx="30" /></clipPath>
          <linearGradient id="depth" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stop-color="var(--water)" stop-opacity="0.85" />
            <stop offset="1" stop-color="var(--water)" stop-opacity="0.35" />
          </linearGradient>
        </defs>
        <rect x="14" y="14" width="152" height="352" rx="30" class="glass" />
        <g clip-path="url(#tank)">
          <g class="water" [style.transform]="'translateY(' + top() + 'px)'">
            <path class="wave back" d="M0 8q19-12 38 0t38 0 38 0 38 0 38 0 38 0 38 0 38 0V400H0z" />
            <path class="wave front" d="M0 8q19-12 38 0t38 0 38 0 38 0 38 0 38 0 38 0 38 0V400H0z" />
          </g>
        </g>
        <rect x="14" y="14" width="152" height="352" rx="30" class="rim" />
        @for (m of marks(); track m.label) {
          <line [attr.x1]="166" [attr.x2]="180" [attr.y1]="m.y" [attr.y2]="m.y" class="tick" />
          <text x="188" [attr.y]="m.y + 5" class="tick-label">{{ m.label }}</text>
        }
      </svg>
      <div class="reading">
        <span class="num">{{ text() }}<span class="unit">°C</span></span>
      </div>
    </div>
  `,
  styles: `
    :host { display: block; }
    .wrap { --water: var(--accent); position: relative; max-width: 220px; margin: 0 auto; }
    .wrap[data-state='warn'] { --water: var(--warn); }
    .wrap[data-state='alarm'] { --water: var(--alarm); }
    svg { width: 100%; height: auto; display: block; overflow: visible; }
    .glass { fill: rgba(255, 255, 255, 0.03); }
    .rim { fill: none; stroke: var(--card-edge); stroke-width: 2.5; }
    .water { transition: transform 1.4s cubic-bezier(.3, .7, .2, 1); }
    .wave.back { fill: var(--water); opacity: 0.35; animation: drift 9s linear infinite reverse; }
    .wave.front { fill: url(#depth); animation: drift 6s linear infinite; }
    @keyframes drift { to { transform: translateX(-152px); } }
    .tick { stroke: var(--muted); stroke-width: 1.5; }
    .tick-label { fill: var(--muted); font-size: 15px; font-family: var(--font-body); }
    .reading { position: absolute; left: 5.6%; width: 60.8%; top: 50%; transform: translateY(-50%); text-align: center;
      color: #fff; text-shadow: 0 2px 18px rgba(0, 20, 30, 0.55); font-family: var(--font-display); }
    :host-context([data-theme='light']) .reading { color: var(--text); text-shadow: 0 1px 12px rgba(255, 255, 255, 0.9); }
    .num { font-size: clamp(2.2rem, 8vw, 3rem); font-weight: 700; letter-spacing: -0.03em; }
    .num { position: relative; display: inline-block; }
    .unit { position: absolute; left: 100%; bottom: 0.35em; font-size: 1.1rem; font-weight: 500; margin-left: 3px; opacity: 0.85; }
  `,
})
export class TankGauge {
  value = input.required<number>();
  min = input.required<number>();
  max = input.required<number>();
  state = input<TempState>('ok');

  text = computed(() => fmt(this.value()));

  private lo = computed(() => this.min() - 2);
  private hi = computed(() => this.max() + 2);
  private y(v: number) {
    const f = Math.min(1, Math.max(0, (v - this.lo()) / (this.hi() - this.lo())));
    return 14 + 352 * (1 - f);
  }
  top = computed(() => this.y(this.value()) - 8);
  marks = computed(() => [
    { label: fmt(this.max(), 0), y: this.y(this.max()) },
    { label: fmt(this.min(), 0), y: this.y(this.min()) },
  ]);
}
