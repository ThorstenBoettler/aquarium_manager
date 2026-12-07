import { Component, effect, inject, input, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { ApiService, VacationSummary, fmt, fmtEur, fmtT } from '../core/api';
import { uSym } from '../core/units';
import { dtf, t, tl } from '../core/i18n';
import { TempChart } from '../ui/temp-chart';

const when = (ms: number) => dtf({ weekday: 'short', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }).format(ms);
const dayName = (iso: string) => dtf({ weekday: 'short', day: '2-digit', month: '2-digit' }).format(new Date(iso + 'T12:00:00'));

/** Rückblick auf einen Urlaub: Temperaturverlauf, Tagesberichte, Fütterungen, Alarme, Verbrauch. */
@Component({
  selector: 'app-vacation-summary',
  imports: [RouterLink, TempChart],
  template: `
    <p class="back"><a routerLink="/steuerung">← {{ tr('control.steuerung') }}</a></p>
    <h1>{{ tr('vac.summary_title') }}</h1>
    @if (error()) { <p class="alert" role="alert">{{ error() }}</p> }
    @if (data(); as s) {
      <p class="muted intro">{{ tr('vac.period', { start: when(s.start), end: when(s.until) }) }}@if (s.state === 'active') { · {{ tr('vac.still_running') }} }@if (s.note) { · {{ s.note }} }@if (s.user) { · {{ tr('auth.von', { u: s.user }) }} }</p>

      <section class="tiles">
        <div class="card tile"><span class="muted">{{ tr('vac.temperature') }}</span>
          <strong>{{ s.temperature.stats ? fmtT(s.temperature.stats.min) + '–' + fmtT(s.temperature.stats.max) + ' ' + uSym() : '–' }}</strong>
          @if (s.temperature.stats) { <span class="muted sub">{{ tr('vac.avg', { v: fmtT(s.temperature.stats.avg) }) }}</span> }</div>
        @if (s.feedings !== null) {
          <div class="card tile"><span class="muted">{{ tr('vac.feedings') }}</span><strong>{{ s.feedings }}</strong></div>
        }
        <div class="card tile" [class.bad]="s.alarm_list.length"><span class="muted">{{ tr('vac.alarms') }}</span><strong>{{ s.alarm_list.length }}</strong></div>
        @if (s.electricity; as e) {
          <div class="card tile"><span class="muted">{{ tr('vac.power') }}</span><strong>{{ fmt(e.kwh, 1) }} kWh</strong><span class="muted sub">{{ eur(e.cost) }}</span></div>
        }
      </section>

      @if (s.temperature.points.length) {
        <section class="card"><h2>{{ tr('vac.temperature') }}</h2><div class="chart"><app-temp-chart [points]="s.temperature.points" [limits]="s.temperature.limits" /></div></section>
      }

      @if (s.reports.length) {
        <section class="card">
          <h2>{{ tr('vac.daily_reports') }}</h2>
          <div class="table-wrap"><table>
            <thead><tr><th>{{ tr('vac.day') }}</th><th>{{ uSym() }}</th>@if (s.feedings !== null) { <th>{{ tr('vac.feedings') }}</th> }<th>{{ tr('vac.alarms') }}</th><th>{{ tr('vac.devices') }}</th></tr></thead>
            <tbody>
              @for (r of s.reports; track r.date) {
                <tr><td>{{ dayName(r.date) }}</td><td>{{ r.tmin !== null ? fmtT(r.tmin) + '–' + fmtT(r.tmax!) : '–' }}</td>
                  @if (s.feedings !== null) { <td [class.bad]="r.feedings === 0">{{ r.feedings ?? '–' }}</td> }
                  <td [class.bad]="r.alarms">{{ r.alarms }}</td>
                  <td [class.bad]="r.issues.length">{{ r.issues.length ? r.issues.join(', ') : tr('vac.normal') }}</td></tr>
              }
            </tbody>
          </table></div>
        </section>
      }

      <section class="card">
        <h2>{{ tr('vac.alarms') }}</h2>
        @for (a of s.alarm_list; track $index) {
          <p class="row"><span class="muted">{{ when(a.t) }}</span> <strong>{{ a.title }}</strong> {{ a.body }}</p>
        } @empty { <p class="muted">{{ tr('vac.no_alarms') }}</p> }
      </section>

      @if (s.supplies.length) {
        <section class="card">
          <h2>{{ tr('vac.used') }}</h2>
          @for (u of s.supplies; track u.name) { <p class="row">{{ u.name }}: {{ fmt(u.amount, u.amount < 10 ? 1 : 0) }} {{ u.unit }}</p> }
          <p class="muted small"><a routerLink="/vorrat">{{ tr('nav.supplies') }}</a></p>
        </section>
      }
    } @else if (!error()) {
      <p class="muted">{{ tr('vac.loading') }}</p>
    }
  `,
  styles: `
    h1 { font-size: 1.9rem; margin-bottom: 6px; }
    h2 { font-size: 1.1rem; margin-bottom: 10px; }
    .back { margin: 0 0 8px; } a { color: var(--accent); }
    .intro { margin: 0 0 16px; }
    .alert { padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--alarm); }
    .tiles { display: grid; gap: 14px; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); margin-bottom: 18px; }
    .tile { display: grid; gap: 4px; }
    .tile strong { font-size: 1.5rem; font-family: var(--font-display); }
    .sub, .small { font-size: 0.85rem; }
    .card { margin-bottom: 18px; }
    .chart { height: 300px; }
    .table-wrap { overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; font-size: 0.9rem; }
    th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--card-edge); }
    .bad { color: var(--warn); }
    .row { margin: 4px 0; }
  `,
})
export class VacationSummaryPage {
  protected readonly tr = t;
  protected readonly when = when;
  protected readonly dayName = dayName;
  protected readonly fmt = fmt;
  protected readonly fmtT = fmtT;
  protected readonly uSym = uSym;
  protected readonly eur = fmtEur;
  private api = inject(ApiService);
  id = input.required<string>();
  data = signal<VacationSummary | null>(null);
  error = signal('');

  constructor() {
    effect(() => {
      const id = Number(this.id());
      this.data.set(null); this.error.set('');
      this.api.vacationSummary(id).subscribe({
        next: (s) => this.data.set(s),
        error: (e) => this.error.set(e.error?.detail ?? tl('vac.load_failed')),
      });
    });
  }
}
