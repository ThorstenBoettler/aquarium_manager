import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ApiService, History, fmt } from '../core/api';
import { TempChart } from '../ui/temp-chart';

const RANGES = [
  { key: '6h', label: '6 Std.' },
  { key: '24h', label: '24 Std.' },
  { key: '7d', label: '7 Tage' },
  { key: '30d', label: '30 Tage' },
  { key: '90d', label: '90 Tage' },
];

const toLocalInput = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);

@Component({
  selector: 'app-history',
  imports: [FormsModule, TempChart],
  template: `
    <h1>Temperaturverlauf</h1>

    <div class="chips" role="group" aria-label="Zeitraum">
      @for (r of ranges; track r.key) {
        <button type="button" [class.on]="range() === r.key" (click)="select(r.key)">{{ r.label }}</button>
      }
      <button type="button" [class.on]="range() === 'custom'" (click)="range.set('custom')">Eigener Zeitraum</button>
    </div>

    @if (range() === 'custom') {
      <div class="custom">
        <label>Von <input type="datetime-local" [(ngModel)]="from" /></label>
        <label>Bis <input type="datetime-local" [(ngModel)]="to" /></label>
        <button class="btn" type="button" (click)="loadCustom()">Anzeigen</button>
      </div>
    }

    @if (error()) { <p class="alert" role="alert">{{ error() }}</p> }

    <section class="card chart-card">
      <div class="chart-box">
        @if (data(); as d) {
          @if (d.points.length) {
            <app-temp-chart [points]="d.points" [limits]="d.limits" />
          } @else {
            <p class="muted empty">Für diesen Zeitraum gibt es keine Messwerte.</p>
          }
        }
      </div>
      @if (data(); as d) {
        <p class="muted small">Jeder Punkt ist der Mittelwert über {{ windowText(d.window_s) }}. Das Band zeigt den Sollbereich.</p>
      }
    </section>

    @if (data()?.stats; as s) {
      <section class="stats">
        <div class="card"><span class="muted">Tiefstwert</span><strong>{{ fmtN(s.min) }} °C</strong></div>
        <div class="card"><span class="muted">Mittelwert</span><strong>{{ fmtN(s.avg) }} °C</strong></div>
        <div class="card"><span class="muted">Höchstwert</span><strong>{{ fmtN(s.max) }} °C</strong></div>
      </section>
    }
  `,
  styles: `
    h1 { font-size: 1.9rem; margin-bottom: 18px; }
    .chips { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; }
    .chips button { background: var(--card); border: 1px solid var(--card-edge); border-radius: 999px; padding: 8px 16px; min-height: 40px; color: var(--muted); }
    .chips button.on { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); font-weight: 700; }
    .custom { display: flex; flex-wrap: wrap; gap: 12px; align-items: end; margin-bottom: 16px; }
    .custom label { display: grid; gap: 4px; font-size: 0.9rem; color: var(--muted); }
    .custom input { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 10px 12px; min-height: 44px; }
    .alert { padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--alarm); }
    .chart-box { height: min(52vh, 440px); min-height: 260px; }
    .empty { display: grid; place-items: center; height: 100%; margin: 0; }
    .small { font-size: 0.85rem; margin: 10px 0 0; }
    .stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-top: 16px; }
    .stats .card { display: grid; gap: 2px; padding: 16px; }
    .stats strong { font-family: var(--font-display); font-size: 1.5rem; }
    @media (max-width: 560px) { .stats strong { font-size: 1.15rem; } .stats .card { padding: 12px; } }
  `,
})
export class HistoryPage implements OnInit {
  private api = inject(ApiService);
  ranges = RANGES;
  range = signal('24h');
  data = signal<History | null>(null);
  error = signal('');
  fmtN = fmt;
  from = toLocalInput(new Date(Date.now() - 3 * 86400_000));
  to = toLocalInput(new Date());

  ngOnInit() { this.select('24h'); }

  select(key: string) {
    this.range.set(key);
    this.run(this.api.history(key));
  }

  loadCustom() {
    const a = new Date(this.from), b = new Date(this.to);
    if (isNaN(+a) || isNaN(+b) || b <= a) { this.error.set('Bitte einen gültigen Zeitraum wählen: „Bis“ muss nach „Von“ liegen.'); return; }
    this.run(this.api.historyCustom(a, b));
  }

  private run(req: ReturnType<ApiService['history']>) {
    this.error.set('');
    req.subscribe({
      next: (d) => this.data.set(d),
      error: (e) => this.error.set(e.error?.detail ?? 'Der Verlauf konnte nicht geladen werden.'),
    });
  }

  windowText(s: number) {
    if (s < 3600) return `${s / 60} Minuten`;
    if (s < 86400) return `${s / 3600} Std.`;
    return `${s / 86400} Tag(e)`;
  }
}
